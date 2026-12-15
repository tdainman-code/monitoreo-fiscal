"""Ranking de saldos a favor de Ingresos Brutos (pendientes del 10/12/2026, punto 2; armado el 13/12/2026).

Sale de lo que el robot ya baja:
  · Convenio Multilateral: DATOS/<cuit>/sifere/<AAAA-MM>.json (36 meses con la corrida especial), liquidación mensual por
    jurisdicción: impuesto determinado, saldo a favor anterior, retenciones, recaudaciones bancarias (SIRCREB),
    percepciones (y aduaneras) y el "Subtotal a favor del contribuyente".
  · ARBA local: DATOS/<cuit>/arba/<AAAA-MM>.json ("saldo_favor").
Por cliente y jurisdicción: saldo a favor del último mes, desde cuándo lo arrastra, cómo cambió en 12 meses, cuántos
meses de impuesto cubre, y QUÉ lo genera (retenciones, SIRCREB o percepciones contra el impuesto determinado), para
saber qué pedir: reducción de alícuota, exclusión de SIRCREB, certificado de no retención o devolución.
"""
from __future__ import annotations

import glob
import json
import os

from . import datos

MESES_ESTRUCTURAL = 6          # meses seguidos con deducciones > impuesto para hablar de saldo estructural


def _leer(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _n(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def serie_convenio(cuit: str) -> dict[str, list[dict]]:
    """{jurisdicción: [{periodo, determinado, retenciones, sircreb, percepciones, favor}, ...]} del más viejo al último."""
    out: dict[str, list[dict]] = {}
    for r in sorted(glob.glob(os.path.join(datos.DATOS, cuit, "sifere", "[0-9][0-9][0-9][0-9]-[0-9][0-9].json"))):
        d = _leer(r) or {}
        per = os.path.basename(r)[:7]
        for j, v in (d.get("jurisdicciones") or {}).items():
            liq = (v or {}).get("liquidacion") or {}
            if liq.get("favor_contribuyente") is None and liq.get("determinado") is None:
                continue
            out.setdefault(j, []).append({
                "periodo": per, "determinado": _n(liq.get("determinado")), "retenciones": _n(liq.get("retenciones")),
                "sircreb": _n(liq.get("recaudaciones_bancarias")),
                "percepciones": _n(liq.get("percepciones")) + _n(liq.get("percepciones_aduaneras")),
                "favor": _n(liq.get("favor_contribuyente")), "a_pagar": _n(liq.get("monto_a_ingresar"))})
    return out


def serie_arba(cuit: str) -> list[dict]:
    out = []
    for r in sorted(glob.glob(os.path.join(datos.DATOS, cuit, "arba", "[0-9][0-9][0-9][0-9]-[0-9][0-9].json"))):
        d = _leer(r) or {}
        if d.get("saldo_favor") is not None:
            out.append({"periodo": os.path.basename(r)[:7], "favor": _n(d.get("saldo_favor")),
                        "determinado": _n(d.get("impuesto_determinado") or d.get("determinado")),
                        "retenciones": _n(d.get("retenciones")), "sircreb": _n(d.get("recaudaciones_bancarias")),
                        "percepciones": _n(d.get("percepciones"))})
    return out


def analizar(serie: list[dict]) -> dict | None:
    """Saldo del último mes, antigüedad, variación y causa."""
    if not serie:
        return None
    ult = serie[-1]
    if ult["favor"] <= 0:
        return None
    desde = ult["periodo"]
    for x in reversed(serie):
        if x["favor"] > 0:
            desde = x["periodo"]
        else:
            break
    antes = [x["favor"] for x in serie if x["periodo"] <= _menos(ult["periodo"], 12)]
    hace12 = antes[-1] if antes else None
    ult6 = serie[-6:]
    det = sum(x["determinado"] for x in ult6) / len(ult6)
    ded = {k: sum(x[k] for x in ult6) / len(ult6) for k in ("retenciones", "sircreb", "percepciones")}
    tot_ded = sum(ded.values())
    seguidos = 0
    for x in reversed(serie):
        if x["retenciones"] + x["sircreb"] + x["percepciones"] > x["determinado"]:
            seguidos += 1
        else:
            break
    causa = max(ded, key=ded.get) if tot_ded else ""
    nombre = {"retenciones": "retenciones", "sircreb": "recaudaciones bancarias (SIRCREB)", "percepciones": "percepciones"}
    pedido = {"sircreb": "pedir la exclusión o reducción de SIRCREB",
              "retenciones": "pedir certificado de no retención o reducción de alícuota de retención",
              "percepciones": "pedir certificado de no percepción / exclusión del padrón de percepciones"}
    estructural = seguidos >= MESES_ESTRUCTURAL
    return {"saldo": round(ult["favor"], 2), "periodo": ult["periodo"], "desde": desde,
            "meses": sum(1 for x in serie if x["periodo"] >= desde),
            "hace12": round(hace12, 2) if hace12 is not None else None,
            "variacion": round(ult["favor"] - hace12, 2) if hace12 is not None else None,
            "determinado_prom": round(det, 2), "deducciones_prom": round(tot_ded, 2),
            "cubre_meses": round(ult["favor"] / det, 1) if det > 0 else None,
            "causa": nombre.get(causa, ""), "causa_clave": causa, "estructural": estructural, "meses_exceso": seguidos,
            "sugerencia": (pedido.get(causa, "") if estructural else
                           "saldo que se va consumiendo: seguirlo" if det > tot_ded else "")}


def _menos(per: str, meses: int) -> str:
    a, m = int(per[:4]), int(per[5:])
    t = a * 12 + (m - 1) - meses
    return f"{t // 12}-{t % 12 + 1:02d}"


def ranking(clientes: list[dict]) -> list[dict]:
    filas = []
    for c in clientes:
        cuit = c["cuit"]
        for j, serie in serie_convenio(cuit).items():
            a = analizar(serie)
            if a:
                filas.append({"cuit": cuit, "nombre": c.get("razon_social") or cuit, "encargado": c.get("encargado") or "",
                              "jurisdiccion": datos.JUR_CM.get(j, j), "codigo": j, "fuente": "Convenio", **a})
        a = analizar(serie_arba(cuit))
        if a:
            filas.append({"cuit": cuit, "nombre": c.get("razon_social") or cuit, "encargado": c.get("encargado") or "",
                          "jurisdiccion": "Buenos Aires (local)", "fuente": "ARBA", **a})
    for f in filas:                                    # Gaby 15/12/2026 (Gamparts): el que vale es el del organismo
        f.update(organismo(f["cuit"], "902" if f["fuente"] == "ARBA" else f.get("codigo") or "", f["saldo"]))
    return sorted(filas, key=lambda f: -f["saldo"])


def organismo(cuit: str, jur: str, saldo_ddjj: float) -> dict:
    """Saldo según el organismo (ARBA cuenta corriente / AGIP CCT) para comparar con el de la DDJJ."""
    from . import saldo_iibb_org as so
    if jur not in so.ORGANISMOS:
        return {"org_estado": "sin_portal", "org_saldo": None}
    o = so._organismo(cuit, jur)
    if not o:
        return {"org_estado": "no_anda" if so._error(cuit, jur) else "sin_clave", "org_saldo": None}
    tol = max(so.TOLERANCIA_PESOS, so.TOLERANCIA_PCT * max(abs(saldo_ddjj), abs(o["saldo"])))
    return {"org_estado": "coincide" if abs(saldo_ddjj - o["saldo"]) <= tol else "no_coincide", "org_saldo": o["saldo"],
            "org_juicios": o.get("juicios")}


def por_cliente(filas: list[dict]) -> list[dict]:
    """Gaby 14/12/2026: el mismo ranking acumulado por cliente (todas sus jurisdicciones juntas, de mayor a menor), para
    no tener que buscar si el que tiene mucho saldo en una jurisdicción también tiene en otras."""
    g: dict = {}
    for f in filas:
        c = g.setdefault(f["cuit"], {"cuit": f["cuit"], "nombre": f["nombre"], "encargado": f["encargado"], "saldo": 0.0,
                                     "jurisdicciones": [], "estructurales": 0})
        c["saldo"] = round(c["saldo"] + f["saldo"], 2)
        c["jurisdicciones"].append(f)
        c["estructurales"] += 1 if f.get("estructural") else 0
        c["no_coinciden"] = c.get("no_coinciden", 0) + (1 if f.get("org_estado") == "no_coincide" else 0)
    for c in g.values():
        c["jurisdicciones"].sort(key=lambda f: -f["saldo"])
    return sorted(g.values(), key=lambda c: -c["saldo"])
