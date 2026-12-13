"""Puesto · facturación nocturna a consumidor final (Gaby, 12/12/2026: "un aleatorio de facturación nocturna de no
inscriptos todos los días, que es algo que ya hablamos").

Cada noche, por puestero que la tenga prendida en su ficha:
  1. Meta del día = lo que dice el plan del mes para ese día (consumidor final del mismo mes del año anterior,
     repartido por el peso del día de la semana), "a ojo", MÁS el ajuste por acreditaciones: si las acreditaciones
     cargadas del mes (llegan tarde y no todas: son un piso) superan lo facturado, la diferencia se reparte en los días
     que quedan del mes (Gaby: "facturás primero a ojo y vas ajustando hacia adelante").
  2. Se resta lo que ya se facturó ese día a consumidor final desde el facturador (sin contar la nocturna).
  3. Lo que falta se reparte en facturas a consumidor final con importes al azar sacados de las facturas reales a
     consumidor final del puestero (los últimos 12 meses), movidos ±10 % y redondeados a $100, sin pasar el tope por
     factura si se cargó uno. La última se ajusta para no pasarse de la meta.
  4. Arma un lote del facturador. Según la ficha: "para confirmar" (el facturista lo revisa y lo confirma, como
     cualquier lote) o "automática" (se confirma sola y la emite el robot).
El azar se siembra con CUIT y fecha: si se vuelve a simular el mismo día, da lo mismo. Un día ya hecho no se repite.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import random

from . import puesto as pu

HORA = 22                     # desde las 22 h (el cron del facturador corre cada 30 minutos)
MODOS = {"no": "apagada", "borrador": "arma el lote para confirmar", "automatica": "se emite sola"}
CONCEPTO = "Venta de frutas y verduras"
PLURAL = {"cajón": "cajones", "unidad": "unidades", "kg": "kg"}


def _carpeta(cuit: str) -> str:
    return os.path.join(pu.BASE, "nocturna", cuit)


def montos_historicos(cuit: str, hasta: dt.date | None = None) -> list[float]:
    comps, _ = pu.comprobantes(cuit, hasta)
    return sorted(c["total"] for c in comps if c["clase"] == "cf" and c["total"] > 0)


def facturado_hoy(cuit: str, fecha: dt.date) -> float:
    """Consumidor final de ese día que ya está en lotes del facturador (no anulados), sin contar la nocturna."""
    from . import facturador as fz
    t = 0.0
    for lo in fz.lotes(cuit):
        if lo.get("estado") == "anulado" or lo.get("nocturna"):
            continue
        for it in lo.get("items") or []:
            if it.get("incluir", True) and it.get("fecha_serv") == fecha.isoformat() and it.get("cond_iva") == "Consumidor Final":
                t += float(it.get("importe") or 0)
    return round(t, 2)


def generar(cuit: str, fecha: dt.date, historicos: list[float] | None = None, meta: float | None = None,
            ya: float | None = None, tope: float | None = None) -> dict:
    """Los importes de la noche. No arma nada: solo calcula (sirve para simular)."""
    if meta is None:
        plan = pu.plan_mes(cuit, fecha.year, fecha.month, fecha)
        if plan.get("meta") is None:
            return {"fecha": fecha.isoformat(), "meta": None, "importes": [], "motivo": plan.get("motivo", "sin plan")}
        meta = next((d["importe"] for d in plan["dias"] if d["fecha"] == fecha), 0.0)
        aj = pu.ajuste_acreditaciones(cuit, fecha, plan["pesos_dow"])
        meta = round(meta + aj["ajuste"], 2)
    else:
        aj = {"ajuste": 0.0}
    p = pu.puestero(cuit)
    por_unidad_ok = historicos is None          # si se pasan importes de modelo (pruebas), no se arma por unidades
    if historicos is None and p.get("cf_min") and p.get("cf_max"):
        # rango fijado en la ficha (cuando las facturas reales a CF no sirven de modelo): 20 importes repartidos
        lo_, hi_ = float(p["cf_min"]), float(p["cf_max"])
        historicos = [lo_ + (hi_ - lo_) * i / 19 for i in range(20)]
    hist = historicos if historicos is not None else montos_historicos(cuit, fecha)
    ya = facturado_hoy(cuit, fecha) if ya is None else ya
    falta = round(meta - ya, 2)
    base = {"fecha": fecha.isoformat(), "meta": round(meta, 2), "ya_facturado": ya, "falta": max(falta, 0.0), "importes": [],
            "acreditaciones": aj}
    if falta <= 0:
        return {**base, "motivo": "la meta del día ya está cubierta"}
    semilla = int(hashlib.sha256(f"{cuit}{fecha.isoformat()}".encode()).hexdigest()[:12], 16)
    rnd = random.Random(semilla)
    if por_unidad_ok:
        por_unidad = por_unidades(cuit, fecha, falta, rnd, tope=tope)
        if por_unidad:
            return {**base, **por_unidad}
    if not hist:
        return {**base, "motivo": "no hay facturas reales a consumidor final para tomar de modelo (falta el Libro IVA)"}
    minimo = max(100.0, round(min(hist) / 100) * 100)
    importes, resto = [], falta
    limite = max(10, int(3 * falta / (sum(hist) / len(hist))) + 5)
    while resto >= minimo and len(importes) < limite:
        v = rnd.choice(hist) * rnd.uniform(0.9, 1.1)
        if tope:
            v = min(v, tope)
        v = max(minimo, round(v / 100) * 100)
        if v > resto:
            v = round(resto / 100) * 100 if resto >= minimo else 0
            if not v:
                break
        importes.append(float(v))
        resto = round(resto - v, 2)
    return {**base, "importes": importes, "total": round(sum(importes), 2)}


def por_unidades(cuit: str, fecha: dt.date, falta: float, rnd: random.Random, tope: float | None = None) -> dict | None:
    """Gaby, 13/12/2026: "no son verdulerías de barrio, venden por bolsa, cajón o la unidad mayorista". Cada factura
    = un producto de los que ENTRARON (sorteado según cuánto entró) × unidades enteras × precio por unidad (ficha o
    último aviso del proveedor). Piso: una unidad. Rango de la ficha (cf_min/cf_max) y tope por factura: se respetan
    ajustando la cantidad de unidades. Devuelve None si no hay productos con precio (se usa el método por importes)."""
    pesos = pu.productos_comprados(cuit, fecha)
    precios = pu.precios_unidad(cuit, fecha)
    unidades = {p["producto"]: p.get("unidad") or "unidad" for p in pu.productos(cuit)}
    pesos = {k: w for k, w in pesos.items() if k in precios}
    if not pesos:
        return None
    p = pu.puestero(cuit)
    lo_ = float(p.get("cf_min") or 0)
    hi_ = min(x for x in (float(p.get("cf_max") or 0) or float("inf"), float(tope or 0) or float("inf")))
    nombres, w = list(pesos), list(pesos.values())
    importes, conceptos, resto = [], [], falta
    piso = min(precios[k][0] for k in nombres)
    for _ in range(3000):
        if resto < piso:
            break
        k = rnd.choices(nombres, weights=w)[0]
        pr = precios[k][0]
        if pr > resto:
            continue
        n_min = max(1, int(-(-lo_ // pr)) if lo_ else 1)
        n_max = int(min(hi_, resto) // pr) if hi_ != float("inf") else int(resto // pr)
        n_max = min(n_max, n_min + 9)
        if n_max < n_min:
            if pr <= resto and n_max >= 1:
                n_min = n_max
            else:
                continue
        n = rnd.randint(n_min, n_max)
        importes.append(round(n * pr, 2))
        u = unidades.get(k, "unidad")
        conceptos.append(f"{k} × {n} {PLURAL.get(u, u + 's') if n > 1 else u}")
        resto = round(resto - n * pr, 2)
    if not importes:
        return None
    return {"importes": importes, "conceptos": conceptos, "total": round(sum(importes), 2), "por_unidad": True,
            "precios": {k: precios[k] for k in nombres}}


def conceptos_de(cuit: str, fecha: dt.date, n: int, generico: str = CONCEPTO) -> list[str]:
    """Un concepto por factura con los productos que ENTRARON en los últimos 15 días (avisos de LP o DTV), sorteados
    según cuánto entró de cada uno: se vende lo que se compra. Sin compras conocidas, el concepto genérico."""
    pesos = pu.productos_comprados(cuit, fecha)
    if not pesos:
        return [generico] * n
    rnd = random.Random(int(hashlib.sha256(f"c{cuit}{fecha.isoformat()}".encode()).hexdigest()[:12], 16))
    nombres, w = list(pesos), list(pesos.values())
    return [rnd.choices(nombres, weights=w)[0] for _ in range(n)]


def ciclo(ahora: dt.datetime | None = None) -> list[str]:
    """Lo llama el ciclo del facturador. Una vez por día y por puestero, desde las 22 h."""
    from . import facturador as fz
    ahora = ahora or dt.datetime.now()
    if ahora.hour < HORA:
        return []
    hoy, reg = ahora.date(), []
    for cuit in pu.puesteros():
        p = pu.puestero(cuit)
        modo = p.get("nocturna") or "no"
        if modo not in ("borrador", "automatica"):
            continue
        marca = os.path.join(_carpeta(cuit), f"{hoy.isoformat()}.json")
        if os.path.exists(marca):
            continue
        res = {"fecha": hoy.isoformat(), "modo": modo}
        try:
            c = fz.config(cuit)
            if not c.get("pv"):
                raise fz.ErrorFacturador("el puestero no tiene punto de venta configurado en el facturador")
            g = generar(cuit, hoy, tope=p.get("nocturna_tope"))
            res.update(g)
            if g["importes"]:
                iva = p.get("nocturna_iva") or "10.5"
                conceptos = g.get("conceptos") or conceptos_de(cuit, hoy, len(g["importes"]), p.get("nocturna_concepto") or CONCEPTO)
                filas = [{"receptor": "", "doc_nro": "", "cond_iva": "Consumidor Final", "importe": v,
                          "concepto": con, "iva": iva, "tipo_concepto": 1,
                          "fecha_serv": hoy.isoformat()} for v, con in zip(g["importes"], conceptos)]
                res["productos"] = sorted(set(conceptos))
                lo = fz.facturas_sueltas(cuit, filas, "facturación nocturna")
                lo["nocturna"] = True
                fz.guardar_lote(lo)
                res["lote"] = lo["id"]
                if modo == "automatica":
                    fz.confirmar(lo["id"], "sistema (facturación nocturna)")
                    res["confirmado"] = True
                reg.append(f"{cuit}: nocturna {len(g['importes'])} facturas por {g['total']:.2f}")
        except Exception as e:                     # un puestero que falla no frena a los demás; queda anotado
            res["error"] = f"{type(e).__name__}: {e}"
            reg.append(f"{cuit}: nocturna con error: {e}")
        os.makedirs(_carpeta(cuit), exist_ok=True)
        with open(marca, "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
    return reg


def historial(cuit: str, n: int = 31) -> list[dict]:
    import glob
    out = []
    for r in sorted(glob.glob(os.path.join(_carpeta(cuit), "????-??-??.json")), reverse=True)[:n]:
        try:
            with open(r, encoding="utf-8") as fh:
                out.append(json.load(fh))
        except (OSError, ValueError):
            continue
    return out
