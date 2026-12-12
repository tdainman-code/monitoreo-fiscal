"""Repositorio de actas por persona jurídica y fideicomiso (Gaby, 12/12/2026).

  · Datos societarios de cada sociedad: tipo (S.A., S.R.L., S.A.S., fideicomiso), sede, cierre de ejercicio,
    autoridades con su vencimiento de mandato y socios con sus acciones / cuotas.
  · Modelos por tipo, armados sobre los modelos que usa el estudio (Gaby mandó ~30 actas reales el 12/12/2026; acá
    van solo los textos genéricos, sin datos de clientes): aprobación de estados contables, honorarios, designación de
    autoridades, aceptación de cargos, aumento de capital (con anexo), préstamo de socios, compensación de préstamos,
    compra / venta de inmueble, firma digital, poder, y libre.
  · Historial: borrador → firmada → transcripta, con el escaneo de la firmada.
  · Recordatorios: falta el acta del balance (art. 234 LGS: dentro de los 4 meses del cierre), vence el mandato de las
    autoridades, borradores sin firmar y firmadas sin transcribir.
  · Borrador sugerido con los datos del balance: resultado del ejercicio → 5 % a Reserva Legal hasta el 20 % del
    capital (art. 70 LGS) y el resto según lo que se decida.

Los datos quedan en ROBOTS_WEB_DATOS/actas/<cuit>.json; los escaneos, en ROBOTS_WEB_DATOS/actas/<cuit>/.
"""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import re
import uuid

BASE = os.path.join(os.environ.get("ROBOTS_WEB_DATOS", "/var/lib/robots-web"), "actas")
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]
TIPOS_SOCIEDAD = ("S.A.", "S.R.L.", "S.A.S.", "Fideicomiso", "Otra")
ESTADOS = ("borrador", "firmada", "transcripta", "anulada")
EXT_ESCANEO = (".pdf", ".jpg", ".jpeg", ".png", ".doc", ".docx")
DIAS_ACTA_BALANCE = 120          # 4 meses del cierre (art. 234 LGS)
DIAS_AVISO_MANDATO = 120         # Gaby 12/12/2026: avisar el vencimiento de las autoridades meses antes


class ErrorActas(Exception):
    pass


# ------------------------------------------------------------------ números y fechas en letras
_U = ["cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez", "once", "doce", "trece",
      "catorce", "quince", "dieciséis", "diecisiete", "dieciocho", "diecinueve", "veinte", "veintiuno", "veintidós",
      "veintitrés", "veinticuatro", "veinticinco", "veintiséis", "veintisiete", "veintiocho", "veintinueve"]
_D = ["", "", "", "treinta", "cuarenta", "cincuenta", "sesenta", "setenta", "ochenta", "noventa"]
_C = ["", "ciento", "doscientos", "trescientos", "cuatrocientos", "quinientos", "seiscientos", "setecientos",
      "ochocientos", "novecientos"]


def _menor_mil(n: int) -> str:
    if n == 100:
        return "cien"
    c, r = divmod(n, 100)
    out = [_C[c]] if c else []
    if r:
        if r < 30:
            out.append(_U[r])
        else:
            d, u = divmod(r, 10)
            out.append(_D[d] + (f" y {_U[u]}" if u else ""))
    return " ".join(out)


def en_letras(n: float) -> str:
    """2400000 → 'dos millones cuatrocientos mil'. Con centavos: '… con 50/100'."""
    entero = int(round(n * 100)) // 100
    cent = int(round(n * 100)) % 100
    if entero == 0:
        txt = "cero"
    else:
        partes = []
        mm, resto = divmod(entero, 1_000_000)
        miles, uni = divmod(resto, 1000)
        if mm:
            partes.append("un millón" if mm == 1 else en_letras(mm).replace("uno", "un") + " millones")
        if miles:
            partes.append("mil" if miles == 1 else _menor_mil(miles).replace("uno", "un").replace("veintiun", "veintiún") + " mil")
        if uni:
            partes.append(_menor_mil(uni))
        txt = " ".join(partes)
    return txt + (f" con {cent:02d}/100" if cent else "")


def _apocope(t: str) -> str:
    """'veintiuno' → 'veintiún', 'uno' → 'un' delante de la moneda (pesos veintiún mil… / pesos un)."""
    return re.sub(r"veintiuno$", "veintiún", re.sub(r"(?<!veinti)uno$", "un", t))


def pesos(n: float, moneda: str = "PES") -> str:
    """'pesos dos millones cuatrocientos mil ($ 2.400.000.-)' o 'USD 32.000 (dólares estadounidenses treinta y dos mil)'."""
    num = f"{n:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".").replace(",00", "")
    if moneda == "DOL":
        return f"USD {num} (dólares estadounidenses {_apocope(en_letras(n)) if n == int(n) else en_letras(n)})"
    letras = _apocope(en_letras(n)) if n == int(n) else en_letras(n)
    return f"pesos {letras} ($ {num}.-)"


def _num(t) -> float:
    if isinstance(t, (int, float)):
        return float(t)
    t = re.sub(r"[^\d,.\-]", "", str(t or ""))
    if not t:
        return 0.0
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    elif t.count(".") > 1 or re.fullmatch(r"-?\d{1,3}(\.\d{3})+", t):
        t = t.replace(".", "")
    try:
        return float(t)
    except ValueError:
        return 0.0


def _ar(n: float, dec: int = 2) -> str:
    """1234567.5 → '1.234.567,50'; sin decimales si son ,00."""
    t = f"{n:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return t[:-3] if dec and t.endswith(",00") else t


def fecha_acta(d: dt.date) -> str:
    return f"a los {d.day} días del mes de {MESES[d.month - 1].capitalize()} de {d.year}"


def fecha_larga(d: dt.date) -> str:
    return f"{d.day} de {MESES[d.month - 1].capitalize()} de {d.year}"


def _fecha(t, defecto: dt.date | None = None) -> dt.date | None:
    if isinstance(t, dt.date):
        return t
    t = str(t or "").strip()
    for f in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return dt.datetime.strptime(t, f).date()
        except ValueError:
            pass
    return defecto


# ------------------------------------------------------------------ datos por sociedad
def _ruta(cuit: str) -> str:
    if not re.fullmatch(r"\d{11}", cuit or ""):
        raise ErrorActas("CUIT inválido")
    return os.path.join(BASE, f"{cuit}.json")


def leer(cuit: str) -> dict:
    try:
        with open(_ruta(cuit), encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        d = {}
    s = d.setdefault("sociedad", {})
    s.setdefault("tipo", "")
    s.setdefault("denominacion", "")
    s.setdefault("sede", "")
    s.setdefault("ciudad", "Ciudad Autónoma de Buenos Aires")
    s.setdefault("cierre", "")             # dd/mm del cierre de ejercicio
    s.setdefault("autoridades", [])        # [{"cargo", "nombre", "dni"}]
    s.setdefault("mandato_vence", "")      # aaaa-mm-dd
    s.setdefault("socios", [])             # [{"nombre", "dni", "cantidad", "valor"}]
    s.setdefault("mandato_ejercicios", "")  # duración del mandato según el estatuto ("3"; "indeterminado")
    s.setdefault("designacion_fecha", "")  # aaaa-mm-dd de la última designación de autoridades
    s.setdefault("documentos", [])         # estatuto y modificaciones: [{"archivo", "tipo", "fecha", "ejercicios", "fragmento"}]
    s.setdefault("balances", {})           # {cierre aaaa-mm-dd: {"resultado", "patrimonio_neto", "capital", "archivo", "subido"}}
    d.setdefault("actas", [])
    return d


def guardar(cuit: str, d: dict) -> None:
    os.makedirs(BASE, exist_ok=True)
    tmp = _ruta(cuit) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, _ruta(cuit))


def es_sa(s: dict) -> bool:
    return s.get("tipo") in ("S.A.", "S.A.S.")


def unidad(s: dict) -> str:
    return "Acciones" if es_sa(s) else "Cuotas Sociales"


def socios_calc(s: dict) -> list[dict]:
    out = []
    tot = sum(_num(x.get("cantidad")) * (_num(x.get("valor")) or 1) for x in s.get("socios") or [])
    for x in s.get("socios") or []:
        cant, val = _num(x.get("cantidad")), _num(x.get("valor")) or 1
        out.append({**x, "cantidad": cant, "valor": val, "capital": cant * val,
                    "porcentaje": round(cant * val * 100 / tot, 2) if tot else 0})
    return out


def capital(s: dict) -> float:
    return sum(x["capital"] for x in socios_calc(s))


def presidente(s: dict) -> str:
    a = s.get("autoridades") or []
    p = next((x for x in a if re.search(r"presid|gerente|administrador|fiduciari", x.get("cargo") or "", re.I)), None)
    return (p or (a[0] if a else {})).get("nombre") or (s.get("socios") or [{}])[0].get("nombre", "") or "_______"


def guardar_sociedad(cuit: str, form: dict) -> None:
    d = leer(cuit)
    s = d["sociedad"]
    for k in ("tipo", "denominacion", "sede", "ciudad", "cierre", "mandato_vence", "mandato_ejercicios", "designacion_fecha"):
        if k in form:
            s[k] = str(form.get(k) or "").strip()[:200]
    if s["tipo"] and s["tipo"] not in TIPOS_SOCIEDAD:
        raise ErrorActas("Tipo de sociedad inválido")
    if s["cierre"] and not re.fullmatch(r"\d{1,2}/\d{1,2}", s["cierre"]):
        raise ErrorActas("El cierre de ejercicio va como día/mes (por ejemplo 31/12)")
    if s["mandato_vence"] and not _fecha(s["mandato_vence"]):
        raise ErrorActas("Fecha de vencimiento del mandato inválida")
    if s["designacion_fecha"] and not _fecha(s["designacion_fecha"]):
        raise ErrorActas("Fecha de la última designación inválida")
    if s["mandato_ejercicios"] and not re.fullmatch(r"\d{1,2}|indeterminado", s["mandato_ejercicios"].lower()):
        raise ErrorActas("Duración del mandato: cantidad de ejercicios (por ejemplo 3) o «indeterminado»")
    for lista, campos in (("autoridades", ("cargo", "nombre", "dni")), ("socios", ("nombre", "dni", "cantidad", "valor"))):
        filas = []
        for i in range(40):
            f = {c: str(form.get(f"{lista}-{i}-{c}") or "").strip()[:120] for c in campos}
            if f.get("nombre"):
                filas.append(f)
        if any(k.startswith(f"{lista}-") for k in form):
            s[lista] = filas
    guardar(cuit, d)


# ------------------------------------------------------------------ estatuto, modificaciones y balance (Gaby 12/12/2026)
_NUM_LETRA = {"un": 1, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9,
              "diez": 10}


def texto_documento(nombre: str, contenido: bytes) -> str:
    """Texto de un PDF, Word (.docx), Excel (.xlsx) o .txt."""
    ext = os.path.splitext(nombre or "")[1].lower()
    try:
        if ext == ".pdf":
            from pypdf import PdfReader
            return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(contenido)).pages[:80])
        if ext == ".docx":
            from docx import Document
            doc = Document(io.BytesIO(contenido))
            lineas = [p.text for p in doc.paragraphs]
            for t in doc.tables:
                for r in t.rows:
                    lineas.append(" | ".join(c.text.strip() for c in r.cells))
            return "\n".join(lineas)
        if ext in (".xlsx", ".xlsm"):
            from openpyxl import load_workbook
            wb = load_workbook(io.BytesIO(contenido), data_only=True, read_only=True)
            return "\n".join(" | ".join("" if v is None else str(v) for v in r)
                             for ws in wb.worksheets for r in ws.iter_rows(values_only=True) if any(v is not None for v in r))
        if ext == ".txt":
            return contenido.decode("utf-8", "replace")
    except ImportError:
        raise ErrorActas("El lector de ese tipo de archivo todavía no está instalado en el servidor")
    except Exception as e:
        raise ErrorActas(f"No se pudo leer el archivo: {e}")
    raise ErrorActas("Subilo en PDF, Word (.docx) o Excel (.xlsx). Los .doc viejos: abrilos en Word y guardalos como .docx")


def leer_mandato(texto: str) -> dict:
    """Duración del mandato de las autoridades según el estatuto: {'ejercicios': 3} / {'indeterminado': True} / {}."""
    t = re.sub(r"\s+", " ", texto or "")
    pat = (r"(?:duran?|durar[aá]n?|permanecer[aá]n?|ser[aá]n? (?:elegidos|designados))[^.]{0,120}?"
           r"(?:t[eé]rmino de |por |en sus (?:funciones|cargos) )?(?P<n>\d{1,2}|un|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez)"
           r"(?: \(\d+\))? ejercicios?")
    m = re.search(pat, t, re.I)
    if m:
        n = m["n"].lower()
        return {"ejercicios": int(n) if n.isdigit() else _NUM_LETRA[n], "fragmento": m[0][:300]}
    m = re.search(r"[^.]{0,160}(?:tiempo indeterminado|plazo de duraci[oó]n de la sociedad|por todo el t[eé]rmino de "
                  r"(?:duraci[oó]n|vigencia) de la sociedad)[^.]{0,80}", t, re.I)
    if m and re.search(r"gerent|administra|director|cargo", m[0], re.I):
        return {"indeterminado": True, "fragmento": m[0].strip()[:300]}
    return {}


_ETIQ_BALANCE = {
    "resultado": r"resultado (?:neto |final )?del ejercicio|ganancia \(?p[eé]rdida\)? (?:neta )?del ejercicio|"
                 r"(?:ganancia|p[eé]rdida|utilidad) (?:neta )?del ejercicio|resultado final",
    "patrimonio_neto": r"total (?:del )?patrimonio neto|patrimonio neto total|total p\.? ?n\.?$",
    "capital": r"^\s*capital(?: social| suscripto| suscrito)?\s*$",
}


def _importe_celda(t: str) -> float | None:
    t = str(t or "").strip()
    neg = t.startswith("(") and t.endswith(")") or t.startswith("-")
    t2 = re.sub(r"[^\d.,]", "", t)
    if not re.search(r"\d", t2):
        return None
    v = _num(t2)
    return -v if neg else v


def leer_balance(texto: str) -> dict:
    """Resultado del ejercicio, patrimonio neto y capital de un balance en Excel o Word (primer importe a la derecha de la
    etiqueta: la columna del ejercicio actual)."""
    out = {}
    for linea in (texto or "").splitlines():
        celdas = [c.strip() for c in re.split(r"\s*\|\s*|\t|\s{3,}|\.{4,}", linea) if c.strip()]
        for i, c in enumerate(celdas):
            for k, pat in _ETIQ_BALANCE.items():
                if k in out or not re.search(pat, c, re.I):
                    continue
                for v in celdas[i + 1:]:
                    n = _importe_celda(v)
                    if n is not None and (abs(n) >= 1 or k != "capital"):
                        out[k] = round(n, 2)
                        break
    return out


def subir_documento(cuit: str, tipo_doc: str, nombre: str, contenido: bytes, por: str, cierre: str = "") -> dict:
    """Estatuto / modificación: guarda el archivo y lee la duración del mandato. Balance: lee resultado y patrimonio."""
    if tipo_doc not in ("estatuto", "modificacion", "balance"):
        raise ErrorActas("Tipo de documento inválido")
    if not contenido or len(contenido) > 25_000_000:
        raise ErrorActas("Archivo vacío o de más de 25 MB")
    ext = os.path.splitext(nombre or "")[1].lower()
    if ext not in (".pdf", ".docx", ".xlsx", ".xlsm", ".txt"):
        raise ErrorActas("Subilo en PDF, Word (.docx) o Excel (.xlsx). Los .doc viejos: abrilos en Word y guardalos como .docx")
    texto = texto_documento(nombre, contenido)
    d = leer(cuit)
    s = d["sociedad"]
    carpeta = os.path.join(BASE, cuit)
    os.makedirs(carpeta, exist_ok=True)
    hoy = dt.date.today()
    arch = f"{hoy.isoformat()}_{tipo_doc}_{uuid.uuid4().hex[:6]}{ext}"
    with open(os.path.join(carpeta, arch), "wb") as fh:
        fh.write(contenido)
    if tipo_doc == "balance":
        c = _fecha(cierre) or ultimo_cierre(s, hoy)
        if not c:
            raise ErrorActas("Falta la fecha de cierre del ejercicio del balance")
        datos = leer_balance(texto)
        s["balances"][c.isoformat()] = {**datos, "archivo": arch, "subido": hoy.isoformat(), "por": por}
        guardar(cuit, d)
        return {"tipo": "balance", "cierre": c.isoformat(), **datos}
    m = leer_mandato(texto)
    doc = {"archivo": arch, "tipo": tipo_doc, "fecha": hoy.isoformat(), "por": por, "nombre": (nombre or "")[:120], **m}
    s["documentos"].append(doc)
    if m.get("ejercicios"):           # la última modificación manda
        s["mandato_ejercicios"] = str(m["ejercicios"])
    elif m.get("indeterminado"):
        s["mandato_ejercicios"] = "indeterminado"
    guardar(cuit, d)
    return doc


def designacion(d: dict) -> dt.date | None:
    """Fecha de la última designación de autoridades: la del acta más nueva de autoridades (no anulada) o la cargada."""
    fs = [_fecha(a["fecha"]) for a in d["actas"] if a["estado"] != "anulada"
          and ({a["tipo"]} | set(a.get("temas") or [])) & {"autoridades", "aceptacion_cargos"}]
    fs = [f for f in fs if f]
    cargada = _fecha(d["sociedad"].get("designacion_fecha"))
    return max(fs + ([cargada] if cargada else []), default=None)


def vencimiento_mandato(d: dict) -> tuple[dt.date | None, str]:
    """(fecha, cómo se calculó). Cargado a mano manda; si no, estatuto + última designación: los directores elegidos en la
    asamblea que trata el ejercicio N duran X ejercicios y siguen hasta la asamblea que trata el ejercicio N + X (dentro
    de los 4 meses de su cierre)."""
    s = d["sociedad"]
    manual = _fecha(s.get("mandato_vence"))
    if manual:
        return manual, "cargado a mano"
    x = str(s.get("mandato_ejercicios") or "")
    if not x.isdigit():
        return None, ("por tiempo indeterminado (estatuto)" if x == "indeterminado" else "")
    des = designacion(d)
    if not des:
        return None, f"el estatuto dice {x} ejercicio(s); falta la fecha de la última designación"
    c0 = ultimo_cierre(s, des + dt.timedelta(days=1))
    if not c0:
        return None, f"el estatuto dice {x} ejercicio(s); falta el cierre de ejercicio"
    try:
        cf = c0.replace(year=c0.year + int(x))
    except ValueError:
        cf = c0.replace(year=c0.year + int(x), day=28)
    return cf + dt.timedelta(days=DIAS_ACTA_BALANCE), (f"{x} ejercicio(s) según el estatuto desde la designación del "
                                                       f"{des:%d/%m/%Y}: hasta la asamblea del balance al {cf:%d/%m/%Y}")


# ------------------------------------------------------------------ modelos
# Cada modelo: nombre, órgano y los campos que pide; `puntos` arma los puntos del orden del día.
CAMPOS_COMUNES = [("fecha", "Fecha del acta", "fecha"), ("hora", "Hora de inicio", "texto"),
                  ("hora_fin", "Hora de cierre", "texto"), ("firmantes", "Los dos que firman (vacío = los dos primeros socios)", "texto")]

MODELOS = {
    "balance": {"nombre": "Aprobación de estados contables", "organo": "asamblea", "campos": [
        ("cierre_ejercicio", "Fecha de cierre del ejercicio", "fecha"),
        ("resultado", "Resultado del ejercicio (negativo si es pérdida; vacío = no se menciona)", "importe"),
        ("reserva_legal", "Reserva legal acumulada antes de este ejercicio", "importe"),
        ("distribucion", "Destino del resultado (vacío = no distribuir, capitalizar)", "texto"),
        ("honorarios", "Honorarios del directorio / gerencia (total; vacío = no asignar)", "importe"),
        ("honorarios_detalle", "Detalle de los honorarios (a quién y cómo se pagan)", "texto"),
        ("continuidad", "Continuidad de las autoridades (sí / no)", "sino"),
        ("ejercicios_anteriores", "Refrendar la aprobación de ejercicios anteriores sin acta (sí / no)", "sino")]},
    "directorio_balance": {"nombre": "Directorio: convoca a asamblea / aprueba balance", "organo": "directorio", "campos": [
        ("cierre_ejercicio", "Fecha de cierre del ejercicio", "fecha"),
        ("fecha_asamblea", "Fecha de la asamblea que se convoca (vacío = no convoca)", "fecha")]},
    "honorarios": {"nombre": "Remuneración del directorio / gerencia", "organo": "asamblea", "campos": [
        ("honorarios", "Importe", "importe"), ("honorarios_detalle", "A quién, por qué período y cómo se pagan", "texto")]},
    "autoridades": {"nombre": "Designación / renovación de autoridades", "organo": "asamblea", "campos": [
        ("nuevas_autoridades", "Autoridades (una por renglón: Cargo: Nombre)", "largo"),
        ("renuncia", "Renuncia o cambio que se acepta (opcional)", "texto"),
        ("mandato", "Por cuántos ejercicios / hasta cuándo (opcional)", "texto")]},
    "aceptacion_cargos": {"nombre": "Directorio: distribución y aceptación de cargos", "organo": "directorio", "campos": [
        ("fecha_asamblea", "Fecha de la asamblea que eligió el directorio", "fecha"),
        ("nuevas_autoridades", "Cargos (uno por renglón: Cargo: Nombre)", "largo")]},
    "aumento_capital": {"nombre": "Aumento de capital (con anexo)", "organo": "asamblea", "campos": [
        ("monto", "Monto del aumento", "importe"), ("motivo", "Motivo (por ejemplo, patrimonio mínimo CNV RG 1058/25)", "texto"),
        ("integracion", "Cómo se integra (aporte de los socios, capitalización, USD al tipo de cambio…)", "texto"),
        ("aportes", "Aporte de cada socio (uno por renglón: Nombre: importe)", "largo")]},
    "prestamo_socio": {"nombre": "Préstamo de un socio a la sociedad", "organo": "asamblea", "campos": [
        ("socio", "Socio que presta", "texto"), ("monto", "Importe", "importe"), ("moneda", "Moneda (PES / DOL)", "moneda"),
        ("destino", "Para qué (por ejemplo, cancelar operaciones de comercio exterior)", "texto"),
        ("condiciones", "Devolución e interés", "texto")]},
    "compensacion_prestamos": {"nombre": "Compensación de préstamos a socios", "organo": "asamblea", "campos": [
        ("honorarios", "Honorarios que se asignan a cada socio (opcional)", "importe"),
        ("detalle", "Detalle de la compensación (opcional)", "texto")]},
    "inmueble": {"nombre": "Compra / venta de inmueble", "organo": "asamblea", "campos": [
        ("operacion", "Operación (compra / venta)", "texto"), ("descripcion", "Descripción y nomenclatura del inmueble", "largo"),
        ("monto", "Precio", "importe"), ("moneda", "Moneda (PES / DOL)", "moneda"), ("escribano", "Escribano designado", "texto")]},
    "firma_digital": {"nombre": "Firma digital de la sociedad", "organo": "asamblea", "campos": [
        ("firmante", "Quién va a tener la firma digital", "texto"), ("dni_firmante", "DNI", "texto"),
        ("certificador", "Certificador (por ejemplo DIGILOGIX S.A.; opcional)", "texto"),
        ("motivo", "Motivo (por ejemplo, libro de sueldos digital en Provincia de Buenos Aires)", "texto")]},
    "poder": {"nombre": "Otorgamiento de poder", "organo": "asamblea", "campos": [
        ("tipo_poder", "Tipo de poder (General de Administración y Disposición…)", "texto"),
        ("apoderados", "Apoderados (uno por renglón: Nombre, DNI)", "largo"),
        ("alcance", "Alcance (de manera individual / conjunta)", "texto")]},
    "libre": {"nombre": "Otro tema (texto libre)", "organo": "asamblea", "campos": [
        ("titulo_punto", "Tema del orden del día", "texto"), ("texto_punto", "Lo que se resuelve", "largo")]},
}


def _lineas(t: str) -> list[tuple[str, str]]:
    out = []
    for r in str(t or "").splitlines():
        if ":" in r:
            a, b = r.split(":", 1)
            out.append((a.strip(), b.strip()))
        elif r.strip():
            out.append((r.strip(), ""))
    return out


def _si(v) -> bool:
    return str(v or "").strip().lower() in ("si", "sí", "s", "1", "true", "on")


def _puntos(tipo: str, s: dict, c: dict) -> list[str]:
    """Los puntos del orden del día, ya redactados (sin la designación de firmantes, que se agrega al final)."""
    cierre = _fecha(c.get("cierre_ejercicio"))
    cierre_txt = fecha_larga(cierre) if cierre else "__ de ______ de ____"
    org = "Directorio" if es_sa(s) else "la Gerencia"
    p = []
    if tipo == "balance":
        p.append(f"Consideración de la Documentación del Art. Nº 234 - Ley 19.550 y sus modificaciones correspondiente al "
                 f"ejercicio económico cerrado el {cierre_txt}. Se analiza la documentación consistente en Estado de "
                 "Situación Patrimonial, Estado de Resultados, Estado de Evolución del Patrimonio Neto, Estado de Flujo de "
                 "Efectivo, Inventario, Cuadros y Anexos correspondientes al ejercicio, la que es aprobada por unanimidad.")
        if _si(c.get("ejercicios_anteriores")):
            p[-1] += (" Como adicional, y teniendo en cuenta que se ha omitido la aprobación de ejercicios anteriores por "
                      "acta, por unanimidad se utiliza la presente para refrendar la aprobación de los balances de los "
                      "ejercicios en los que no se hubieran transcripto actas que manifiesten su aprobación.")
        res = c.get("resultado")
        if str(res or "").strip():
            r = _num(res)
            if r > 0:
                cap = capital(s)
                rl_prev = _num(c.get("reserva_legal"))
                rl = round(min(r * 0.05, max(cap * 0.20 - rl_prev, 0)), 2) if cap else round(r * 0.05, 2)
                dest = (c.get("distribucion") or "").strip() or "Resultados No Asignados, a los efectos de capitalizar la empresa"
                txt = (f"Distribución de las utilidades del ejercicio cerrado el {cierre_txt}. El ejercicio arrojó una ganancia "
                       f"de {pesos(r)}. ")
                if rl > 0:
                    txt += (f"Se destina a Reserva Legal el 5 % ({pesos(rl)}), conforme el art. 70 de la Ley 19.550, y el "
                            f"saldo de {pesos(r - rl)} a {dest}, lo que se aprueba por unanimidad.")
                else:
                    txt += (f"La Reserva Legal ya alcanza el 20 % del capital social (art. 70 de la Ley 19.550); el resultado "
                            f"se destina a {dest}, lo que se aprueba por unanimidad.")
                p.append(txt)
            elif r < 0:
                p.append(f"Tratamiento del resultado del ejercicio cerrado el {cierre_txt}. El ejercicio arrojó una pérdida "
                         f"de {pesos(-r)}, que se dispone absorber con resultados futuros, manteniéndola en Resultados No "
                         "Asignados, lo que se aprueba por unanimidad.")
        elif c.get("distribucion"):
            p.append(f"Distribución de utilidades. {c['distribucion'].strip().rstrip('.')}, lo que se aprueba por unanimidad.")
        else:
            p.append("Distribución de utilidades. Se propone no distribuir utilidades a los efectos de capitalizar la "
                     "empresa, lo que se aprueba por unanimidad.")
        p.append(_honorarios(c, org))
        if _si(c.get("continuidad")):
            p.append(f"Por unanimidad se decide continuar con la designación de las autoridades actuales ({_autoridades_txt(s)}) "
                     "debido a su eficaz desempeño.")
    elif tipo == "directorio_balance":
        p.append(f"Consideración de la documentación del Art. Nº 234 - Ley 19.550 correspondiente al ejercicio económico "
                 f"cerrado el {cierre_txt} (Estado de Situación Patrimonial, Estado de Resultados, Estado de Evolución del "
                 "Patrimonio Neto, Estado de Flujo de Efectivo, Inventario, Cuadros y Anexos), la que es aprobada por "
                 "unanimidad para ser sometida a consideración de los accionistas.")
        fa = _fecha(c.get("fecha_asamblea"))
        if fa:
            p.append(f"Convocatoria a Asamblea General Ordinaria para el día {fecha_larga(fa)} en la sede social, para tratar "
                     "la documentación aprobada, el destino del resultado y la remuneración del directorio.")
    elif tipo == "honorarios":
        p.append(_honorarios(c, org, obligatorio=True))
    elif tipo == "autoridades":
        txt = "Designación de Autoridades societarias. "
        if c.get("renuncia"):
            txt += f"{c['renuncia'].strip().rstrip('.')}, lo que se aprueba, agradeciéndose los servicios prestados. "
        lst = _lineas(c.get("nuevas_autoridades"))
        txt += ("Se propone integrar el " + ("directorio" if es_sa(s) else "órgano de administración") + " de la siguiente "
                "manera: " + "; ".join(f"{a}: {b}" for a, b in lst) if lst else "Se propone a: _______")
        if c.get("mandato"):
            txt += f", por el término de {c['mandato'].strip()}"
        p.append(txt + ". Lo que es aprobado por unanimidad.")
    elif tipo == "aceptacion_cargos":
        fa = _fecha(c.get("fecha_asamblea"))
        lst = _lineas(c.get("nuevas_autoridades")) or [(x["cargo"], x["nombre"]) for x in s.get("autoridades") or []]
        p.append(f"Distribución de los cargos del nuevo directorio de acuerdo con el acta de Asamblea del "
                 f"{fa.strftime('%d/%m/%Y') if fa else '__/__/____'}. Habiendo sido aprobado el directorio por los accionistas "
                 "y luego de un intercambio de opiniones, se decide que el mismo quede integrado de la siguiente manera: "
                 + "; ".join(f"{a}: {b}" for a, b in lst) + ". Los nombrados, presentes en el acto, aceptan sus cargos.")
    elif tipo == "aumento_capital":
        m = _num(c.get("monto"))
        txt = f"Aumento del Capital Social por {pesos(m)}"
        if c.get("motivo"):
            txt += f", a los efectos de {c['motivo'].strip().rstrip('.')}"
        txt += (f". Se propone integrar el aumento {c['integracion'].strip().rstrip('.')}" if c.get("integracion")
                else ". Se propone integrar el aumento con el aporte de los socios")
        cap = capital(s)
        if cap:
            txt += (f", con lo que el capital social de {pesos(cap)} pasa a ser de {pesos(cap + m)}")
        p.append(txt + ", lo que se aprueba por unanimidad.")
    elif tipo == "prestamo_socio":
        mon = "DOL" if str(c.get("moneda") or "").upper().startswith(("D", "U")) else "PES"
        txt = (f"Aceptación de un préstamo del socio {c.get('socio') or '_______'}. Se dispone aceptar el préstamo de "
               f"{pesos(_num(c.get('monto')), mon)}")
        if c.get("destino"):
            txt += f" destinado a {c['destino'].strip().rstrip('.')}"
        if c.get("condiciones"):
            txt += f". {c['condiciones'].strip().rstrip('.')}"
        p.append(txt + ". Lo que se aprueba por unanimidad.")
    elif tipo == "compensacion_prestamos":
        if str(c.get("honorarios") or "").strip():
            p.append(_honorarios(c, org, obligatorio=True))
        p.append("Préstamos a los socios. Se dispone que los préstamos acreditados a los socios en el ejercicio anterior se "
                 "compensen como retiro de utilidades a los efectos de cancelarlos contablemente, dejando compensadas las "
                 "cuentas contra la distribución de resultados acumulados"
                 + (f". {c['detalle'].strip().rstrip('.')}" if c.get("detalle") else "") + ". Lo que se aprueba por unanimidad.")
    elif tipo == "inmueble":
        op = (c.get("operacion") or "compra").strip().lower()
        mon = "DOL" if str(c.get("moneda") or "").upper().startswith(("D", "U")) else "PES"
        p.append(f"Consideración de la {op} del inmueble que se describe como {(c.get('descripcion') or '_______').strip().rstrip('.')}, "
                 f"por la suma de {pesos(_num(c.get('monto')), mon)}. Luego de una serie de consideraciones se aprueba por "
                 f"unanimidad la {op}, autorizando al Representante Legal, {presidente(s)}, a suscribir la correspondiente "
                 "escritura traslativa de dominio, " + ("recibir y entregar la posesión" if op.startswith("v") else "tomar la posesión")
                 + ", abonar los impuestos correspondientes y firmar la demás documentación necesaria"
                 + (f" ante el escribano designado, {c['escribano'].strip()}" if c.get("escribano") else "") + ".")
    elif tipo == "firma_digital":
        txt = "Autorización de la emisión de la firma digital de la Sociedad"
        if c.get("motivo"):
            txt += f", en el marco de {c['motivo'].strip().rstrip('.')}"
        txt += (f". Se designa como firmante al Sr./Sra. {c.get('firmante') or '_______'}"
                + (f", DNI {c['dni_firmante'].strip()}" if c.get("dni_firmante") else ""))
        if c.get("certificador"):
            txt += f", y se aprueba la contratación de {c['certificador'].strip()} como Certificador Licenciado"
        p.append(txt + ", quien podrá también solicitar su revocación y renovación. La moción es aprobada por unanimidad.")
    elif tipo == "poder":
        aps = [a + (f", DNI {b}" if b else "") for a, b in _lineas(c.get("apoderados"))]
        p.append(f"Consideración del otorgamiento de un Poder {(c.get('tipo_poder') or 'General de Administración y Disposición').strip()} "
                 f"a favor de {', '.join(aps) or '_______'}, con las más amplias facultades"
                 + (f" de manera {c['alcance'].strip()}" if c.get("alcance") else "")
                 + f". Luego de una breve deliberación la moción es aprobada por unanimidad, autorizando expresamente a "
                 f"{presidente(s)} al otorgamiento del referido poder.")
    elif tipo == "libre":
        p.append(f"{(c.get('titulo_punto') or '_______').strip().rstrip('.')}. {(c.get('texto_punto') or '').strip()}")
    return [x for x in p if x]


def _honorarios(c: dict, org: str, obligatorio: bool = False) -> str:
    h = _num(c.get("honorarios"))
    if not h:
        return "" if not obligatorio else f"Remuneración de {org}. Se propone no asignar remuneración, lo que se aprueba por unanimidad."
    det = (c.get("honorarios_detalle") or "").strip().rstrip(".")
    return (f"Remuneración de {org}. Se propone asignar en concepto de honorarios la suma de {pesos(h)}"
            + (f", {det}" if det else "") + ", siendo pagaderos en forma mensual proporcional o, en su defecto, en oportunidad "
            "de contar con los fondos necesarios para su cancelación, lo que se aprueba por unanimidad.")


def _autoridades_txt(s: dict) -> str:
    return ", ".join(f"{x.get('cargo')}: {x.get('nombre')}" for x in s.get("autoridades") or []) or "_______"


def armar(cuit: str, tipo: str, c: dict) -> str:
    """El texto del acta (párrafos separados por renglón en blanco)."""
    if tipo not in MODELOS:
        raise ErrorActas("Tipo de acta desconocido")
    d = leer(cuit)
    s = d["sociedad"]
    nombre = s.get("denominacion") or "_______"
    f = _fecha(c.get("fecha"), dt.date.today())
    hora = (c.get("hora") or "12:00").strip()
    hora_fin = (c.get("hora_fin") or "").strip() or _mas_media_hora(hora)
    organo = MODELOS[tipo]["organo"]
    socios = socios_calc(s)
    firm = [x.strip() for x in re.split(r"\s+y\s+|,", c.get("firmantes") or "") if x.strip()] or [x["nombre"] for x in socios[:2]]
    puntos = _puntos(tipo, s, c)
    preside = presidente(s)
    ciudad = s.get("ciudad") or "Ciudad Autónoma de Buenos Aires"
    if organo == "directorio":
        titulo = "ACTA DE DIRECTORIO"
        cab = (f"En la {ciudad}, {fecha_acta(f)} y siendo las {hora} horas, se reúnen en la sede social"
               + (f", sita en {s['sede']}" if s.get("sede") else "") + f", los Señores Directores de \"{nombre}\". Preside el "
               f"acto el Sr./Sra. {preside}, quien pone a consideración de los presentes los puntos del ORDEN DEL DÍA, a saber:")
        pie = (f"No habiendo más asuntos que tratar, se levanta la sesión, labrándose la presente acta, que es leída y aprobada "
               f"por unanimidad y firmada por los Directores presentes, siendo las {hora_fin} horas.-")
        cuerpo = [f"{i}. {x}" for i, x in enumerate(puntos, 1)]
        asistencia = []
    else:
        sa = es_sa(s)
        titulo = "ACTA DE ASAMBLEA" if sa else "ACTA DE REUNIÓN DE SOCIOS"
        cab = (f"En la {ciudad}, {fecha_acta(f)} y siendo las {hora} horas, se reúnen en la sede social"
               + (f", sita en {s['sede']}" if s.get("sede") else "")
               + (f", en Asamblea General {'Extraordinaria' if tipo in ('aumento_capital', 'poder') else 'Ordinaria'} los "
                  "Señores Accionistas" if sa else ", en Reunión de Socios los Señores Socios")
               + f" de {nombre} que figuran en el Registro de Asistencia al pie de la presente, contándose con la presencia de "
               "la totalidad del capital social y todos por sí.")
        if sa:
            cab += ("\n\nConvocatoria: de acuerdo con el art. 237 de la Ley General de Sociedades Nº 19.550, no se efectuaron "
                    "publicaciones en el Boletín Oficial atento a que todos los accionistas confirmaron su asistencia, por lo "
                    "que la asamblea reviste el carácter de unánime.")
        cab += (f"\n\nPreside el acto el Sr./Sra. {preside}, quien pone a consideración de los presentes los puntos del ORDEN "
                "DEL DÍA, a saber:")
        cuerpo = [f"{i}. {x}" for i, x in enumerate(puntos, 1)]
        quienes = "Accionistas" if sa else "socios"
        cuerpo.append(f"{len(puntos) + 1}. Designación de dos {quienes} para firmar el acta. Se designa para cumplir con tal "
                      f"cometido a los señores {' y '.join(firm[:2]) or '_______'}.")
        pie = f"No habiendo más asuntos que tratar, se levanta la sesión siendo las {hora_fin} horas.-"
        asistencia = ["ASISTENCIA:"] + [
            f"{x['nombre']}: {_ar(x['cantidad'], 0)} {unidad(s)} de $ {_ar(x['valor'])} c/u, representando "
            f"$ {_ar(x['capital'])}, equivalente al {_ar(x['porcentaje'])} % del Capital Social"
            f"{' con 1 voto cada una' if sa else ''}." for x in socios] + [
            "Con lo que se totaliza el 100 % del Capital Social presente, requerido para la realización de la Asamblea."
            if sa else "Con lo que se totaliza el 100 % del Capital Social."]
    partes = [titulo, cab] + cuerpo + [pie]
    if asistencia:
        partes += ["", "\n".join(asistencia)]
    if tipo == "aumento_capital":
        partes += ["", anexo_aumento(s, c, f)]
    return "\n\n".join(partes)


def anexo_aumento(s: dict, c: dict, f: dt.date) -> str:
    """Anexo con el detalle del aumento por socio (saldo anterior, aumento, saldo actual)."""
    aportes = {a.upper(): _num(b) for a, b in _lineas(c.get("aportes"))}
    filas = []
    for x in socios_calc(s):
        a = aportes.get(x["nombre"].upper(), 0.0)
        filas.append((x["nombre"], x["capital"], a))
    fmt = lambda n: f"$ {n:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")  # noqa: E731
    lin = [f"ANEXO — Aumento de capital de {s.get('denominacion') or '_______'} ({fecha_larga(f)})",
           "Socio | Saldo anterior | Aumento | Saldo actual"]
    lin += [f"{n} | {fmt(a)} | {fmt(b)} | {fmt(a + b)}" for n, a, b in filas]
    lin.append(f"TOTAL | {fmt(sum(a for _, a, _ in filas))} | {fmt(sum(b for _, _, b in filas))} | "
               f"{fmt(sum(a + b for _, a, b in filas))}")
    if abs(sum(b for _, _, b in filas) - _num(c.get("monto"))) > 0.5:
        lin.append("⚠ La suma de los aportes no coincide con el monto del aumento: revisar antes de firmar.")
    return "\n".join(lin)


def _mas_media_hora(h: str) -> str:
    m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", h or "")
    if not m:
        return "____"
    t = int(m[1]) * 60 + int(m[2]) + 30
    return f"{t // 60 % 24:02d}:{t % 60:02d}"


# ------------------------------------------------------------------ historial
def nueva(cuit: str, tipo: str, campos: dict, por: str) -> dict:
    texto = armar(cuit, tipo, campos)
    d = leer(cuit)
    f = _fecha(campos.get("fecha"), dt.date.today())
    a = {"id": uuid.uuid4().hex[:12], "tipo": tipo, "nombre": MODELOS[tipo]["nombre"], "fecha": f.isoformat(),
         "numero": str(campos.get("numero") or "").strip()[:20], "estado": "borrador", "texto": texto,
         "campos": {k: str(v)[:2000] for k, v in campos.items() if k != "csrf"}, "escaneos": [],
         "ejercicio": (_fecha(campos.get("cierre_ejercicio")) or dt.date(1900, 1, 1)).isoformat()
         if tipo in ("balance", "directorio_balance") and campos.get("cierre_ejercicio") else "",
         "creada_por": por, "creada": dt.datetime.now().isoformat(timespec="seconds"), "historia": []}
    d["actas"].insert(0, a)
    guardar(cuit, d)
    return a


def acta(cuit: str, aid: str) -> tuple[dict, dict]:
    d = leer(cuit)
    a = next((x for x in d["actas"] if x["id"] == aid), None)
    if not a:
        raise ErrorActas("No existe esa acta")
    return d, a


def actualizar(cuit: str, aid: str, form: dict, por: str) -> None:
    d, a = acta(cuit, aid)
    if "texto" in form and a["estado"] == "borrador":
        a["texto"] = str(form["texto"])[:60_000]
    if form.get("numero") is not None:
        a["numero"] = str(form.get("numero") or "").strip()[:20]
    est = form.get("estado")
    if est and est != a["estado"]:
        if est not in ESTADOS:
            raise ErrorActas("Estado inválido")
        a["historia"].append({"de": a["estado"], "a": est, "por": por, "fecha": dt.datetime.now().isoformat(timespec="seconds")})
        a["estado"] = est
    guardar(cuit, d)


def guardar_escaneo(cuit: str, aid: str, nombre: str, contenido: bytes, por: str) -> str:
    d, a = acta(cuit, aid)
    ext = os.path.splitext(nombre or "")[1].lower()
    if ext not in EXT_ESCANEO:
        raise ErrorActas("El escaneo tiene que ser PDF, foto (JPG/PNG) o Word")
    if not contenido or len(contenido) > 20_000_000:
        raise ErrorActas("Archivo vacío o de más de 20 MB")
    carpeta = os.path.join(BASE, cuit)
    os.makedirs(carpeta, exist_ok=True)
    arch = f"{a['fecha']}_{a['tipo']}_{aid}_{len(a['escaneos']) + 1}{ext}"
    with open(os.path.join(carpeta, arch), "wb") as fh:
        fh.write(contenido)
    a["escaneos"].append({"archivo": arch, "por": por, "fecha": dt.datetime.now().isoformat(timespec="seconds")})
    if a["estado"] == "borrador":
        a["historia"].append({"de": "borrador", "a": "firmada", "por": por, "fecha": a["escaneos"][-1]["fecha"]})
        a["estado"] = "firmada"
    guardar(cuit, d)
    return arch


def ruta_escaneo(cuit: str, archivo: str) -> str:
    if not re.fullmatch(r"[\w.\-]+", archivo or "") or ".." in archivo:
        raise ErrorActas("Archivo inválido")
    return os.path.join(BASE, cuit, archivo)


def docx(cuit: str, aid: str) -> bytes:
    """El acta en Word (Times New Roman 12, justificado), para imprimir o transcribir al libro."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt
    _, a = acta(cuit, aid)
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name, st.font.size = "Times New Roman", Pt(12)
    for i, par in enumerate(a["texto"].split("\n\n")):
        for j, renglon in enumerate(par.split("\n")):
            p = doc.add_paragraph()
            r = p.add_run(renglon)
            if i == 0 and j == 0:
                r.bold = True
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            else:
                p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ recordatorios
def ultimo_cierre(s: dict, hoy: dt.date) -> dt.date | None:
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})", s.get("cierre") or "")
    if not m:
        return None
    dia, mes = int(m[1]), int(m[2])
    for anio in (hoy.year, hoy.year - 1):
        try:
            c = dt.date(anio, mes, dia)
        except ValueError:
            c = dt.date(anio, mes, 28)
        if c < hoy:
            return c
    return None


def recordatorios(cuit: str, hoy: dt.date | None = None) -> list[dict]:
    """[{nivel: rojo/amarillo/gris, texto}] de una sociedad."""
    hoy = hoy or dt.date.today()
    d = leer(cuit)
    s = d["sociedad"]
    out = []
    c = ultimo_cierre(s, hoy)
    if c:
        hecha = any(a["tipo"] == "balance" and a.get("ejercicio") == c.isoformat() and a["estado"] != "anulada"
                    for a in d["actas"])
        limite = c + dt.timedelta(days=DIAS_ACTA_BALANCE)
        bal = (s.get("balances") or {}).get(c.isoformat())
        if not hecha and bal and hoy <= limite:
            out.append({"nivel": "amarillo", "texto": f"Se subió el balance al {c:%d/%m/%Y}: falta el acta de aprobación (hasta el {limite:%d/%m/%Y})"})
        elif not hecha:
            if hoy > limite:
                out.append({"nivel": "rojo", "texto": f"Falta el acta de aprobación del balance al {c:%d/%m/%Y}: el plazo de 4 meses venció el {limite:%d/%m/%Y}"})
            elif (hoy - c).days <= DIAS_ACTA_BALANCE:
                out.append({"nivel": "amarillo", "texto": f"Cerró el ejercicio el {c:%d/%m/%Y}: preparar el acta de aprobación del balance (hasta el {limite:%d/%m/%Y})"})
    mv, como = vencimiento_mandato(d)
    if mv:
        if mv < hoy:
            out.append({"nivel": "rojo", "texto": f"Venció el mandato de las autoridades el {mv:%d/%m/%Y} ({como}): falta el acta de designación"})
        elif (mv - hoy).days <= DIAS_AVISO_MANDATO:
            out.append({"nivel": "amarillo", "texto": f"Vence el mandato de las autoridades el {mv:%d/%m/%Y} ({como}): preparar el acta de designación"})
    for a in d["actas"]:
        try:
            edad = (hoy - dt.date.fromisoformat(a["fecha"])).days
        except ValueError:
            continue
        if a["estado"] == "borrador" and edad > 30:
            out.append({"nivel": "gris", "texto": f"El acta «{a['nombre']}» del {a['fecha'][8:10]}/{a['fecha'][5:7]}/{a['fecha'][:4]} sigue en borrador (sin firmar)"})
        elif a["estado"] == "firmada" and edad > 30:
            out.append({"nivel": "gris", "texto": f"El acta «{a['nombre']}» del {a['fecha'][8:10]}/{a['fecha'][5:7]}/{a['fecha'][:4]} está firmada pero falta transcribirla al libro"})
    return out


# ------------------------------------------------------------------ importar actas viejas (Gaby 12/12/2026)
_MES = {m: i for i, m in enumerate(MESES, 1)}
_TIPO_TEXTO = [
    ("aceptacion_cargos", r"aceptaci[oó]n de (?:los )?cargos|distribuci[oó]n de (?:los )?cargos|aceptan sus cargos"),
    ("aumento_capital", r"aumento de(?:l)? capital"),
    ("firma_digital", r"firma digital"),
    ("poder", r"otorgamiento de (?:un )?poder|poder general"),
    ("inmueble", r"inmueble|escritura traslativa|lote de terreno"),
    ("compensacion_prestamos", r"pr[eé]stamos? (?:acreditados )?a (?:los )?socios|compensaci[oó]n como retiro"),
    ("prestamo_socio", r"pr[eé]stamo (?:transitorio )?(?:de|del) (?:los )?socios?"),
    ("balance", r"estados contables|art\.? ?n?º? ?234|documentaci[oó]n del art|aprobaci[oó]n de (?:los )?balances?"),
    ("autoridades", r"designaci[oó]n de autoridades|renovaci[oó]n de autoridades|nuevo directorio|elegir nuevas autoridades|nombramiento"),
    ("honorarios", r"remuneraci[oó]n del directorio|honorarios"),
]


def analizar_acta(texto: str) -> dict:
    """De un acta ya hecha: tipo, órgano, fecha, sociedad, ejercicio, socios y autoridades (lo que se pueda leer)."""
    t = re.sub(r"[ \t]+", " ", texto or "")
    plano = re.sub(r"\s+", " ", t)
    out: dict = {"organo": "directorio" if re.search(r"ACTA DE DIRECTORIO", plano[:200], re.I) else "asamblea"}
    m = re.search(r"a los (?:d[ií]as )?(\d{1,2}) (?:d[ií]as )?del mes (?:de )?(\w+) de (\d{4})", plano, re.I)
    if m and m[2].lower() in _MES:
        try:
            out["fecha"] = dt.date(int(m[3]), _MES[m[2].lower()], int(m[1])).isoformat()
        except ValueError:
            pass
    m = re.search(r'(?:Se[ñn]ores (?:Socios|Accionistas|Directores)|miembros del Directorio de la empresa|sede social|'
                  r'constituyen el 100\s?% de|representando a)\s+(?:de\s+)?(?:la empresa\s+)?["“]?'
                  r'([A-ZÁÉÍÓÚÑ0-9][^"”,]{1,80}?\s(?-i:S\.? ?A\.?(?: ?S\.?)?|S\.? ?R\.? ?L\.?|Sociedad de Responsabilidad Limitada|'
                  r'Sociedad An[oó]nima|FIDEICOMISO[^"”,]*))["”]?(?=[\s,."”]|$)', plano, re.I)
    if m and not re.match(r"en la ", m[1], re.I):
        out["denominacion"] = m[1].strip()
    trat = plano
    corte = re.search(r"ORDEN DEL D[IÍ]A|orden del d[ií]a", plano)
    if corte:
        trat = plano[corte.start():]
    tipos = [k for k, pat in _TIPO_TEXTO if re.search(pat, trat, re.I)]
    if out["organo"] != "directorio" and "aceptacion_cargos" in tipos:      # en asamblea: es la designación
        tipos = ["autoridades" if k == "aceptacion_cargos" else k for k in tipos]
    tipos = list(dict.fromkeys(tipos))
    out["tipo"] = "balance" if "balance" in tipos else tipos[0] if tipos else "libre"
    if out["organo"] == "directorio" and out["tipo"] == "balance":
        out["tipo"] = "directorio_balance"
    out["temas"] = tipos or ["libre"]
    m = re.search(r"cerrad[oa]s? el (\d{1,2}) de (\w+) de (\d{4})", plano, re.I)
    if m and m[2].lower() in _MES:
        try:
            out["ejercicio"] = dt.date(int(m[3]), _MES[m[2].lower()], int(m[1])).isoformat()
        except ValueError:
            pass
    else:
        m = re.search(r"cerrad[oa]s? el (\d{1,2})/(\d{1,2})/(\d{4})", plano, re.I)
        if m:
            try:
                out["ejercicio"] = dt.date(int(m[3]), int(m[2]), int(m[1])).isoformat()
            except ValueError:
                pass
    socios = []
    for m in re.finditer(r"([A-ZÁÉÍÓÚÑa-záéíóúñ][\wÁÉÍÓÚÑáéíóúñ .'-]{3,60}?):\s*([\d.]+)\s+(Acciones|Cuotas(?: Sociales)?)\s+de\s+\$\s*([\d.,]+)",
                         t):
        socios.append({"nombre": m[1].strip().title() if m[1].isupper() else m[1].strip(), "dni": "",
                       "cantidad": m[2].replace(".", ""), "valor": m[4].replace(".", "").replace(",", ".")})
        out["unidad"] = "Acciones" if m[3].startswith("Acc") else "Cuotas"
    if socios:
        out["socios"] = socios
    auts = []
    for m in re.finditer(r"(Presidente|Vicepresidente|Director(?:a)? (?:Titular|Suplente)|Socio Gerente|Gerente)\s*:\s*"
                         r"([A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñ .'-]{3,60}?)(?=\s*(?:\n|$|Director|Presidente|Vicepresidente|Lo |Los |;))", t):
        auts.append({"cargo": m[1], "nombre": m[2].strip(), "dni": ""})
    if not auts:
        m = re.search(r"Se propone (?:a la Sra?\.?|al Sr\.?) ([A-ZÁÉÍÓÚÑ][\w ÁÉÍÓÚÑáéíóúñ]+?) como Presidente y (?:a )?(?:la|el) Sra?\.? "
                      r"([A-ZÁÉÍÓÚÑ][\w ÁÉÍÓÚÑáéíóúñ]+?) como Director Suplente", plano)
        if m:
            auts = [{"cargo": "Presidente", "nombre": m[1].strip(), "dni": ""},
                    {"cargo": "Director Suplente", "nombre": m[2].strip(), "dni": ""}]
    if auts and set(out["temas"]) & {"autoridades", "aceptacion_cargos", "balance"}:
        out["autoridades"] = auts
    out["es_modelo"] = bool(re.search(r"\b20\dx\b|\bxxx\b|xx%", plano, re.I))
    den = out.get("denominacion", "")
    if re.search(r"\bS\.? ?R\.? ?L\b|Responsabilidad Limitada", den, re.I):
        out["tipo_sociedad"] = "S.R.L."
    elif re.search(r"\bS\.? ?A\.? ?S\.?$", den, re.I):
        out["tipo_sociedad"] = "S.A.S."
    elif re.search(r"\bS\.? ?A\.?$|An[oó]nima", den, re.I):
        out["tipo_sociedad"] = "S.A."
    elif out.get("unidad"):
        out["tipo_sociedad"] = "S.A." if out["unidad"] == "Acciones" else "S.R.L."
    return out


def importar_acta(cuit: str, texto: str, nombre_archivo: str, por: str, contenido: bytes | None = None) -> dict:
    """Agrega un acta ya hecha al historial (como firmada) y completa los datos de la sociedad que estén vacíos.
    Las autoridades se toman del acta de designación más nueva."""
    a_ = analizar_acta(texto)
    if a_.get("es_modelo"):
        raise ErrorActas("Es un modelo (tiene 202x / xxx), no un acta hecha: no se carga en el historial")
    d = leer(cuit)
    s = d["sociedad"]
    fecha = a_.get("fecha")
    if not fecha:
        raise ErrorActas("No encontré la fecha del acta («a los … días del mes de … de …»)")
    if any(x["fecha"] == fecha and x["tipo"] == a_["tipo"] for x in d["actas"]):
        raise ErrorActas("Esa acta ya está cargada")
    acta_n = {"id": uuid.uuid4().hex[:12], "tipo": a_["tipo"], "temas": a_.get("temas", []), "nombre": MODELOS[a_["tipo"]]["nombre"], "fecha": fecha,
              "numero": "", "estado": "firmada", "texto": (texto or "").strip()[:60_000], "campos": {}, "escaneos": [],
              "ejercicio": a_.get("ejercicio", "") if a_["tipo"] in ("balance", "directorio_balance") else "",
              "creada_por": por, "creada": dt.datetime.now().isoformat(timespec="seconds"), "origen": nombre_archivo[:120],
              "historia": [{"de": "", "a": "firmada", "por": por, "fecha": dt.datetime.now().isoformat(timespec="seconds"),
                            "nota": "importada"}]}
    d["actas"].append(acta_n)
    d["actas"].sort(key=lambda x: x["fecha"], reverse=True)
    if not s.get("denominacion") and a_.get("denominacion"):
        s["denominacion"] = a_["denominacion"]
    if not s.get("tipo") and a_.get("tipo_sociedad"):
        s["tipo"] = a_["tipo_sociedad"]
    if a_.get("socios") and (not s.get("socios") or fecha >= s.get("_socios_de", "")):
        s["socios"], s["_socios_de"] = a_["socios"], fecha
    if a_.get("autoridades") and (not s.get("autoridades") or fecha >= s.get("_autoridades_de", "")):
        s["autoridades"], s["_autoridades_de"] = a_["autoridades"], fecha
    guardar(cuit, d)
    if contenido:
        try:
            guardar_escaneo(cuit, acta_n["id"], nombre_archivo, contenido, por)
        except ErrorActas:
            pass
    return acta_n


def _norm_soc(t: str) -> str:
    import unicodedata
    t = "".join(c for c in unicodedata.normalize("NFD", t or "") if unicodedata.category(c) != "Mn").upper()
    t = re.sub(r"SOCIEDAD DE RESPONSABILIDAD LIMITADA|SOCIEDAD ANONIMA|\bS\.? ?R\.? ?L\.?|\bS\.? ?A\.?(?: ?S\.?)?$|\bS\.? ?A\.? ", " ", t)
    return re.sub(r"[^A-Z0-9]", "", t)


def buscar_sociedad(denominacion: str, clientes: list[tuple[str, str]]) -> str | None:
    """El CUIT del cliente cuya razón social coincide con la denominación del acta (o None si no hay uno solo)."""
    n = _norm_soc(denominacion)
    if len(n) < 3:
        return None
    exactos = [c for c, rs in clientes if _norm_soc(rs) == n]
    if len(exactos) == 1:
        return exactos[0]
    parecidos = [c for c, rs in clientes if len(_norm_soc(rs)) >= 4 and (n in _norm_soc(rs) or _norm_soc(rs) in n)]
    return parecidos[0] if len(set(parecidos)) == 1 else None


def importar_lote(archivos: list[tuple[str, bytes]], clientes: list[tuple[str, str]], por: str,
                  cuit_fijo: str | None = None) -> dict:
    """Varias actas (Word .docx, PDF, .txt o el paquete .json que arma Claude con los .doc viejos). Devuelve
    {"cargadas": [(cuit, nombre, fecha, archivo)], "sin_sociedad": [(archivo, denominacion)], "errores": [(archivo, motivo)]}."""
    out = {"cargadas": [], "sin_sociedad": [], "errores": []}
    items = []
    for nombre, contenido in archivos:
        if nombre.lower().endswith(".json"):
            try:
                for x in json.loads(contenido.decode("utf-8")).get("actas") or []:
                    items.append((str(x.get("archivo") or "acta")[:120], str(x.get("texto") or ""), None))
            except (ValueError, AttributeError):
                out["errores"].append((nombre, "el paquete .json no se pudo leer"))
            continue
        try:
            items.append((nombre, texto_documento(nombre, contenido), contenido))
        except ErrorActas as e:
            out["errores"].append((nombre, str(e)))
    for nombre, texto, contenido in items:
        a_ = analizar_acta(texto)
        cuit = cuit_fijo or buscar_sociedad(a_.get("denominacion", ""), clientes)
        if not cuit:
            out["sin_sociedad"].append((nombre, a_.get("denominacion") or "(no se leyó la sociedad)"))
            continue
        try:
            n = importar_acta(cuit, texto, nombre, por, contenido)
            out["cargadas"].append((cuit, n["nombre"], n["fecha"], nombre))
        except ErrorActas as e:
            out["errores"].append((nombre, str(e)))
    return out


def todas() -> list[str]:
    try:
        return sorted(f[:-5] for f in os.listdir(BASE) if re.fullmatch(r"\d{11}\.json", f))
    except OSError:
        return []
