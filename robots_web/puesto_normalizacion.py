"""Puesto · Normalización (Gaby, 15/12/2026). SOLO MIDE: no propone ni emite facturas entre puesteros.

Por puestero y en total, mes a mes (12 meses):
- Ventas: a consumidor final / a terceros identificados que no son clientes del estudio / a clientes del estudio que
  no son puesteros (verduleros con actividad parecida) / a otros puesteros (los cargados en Puesto). Total facturado
  contra acreditaciones: banda de ±10 % como tope (Gaby).
- Compras: mercadería según DTV (kilos, por productor) / líquidos producto emitidos (A = productor inscripto, B =
  monotributista, exento o no inscripto) / compras a otros puesteros / otras compras de mercadería.
- % de los kilos de los DTV que tienen su líquido producto o factura del productor (documentados).
- Productores por volumen (kilos), con estado «documentado» / «sin documentar».
- Total de todos los puesteros: los mismos porcentajes y la matriz de quién le factura a quién entre puesteros.
"""
from __future__ import annotations

import datetime as dt
import os

from . import datos, puesto as pu

BANDA_ACREDITACIONES = 0.10


def _pers(hasta: dt.date, meses: int) -> list[str]:
    a, m, out = hasta.year, hasta.month, []
    for _ in range(meses):
        m -= 1
        if m == 0:
            a, m = a - 1, 12
        out.append(f"{a}-{m:02d}")
    return sorted(out)


def _doc(c: dict) -> str:
    return "".join(ch for ch in str(c.get("cuit") or "") if ch.isdigit()).lstrip("0")


def _signo(c: dict) -> float:
    t = int(c.get("tipo") or 0)
    v = abs(float(c.get("total") or 0))
    return -v if t in pu.NOTAS_CREDITO else v


def _productor(d: dict, yo: str) -> str:
    """Quién es el dueño de la mercadería del DTV: el propietario si es otro (consignación); si no, el titular del origen."""
    prop = (d.get("propietario") or "").strip()
    if prop and pu._norm(prop) != yo:
        return prop
    pro = d.get("procedencia") or {}
    return (pro.get("titular") or pro.get("nombre") or "?").strip()


def _parecido(a: str, b: str) -> bool:
    a, b = pu._norm(a), pu._norm(b)
    if not a or not b:
        return False
    if a == b or a in b or b in a:
        return True
    pa, pb = set(a.split()), set(b.split())
    return len(pa & pb) >= 2


def puestero(cuit: str, hasta: dt.date | None = None, meses: int = 12, clientes: set | None = None,
             puesteros: set | None = None) -> dict:
    hasta = hasta or dt.date.today()
    pers = _pers(hasta, meses)
    clientes = clientes if clientes is not None else {c["cuit"] for c in datos.lista_clientes()}
    puesteros = puesteros if puesteros is not None else set(pu.puesteros())
    razon = pu.puestero(cuit).get("razon_social") or next((c.get("razon_social") for c in datos.lista_clientes()
                                                           if c["cuit"] == cuit), "")
    yo = pu._norm(razon)
    filas, productores, matriz = {}, {}, {}
    dtvs = pu.dtv_lista(cuit)
    acred = pu.acreditaciones(cuit)
    for per in pers:
        d = pu._libro(cuit, per) or {}
        v = {"cf": 0.0, "terceros": 0.0, "clientes": 0.0, "puesteros": 0.0}
        for c in pu.ventas_puesto(cuit, d):
            if int(c.get("tipo") or 0) in pu.TIPOS_LP:
                continue
            doc = _doc(c)
            imp = _signo(c)
            if pu.tipo_cliente(c) == "cf" or not doc:
                v["cf"] += imp
            elif doc in puesteros and doc != cuit:
                v["puesteros"] += imp
                matriz[doc] = matriz.get(doc, 0.0) + imp
            elif doc in clientes:
                v["clientes"] += imp
            else:
                v["terceros"] += imp
        fact = sum(v.values())
        ac = round(sum(float(a.get("importe") or 0) for a in acred if (a.get("fecha") or "")[:7] == per), 2)
        k = {"lp_a": 0.0, "lp_b": 0.0, "puesteros": 0.0, "otras": 0.0}
        docs_mes = []                                    # contrapartes que documentan mercadería este mes
        for c in d.get("comprobantes_compras") or []:
            t, imp, doc = int(c.get("tipo") or 0), _signo(c), _doc(c)
            if t in pu.TIPOS_LP:
                k["lp_a" if t == 60 else "lp_b"] += imp
                docs_mes.append(c.get("nombre") or "")
            elif doc in puesteros and doc != cuit:
                k["puesteros"] += imp
                docs_mes.append(c.get("nombre") or "")
            else:
                neto, iva = float(c.get("neto") or 0), float(c.get("iva") or 0)
                if neto and abs(iva / neto - 0.105) < 0.01:       # mercadería (fruta y verdura al 10,5 %)
                    k["otras"] += imp
                    docs_mes.append(c.get("nombre") or "")
        kilos = kilos_doc = 0.0
        for x in dtvs:
            if (x.get("carga") or x.get("emision") or "")[:7] != per:
                continue
            if (x.get("estado") or "").lower() in ("anulado", "no admitido", "rechazado"):
                continue
            kg = float(x.get("kilos") or 0)
            prod = _productor(x, yo)
            documentado = any(_parecido(prod, n) for n in docs_mes)
            kilos += kg
            kilos_doc += kg if documentado else 0
            p = productores.setdefault(prod, {"kilos": 0.0, "dtv": 0, "kilos_documentados": 0.0})
            p["kilos"] += kg
            p["dtv"] += 1
            p["kilos_documentados"] += kg if documentado else 0
        filas[per] = {
            "ventas": {a: round(b, 2) for a, b in v.items()}, "facturado": round(fact, 2), "acreditaciones": ac,
            "acred_dif": round((fact - ac) / ac, 4) if ac else None,
            "acred_fuera": bool(ac) and abs(fact - ac) / ac > BANDA_ACREDITACIONES,
            "ventas_pct": {a: round(b / fact, 4) if fact else 0.0 for a, b in v.items()},
            "compras": {a: round(b, 2) for a, b in k.items()}, "compras_total": round(sum(k.values()), 2),
            "dtv_kilos": round(kilos, 2), "dtv_kilos_documentados": round(kilos_doc, 2),
            "dtv_pct_documentado": round(kilos_doc / kilos, 4) if kilos else None,
            "hay_libro": bool(d)}
    prods = sorted(({"productor": n, "kilos": round(p["kilos"], 2), "dtv": p["dtv"],
                     "pct_documentado": round(p["kilos_documentados"] / p["kilos"], 4) if p["kilos"] else 0.0,
                     "estado": "documentado" if p["kilos"] and p["kilos_documentados"] >= 0.9 * p["kilos"] else "sin documentar"}
                    for n, p in productores.items()), key=lambda x: -x["kilos"])
    return {"cuit": cuit, "razon_social": razon, "meses": filas, "productores": prods,
            "matriz": {a: round(b, 2) for a, b in sorted(matriz.items(), key=lambda x: -x[1])}}


def total(hasta: dt.date | None = None, meses: int = 12) -> dict:
    """Todos los puesteros: sumas por mes y la matriz vendedor → comprador entre puesteros."""
    hasta = hasta or dt.date.today()
    clientes = {c["cuit"] for c in datos.lista_clientes()}
    ps = set(pu.puesteros())
    nombres = {c["cuit"]: c.get("razon_social") or c["cuit"] for c in datos.lista_clientes()}
    por, matriz = [], {}
    for c in sorted(ps):
        r = puestero(c, hasta, meses, clientes, ps)
        nombres.setdefault(c, r["razon_social"] or c)
        por.append(r)
        for comprador, imp in r["matriz"].items():
            matriz.setdefault(c, {})[comprador] = imp
    filas = {}
    for per in _pers(hasta, meses):
        s = {"ventas": {"cf": 0.0, "terceros": 0.0, "clientes": 0.0, "puesteros": 0.0}, "facturado": 0.0, "acreditaciones": 0.0,
             "compras": {"lp_a": 0.0, "lp_b": 0.0, "puesteros": 0.0, "otras": 0.0}, "dtv_kilos": 0.0, "dtv_kilos_documentados": 0.0}
        for r in por:
            m = r["meses"].get(per) or {}
            for a in s["ventas"]:
                s["ventas"][a] += (m.get("ventas") or {}).get(a, 0.0)
            for a in s["compras"]:
                s["compras"][a] += (m.get("compras") or {}).get(a, 0.0)
            for a in ("facturado", "acreditaciones", "dtv_kilos", "dtv_kilos_documentados"):
                s[a] += m.get(a) or 0.0
        f = s["facturado"]
        s["ventas_pct"] = {a: round(b / f, 4) if f else 0.0 for a, b in s["ventas"].items()}
        s["dtv_pct_documentado"] = round(s["dtv_kilos_documentados"] / s["dtv_kilos"], 4) if s["dtv_kilos"] else None
        filas[per] = s
    return {"meses": filas, "puesteros": por, "matriz": matriz, "nombres": nombres}


def excel(r: dict, cuit: str | None = None) -> bytes:
    """Gaby 15/12/2026: bajar a Excel la normalización (ventas entre clientes puesteros, mes a mes, productores)."""
    from io import BytesIO

    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    neg, fondo = Font(bold=True, name="Arial"), PatternFill("solid", fgColor="DBEAFE")
    money, pct = '#,##0.00;-#,##0.00;"-"', '0.0%;-0.0%;"-"'

    def hoja(ws, titulos, filas, formatos=None):
        ws.append(titulos)
        for c in ws[1]:
            c.font, c.fill = neg, fondo
        for f in filas:
            ws.append(f)
        for i, fmt in (formatos or {}).items():
            for row in ws.iter_rows(min_row=2, min_col=i, max_col=i):
                for c in row:
                    c.number_format = fmt
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = max(12, min(45, max(len(str(c.value or "")) for c in col) + 2))
        ws.freeze_panes = "B2"

    ws = wb.active
    ws.title = "Ventas por mes"
    hoja(ws, ["Mes", "Consumidor final", "Terceros identificados", "Clientes del estudio (no puesteros)", "Otros puesteros",
              "Total facturado", "% CF", "% otros puesteros"] + (["Acreditaciones", "Dif. vs acreditaciones"] if cuit else []),
         [[k, m["ventas"]["cf"], m["ventas"]["terceros"], m["ventas"]["clientes"], m["ventas"]["puesteros"], m["facturado"],
           m["ventas_pct"]["cf"], m["ventas_pct"]["puesteros"]] + ([m["acreditaciones"], m.get("acred_dif")] if cuit else [])
          for k, m in r["meses"].items()],
         {2: money, 3: money, 4: money, 5: money, 6: money, 7: pct, 8: pct, 9: money, 10: pct})
    ws = wb.create_sheet("Compras por mes")
    hoja(ws, ["Mes", "Kilos DTV", "Kilos con LP o factura", "% documentado", "LP a inscriptos (A)", "LP a no inscriptos (B)",
              "Compras a otros puesteros", "Otras compras de mercadería"],
         [[k, m["dtv_kilos"], m["dtv_kilos_documentados"], m.get("dtv_pct_documentado"), m["compras"]["lp_a"], m["compras"]["lp_b"],
           m["compras"]["puesteros"], m["compras"]["otras"]] for k, m in r["meses"].items()],
         {2: "#,##0", 3: "#,##0", 4: pct, 5: money, 6: money, 7: money, 8: money})
    if cuit:
        ws = wb.create_sheet("Productores")
        hoja(ws, ["Productor / propietario", "Kilos", "DTV", "% documentado", "Estado"],
             [[p["productor"], p["kilos"], p["dtv"], p["pct_documentado"], p["estado"]] for p in r["productores"]], {2: "#,##0", 4: pct})
        ws = wb.create_sheet("Ventas a otros puesteros")
        nombres = r.get("nombres") or {}
        hoja(ws, ["Le factura a (puestero)", "CUIT", "Importe 12 meses"],
             [[nombres.get(c, c), c, v] for c, v in r["matriz"].items()], {3: money})
    else:
        ws = wb.create_sheet("Ventas entre puesteros")
        nombres = r.get("nombres") or {}
        comps = sorted({c for cs in r["matriz"].values() for c in cs})
        hoja(ws, ["Vende ↓ / Compra →"] + [nombres.get(c, c) for c in comps],
             [[nombres.get(v, v)] + [cs.get(c) for c in comps] for v, cs in r["matriz"].items()],
             {i + 2: money for i in range(len(comps))})
        ws = wb.create_sheet("Por puestero")
        filas = []
        for p in r["puesteros"]:
            f = sum(m["facturado"] for m in p["meses"].values())
            kg = sum(m["dtv_kilos"] for m in p["meses"].values())
            kd = sum(m["dtv_kilos_documentados"] for m in p["meses"].values())
            cf = sum(m["ventas"]["cf"] for m in p["meses"].values())
            pu_ = sum(m["ventas"]["puesteros"] for m in p["meses"].values())
            filas.append([p["razon_social"] or p["cuit"], p["cuit"], f, cf / f if f else None, pu_ / f if f else None, kg,
                          kd / kg if kg else None])
        hoja(ws, ["Puestero", "CUIT", "Facturado 12 meses", "% CF", "% a otros puesteros", "Kilos DTV", "% kilos documentados"],
             filas, {3: money, 4: pct, 5: pct, 6: "#,##0", 7: pct})
    b = BytesIO()
    wb.save(b)
    return b.getvalue()
