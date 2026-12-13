"""Facturador del estudio, multiempresa (Gaby 07/12/2026). Reemplaza la carga manual de Marina.

Cada contribuyente tiene su particularidad, pero el ciclo es el mismo:
  - FICHAS por receptor:
      * "sesiones"   : paciente / alumno con valor por sesión, moneda y días fijos (psicóloga: una factura POR SESIÓN).
      * "recurrente" : abono mensual (honorarios). El ajuste es solo una SUGERENCIA: el mes que toca, ese renglón
                       no se emite solo; alguien decide el valor.
      * "alquiler"   : contrato desde / hasta, por mes adelantado; si venció o se rescindió no se factura.
  - LOTES: el sistema arma las facturas del período (semana o mes) y avisa:
      aviso 1 al encargado del cliente (si no tiene, a la supervisora: Daniela);
      aviso 2 el día hábil siguiente, al encargado y a la supervisora;
      si al día hábil siguiente del aviso 2 nadie confirmó, se emite igual (solo los renglones "automáticos") SOLO si el
      contribuyente tiene «emisión automática» activada (07/12/2026); si no, el lote espera la confirmación.
    Semanal: se arma el viernes (sesiones de sábado a viernes) → aviso 2 lunes → emite martes.
    Mensual: primer día hábil del mes → aviso 2 al día hábil siguiente → emite al otro.
  - MONOTRIBUTISTAS de clientes (Bianchi, Techsite): el lote sale de lo INFORMADO en el módulo Monotributistas
    (lo que pagó la empresa + trabajos a terceros + ventas a consumidor final). El sistema no completa montos solo.
  - La emisión la hace el robot (robots/facturador_emitir.py) con el certificado de CADA contribuyente guardado en la
    bóveda. La web no ve claves ni certificados: deja el pedido en la bandeja y lee el resultado publicado.

Datos: ROBOTS_WEB_DATOS/facturador/<cuit>.json (configuración y fichas) y facturador/lotes/<id>.json
Ciclo: python3 -m robots_web.facturador ciclo      (cron cada 30 minutos, usuario web)
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import uuid

BASE = os.path.join(os.environ.get("ROBOTS_WEB_DATOS", "/var/lib/robots-web"), "facturador")
PUBLICO = os.environ.get("ROBOTS_PUBLICO", "/var/lib/robots/publico")
URL_WEB = os.environ.get("FACTURADOR_URL", "https://216-238-98-114.sslip.io")          # p. ej. https://monitoreo.estudio.com.ar (para los links del mail)
HORA_AVISO = 9                                          # los avisos y la emisión automática salen desde las 9 h
DIAS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
_DIAS_TXT = {"lun": 0, "lu": 0, "lunes": 0, "mar": 1, "ma": 1, "martes": 1, "mie": 2, "mié": 2, "mi": 2, "miercoles": 2,
             "miércoles": 2, "jue": 3, "ju": 3, "jueves": 3, "vie": 4, "vi": 4, "viernes": 4, "sab": 5, "sáb": 5,
             "sa": 5, "sabado": 5, "sábado": 5}
CONDICIONES = {"RI": "Responsable Inscripto", "monotributo": "Monotributo", "exento": "IVA Exento"}
COND_RECEPTOR = {"Consumidor Final": 5, "Responsable Inscripto": 1, "Monotributo": 6, "IVA Exento": 4,
                 "Cliente del Exterior": 9}
IVAS = ("exento", "0", "10.5", "21")
# 08/12/2026 (Gaby: ITT Bornemann -texto distinto cada mes, es un favor- y La Mesón -lo factura en vivo en el cliente-):
# "Se factura afuera" = sigue siendo cliente (no se vuelve a sugerir como recurrente) pero no entra en el lote del mes
FUERA = "Se factura afuera"
ESTADOS_FICHA = ("Regular", "A revisar", "A demanda", "Ocasional / ¿de baja?", FUERA, "Baja")
# Descripciones y tratamiento que ya usaba la psicóloga (Mis Comprobantes / PDF de noviembre 2026: gravado 0 %).
# Si se decide que va como EXENTO, se cambia en la pantalla del contribuyente (iva = "exento").
ACTIVIDADES_PSICO = {
    "Psicología": {"desc": "Servicios de atención psicológica. Se expide la presente para gestión de reintegro en Obra Social.",
                   "iva": "exento"},
    # 07/12/2026 (Gaby): las sesiones y los cursos van como EXENTOS (antes se facturaban mal, en "Neto gravado 0 %",
    # sin perjuicio fiscal); se corrige de acá en más. Se puede cambiar por actividad en la ficha del contribuyente.
    "Cursos": {"desc": "Capacitación según planes de estudio oficiales vigentes.", "iva": "exento"},
    "Medios (gravado)": {"desc": "Servicios profesionales.", "iva": "21"},
}
# 08/12/2026 (Gaby: "Tallpir me trae las actividades de la psicóloga"): por defecto una sola actividad genérica; las de
# la psicóloga se agregan solas al importar una agenda de sesiones.
ACTIVIDADES_DEFECTO = {"Honorarios": {"desc": "Servicios profesionales.", "iva": "21"}}


class ErrorFacturador(Exception):
    pass


# ---------------------------------------------------------------- archivos
def _ruta(*partes) -> str:
    r = os.path.join(BASE, *partes)
    os.makedirs(os.path.dirname(r), exist_ok=True)
    return r


def _leer(ruta, defecto):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


def _guardar(ruta, d) -> None:
    with open(ruta + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1, default=str)
    os.replace(ruta + ".tmp", ruta)


def _cuit(t) -> str:
    return re.sub(r"\D", "", str(t or ""))


def _num(t) -> float:
    if isinstance(t, (int, float)):
        return float(t)
    s = str(t or "").strip().replace("$", "").replace("USD", "").replace(" ", "")
    if not s:
        return 0.0
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0.0


FRECUENCIAS = ("semanal", "quincenal", "mensual")


def leer_frecuencia(t) -> str:
    """13/12/2026 (Gaby, Schwalb): la agenda dice «miércoles quincenal»: antes se tomaba el día y se facturaba
    todas las semanas (el doble de sesiones)."""
    t = str(t or "").lower()
    return "quincenal" if "quinc" in t or "cada 15" in t or "cada dos" in t or "cada 2 sem" in t else \
        "mensual" if "mensual" in t or "por mes" in t else "semanal"


def _sin_acentos(t) -> str:
    import unicodedata
    return "".join(ch for ch in unicodedata.normalize("NFD", str(t or "").strip().lower()) if unicodedata.category(ch) != "Mn")


def leer_dias(t) -> list[int]:
    out = []
    for p in re.split(r"[,;/ y]+", str(t or "").lower()):
        p = p.strip(". ")
        if p in _DIAS_TXT and _DIAS_TXT[p] not in out:
            out.append(_DIAS_TXT[p])
    return sorted(out)


# ---------------------------------------------------------------- contribuyentes
def config(cuit: str) -> dict:
    c = _leer(_ruta(f"{cuit}.json"), {})
    c.setdefault("cuit", cuit)
    c.setdefault("razon_social", "")
    c.setdefault("condicion", "RI")
    c.setdefault("pv", 0)                   # punto de venta WSFE (web service). 0 = sin configurar: no emite
    c.setdefault("pv_e", 0)                 # 09/12/2026: punto de venta de exportación (factura E, WSFEX). 0 = no emite E
    c.setdefault("ambiente", "produccion")
    c.setdefault("activo", False)
    # 07/12/2026 (Gaby): emitir solo si nadie confirma después del 2º aviso. Por contribuyente: la psicóloga sí
    # (si algo sale mal se anula con nota de crédito); los demás, apagado salvo que se active en su ficha.
    c.setdefault("emision_automatica", False)
    if "actividades" not in c:
        c["actividades"] = actividades_inscripcion(cuit) or json.loads(json.dumps(ACTIVIDADES_DEFECTO))
    elif c["actividades"] == ACTIVIDADES_PSICO and not any(f.get("tipo") == "sesiones" for f in c.get("fichas") or []):
        # dados de alta con las de la psicóloga como defecto (Tallpir, 08/12/2026) y sin sesiones: las genéricas
        c["actividades"] = actividades_inscripcion(cuit) or json.loads(json.dumps(ACTIVIDADES_DEFECTO))
        for f in c.get("fichas") or []:
            if f.get("actividad") not in c["actividades"]:
                f["actividad"] = next(iter(c["actividades"]))
    c.setdefault("fichas", [])
    return c


def actividades_inscripcion(cuit: str) -> dict:
    """08/12/2026 (Gaby: "para Tallpir me trae las actividades de otra empresa"): las actividades de la inscripción
    que ya bajó el robot (Sistema Registral; si no, Padrón Web de COMARB), en el orden de ARCA. IVA 21 % y como
    descripción de la factura la de la actividad; se ajustan en la ficha. {} si el robot todavía no las bajó."""
    try:
        from . import datos
        acts = sorted(datos.registral(cuit).get("actividades") or [],
                      key=lambda a: int(re.sub(r"\D", "", str(a.get("orden") or "")) or 99))
        if not acts:
            cm = datos._leer(datos._ultimo(os.path.join(datos.DATOS, cuit, "padron_cm", "*.json"))) or {}
            acts = [a for a in cm.get("actividades") or [] if not a.get("baja")]
    except Exception:
        return {}
    out = {}
    for a in acts:
        cod, desc = str(a.get("codigo") or "").strip(), re.sub(r"\s+", " ", str(a.get("descripcion") or "")).strip()
        if not (cod or desc):
            continue
        nombre = re.sub(r"[^\w ]", "", f"{cod} {desc}".strip(), flags=re.U)[:60].strip()
        out.setdefault(nombre, {"desc": (desc.capitalize() or "Servicios profesionales") + ".", "iva": "21"})
    return out


def traer_actividades(cuit: str) -> int:
    """Reemplaza las actividades por las de la inscripción; las fichas que usaban otra pasan a la primera."""
    nuevas = actividades_inscripcion(cuit)
    if not nuevas:
        raise ErrorFacturador("Todavía no hay actividades bajadas de ARCA para este CUIT (Sistema Registral / Padrón "
                              "Web): pedí la corrida del cliente y volvé a intentar")
    c = config(cuit)
    c["actividades"] = nuevas
    for f in c["fichas"]:
        if f.get("actividad") not in nuevas:
            f["actividad"] = next(iter(nuevas))
    guardar_config(c)
    return len(nuevas)


def estado_certificado(cuit: str) -> dict:
    """Lo que publica el robot del certificado (07/12/2026): estado en la bóveda, último resultado y el .csr."""
    return _leer(os.path.join(PUBLICO, "facturador", f"cert_{cuit}.json"), {})


def guardar_config(c: dict) -> None:
    _guardar(_ruta(f"{c['cuit']}.json"), c)


def contribuyentes() -> list[dict]:
    try:
        ns = sorted(n[:-5] for n in os.listdir(BASE) if re.fullmatch(r"\d{11}\.json", n))
    except OSError:
        return []
    return [config(n) for n in ns]


def alta_contribuyente(cuit: str, razon_social: str, condicion: str, pv, ambiente: str = "produccion") -> str:
    cuit = _cuit(cuit)
    if len(cuit) != 11:
        return "El CUIT tiene que tener 11 números"
    if condicion not in CONDICIONES:
        return "Condición inválida"
    c = config(cuit)
    c.update({"razon_social": razon_social.strip()[:120] or c["razon_social"], "condicion": condicion,
              "pv": int(_num(pv)), "ambiente": "homologacion" if ambiente == "homologacion" else "produccion",
              "activo": True})
    guardar_config(c)
    return ""


def letra(c: dict, cond_receptor: str) -> str:
    if cond_receptor == "Cliente del Exterior":       # 09/12/2026 (Gaby): exportación de servicios = factura E
        return "E"
    if c["condicion"] in ("monotributo", "exento"):
        return "C"
    return "A" if COND_RECEPTOR.get(cond_receptor, 5) in (1, 6) else "B"


# ---------------------------------------------------------------- fichas
def _ficha_nueva(tipo: str, **k) -> dict:
    f = {"id": uuid.uuid4().hex[:10], "tipo": tipo, "receptor": "", "doc_nro": "", "cond_iva": "Consumidor Final",
         "actividad": "Psicología", "moneda": "PES", "valor": 0.0, "estado": "Regular", "dias": [],
         "sesiones_semana": 1, "desde": "", "hasta": "", "rescindido": "", "dia_factura": 1, "proximo_ajuste": "",
         "ajuste_nota": "", "concepto": "", "obs": "", "valor_fecha": "", "mes_ref": "actual", "telefono": "", "email": "",
         "pais": "", "domicilio_ext": "", "id_fiscal_ext": "", "tipo_persona_ext": "", "frecuencia": "semanal",
         "referencia": ""}
    f.update({x: y for x, y in k.items() if x in f})
    return f


def guardar_ficha(cuit: str, datos: dict) -> str:
    """Alta o modificación de una ficha desde la web. Devuelve '' o el error."""
    c = config(cuit)
    tipo = datos.get("tipo") or "sesiones"
    if tipo not in ("sesiones", "recurrente", "alquiler"):
        return "Tipo inválido"
    doc = _cuit(datos.get("doc_nro"))
    if datos.get("cond_iva") == "Cliente del Exterior":
        doc = ""                                  # del exterior: sin DNI/CUIT argentino (va el país en la factura E)
    if doc and len(doc) not in (7, 8, 11):
        return "El documento tiene que ser DNI (7-8 números) o CUIT (11)"
    if len(doc) == 11 and not cuit_valido(doc):
        return f"El CUIT {doc} no es válido (dígito verificador)"
    valor = _num(datos.get("valor"))
    if valor <= 0:
        return "Falta el valor"
    cond_txt = _sin_acentos(datos.get("cond_iva") or "consumidor final")
    cond = next((k for k in COND_RECEPTOR if _sin_acentos(k) == cond_txt), None) or \
        ("IVA Exento" if "exento" in cond_txt else "Responsable Inscripto" if "inscripto" in cond_txt else
         "Monotributo" if "monotrib" in cond_txt else "Cliente del Exterior" if "exterior" in cond_txt else "Consumidor Final")
    datos = dict(datos, cond_iva=cond)
    exterior = cond == "Cliente del Exterior"
    # 13/12/2026 (Gaby, Schwalb: una cámara empresaria cargada como consumidor final): una persona jurídica (CUIT
    # 30, 33 o 34) no puede ser consumidor final; tiene que ir su condición real (responsable inscripto -factura A-,
    # exento o monotributo), la que figura en su constancia de inscripción.
    if cond == "Consumidor Final" and len(doc) == 11 and doc[:2] in ("30", "33", "34"):
        return (f"El CUIT {doc} es de una persona jurídica: no puede ser consumidor final. Poné su condición frente al IVA "
                "(Responsable Inscripto, IVA Exento o Monotributo) según su constancia de inscripción")
    if cond != "Consumidor Final" and len(doc) != 11 and not exterior:
        return "Para un receptor que no es consumidor final hace falta su CUIT"
    if exterior and not str(datos.get("pais") or "").strip():
        return "Para un cliente del exterior hace falta el país (factura E)"
    campos = dict(receptor=str(datos.get("receptor") or "").strip().upper()[:80], doc_nro=doc,
                  cond_iva=cond,
                  actividad=next((k for k in c["actividades"] if _sin_acentos(k) == _sin_acentos(datos.get("actividad"))),
                                 next(iter(c["actividades"]))),
                  moneda="DOL" if str(datos.get("moneda")).upper() in ("USD", "DOL", "U$S") else "PES", valor=valor,
                  estado=datos.get("estado") if datos.get("estado") in ESTADOS_FICHA else "Regular",
                  dias=leer_dias(datos.get("dias")) if not isinstance(datos.get("dias"), list) else datos["dias"],
                  sesiones_semana=max(1, int(_num(datos.get("sesiones_semana")) or 1)),
                  frecuencia=datos.get("frecuencia") if datos.get("frecuencia") in FRECUENCIAS else leer_frecuencia(datos.get("dias")),
                  referencia=str(datos.get("referencia") or "")[:10],
                  desde=str(datos.get("desde") or "")[:10], hasta=str(datos.get("hasta") or "")[:10],
                  rescindido=str(datos.get("rescindido") or "")[:10], dia_factura=min(28, max(1, int(_num(datos.get("dia_factura")) or 1))),
                  proximo_ajuste=str(datos.get("proximo_ajuste") or "")[:10], ajuste_nota=str(datos.get("ajuste_nota") or "")[:200],
                  concepto=str(datos.get("concepto") or "")[:200], obs=str(datos.get("obs") or "")[:300],
                  mes_ref=datos.get("mes_ref") if datos.get("mes_ref") in MES_REF else mes_ref_defecto(tipo),
                  telefono=re.sub(r"[^\d+]", "", str(datos.get("telefono") or ""))[:20],
                  pais=str(datos.get("pais") or "").strip()[:60], domicilio_ext=str(datos.get("domicilio_ext") or "").strip()[:200],
                  id_fiscal_ext=str(datos.get("id_fiscal_ext") or "").strip()[:50],
                  tipo_persona_ext=str(datos.get("tipo_persona_ext") or "").strip()[:20],
                  email=",".join(x.strip() for x in str(datos.get("email") or "").replace(";", ",").split(",")
                                 if re.fullmatch(r"[^@\s,]+@[^@\s,]+\.[^@\s,]+", x.strip()))[:300])
    if not campos["receptor"]:
        return "Falta el nombre del receptor"
    fid = datos.get("id")
    f = next((x for x in c["fichas"] if x["id"] == fid), None) if fid else None
    hoy = dt.date.today().isoformat()
    if f:
        if abs(float(f.get("valor") or 0) - campos["valor"]) > 0.005:
            campos["valor_fecha"] = hoy          # 07/12/2026: cuándo se cargó este valor (vs. la última factura emitida)
        f.update(campos)
        f["tipo"] = tipo
    else:
        c["fichas"].append(_ficha_nueva(tipo, valor_fecha=hoy, **campos))
    c["fichas"].sort(key=lambda x: (x["tipo"], x["receptor"]))
    guardar_config(c)
    return ""


def baja_ficha(cuit: str, fid: str) -> None:
    c = config(cuit)
    for f in c["fichas"]:
        if f["id"] == fid:
            f["estado"] = "Baja"
    guardar_config(c)


def _fecha_iso(v) -> str:
    if isinstance(v, (dt.date, dt.datetime)):
        return v.strftime("%Y-%m-%d")
    m = re.fullmatch(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*", str(v or ""))
    return f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}" if m else (str(v)[:10] if re.match(r"\d{4}-\d{2}-\d{2}", str(v or "")) else "")


def importar_agenda(cuit: str, contenido: bytes) -> dict:
    """Importa la planilla 'Agenda' (la que se armó desde Mis Comprobantes). Actualiza por número de documento:
    no duplica. Columnas por título: Receptor, Nro. doc., Condición IVA, Actividad, Moneda, Valor por sesión,
    Sesiones por semana, Días, Estado, Observaciones."""
    from io import BytesIO
    from openpyxl import load_workbook
    wb = load_workbook(BytesIO(contenido), data_only=True, read_only=True)
    ws = wb["Agenda"] if "Agenda" in wb.sheetnames else wb.worksheets[0]
    filas = [list(r) for r in ws.iter_rows(values_only=True)]
    h = [str(v or "").strip().lower() for v in filas[0]]
    col = lambda *nombres: next((i for i, t in enumerate(h) if any(t.startswith(n) for n in nombres)), None)
    ix = {"receptor": col("receptor"), "doc": col("nro. doc", "documento", "cuit"), "cond": col("condición iva", "condicion iva"),
          "act": col("actividad"), "mon": col("moneda"), "valor": col("valor"), "ses": col("sesiones"), "dias": col("días", "dias"),
          "estado": col("estado"), "obs": col("observ"), "concepto": col("concepto"),
          "pais": col("país", "pais"), "dom": col("domicilio"), "ult": col("última factura", "ultima factura", "última sesión", "ultima sesion"),
          "frec": col("frecuencia")}
    if ix["receptor"] is None or ix["valor"] is None:
        raise ErrorFacturador("La planilla no tiene las columnas Receptor y Valor por sesión")
    c = config(cuit)
    nuevas_act = {k: v for k, v in ACTIVIDADES_PSICO.items() if k not in c["actividades"]}
    if nuevas_act:                       # 08/12/2026: la agenda de sesiones trae las actividades de la psicóloga
        c["actividades"] = {**json.loads(json.dumps(nuevas_act)), **c["actividades"]}
        guardar_config(c)
        c = config(cuit)
    por_doc = {f["doc_nro"]: f for f in c["fichas"] if f["tipo"] == "sesiones" and f["doc_nro"]}
    res = {"nuevas": 0, "actualizadas": 0, "sin_dias": 0, "errores": []}
    vals = []
    g = lambda r, k: r[ix[k]] if ix[k] is not None and ix[k] < len(r) else None
    for n, r in enumerate(filas[1:], start=2):
        if not g(r, "receptor"):
            continue
        d = {"tipo": "sesiones", "receptor": g(r, "receptor"), "doc_nro": g(r, "doc"), "cond_iva": g(r, "cond") or "Consumidor Final",
             "actividad": g(r, "act") or "Psicología", "moneda": g(r, "mon") or "Pesos", "valor": g(r, "valor"),
             "sesiones_semana": g(r, "ses") or 1, "dias": str(g(r, "dias") or ""), "estado": g(r, "estado") or "Regular",
             "obs": g(r, "obs") or "", "concepto": _concepto_sesion(g(r, "concepto")),
             "pais": g(r, "pais") or "", "domicilio_ext": g(r, "dom") or "",
             "frecuencia": leer_frecuencia(g(r, "frec") or g(r, "dias")), "referencia": _fecha_iso(g(r, "ult"))}
        if str(d["estado"]).startswith("A demanda"):
            d["estado"] = "A demanda"
        doc = _cuit(d["doc_nro"])
        if doc in por_doc:
            d["id"] = por_doc[doc]["id"]
        err = guardar_ficha(cuit, d)
        if err:
            res["errores"].append(f"Fila {n} ({d['receptor']}): {err}")
            continue
        res["actualizadas" if doc in por_doc else "nuevas"] += 1
        if not leer_dias(d["dias"]):
            res["sin_dias"] += 1
        if d["frecuencia"] == "quincenal":
            res["quincenales"] = res.get("quincenales", 0) + 1
        vals.append((n, d))
    # 13/12/2026: valores fuera de lo habitual (p. ej. un cero de más): más de 4 veces la mediana de su moneda
    import statistics
    for mon in {str(d["moneda"]).upper()[:3] for _, d in vals}:
        xs = [(n, d) for n, d in vals if str(d["moneda"]).upper()[:3] == mon and _num(d["valor"]) > 0]
        if len(xs) >= 4:
            med = statistics.median(_num(d["valor"]) for _, d in xs)
            for n, d in xs:
                v = _num(d["valor"])
                if v > 4 * med or v < med / 4:
                    res.setdefault("avisos", []).append(f"Fila {n} ({d['receptor']}): valor {v:,.0f} muy distinto del "
                                                        f"habitual ({med:,.0f}): ¿un cero de más o de menos?".replace(",", "."))
    return res


# ---------------------------------------------------------------- lo ya facturado (Mis Comprobantes emitidos) 07/12/2026
FACTURAS = {1: "A", 6: "B", 11: "C", 51: "M", 201: "A", 206: "B", 211: "C"}   # solo facturas (no notas)


def _iso(f: str) -> str:
    f = (f or "").strip()
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", f)
    return f"{m[3]}-{m[2]}-{m[1]}" if m else f[:10]


def emitidas(cuit: str, meses: int = 6) -> list[dict]:
    """Facturas emitidas por el contribuyente en los últimos `meses` períodos bajados (las baja el robot de Mis
    Comprobantes: DATOS/<cuit>/<aaaa-mm>/emitidos.csv). Importe: en la A el neto (lo que se carga en la ficha), en la B y
    la C el total; en la moneda original."""
    import csv
    import glob
    from . import datos
    rutas = sorted(glob.glob(os.path.join(datos.DATOS, cuit, "[0-9][0-9][0-9][0-9]-[0-9][0-9]", "emitidos.csv")))[-meses:]
    out = []
    for ruta in rutas:
        per = os.path.basename(os.path.dirname(ruta))
        try:
            with open(ruta, encoding="utf-8-sig", errors="replace") as fh:
                for r in csv.DictReader(fh, delimiter=";"):
                    r = {k.strip(): (v or "").strip() for k, v in r.items() if isinstance(k, str) and not isinstance(v, list)}
                    m = re.match(r"\s*(\d+)", r.get("Tipo") or r.get("Tipo de Comprobante") or "")
                    letra_f = FACTURAS.get(int(m[1])) if m else None
                    if not letra_f:
                        continue
                    neto = sum(_num(r.get(k)) for k in ("Imp. Neto Gravado Total", "Imp. Neto Gravado",
                                                          "Imp. Neto No Gravado", "Imp. Op. Exentas")
                               if k != "Imp. Neto Gravado" or "Imp. Neto Gravado Total" not in r)
                    total = _num(r.get("Imp. Total"))
                    mon = (r.get("Moneda") or "PES").upper()
                    out.append({"periodo": per, "fecha": _iso(r.get("Fecha de Emisión") or r.get("Fecha") or ""),
                                "letra": letra_f, "doc": _cuit(r.get("Nro. Doc. Receptor") or ""),
                                "nombre": (r.get("Denominación Receptor") or "").upper()[:80],
                                "moneda": "DOL" if mon in ("DOL", "USD", "U$S") else "PES",
                                "importe": round(neto if letra_f == "A" and neto else total, 2)})
        except OSError:
            continue
    return out


def control_tope(lo: dict) -> list[dict]:
    """12/12/2026 (Gaby): alerta si con las facturas del lote un monotributista se pasa de su categoría. Factura igual:
    solo avisa. Facturado de los últimos 12 meses (Mis Comprobantes, en pesos) + lo del lote que todavía no se emitió,
    contra el tope anual de la categoría actual (la que lee el robot en el Inicio de Monotributo)."""
    from . import datos, monotributistas as mono
    pend: dict[str, float] = {}
    for it in lo.get("items") or []:
        if it.get("incluir") and not (it.get("resultado") or {}).get("ok") and it.get("moneda", "PES") == "PES":
            em = it.get("emisor") or lo["cuit"]
            pend[em] = pend.get(em, 0.0) + float(it.get("importe") or 0)
    out = []
    topes = mono.categorias()["topes"]
    for em, en_lote in pend.items():
        try:
            if config(em).get("condicion") != "monotributo" and lo.get("tipo") != "monotributistas":
                continue
            actual = str((datos.monotributo_datos(em) or {}).get("categoria") or "").upper()
            em_12 = [e for e in emitidas(em, 12) if e["moneda"] == "PES"]
            hecho = round(sum(e["importe"] for e in em_12), 2)
            total = round(hecho + en_lote, 2)
            nueva = mono.categoria_para(total)
            hasta = max((e["periodo"] for e in em_12), default="")
        except Exception:
            continue
        if actual in topes and nueva and mono.ORDEN.index(nueva) <= mono.ORDEN.index(actual):
            continue
        if not actual and nueva:          # sin la categoría leída: solo se avisa si se pasa de la K
            continue
        out.append({"emisor": em, "actual": actual, "nueva": nueva, "facturado_12m": hecho, "en_lote": round(en_lote, 2),
                    "total": total, "tope_actual": topes.get(actual), "hasta": hasta,
                    "texto": (f"Con estas facturas {em} suma ${total:,.2f} en 12 meses (${hecho:,.2f} facturado"
                              f"{' hasta ' + hasta if hasta else ''} + ${en_lote:,.2f} de este lote)"
                              .replace(",", "X").replace(".", ",").replace("X", ".")
                              + (f": se pasa de la categoría {actual} y le correspondería la {nueva}." if nueva else
                                 ": supera el tope de la categoría K y quedaría fuera del monotributo."))})
    return out


def ultima_emitida(cuit: str, doc: str, moneda: str) -> dict | None:
    xs = [e for e in emitidas(cuit) if e["doc"] == doc and e["moneda"] == moneda and e["importe"] > 0]
    return max(xs, key=lambda e: e["fecha"]) if xs else None


def sugerir_recurrentes(cuit: str, meses: int = 6, minimo: int = 2) -> list[dict]:
    """Receptores facturados en al menos `minimo` meses distintos de los últimos `meses` y que todavía no tienen ficha:
    candidatos a recurrente, con el último importe como valor sugerido (Gaby 07/12/2026: "voy cambiando cuando el
    cliente puede")."""
    ya = {f["doc_nro"] for f in config(cuit)["fichas"] if f["estado"] != "Baja" and f["doc_nro"]}
    por = {}
    for e in emitidas(cuit, meses):
        if e["doc"] and e["doc"] not in ya and len(e["doc"]) in (7, 8, 11) and e["doc"] != cuit:
            por.setdefault(e["doc"], []).append(e)
    out = []
    for doc, xs in por.items():
        pers = sorted({x["periodo"] for x in xs})
        if len(pers) < minimo:
            continue
        u = max(xs, key=lambda x: x["fecha"])
        cond = "Responsable Inscripto" if u["letra"] == "A" else "Consumidor Final"
        out.append({"doc": doc, "receptor": u["nombre"] or doc, "cond_iva": cond, "moneda": u["moneda"], "valor": u["importe"],
                    "ultima": u["fecha"], "meses": len(pers), "por_mes": round(len(xs) / len(pers), 1), "letra": u["letra"],
                    "revisar_cond": u["letra"] != "A" and len(doc) == 11})
    return sorted(out, key=lambda x: (-x["meses"], x["receptor"]))


def receptores_conocidos(cuit: str, meses: int = 12) -> list[dict]:
    """08/12/2026 (planilla de fichas): a quién le facturó en los últimos meses, para el desplegable del receptor
    (al elegirlo se completan CUIT, condición, moneda y el último importe)."""
    por = {}
    for e in emitidas(cuit, meses):
        if e["doc"] and e["importe"] > 0 and (e["doc"] not in por or e["fecha"] >= por[e["doc"]]["fecha"]):
            por[e["doc"]] = e
    return sorted(({"doc": d, "receptor": e["nombre"] or d, "moneda": e["moneda"], "valor": e["importe"],
                    "cond_iva": "Responsable Inscripto" if e["letra"] == "A" else "Consumidor Final", "ultima": e["fecha"]}
                   for d, e in por.items()), key=lambda x: x["receptor"])


def guardar_planilla(cuit: str, filas: list[dict]) -> tuple[int, int, list[str]]:
    """Guarda la planilla de fichas: (guardadas, dadas de baja, errores por fila). Las filas nuevas sin receptor se
    ignoran; una fila con «quitar» tildado pasa a Baja."""
    n = bajas = 0
    errores = []
    for i, d in enumerate(filas, 1):
        if d.get("quitar") and d.get("id"):
            baja_ficha(cuit, d["id"])
            bajas += 1
            continue
        if not d.get("id") and not str(d.get("receptor") or "").strip():
            continue
        err = guardar_ficha(cuit, d)
        if err:
            errores.append(f"fila {i} ({d.get('receptor') or 'sin nombre'}): {err}")
        else:
            n += 1
    return n, bajas, errores


def agregar_sugeridos(cuit: str, docs: list[str], actividad: str = "") -> tuple[int, list[str]]:
    n, errores = 0, []
    sug = {x["doc"]: x for x in sugerir_recurrentes(cuit)}
    for d in docs:
        x = sug.get(d)
        if not x:
            continue
        err = guardar_ficha(cuit, {"tipo": "recurrente", "receptor": x["receptor"], "doc_nro": x["doc"], "cond_iva": x["cond_iva"],
                                   "actividad": actividad, "moneda": x["moneda"], "valor": x["valor"], "estado": "Regular",
                                   "obs": f"Desde lo facturado: última {x['ultima']}, {x['meses']} meses"
                                          + ("; confirmar la condición de IVA del receptor" if x["revisar_cond"] else "")})
        if err:
            errores.append(f"{x['receptor']}: {err}")
        else:
            n += 1
    return n, errores


def cuit_valido(c) -> bool:
    d = _cuit(c)
    if len(d) != 11:
        return False
    s = sum(int(a) * b for a, b in zip(d[:10], [5, 4, 3, 2, 7, 6, 5, 4, 3, 2]))
    v = 11 - s % 11
    v = 0 if v == 11 else (9 if v == 10 else v)
    return v == int(d[10])


# ---------------------------------------------------------------- días hábiles
def feriados() -> set[str]:
    return set(_leer(_ruta("feriados.json"), []))


def habil(d: dt.date) -> bool:
    return d.weekday() < 5 and d.isoformat() not in feriados()


def siguiente_habil(d: dt.date) -> dt.date:
    d += dt.timedelta(days=1)
    while not habil(d):
        d += dt.timedelta(days=1)
    return d


def primer_habil_del_mes(anio: int, mes: int) -> dt.date:
    d = dt.date(anio, mes, 1)
    while not habil(d):
        d += dt.timedelta(days=1)
    return d


# ---------------------------------------------------------------- lotes
def _ruta_lote(lid: str) -> str:
    if not re.fullmatch(r"[\w-]{6,80}", lid or ""):
        raise ErrorFacturador("Lote inválido")
    return _ruta("lotes", f"{lid}.json")


def lote(lid: str) -> dict | None:
    lo = _leer(_ruta_lote(lid), None)
    if lo:
        _mezclar_resultados(lo)
    return lo


def guardar_lote(lo: dict) -> None:
    _guardar(_ruta_lote(lo["id"]), lo)


def lotes(cuit: str | None = None, abiertos: bool = False) -> list[dict]:
    try:
        ns = sorted(os.listdir(os.path.join(BASE, "lotes")), reverse=True)
    except OSError:
        return []
    out = []
    for n in ns:
        if not n.endswith(".json"):
            continue
        lo = _leer(os.path.join(BASE, "lotes", n), None)
        if not lo or (cuit and lo["cuit"] != cuit):
            continue
        _mezclar_resultados(lo)
        if abiertos and lo["estado"] in ("emitido", "anulado"):
            continue
        out.append(lo)
    return out


def _item(c: dict, n: int, lid: str, f: dict | None, *, emisor: str, emisor_cond: str, pv: int, ambiente: str,
          receptor: str, doc_nro: str, cond_iva: str, desc: str, importe: float, moneda: str, iva: str,
          fecha_serv: str, auto: bool, motivo: str = "", concepto: int = 2, ext: dict | None = None) -> dict:
    le = letra({"condicion": emisor_cond}, cond_iva)
    it = {"id": f"{lid}-{n:03d}", "ficha": f["id"] if f else "", "emisor": emisor, "emisor_cond": emisor_cond,
          "pv": pv, "ambiente": ambiente, "letra": le, "receptor": receptor,
          "doc_nro": doc_nro, "cond_iva": cond_iva, "concepto": concepto, "desc": desc[:300], "importe": round(importe, 2),
          "moneda": moneda, "iva": iva, "fecha_serv": fecha_serv, "auto": auto, "incluir": auto, "motivo": motivo,
          "resultado": None}
    if le == "E":                    # 09/12/2026: factura E: su punto de venta, sin IVA, con país y domicilio del cliente
        x = {k: ((ext or {}).get(k) or (f or {}).get(k) or "") for k in ("pais", "domicilio_ext", "id_fiscal_ext", "tipo_persona_ext")}
        it.update(x, pv=int(c.get("pv_e") or 0), iva="exento", doc_nro="")
        falta = [t for t, v in (("el punto de venta E del emisor", it["pv"]), ("el país", x["pais"]),
                                ("el domicilio del cliente", x["domicilio_ext"])) if not v]
        if falta:
            it.update(auto=False, incluir=False, motivo="Factura E: falta " + ", ".join(falta))
    return it


def _concepto_sesion(t) -> str:
    """09/12/2026 (planilla de la psicóloga): el texto propio de cada paciente (obra social, N.º de afiliado,
    diagnóstico, matrícula). Se le saca el "F sesion:" del final: lo agrega el facturador con la fecha."""
    t = re.sub(r"\s+", " ", str(t or "")).strip()
    return re.sub(r"\s*F\.?\s*(sesi[oó]n|clase):?\s*$", "", t, flags=re.I).strip()


def _desc_sesion(f: dict, act: dict) -> str:
    return _concepto_sesion(f.get("concepto")) or act["desc"]


def _etiqueta_fecha(f: dict) -> str:
    """13/12/2026 (Gaby): en los cursos no va «sesión»: «F clase:»."""
    return "F clase" if re.search(r"curso|capacit|clase|taller", _sin_acentos(f.get("actividad")) or "") else "F sesion"


def _f_sesion(d: dt.date) -> str:
    return f"{d.day}-{d.month}-{d.strftime('%y')}"


def armar_semana(cuit: str, viernes: dt.date, por: str = "sistema") -> dict:
    """Sesiones de sábado a viernes. Una factura por sesión."""
    c = config(cuit)
    desde = viernes - dt.timedelta(days=6)
    lid = f"{cuit}-S{viernes:%Y%m%d}"
    if os.path.exists(_ruta_lote(lid)):
        raise ErrorFacturador("La semana ya está armada")
    items, n = [], 0
    # 13/12/2026 (Gaby: «este mes ya le facturó el que hace las facturas»): si en Mis Comprobantes ya hay una factura
    # a ese receptor con fecha de esta semana (hecha por fuera del facturador), no sale sola: queda para confirmar.
    try:
        ya = {}
        for e in emitidas(cuit, meses=2):
            if e["doc"] and desde.isoformat() <= e["fecha"] <= (viernes + dt.timedelta(days=3)).isoformat():
                ya.setdefault(e["doc"], []).append(e["fecha"])
    except Exception:
        ya = {}
    for f in c["fichas"]:
        if f["tipo"] != "sesiones" or f["estado"] in ("A demanda", "Baja", "Ocasional / ¿de baja?", FUERA):
            continue
        act = c["actividades"].get(f["actividad"]) or next(iter(c["actividades"].values()))
        base = dict(emisor=cuit, emisor_cond=c["condicion"], pv=c["pv"], ambiente=c["ambiente"], receptor=f["receptor"],
                    doc_nro=f["doc_nro"], cond_iva=f["cond_iva"], importe=f["valor"], moneda=f["moneda"],
                    iva=act["iva"] if c["condicion"] == "RI" else "C")
        if not f["dias"]:
            n += 1
            items.append(_item(c, n, lid, f, **base, desc=_desc_sesion(f, act), fecha_serv="", auto=False,
                               motivo="Sin día de sesión en la ficha: poner la fecha a mano o completar la ficha"))
            continue
        frec = f.get("frecuencia") or "semanal"
        ref = None
        try:
            ref = dt.date.fromisoformat(f.get("referencia") or "")
        except ValueError:
            pass
        for k in range(7):
            d = desde + dt.timedelta(days=k)
            if d.weekday() in f["dias"]:
                motivo = "" if f["estado"] == "Regular" else f"Ficha «{f['estado']}»: confirmar a mano"
                if frec == "quincenal":      # cada dos semanas, contando desde la última sesión facturada
                    if ref and ((d - ref).days // 7) % 2 == 1:
                        continue
                    if not ref:
                        motivo = "Quincenal sin fecha de la última sesión: confirmar si esta semana tiene sesión"
                elif frec == "mensual":
                    if ref and (d - ref).days < 25:
                        continue
                    motivo = motivo or "Mensual: confirmar la fecha de la sesión"
                if f["doc_nro"] in ya:
                    motivo = (f"Ya hay factura a este receptor del {', '.join(sorted(set(ya[f['doc_nro']])))} hecha por fuera "
                              "del facturador: confirmar para no facturar dos veces")
                n += 1
                auto = not motivo
                items.append(_item(c, n, lid, f, **base, desc=f"{_desc_sesion(f, act)} {_etiqueta_fecha(f)}: {_f_sesion(d)}",
                                   fecha_serv=d.isoformat(), auto=auto, motivo=motivo))
                if auto and frec != "semanal":
                    f["referencia"] = d.isoformat()
    lo = {"id": lid, "cuit": cuit, "razon_social": c["razon_social"], "tipo": "semanal",
          "periodo": f"{desde:%d/%m} al {viernes:%d/%m/%Y}", "creado": dt.datetime.now().isoformat(timespec="seconds"),
          "creado_por": por, "estado": "borrador", "avisos": [], "items": items, "confirmado_por": ""}
    guardar_lote(lo)
    guardar_config(c)                    # referencia de las quincenales / mensuales
    return lo


def armar_mes(cuit: str, anio: int, mes: int, por: str = "sistema") -> dict:
    """Recurrentes (honorarios) y alquileres del mes. Alquiler: por mes adelantado."""
    c = config(cuit)
    lid = f"{cuit}-M{anio:04d}{mes:02d}"
    if os.path.exists(_ruta_lote(lid)):
        raise ErrorFacturador("El mes ya está armado")
    ini = dt.date(anio, mes, 1)
    fin = (ini.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
    items, n = [], 0
    for f in c["fichas"]:
        if f["tipo"] not in ("recurrente", "alquiler") or f["estado"] in ("Baja", FUERA):
            continue
        motivo, auto = "", f["estado"] == "Regular"
        if f["tipo"] == "alquiler":
            if f["desde"] and f["desde"] > fin.isoformat():
                continue
            if f["hasta"] and f["hasta"] < ini.isoformat():
                motivo, auto = f"Contrato vencido el {f['hasta']}: no se factura salvo que se renueve", False
            if f["rescindido"] and f["rescindido"] < ini.isoformat():
                continue
        if f["proximo_ajuste"] and f["proximo_ajuste"] <= fin.isoformat():
            motivo = (motivo + "; " if motivo else "") + \
                f"Toca ajuste ({f['ajuste_nota'] or 'según contrato'}): decidir el valor antes de emitir"
            auto = False
        valor = f["valor"]
        if f["tipo"] == "recurrente" and f["doc_nro"]:
            # 07/12/2026 (Gaby): el valor va SUGERIDO; si después de cargarlo se facturó otro importe (lo cambió cuando
            # el cliente pudo), se sugiere el de la última factura emitida.
            u = ultima_emitida(cuit, f["doc_nro"], f["moneda"])
            if u and u["fecha"] >= (f.get("valor_fecha") or "") and abs(u["importe"] - valor) > 0.005:
                valor = u["importe"]
                motivo = (motivo + "; " if motivo else "") + f"Valor sugerido: el de la última factura ({u['fecha']})"
        act = c["actividades"].get(f["actividad"]) or next(iter(c["actividades"].values()))
        mref = f.get("mes_ref", mes_ref_defecto(f["tipo"]))
        desc = (concepto_con_mes(f["concepto"], mref, ini) if f["concepto"] else "") \
            or (f"Alquiler {ini:%m/%Y}" if f["tipo"] == "alquiler" else concepto_con_mes("Honorarios", mref, ini))
        p_desde, p_hasta = mes_facturado(mref, ini)          # 08/12/2026: período facturado = el mes de la columna Mes
        n += 1
        it = _item(c, n, lid, f, emisor=cuit, emisor_cond=c["condicion"], pv=c["pv"], ambiente=c["ambiente"],
                   receptor=f["receptor"], doc_nro=f["doc_nro"], cond_iva=f["cond_iva"], desc=desc,
                   importe=valor, moneda=f["moneda"], iva=act["iva"] if c["condicion"] == "RI" else "C",
                   fecha_serv=p_desde.isoformat(), auto=auto, motivo=motivo)
        it["serv_hasta"] = p_hasta.isoformat()
        items.append(it)
    lo = {"id": lid, "cuit": cuit, "razon_social": c["razon_social"], "tipo": "mensual", "periodo": f"{ini:%m/%Y}",
          "creado": dt.datetime.now().isoformat(timespec="seconds"), "creado_por": por, "estado": "borrador",
          "avisos": [], "items": items, "confirmado_por": "", "serv_hasta": fin.isoformat()}
    guardar_lote(lo)
    return lo


def armar_planilla(cuit_empresa: str, periodo: str, razon_social: str, por: str) -> dict:
    """Monotributistas de un cliente (Bianchi, Techsite): facturas C con lo INFORMADO en el módulo Monotributistas.
    No usa 'completar hasta el tope': solo lo que el cliente informó."""
    from . import monotributistas as mt
    lid = f"{cuit_empresa}-P{periodo.replace('-', '')}-{uuid.uuid4().hex[:4]}"
    items, n = [], 0
    for x in mt.facturas(cuit_empresa, periodo, razon_social):
        cm = config(x["cuit_monotributista"])
        doc = _cuit(x["cuit_receptor"])
        cond = "Consumidor Final" if not doc else "Responsable Inscripto"
        motivo, auto = "", True
        if not cm["pv"]:
            motivo, auto = "Este monotributista no tiene punto de venta web service cargado (Facturador → alta)", False
        if x["receptor"] == "a asignar":
            motivo, auto = "Trabajo sin cliente asignado: completar receptor en Monotributistas", False
        n += 1
        a, m = int(periodo[:4]), int(periodo[5:])
        it = _item(cm, n, lid, None, emisor=x["cuit_monotributista"], emisor_cond="monotributo", pv=cm["pv"],
                   ambiente=cm["ambiente"], receptor=x["receptor"] if doc else "Consumidor final", doc_nro=doc,
                   cond_iva=cond, desc=x["concepto"] or "Servicios", importe=x["importe"], moneda="PES", iva="C",
                   fecha_serv=dt.date(a, m, 1).isoformat(), auto=auto, motivo=motivo)
        it["monotributista"] = x["monotributista"]
        items.append(it)
    lo = {"id": lid, "cuit": cuit_empresa, "razon_social": razon_social, "tipo": "monotributistas", "periodo": periodo,
          "creado": dt.datetime.now().isoformat(timespec="seconds"), "creado_por": por, "estado": "borrador",
          "avisos": [], "items": items, "confirmado_por": ""}
    guardar_lote(lo)
    return lo


MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]


# 08/12/2026 (Gaby): columna «Mes» al lado del concepto: «Honorarios» + mes en curso → «Honorarios diciembre 2026»
MES_REF = {"actual": "mes en curso", "anterior": "mes anterior", "siguiente": "mes siguiente", "": "sin mes"}


def mes_ref_defecto(tipo: str) -> str:
    """Gaby 08/12/2026: los honorarios se cobran por mes vencido; los alquileres, por mes adelantado (el en curso)."""
    return "anterior" if tipo == "recurrente" else "actual"


def mes_facturado(mes_ref: str, ini: dt.date) -> tuple[dt.date, dt.date]:
    """(desde, hasta) del mes que se factura, según la columna Mes; «sin mes» = el mes del lote."""
    d = {"anterior": -1, "siguiente": 1}.get(mes_ref or "", 0)
    m0 = ini.year * 12 + ini.month - 1 + d
    desde = dt.date(m0 // 12, m0 % 12 + 1, 1)
    hasta = (desde.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
    return desde, hasta


def concepto_con_mes(concepto: str, mes_ref: str, ini: dt.date) -> str:
    if "{mes" in (concepto or "") or not mes_ref:
        return con_mes(concepto, ini)
    d = {"anterior": -1, "siguiente": 1}.get(mes_ref, 0)
    m0 = ini.year * 12 + ini.month - 1 + d
    f = dt.date(m0 // 12, m0 % 12 + 1, 1)
    return f"{concepto.strip()} {MESES[f.month - 1]} {f.year}".strip()


def con_mes(texto: str, fecha: dt.date) -> str:
    """08/12/2026: «Honorarios {mes}» → «Honorarios diciembre 2026»; {mm/aaaa} → 12/2026."""
    return (texto or "").replace("{mes}", f"{MESES[fecha.month - 1]} {fecha.year}").replace("{mm/aaaa}", f"{fecha:%m/%Y}")


def _item_suelto(c: dict, n: int, lid: str, d: dict) -> dict:
    f = next((x for x in c["fichas"] if x["id"] == d.get("ficha")), None) if d.get("ficha") else None
    if not f and d.get("doc_nro"):              # 08/12/2026: la planilla elige por CUIT: si tiene ficha, se usa
        doc0 = _cuit(d.get("doc_nro"))
        f = next((x for x in c["fichas"] if x["doc_nro"] == doc0 and x["estado"] != "Baja"), None)
    if not f and d.get("receptor"):             # 09/12/2026: del exterior no hay CUIT: se busca la ficha por el nombre
        nom = str(d["receptor"]).strip().upper()
        f = next((x for x in c["fichas"] if x["receptor"] == nom and x["estado"] != "Baja"
                  and x.get("cond_iva") == "Cliente del Exterior"), None)
    receptor = (d.get("receptor") or (f or {}).get("receptor") or "").strip().upper()[:120]
    doc = _cuit(d.get("doc_nro") or (f or {}).get("doc_nro") or "")
    cond = d.get("cond_iva") or (f or {}).get("cond_iva") or "Consumidor Final"
    importe = _num(d.get("importe"))
    desc = (d.get("concepto") or "").strip()
    moneda = d.get("moneda") if d.get("moneda") in ("PES", "DOL") else "PES"
    iva = d.get("iva") if c["condicion"] == "RI" else "C"
    try:
        fecha = dt.date.fromisoformat(d.get("fecha_serv") or dt.date.today().isoformat())
    except ValueError:
        raise ErrorFacturador("Fecha del servicio inválida")
    tipo_c = int(_num(d.get("tipo_concepto")) or 2)
    if cond not in COND_RECEPTOR:
        raise ErrorFacturador("Condición de IVA del receptor inválida")
    if c["condicion"] == "RI" and iva not in IVAS:
        raise ErrorFacturador("Elegí el IVA de la factura")
    if not receptor and cond != "Consumidor Final":
        raise ErrorFacturador("Falta el receptor")
    exterior = cond == "Cliente del Exterior"
    if cond != "Consumidor Final" and not exterior and not cuit_valido(doc):
        raise ErrorFacturador("El receptor necesita un CUIT válido")
    ext = {k: (str(d.get(k) or "").strip() or (f or {}).get(k) or "") for k in ("pais", "domicilio_ext", "id_fiscal_ext", "tipo_persona_ext")}
    if exterior and not (ext["pais"] and ext["domicilio_ext"]):
        raise ErrorFacturador("Factura E (cliente del exterior): faltan el país y el domicilio del cliente")
    if exterior and not c.get("pv_e"):
        raise ErrorFacturador("Factura E: el emisor no tiene punto de venta de exportación (Punto de venta E)")
    if importe <= 0:
        raise ErrorFacturador("Falta el importe")
    if not desc:
        raise ErrorFacturador("Falta el concepto (lo que dice la factura)")
    if tipo_c not in (1, 2, 3):
        raise ErrorFacturador("Concepto de ARCA inválido")
    return _item(c, n, lid, f, emisor=c["cuit"], emisor_cond=c["condicion"], pv=c["pv"], ambiente=c["ambiente"],
                 receptor=receptor or "Consumidor final", doc_nro=doc, cond_iva=cond, desc=con_mes(desc, fecha),
                 importe=importe, moneda=moneda, iva=iva, fecha_serv=fecha.isoformat(), auto=True,
                 motivo="Factura suelta", concepto=tipo_c, ext=ext)


def facturas_sueltas(cuit: str, filas: list[dict], por: str) -> dict:
    """Una o varias facturas de una sola vez (Gaby 08/12/2026: "un adicional o algo nuevo" de cualquier cliente,
    también de los recurrentes). Quedan como un lote para revisar y confirmar; no mandan avisos ni se emiten solas.
    Las filas vacías se ignoran; si alguna tiene un error, no se arma nada y se dice cuál."""
    c = config(cuit)
    lid = f"{cuit}-U{dt.datetime.now():%Y%m%d%H%M%S}-{uuid.uuid4().hex[:4]}"
    items, errores = [], []
    for k, d in enumerate(filas, 1):
        if not any(str(d.get(x) or "").strip() for x in ("receptor", "doc_nro", "concepto", "importe", "ficha")):
            continue
        try:
            items.append(_item_suelto(c, len(items) + 1, lid, d))
        except ErrorFacturador as e:
            errores.append(f"fila {k}: {e}")
    if errores:
        raise ErrorFacturador(" · ".join(errores))
    if not items:
        raise ErrorFacturador("No hay ninguna factura cargada")
    fechas = sorted(i["fecha_serv"] for i in items)
    lo = {"id": lid, "cuit": cuit, "razon_social": c["razon_social"], "tipo": "suelta",
          "periodo": f"{dt.date.fromisoformat(fechas[-1]):%m/%Y}", "creado": dt.datetime.now().isoformat(timespec="seconds"),
          "creado_por": por, "estado": "borrador", "avisos": [], "items": items, "confirmado_por": "",
          "serv_hasta": fechas[-1] if len(set(fechas)) == 1 else ""}   # fechas distintas: cada una la suya
    guardar_lote(lo)
    return lo


def factura_suelta(cuit: str, d: dict, por: str) -> dict:
    return facturas_sueltas(cuit, [d], por)


# ---------------------------------------------------------------- confirmar y emitir
def aplicar_cambios(lo: dict, form: dict) -> None:
    """Cambios de la pantalla: incluir sí/no, importe, fecha de sesión. Renglón extra: 'extra_*'."""
    for it in lo["items"]:
        if it.get("resultado") and it["resultado"].get("ok"):
            continue
        k = it["id"]
        it["incluir"] = form.get(f"incluir_{k}") == "1"
        if form.get(f"importe_{k}"):
            v = _num(form[f"importe_{k}"])
            if v > 0 and abs(v - it["importe"]) > 0.005:
                it["importe"] = round(v, 2)
                it["valor_cambiado"] = True
        fs = form.get(f"fecha_{k}") or ""
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", fs) and fs != it["fecha_serv"]:
            it["fecha_serv"] = fs
            d = dt.date.fromisoformat(fs)
            if lo.get("tipo") == "semanal" or re.search(r"F (sesion|clase):", it["desc"]):
                if re.search(r"F (sesion|clase): [\d-]+$", it["desc"]):
                    it["desc"] = re.sub(r"(F (?:sesion|clase)): [\d-]+$", lambda m: f"{m[1]}: {_f_sesion(d)}", it["desc"])
                else:
                    it["desc"] = it["desc"] + f" F sesion: {_f_sesion(d)}"
        if f"cv_enviada_{k}" in form:            # 08/12/2026: condición de venta elegida al facturar (una o varias)
            from .factura import COND_VENTA
            elegidas = form.getlist(f"cv_{k}") if hasattr(form, "getlist") else (form.get(f"cv_{k}") or [])
            if isinstance(elegidas, str):
                elegidas = [elegidas]
            it["cond_venta"] = [x for x in elegidas if x in COND_VENTA]
        fh = form.get(f"hasta_{k}") or ""
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", fh):
            it["serv_hasta"] = max(fh, it["fecha_serv"])          # período facturado editable (08/12/2026)
        if it["incluir"] and not it["fecha_serv"]:
            it["incluir"] = False
            it["motivo"] = "Falta la fecha de la sesión"


def confirmar(lid: str, usuario: str, form: dict | None = None, automatico: bool = False) -> dict:
    lo = lote(lid)
    if not lo:
        raise ErrorFacturador("No existe el lote")
    if lo["estado"] in ("anulado",):
        raise ErrorFacturador("El lote está anulado")
    if form is not None:
        aplicar_cambios(lo, form)
    pend = [it for it in lo["items"] if it["incluir"] and not (it.get("resultado") or {}).get("ok")]
    for it in pend:
        if not it["pv"]:
            raise ErrorFacturador(f"{it['receptor']}: el emisor no tiene punto de venta web service configurado")
    # 07/12/2026: el importe confirmado a mano en un recurrente / alquiler queda como valor de la ficha (próxima sugerencia)
    if lo["tipo"] == "mensual" and any(it.get("valor_cambiado") for it in pend):
        c = config(lo["cuit"])
        for it in pend:
            f = next((x for x in c["fichas"] if x["id"] == it.get("ficha")), None)
            if it.get("valor_cambiado") and f:
                f["valor"], f["valor_fecha"] = it["importe"], dt.date.today().isoformat()
        guardar_config(c)
    lo["confirmado_por"] = "sistema (sin respuesta al 2º aviso)" if automatico else usuario
    lo["confirmado"] = dt.datetime.now().isoformat(timespec="seconds")
    lo["estado"] = "emitiendo" if pend else ("emitido" if any((i.get("resultado") or {}).get("ok") for i in lo["items"]) else "confirmado")
    guardar_lote(lo)
    if pend:
        from . import pedidos
        pedidos.encolar_facturador_emitir(lo, pend, lo["confirmado_por"])
    return lo


def anular(lid: str, usuario: str) -> None:
    lo = lote(lid)
    if lo and not any((i.get("resultado") or {}).get("ok") for i in lo["items"]):
        lo["estado"], lo["anulado_por"] = "anulado", usuario
        guardar_lote(lo)


def _mezclar_resultados(lo: dict) -> None:
    """Lee lo que publicó el robot (CAE o error) y actualiza el estado del lote."""
    r = _leer(os.path.join(PUBLICO, "facturador", f"{lo['id']}.json"), {}) if re.fullmatch(r"[\w-]+", lo["id"]) else {}
    if not r:
        return
    for it in lo["items"]:
        if it["id"] in r:
            it["resultado"] = r[it["id"]]
    if lo["estado"] == "emitiendo":
        pend = [i for i in lo["items"] if i["incluir"] and not i.get("resultado")]
        if not pend:
            lo["estado"] = "emitido" if all(i["resultado"].get("ok") for i in lo["items"] if i["incluir"]) else "con errores"


# ---------------------------------------------------------------- avisos
def _destinatarios(cuit: str, segundo: bool) -> tuple[list[str], list[str]]:
    from . import usuarios
    lista = usuarios.listar()            # (usuario, nombre, rol, activo, ultimo_ingreso, email)
    mail = {u[0]: u[5] for u in lista if u[3] and u[5]}
    sup = [u[5] for u in lista if u[3] and u[2] == "supervisor" and u[5]]
    enc = (usuarios.datos_cliente(cuit) or {}).get("encargado") or ""
    para = [mail[enc]] if enc in mail else []
    if not para:
        return sup, []
    return para, (sup if segundo else [])


def _texto_aviso(lo: dict, n: int, limite: dt.date) -> tuple[str, str]:
    inc = [i for i in lo["items"] if i["incluir"]]
    rev = [i for i in lo["items"] if not i["incluir"] and not (i.get("resultado") or {}).get("ok")]
    tot = {}
    for i in inc:
        tot[i["moneda"]] = tot.get(i["moneda"], 0) + i["importe"]
    t = " + ".join(f"{'USD' if m == 'DOL' else '$'} {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
                   for m, v in tot.items()) or "—"
    asunto = (f"{'2º aviso - ' if n == 2 else ''}Facturación {lo['tipo']} de {lo['razon_social'] or lo['cuit']} "
              f"({lo['periodo']}): confirmar")
    link = f"{URL_WEB}/facturador/lote/{lo['id']}" if URL_WEB else f"/facturador/lote/{lo['id']}"
    cuerpo = (f"Hola,\n\nEstá armada la facturación {lo['tipo']} de {lo['razon_social'] or lo['cuit']} "
              f"(CUIT {lo['cuit']}), período {lo['periodo']}.\n\n"
              f"  Facturas listas para emitir: {len(inc)}  ({t})\n"
              f"  Renglones que necesitan revisión (no se emiten solos): {len(rev)}\n\n"
              f"Revisalas y confirmá acá: {link}\n\n")
    if n == 1:
        cuerpo += f"Si nadie confirma, el {limite:%d/%m} sale un segundo aviso.\n"
    elif config(lo["cuit"]).get("emision_automatica"):
        cuerpo += (f"SEGUNDO AVISO. Si nadie confirma, el {limite:%d/%m} desde las {HORA_AVISO} h el sistema emite "
                   f"igual las {len(inc)} facturas listas. Los renglones a revisar quedan pendientes.\n")
    else:
        cuerpo += ("SEGUNDO AVISO. Este contribuyente no tiene emisión automática: no se emite nada hasta que "
                   "alguien confirme.\n")
    return asunto, cuerpo + "\nFacturador del estudio"


def _avisar(lo: dict, n: int, limite: dt.date, ahora: dt.datetime) -> None:
    para, cc = _destinatarios(lo["cuit"], segundo=n == 2)
    asunto, cuerpo = _texto_aviso(lo, n, limite)
    try:
        from . import pedidos
        pedidos.encolar_facturador_aviso(lo["cuit"], para, cc, asunto, cuerpo)
        enviado = "encolado" if para else "sin destinatario (cargar mail del encargado o de la supervisora)"
    except Exception as e:                      # sin bandeja: queda igual en la web
        enviado = f"no se pudo encolar: {e}"
    lo["avisos"].append({"n": n, "fecha": ahora.isoformat(timespec="minutes"), "para": para, "cc": cc, "mail": enviado,
                         "limite": limite.isoformat()})
    lo["estado"] = f"aviso{n}"


def ciclo(ahora: dt.datetime | None = None) -> list[str]:
    """Lo que corre el cron: arma los lotes que tocan, manda avisos y emite los vencidos. Devuelve un registro."""
    ahora = ahora or dt.datetime.now()
    hoy, reg = ahora.date(), []
    if ahora.hour < HORA_AVISO:
        return reg
    for c in contribuyentes():
        if not c["activo"] or not c["pv"]:
            continue
        hay_ses = any(f["tipo"] == "sesiones" and f["estado"] != "Baja" for f in c["fichas"])
        hay_mes = any(f["tipo"] in ("recurrente", "alquiler") and f["estado"] != "Baja" for f in c["fichas"])
        # viernes (o el último hábil de la semana si el viernes es feriado)
        ult_habil = max((hoy - dt.timedelta(days=hoy.weekday()) + dt.timedelta(days=k) for k in range(5)
                         if habil(hoy - dt.timedelta(days=hoy.weekday()) + dt.timedelta(days=k))), default=None)
        if hay_ses and hoy == ult_habil:
            viernes = hoy + dt.timedelta(days=4 - hoy.weekday())
            try:
                armar_semana(c["cuit"], viernes)
                reg.append(f"{c['cuit']}: semana armada")
            except ErrorFacturador:
                pass
        if hay_mes and hoy == primer_habil_del_mes(hoy.year, hoy.month):
            try:
                armar_mes(c["cuit"], hoy.year, hoy.month)
                reg.append(f"{c['cuit']}: mes armado")
            except ErrorFacturador:
                pass
    for lo in lotes(abiertos=True):
        if lo["tipo"] in ("monotributistas", "suelta"):
            continue                            # lo confirma quien lo cargó; no manda avisos ni se emite solo
        if lo["estado"] == "borrador":
            _avisar(lo, 1, siguiente_habil(hoy), ahora)
            guardar_lote(lo)
            reg.append(f"{lo['id']}: aviso 1")
        elif lo["estado"] == "aviso1" and hoy >= dt.date.fromisoformat(lo["avisos"][-1]["limite"]):
            _avisar(lo, 2, siguiente_habil(hoy), ahora)
            guardar_lote(lo)
            reg.append(f"{lo['id']}: aviso 2")
        elif lo["estado"] == "aviso2" and hoy >= dt.date.fromisoformat(lo["avisos"][-1]["limite"]):
            if not config(lo["cuit"]).get("emision_automatica"):
                continue                        # sin emisión automática: espera a que alguien confirme
            try:
                confirmar(lo["id"], "sistema", automatico=True)
                reg.append(f"{lo['id']}: emitido sin respuesta al 2º aviso")
            except ErrorFacturador as e:
                reg.append(f"{lo['id']}: no se pudo emitir solo: {e}")
    try:                                        # 12/12/2026: facturación nocturna a consumidor final de los puesteros
        from . import puesto_nocturna
        reg += puesto_nocturna.ciclo(ahora)
    except Exception as e:
        reg.append(f"facturación nocturna: {e}")
    return reg


def _main():
    if len(sys.argv) > 1 and sys.argv[1] == "ciclo":
        for r in ciclo():
            print(r)
    else:
        print(__doc__)


if __name__ == "__main__":
    _main()



# ---------------------------------------------------------------- envío al cliente (08/12/2026)
def _compartidos() -> dict:
    return _leer(os.path.join(BASE, "compartidos.json"), {})


def link_compartido(lid: str, iid: str, dias: int = 60) -> str:
    """Token privado (imposible de adivinar) para que el cliente abra su factura sin usuario. Vence a los `dias`."""
    import secrets
    comp = _compartidos()
    hoy = dt.date.today().isoformat()
    comp = {k: v for k, v in comp.items() if v.get("vence", "") >= hoy}
    tok = next((k for k, v in comp.items() if v["lid"] == lid and v["iid"] == iid), None)
    if not tok:
        tok = secrets.token_urlsafe(24)
        comp[tok] = {"lid": lid, "iid": iid, "vence": (dt.date.today() + dt.timedelta(days=dias)).isoformat()}
        _guardar(os.path.join(BASE, "compartidos.json"), comp)
    return tok


def abrir_compartido(tok: str) -> tuple[dict, dict] | None:
    if not re.fullmatch(r"[\w-]{20,64}", tok or ""):
        return None
    v = _compartidos().get(tok)
    if not v or v.get("vence", "") < dt.date.today().isoformat():
        return None
    lo = lote(v["lid"])
    it = next((x for x in (lo or {}).get("items") or [] if x["id"] == v["iid"]), None)
    if not it or not (it.get("resultado") or {}).get("ok"):
        return None
    return lo, it


def contacto(lo: dict, it: dict) -> dict:
    """Teléfono y mail del receptor: los de su ficha en el facturador."""
    c = config(it.get("emisor") or lo["cuit"])
    f = next((x for x in c["fichas"] if x["id"] == it.get("ficha")), None) or \
        next((x for x in c["fichas"] if it.get("doc_nro") and x["doc_nro"] == it["doc_nro"] and x["estado"] != "Baja"), None)
    return {"telefono": (f or {}).get("telefono", ""), "email": (f or {}).get("email", "")}


def grupo_envio(lo: dict, it: dict, medio: str = "") -> list[dict]:
    """Gaby 08/12/2026: las facturas emitidas del lote al mismo receptor (y mismo emisor) van en un solo mensaje.
    Con medio 'whatsapp' / 'mail' también las de OTROS receptores con el mismo teléfono / mail en su ficha (New Concept
    y NC Supplies: dos empresas, el mismo contacto)."""
    def clave(x):
        return (x.get("emisor") or lo["cuit"], x.get("doc_nro") or x.get("ficha") or x.get("receptor") or x["id"])

    def contacto_de(x):
        c = contacto(lo, x)
        if medio == "whatsapp":
            return re.sub(r"\D", "", c.get("telefono") or "")[-10:]
        if medio == "mail":
            return (c.get("email") or "").strip().lower()
        return ""
    ok = [x for x in lo.get("items") or [] if (x.get("resultado") or {}).get("ok")]
    mio = contacto_de(it) if medio else ""
    sel = [x for x in ok if clave(x) == clave(it) or (mio and contacto_de(x) == mio)]
    claves = {clave(x) for x in sel}                  # y todas las facturas de esos receptores
    return [x for x in ok if clave(x) in claves] or [it]


def texto_envio_grupo(lo: dict, items: list[dict], links: list[str] | None = None) -> str:
    if len(items) == 1:
        return texto_envio(lo, items[0], (links or [""])[0])
    from .factura import importes
    lineas = []
    for n, x in enumerate(items):
        r = x.get("resultado") or {}
        tot = importes(x, r.get("total"))["total"]
        mon = "USD" if x.get("moneda") == "DOL" else "$"
        num = f"{tot:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        otro = len({y.get("doc_nro") or y.get("receptor") for y in items}) > 1
        ln = (f"• Factura {r.get('numero', '')}" + (f" a {x.get('receptor', '')}" if otro else "")
              + f" por {x.get('desc', '')}: {mon} {num}")
        if links and links[n]:
            ln += f"\n  {links[n]}"
        lineas.append(ln)
    return (f"Hola, te envío las facturas de {lo.get('razon_social') or ''}:\n" + "\n".join(lineas)
            + ("\nPodés verlas y descargarlas en cada link." if links else "") + "\nSaludos.")


def texto_envio(lo: dict, it: dict, link: str = "") -> str:
    r = it.get("resultado") or {}
    from .factura import importes
    tot = importes(it, r.get("total"))["total"]
    mon = "USD" if it.get("moneda") == "DOL" else "$"
    num = f"{tot:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    t = f"Hola, te envío la factura {r.get('numero', '')} de {lo.get('razon_social') or ''} por {it.get('desc', '')}: {mon} {num}"
    return t + (f"\nPodés verla y descargarla acá: {link}" if link else "") + "\nSaludos."
