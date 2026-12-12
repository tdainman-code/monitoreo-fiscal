"""Facturador · carga libre (Gaby, 12/12/2026): "subir foto, audio, Excel, PDF o WhatsApp, que lo lea, vista previa editable".

Lee lo que manda el cliente y arma las filas de "Nueva factura (facturas sueltas)" para revisar y corregir antes de
armar el lote. Nunca emite: lo que sale de acá va a la planilla editable y de ahí al lote, que se confirma como siempre.

  · Texto pegado (WhatsApp, mail) o chat exportado de WhatsApp (.txt): un renglón por factura ("Juan Pérez 20-12345678-9
    $150.000 por honorarios noviembre"). Si un renglón no tiene importe, se toma como el nombre del renglón siguiente.
  · Excel / CSV: busca la fila de títulos (cliente, CUIT/DNI, importe, concepto, moneda) en las primeras 15 filas.
  · PDF: saca el texto y lo lee como el texto pegado.
  · Foto: necesita un servicio de lectura de imágenes con su clave en el servidor (no en el repositorio):
    /var/lib/robots-web/claves/lector_imagenes.key con una clave de la API de Anthropic. Sin ella, se avisa.
  · Audio: no se transcribe en el servidor. WhatsApp ya transcribe los audios: se pega ese texto.

Lo que no se pudo leer con seguridad queda marcado en "aviso" para revisarlo en la vista previa.
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import unicodedata
import urllib.request

CLAVE_IMAGENES = os.path.join(os.environ.get("ROBOTS_WEB_DATOS", "/var/lib/robots-web"), "claves", "lector_imagenes.key")


class ErrorCarga(Exception):
    pass


def _sin_acentos(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t or "") if unicodedata.category(c) != "Mn")


_WA = re.compile(r"^\s*\[?\d{1,2}/\d{1,2}/\d{2,4},?\s+\d{1,2}:\d{2}(?::\d{2})?\s*(?:[ap]\.?\s?m\.?)?\]?\s*[-–]?\s*"
                 r"(?:[^:\n]{1,40}:\s)?", re.I)
_CUIT = re.compile(r"\b(20|23|24|27|30|33|34)[-\s.]?(\d{8})[-\s.]?(\d)\b")
_DNI = re.compile(r"\bD\.?N\.?I\.?:?\s*(\d{1,2}\.?\d{3}\.?\d{3})\b", re.I)
_FECHA = re.compile(r"\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b")
_IMPORTE = re.compile(r"(?P<mon>\$|u\$s|us\$|usd|u\$d)?\s*(?P<n>\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?"
                      r"|\d+(?:[.,]\d{1,2})?)\s*(?P<mult>millones|millon|mill[oó]n|mil|k|m\b)?", re.I)
_USD = re.compile(r"u\$s|us\$|usd|u\$d|d[oó]lar", re.I)


def _numero(n: str) -> float:
    n = n.strip()
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?", n) or re.fullmatch(r"\d+,\d{1,2}", n):
        return float(n.replace(".", "").replace(",", "."))
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?", n):
        return float(n.replace(",", ""))
    return float(n.replace(",", "."))


def _importe(t: str) -> tuple[float, str] | None:
    """El importe del renglón: el que tiene $ / USD, o si no el número más grande (sin CUIT, DNI ni fechas)."""
    t2 = _FECHA.sub(" ", _DNI.sub(" ", _CUIT.sub(" ", t)))
    cands = []
    for m in _IMPORTE.finditer(t2):
        try:
            v = _numero(m["n"])
        except ValueError:
            continue
        mult = (m["mult"] or "").lower()
        if mult in ("mil", "k"):
            v *= 1000
        elif mult.startswith("mill") or mult == "m":
            v *= 1_000_000
        if v <= 0:
            continue
        cands.append((bool(m["mon"]) or bool(mult), v, m))
    if not cands:
        return None
    con_signo = [c for c in cands if c[0]]
    _, v, m = max(con_signo or cands, key=lambda c: c[1])
    if not con_signo and v < 100:            # un "3" suelto (cantidad, día) no es un importe
        return None
    moneda = "DOL" if _USD.search(m["mon"] or "") or _USD.search(t) else "PES"
    return round(v, 2), moneda


def _doc(t: str) -> str:
    m = _CUIT.search(t)
    if m:
        return m[1] + m[2] + m[3]
    m = _DNI.search(t)
    return re.sub(r"\D", "", m[1]) if m else ""


def _limpiar(t: str) -> str:
    t = _CUIT.sub(" ", _DNI.sub(" ", t))
    t = _IMPORTE.sub(lambda m: " " if (m["mon"] or m["mult"] or re.search(r"[.,]\d{3}|\d{4,}", m["n"])) else m[0], t)
    t = re.sub(r"\b(cuit|cuil|dni|importe|monto|total|pesos|\$|u\$s|usd|d[oó]lares?)\b:?", " ", t, flags=re.I)
    t = re.sub(r"^\s*(hola|buen(os|as)\s+\w+)[,!.\s]*", "", t, flags=re.I)
    t = re.sub(r"\b(por favor|porfa|gracias)\b[.!]*", " ", t, flags=re.I)
    t = re.sub(r"^\s*(factur[aá](me|r|le)?|hac[eé](me|le)?\s+(una\s+)?factura|una\s+factura)\s*(a\s+nombre\s+de|a|para)?\s*", "",
               t, flags=re.I)
    return re.sub(r"\s{2,}", " ", t).strip(" -:,;.")


def _norm(t: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", _sin_acentos(t).upper())


def _buscar_ficha(t: str, fichas: list[dict]) -> dict | None:
    tt = _norm(t)
    mejor, largo = None, 0
    for f in fichas or []:
        nom = _norm(f.get("receptor") or "")
        if len(nom) >= 4 and nom in tt and len(nom) > largo:
            mejor, largo = f, len(nom)
    return mejor


def _fila(texto: str, fichas: list[dict], defecto_cond: str) -> dict | None:
    imp = _importe(texto)
    if not imp:
        return None
    doc = _doc(texto)
    f = next((x for x in fichas or [] if doc and x.get("doc_nro") == doc), None) or _buscar_ficha(texto, fichas)
    resto = _limpiar(texto)
    m = re.search(r"\b(por|concepto:?|detalle:?|en concepto de)\s+(.+)$", resto, re.I)
    concepto = m[2].strip(" .") if m else ""
    nombre = (resto[:m.start()] if m else resto).strip(" -:,;.")
    if f:
        nombre = f["receptor"]
    avisos = []
    if not nombre:
        avisos.append("falta el cliente")
    if not concepto:
        avisos.append("falta el concepto")
    cond = (f or {}).get("cond_iva") or ("Consumidor Final" if not doc or len(doc) < 11 else defecto_cond)
    if doc and not f and len(doc) == 11:
        avisos.append("confirmar la condición de IVA")
    return {"receptor": nombre.upper()[:120], "doc_nro": doc or (f or {}).get("doc_nro") or "", "cond_iva": cond,
            "concepto": concepto[:200], "importe": imp[0], "moneda": imp[1], "aviso": ", ".join(avisos),
            "origen": texto.strip()[:200]}


def leer_texto(texto: str, fichas: list[dict] | None = None, defecto_cond: str = "Consumidor Final") -> list[dict]:
    filas, pendiente = [], ""
    for linea in (texto or "").splitlines():
        linea = _WA.sub("", linea).strip()
        if not linea or re.fullmatch(r"<.*(omitid|adjunt|eliminad).*>|.*(audio|imagen|sticker) omitid.*", linea, re.I):
            continue
        fila = _fila(linea, fichas or [], defecto_cond)
        if pendiente and (not fila or not fila["receptor"] or "falta el cliente" in fila["aviso"]):
            # el renglón anterior sin importe era el nombre ("Maria Gomez DNI …" y abajo "80 mil por clases")
            fila = _fila(f"{pendiente} {linea}", fichas or [], defecto_cond) or fila
        if fila:
            filas.append(fila)
            pendiente = ""
        else:
            pendiente = f"{pendiente} {linea}".strip()[-200:]
    return filas


_TITULOS = {"receptor": r"cliente|receptor|nombre|raz[oó]n|denominaci", "doc_nro": r"cuit|cuil|dni|doc",
            "importe": r"importe|monto|total|valor|precio", "concepto": r"concepto|detalle|descripci|servicio",
            "moneda": r"moneda", "cond_iva": r"condici[oó]n|iva"}


def leer_tabla(filas_crudas: list[list], fichas: list[dict] | None = None, defecto_cond: str = "Consumidor Final") -> list[dict]:
    for i, fila in enumerate(filas_crudas[:15]):
        cols = {}
        for j, v in enumerate(fila):
            s = _sin_acentos(str(v or "")).lower().strip()
            for k, pat in _TITULOS.items():
                if s and k not in cols and re.search(pat, s):
                    cols[k] = j
                    break
        if "importe" in cols and ("receptor" in cols or "doc_nro" in cols):
            break
    else:                                      # sin títulos: cada fila se lee como un renglón de texto
        return leer_texto("\n".join(" ".join(str(v) for v in f if v not in (None, "")) for f in filas_crudas),
                          fichas, defecto_cond)
    out = []
    for fila in filas_crudas[i + 1:]:
        val = lambda k: fila[cols[k]] if k in cols and cols[k] < len(fila) and fila[cols[k]] not in (None, "") else ""  # noqa: E731
        imp = val("importe")
        if imp == "":
            continue
        try:
            importe = float(imp) if isinstance(imp, (int, float)) else _numero(re.sub(r"[^\d.,]", "", str(imp)))
        except ValueError:
            continue
        if importe <= 0:
            continue
        doc = re.sub(r"\D", "", str(val("doc_nro")))
        nombre = str(val("receptor")).strip()
        f = next((x for x in fichas or [] if doc and x.get("doc_nro") == doc), None) or (
            _buscar_ficha(nombre, fichas or []) if nombre else None)
        cond = str(val("cond_iva")).strip()
        cond = next((c for c in ("Responsable Inscripto", "Monotributo", "Consumidor Final", "IVA Exento", "Cliente del Exterior")
                     if cond and _sin_acentos(cond).lower()[:5] in _sin_acentos(c).lower()), "") or (f or {}).get("cond_iva") \
            or ("Consumidor Final" if len(doc) != 11 else defecto_cond)
        mon = "DOL" if _USD.search(str(val("moneda")) + " " + str(imp)) else "PES"
        concepto = str(val("concepto")).strip()
        avisos = [a for a, falta in (("falta el cliente", not (nombre or f)), ("falta el concepto", not concepto)) if falta]
        out.append({"receptor": (nombre or (f or {}).get("receptor") or "").upper()[:120],
                    "doc_nro": doc or (f or {}).get("doc_nro") or "", "cond_iva": cond, "concepto": concepto[:200],
                    "importe": round(importe, 2), "moneda": mon, "aviso": ", ".join(avisos), "origen": ""})
    return out


def leer_imagen(contenido: bytes, mime: str) -> str:
    """Texto de una foto (pedido escrito, captura de WhatsApp, ticket), con la API de Anthropic si hay clave."""
    try:
        clave = open(CLAVE_IMAGENES, encoding="utf-8").read().strip()
    except OSError:
        raise ErrorCarga("Para leer fotos hace falta habilitar el lector de imágenes en el servidor (una clave de la API "
                         "de Anthropic). Mientras tanto: pegá el texto, o subí el Excel o el PDF.")
    cuerpo = {"model": "claude-haiku-5-5", "max_tokens": 2000, "messages": [{"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": mime or "image/jpeg",
                                     "data": base64.b64encode(contenido).decode()}},
        {"type": "text", "text": "Transcribí el texto de la imagen, tal cual, un renglón por línea. Es un pedido de "
                                 "facturas: conservá nombres, CUIT/DNI, importes y conceptos. Solo el texto, sin comentarios."}]}]}
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(cuerpo).encode(),
                                 headers={"x-api-key": clave, "anthropic-version": "2023-06-01",
                                          "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            d = json.load(r)
    except Exception as e:
        raise ErrorCarga(f"No se pudo leer la foto: {e}")
    return "\n".join(b.get("text", "") for b in d.get("content") or [] if b.get("type") == "text")


def leer_archivo(nombre: str, contenido: bytes, mime: str, fichas: list[dict] | None = None,
                 defecto_cond: str = "Consumidor Final") -> list[dict]:
    ext = os.path.splitext(nombre or "")[1].lower()
    if ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(contenido), data_only=True, read_only=True)
        out = []
        for ws in wb.worksheets:
            out += leer_tabla([list(r) for r in ws.iter_rows(values_only=True)], fichas, defecto_cond)
            if out:
                break
        return out
    if ext == ".csv":
        import csv
        t = contenido.decode("utf-8-sig", "replace")
        sep = ";" if t.count(";") > t.count(",") else ","
        return leer_tabla([r for r in csv.reader(io.StringIO(t), delimiter=sep)], fichas, defecto_cond)
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            raise ErrorCarga("El lector de PDF todavía no está instalado en el servidor: pegá el texto o subí el Excel")
        texto = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(contenido)).pages[:20])
        return leer_texto(texto, fichas, defecto_cond)
    if ext in (".txt", ".text") or (mime or "").startswith("text/"):
        return leer_texto(contenido.decode("utf-8-sig", "replace"), fichas, defecto_cond)
    if ext in (".jpg", ".jpeg", ".png", ".webp", ".gif") or (mime or "").startswith("image/"):
        return leer_texto(leer_imagen(contenido, mime), fichas, defecto_cond)
    if ext in (".opus", ".ogg", ".mp3", ".m4a", ".wav", ".aac") or (mime or "").startswith("audio/"):
        raise ErrorCarga("Los audios no se transcriben en el sistema. En WhatsApp mantené apretado el audio → "
                         "«Transcribir», copiá el texto y pegalo acá.")
    raise ErrorCarga("Ese tipo de archivo no se puede leer: subí Excel, CSV, PDF, foto o el .txt del chat de WhatsApp")
