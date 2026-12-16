"""Puesto · Excel de productores y cobertura de compras (Gaby, 15/12/2026). SOLO MIDE: no propone ni calcula facturas.

Por puestero y en total del estudio, últimos 12 meses:
1. Ranking de productores: quién le manda mercadería (DTV-e), cuánto (kg, DTV-e, meses), a cuántos puesteros del
   estudio, condición fiscal y si ya está documentado con líquido producto (desde qué mes). Arriba los no
   documentados con más kilos y más meses (los más expuestos ante ARCA).
2. Cobertura mensual: kg y DTV-e recibidos, parte cubierta con líquidos producto (kg y $), % de cobertura, productores
   documentados por primera vez ese mes y compras a otros puesteros del estudio.
3. Ventas mensuales: consumidor final / terceros que no son del estudio / clientes del estudio / otros puesteros, total
   contra acreditaciones.
4. Resumen: % de cobertura de compras y % de venta real (consumidor final, terceros y clientes del estudio que no son
   puesteros: Gaby 16/12/2026, hay verduleros clientes que son compradores grandes), por mes, con gráficos.

Datos: los que ya bajaron el Monitoreo y Puesto (DTV-e de SIGDTV, Libro IVA, Mis Comprobantes emitidos). El DTV-e no trae
el CUIT del productor: sale del líquido producto o de la factura que lo documenta. La condición fiscal se deduce de esos
comprobantes (LP A = inscripto; LP B = monotributo, exento o no inscripto; factura A o B recibida = responsable
inscripto; C = monotributista). Sin comprobantes queda «sin dato»: el sistema todavía no consulta la constancia de
terceros.
"""
from __future__ import annotations

import csv
import datetime as dt
import os
import re

from . import datos, puesto as pu, puesto_normalizacion as pn

ESTUDIO = "TODOS (estudio)"
NO_VALIDOS = ("anulado", "no admitido", "rechazado")
FACT_A_B = {1, 2, 3, 6, 7, 8, 51, 52, 53, 201, 202, 203, 206, 207, 208}
FACT_C = {11, 12, 13, 211, 212, 213}


def _num(t) -> float:
    s = str(t or "").strip().replace("$", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0.0


def _lps_emitidos(cuit: str, per: str) -> list[dict]:
    """LP de Mis Comprobantes emitidos (DATOS/<cuit>/<per>/emitidos.csv), por si el Libro IVA del mes no está."""
    ruta = os.path.join(datos.DATOS, cuit, per, "emitidos.csv")
    out = []
    try:
        with open(ruta, encoding="utf-8-sig", errors="replace") as fh:
            for r in csv.DictReader(fh, delimiter=";"):
                r = {(k or "").strip(): (v or "").strip() for k, v in r.items() if isinstance(v, str)}
                m = re.match(r"\s*(\d+)", r.get("Tipo de Comprobante") or r.get("Tipo") or "")
                if not m or int(m[1]) not in pu.TIPOS_LP:
                    continue
                out.append({"tipo": int(m[1]), "punto_venta": int(re.sub(r"\D", "", r.get("Punto de Venta") or "") or 0),
                            "numero": int(re.sub(r"\D", "", r.get("Número Desde") or "") or 0),
                            "cuit": re.sub(r"\D", "", r.get("Nro. Doc. Receptor") or ""),
                            "nombre": r.get("Denominación Receptor") or "", "total": _num(r.get("Imp. Total"))})
    except OSError:
        pass
    return out


def _lps(cuit: str, per: str, d: dict) -> list[dict]:
    """Líquidos producto del mes: Libro IVA (compras) + Mis Comprobantes emitidos, sin repetir."""
    out, vistos = [], set()
    fuentes = [c for c in d.get("comprobantes_compras") or [] if int(c.get("tipo") or 0) in pu.TIPOS_LP]
    for c in fuentes + _lps_emitidos(cuit, per):
        k = (int(c.get("tipo") or 0), int(c.get("punto_venta") or 0), int(c.get("numero") or 0))
        if k in vistos and k[2]:
            continue
        vistos.add(k)
        out.append({"tipo": k[0], "cuit": pn._doc(c), "nombre": c.get("nombre") or "", "total": pn._signo(c)})
    return out


def _condicion(tipos_lp: set, tipos_fact: set) -> str:
    if tipos_fact & FACT_A_B:
        return "Responsable inscripto"
    if tipos_fact & FACT_C:
        return "Monotributista"
    if 60 in tipos_lp:
        return "Inscripto (LP A)"
    if 61 in tipos_lp:
        return "Monotributo / exento / no inscripto (LP B)"
    return "sin dato"


def puestero(cuit: str, hasta: dt.date | None = None, meses: int = 12, clientes: set | None = None,
             puesteros: set | None = None) -> dict:
    hasta = hasta or dt.date.today()
    pers = pn._pers(hasta, meses)
    puesteros = puesteros if puesteros is not None else set(pu.puesteros())
    norma = pn.puestero(cuit, hasta, meses, clientes, puesteros)          # ventas, acreditaciones, compras a puesteros
    yo = pu._norm(norma["razon_social"])
    lps = {per: _lps(cuit, per, pu._libro(cuit, per) or {}) for per in pers}
    facturas = {}                                                           # cuit del emisor → tipos recibidos
    for per in pers:
        for c in (pu._libro(cuit, per) or {}).get("comprobantes_compras") or []:
            t = int(c.get("tipo") or 0)
            if t not in pu.TIPOS_LP and pn._doc(c):
                facturas.setdefault(pn._doc(c), set()).add(t)
    prods: dict = {}
    mes: dict = {per: {"kilos": 0.0, "dtv": 0, "kilos_lp": 0.0, "lp_pesos": round(sum(x["total"] for x in lps[per]), 2)}
                 for per in pers}
    for x in pu.dtv_lista(cuit):
        per = (x.get("carga") or x.get("emision") or "")[:7]
        if per not in mes or (x.get("estado") or "").lower() in NO_VALIDOS:
            continue
        nombre = pn._productor(x, yo)
        kg = float(x.get("kilos") or 0)
        lp = next((l for l in lps[per] if pn._parecido(nombre, l["nombre"])), None)
        p = prods.setdefault(pu._norm(nombre) or nombre, {"productor": nombre, "renspa": set(), "kilos": 0.0, "dtv": 0,
                                                          "meses": set(), "kilos_lp": 0.0})
        ren = ((x.get("procedencia") or {}).get("id") or "").strip()
        if ren:
            p["renspa"].add(ren)
        p["kilos"] += kg
        p["dtv"] += 1
        p["meses"].add(per)
        p["kilos_lp"] += kg if lp else 0.0
        mes[per]["kilos"] += kg
        mes[per]["dtv"] += 1
        mes[per]["kilos_lp"] += kg if lp else 0.0
    for p in prods.values():
        con = [(per, l) for per in pers for l in lps[per] if pn._parecido(p["productor"], l["nombre"])]
        p["desde"] = min((per for per, _ in con), default="")
        p["cuit"] = next((l["cuit"] for _, l in con if l["cuit"]), "")
        p["condicion"] = _condicion({l["tipo"] for _, l in con}, facturas.get(p["cuit"], set()) if p["cuit"] else set())
        p["documentado"] = bool(con)
    for per in pers:
        m, n = mes[per], norma["meses"][per]
        nuevos = sorted(p["productor"] for p in prods.values() if p["desde"] == per)
        m.update(kilos=round(m["kilos"], 2), kilos_lp=round(m["kilos_lp"], 2),
                 cobertura=round(m["kilos_lp"] / m["kilos"], 4) if m["kilos"] else None,
                 nuevos=nuevos, compras_puesteros=n["compras"]["puesteros"], ventas=n["ventas"], facturado=n["facturado"],
                 acreditaciones=n["acreditaciones"])
    return {"cuit": cuit, "razon_social": norma["razon_social"], "meses": mes, "productores": prods}


def _orden(p: dict):
    return (p["documentado"], -p["kilos"], -len(p["meses"]), p["productor"])


def informe(hasta: dt.date | None = None, meses: int = 12, puesteros: set | None = None, clientes: set | None = None) -> dict:
    """Todos los puesteros cargados en Puesto, cada uno y el total del estudio."""
    hasta = hasta or dt.date.today()
    puesteros = puesteros if puesteros is not None else set(pu.puesteros())
    clientes = clientes if clientes is not None else {c["cuit"] for c in datos.lista_clientes()}
    por = [puestero(c, hasta, meses, clientes, puesteros) for c in sorted(puesteros)]
    for r in por:
        for p in r["productores"].values():
            p["puesteros"] = set()
    total: dict = {}
    for r in por:
        nom = r["razon_social"] or r["cuit"]
        for k, p in r["productores"].items():
            t = total.setdefault(k, {"productor": p["productor"], "renspa": set(), "kilos": 0.0, "dtv": 0, "meses": set(),
                                     "kilos_lp": 0.0, "desde": "", "cuit": "", "condicion": "sin dato", "documentado": False,
                                     "puesteros": set()})
            t["renspa"] |= p["renspa"]
            t["meses"] |= p["meses"]
            t["puesteros"].add(nom)
            for a in ("kilos", "dtv", "kilos_lp"):
                t[a] += p[a]
            if p["desde"] and (not t["desde"] or p["desde"] < t["desde"]):
                t["desde"] = p["desde"]
            t["documentado"] = t["documentado"] or p["documentado"]
            t["cuit"] = t["cuit"] or p["cuit"]
            if t["condicion"] == "sin dato":
                t["condicion"] = p["condicion"]
    for r in por:                                    # a cuántos puesteros del estudio les manda (visto desde el total)
        for k, p in r["productores"].items():
            p["puesteros"] = total[k]["puesteros"]
            p["cuit"] = p["cuit"] or total[k]["cuit"]                      # el CUIT lo dio el LP de otro puestero
            if p["condicion"] == "sin dato":
                p["condicion"] = total[k]["condicion"]
    pers = pn._pers(hasta, meses)
    tot_mes = {}
    for per in pers:
        s = {"kilos": 0.0, "dtv": 0, "kilos_lp": 0.0, "lp_pesos": 0.0, "compras_puesteros": 0.0, "facturado": 0.0,
             "acreditaciones": 0.0, "ventas": {"cf": 0.0, "terceros": 0.0, "clientes": 0.0, "puesteros": 0.0}}
        for r in por:
            m = r["meses"][per]
            for a in ("kilos", "dtv", "kilos_lp", "lp_pesos", "compras_puesteros", "facturado", "acreditaciones"):
                s[a] += m[a] or 0
            for a in s["ventas"]:
                s["ventas"][a] += m["ventas"][a]
        s["cobertura"] = round(s["kilos_lp"] / s["kilos"], 4) if s["kilos"] else None
        s["nuevos"] = sorted(p["productor"] for p in total.values() if p["desde"] == per)
        tot_mes[per] = s
    return {"hasta": hasta.isoformat(), "meses": pers, "puesteros": por, "total": {"meses": tot_mes, "productores": total}}


def _pct_real(m: dict) -> float | None:
    f = m["facturado"]
    return round((m["ventas"]["cf"] + m["ventas"]["terceros"] + m["ventas"]["clientes"]) / f, 4) if f else None


def excel(r: dict) -> bytes:
    from io import BytesIO

    from openpyxl import Workbook
    from openpyxl.chart import LineChart, Reference
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    neg, fondo = Font(bold=True, name="Arial"), PatternFill("solid", fgColor="DBEAFE")
    rojo, verde = PatternFill("solid", fgColor="FEE2E2"), PatternFill("solid", fgColor="DCFCE7")
    base = Font(name="Arial")
    money, pct, kg = '#,##0.00;-#,##0.00;"-"', '0.0%;-0.0%;"-"', '#,##0;-#,##0;"-"'

    def encabezar(ws, fila, titulos):
        for i, t in enumerate(titulos, 1):
            c = ws.cell(fila, i, t)
            c.font, c.fill = neg, fondo
            c.alignment = Alignment(wrap_text=True, vertical="top")

    def anchos(ws, anchos_):
        for i, a in enumerate(anchos_, 1):
            ws.column_dimensions[get_column_letter(i)].width = a

    def formatos(ws, desde, fmts):
        for row in ws.iter_rows(min_row=desde):
            for c in row:
                c.font = base if not c.font.bold else c.font
                if c.column in fmts:
                    c.number_format = fmts[c.column]

    nombres = [(p["razon_social"] or p["cuit"], p) for p in r["puesteros"]]

    # 1. Ranking de productores
    ws = wb.active
    ws.title = "Ranking productores"
    ws["A1"] = f"Productores que mandan mercadería (DTV-e), 12 meses al {r['hasta']}. Arriba: sin documentar, más kilos y más meses."
    ws["A1"].font = neg
    tit = ["Puestero", "Productor", "CUIT", "RENSPA", "Condición fiscal", "Kg 12 meses", "DTV-e", "Meses con DTV-e",
           "Meses", "Puesteros del estudio a los que manda", "Cuáles", "¿Documentado con LP?", "Desde", "% kg con LP"]
    encabezar(ws, 2, tit)
    fila = 3

    def renglon(quien, p):
        nonlocal fila
        meses_ = sorted(p["meses"])
        ws.append([quien, p["productor"], p["cuit"] or "", ", ".join(sorted(p["renspa"])), p["condicion"], round(p["kilos"], 2),
                   p["dtv"], len(meses_), ", ".join(meses_), len(p["puesteros"]), ", ".join(sorted(p["puesteros"])),
                   "sí" if p["documentado"] else "no", p["desde"] or "", f"=IF(F{fila}=0,\"\",{round(p['kilos_lp'], 2)}/F{fila})"])
        ws.cell(fila, 12).fill = verde if p["documentado"] else rojo
        fila += 1

    for p in sorted(r["total"]["productores"].values(), key=_orden):
        renglon(ESTUDIO, p)
    for n, x in nombres:
        for p in sorted(x["productores"].values(), key=_orden):
            renglon(n, p)
    formatos(ws, 3, {6: kg, 14: pct})
    anchos(ws, [24, 32, 13, 20, 26, 12, 8, 9, 22, 11, 32, 11, 9, 10])
    ws.freeze_panes = "C3"
    ws.auto_filter.ref = f"A2:N{max(fila - 1, 2)}"

    # 2. Cobertura mensual
    ws = wb.create_sheet("Cobertura mensual")
    encabezar(ws, 1, ["Puestero", "Mes", "Kg recibidos (DTV-e)", "DTV-e", "Kg cubiertos con LP", "$ LP a productores",
                      "% cobertura", "Productores nuevos documentados", "Cuáles", "Compras a otros puesteros del estudio ($)"])
    fila = 2
    for quien, ms in [(ESTUDIO, r["total"]["meses"])] + [(n, x["meses"]) for n, x in nombres]:
        for per in r["meses"]:
            m = ms[per]
            ws.append([quien, per, m["kilos"], m["dtv"], m["kilos_lp"], m["lp_pesos"], f"=IF(C{fila}=0,\"\",E{fila}/C{fila})",
                       len(m["nuevos"]), ", ".join(m["nuevos"]), m["compras_puesteros"]])
            fila += 1
    formatos(ws, 2, {3: kg, 5: kg, 6: money, 7: pct, 10: money})
    anchos(ws, [24, 9, 12, 8, 12, 15, 10, 12, 40, 16])
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:J{max(fila - 1, 1)}"

    # 3. Ventas mensuales
    ws = wb.create_sheet("Ventas mensuales")
    encabezar(ws, 1, ["Puestero", "Mes", "A consumidor final", "A terceros identificados (no del estudio)",
                      "A clientes del estudio (no puesteros)", "A otros puesteros del estudio", "Total facturado",
                      "% venta real (CF + terceros + clientes del estudio no puesteros)", "Acreditaciones", "Facturado vs acreditaciones"])
    fila = 2
    for quien, ms in [(ESTUDIO, r["total"]["meses"])] + [(n, x["meses"]) for n, x in nombres]:
        for per in r["meses"]:
            v = ms[per]["ventas"]
            ac = ms[per]["acreditaciones"]
            ws.append([quien, per, v["cf"], v["terceros"], v["clientes"], v["puesteros"], f"=SUM(C{fila}:F{fila})",
                       f"=IF(G{fila}=0,\"\",(C{fila}+D{fila}+E{fila})/G{fila})", ac if ac else None,
                       f"=IF(N(I{fila})=0,\"\",(G{fila}-I{fila})/I{fila})"])
            fila += 1
    formatos(ws, 2, {3: money, 4: money, 5: money, 6: money, 7: money, 8: pct, 9: money, 10: pct})
    anchos(ws, [24, 9, 15, 17, 17, 16, 15, 11, 15, 13])
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:J{max(fila - 1, 1)}"

    # 4. Resumen con gráficos
    ws = wb.create_sheet("Resumen")
    cols = [ESTUDIO] + [n for n, _ in nombres]
    fuentes = [r["total"]["meses"]] + [x["meses"] for _, x in nombres]
    n = len(r["meses"])

    def tabla(fila0, titulo, valor):
        ws.cell(fila0, 1, titulo).font = neg
        encabezar(ws, fila0 + 1, ["Mes"] + cols)
        for i, per in enumerate(r["meses"]):
            ws.cell(fila0 + 2 + i, 1, per)
            for j, ms in enumerate(fuentes):
                c = ws.cell(fila0 + 2 + i, j + 2, valor(ms[per]))
                c.number_format = pct
        ch = LineChart()
        ch.title = titulo
        ch.y_axis.number_format = "0%"
        ch.y_axis.title = "%"
        ch.height, ch.width = 9, 22
        ch.add_data(Reference(ws, min_col=2, max_col=len(cols) + 1, min_row=fila0 + 1, max_row=fila0 + 1 + n), titles_from_data=True)
        ch.set_categories(Reference(ws, min_col=1, min_row=fila0 + 2, max_row=fila0 + 1 + n))
        ch.series[0].graphicalProperties.line.width = 40000
        ch.roundedCorners = False
        ch.x_axis.delete = False
        ch.y_axis.delete = False
        ch.legend.position = "b"
        ch.legend.overlay = False
        return ch

    c1 = tabla(1, "% de cobertura de compras (kg con LP / kg de DTV-e)", lambda m: m["cobertura"])
    f2 = n + 5
    c2 = tabla(f2, "% de venta real (CF, terceros y clientes del estudio que no son puesteros)", _pct_real)
    f3 = f2 + n + 4
    ws.add_chart(c1, f"A{f3}")
    ws.add_chart(c2, f"A{f3 + 20}")
    ws.column_dimensions["A"].width = 10
    for j in range(len(cols)):
        ws.column_dimensions[get_column_letter(j + 2)].width = 14
    nota = f3 + 40
    ws.cell(nota, 1, "Solo mide: no propone facturas. CUIT y condición fiscal salen de los LP y facturas del productor; "
                     "«sin dato» = todavía no documentado (falta consultar su constancia).").font = Font(name="Arial", italic=True)
    b = BytesIO()
    wb.save(b)
    return b.getvalue()
