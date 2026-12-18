"""Puesto · semáforos de compras y de ventas (B2, Gaby 18/12/2026). Un solo cálculo que se ve en «Bordes de la
pileta» y en «Normalización»; «Ver detalle» lleva al mismo detalle.

COMPRAS: DTV (mercadería que entró, SENASA) contra LP (líquido producto: la compra en blanco), solo puestos con LP.
- Por VALOR: kilos del DTV a precio de referencia del Mercado Central de la semana del DTV, contra el importe de las LP
  del mismo productor (Libro IVA / Mis Comprobantes).
- Por KILOS, producto por producto: kilos del DTV contra los kilos liquidados. Las LP del Libro IVA no traen kilos: los
  kilos liquidados salen de los avisos de proveedores (bultos × kilos por bulto) cuando están cargados.
- Lectura: kilos parejos y diferencia solo en plata = diferencia de precio; kilos DTV mayores que LP = entró más
  mercadería que la comprada en blanco.
- Colores (parámetros): verde kilos hasta 5 % y valor hasta 15 %; amarillo kilos 5–15 % o valor 15–30 %; rojo kilos más
  de 15 %, valor más de 30 % o diferencia en $ mayor que el monto que fije Gabriel.
VENTAS: acreditaciones vs ventas facturadas, el mismo cálculo y colores del Monitoreo (acred_ventas, A1).
"""
from __future__ import annotations

import datetime as dt
import os

from . import puesto as pu
from . import puesto_normalizacion as pn
from . import puesto_pileta as pl

PARAM_DEFECTO = {"verde_kg": 0.05, "amarillo_kg": 0.15, "verde_valor": 0.15, "amarillo_valor": 0.30, "tope_dif": None}
ORDEN = {"rojo": 0, "amarillo": 1, "verde": 2, "sin_lp": 3, "sin_dato": 4}
TEXTO = {"rojo": "🔴", "amarillo": "🟡", "verde": "🟢", "sin_lp": "⚪", "sin_dato": "⚪"}
COBERTURA_MIN = 0.80          # si menos del 80 % de los kilos tiene precio de referencia, el valor no es comparable


def _ruta_param() -> str:
    return os.path.join(pu.BASE, "semaforos_parametros.json")


def parametros() -> dict:
    return {**PARAM_DEFECTO, **pu._leer(_ruta_param(), {})}


def guardar_parametros(p: dict, por: str) -> None:
    out = {}
    for k in ("verde_kg", "amarillo_kg", "verde_valor", "amarillo_valor"):
        v = float(p[k])
        if not 0 < v < 5:
            raise pu.ErrorPuesto("Los porcentajes van entre 0 y 500 %")
        out[k] = v
    if out["verde_kg"] >= out["amarillo_kg"] or out["verde_valor"] >= out["amarillo_valor"]:
        raise pu.ErrorPuesto("El verde tiene que ser menor que el amarillo")
    out["tope_dif"] = float(p["tope_dif"]) if p.get("tope_dif") not in (None, "") else None
    if out["tope_dif"] is not None and out["tope_dif"] <= 0:
        raise pu.ErrorPuesto("El monto tiene que ser mayor que cero (vacío: sin monto)")
    out["actualizado"] = {"por": por, "fecha": dt.date.today().isoformat()}
    pu._guardar(_ruta_param(), out)


def _producto(nombre: str) -> str:
    """Producto base para comparar DTV y avisos: «TOMATE REDONDO - CONSUMO» / «TOMATE 1RA CAJON 18 KG» → TOMATE."""
    from . import puesto_avisos as pa
    try:
        b = pa.producto_base(nombre, pu.productos_base())
        if b:
            return pu._norm(b["producto"])
    except Exception:       # noqa: BLE001
        pass
    w = [x for x in pu._norm(nombre).replace("-", " ").split() if x.isalpha() and len(x) > 2]
    return w[0] if w else "?"


def _avisos_mes(cuit: str, per: str) -> list[dict]:
    from . import puesto_avisos as pa
    try:
        return [x for x in pa.lista(cuit) if (x.get("fecha") or "")[:7] == per or _fecha_iso(x.get("fecha"))[:7] == per]
    except Exception:       # noqa: BLE001
        return []


def _fecha_iso(f) -> str:
    d = pu._fecha(f) if f else None
    return d.isoformat() if d else ""


def compras_mes(cuit: str, per: str, yo: str, dtvs: list[dict], pr: dict, p: dict) -> dict:
    """Por productor y por producto: kilos y valor del DTV, importe de LP y kilos liquidados (avisos)."""
    from . import puesto_productores as pp
    lps = pp._lps(cuit, per, pu._libro(cuit, per) or {})
    prod: dict = {}
    for x in dtvs:
        f = (x.get("carga") or x.get("emision") or "")[:10]
        if f[:7] != per or (x.get("estado") or "").lower() in pl.NO_VALIDOS:
            continue
        fe = pu._fecha(f) or dt.date(int(per[:4]), int(per[5:]), 1)
        quien = pn._productor(x, yo)
        r = prod.setdefault(quien, {"productor": quien, "kg_dtv": 0.0, "ref": 0.0, "kg_sin_precio": 0.0, "lp": 0.0,
                                    "kg_lp": 0.0, "kg_aprox": 0.0, "con_avisos": False, "productos": {}})
        for c in x.get("carga_detalle") or [{"producto": "?", "envio": {"total": x.get("kilos") or 0}}]:
            k = pl._kg_carga(c)
            pk = pl.precio_kg(c.get("producto") or "", fe, pr)
            pb = r["productos"].setdefault(_producto(c.get("producto") or ""), {"kg_dtv": 0.0, "ref": 0.0, "kg_lp": 0.0,
                                                                              "kg_sin_precio": 0.0, "kg_aprox": 0.0})
            r["kg_dtv"] += k
            pb["kg_dtv"] += k
            if not pk:                     # sin precio de esa semana: el de la semana cargada más cercana (aproximado)
                cerca = pl.precio_kg_cercano(c.get("producto") or "", fe, pr)
                if cerca:
                    pk = cerca[0]
                    r["kg_aprox"] += k
                    pb["kg_aprox"] += k
            if pk:
                r["ref"] += k * pk
                pb["ref"] += k * pk
            else:
                r["kg_sin_precio"] += k
                pb["kg_sin_precio"] += k
    usados = set()
    for quien, r in prod.items():
        mios = [i for i, l in enumerate(lps) if pn._parecido(quien, l["nombre"])]
        usados |= set(mios)
        r["lp"] = sum(lps[i]["total"] or 0 for i in mios)
    for i, l in enumerate(lps):                              # LP sin DTV del mismo productor
        if i not in usados and l.get("total"):
            n = l["nombre"] or l.get("cuit") or "?"
            r = prod.setdefault(n, {"productor": n, "kg_dtv": 0.0, "ref": 0.0, "kg_sin_precio": 0.0, "lp": 0.0, "kg_lp": 0.0,
                                    "kg_aprox": 0.0, "con_avisos": False, "productos": {}})
            r["lp"] += l["total"]
    for a in _avisos_mes(cuit, per):                         # kilos liquidados (avisos de proveedores)
        kg = (a.get("bultos") or 0) * (a.get("kg_bulto") or 0)
        if not kg:
            continue
        quien = next((q for q in prod if pn._parecido(q, a.get("proveedor") or "")), a.get("proveedor") or "?")
        r = prod.setdefault(quien, {"productor": quien, "kg_dtv": 0.0, "ref": 0.0, "kg_sin_precio": 0.0, "lp": 0.0,
                                    "kg_lp": 0.0, "kg_aprox": 0.0, "con_avisos": False, "productos": {}})
        r["kg_lp"] += kg
        r["con_avisos"] = True
        pb = r["productos"].setdefault(_producto(a.get("producto") or ""), {"kg_dtv": 0.0, "ref": 0.0, "kg_lp": 0.0,
                                                                          "kg_sin_precio": 0.0, "kg_aprox": 0.0})
        pb["kg_lp"] += kg
    filas = []
    for r in prod.values():
        r = {**r, **_medidas(r, p)}
        r["productos"] = sorted(({"producto": k, **v, **_medidas(v, p, lp=None)} for k, v in r["productos"].items()),
                                key=lambda x: -(x["kg_dtv"] - x["kg_lp"]))
        filas.append(r)
    filas.sort(key=lambda x: -(x["dif_valor"] or 0))
    # 18/12/2026 (Gaby): el total del PUESTO es todo el DTV valorizado contra todas las LP del mes, aunque los nombres
    # de los productores del DTV y de las LP no coincidan (el cruce por productor queda como detalle).
    con_lp = [r for r in filas if r["lp"]]
    tot = {k: round(sum(r[k] for r in filas), 2) for k in ("kg_dtv", "ref", "kg_sin_precio", "lp", "kg_lp", "kg_aprox")}
    tot["con_avisos"] = any(r["con_avisos"] for r in filas)
    tot = {**tot, **_medidas(tot, p)}
    tot["productores_lp"] = len(con_lp)
    tot["productores"] = len(filas)
    tot["kg_dtv_sin_lp"] = round(sum(r["kg_dtv"] for r in filas if not r["lp"]), 2)
    return {"periodo": per, "productores": filas, "total": tot}


def _medidas(r: dict, p: dict, lp: float | None | bool = True) -> dict:
    """Diferencias, % y color de un productor, producto o total. lp=None: sin comparación de valor (producto)."""
    kg_dtv, kg_lp = r.get("kg_dtv", 0.0), r.get("kg_lp", 0.0)
    dif_kg = round(kg_dtv - kg_lp, 2) if kg_lp else None
    pct_kg = round(dif_kg / kg_lp, 4) if kg_lp else None
    cob = (1 - r.get("kg_sin_precio", 0.0) / kg_dtv) if kg_dtv else 0.0
    out = {"dif_kg": dif_kg, "pct_kg": pct_kg, "cobertura": round(cob, 4),
           "aprox": round(r.get("kg_aprox", 0.0) / kg_dtv, 4) if kg_dtv else 0.0}
    if lp is None:
        return out
    ref, imp = r.get("ref", 0.0), r.get("lp", 0.0)
    comparable = bool(imp) and bool(kg_dtv) and cob >= COBERTURA_MIN
    dif_v = round(ref / cob - imp, 2) if comparable else None       # el DTV sin precio se completa a precio promedio
    pct_v = round(dif_v / imp, 4) if comparable else None
    if not imp:
        color = "sin_lp"
    elif not kg_dtv:
        color = "sin_dato"                     # hay LP pero no hay DTV bajados del mes: no se puede comparar
    elif pct_kg is None and pct_v is None:
        color = "sin_dato"
    else:
        a_kg, a_v = max(0.0, pct_kg or 0.0), max(0.0, pct_v or 0.0)        # solo preocupa lo que entró de más
        if a_kg > p["amarillo_kg"] or a_v > p["amarillo_valor"] or (p.get("tope_dif") and (dif_v or 0) > p["tope_dif"]):
            color = "rojo"
        elif a_kg > p["verde_kg"] or a_v > p["verde_valor"]:
            color = "amarillo"
        else:
            color = "verde"
    lectura = ""
    if imp and not kg_dtv:
        lectura = "faltan los DTV del mes: bajarlos desde la ficha («Bajar DTV»)"
    elif pct_kg is not None and pct_v is not None:
        if abs(pct_kg) <= p["verde_kg"] and abs(pct_v) > p["verde_valor"]:
            lectura = "kilos parejos: la diferencia es de precio"
        elif pct_kg > p["verde_kg"]:
            lectura = "entró más mercadería que la comprada en blanco"
    elif pct_v is not None and pct_v > p["verde_valor"]:
        lectura = "la mercadería del DTV vale más que lo liquidado (faltan kilos de las LP para saber si es precio o cantidad)"
    return {**out, "dif_valor": dif_v, "pct_valor": pct_v, "color": color, "lectura": lectura,
            "valor_dtv": round(ref / cob, 2) if comparable else round(ref, 2)}


def puesto(cuit: str, hoy: dt.date | None = None, meses: int = 12) -> dict:
    """Los dos semáforos de un puesto: mes por mes y acumulado de 12 meses."""
    from . import acred_ventas as av
    hoy = hoy or dt.date.today()
    p = parametros()
    info = pu.puestero(cuit)
    yo = pu._norm(info.get("razon_social") or "")
    dtvs = pu.dtv_lista(cuit)
    pr = pl.precios()
    pers = pn._pers(hoy, meses)
    if hoy.strftime("%Y-%m") not in pers:
        pers = pers + [hoy.strftime("%Y-%m")]
    por_mes = {per: compras_mes(cuit, per, yo, dtvs, pr, p) for per in pers}
    acum = {k: round(sum(por_mes[x]["total"][k] for x in pers[-12:]), 2)
            for k in ("kg_dtv", "ref", "kg_sin_precio", "lp", "kg_lp", "kg_aprox")}
    acum["con_avisos"] = any(por_mes[x]["total"]["con_avisos"] for x in pers[-12:])
    # el valor acumulado se compara solo con meses comparables (si no, un mes sin precios arrastra todo)
    comp = [por_mes[x]["total"] for x in pers[-12:] if por_mes[x]["total"]["pct_valor"] is not None]
    acum = {**acum, **_medidas(acum, p)}
    if comp:
        dv = round(sum(t["dif_valor"] for t in comp), 2)
        imp = sum(t["lp"] for t in comp)
        m = _medidas({"kg_dtv": acum["kg_dtv"], "kg_lp": acum["kg_lp"], "kg_sin_precio": 0.0, "ref": dv + imp, "lp": imp}, p)
        acum.update(dif_valor=dv, pct_valor=m["pct_valor"], color=m["color"], lectura=m["lectura"],
                    meses_comparables=len(comp))
    else:
        acum["meses_comparables"] = 0
    try:
        r = av.calcular(cuit)
        ventas = {"r12": r["r12"], "r24": r["r24"], "meses": {f["periodo"]: f for f in r["filas"]}}
    except Exception:       # noqa: BLE001
        ventas = {"r12": {"semaforo": "sin_dato", "excedente_neto": 0.0, "indice_neto": None}, "r24": None, "meses": {}}
    try:                       # lo último calculado, para el aviso en rojo del inicio y de la ficha (sin recalcular)
        os.makedirs(os.path.join(pu.BASE, "semaforos"), exist_ok=True)
        pu._guardar(os.path.join(pu.BASE, "semaforos", f"{cuit}.json"),
                    {"compras": acum["color"], "ventas": ventas["r12"].get("semaforo"), "fecha": dt.date.today().isoformat()})
    except OSError:
        pass
    return {"cuit": cuit, "razon_social": info.get("razon_social") or cuit, "meses": pers, "por_mes": por_mes,
            "acumulado": acum, "ventas": ventas, "parametros": p}


def todos(hoy: dt.date | None = None) -> list[dict]:
    """Una fila por puesto con los dos semáforos (12 meses), ordenada por el peor color."""
    out = []
    for c in sorted(pu.puesteros()):
        try:
            s = puesto(c, hoy)
        except Exception as e:      # noqa: BLE001
            out.append({"cuit": c, "razon_social": c, "error": str(e), "compras": "sin_dato", "ventas": "sin_dato",
                        "dif_kg": None, "dif_valor": None, "excedente": 0.0, "peor": 4})
            continue
        a, v = s["acumulado"], s["ventas"]["r12"]
        cv = v["semaforo"] if v["semaforo"] in ORDEN else "sin_dato"
        out.append({"cuit": c, "razon_social": s["razon_social"], "compras": a["color"], "ventas": cv,
                    "dif_kg": a["dif_kg"], "pct_kg": a["pct_kg"], "dif_valor": a["dif_valor"], "pct_valor": a["pct_valor"],
                    "excedente": v.get("excedente_neto") or 0.0, "indice": v.get("indice_neto"),
                    "peor": min(ORDEN[a["color"]], ORDEN[cv]), "lectura": a["lectura"]})
    out.sort(key=lambda x: (x["peor"], -(x["dif_valor"] or 0) - (x["excedente"] or 0)))
    return out


def en_rojo(cuit: str) -> list[str]:
    """Para el aviso del inicio y de la ficha del puesto: qué semáforo quedó en rojo la última vez que se calculó (al
    abrir el detalle, la vista de todos o el hilo de fondo del inicio). No recalcula: es instantáneo."""
    d = pu._leer(os.path.join(pu.BASE, "semaforos", f"{cuit}.json"), {})
    return [k for k in ("compras", "ventas") if d.get(k) == "rojo"]


_CORRIENDO = {"v": False}


def calcular_todos_fondo() -> None:
    """Hilo del inicio de Puesto: recalcula los semáforos guardados de más de un día."""
    if _CORRIENDO["v"]:
        return
    _CORRIENDO["v"] = True
    try:
        hoy = dt.date.today().isoformat()
        for c in sorted(pu.puesteros()):
            if pu._leer(os.path.join(pu.BASE, "semaforos", f"{c}.json"), {}).get("fecha") != hoy:
                try:
                    puesto(c)
                except Exception:       # noqa: BLE001
                    continue
    finally:
        _CORRIENDO["v"] = False
