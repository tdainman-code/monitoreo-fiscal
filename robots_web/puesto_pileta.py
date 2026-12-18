"""Puesto · Bordes de la pileta (Gaby, 16/12/2026): por puestero y por mes, cuánta plata le entra (acreditaciones), cuánto
compra (compras valorizadas) y cuánto vende (venta estimada), contra lo facturado. Mide; no emite nada.

1. Acreditaciones, desagiadas de las retenciones que ya baja el Monitoreo (Biblioteca, fuente «sircreb»):
   acreditado = retenido / alícuota del padrón SIRCREB de ese mes. Las cuentas CVU (Mercado Pago y billeteras) van como
   SIRCUPA; las CBU, como bancos. Impuesto al cheque: pendiente (el Monitoreo todavía no baja esa percepción).
   Las acreditaciones cargadas a mano en Puesto se muestran aparte. Es un PISO: hay acreditaciones sin retención.
2. Compras valorizadas = kilos de los DTV-e × precio de referencia ($/kg de esa semana, tabla «Precios de referencia»);
   si el productor tiene líquido producto ese mes, va el valor real del LP (total del comprobante: Rodrigo los hace en
   SOS Contador y no hay detalle por producto en el sistema). LP sin DTV-e del mes también suman.
3. Venta estimada = compras valorizadas × (1 + margen del puestero, ficha, 5 % si no se cargó).
   Diferencia a documentar a consumidor final = la mayor entre (acreditaciones − facturado) y (venta estimada − facturado).
4. Propuesta para el plan del mes en curso (la confirma Liz): meta a consumidor final = la mayor entre la venta estimada
   del mes (DTV-e que van entrando, proyectados al mes) y las acreditaciones del último mes con dato, menos la RESERVA de
   los compradores identificados habituales (retiros diarios que se liquidan por semana o por mes: aparecen en 2 de los
   últimos 3 meses; se reserva su promedio, menos lo que ya se les facturó este mes). Confirmada, la usa el plan del mes y
   la facturación nocturna.
"""
from __future__ import annotations

import calendar
import csv
import datetime as dt
import io
import os
import re

from . import datos, puesto as pu, puesto_normalizacion as pn

MARGEN_DEFECTO = 0.05
NO_VALIDOS = ("anulado", "no admitido", "rechazado")
RUTA_PRECIOS = lambda: os.path.join(pu.BASE, "precios_referencia.json")   # noqa: E731


# ------------------------------------------------------------------ 1. acreditaciones
def _es_cvu(ag: dict) -> bool:
    cbu = re.sub(r"\D", "", str(ag.get("cbu") or ""))
    rs = (ag.get("razon_social") or "").upper()
    return cbu.startswith("00000") or "MERCADO" in rs and "PAGO" in rs or "MERCADOLIBRE" in rs.replace(" ", "")


def acreditaciones_mes(cuit: str, per: str) -> dict:
    from . import biblioteca as bib
    vs = bib.versiones(cuit, per, "sircreb")
    v = vs[-1] if vs else {}
    det = v.get("detalle") or {}
    alic = float(det.get("alicuota") or (v.get("inclusion") or {}).get("alicuota") or 0)
    ret = {"bancos": 0.0, "billeteras": 0.0}
    for ag in det.get("agentes") or v.get("filas") or []:
        ret["billeteras" if _es_cvu(ag) else "bancos"] += float(ag.get("importe") or 0)
    out = {"hay_dato": bool(vs), "alicuota": alic or None}
    for k, r in ret.items():
        out[k] = {"retenido": round(r, 2), "acreditado": round(r / (alic / 100), 2) if r and alic else (0.0 if not r else None)}
    ini, fin = f"{per}-01", f"{per}-{calendar.monthrange(int(per[:4]), int(per[5:]))[1]:02d}"
    out["manual"] = round(sum(float(a.get("importe") or 0) for a in pu.acreditaciones(cuit, ini, fin)), 2)
    out["cheque"] = None                            # pendiente: el Monitoreo todavía no baja la percepción del cheque
    padron = sum((out[k]["acreditado"] or 0) for k in ("bancos", "billeteras"))
    out["padron"] = round(padron, 2)
    out["total"] = round(max(padron, out["manual"]), 2)       # piso: la mayor de las dos (no se suman: se pisarían)
    return out


# ------------------------------------------------------------------ 2. precios de referencia
def precios() -> dict:
    """{producto normalizado: {"nombre", "semanas": {"AAAA-MM-DD" (lunes): $/kg}}}"""
    return pu._leer(RUTA_PRECIOS(), {"productos": {}})


def _lunes(f: dt.date) -> dt.date:
    return f - dt.timedelta(days=f.weekday())


def _num(t) -> float | None:
    s = str(t if t is not None else "").strip().replace("$", "").replace(" ", "")
    if not s:
        return None
    if "," in s or re.fullmatch(r"\d{1,3}(\.\d{3})+", s):      # 1.234,50 o 1.000 (punto de miles)
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def cargar_precios(contenido: bytes, nombre: str, por: str) -> int:
    """Excel o CSV con columnas Producto | Fecha (o Semana) | $/kg (Precio). Se guarda el histórico por semana."""
    filas = []
    if nombre.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        ws = load_workbook(io.BytesIO(contenido), data_only=True, read_only=True).active
        filas = [list(r) for r in ws.iter_rows(values_only=True)]
    else:
        txt = contenido.decode("utf-8-sig", errors="replace")
        filas = list(csv.reader(io.StringIO(txt), delimiter=";" if txt.count(";") > txt.count(",") else ","))
    if not filas:
        raise pu.ErrorPuesto("El archivo está vacío")
    cab = [pu._norm(str(c or "")) for c in filas[0]]
    i_p = next((i for i, c in enumerate(cab) if c.startswith("PRODUCTO") or c.startswith("ESPECIE")), None)
    i_f = next((i for i, c in enumerate(cab) if c.startswith("FECHA") or c.startswith("SEMANA")), None)
    i_v = next((i for i, c in enumerate(cab) if "KG" in c or c.startswith("PRECIO")), None)
    if None in (i_p, i_f, i_v):
        raise pu.ErrorPuesto("Faltan columnas: Producto, Fecha (o Semana) y $/kg")
    d = precios()
    n = 0
    for f in filas[1:]:
        if len(f) <= max(i_p, i_f, i_v) or not f[i_p]:
            continue
        fe = f[i_f] if isinstance(f[i_f], (dt.date, dt.datetime)) else pu._fecha(str(f[i_f] or ""))
        if isinstance(fe, dt.datetime):
            fe = fe.date()
        v = f[i_v] if isinstance(f[i_v], (int, float)) else _num(f[i_v])
        if not fe or not v or v <= 0:
            continue
        k = pu._norm(str(f[i_p]))
        x = d["productos"].setdefault(k, {"nombre": str(f[i_p]).strip()[:60], "semanas": {}})
        x["semanas"][_lunes(fe).isoformat()] = round(float(v), 2)
        n += 1
    if not n:
        raise pu.ErrorPuesto("No se leyó ningún precio (revisá fechas y montos)")
    d["actualizado"] = {"por": por, "fecha": dt.date.today().isoformat(), "archivo": os.path.basename(nombre)[:80]}
    pu._guardar(RUTA_PRECIOS(), d)
    return n


def _clave_producto(nombre_dtv: str, d: dict) -> str | None:
    n = pu._norm(re.split(r"[-(]", nombre_dtv or "")[0])
    if not n:
        return None
    if n in d["productos"]:
        return n
    cands = [k for k in d["productos"] if k and (k in n or n in k)]
    return max(cands, key=len) if cands else None


def precio_kg(nombre_dtv: str, fecha: dt.date, d: dict | None = None) -> float | None:
    """Precio de la semana; si no hay, el de la semana anterior más cercana (hasta 5 semanas) o la siguiente (2)."""
    d = d or precios()
    k = _clave_producto(nombre_dtv, d)
    if not k:
        return None
    sem = d["productos"][k]["semanas"]
    lun = _lunes(fecha)
    for delta in [0] + [-7 * i for i in range(1, 6)] + [7, 14]:
        v = sem.get((lun + dt.timedelta(days=delta)).isoformat())
        if v:
            return v
    return None


def precio_kg_cercano(nombre_dtv: str, fecha: dt.date, d: dict | None = None) -> tuple[float, str] | None:
    """18/12/2026 (B2): si no hay precio cerca de la fecha, el de la semana cargada más cercana, sea cual sea (valor
    APROXIMADO: con la inflación, un precio de otro mes no es el del día). Devuelve (precio, semana)."""
    d = d or precios()
    k = _clave_producto(nombre_dtv, d)
    if not k:
        return None
    sem = {s: v for s, v in d["productos"][k]["semanas"].items() if v}
    if not sem:
        return None
    lun = _lunes(fecha).isoformat()
    s = min(sem, key=lambda x: abs((dt.date.fromisoformat(x) - dt.date.fromisoformat(lun)).days))
    return sem[s], s


# ------------------------------------------------------------------ 3. compras, ventas, reserva
def _kg_carga(c: dict) -> float:
    return float((c.get("arribo") or {}).get("total") or (c.get("envio") or {}).get("total") or 0)


def compras_mes(cuit: str, per: str, yo: str, dtvs: list[dict], lps: list[dict], pr: dict, hasta: dt.date | None = None) -> dict:
    por_prod: dict = {}
    kg = kg_sin_precio = 0.0
    for x in dtvs:
        f = (x.get("carga") or x.get("emision") or "")[:10]
        if f[:7] != per or (x.get("estado") or "").lower() in NO_VALIDOS or (hasta and f > hasta.isoformat()):
            continue
        fe = pu._fecha(f) or dt.date(int(per[:4]), int(per[5:]), 1)
        p = por_prod.setdefault(pn._productor(x, yo), {"kilos": 0.0, "ref": 0.0, "kg_sin_precio": 0.0})
        cargas = x.get("carga_detalle") or [{"producto": "?", "envio": {"total": x.get("kilos") or 0}}]
        for c in cargas:
            k = _kg_carga(c)
            pk = precio_kg(c.get("producto") or "", fe, pr)
            p["kilos"] += k
            kg += k
            if pk:
                p["ref"] += k * pk
            else:
                p["kg_sin_precio"] += k
                kg_sin_precio += k
    usados = set()
    valor_ref = valor_lp = 0.0
    for nom, p in por_prod.items():
        mios = [i for i, l in enumerate(lps) if pn._parecido(nom, l["nombre"])]
        if mios:
            usados |= set(mios)
            p["lp"] = sum(lps[i]["total"] for i in mios)
            valor_lp += p["lp"]
        else:
            valor_ref += p["ref"]
    lp_sin_dtv = sum(l["total"] for i, l in enumerate(lps) if i not in usados)
    return {"kilos": round(kg, 2), "kg_sin_precio": round(kg_sin_precio, 2), "valor_ref": round(valor_ref, 2),
            "valor_lp": round(valor_lp + lp_sin_dtv, 2), "total": round(valor_ref + valor_lp + lp_sin_dtv, 2),
            "productores": len(por_prod)}


def _ventas_por_comprador(cuit: str, per: str) -> dict:
    """Facturado por comprador identificado (CUIT) en el mes: Libro IVA; si no está, Mis Comprobantes emitidos."""
    out: dict = {}
    d = pu._libro(cuit, per)
    if d:
        for c in pu.ventas_puesto(cuit, d):
            doc = pn._doc(c)
            if doc and int(c.get("tipo") or 0) not in pu.TIPOS_LP and pu.tipo_cliente(c) != "cf":
                out[doc] = out.get(doc, 0.0) + pn._signo(c)
        return out
    ruta = os.path.join(datos.DATOS, cuit, per, "emitidos.csv")
    try:
        with open(ruta, encoding="utf-8-sig", errors="replace") as fh:
            for r in csv.DictReader(fh, delimiter=";"):
                t = re.match(r"\s*(\d+)", r.get("Tipo de Comprobante") or r.get("Tipo") or "")
                doc = re.sub(r"\D", "", r.get("Nro. Doc. Receptor") or "").lstrip("0")
                if not t or int(t[1]) in pu.TIPOS_LP or len(doc) != 11:
                    continue
                v = _num(r.get("Imp. Total")) or 0.0
                out[doc] = out.get(doc, 0.0) + (-abs(v) if int(t[1]) in pu.NOTAS_CREDITO else v)
    except OSError:
        pass
    return out


def reserva(cuit: str, hoy: dt.date) -> dict:
    """Compradores identificados habituales (2 de los últimos 3 meses cerrados): su promedio, menos lo ya facturado."""
    pers = pn._pers(hoy, 3)
    meses = [_ventas_por_comprador(cuit, p) for p in pers]
    este = _ventas_por_comprador(cuit, hoy.strftime("%Y-%m"))
    nombres = {}
    out, total = [], 0.0
    for doc in set().union(*meses):
        vals = [m.get(doc, 0.0) for m in meses]
        if sum(1 for v in vals if v > 0) < 2:
            continue
        prom = sum(vals) / 3
        ya = este.get(doc, 0.0)
        falta = max(0.0, prom - ya)
        total += falta
        out.append({"cuit": doc, "nombre": nombres.get(doc, ""), "promedio": round(prom, 2), "ya": round(ya, 2),
                    "reserva": round(falta, 2)})
    return {"compradores": sorted(out, key=lambda x: -x["promedio"]), "total": round(total, 2)}


def puestero(cuit: str, hoy: dt.date | None = None, meses: int = 12) -> dict:
    hoy = hoy or dt.date.today()
    p = pu.puestero(cuit)
    margen = p.get("margen_pileta") if p.get("margen_pileta") is not None else MARGEN_DEFECTO
    norma = pn.puestero(cuit, hoy, meses)
    yo = pu._norm(norma["razon_social"])
    dtvs = pu.dtv_lista(cuit)
    pr = precios()
    from . import puesto_productores as pp
    filas = {}
    from . import acred_ventas as av
    from . import puesto_semaforos as ps
    ps_p = ps.parametros()
    vts = av.ventas(cuit, list(norma["meses"]))[0]
    for per in norma["meses"]:
        n = norma["meses"][per]
        ac = av.acreditaciones(cuit, per)               # 18/12/2026 (Gaby, B1): del cálculo del Monitoreo (A1)
        co = compras_mes(cuit, per, yo, dtvs, pp._lps(cuit, per, pu._libro(cuit, per) or {}), pr)
        est = round(co["total"] * (1 + margen), 2)
        fv = vts.get(per)
        fact = fv if fv is not None else n["facturado"]
        dif = max((ac["total"] - fact) if ac["total"] else 0.0, (est - fact) if est else 0.0, 0.0)
        try:                                            # 18/12/2026 (B2): el mismo cálculo del semáforo de compras
            dl = ps.compras_mes(cuit, per, yo, dtvs, pr, ps_p)["total"]
        except Exception:
            dl = None
        filas[per] = {"acreditaciones": ac, "compras": co, "venta_estimada": est, "ventas": n["ventas"], "facturado": fact,
                      "dtv_lp": dl,
                      "resto": round(n["ventas"]["clientes"] + n["ventas"]["puesteros"], 2),
                      "diferencia_cf": round(dif, 2)}
    # mes en curso: propuesta para el plan
    per = hoy.strftime("%Y-%m")
    dias_mes = calendar.monthrange(hoy.year, hoy.month)[1]
    co = compras_mes(cuit, per, yo, dtvs, pp._lps(cuit, per, pu._libro(cuit, per) or {}), pr, hasta=hoy)
    proy = round(co["total"] * dias_mes / max(1, hoy.day - 1), 2) if hoy.day > 1 else 0.0
    est = round(proy * (1 + margen), 2)
    ult = next(((q, filas[q]["acreditaciones"]["total"]) for q in sorted(filas, reverse=True)
                if filas[q]["acreditaciones"]["total"]), (None, 0.0))
    res = reserva(cuit, hoy)
    base = max(est, ult[1])
    conf = (p.get("meta_cf") or {}).get(per)
    propuesta = {"periodo": per, "compras_al_dia": co, "compras_proyectadas": proy, "venta_estimada": est,
                 "acreditaciones_ref": {"periodo": ult[0], "total": ult[1]}, "base": round(base, 2), "reserva": res,
                 "meta_cf": round(max(0.0, base - res["total"]), 2), "confirmada": conf}
    return {"cuit": cuit, "razon_social": norma["razon_social"], "margen": margen, "meses": filas, "propuesta": propuesta,
            "precios": {"productos": len(pr.get("productos") or {}), "actualizado": pr.get("actualizado")}}


def confirmar(cuit: str, periodo: str, monto: float, por: str) -> None:
    if not re.fullmatch(r"\d{4}-\d{2}", periodo or "") or monto is None or monto < 0:
        raise pu.ErrorPuesto("Meta inválida")
    d = pu.puestero(cuit)
    metas = dict(d.get("meta_cf") or {})
    metas[periodo] = {"monto": round(float(monto), 2), "por": por, "fecha": dt.date.today().isoformat()}
    d["meta_cf"] = metas
    pu._guardar(pu._ruta(cuit), d)


def anular(cuit: str, periodo: str) -> None:
    d = pu.puestero(cuit)
    metas = dict(d.get("meta_cf") or {})
    metas.pop(periodo, None)
    d["meta_cf"] = metas
    pu._guardar(pu._ruta(cuit), d)


def total(hoy: dt.date | None = None, meses: int = 12) -> dict:
    hoy = hoy or dt.date.today()
    por = [puestero(c, hoy, meses) for c in sorted(pu.puesteros())]
    pers = pn._pers(hoy, meses)
    tot = {}
    for per in pers:
        s = {"acreditado": 0.0, "compras": 0.0, "venta_estimada": 0.0, "facturado": 0.0, "cf": 0.0, "terceros": 0.0,
             "resto": 0.0, "diferencia_cf": 0.0}
        for r in por:
            m = r["meses"][per]
            s["acreditado"] += m["acreditaciones"]["total"]
            s["compras"] += m["compras"]["total"]
            s["venta_estimada"] += m["venta_estimada"]
            s["facturado"] += m["facturado"]
            s["cf"] += m["ventas"]["cf"]
            s["terceros"] += m["ventas"]["terceros"]
            s["resto"] += m["resto"]
            s["diferencia_cf"] += m["diferencia_cf"]
        tot[per] = {k: round(v, 2) for k, v in s.items()}
    return {"puesteros": por, "meses": pers, "total": tot}
