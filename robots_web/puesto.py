"""Puesto (nombre provisorio): facturación de puesteros mayoristas de frutas y verduras — versión 0.1, sin emitir nada.

Especificación de Gabriel (12/12/2026, "Sistema de facturación de puesteros (Puesto)"): que cada puestero facture
todos los días las ventas reales a consumidor final, en lugar de todo junto a fin de mes. La versión 0.1 es para
probar: ficha del puestero con sus productos, estadística de cómo se facturó (12 meses de Libro IVA), estacionalidad y
un plan diario SIMULADO. No emite, no toca claves (lo que necesite de ARCA lo pide a la bandeja del robot) y lee los
datos del Monitoreo en solo lectura.

Criterio que el sistema respeta y muestra (spec, "Controles obligatorios"): cada factura tiene que representar ventas
reales de ese día, respaldadas por entregas (DTV-e, comandas). El plan diario es una referencia para ver si lo
facturado va en línea con lo que se vende; no es una meta para facturar sin ventas.
"""
from __future__ import annotations

import calendar
import datetime as dt
import glob
import json
import os
import re

from . import datos

BASE = os.path.join(os.environ.get("ROBOTS_WEB_DATOS", "/var/lib/robots-web"), "puesto")
PRODUCTOS_BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "puesto_productos.json")
TIPOS_LP = {60, 61}           # Cuenta de venta y líquido producto A / B
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]


class ErrorPuesto(Exception):
    pass


def _leer(ruta, defecto):
    try:
        with open(ruta, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return defecto


def _guardar(ruta, d):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=1)
    os.replace(ruta + ".tmp", ruta)


def productos_base() -> list[dict]:
    return _leer(PRODUCTOS_BASE, {}).get("productos") or []


def fuentes() -> list[str]:
    return _leer(PRODUCTOS_BASE, {}).get("fuentes") or []


# ------------------------------------------------------------------ puesteros
def _ruta(cuit):
    if not re.fullmatch(r"\d{11}", cuit or ""):
        raise ErrorPuesto("CUIT inválido")
    return os.path.join(BASE, "puesteros", f"{cuit}.json")


def puesteros() -> list[str]:
    return sorted(f[:-5] for f in os.listdir(os.path.join(BASE, "puesteros"))
                  if re.fullmatch(r"\d{11}\.json", f)) if os.path.isdir(os.path.join(BASE, "puesteros")) else []


def puestero(cuit: str) -> dict:
    d = _leer(_ruta(cuit), {})
    d.setdefault("cuit", cuit)
    for k, v in (("consignatario", True), ("camara_frio", False), ("mercado", ""), ("puesto", ""), ("productos", {}),
                 ("comision", None), ("nocturna", "no"), ("nocturna_tope", None), ("nocturna_iva", "10.5"),
                 ("nocturna_concepto", "")):
        d.setdefault(k, v)
    return d


def alta(cuit: str, por: str, razon_social: str = "") -> None:
    if os.path.exists(_ruta(cuit)):
        raise ErrorPuesto("Ese puestero ya está cargado")
    d = puestero(cuit)
    d["alta"] = {"por": por, "fecha": dt.date.today().isoformat()}
    if razon_social:
        d["razon_social"] = razon_social.strip()[:120]
    _guardar(_ruta(cuit), d)


def baja(cuit: str) -> None:
    try:
        os.remove(_ruta(cuit))
    except OSError:
        pass


def _pct(v) -> float | None:
    t = str(v or "").strip().replace("%", "").replace(",", ".")
    if not t:
        return None
    try:
        return float(t) / 100
    except ValueError:
        raise ErrorPuesto(f"Porcentaje inválido: {v}")


def guardar_ficha(cuit: str, form: dict) -> None:
    d = puestero(cuit)
    d["consignatario"] = form.get("consignatario") == "si"
    d["camara_frio"] = form.get("camara_frio") == "si"
    d["mercado"] = str(form.get("mercado") or "").strip()[:80]
    d["puesto"] = str(form.get("puesto") or "").strip()[:40]
    if "comision" in form:                     # 12/12/2026 (Gaby): la comisión del consignatario varía por puestero
        c = _pct(form.get("comision"))
        if c is not None and not 0 <= c < 0.5:
            raise ErrorPuesto("Comisión inválida (entre 0 y 50 %)")
        d["comision"] = c
    if "nocturna" in form:                     # 12/12/2026: facturación nocturna a consumidor final
        if form.get("nocturna") not in ("no", "borrador", "automatica"):
            raise ErrorPuesto("Opción de facturación nocturna inválida")
        d["nocturna"] = form["nocturna"]
        t = str(form.get("nocturna_tope") or "").replace(".", "").replace(",", ".").replace("$", "").strip()
        try:
            d["nocturna_tope"] = float(t) if t else None
        except ValueError:
            raise ErrorPuesto("Tope por factura inválido")
        d["nocturna_iva"] = form.get("nocturna_iva") if form.get("nocturna_iva") in ("10.5", "21", "exento") else "10.5"
        d["nocturna_concepto"] = str(form.get("nocturna_concepto") or "").strip()[:120]
    prods = {}
    for i, p in enumerate(productos_base()):
        if form.get(f"p{i}-usa") != "on":
            prods[p["producto"]] = {"usa": False}
            continue
        x = {"usa": True}
        try:
            vu = str(form.get(f"p{i}-vida") or "").strip()
            if vu and float(vu) != p["vida_util_horas"]:
                x["vida_util_horas"] = float(vu)
        except ValueError:
            raise ErrorPuesto(f"{p['producto']}: vida útil inválida")
        for k, campo in (("merma", "merma"), ("baja_hora", "baja"), ("tolerancia", "tol")):
            v = _pct(form.get(f"p{i}-{campo}"))
            if v is not None and abs(v - p[k]) > 1e-9:
                x[k] = v
        prods[p["producto"]] = x
    d["productos"] = prods
    _guardar(_ruta(cuit), d)


def productos(cuit: str) -> list[dict]:
    """Los productos con los parámetros del puestero (los de la planilla, salvo los que se cambiaron)."""
    d = puestero(cuit)
    out = []
    for p in productos_base():
        x = d["productos"].get(p["producto"]) or {}
        q = {**p, **{k: v for k, v in x.items() if k != "usa"}, "usa": x.get("usa", True),
             "cambiado": sorted(k for k in x if k != "usa")}
        if d["camara_frio"] and "vida_util_horas" not in x:
            q["vida_util_horas_frio"] = None        # con cámara: cargar la vida útil en frío (spec: "editables por puestero")
        out.append(q)
    return out


# ------------------------------------------------------------------ comprobantes de venta (Libro IVA)
def _fecha(t) -> dt.date | None:
    t = str(t or "").strip()
    for f in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return dt.datetime.strptime(t[:10], f).date()
        except ValueError:
            pass
    return None


def clase(c: dict) -> str:
    """lp: líquido producto · identificado: A/B con CUIT o DNI · cf: consumidor final sin identificar."""
    if int(c.get("tipo") or 0) in TIPOS_LP:
        return "lp"
    return "identificado" if (re.sub(r"\D", "", str(c.get("cuit") or "")).strip("0")) else "cf"


def comprobantes(cuit: str, hasta: dt.date | None = None, meses: int = 12) -> tuple[list[dict], list[str]]:
    """Comprobantes de venta de los últimos `meses` meses cerrados (desde los Libros IVA del Monitoreo).
    Devuelve (comprobantes con fecha y clase, períodos que faltan)."""
    hasta = hasta or dt.date.today()
    pers = []
    a, m = hasta.year, hasta.month
    for _ in range(meses):
        m -= 1
        if m == 0:
            a, m = a - 1, 12
        pers.append(f"{a}-{m:02d}")
    out, faltan = [], []
    for per in sorted(pers):
        d = _leer(os.path.join(datos.DATOS, cuit, "libro_iva", f"{per}.json"), None)
        comps = (d or {}).get("comprobantes_ventas")
        if comps is None:
            faltan.append(per)
            continue
        for c in comps:
            f = _fecha(c.get("fecha"))
            if not f:
                continue
            out.append({"fecha": f, "periodo": per, "tipo": int(c.get("tipo") or 0), "total": float(c.get("total") or 0),
                        "clase": clase(c)})
    return out, faltan


def estadistica(cuit: str, hasta: dt.date | None = None) -> dict:
    comps, faltan = comprobantes(cuit, hasta)
    meses: dict = {}
    dow = {c: [0.0] * 7 for c in ("lp", "identificado", "cf")}
    dia_mes = {c: [0.0] * 31 for c in ("lp", "identificado", "cf")}
    cf_por_dia: dict = {}
    for c in comps:
        m = meses.setdefault(c["periodo"], {"lp": 0.0, "identificado": 0.0, "cf": 0.0, "cf_n": 0, "ult3": 0.0, "total": 0.0})
        m[c["clase"]] += c["total"]
        m["total"] += c["total"]
        dow[c["clase"]][c["fecha"].weekday()] += c["total"]
        dia_mes[c["clase"]][c["fecha"].day - 1] += c["total"]
        ultimo = calendar.monthrange(c["fecha"].year, c["fecha"].month)[1]
        if c["fecha"].day > ultimo - 3:
            m["ult3"] += c["total"]
        if c["clase"] == "cf" and c["total"] > 0:
            m["cf_n"] += 1
            cf_por_dia[c["fecha"]] = cf_por_dia.get(c["fecha"], 0) + 1
    tot = {k: round(sum(m[k] for m in meses.values()), 2) for k in ("lp", "identificado", "cf", "total", "ult3")}
    cf_n = sum(m["cf_n"] for m in meses.values())
    for m in meses.values():
        m["ult3_pct"] = round(m["ult3"] / m["total"], 4) if m["total"] else 0.0
        m["cf_prom"] = round(m["cf"] / m["cf_n"], 2) if m["cf_n"] else 0.0
    return {"meses": dict(sorted(meses.items())), "faltan": faltan, "totales": tot,
            "ult3_pct": round(tot["ult3"] / tot["total"], 4) if tot["total"] else 0.0,
            "dow": {k: [round(x, 2) for x in v] for k, v in dow.items()},
            "dia_mes": {k: [round(x, 2) for x in v] for k, v in dia_mes.items()},
            "cf_facturas": cf_n, "cf_promedio": round(tot["cf"] / cf_n, 2) if cf_n else 0.0,
            "cf_dias_con_facturas": len(cf_por_dia),
            "cf_facturas_por_dia": round(cf_n / len(cf_por_dia), 1) if cf_por_dia else 0.0}


# ------------------------------------------------------------------ estacionalidad
def mercado_coeficientes() -> list[float | None]:
    """Referencia general del mercado por mes (ingresos mensuales del Mercado Central), cargada a mano: 12 coeficientes."""
    v = _leer(os.path.join(BASE, "mercado.json"), {}).get("coeficientes")
    return v if isinstance(v, list) and len(v) == 12 else [None] * 12


def guardar_mercado(valores: list) -> None:
    out = []
    for v in valores:
        t = str(v or "").strip().replace(",", ".")
        out.append(float(t) if t else None)
    if len(out) != 12:
        raise ErrorPuesto("Faltan meses")
    _guardar(os.path.join(BASE, "mercado.json"), {"coeficientes": out, "fecha": dt.date.today().isoformat()})


def estacionalidad(cuit: str, hasta: dt.date | None = None) -> dict:
    """Coeficientes propios del puestero, de lo que refleja el día real: facturas a identificados y líquidos producto
    (spec). Mes: total del mes / promedio mensual. Día de la semana: peso del día × 7 (1 = un día promedio)."""
    comps, faltan = comprobantes(cuit, hasta)
    reales = [c for c in comps if c["clase"] in ("identificado", "lp")]
    por_mes = [0.0] * 12
    meses_vistos = set()
    por_dow = [0.0] * 7
    for c in reales:
        por_mes[c["fecha"].month - 1] += c["total"]
        meses_vistos.add(c["fecha"].month)
        por_dow[c["fecha"].weekday()] += c["total"]
    prom = sum(por_mes) / len(meses_vistos) if meses_vistos else 0
    coef_mes = [round(x / prom, 3) if prom and (i + 1) in meses_vistos else None for i, x in enumerate(por_mes)]
    tdow = sum(por_dow)
    coef_dow = [round(x * 7 / tdow, 3) if tdow else None for x in por_dow]
    return {"mes": coef_mes, "dow": coef_dow, "base": round(sum(x["total"] for x in reales), 2),
            "comprobantes": len(reales), "faltan": faltan, "mercado": mercado_coeficientes()}


# ------------------------------------------------------------------ plan diario simulado
def plan_mes(cuit: str, anio: int, mes: int, hoy: dt.date | None = None) -> dict:
    """Meta del mes = consumidor final del mismo mes del año anterior (por ahora, spec), repartida por día según el
    peso del día de la semana del puestero. Solo muestra: no emite ni propone facturas."""
    hoy = hoy or dt.date.today()
    per_ant = f"{anio - 1}-{mes:02d}"
    d = _leer(os.path.join(datos.DATOS, cuit, "libro_iva", f"{per_ant}.json"), None)
    if not d or d.get("comprobantes_ventas") is None:
        return {"meta": None, "dias": [], "periodo_base": per_ant,
                "motivo": f"falta el Libro IVA de {MESES[mes - 1]} {anio - 1}"}
    cf = [c for c in d["comprobantes_ventas"] if clase(c) == "cf"]
    meta = round(sum(float(c.get("total") or 0) for c in cf), 2)
    n_ant = sum(1 for c in cf if float(c.get("total") or 0) > 0)
    prom = meta / n_ant if n_ant else 0
    est = estacionalidad(cuit, dt.date(anio, mes, 1))
    pesos_dow = [x if x is not None else 1.0 for x in est["dow"]]
    ndias = calendar.monthrange(anio, mes)[1]
    dias = [dt.date(anio, mes, i) for i in range(1, ndias + 1)]
    pesos = [pesos_dow[x.weekday()] for x in dias]
    tp = sum(pesos) or 1
    filas = []
    for x, p in zip(dias, pesos):
        imp = round(meta * p / tp, 2)
        filas.append({"fecha": x, "dia": DIAS[x.weekday()], "peso": round(p, 3), "importe": imp,
                      "facturas": max(1, round(imp / prom)) if prom and imp > 0 else 0, "pasado": x < hoy})
    return {"meta": meta, "periodo_base": per_ant, "promedio_factura": round(prom, 2), "dias": filas,
            "facturas": sum(f["facturas"] for f in filas), "estacionalidad": est}


# ------------------------------------------------------------------ DTV (SENASA) — 12/12/2026
def _norm(t: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().upper()
    t = re.sub(r"\b(S\.?\s?A\.?|S\.?\s?R\.?\s?L\.?|S\.?\s?A\.?\s?S\.?|SOCIEDAD ANONIMA|SRL)\b", " ", t)
    return re.sub(r"[^A-Z0-9]+", " ", t).strip()


def dtv_lista(cuit: str) -> list[dict]:
    """DTV guardados por el robot (DATOS/<cuit>/dtv/<numero>.json), del más nuevo al más viejo."""
    out = []
    for r in glob.glob(os.path.join(datos.DATOS, cuit, "dtv", "[0-9]*.json")):
        d = _leer(r, None)
        if isinstance(d, dict) and d.get("numero"):
            out.append(d)
    return sorted(out, key=lambda d: (d.get("emision") or d.get("carga") or ""), reverse=True)


def dtv_resumen(cuit: str, razon_social: str = "", dias: int = 30, hoy: dt.date | None = None) -> dict:
    """Mercadería recibida por DTV en los últimos `dias`: kilos por producto, y cuántos DTV vinieron en consignación
    (propietario distinto del puestero: corresponde líquido producto). Los anulados y no admitidos no cuentan."""
    hoy = hoy or dt.date.today()
    desde = (hoy - dt.timedelta(days=dias)).isoformat()
    yo = _norm(razon_social)
    prods: dict = {}
    propietarios: dict = {}
    lista, n = [], 0
    for d in dtv_lista(cuit):
        f = (d.get("carga") or d.get("emision") or "")[:10]
        if f < desde:
            continue
        est = (d.get("estado") or "").lower()
        valido = est not in ("anulado", "no admitido", "rechazado")
        prop = d.get("propietario") or ""
        consig = bool(prop) and (not yo or _norm(prop) != yo)
        fila = {"numero": d["numero"], "fecha": f, "estado": d.get("estado") or "", "origen": (d.get("procedencia") or {}).get("id", ""),
                "propietario": prop, "consignacion": consig, "kilos": d.get("kilos") or 0,
                "productos": ", ".join(sorted({(c.get("producto") or "").split("(")[0].strip()
                                              for c in d.get("carga_detalle") or []})),
                "valido": valido}
        lista.append(fila)
        if not valido:
            continue
        n += 1
        if consig:
            p = propietarios.setdefault(prop, {"dtv": 0, "kilos": 0.0})
            p["dtv"] += 1
            p["kilos"] = round(p["kilos"] + (d.get("kilos") or 0), 2)
        for c in d.get("carga_detalle") or []:
            nom = (c.get("producto") or "").split("(")[0].strip() or "?"
            tot = (c.get("arribo") or {}).get("total") or (c.get("envio") or {}).get("total") or 0
            u = (c.get("unidad") or "").strip() or "?"
            k = f"{nom} ({u})"
            prods[k] = round(prods.get(k, 0) + tot, 2)
    return {"dias": dias, "dtv": n, "lista": lista, "productos": dict(sorted(prods.items(), key=lambda x: -x[1])),
            "consignacion": dict(sorted(propietarios.items(), key=lambda x: -x[1]["kilos"])),
            "ultima": _leer(os.path.join(datos.DATOS, cuit, "dtv", "_ultima.json"), {}).get("fecha", "")}


# ------------------------------------------------------------------ comisión desde el Libro IVA — 12/12/2026
def comision_libro_iva(cuit: str, hasta: dt.date | None = None, meses: int = 6) -> dict:
    """Comisión del puestero sacada de sus Libros IVA, con el criterio del estudio (Gaby, 12/12/2026): cada líquido
    producto va entero a COMPRAS (la mercadería del comitente) y solo la comisión a VENTAS (el resto de la venta se le
    factura a los compradores que retiran esa misma mercadería). Se aparea cada LP por tipo, punto de venta y número en
    los dos libros: comisión % = neto en ventas ÷ neto en compras. Devuelve la mediana, el rango y los LP que no cuadran
    (los que aparecen en un solo libro, o con un % muy distinto del resto)."""
    hasta = hasta or dt.date.today()
    a, m = hasta.year, hasta.month
    ventas, compras = {}, {}
    pers = []
    for _ in range(meses):
        m -= 1
        if m == 0:
            a, m = a - 1, 12
        pers.append(f"{a}-{m:02d}")
    leidos = []
    for per in pers:
        d = _leer(os.path.join(datos.DATOS, cuit, "libro_iva", f"{per}.json"), None)
        if not d:
            continue
        leidos.append(per)
        for lado, dest in (("comprobantes_ventas", ventas), ("comprobantes_compras", compras)):
            for c in d.get(lado) or []:
                if int(c.get("tipo") or 0) in TIPOS_LP:
                    k = (int(c["tipo"]), int(c.get("punto_venta") or 0), int(c.get("numero") or 0))
                    x = dest.setdefault(k, {"neto": 0.0, "total": 0.0, "fecha": c.get("fecha"), "nombre": c.get("nombre", ""), "periodo": per})
                    x["neto"] += float(c.get("neto") or 0) or float(c.get("total") or 0) / 1.105
                    x["total"] += float(c.get("total") or 0)
    pares, sueltos = [], []
    for k in sorted(set(ventas) | set(compras)):
        v, c = ventas.get(k), compras.get(k)
        if v and c and c["neto"] > 0:
            pares.append({"lp": f"{k[1]:05d}-{k[2]:08d}", "fecha": c["fecha"], "proveedor": c["nombre"] or v["nombre"],
                          "venta": round(c["neto"], 2), "comision": round(v["neto"], 2), "pct": v["neto"] / c["neto"]})
        else:
            sueltos.append({"lp": f"{k[1]:05d}-{k[2]:08d}", "en": "ventas" if v else "compras", "fecha": (v or c)["fecha"],
                            "nombre": (v or c)["nombre"]})
    if not pares:
        return {"pct": None, "pares": [], "sueltos": sueltos, "periodos": leidos,
                "motivo": "no hay líquidos producto en ventas y compras a la vez" if leidos else "faltan los Libros IVA"}
    pcts = sorted(p["pct"] for p in pares)
    med = pcts[len(pcts) // 2] if len(pcts) % 2 else (pcts[len(pcts) // 2 - 1] + pcts[len(pcts) // 2]) / 2
    raros = [p for p in pares if abs(p["pct"] - med) > 0.01]               # más de 1 punto de diferencia
    return {"pct": round(med, 4), "minimo": round(pcts[0], 4), "maximo": round(pcts[-1], 4), "pares": pares,
            "raros": raros, "sueltos": sueltos, "periodos": leidos}


# ------------------------------------------------------------------ controles mensuales — 12/12/2026
def _neto(c: dict) -> float:
    n = float(c.get("neto") or 0) + float(c.get("no_gravado") or 0) + float(c.get("exento") or 0)
    return n if n else float(c.get("total") or 0) / 1.105          # B o C sin desglose: frutas y verduras al 10,5 %


def controles(cuit: str, hasta: dt.date | None = None, meses: int = 6) -> list[dict]:
    """Por mes, con el criterio del estudio (LP entero en compras, comisión en ventas):
      · mercadería: ventas a los compradores (todo lo que no es LP) contra los LP en compras. Si se liquidó a los
        proveedores más de lo que se vendió, el crédito supera al débito en esa mercadería: alerta.
      · Ingresos Brutos: base del consignatario estimada = ventas totales − LP en compras (lo transferido a los
        comitentes), contra la base declarada en la DJ (Convenio / ARBA / AGIP, lo que haya bajado el robot).
        Si declara bastante más, puede estar pagando sobre la venta total; si declara bastante menos, a revisar."""
    hasta = hasta or dt.date.today()
    a, m = hasta.year, hasta.month
    out = []
    for _ in range(meses):
        m -= 1
        if m == 0:
            a, m = a - 1, 12
        per = f"{a}-{m:02d}"
        d = _leer(os.path.join(datos.DATOS, cuit, "libro_iva", f"{per}.json"), None)
        if not d or d.get("comprobantes_ventas") is None:
            continue
        ventas = d.get("comprobantes_ventas") or []
        signo = lambda c: -1 if int(c.get("tipo") or 0) in (3, 8, 13, 53, 113) else 1      # noqa: E731  notas de crédito
        merc = round(sum(signo(c) * _neto(c) for c in ventas if int(c.get("tipo") or 0) not in TIPOS_LP), 2)
        com = round(sum(_neto(c) for c in ventas if int(c.get("tipo") or 0) in TIPOS_LP), 2)
        lp = round(sum(_neto(c) for c in d.get("comprobantes_compras") or [] if int(c.get("tipo") or 0) in TIPOS_LP), 2)
        base_est = round(merc + com - lp, 2)
        declarada, fuentes = 0.0, []
        for fuente, ruta in (("Convenio", os.path.join(datos.DATOS, cuit, "sifere", f"{per}.json")),
                             ("ARBA", os.path.join(datos.DATOS, cuit, "arba", f"{per}.json")),
                             ("AGIP", os.path.join(datos.DATOS, cuit, "agip_ddjj", f"{per}.json"))):
            x = _leer(ruta, None)
            if not x:
                continue
            acts = [a_ for v in (x.get("jurisdicciones") or {}).values() for a_ in (v or {}).get("actividades") or []] \
                if fuente == "Convenio" else x.get("actividades") or []
            if acts:
                declarada += sum(float(a_.get("base_imponible") or 0) for a_ in acts)
                fuentes.append(fuente)
            if fuente == "Convenio" and acts:
                break                                                 # en Convenio, la base ya incluye todas
        alertas = []
        if lp and merc < lp * 0.98:
            alertas.append(f"se liquidó a los proveedores más de lo que se vendió ({lp:,.0f} contra {merc:,.0f})".replace(",", "."))
        if fuentes and base_est > 0:
            if declarada > base_est * 1.15:
                alertas.append("IIBB: la base declarada es bastante mayor que la del consignatario (¿se paga sobre la venta total?)")
            elif declarada < base_est * 0.85:
                alertas.append("IIBB: la base declarada es menor que la estimada")
        out.append({"periodo": per, "ventas_mercaderia": merc, "comision": com, "lp_compras": lp, "base_estimada": base_est,
                    "base_declarada": round(declarada, 2) if fuentes else None, "fuentes": fuentes, "alertas": alertas})
    return out


# ------------------------------------------------------------------ acreditaciones — 12/12/2026
# Gaby: "no siempre nos mandan toda la info de acreditación en diversas cuentas (en general te mienten) ... nos
# enteramos tarde, por lo que facturás primero a ojo y vas ajustando hacia adelante". Las acreditaciones son un PISO de
# lo vendido: si superan lo facturado, la diferencia se reparte en los días que quedan del mes; si no, no se baja nada.
def _ruta_acred(cuit: str) -> str:
    return os.path.join(BASE, "acreditaciones", f"{cuit}.json")


def acreditaciones(cuit: str, desde: str = "", hasta: str = "") -> list[dict]:
    return [a for a in _leer(_ruta_acred(cuit), []) if (not desde or a["fecha"] >= desde) and (not hasta or a["fecha"] <= hasta)]


def agregar_acreditaciones(cuit: str, filas: list[dict], por: str) -> int:
    """filas: {fecha 'AAAA-MM-DD', cuenta, importe}. Las repetidas (misma fecha, cuenta e importe) no se duplican."""
    if not re.fullmatch(r"\d{11}", cuit or ""):
        raise ErrorPuesto("CUIT inválido")
    todas = _leer(_ruta_acred(cuit), [])
    vistas = {(a["fecha"], a["cuenta"], a["importe"]) for a in todas}
    n = 0
    for f in filas:
        fe, imp = str(f.get("fecha") or ""), f.get("importe")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", fe) or not isinstance(imp, (int, float)) or imp <= 0:
            continue
        k = (fe, str(f.get("cuenta") or "").strip()[:60], round(float(imp), 2))
        if k in vistas:
            continue
        vistas.add(k)
        todas.append({"fecha": k[0], "cuenta": k[1], "importe": k[2], "por": por,
                      "cargado": dt.datetime.now().isoformat(timespec="seconds")})
        n += 1
    os.makedirs(os.path.dirname(_ruta_acred(cuit)), exist_ok=True)
    _guardar(_ruta_acred(cuit), sorted(todas, key=lambda a: (a["fecha"], a["cuenta"])))
    return n


def borrar_acreditacion(cuit: str, fecha: str, cuenta: str, importe: float) -> None:
    todas = [a for a in _leer(_ruta_acred(cuit), []) if (a["fecha"], a["cuenta"], a["importe"]) != (fecha, cuenta, importe)]
    _guardar(_ruta_acred(cuit), todas)


def facturado_mes(cuit: str, hasta: dt.date) -> float:
    """Total facturado (todas las facturas de venta, sin LP) del mes de `hasta` hasta ese día: lo emitido según ARCA
    (Mis Comprobantes) y, después del último día que tenga ARCA, lo de los lotes del facturador."""
    from . import facturador as fz
    ini = hasta.replace(day=1).isoformat()
    em = [e for e in fz.emitidas(cuit, 2) if ini <= (e.get("fecha") or "") <= hasta.isoformat() and e.get("moneda") == "PES"]
    corte = max((e["fecha"] for e in em), default="")
    t = sum(e["importe"] * (1.105 if e.get("letra") == "A" else 1) for e in em)
    for lo in fz.lotes(cuit):
        if lo.get("estado") == "anulado":
            continue
        for it in lo.get("items") or []:
            f = it.get("fecha_serv") or ""
            if it.get("incluir", True) and corte < f and ini <= f <= hasta.isoformat():
                t += float(it.get("importe") or 0) * (1.105 if it.get("cond_iva") == "Responsable Inscripto" else 1)
    return round(t, 2)


def ajuste_acreditaciones(cuit: str, fecha: dt.date, pesos_dow: list[float] | None = None) -> dict:
    """Cuánto sumarle a la meta de `fecha` para alcanzar lo acreditado: diferencia (acreditado − facturado) hasta el
    último día con acreditaciones cargadas del mes, repartida por peso de día de la semana entre `fecha` y fin de mes."""
    ini = fecha.replace(day=1).isoformat()
    acr = acreditaciones(cuit, ini, (fecha - dt.timedelta(days=1)).isoformat())
    if not acr:
        return {"ajuste": 0.0, "motivo": "sin acreditaciones cargadas este mes"}
    ultimo = dt.date.fromisoformat(max(a["fecha"] for a in acr))
    acreditado = round(sum(a["importe"] for a in acr), 2)
    facturado = facturado_mes(cuit, ultimo)
    falta = round(acreditado - facturado, 2)
    base = {"acreditado": acreditado, "facturado": facturado, "hasta": ultimo.isoformat(), "diferencia": falta}
    if falta <= 0:
        return {**base, "ajuste": 0.0, "motivo": "lo facturado ya cubre lo acreditado"}
    if pesos_dow is None:
        est = estacionalidad(cuit, fecha.replace(day=1))
        pesos_dow = [x if x is not None else 1.0 for x in est["dow"]]
    fin = calendar.monthrange(fecha.year, fecha.month)[1]
    dias = [fecha.replace(day=d) for d in range(fecha.day, fin + 1)]
    tot = sum(pesos_dow[d.weekday()] for d in dias) or 1
    return {**base, "ajuste": round(falta * pesos_dow[fecha.weekday()] / tot, 2)}


# ------------------------------------------------------------------ apertura por tipo de cliente y rankings — 13/12/2026
LETRA_A = {1, 2, 3, 4, 5, 39, 51, 52, 53, 201, 202, 203}
NOTAS_CREDITO = {3, 8, 13, 53, 113, 203, 208, 213}
TIPOS_CLIENTE = [("ri", "Responsables inscriptos (A)"), ("lp", "Líquidos producto"),
                 ("mono", "Monotributistas / exentos (B con CUIT)"), ("cf", "Consumidor final")]


def tipo_cliente(c: dict) -> str:
    t = int(c.get("tipo") or 0)
    if t in TIPOS_LP:
        return "lp"
    if t in LETRA_A:
        return "ri"
    doc = re.sub(r"\D", "", str(c.get("cuit") or "")).lstrip("0")
    return "mono" if len(doc) == 11 and doc[:2] in ("20", "23", "24", "27", "30", "33", "34") else "cf"


def apertura(cuit: str, hasta: dt.date | None = None, meses: int = 12) -> dict:
    """Por mes y en total: cantidad de comprobantes (sin notas de crédito), importe (las notas de crédito restan),
    % sobre el total y promedio por día con facturación, para RI, LP, monotributistas/exentos y consumidor final."""
    hasta = hasta or dt.date.today()
    a, m = hasta.year, hasta.month
    pers = []
    for _ in range(meses):
        m -= 1
        if m == 0:
            a, m = a - 1, 12
        pers.append(f"{a}-{m:02d}")
    out: dict = {}
    for per in sorted(pers):
        d = _leer(os.path.join(datos.DATOS, cuit, "libro_iva", f"{per}.json"), None)
        if not d or d.get("comprobantes_ventas") is None:
            continue
        fila = {k: {"n": 0, "importe": 0.0} for k, _ in TIPOS_CLIENTE}
        dias = set()
        for c in d["comprobantes_ventas"]:
            k = tipo_cliente(c)
            t = int(c.get("tipo") or 0)
            imp = float(c.get("total") or 0)
            if t in NOTAS_CREDITO:
                fila[k]["importe"] -= abs(imp)
            else:
                fila[k]["importe"] += imp
                fila[k]["n"] += 1
            f = _fecha(c.get("fecha"))
            if f:
                dias.add(f)
        tot = sum(v["importe"] for v in fila.values())
        for v in fila.values():
            v["importe"] = round(v["importe"], 2)
            v["pct"] = round(v["importe"] / tot, 4) if tot else 0.0
            v["diario"] = round(v["importe"] / len(dias), 2) if dias else 0.0
            v["n_diario"] = round(v["n"] / len(dias), 1) if dias else 0.0
        out[per] = {"tipos": fila, "total": round(tot, 2), "n": sum(v["n"] for v in fila.values()), "dias": len(dias)}
    dias_t = sum(x["dias"] for x in out.values())
    tot_t = sum(x["total"] for x in out.values())
    total = {}
    for k, _ in TIPOS_CLIENTE:
        n = sum(x["tipos"][k]["n"] for x in out.values())
        imp = round(sum(x["tipos"][k]["importe"] for x in out.values()), 2)
        total[k] = {"n": n, "importe": imp, "pct": round(imp / tot_t, 4) if tot_t else 0.0,
                    "diario": round(imp / dias_t, 2) if dias_t else 0.0, "n_diario": round(n / dias_t, 1) if dias_t else 0.0,
                    "mensual": round(imp / len(out), 2) if out else 0.0, "n_mensual": round(n / len(out), 1) if out else 0.0}
    return {"meses": out, "total": total, "total_importe": round(tot_t, 2), "dias": dias_t, "tipos": TIPOS_CLIENTE}


def _producto_nombre(descripcion: str, prods: list[dict]) -> str:
    from . import puesto_avisos as pav
    b = pav.producto_base(descripcion, prods)
    if b:
        return b["producto"]
    w = re.sub(r"[^A-Za-zÁÉÍÓÚÑáéíóúñ ]", " ", (descripcion or "").split("(")[0]).split()
    return w[0].capitalize() if w else "?"


def ranking(cuit: str, dias: int = 90, hoy: dt.date | None = None, n: int = 10) -> dict:
    """Qué compra (DTV: kilos; avisos de los proveedores para el LP: bultos e importe sugerido) y qué vende (renglones de
    las facturas hechas con el facturador del sistema: cantidad e importe). Agrupado por producto de la tabla."""
    from . import facturador as fz
    from . import puesto_avisos as pav
    hoy = hoy or dt.date.today()
    desde = (hoy - dt.timedelta(days=dias)).isoformat()
    prods = productos(cuit)
    dtv: dict = {}
    for d in dtv_lista(cuit):
        if (d.get("carga") or d.get("emision") or "")[:10] < desde or (d.get("estado") or "").lower() in ("anulado", "no admitido", "rechazado"):
            continue
        for c in d.get("carga_detalle") or []:
            k = _producto_nombre(c.get("producto") or "", prods)
            x = dtv.setdefault(k, {"kilos": 0.0, "dtv": 0})
            x["kilos"] += (c.get("arribo") or {}).get("total") or (c.get("envio") or {}).get("total") or 0
            x["dtv"] += 1
    lp: dict = {}
    for r in pav.lista(cuit):
        if (r.get("fecha") or "") < desde:
            continue
        k = _producto_nombre(r["producto"], prods)
        x = lp.setdefault(k, {"bultos": 0.0, "importe": 0.0})
        x["bultos"] += r.get("bultos") or 0
        x["importe"] += r.get("importe") or 0
    ven: dict = {}
    sin_detalle = 0.0
    for lo in fz.lotes(cuit):
        if lo.get("estado") == "anulado":
            continue
        for it in lo.get("items") or []:
            if not it.get("incluir", True) or (it.get("fecha_serv") or lo.get("creado", "")[:10]) < desde:
                continue
            con = it.get("concepto") or ""
            b = pav.producto_base(con, prods)
            if not b:
                sin_detalle += float(it.get("importe") or 0)
                continue
            x = ven.setdefault(b["producto"], {"renglones": 0, "importe": 0.0})
            x["renglones"] += 1
            x["importe"] += float(it.get("importe") or 0)
    top = lambda dic, campo: [(k, {kk: round(vv, 2) if isinstance(vv, float) else vv for kk, vv in v.items()})  # noqa: E731
                              for k, v in sorted(dic.items(), key=lambda x: -x[1][campo])[:n]]
    return {"dias": dias, "dtv": top(dtv, "kilos"), "lp": top(lp, "importe"), "ventas": top(ven, "importe"),
            "ventas_sin_detalle": round(sin_detalle, 2)}
