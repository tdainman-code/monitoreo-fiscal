"""Biblioteca de importables mensuales (especificación de Gaby del 25/11/2026, parte 1) — versión 1.

Por cliente, período y fuente: estado (bajado / sin movimientos / pendiente / error), detalle normalizado (una fila
por comprobante), totales del mes y saldos del mes anterior, con descarga en Excel (o todo el mes en .zip).

Esta versión usa lo que los robots YA bajan (no entra a ningún portal):
  ARCA · Mis Retenciones (impositivas: SICORE 767 y SIRE 216)   DATOS/<cuit>/mis_retenciones/<fecha>.json
  ARCA · Percepciones aduaneras (IVA 767 y Ganancias 217)        idem, agente 33-69345023-9 (ARCA-Aduana)
Saldos del mes anterior: IVA (saldo técnico y libre disponibilidad, Cuentas Tributarias), Convenio Multilateral
(subtotal a favor del contribuyente por jurisdicción, SIFERE CM03) y ARBA local.
Las demás fuentes (impuesto al cheque, Portal IVA precargadas, ARBA, AGIP, COMARB) figuran como "robot pendiente"
hasta relevar sus pantallas con Gaby.
"""
from __future__ import annotations

import glob
import io
import json
import os
import re
from datetime import date, timedelta

from . import datos

ADUANA = "33693450239"
JUR_NOMBRE = {"901": "CABA", "902": "Buenos Aires", "903": "Catamarca", "904": "Córdoba", "905": "Corrientes",
              "906": "Chaco", "907": "Chubut", "908": "Entre Ríos", "909": "Formosa", "910": "Jujuy", "911": "La Pampa",
              "912": "La Rioja", "913": "Mendoza", "914": "Misiones", "915": "Neuquén", "916": "Río Negro", "917": "Salta",
              "918": "San Juan", "919": "San Luis", "920": "Santa Cruz", "921": "Santa Fe", "922": "Santiago del Estero",
              "923": "Tierra del Fuego", "924": "Tucumán"}
# id, organismo, nombre, robot disponible, se usa en
FUENTES = [
    ("constancia", "ARCA", "Constancia de inscripción (se renueva cada mes)", False, "Datos fiscales del cliente"),
    ("constancia_arba", "ARBA", "Constancia de inscripción Ingresos Brutos (PDF)", True, "Régimen de IIBB"),
    ("constancia_agip", "AGIP", "Constancia de inscripción Ingresos Brutos (PDF)", True, "Régimen de IIBB"),
    ("constancia_cm", "COMARB", "Constancia de inscripción Convenio Multilateral (Padrón Web)", True, "Régimen y jurisdicciones de IIBB"),
    ("arca_mr", "ARCA", "Mis Retenciones (SICORE / SIRE)", True, "IVA"),
    ("arca_aduana", "Aduana", "Percepciones aduaneras (IVA y Ganancias)", True, "IVA y Ganancias"),
    ("arca_piva", "ARCA", "Portal IVA: retenciones y percepciones precargadas", False, "IVA (control cruzado)"),
    ("arba", "ARBA", "Retenciones y percepciones sufridas", True, "IIBB PBA (902)"),
    ("agip", "AGIP", "Retenciones, percepciones y bancarias sufridas", True, "IIBB CABA (901)"),
    ("sircreb", "COMARB", "SIRCREB / SIRCUPA (recaudaciones bancarias y cuentas de pago) · TXT para SIFERE", True, "IIBB"),
    ("sirtac", "COMARB", "SIRTAC (tarjetas)", False, "IIBB"),
    ("sircupa", "COMARB", "SIRCUPA (cuentas de pago): viene junto con SIRCREB", False, "IIBB"),
    ("sircar", "COMARB", "SIRCAR (agentes de jurisdicciones adheridas)", False, "IIBB CM"),
    ("sirpei", "COMARB", "SIRPEI (percepciones en importaciones)", False, "IIBB importadores"),
]
NOMBRE = {f[0]: f"{f[1]} · {f[2]}" for f in FUENTES}
# 10/12/2026: fuentes que ya baja otro robot (no van mes por mes en la tabla de abajo, pero no están "pendientes")
TEXTO_ROBOT = {"constancia": "listo (Datos registrales / corrida mensual; arriba, «Constancia de inscripción»)",
               "sircupa": "listo (viene con SIRCREB)",
               "sircar": "listo (corrida de Convenio 3 años; Excel de Convenio)"}
DISPONIBLE = {f[0]: f[3] for f in FUENTES}
ESTADOS = {"bajado": "Bajado", "sin_mov": "Sin movimientos", "pendiente": "Pendiente", "error": "Error",
           "robot": "Robot pendiente", "no": "—"}


MESES_BIBLIOTECA = 2          # Gabriel, 25/11/2026: siempre los 2 últimos meses cerrados, nunca más


def periodos(hoy: date | None = None) -> list[str]:
    hoy = hoy or date.today()
    p1 = hoy.replace(day=1) - timedelta(days=1)
    p2 = p1.replace(day=1) - timedelta(days=1)
    return [p1.strftime("%Y-%m"), p2.strftime("%Y-%m")]


def periodo_anterior(hoy: date | None = None) -> str:
    hoy = hoy or date.today()
    return (hoy.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")


def _fin(periodo: str) -> date:
    a, m = map(int, periodo.split("-"))
    return date(a + (m == 12), m % 12 + 1, 1) - timedelta(days=1)


def _leer(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------ qué fuentes van para cada cliente
def por_defecto(cuit: str, dc: dict) -> list[str]:
    """Valores por defecto de la especificación: RI -> fuentes de ARCA; IIBB -> su jurisdicción y SIRCREB / SIRTAC /
    SIRCUPA (CM también SIRCAR); importador -> SIRPEI y aduaneras; monotributo -> nada."""
    cond = (dc.get("condicion_iva") or "").lower()
    es_ri = "inscripto" in cond or (not cond and os.path.isdir(os.path.join(datos.DATOS, cuit, "libro_iva")))
    if "monotrib" in cond:
        return []
    out = []
    if es_ri:
        out += ["arca_mr", "arca_piva"]
    reg = (dc.get("regimen_iibb") or "").lower()
    jur = (dc.get("jurisdicciones_iibb") or "").lower()
    if reg or jur:
        if "convenio" in reg:
            out += ["sircar"]
        if "caba" in jur or "ciudad" in jur:
            out += ["agip"]
        if "buenos aires" in jur or "pba" in jur:
            out += ["arba"]
        out += ["sircreb", "sirtac", "sircupa"]
    for fu in ("arba", "agip", "constancia_cm", "constancia_arba", "constancia_agip"):
        if glob.glob(os.path.join(datos.DATOS, cuit, "biblioteca", "*", fu)):
            out += [fu]
    if _filas_mr(cuit) and any(f.get("agente") == ADUANA for f in _filas_mr(cuit)):
        out += ["arca_aduana", "sirpei"]
    return list(dict.fromkeys(out))


def elegidas(cuit: str, dc: dict) -> list[str]:
    v = dc.get("importables")
    if isinstance(v, list):
        return [x for x in v if x in NOMBRE]
    return por_defecto(cuit, dc)


# ------------------------------------------------------------------ datos de ARCA · Mis Retenciones
_CACHE: dict = {}


def _ultimo_mr(cuit: str) -> dict | None:
    """Último Mis Retenciones del cliente (en memoria mientras el archivo no cambie: la grilla lo pide muchas veces)."""
    r = sorted(glob.glob(os.path.join(datos.DATOS, cuit, "mis_retenciones", "[0-9]*.json")))
    if not r:
        return None
    clave = (r[-1], os.path.getmtime(r[-1]))
    if _CACHE.get(cuit, (None,))[0] != clave:
        if len(_CACHE) > 2000:
            _CACHE.clear()
        _CACHE[cuit] = (clave, _leer(r[-1]))
    return _CACHE[cuit][1]


def errores_corrida(cuit: str) -> dict:
    r = sorted(glob.glob(os.path.join(datos.DATOS, cuit, "corrida_todo_*.json")))
    return ((_leer(r[-1]) if r else None) or {}).get("errores") or {}


def _filas_mr(cuit: str) -> list[dict]:
    return (_ultimo_mr(cuit) or {}).get("filas") or []


def _en_periodo(fecha: str, periodo: str) -> bool:
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", fecha or "")
    return bool(m) and f"{m[3]}-{m[2]}" == periodo


def _detalle_arba(cuit: str, periodo: str, fuente: str = "arba") -> list[dict]:
    """ARBA y AGIP (las dos guardan versiones con el mismo formato de filas)."""
    vs = versiones(cuit, periodo, fuente)
    if not vs:
        return []
    jur = "902 Buenos Aires" if fuente == "arba" else "901 CABA"
    nuevos = {_clave_fila(f) for f in cambios(cuit, periodo, fuente)["nuevos"]} if len(vs) > 1 else set()
    out = []
    for f in vs[-1].get("filas") or []:
        out.append({"CUIT agente": f.get("agente", ""), "Fecha": f.get("fecha", ""), "Operación": f.get("operacion", ""),
                    "Régimen": f.get("regimen", ""), "Impuesto": "IIBB", "Jurisdicción": jur,
                    "Comprobante": f.get("desc_comprobante", ""),
                    "Número": (f"{f['punto_venta']}-{f['comprobante']}" if f.get("punto_venta") else f.get("comprobante", "")),
                    "Fecha comprobante": f.get("fecha_comprobante") or (f.get("fecha", "") if f.get("punto_venta") else ""),
                    "Certificado": f.get("certificado", ""), "Base imponible": f.get("base"), "Importe": f.get("importe") or 0.0, "Registrado por el agente": "",
                    "Cambio": "NUEVO" if _clave_fila(f) in nuevos else ""})
    return out


def detalle(cuit: str, periodo: str, fuente: str) -> list[dict]:
    """Una fila por comprobante, con columnas normalizadas."""
    if fuente in ("arba", "agip"):
        return _detalle_arba(cuit, periodo, fuente)
    if fuente not in ("arca_mr", "arca_aduana"):
        return []
    out = []
    vs = versiones(cuit, periodo, fuente)
    nuevos = {_clave_fila(f) for f in cambios(cuit, periodo, fuente)["nuevos"]} if len(vs) > 1 else set()
    for f in (vs[-1]["filas"] if vs else _filas_mr(cuit)):
        es_aduana = f.get("agente") == ADUANA
        if (fuente == "arca_aduana") != es_aduana or not _en_periodo(f.get("fecha"), periodo):
            continue
        imp = str(f.get("impuesto") or "")
        out.append({"CUIT agente": f.get("agente", ""), "Fecha": f.get("fecha", ""),
                    "Operación": f.get("operacion", ""), "Régimen": f.get("regimen", ""),
                    "Impuesto": imp, "Jurisdicción": "", "Comprobante": f.get("desc_comprobante", ""),
                    "Número": f.get("comprobante", ""), "Fecha comprobante": f.get("fecha_comprobante", ""),
                    "Certificado": f.get("certificado", ""), "Base imponible": None, "Importe": f.get("importe") or 0.0,
                    "Registrado por el agente": f.get("fecha_dj", ""),
                    "Cambio": "NUEVO" if _clave_fila(f) in nuevos else ""})
    return out


ROBOT_PEDIDO = {"arca_mr": "mis_retenciones", "arca_aduana": "mis_retenciones", "arba": "arba_retenciones", "agip": "agip"}


CONCILIACIONES = {"percepciones": "Percepciones (ARCA, ARBA, AGIP) vs Libro IVA y Mis Comprobantes",
                  "deuda_cierre": "Deuda fiscal al cierre de balance (planes de pago)"}


def constancias(cuit: str) -> list[dict]:
    """10/12/2026 (Gaby: "¿dónde está guardada la constancia de inscripción?"): las constancias que bajó el robot,
    la más nueva primero, con el archivo que se puede abrir (PDF, si no la imagen, si no el texto)."""
    d = os.path.join(datos.DATOS, cuit, "biblioteca", "constancia_arca")
    out = []
    for t in sorted(glob.glob(os.path.join(d, "????-??-??.txt")), reverse=True):
        f = os.path.basename(t)[:10]
        arch = next((f + e for e in (".pdf", ".png", ".txt") if os.path.exists(os.path.join(d, f + e))), f + ".txt")
        out.append({"fecha": f, "archivo": arch})
    return out


def meses_guardados(cuit: str, n: int = 12, hoy: date | None = None) -> list[dict]:
    """Gaby 08/12/2026: biblioteca de lo que se baja cada mes y se reutiliza (no se vuelve a bajar): Mis Comprobantes,
    Portal IVA (Libro IVA) y DDJJ de IVA, los últimos 12 meses cerrados."""
    hoy = hoy or date.today()
    d = hoy.replace(day=1)
    out = []
    # 10/12/2026: también el mes en curso (la constancia de inscripción se baja en el mes y no aparecía)
    meses = [d] + [None] * n
    for k in range(1, n + 1):
        meses[k] = (meses[k - 1] - timedelta(days=1)).replace(day=1)
    for d in meses:
        per = f"{d.year}-{d.month:02d}"
        base = os.path.join(datos.DATOS, cuit)
        mc = [x for x in ("recibidos.csv", "emitidos.csv") if os.path.exists(os.path.join(base, per, x))]
        out.append({"periodo": per, "mc": mc,
                    "libro_iva": os.path.exists(os.path.join(base, "libro_iva", f"{per}.json")),
                    "ddjj_iva": bool(glob.glob(os.path.join(base, "iva_ddjj", f"{per}*.json"))),
                    "constancia": bool(glob.glob(os.path.join(base, "biblioteca", "constancia_arca", f"{per}-*.txt")))})
    return out


JUR_CM = {"901": "CABA", "902": "Buenos Aires", "903": "Catamarca", "904": "Córdoba", "905": "Corrientes",
          "906": "Chaco", "907": "Chubut", "908": "Entre Ríos", "909": "Formosa", "910": "Jujuy", "911": "La Pampa",
          "912": "La Rioja", "913": "Mendoza", "914": "Misiones", "915": "Neuquén", "916": "Río Negro", "917": "Salta",
          "918": "San Juan", "919": "San Luis", "920": "Santa Cruz", "921": "Santa Fe", "922": "Santiago del Estero",
          "923": "Tierra del Fuego", "924": "Tucumán"}


def convenio_meses(cuit: str) -> dict:
    """10/12/2026 (Gaby): Convenio Multilateral de los últimos 3 años, por mes y jurisdicción: determinado y lo tomado
    (retenciones, recaudaciones bancarias, percepciones, percepciones aduaneras) y el saldo. Sale de las DDJJ CM03 que
    baja el robot de SIFERE (corrida especial de 3 años + la de todos los meses)."""
    filas = []
    for r in sorted(glob.glob(os.path.join(datos.DATOS, cuit, "sifere", "[0-9][0-9][0-9][0-9]-[0-9][0-9].json")), reverse=True):
        per = os.path.basename(r)[:7]
        try:
            with open(r, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        for j, v in sorted((d.get("jurisdicciones") or {}).items()):
            lq = (v or {}).get("liquidacion") or {}
            filas.append({"periodo": per, "rect": d.get("rectificativa"), "jur": j, "jur_nombre": JUR_CM.get(j, j),
                          "determinado": lq.get("determinado", (v or {}).get("determinado")),
                          "retenciones": lq.get("retenciones"), "bancarias": lq.get("recaudaciones_bancarias"),
                          "percepciones": lq.get("percepciones"), "aduaneras": lq.get("percepciones_aduaneras"),
                          "favor": lq.get("favor_contribuyente"), "a_pagar": lq.get("monto_a_ingresar", (v or {}).get("a_pagar"))})
    hecho = os.path.exists(os.path.join(datos.DATOS, cuit, "sifere", "_tres_anios.json"))
    return {"filas": filas, "meses": len({f["periodo"] for f in filas}), "tres_anios": hecho}


def excel_convenio(cuit: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Convenio 3 años"
    cab = ["Período", "Rectif.", "Jurisdicción", "Código", "Impuesto determinado", "Retenciones", "Recaud. bancarias",
           "Percepciones", "Percep. aduaneras", "Saldo a favor contribuyente", "Monto a ingresar"]
    ws.append(cab)
    for c in ws[1]:
        c.font = Font(bold=True, name="Arial")
    for f in convenio_meses(cuit)["filas"]:
        ws.append([f["periodo"], f["rect"], f["jur_nombre"], f["jur"], f["determinado"], f["retenciones"], f["bancarias"],
                   f["percepciones"], f["aduaneras"], f["favor"], f["a_pagar"]])
    for fila in ws.iter_rows(min_row=2):
        for c in fila[4:]:
            c.number_format = "#,##0.00"
    for col, w in zip("ABCDEFGHIJK", (10, 8, 20, 8, 18, 15, 15, 15, 15, 18, 16)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    # 10/12/2026: lo TOMADO en cada DDJJ (detalle de cada retención/percepción) y lo INFORMADO por los agentes (SIRCAR)
    nom = {"retenciones": "Retención", "recaudaciones_bancarias": "Recaudación bancaria", "percepciones": "Percepción",
           "percepciones_aduaneras": "Percepción aduanera"}
    w2 = wb.create_sheet("Tomadas en DDJJ")
    w2.append(["Período", "Jurisdicción", "Concepto", "CUIT agente", "Fecha", "Tipo", "Letra", "Comprobante", "Comprobante origen", "Importe"])
    for r in sorted(glob.glob(os.path.join(datos.DATOS, cuit, "sifere", "[0-9][0-9][0-9][0-9]-[0-9][0-9].json")), reverse=True):
        try:
            with open(r, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        for j, v in sorted((d.get("jurisdicciones") or {}).items()):
            for k, lista in ((v or {}).get("deducciones") or {}).items():
                if isinstance(lista, list):
                    for x in lista:
                        w2.append([os.path.basename(r)[:7], JUR_CM.get(j, j), nom.get(k, k), x.get("cuit_agente"), x.get("fecha"),
                                   x.get("tipo"), x.get("letra"), x.get("comprobante"), x.get("comprobante_origen", ""), x.get("importe")])
    sc = sorted(glob.glob(os.path.join(datos.DATOS, cuit, "sircar", "????-??-??.json")))
    w3 = wb.create_sheet("Informadas SIRCAR")
    w3.append(["Tipo", "Jurisdicción", "CUIT agente", "Agente", "Mes/Año", "DDJJ agente", "Comprobante", "Tipo comprob.", "Letra",
               "Régimen", "Monto sujeto", "Alícuota", "Importe", "Fecha"])
    if sc:
        try:
            with open(sc[-1], encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        for tipo in ("retenciones", "percepciones"):
            for j, lista in sorted((d.get(tipo) or {}).items()):
                for x in lista:
                    w3.append([tipo[:-2].capitalize(), JUR_CM.get(j, j), x.get("cuit_agente"), x.get("agente"), x.get("mes"),
                               x.get("ddjj"), x.get("comprobante"), x.get("tipo"), x.get("letra"), x.get("regimen"),
                               x.get("monto_sujeto"), x.get("alicuota"), x.get("importe"), x.get("fecha")])
    for w in (w2, w3):
        for c in w[1]:
            c.font = Font(bold=True, name="Arial")
        w.freeze_panes = "A2"
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def conciliaciones(cuit: str) -> list[dict]:
    """Repositorio permanente de conciliaciones (Gaby, 26/11/2026): una solapa por tipo, el más nuevo primero."""
    out = []
    for tipo, nombre in CONCILIACIONES.items():
        d = os.path.join(datos.DATOS, cuit, "biblioteca", "_conciliaciones", tipo)
        arch = sorted((x for x in (os.listdir(d) if os.path.isdir(d) else []) if x.endswith(".xlsx")), reverse=True)
        out.append({"tipo": tipo, "nombre": nombre, "archivos": arch})
    return out


def archivos(cuit: str, periodo: str, fuente: str) -> list[str]:
    """Archivos tal como los bajó el organismo (TXT para importar, Excel/CSV, constancias en PDF)."""
    d = os.path.join(datos.DATOS, cuit, "biblioteca", periodo, fuente, "archivos")
    return sorted(x for x in (os.listdir(d) if os.path.isdir(d) else []) if not x.startswith("."))


def versiones_alguna(cuit: str, fuente: str) -> bool:
    return bool(glob.glob(os.path.join(datos.DATOS, cuit, "biblioteca", "*", fuente, "[0-9]*.json")))


def versiones(cuit: str, periodo: str, fuente: str) -> list[dict]:
    """Versiones guardadas por el robot (la más nueva al final)."""
    out = []
    for r in sorted(glob.glob(os.path.join(datos.DATOS, cuit, "biblioteca", periodo, fuente, "[0-9]*.json"))):
        v = _leer(r)
        if isinstance(v, dict):
            out.append(v)
    return out


def _clave_fila(f: dict) -> tuple:
    return (f.get("agente", ""), f.get("comprobante") or f.get("certificado") or "", f.get("fecha", ""), f.get("operacion", ""))


def cambios(cuit: str, periodo: str, fuente: str) -> dict:
    """Última versión contra la anterior: lo que apareció, desapareció o cambió de importe."""
    vs = versiones(cuit, periodo, fuente)
    if len(vs) < 2:
        return {"hay": False, "nuevos": [], "desaparecidos": [], "cambiados": [], "desde": "", "hasta": vs[-1]["fecha"] if vs else ""}
    a = {_clave_fila(f): f for f in vs[-2].get("filas") or []}
    b = {_clave_fila(f): f for f in vs[-1].get("filas") or []}
    nuevos = [b[k] for k in b if k not in a]
    desap = [a[k] for k in a if k not in b]
    camb = [{**b[k], "importe_anterior": a[k].get("importe")} for k in b if k in a and a[k].get("importe") != b[k].get("importe")]
    return {"hay": bool(nuevos or desap or camb), "nuevos": nuevos, "desaparecidos": desap, "cambiados": camb,
            "desde": vs[-2]["fecha"], "hasta": vs[-1]["fecha"]}


def diagnostico(cuit: str, fuente: str) -> dict:
    """Pedido de Gabriel (25/11/2026): por listado, si bajó o no, en qué paso falló, el error y la captura."""
    if fuente in ("arba", "agip"):
        d = _leer(os.path.join(datos.DATOS, cuit, "biblioteca", "_diagnostico", f"{fuente}.json"))
        if not isinstance(d, dict):
            return {"estado": "nunca", "texto": "Todavía no se corrió (pedir «" + ("ARBA: retenciones y percepciones" if fuente == "arba"
                    else "AGIP") + "» o esperar la corrida completa).", "capturas": [], "fecha": "", "pasos": []}
        pasos = d.get("pasos") or []
        falla = next((p["paso"] for p in pasos if not p.get("ok")), "")
        if d.get("estado") == "error":
            texto = d.get("error") or "error sin detalle"
        else:
            texto = " · ".join(f"{k}: {v['filas']} comprobantes" for k, v in (d.get("meses") or {}).items())
        return {"estado": "ok" if d.get("estado") != "error" else "error", "texto": texto, "paso": falla, "pasos": pasos,
                "capturas": [d["captura"]] if d.get("captura") else [], "fecha": (d.get("fecha") or "")[:16].replace("T", " ")}
    if not DISPONIBLE.get(fuente):
        return {"estado": "sin robot", "texto": "Todavía no hay robot para este listado: falta que Gabriel muestre dónde está "
                "en el portal y en qué formato se exporta.", "capturas": [], "fecha": ""}
    r = sorted(glob.glob(os.path.join(datos.DATOS, cuit, "corrida_todo_*.json")))
    ult = (_leer(r[-1]) if r else None) or {}
    err = (ult.get("errores") or {}).get("mis_retenciones")
    mr = _ultimo_mr(cuit)
    caps = sorted((os.path.basename(x) for x in glob.glob(os.path.join(datos.DATOS, cuit, "capturas", "error_mis_retenciones*.png"))),
                  reverse=True)[:3]
    if err:
        return {"estado": "error", "texto": str(err)[:400], "paso": "Mis Retenciones", "capturas": caps, "fecha": ult.get("fecha", "")}
    if mr:
        return {"estado": "ok", "texto": f"Bajó el {mr.get('fecha', '')}: {len(mr.get('filas') or [])} comprobantes en 12 meses "
                f"({ult.get('mis_retenciones') or 'corrida completa'}).", "capturas": [], "fecha": mr.get("fecha", "")}
    return {"estado": "nunca", "texto": "Todavía no se corrió para este cliente (va en la corrida completa del fin de semana "
            "o con «Probar ahora»).", "capturas": caps, "fecha": ""}


def estado(cuit: str, periodo: str, fuente: str, dc: dict | None = None, errores: dict | None = None) -> str:
    dc = dc if dc is not None else {}
    if fuente not in elegidas(cuit, dc):
        return "no"
    if not DISPONIBLE.get(fuente):
        return "robot"
    if fuente in ("constancia_cm", "constancia_arba", "constancia_agip"):
        return "bajado" if glob.glob(os.path.join(datos.DATOS, cuit, "biblioteca", periodo, fuente, "archivos", "*.pdf")) else "pendiente"
    if fuente in ("arba", "agip"):
        if versiones(cuit, periodo, fuente):
            return "bajado" if _detalle_arba(cuit, periodo, fuente) else "sin_mov"
        d = _leer(os.path.join(datos.DATOS, cuit, "biblioteca", "_diagnostico", f"{fuente}.json")) or {}
        return "error" if d.get("estado") == "error" else "pendiente"
    mr = _ultimo_mr(cuit)
    if not mr:
        return "error" if (errores or {}).get("mis_retenciones") else "pendiente"
    cubre = (mr.get("hasta") or "") >= _fin(periodo).isoformat() and (mr.get("desde") or "9") <= f"{periodo}-01"
    if not cubre:
        return "pendiente"
    return "bajado" if detalle(cuit, periodo, fuente) else "sin_mov"


def totales(filas: list[dict]) -> dict:
    t: dict = {}
    for f in filas:
        k = f"{f['Operación'][:10].strip() or 'Otro'} · impuesto {f['Impuesto'] or '?'}"
        x = t.setdefault(k, {"cantidad": 0, "importe": 0.0})
        x["cantidad"] += 1
        x["importe"] = round(x["importe"] + (f["Importe"] or 0), 2)
    return t


# ------------------------------------------------------------------ saldos del mes anterior
def saldos_anteriores(cuit: str, periodo: str) -> list[dict]:
    """Saldos a favor que quedaron de las DDJJ del período ANTERIOR al de la biblioteca."""
    a, m = map(int, periodo.split("-"))
    ant = f"{a - (m == 1)}-{(m - 2) % 12 + 1:02d}"
    out = []
    from .analisis import _saldos_iva_anteriores
    iva = _saldos_iva_anteriores(cuit, periodo)
    if iva.get("periodo"):
        out.append({"impuesto": "IVA", "detalle": f"saldo técnico a favor ({iva['periodo']})", "importe": iva["saldo_tecnico"],
                    "fuente": f"Cuentas Tributarias al {iva['al']}"})
        out.append({"impuesto": "IVA", "detalle": f"saldo de libre disponibilidad ({iva['periodo']})", "importe": iva["sld"],
                    "fuente": f"Cuentas Tributarias al {iva['al']}"})
    sif = _leer(os.path.join(datos.DATOS, cuit, "sifere", f"{ant}.json")) or {}
    for j, v in sorted((sif.get("jurisdicciones") or {}).items()):
        liq = (v or {}).get("liquidacion") or {}
        if liq.get("favor_contribuyente") is not None:
            out.append({"impuesto": "IIBB CM", "detalle": f"{JUR_NOMBRE.get(j, j)}: a favor del contribuyente ({ant})",
                        "importe": liq["favor_contribuyente"], "fuente": "SIFERE (CM03)"})
    arba = _leer(os.path.join(datos.DATOS, cuit, "arba", f"{ant}.json")) or {}
    if arba.get("saldo_favor") is not None:
        out.append({"impuesto": "IIBB ARBA", "detalle": f"saldo a favor ({ant})", "importe": arba["saldo_favor"],
                    "fuente": "ARBA (DJ local)"})
    return out


# ------------------------------------------------------------------ grilla y descargas
def grilla(clientes: list[dict], periodo: str) -> list[dict]:
    from . import usuarios
    filas = []
    for c in clientes:
        dc = usuarios.datos_cliente(c["cuit"]) or {}
        err = errores_corrida(c["cuit"])
        est = {f[0]: estado(c["cuit"], periodo, f[0], dc, err) for f in FUENTES}
        filas.append({**c, "dc": dc, "estados": est, "elegidas": elegidas(c["cuit"], dc)})
    return filas


def excel(cuit: str, nombre: str, periodo: str, fuentes: list[str]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    wb.remove(wb.active)
    cols = ["CUIT agente", "Fecha", "Operación", "Régimen", "Impuesto", "Jurisdicción", "Comprobante", "Número",
            "Fecha comprobante", "Certificado", "Base imponible", "Importe", "Registrado por el agente", "Cambio"]
    for fu in fuentes:
        ws = wb.create_sheet(re.sub(r"[\[\]:*?/\\]", "", NOMBRE[fu])[:31])
        ws.append([f"{NOMBRE[fu]} — {nombre} — CUIT {datos.cuit_fmt(cuit)} — {periodo}"])
        ws["A1"].font = Font(bold=True)
        ws.append([])
        ws.append(cols)
        for c in ws[3]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1F4E78")
        filas = detalle(cuit, periodo, fu)
        for f in filas:
            ws.append([f[k] for k in cols])
        if filas:
            ws.append([None] * 10 + ["Total", round(sum(f["Importe"] for f in filas), 2)])
        else:
            ws.append(["Sin movimientos" if DISPONIBLE[fu] else "Fuente todavía sin robot"])
        ca = cambios(cuit, periodo, fu)
        for f in ca["desaparecidos"]:
            ws.append([f.get("agente"), f.get("fecha"), f.get("operacion"), f.get("regimen"), f.get("impuesto"), "",
                       f.get("desc_comprobante"), f.get("comprobante"), f.get("fecha_comprobante"), f.get("certificado"), None,
                       f.get("importe"), f.get("fecha_dj"), f"DESAPARECIÓ (estaba el {ca['desde']})"])
        for f in ca["cambiados"]:
            ws.append([f.get("agente"), f.get("fecha"), f.get("operacion"), f.get("regimen"), f.get("impuesto"), "",
                       f.get("desc_comprobante"), f.get("comprobante"), f.get("fecha_comprobante"), f.get("certificado"), None,
                       f.get("importe"), f.get("fecha_dj"), f"CAMBIÓ (antes {f.get('importe_anterior')})"])
        for i, w in enumerate((14, 11, 22, 10, 9, 10, 26, 18, 12, 18, 12, 14, 14, 26), 1):
            ws.column_dimensions[chr(64 + i)].width = w
        for r in ws.iter_rows(min_row=4, min_col=12, max_col=12):
            for c in r:
                c.number_format = "#,##0.00"
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def zip_mes(cuit: str, nombre: str, periodo: str, fuentes: list[str]) -> bytes:
    import zipfile
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for fu in fuentes:
            if DISPONIBLE.get(fu) and not fu.startswith("constancia"):
                z.writestr(f"{periodo}_{fu}_{cuit}.xlsx", excel(cuit, nombre, periodo, [fu]))
            for r in sorted(glob.glob(os.path.join(datos.DATOS, cuit, "biblioteca", periodo, fu, "archivos", "*"))):
                z.write(r, f"{periodo}_{fu}_importar/{os.path.basename(r)}")      # TXT tal como lo baja el organismo
        sal = saldos_anteriores(cuit, periodo)
        z.writestr(f"{periodo}_saldos_mes_anterior_{cuit}.txt",
                   "\n".join(f"{s['impuesto']}\t{s['detalle']}\t{s['importe']}\t{s['fuente']}" for s in sal) or "Sin saldos leídos")
    return b.getvalue()
