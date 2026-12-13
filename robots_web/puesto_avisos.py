"""Puesto · avisos de mercadería de los proveedores (Gaby, 12/12/2026: "el robot tendrá que leer cosas así como se
las manden").

Cada proveedor (importador, distribuidor, productor) le manda al facturista lo que le envió a cada puestero y a qué
precio liquidarlo, en su propio formato: Excel agrupado por cliente con notas de pedido ("NP 10001"), Excel semanal
con títulos (Fec.Env. | Descripción | Cantidad | Precio | Nu.Guía), planillas propias, fotos de la planilla, texto de
WhatsApp. No se programa un formato por proveedor: se lee renglón por renglón buscando

    fecha · producto (el texto con letras más largo) · bultos (número entero chico) · precio (el número más grande)
    · comprobante (NP, guía 0001-00000123, remito) · kilos por bulto si la descripción los dice ("CAJA 20 KG")

y los renglones sueltos que cambian de contexto: el proveedor (arriba de todo), el puestero ("Cliente: …" o un
nombre solo en el renglón) y el comprobante agrupador ("NP 10001"). Los "Total …" se saltean.
Si hay fila de títulos se usa para ubicar las columnas. Si con eso no sale nada (o el archivo es una foto), se usa el
lector con IA del servidor (misma clave que el facturador), y lo que devuelve se vuelve a controlar igual.

Nada de esto emite: arma la lista para revisar, y de ahí el borrador del líquido producto.
"""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import re
import unicodedata
import urllib.request

from . import carga_libre


class ErrorAviso(Exception):
    pass


_FECHA = re.compile(r"^\s*(\d{1,2})(?:/(\d{1,2})(?:/(\d{2,4}))?|[.-](\d{1,2})[.-](\d{2,4}))(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?\s*$")
_ISO = re.compile(r"^\s*(\d{4})-(\d{2})-(\d{2})(?:[ T]\d{2}:\d{2}(?::\d{2})?)?\s*$")
_GUIA = re.compile(r"\b(\d{4,5}-\d{6,8})\b")
_NP = re.compile(r"^\s*(NP|N\.?\s?P\.?|REMITO|RTO|GU[IÍ]A|PEDIDO)\s*[:#nº°.]*\s*$", re.I)
_KG = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:KG|KGS|KILOS?)\b\.?", re.I)
_TITULOS = {"fecha": r"fec", "producto": r"descrip|mercader|producto|art[ií]culo|detalle",
            "bultos": r"cant|bultos|cajas", "precio": r"precio|p\.?\s?unit|valor", "comprobante": r"gu[ií]a|remito|np|comprob|nro|n[uú]\.?"}
PAISES = ["BOLIVIA", "ECUADOR", "PARAGUAY", "BRASIL", "BR", "CHILE", "CH", "PERU", "COLOMBIA", "SALTA", "MISIONES", "FORMOSA",
          "JUJUY", "TUCUMAN", "NAC", "NACIONAL", "GRECIA", "ITALIA", "ESPAÑA", "NZ", "COSTA RICA"]


def _txt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v != v:
        return ""
    if isinstance(v, (dt.datetime, dt.date)):
        return v.strftime("%d/%m/%Y")
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _sin_acentos(t: str) -> str:
    return unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode()


def fecha(v) -> str:
    if isinstance(v, (dt.datetime, dt.date)):
        return v.strftime("%Y-%m-%d")
    t = _txt(v)
    m = _ISO.match(t)
    if m:
        return f"{m[1]}-{m[2]}-{m[3]}"
    m = _FECHA.match(t)
    if m:
        m = [m[0], m[1], m[2] or m[4], m[3] or m[5]]
        hoy = dt.date.today()
        a = (int(m[3]) + (2000 if len(m[3]) == 2 else 0)) if m[3] else hoy.year
        if not m[3] and (int(m[2]), int(m[1])) > (hoy.month, hoy.day) and hoy.month < 3:
            a -= 1                                                    # "28/12" leído en enero: es del año pasado
        try:
            return dt.date(a, int(m[2]), int(m[1])).isoformat()
        except ValueError:
            return ""
    return ""


def numero(v) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return None if v != v else float(v)
    t = re.sub(r"[$\s]", "", _txt(v))
    if not re.fullmatch(r"-?[\d.,]+", t or "") or not re.search(r"\d", t):
        return None
    if "," in t and "." in t:
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    elif "," in t:
        t = t.replace(".", "").replace(",", ".") if re.search(r",\d{1,2}$", t) else t.replace(",", "")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", t):
        t = t.replace(".", "")
    try:
        return float(t)
    except ValueError:
        return None


def _es_producto(t: str) -> bool:
    letras = re.sub(r"[^A-Za-zÁÉÍÓÚÑáéíóúñ]", "", t)
    return len(letras) >= 3 and not _FECHA.match(t) and not _ISO.match(t)


def kg_bulto(descripcion: str) -> float | None:
    m = _KG.search(descripcion or "")
    return numero(m[1]) if m else None


def origen(descripcion: str) -> str:
    t = " " + re.sub(r"[^A-Z ]", " ", _sin_acentos(descripcion or "").upper()) + " "
    for p in PAISES:
        if f" {_sin_acentos(p)} " in t:
            return {"BR": "BRASIL", "CH": "CHILE", "NAC": "NACIONAL"}.get(p, p)
    return ""


def _limpiar_producto(t: str) -> str:
    return re.sub(r"(\s*\.\s*)+$", "", re.sub(r"\s+", " ", t)).strip(" .")


# ------------------------------------------------------------------ archivo -> grilla
def grilla(nombre: str, contenido: bytes, mime: str = "") -> list[list]:
    """Cualquier planilla (xls, xlsx, ods, csv) a una lista de filas. Fotos y PDF: texto, una fila por renglón."""
    ext = os.path.splitext(nombre or "")[1].lower()
    if ext in (".xls", ".xlsx", ".xlsm", ".ods"):
        try:
            from python_calamine import CalamineWorkbook
            wb = CalamineWorkbook.from_filelike(io.BytesIO(contenido))
            filas = []
            for n in wb.sheet_names:
                filas += [list(r) for r in wb.get_sheet_by_name(n).to_python(skip_empty_area=False)]
                filas.append([])
            return filas
        except ImportError:
            if ext == ".xls":
                raise ErrorAviso("El lector de Excel viejo (.xls) todavía no está instalado en el servidor: "
                                 "abrilo y guardalo como .xlsx, o esperá a la próxima actualización")
            from openpyxl import load_workbook
            wb = load_workbook(io.BytesIO(contenido), data_only=True, read_only=True)
            return [list(r) for ws in wb.worksheets for r in ws.iter_rows(values_only=True)]
    if ext == ".csv":
        import csv
        t = contenido.decode("utf-8-sig", "replace")
        return [r for r in csv.reader(io.StringIO(t), delimiter=";" if t.count(";") > t.count(",") else ",")]
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            raise ErrorAviso("El lector de PDF todavía no está instalado en el servidor")
        texto = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(contenido)).pages[:30])
        return filas_de_texto(texto)
    if ext in (".jpg", ".jpeg", ".png", ".webp", ".gif") or (mime or "").startswith("image/"):
        try:
            return filas_de_texto(carga_libre.leer_imagen(contenido, mime))
        except carga_libre.ErrorCarga as e:
            raise ErrorAviso(str(e))
    if ext in (".txt", "") or (mime or "").startswith("text/"):
        return filas_de_texto(contenido.decode("utf-8-sig", "replace"))
    raise ErrorAviso(f"No sé leer archivos {ext or 'sin extensión'}: mandá Excel, PDF, foto o el texto")


def filas_de_texto(texto: str) -> list[list]:
    """Texto (WhatsApp, PDF, foto transcripta) a filas: separa por tabulador, | o 2+ espacios; si el renglón es una sola
    tira, separa fecha, números y texto."""
    out = []
    for r in (texto or "").splitlines():
        r = carga_libre._WA.sub("", r).strip()
        if not r:
            out.append([])
            continue
        partes = [p.strip() for p in re.split(r"\t|\s*\|\s*|\s{2,}", r) if p.strip()]
        if len(partes) <= 2:
            partes = re.findall(r"\d{1,2}/\d{1,2}/\d{2,4}|\$?\s?\d[\d.,]*|[^\d$]+?(?=\s+\$?\d|\s*$)", r)
            partes = [p.strip() for p in partes if p.strip()]
        out.append(partes)
    return out


# ------------------------------------------------------------------ grilla -> renglones
def _titulos(fila: list) -> dict | None:
    cols = {}
    for i, v in enumerate(fila):
        t = _sin_acentos(_txt(v)).lower()
        if not t or len(t) > 25:
            continue
        for k, pat in _TITULOS.items():
            if k not in cols and re.search(pat, t):
                cols[k] = i
                break
    return cols if {"producto", "bultos"} <= set(cols) or {"producto", "precio"} <= set(cols) else None


def _puestero_en(textos: list[str]) -> str:
    """Renglón que nombra al cliente/puestero: "Cliente: X" o un nombre solo (con un número de cuenta, a lo sumo)."""
    j = " ".join(textos)
    m = re.match(r"(?i)\s*(cliente|puestero|consignatario|señor(es)?|sr\.?)\s*:?\s*(.+)", j)
    if m and _es_producto(m[3]):
        return re.sub(r"\*+", "", m[3]).strip()
    return ""


def _nombre_puestero(celda: str, nombres: list, actual: str) -> str:
    t = set(_sin_acentos(re.sub(r"\*+", "", celda)).upper().split())
    if actual and t and t == set(_sin_acentos(actual).upper().split()):
        return actual
    for n, palabras in nombres:
        if palabras and t and (palabras <= t or t <= palabras) and len(t) >= 2:
            return n
    return ""


def renglones(filas: list[list], puesteros: list[str] | None = None) -> dict:
    """Devuelve {"proveedor", "puesteros": [...], "renglones": [...], "descartados": n}."""
    proveedor, puestero, comp, cols = "", "", "", None
    out, descartados = [], 0
    nombres = [(p, set(_sin_acentos(p).upper().split())) for p in (puesteros or []) if p]
    for i, f in enumerate(filas or []):
        celdas = [_txt(v) for v in f]
        textos = [c for c in celdas if c]
        if not textos:
            continue
        if i < 4 and not out and _es_producto(textos[0]) and len(textos) <= 2 and not _titulos(f) \
                and not any(numero(v) is not None for v in f) \
                and not re.match(r"(?i)cliente|reporte|fecha|listado", textos[0]):
            n = _nombre_puestero(textos[0], nombres, "")
            if n:                                                     # arriba de todo, el nombre del puestero
                puestero = n
                continue
            if not proveedor:
                proveedor = textos[0]
                continue
        t = _titulos(f)
        if t and not any(fecha(v) for v in f):
            cols = t
            continue
        if re.match(r"(?i)\s*(sub)?total\b", textos[0]) or any(re.match(r"(?i)total\b", c) for c in textos[:2]):
            continue
        p = _puestero_en(textos)
        if p:
            puestero = p
            continue
        if _NP.match(textos[0]):                                       # "NP" | 10001 | fecha  -> agrupador
            nums = [c for c in textos[1:] if re.fullmatch(r"\d+", c.replace(".", ""))]
            if nums:
                comp = f"{textos[0].upper()} {nums[0]}"
                continue
        fechas = [fecha(v) for v in f if fecha(v)]
        if cols:
            g = lambda k: f[cols[k]] if k in cols and cols[k] < len(f) else None   # noqa: E731
            prod = _txt(g("producto"))
            bultos = numero(g("bultos"))
            precio = numero(g("precio"))
            fch = fecha(g("fecha")) if "fecha" in cols else (fechas[0] if fechas else "")
            cmp_ = _txt(g("comprobante")) if "comprobante" in cols else ""
        else:
            prods = []
            for c in celdas:
                if not _es_producto(c) or _GUIA.fullmatch(c.strip()):
                    continue
                n = _nombre_puestero(c, nombres, puestero)
                if n:                                                 # la columna del puestero no es producto
                    puestero = n
                    continue
                prods.append(c)
            prod = " ".join(prods) if len(prods) <= 3 else max(prods, key=len)
            nums = [n for n in (numero(v) for v in f if not fecha(v)) if n is not None]
            nums_fin = [n for n in (numero(v) for v in f[-4:] if not fecha(v)) if n is not None]
            if len(nums_fin) == 1:                                    # un solo número: bultos si es entero chico
                n = nums_fin[0]
                bultos, precio = (n, None) if n.is_integer() and 0 < n < 5000 else (None, n)
            else:
                precio = max(nums_fin) if nums_fin else None
                ent = [n for n in nums_fin if n != precio and n.is_integer() and 0 < n < 5000]
                bultos = ent[-1] if ent else None
            fch = fechas[0] if fechas else ""
            g_ = [m for c in celdas for m in _GUIA.findall(c)]
            cmp_ = g_[0] if g_ else ""
            if all(re.search("|".join(_TITULOS.values()), _sin_acentos(c).lower()) and len(c) < 25 for c in textos):
                continue                                              # títulos sueltos ("Cantidad | Precio")
            if prod and not fechas and len(textos) <= 2 and not cmp_:
                # un nombre solo en el renglón (con su número de cuenta, a lo sumo): cambia el puestero
                puestero = re.sub(r"\*+", "", prod).strip()
                continue
            if not prod and len(textos) <= 2 and not nums:
                # un nombre solo en el renglón: cambia el puestero (como "PEREZ JUAN**  1234")
                puestero = re.sub(r"\*+", "", textos[0]).strip()
                continue
        if not prod or (bultos is None and precio is None):
            if prod and not fechas and len(textos) <= 2 and _es_producto(textos[0]) and not cols:
                puestero = re.sub(r"\*+", "", textos[0]).strip()
            else:
                descartados += 1
            continue
        if not fch and not bultos:
            descartados += 1
            continue
        prod = _limpiar_producto(prod)
        if nombres:                                                   # el puestero del renglón, si se nombra en él
            for n, palabras in nombres:
                if palabras and palabras <= set(_sin_acentos(" ".join(textos)).upper().split()):
                    puestero = n
        out.append({"fecha": fch, "puestero": puestero, "producto": prod, "origen": origen(prod),
                    "kg_bulto": kg_bulto(prod), "bultos": bultos, "precio": precio,
                    "importe": round((bultos or 0) * (precio or 0), 2), "comprobante": cmp_ or comp,
                    "aviso": ", ".join(a for a, falta in (("sin fecha", not fch), ("sin cantidad", bultos is None),
                                                         ("sin precio", precio is None)) if falta)})
    ps = sorted({r["puestero"] for r in out if r["puestero"]})
    return {"proveedor": proveedor, "puesteros": ps, "renglones": out, "descartados": descartados}


def duplicados(rs: list[dict]) -> list[dict]:
    """Marca renglones repetidos exactos (mismo comprobante, producto, fecha, bultos y precio)."""
    vistos = set()
    for r in rs:
        k = (r["comprobante"], r["producto"], r["fecha"], r["bultos"], r["precio"], r["puestero"])
        if k in vistos and r["comprobante"]:
            r["aviso"] = ", ".join(x for x in (r["aviso"], "¿repetido?") if x)
        vistos.add(k)
    return rs


# ------------------------------------------------------------------ IA (respaldo)
def leer_con_ia(filas: list[list]) -> dict:
    """Respaldo: le pasa la planilla como texto al lector con IA y pide los renglones en JSON. Se usa solo si el lector
    común no sacó nada. Lo que devuelve pasa por las mismas cuentas y avisos."""
    try:
        clave = open(carga_libre.CLAVE_IMAGENES, encoding="utf-8").read().strip()
    except OSError:
        raise ErrorAviso("No pude leer el archivo y el lector con IA no está habilitado en el servidor")
    texto = "\n".join("\t".join(_txt(v) for v in f) for f in filas[:400])[:60_000]
    pedido = ("Es un aviso de mercadería que un proveedor de frutas y verduras le manda a un puestero del mercado (para "
              "liquidar en consignación). Devolvé SOLO un JSON: {\"proveedor\": str, \"renglones\": [{\"fecha\": \"AAAA-MM-DD\", "
              "\"puestero\": str, \"producto\": str, \"bultos\": número, \"precio\": número, \"comprobante\": str}]}. "
              "Un renglón por producto enviado; salteá totales y subtotales; si no hay un dato, null.\n\n" + texto)
    cuerpo = {"model": "claude-haiku-5-5", "max_tokens": 8000, "messages": [{"role": "user", "content": pedido}]}
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(cuerpo).encode(),
                                 headers={"x-api-key": clave, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            d = json.load(r)
        t = "".join(b.get("text", "") for b in d.get("content") or [] if b.get("type") == "text")
        j = json.loads(t[t.find("{"): t.rfind("}") + 1])
    except Exception as e:
        raise ErrorAviso(f"El lector con IA no pudo leer el archivo: {e}")
    out = []
    for r in j.get("renglones") or []:
        prod = _limpiar_producto(str(r.get("producto") or ""))
        b, p = numero(r.get("bultos")), numero(r.get("precio"))
        if not prod:
            continue
        out.append({"fecha": fecha(r.get("fecha")), "puestero": str(r.get("puestero") or ""), "producto": prod,
                    "origen": origen(prod), "kg_bulto": kg_bulto(prod), "bultos": b, "precio": p,
                    "importe": round((b or 0) * (p or 0), 2), "comprobante": str(r.get("comprobante") or ""),
                    "aviso": "leído con IA: revisar"})
    return {"proveedor": str(j.get("proveedor") or ""), "puesteros": sorted({r["puestero"] for r in out if r["puestero"]}),
            "renglones": out, "descartados": 0}


def leer(nombre: str, contenido: bytes, mime: str = "", puesteros: list[str] | None = None, ia: bool = True) -> dict:
    """Planillas: lector común (y la IA solo si no sacó nada). Texto, WhatsApp, PDF y fotos: primero la IA (escriben
    como quieren: "le mandé 40 cajones de tomate a 18000"), y si no está habilitada, el lector común con aviso."""
    filas = grilla(nombre, contenido, mime)
    planilla = os.path.splitext(nombre or "")[1].lower() in (".xls", ".xlsx", ".xlsm", ".ods", ".csv")
    r = None
    if ia and not planilla:
        try:
            r = leer_con_ia(filas)
        except ErrorAviso:
            r = None
    if r is None:
        r = renglones(filas, puesteros)
        if not planilla:
            for x in r["renglones"]:
                x["aviso"] = ", ".join(a for a in (x["aviso"], "texto libre: revisar") if a)
    if not r["renglones"] and ia and planilla:
        r = leer_con_ia(filas)
    r["renglones"] = duplicados(r["renglones"])
    r["archivo"] = nombre
    return r


def asignar(nombre: str, puesteros: dict[str, str]) -> str:
    """CUIT del puestero cuyo nombre coincide (todas las palabras del más corto están en el otro)."""
    a = set(_sin_acentos(nombre).upper().replace(",", " ").split()) - {"SA", "SRL", "S.A.", "S.R.L."}
    mejor = ""
    for cuit, razon in puesteros.items():
        b = set(_sin_acentos(razon).upper().replace(",", " ").split()) - {"SA", "SRL", "S.A.", "S.R.L."}
        if a and b and (a <= b or b <= a or len(a & b) >= 2):
            if mejor:
                return ""                                             # ambiguo
            mejor = cuit
    return mejor


# ------------------------------------------------------------------ guardado (por puestero)
def _base() -> str:
    from . import puesto
    return os.path.join(puesto.BASE, "avisos")


def borrador_guardar(r: dict) -> str:
    """Lo leído queda a la espera de que el facturista lo revise (vista previa)."""
    import secrets
    tok = secrets.token_hex(8)
    os.makedirs(os.path.join(_base(), "_borradores"), exist_ok=True)
    with open(os.path.join(_base(), "_borradores", f"{tok}.json"), "w", encoding="utf-8") as fh:
        json.dump(r, fh, ensure_ascii=False)
    return tok


def borrador(tok: str) -> dict | None:
    if not re.fullmatch(r"[0-9a-f]{16}", tok or ""):
        return None
    try:
        with open(os.path.join(_base(), "_borradores", f"{tok}.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def guardar(cuit: str, proveedor: str, rs: list[dict], archivo: str, por: str) -> int:
    """Agrega los renglones al puestero; los que ya estaban (mismo proveedor, comprobante, producto, fecha, bultos y
    precio) no se duplican. Devuelve cuántos renglones nuevos quedaron."""
    if not re.fullmatch(r"\d{11}", cuit or ""):
        raise ErrorAviso("CUIT inválido")
    if not (proveedor or "").strip():
        raise ErrorAviso("Falta el proveedor")
    previos = {(x["proveedor"], x["comprobante"], x["producto"], x["fecha"], x["bultos"], x["precio"]) for x in lista(cuit)}
    nuevos = []
    for r in rs:
        k = (proveedor, r.get("comprobante") or "", r["producto"], r.get("fecha") or "", r.get("bultos"), r.get("precio"))
        if k in previos:
            continue
        previos.add(k)
        nuevos.append({**r, "proveedor": proveedor})
    if nuevos:
        carpeta = os.path.join(_base(), cuit)
        os.makedirs(carpeta, exist_ok=True)
        ahora = dt.datetime.now()
        with open(os.path.join(carpeta, f"{ahora:%Y%m%d_%H%M%S}_{len(os.listdir(carpeta))}.json"), "w", encoding="utf-8") as fh:
            json.dump({"fecha": ahora.isoformat(timespec="seconds"), "por": por, "archivo": archivo, "proveedor": proveedor,
                       "renglones": nuevos}, fh, ensure_ascii=False, indent=1)
    return len(nuevos)


def lista(cuit: str) -> list[dict]:
    import glob
    out = []
    for r in sorted(glob.glob(os.path.join(_base(), cuit, "*.json"))):
        try:
            with open(r, encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            continue
        out += [{**x, "proveedor": x.get("proveedor") or d.get("proveedor", ""), "cargado": d.get("fecha", ""),
                 "archivo": d.get("archivo", "")} for x in d.get("renglones") or []]
    return sorted(out, key=lambda x: (x.get("fecha") or "", x["producto"]))


def resumen(cuit: str) -> dict:
    """Por proveedor: bultos, kilos (si la descripción los dice) e importe a liquidar (bultos x precio)."""
    prov: dict = {}
    for x in lista(cuit):
        p = prov.setdefault(x["proveedor"], {"renglones": 0, "bultos": 0.0, "kilos": 0.0, "importe": 0.0, "desde": "", "hasta": ""})
        p["renglones"] += 1
        p["bultos"] += x.get("bultos") or 0
        p["kilos"] += (x.get("bultos") or 0) * (x.get("kg_bulto") or 0)
        p["importe"] = round(p["importe"] + (x.get("importe") or 0), 2)
        f = x.get("fecha") or ""
        if f:
            p["desde"] = min(p["desde"] or f, f)
            p["hasta"] = max(p["hasta"], f)
    return dict(sorted(prov.items()))


# ------------------------------------------------------------------ borrador del líquido producto
IVA = 0.105                   # frutas y hortalizas: 10,5 % (la venta y la comisión)
ALIAS = {"PINA": "Ananá", "ANANA": "Ananá", "PLATANO": "Banana", "MANDARINA": "Mandarina", "PAPA": "Papa", "ZAPALLO": "Zapallo anco",
         "MORRON": "Morrón", "PIMIENTO": "Morrón", "CHAMPINON": "Champiñón", "HONGO": "Champiñón"}


def producto_base(descripcion: str, productos: list[dict]) -> dict | None:
    """El producto de la tabla de depreciación que corresponde a la descripción del proveedor (por la primera palabra
    que coincide: "BANANA BOLIVIA INGAVI CAJA 20 KG" -> Banana; "PIÑA ECUADOR" -> Ananá)."""
    palabras = re.sub(r"[^A-Z ]", " ", _sin_acentos(descripcion).upper()).split()
    por_nombre = {_sin_acentos(p["producto"]).upper(): p for p in productos}
    for w in palabras[:4]:
        if w in por_nombre:
            return por_nombre[w]
        if w in ALIAS:
            return por_nombre.get(_sin_acentos(ALIAS[w]).upper())
        if w.endswith("S") and w[:-1] in por_nombre:
            return por_nombre[w[:-1]]
    t = " ".join(palabras)
    for n, p in por_nombre.items():                                   # "CEBOLLA DE VERDEO", "ZAPALLO ANCO"
        if " " in n and n in t:
            return p
    return None


def precio_estimado(sugerido: float | None, base: dict | None, horas: float) -> float | None:
    """Precio de venta estimado: el sugerido por el proveedor, menos la baja por hora del producto (tabla del puestero)
    por las horas que pasaron desde que entró. Nunca sube; no baja de cero."""
    if sugerido is None:
        return None
    if not base:
        return round(sugerido, 2)
    return round(sugerido * max(0.0, 1 - (base.get("baja_hora") or 0) * max(0.0, horas)), 2)


def borrador_lp(cuit: str, proveedor: str, desde: str = "", hasta: str = "", horas: float = 12,
                ajustes: dict | None = None) -> dict:
    """Borrador del líquido producto de un proveedor para un período. Por renglón: bultos, precio sugerido, precio de
    venta estimado (depreciación) o el que cargue el facturista (`ajustes`: índice -> precio), bruto. Abajo: comisión
    del puestero y neto. NO emite: es para revisar."""
    from . import puesto
    prods = puesto.productos(cuit)
    com = puesto.puestero(cuit).get("comision")
    ajustes = ajustes or {}
    filas = []
    for i, x in enumerate(r for r in lista(cuit) if r["proveedor"] == proveedor
                          and (not desde or (r.get("fecha") or "") >= desde) and (not hasta or (r.get("fecha") or "") <= hasta)):
        base = producto_base(x["producto"], prods)
        est = precio_estimado(x.get("precio"), base, horas)
        venta = ajustes.get(i, est)
        filas.append({**x, "i": i, "base": (base or {}).get("producto", ""), "baja_hora": (base or {}).get("baja_hora"),
                      "estimado": est, "venta": venta, "bruto": round((x.get("bultos") or 0) * (venta or 0), 2),
                      "sugerido_total": round((x.get("bultos") or 0) * (x.get("precio") or 0), 2)})
    # 12/12/2026 (Gaby): frutas y verduras van al 10,5 %, y la comisión también ("lo accesorio sigue la suerte de lo
    # principal"). Neto al proveedor = (bruto − comisión) × 1,105 — la misma cuenta con la que Tropical arma su precio.
    bruto = round(sum(f["bruto"] for f in filas), 2)
    iva_venta = round(bruto * IVA, 2)
    comision = round(bruto * com, 2) if com is not None else None
    iva_com = round(comision * IVA, 2) if comision is not None else None
    neto = round(bruto + iva_venta - comision - iva_com, 2) if comision is not None else None
    return {"proveedor": proveedor, "desde": desde, "hasta": hasta, "horas": horas, "filas": filas, "bruto": bruto,
            "sugerido": round(sum(f["sugerido_total"] for f in filas), 2), "comision_pct": com, "comision": comision,
            "iva_pct": IVA, "iva_venta": iva_venta, "iva_comision": iva_com, "neto": neto,
            "sin_tabla": sorted({f["producto"] for f in filas if not f["base"]})}


def leer_acreditaciones(filas: list[list], cuenta_defecto: str = "") -> list[dict]:
    """Extracto o listado de acreditaciones en cualquier formato: por renglón, la fecha y el importe (el número más
    grande que no es fecha); la cuenta, del texto del renglón si dice banco/billetera, si no la que se indique.
    Débitos (con signo menos) y totales se saltean."""
    out = []
    for f in filas or []:
        celdas = [_txt(v) for v in f]
        if not any(celdas) or any(re.match(r"(?i)\s*(sub)?total|saldo", c) for c in celdas[:2]):
            continue
        fe = next((fecha(v) for v in f if fecha(v)), "")
        nums = [n for n in (numero(v) for v in f if not fecha(v)) if n is not None]
        if not fe or not nums or max(nums) <= 0:
            continue
        txt = " ".join(c for c in celdas if _es_producto(c))
        m = re.search(r"(?i)(mercado\s*pago|naranja|ual[aá]|brubank|galicia|santander|macro|naci[oó]n|provincia|bbva|"
                      r"icbc|credicoop|hsbc|patagonia|supervielle|ciudad|comafi|cuenta\s*\S*|cvu|cbu\s*\d*)", txt)
        out.append({"fecha": fe, "importe": max(nums), "cuenta": cuenta_defecto or (m[1].strip().title() if m and not re.match(r"(?i)cuenta|cvu|cbu", m[1]) else txt[:40]),
                    "detalle": txt[:80]})
    return out
