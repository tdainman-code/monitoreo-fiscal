"""Facturación entre clientes del estudio (solo administradores). Gaby, 26/11/2026.

De Mis Comprobantes EMITIDOS de cada cliente se toman las facturas a otros clientes nuestros. Hay una comisión por
gestión de negocios que paga EL QUE COMPRA, sobre el TOTAL FACTURADO FINAL (con IVA). Los pares que ya se conocían de
antes se marcan y quedan afuera. Excel con una solapa por cliente comprador. Más adelante, el resultado va a la app de
cuentas corrientes como débito interno (no se factura: es reposición de gastos de infraestructura y relaciones públicas).

Marcas y porcentajes: ROBOTS_WEB_DATOS/intercliente.json
  {"porcentajes": {"vendedor>comprador": 7.5, ...}, "consultar": {"vendedor>comprador": "nota", ...},
   "conocidos": ["vendedor>comprador", ...], "propios": [cuit, ...], "grupos": [[cuit, cuit], ...]}
  05/12/2026 (Gaby): el porcentaje NO es uno solo: va por renglón (cliente / negocio) y se guarda; un renglón sin
  porcentaje queda "sin porcentaje" (no se inventa comisión) y los dudosos se marcan "a consultar" con una nota.
  Los pares que ya se conocían salen del listado (quedan abajo, plegados, para destildarlos si hace falta).
  "porcentaje" (el general de antes) ya no se usa para calcular: solo se muestra como referencia.
  06/12/2026 (Gaby): la comisión se negocia POR PAR (quién le compra a quién): un mismo comprador puede tener una
  comisión distinta con cada vendedor. Por eso NO hay porcentaje por comprador ni se sugiere el de otro par: lo cargado
  se recuerda por par (no por período) y solo se sugiere el del mismo par en sentido contrario.
Exclusiones (Gaby 26/11/2026):
  - "propios": somos nosotros (BH, Tallpir, Arturo, Mancovsky, Dainman) que le facturamos al cliente -> nunca van.
  - "grupos": clientes del mismo dueño (Nabajuma y Dinafer) -> lo que se facturan entre ellos nunca va.
  Todo por CUIT (PROPIOS_CUITS fijos + los que se agregan en pantalla), nunca por nombre.
"""
from __future__ import annotations

import glob
import io
import json
import os
import re

from . import datos

# Solo por CUIT, nunca por nombre (Gaby 26/11/2026: "si algún nombre contiene BH lo eliminarías igual; por CUIT es
# imposible eliminar lo que no corresponde"). Estos van SIEMPRE (no se pueden sacar en pantalla); otros se agregan allá.
PROPIOS_CUITS = ["20205744283",   # Gabriel Mancovsky
                 "20388931311",   # Dainman Tomás
                 "30699625856",   # Tallpir
                 "30717468631",   # BH Soluciones Empresariales SRL
                 "20144460570"]   # Arturo Giuffre
GRUPOS_CUITS = [["30643914278", "30712227571"],   # Dinafer S.R.L. + Nabajuma SA (mismo dueño)
                ["30718986377", "30715443984"],   # Catedelpisco SRL + Uma Trading (mismos dueños, 80 %)
                ["30663611565", "20170970242"]]   # La Nata SA + Rodolfo Manes (dueño real)
# Pares que ya se conocían (sin comisión), en las dos direcciones
CONOCIDOS_FIJOS = [("20331162788", "20181537001")]   # Gonçalves Vicente Juan José y Domingo Pablo Daniel: proveedor habitual
NOTAS_CREDITO = {3, 8, 13, 53, 110, 112, 113, 114, 203, 208, 213}
# Columnas como el Libro IVA (Gaby 26/11/2026): (clave, título, columnas posibles del CSV de Mis Comprobantes)
IMPORTES = [("neto_gravado", "Neto gravado", ("Imp. Neto Gravado Total", "Imp. Neto Gravado")),
            ("no_gravado", "No gravado", ("Imp. Neto No Gravado",)),
            ("exento", "Exento", ("Imp. Op. Exentas",)),
            ("iva_21", "IVA 21%", ("IVA 21%",)),
            ("iva_105", "IVA 10,5%", ("IVA 10,5%",)),
            ("iva_27", "IVA 27%", ("IVA 27%",)),
            ("iva_otros", "IVA otras alícuotas", ("IVA 2,5%", "IVA 5%")),
            ("iva", "Total IVA", ("Total IVA", "IVA")),
            ("otros_tributos", "Otros tributos", ("Otros Tributos",)),
            ("total", "Total", ("Imp. Total",))]


def _ruta_conf() -> str:
    return os.path.join(os.environ.get("ROBOTS_WEB_DATOS", "/var/lib/robots-web"), "intercliente.json")


def conf() -> dict:
    try:
        with open(_ruta_conf(), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    out = {"porcentaje": float(d.get("porcentaje") or 0), "conocidos": list(d.get("conocidos") or []),
           "propios": d.get("propios"), "grupos": d.get("grupos"),
           "porcentajes": {k: float(v) for k, v in (d.get("porcentajes") or {}).items() if v is not None},
           "consultar": dict(d.get("consultar") or {}),
           "por_comprador": {k: float(v) for k, v in (d.get("por_comprador") or {}).items() if v is not None}}
    out["propios"] = sorted(set(out["propios"] or []) | set(PROPIOS_CUITS))
    grupos = [list(g) for g in out["grupos"] or []]
    for g in GRUPOS_CUITS:
        for x in g[1:]:
            grupos = unir_grupo(grupos, g[0], x)
    out["grupos"] = grupos
    out["conocidos"] = sorted(set(out["conocidos"]) | {f"{a}>{b}" for x, y in CONOCIDOS_FIJOS for a, b in ((x, y), (y, x))})
    out["fijos"] = sorted(set(PROPIOS_CUITS) | {x for g in GRUPOS_CUITS for x in g})
    return out


def excluido(c: dict, vend: str, comp: str) -> str:
    """Motivo por el que una venta entre clientes nunca va al listado ('' = va)."""
    if vend in c["propios"] or comp in c["propios"]:
        return "del estudio"
    if any(vend in g and comp in g for g in c["grupos"]):
        return "mismo dueño"
    return ""


def unir_grupo(grupos: list, a: str, b: str) -> list:
    juntos = {a, b}
    resto = []
    for g in grupos:
        if juntos & set(g):
            juntos |= set(g)
        else:
            resto.append(g)
    return resto + [sorted(juntos)]


def guardar_conf(c: dict) -> None:
    c = {k: v for k, v in c.items() if k != "fijos"}
    os.makedirs(os.path.dirname(_ruta_conf()), exist_ok=True)
    tmp = _ruta_conf() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(c, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _ruta_conf())


def _num(t) -> float:
    t = str(t or "").strip()
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    try:
        return float(t or 0)
    except ValueError:
        return 0.0


def _importes(r: dict, factor: float) -> dict:
    out = {}
    for clave, _, cols in IMPORTES:
        if clave == "iva_otros":
            v = sum(_num(r.get(c)) for c in cols)
        else:
            v = next((_num(r.get(c)) for c in cols if c in r), 0.0)
        out[clave] = round(v * factor, 2)
    return out


def operaciones(desde: str = "", hasta: str = "", cliente: str = "") -> list[dict]:
    """Una fila por comprobante emitido de un cliente a otro cliente nuestro."""
    clientes = {c["cuit"]: c.get("razon_social") or c["cuit"] for c in datos.lista_clientes()}
    out = []
    for vend, nom_v in clientes.items():
        for ruta in sorted(glob.glob(os.path.join(datos.DATOS, vend, "[0-9][0-9][0-9][0-9]-[0-9][0-9]", "emitidos.csv"))):
            per = os.path.basename(os.path.dirname(ruta))
            if (desde and per < desde) or (hasta and per > hasta):
                continue
            try:
                import csv
                with open(ruta, encoding="utf-8-sig", errors="replace") as f:
                    for r in csv.DictReader(f, delimiter=";"):
                        # 06/12/2026: un renglón con más campos que el encabezado trae una lista (clave None): se ignora
                        r = {k.strip(): (v or "").strip() for k, v in r.items() if isinstance(k, str) and not isinstance(v, list)}
                        comp = re.sub(r"\D", "", r.get("Nro. Doc. Receptor") or r.get("CUIT contraparte") or "")
                        if comp == vend or comp not in clientes:
                            continue
                        m = re.match(r"\s*(\d+)", r.get("Tipo") or r.get("Tipo de Comprobante") or "")
                        tipo = int(m[1]) if m else 0
                        signo = -1 if tipo in NOTAS_CREDITO else 1
                        tc = _num(r.get("Tipo Cambio") or 1) or 1.0
                        out.append({"periodo": per, "fecha": r.get("Fecha") or r.get("Fecha de Emisión", ""), "vendedor": vend, "nombre_vendedor": nom_v,
                                    "comprador": comp, "nombre_comprador": clientes[comp], "tipo": tipo,
                                    "comprobante": f"{r.get('Punto de Venta', '')}-{r.get('Número Desde', '')}",
                                    "tipo_txt": r.get("Tipo") or r.get("Tipo de Comprobante") or "",
                                    **_importes(r, signo * tc)})
            except OSError:
                continue
    if cliente:
        out = [o for o in out if cliente in (o["vendedor"], o["comprador"])]
    return out


def resumen(desde: str = "", hasta: str = "", cliente: str = "") -> dict:
    c = conf()
    conocidos = set(c["conocidos"])
    todas = operaciones(desde, hasta, cliente)
    ops = [o for o in todas if not excluido(c, o["vendedor"], o["comprador"])]
    pares: dict[str, dict] = {}
    for o in ops:
        k = f"{o['vendedor']}>{o['comprador']}"
        p = pares.setdefault(k, {"clave": k, "vendedor": o["vendedor"], "nombre_vendedor": o["nombre_vendedor"],
                                 "comprador": o["comprador"], "nombre_comprador": o["nombre_comprador"],
                                 "comprobantes": 0, "conocidos": k in conocidos,
                                 "conocido_fijo": any(k in (f"{x}>{y}", f"{y}>{x}") for x, y in CONOCIDOS_FIJOS),
                                 **{x[0]: 0.0 for x in IMPORTES}})
        p["comprobantes"] += 1
        for x in IMPORTES:
            p[x[0]] = round(p[x[0]] + o[x[0]], 2)
    def _sugerido(vend: str, comp: str):
        """Lo que ya se usó con ese comprador (o, si no, con ese vendedor), el más repetido."""
        from collections import Counter
        if f"{comp}>{vend}" in c["porcentajes"]:
            return c["porcentajes"][f"{comp}>{vend}"], "entre estos dos clientes (al revés)", f"{comp}>{vend}"
        return None, "", ""
        for lado in (1, 0):
            quien = comp if lado else vend
            usados = Counter(v for k, v in c["porcentajes"].items() if k.split(">")[lado] == quien)
            if usados:
                v, _ = usados.most_common(1)[0]
                otro = next(k for k, x in c["porcentajes"].items() if x == v and k.split(">")[lado] == quien)
                return v, ("con este comprador" if lado else "con este vendedor"), otro
        return None, "", ""
    for p in pares.values():
        p["porcentaje_propio"] = c["porcentajes"].get(p["clave"])
        p["porcentaje_cliente"] = None                 # 06/12/2026: no hay porcentaje por comprador (va por par)
        p["porcentaje"] = p["porcentaje_propio"] if p["porcentaje_propio"] is not None else p["porcentaje_cliente"]
        p["sugerido"], p["sugerido_de"] = None, ""
        if p["porcentaje"] is None:
            v, de, _ = _sugerido(p["vendedor"], p["comprador"])
            p["sugerido"], p["sugerido_de"] = v, de
        p["consultar"] = p["clave"] in c["consultar"]
        p["nota"] = c["consultar"].get(p["clave"]) or ""
        if p["conocidos"]:
            p["comision"], p["estado"] = 0.0, "ya se conocían (sin comisión)"
        elif p["porcentaje"] is None:
            p["comision"], p["estado"] = None, "a consultar" if p["consultar"] else "sin porcentaje"
        else:
            p["comision"] = round(p["total"] * p["porcentaje"] / 100, 2)
            p["estado"] = "a consultar" if p["consultar"] else "ok"
    nombres = {x["cuit"]: x.get("razon_social") or x["cuit"] for x in datos.lista_clientes()}
    excl: dict[str, dict] = {}
    for o in todas:
        m = excluido(c, o["vendedor"], o["comprador"])
        if m:
            e = excl.setdefault(f"{o['vendedor']}>{o['comprador']}", {"nombre_vendedor": o["nombre_vendedor"],
                                "nombre_comprador": o["nombre_comprador"], "motivo": m, "comprobantes": 0, "total": 0.0})
            e["comprobantes"] += 1
            e["total"] = round(e["total"] + o["total"], 2)
    return {"porcentaje": c["porcentaje"], "excluidos": sorted(excl.values(), key=lambda e: (e["motivo"], -e["total"])),
            "propios": [{"cuit": x, "nombre": nombres.get(x, x), "fijo": x in c["fijos"]} for x in c["propios"]],
            "grupos": [[{"cuit": x, "nombre": nombres.get(x, x), "fijo": x in c["fijos"]} for x in g] for g in c["grupos"]],
            "pares": sorted((p for p in pares.values() if not p["conocidos"]), key=lambda p: (p["nombre_comprador"], -p["total"])),
            "ya_conocidos": sorted((p for p in pares.values() if p["conocidos"]), key=lambda p: (p["nombre_comprador"], -p["total"])),
            "todos_pares": sorted(pares.values(), key=lambda p: (p["nombre_comprador"], -p["total"])),
            "compradores": sorted(({"cuit": cu, "nombre": nombres.get(cu, cu), "porcentaje": c["por_comprador"].get(cu),
                                    "renglones": sum(1 for p in pares.values() if p["comprador"] == cu and not p["conocidos"])}
                                   for cu in {p["comprador"] for p in pares.values() if not p["conocidos"]}),
                                  key=lambda x: x["nombre"]),
            "total_comision": round(sum(p["comision"] or 0 for p in pares.values()), 2),
            "sin_porcentaje": sum(1 for p in pares.values() if not p["conocidos"] and p["porcentaje"] is None),
            "a_consultar": sum(1 for p in pares.values() if not p["conocidos"] and p["consultar"]),
            "operaciones": ops}


def excel(desde: str = "", hasta: str = "", cliente: str = "") -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    r = resumen(desde, hasta, cliente)
    tits = [x[1] for x in IMPORTES]
    wb = Workbook()
    ws = wb.active
    ws.title = "Resumen"
    ws.append(["Facturación entre clientes — comisión por renglón (cliente / negocio) sobre el total facturado, la paga el comprador"
               + (f" — períodos {desde or 'inicio'} a {hasta or 'hoy'}" if desde or hasta else "")])
    ws["A1"].font = Font(bold=True)
    ws.append([])
    cab = ["Comprador (paga)", "CUIT comprador", "Vendedor", "CUIT vendedor", "Comprobantes", *tits,
           "¿Ya se conocían?", "% comisión", "Comisión", "Estado", "Nota"]
    ws.append(cab)
    for c in ws[3]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E78")
    for p in r["todos_pares"]:
        ws.append([p["nombre_comprador"], p["comprador"], p["nombre_vendedor"], p["vendedor"], p["comprobantes"],
                   *[p[x[0]] for x in IMPORTES], "Sí (sin comisión)" if p["conocidos"] else "No",
                   p["porcentaje"], p["comision"], p["estado"], p["nota"]])
        if not p["conocidos"] and (p["porcentaje"] is None or p["consultar"]):
            for c in ws[ws.max_row]:
                c.fill = PatternFill("solid", fgColor="FFF2CC")
    for i, w in enumerate((34, 14, 34, 14, 13, *[15] * len(IMPORTES), 18, 12, 14, 26, 40), 1):
        ws.column_dimensions[ws.cell(3, i).column_letter].width = w
    ws.freeze_panes = "C4"
    # 07/12/2026 (Gaby): los renglones sin porcentaje o "a consultar" (los que hay que hablar) en una solapa propia, primera
    wp = wb.create_sheet("A hablar", 0)
    pend = [p for p in r["todos_pares"] if not p["conocidos"] and (p["porcentaje"] is None or p["consultar"])]
    wp.append([f"Renglones para hablar: sin porcentaje o marcados «a consultar» ({len(pend)})"])
    wp["A1"].font = Font(bold=True, size=12)
    wp.append([])
    wp.append(["Comprador (paga)", "CUIT comprador", "Vendedor", "CUIT vendedor", "Comprobantes", "Total facturado",
               "% comisión", "Estado", "Nota / qué consultar", "% acordado (completar)"])
    for c in wp[3]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E78")
    for p in sorted(pend, key=lambda p: (p["nombre_comprador"], -p["total"])):
        wp.append([p["nombre_comprador"], p["comprador"], p["nombre_vendedor"], p["vendedor"], p["comprobantes"], p["total"],
                   p["porcentaje"], p["estado"], p["nota"], None])
        wp.cell(wp.max_row, 6).number_format = "#,##0.00"
    if not pend:
        wp.append(["No hay renglones sin porcentaje ni a consultar."])
    for i, w in enumerate((34, 14, 34, 14, 13, 18, 12, 18, 40, 16), 1):
        wp.column_dimensions[get_column_letter(i)].width = w
    wp.freeze_panes = "A4"
    wc = wb.create_sheet("Comprobantes")
    wc.append(["Todos los comprobantes entre clientes, uno por uno (como el Libro IVA)"])
    wc["A1"].font = Font(bold=True)
    wc.append([])
    wc.append(["Período", "Fecha", "Tipo", "Comprobante", "Vendedor", "CUIT vendedor", "Comprador (paga)", "CUIT comprador",
               *tits, "¿Ya se conocían?", "Comisión"])
    for c in wc[3]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E78")
    par_de = {p["clave"]: p for p in r["todos_pares"]}

    def _com(o):                                  # comisión de un comprobante: la del renglón (vacía si no hay %)
        p = par_de[f"{o['vendedor']}>{o['comprador']}"]
        if p["conocidos"]:
            return 0.0
        return None if p["porcentaje"] is None else round(o["total"] * p["porcentaje"] / 100, 2)
    conoc_all = {p["clave"] for p in r["todos_pares"] if p["conocidos"]}
    for o in sorted(r["operaciones"], key=lambda o: (o["periodo"], o["fecha"], o["nombre_vendedor"])):
        ex = f"{o['vendedor']}>{o['comprador']}" in conoc_all
        wc.append([o["periodo"], o["fecha"], o["tipo_txt"], o["comprobante"], o["nombre_vendedor"], o["vendedor"],
                   o["nombre_comprador"], o["comprador"], *[o[x[0]] for x in IMPORTES], "Sí" if ex else "No", _com(o)])
    for i, w in enumerate((10, 12, 22, 18, 30, 14, 30, 14, *[15] * len(IMPORTES), 16, 14), 1):
        wc.column_dimensions[get_column_letter(i)].width = w
    wc.freeze_panes = "A4"
    tp = r["todos_pares"]
    compradores = sorted({p["comprador"] for p in tp}, key=lambda x: next(p["nombre_comprador"] for p in tp if p["comprador"] == x))
    for comp in compradores:
        nom = next(p["nombre_comprador"] for p in tp if p["comprador"] == comp)
        w2 = wb.create_sheet(re.sub(r"[\[\]:*?/\\]", "", nom)[:28] or comp)
        w2.append([f"{nom} — CUIT {comp} — compras a otros clientes del estudio"])
        w2["A1"].font = Font(bold=True)
        w2.append([])
        w2.append(["Período", "Fecha", "Tipo", "Comprobante", "Vendedor", "CUIT vendedor", *tits, "¿Ya se conocían?", "Comisión"])
        for c in w2[3]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1F4E78")
        conoc = {p["vendedor"] for p in tp if p["comprador"] == comp and p["conocidos"]}
        for o in [o for o in r["operaciones"] if o["comprador"] == comp]:
            ex = o["vendedor"] in conoc
            w2.append([o["periodo"], o["fecha"], o["tipo_txt"], o["comprobante"], o["nombre_vendedor"], o["vendedor"],
                       *[o[x[0]] for x in IMPORTES], "Sí" if ex else "No", _com(o)])
        n = w2.max_row
        sumas = [f"=SUM({get_column_letter(i)}4:{get_column_letter(i)}{n})" for i in range(7, 7 + len(IMPORTES))]
        com = get_column_letter(8 + len(IMPORTES))
        w2.append(["Total", None, None, None, None, None, *sumas, None, f"=SUM({com}4:{com}{n})"])
        for c in w2[w2.max_row]:
            c.font = Font(bold=True)
        for i, w in enumerate((10, 12, 22, 18, 34, 14, *[15] * len(IMPORTES), 16, 14), 1):
            w2.column_dimensions[w2.cell(3, i).column_letter].width = w
    for w in wb.worksheets:
        for row in w.iter_rows(min_row=4):
            for c in row:
                if isinstance(c.value, float) or (isinstance(c.value, str) and c.value.startswith("=SUM")):
                    c.number_format = "#,##0.00"
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


# ------------------------------------------------------------------ 18/12/2026 (Gaby, A3): Excel de comisiones
CONCEPTO = "Comisión gestión comercial"
_MESES_TXT = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
              "noviembre", "diciembre"]


def _periodo_txt(desde: str, hasta: str) -> str:
    def m(p):
        return f"{_MESES_TXT[int(p[5:]) - 1]} {p[:4]}"
    if desde and hasta and desde == hasta:
        return m(desde)
    return f"{m(desde) if desde else 'inicio'} a {m(hasta) if hasta else 'hoy'}"


def _ultimo_dia(per: str) -> str:
    import calendar
    return f"{calendar.monthrange(int(per[:4]), int(per[5:]))[1]:02d}/{per[5:]}/{per[:4]}"


def excel_comisiones(desde: str, hasta: str, cliente: str = "") -> bytes:
    """Cuatro solapas (Gaby 18/12/2026), MES POR MES y por cliente: un renglón por comprador y mes, para que Daniela
    cargue cada comisión en el mes que corresponde. La comisión es sobre el TOTAL facturado (con IVA) y la paga el
    comprador. Cuentan los renglones confirmados (con % cargado y no «a consultar»); los demás van a «A revisar».
    «Resumen comisiones» suma con fórmulas desde «Detalle por comprador», así los subtotales siempre coinciden."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation
    r = resumen(desde, hasta, cliente)
    per_txt = _periodo_txt(desde, hasta)
    par_de = {p["clave"]: p for p in r["todos_pares"]}
    ok_ops, revisar = [], []
    for o in r["operaciones"]:
        p = par_de[f"{o['vendedor']}>{o['comprador']}"]
        if p["conocidos"]:
            continue                                       # ya se conocían: sin comisión, no va
        if p["porcentaje"] is None or p["consultar"]:
            revisar.append((o, p))
        else:
            ok_ops.append((o, p))
    azul = PatternFill("solid", fgColor="1F4E78")
    amarillo = PatternFill("solid", fgColor="FFF2CC")
    MON = '#,##0.00;-#,##0.00;"-"'
    wb = Workbook()
    ws = wb.active
    ws.title = "Resumen comisiones"
    wd = wb.create_sheet("Para Daniela")
    wdet = wb.create_sheet("Detalle por comprador")
    wr = wb.create_sheet("A revisar")

    def cabecera(h, cols):
        h.append(cols)
        for c in h[h._current_row]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = azul

    # grupos: (comprador, mes)
    grupos: dict = {}
    for o, p in ok_ops:
        grupos.setdefault((o["comprador"], o["periodo"]), {"nombre": o["nombre_comprador"], "ops": []})["ops"].append((o, p))

    def com(g):
        return sum(round(o["total"] * p["porcentaje"] / 100, 2) for o, p in g["ops"])

    # --- Detalle por comprador y mes (primero, porque el resumen lo suma)
    wdet.append([f"Detalle por comprador y mes · {per_txt} · comisión sobre el total facturado"])
    wdet["A1"].font = Font(bold=True)
    wdet.append([])
    cabecera(wdet, ["Comprador", "CUIT comprador", "Mes", "Vendedor", "Fecha", "Comprobante", "Importe (total)", "Respaldo",
                    "Confirmada por", "% comisión", "Comisión"])
    for (cu, per), g in sorted(grupos.items(), key=lambda x: (x[1]["nombre"], x[0][1])):
        ini = wdet._current_row + 1                  # _current_row cuenta también los renglones en blanco
        for o, p in sorted(g["ops"], key=lambda x: x[0]["fecha"]):
            i = wdet._current_row + 1
            wdet.append([g["nombre"], cu, per, o["nombre_vendedor"], o["fecha"], f"{o['tipo_txt'][:20]} {o['comprobante']}".strip(),
                         o["total"], "sin registrar en el sistema", "porcentaje cargado (renglón confirmado)",
                         p["porcentaje"] / 100, f"=ROUND(G{i}*J{i},2)"])
            wdet.cell(i, 7).number_format = wdet.cell(i, 11).number_format = MON
            wdet.cell(i, 10).number_format = "0.00%"
        fin = wdet._current_row
        wdet.append([f"Subtotal {g['nombre']} · {_periodo_txt(per, per)}", None, None, None, None, f"{fin - ini + 1} compras",
                     f"=SUM(G{ini}:G{fin})", None, None, None, f"=SUM(K{ini}:K{fin})"])
        for c in wdet[wdet._current_row]:
            c.font = Font(bold=True)
        wdet.cell(wdet._current_row, 7).number_format = wdet.cell(wdet._current_row, 11).number_format = MON
        wdet.append([])
    for i, w in enumerate((34, 14, 9, 34, 12, 28, 16, 26, 30, 11, 14), 1):
        wdet.column_dimensions[get_column_letter(i)].width = w
    wdet.freeze_panes = "A4"

    # --- Resumen comisiones (primera solapa): un renglón por comprador y mes
    ws.append([f"Resumen de comisiones mes por mes · {per_txt} · {CONCEPTO} (sobre el total facturado, la paga el comprador)"])
    ws["A1"].font = Font(bold=True, size=12)
    ws.append(["Completá «Incluir» (SÍ / NO) y «Ajuste» (+/–). «Comisión final» y la solapa «Para Daniela» se recalculan solas."])
    ws.append([])
    cabecera(ws, ["Comprador", "CUIT", "Período", "Cantidad de compras", "Total comprado", "Comisión calculada",
                  "Incluir (SÍ/NO)", "Ajuste (+/–)", "Comisión final", "Concepto", "Observaciones", "orden", "mes", "fecha"])
    D = "'Detalle por comprador'"
    filas = [(k, g) for k, g in grupos.items() if com(g) > 0]
    filas.sort(key=lambda x: (x[0][1], -com(x[1])))            # mes por mes; dentro del mes, de mayor a menor
    for (cu, per), g in filas:
        i = ws._current_row + 1
        ws.append([g["nombre"], cu, _periodo_txt(per, per), f'=COUNTIFS({D}!B:B,B{i},{D}!C:C,M{i})',
                   f'=SUMIFS({D}!G:G,{D}!B:B,B{i},{D}!C:C,M{i})', f'=SUMIFS({D}!K:K,{D}!B:B,B{i},{D}!C:C,M{i})',
                   "SÍ", 0, f'=IF(G{i}="SÍ",F{i}+H{i},0)', f"{CONCEPTO} {_periodo_txt(per, per)}", "",
                   f'=IF(G{i}="SÍ",COUNTIF($G$5:G{i},"SÍ"),"")', per, _ultimo_dia(per)])
        for col in (5, 6, 8, 9):
            ws.cell(i, col).number_format = MON
        ws.cell(i, 7).fill = ws.cell(i, 8).fill = amarillo
    u = ws._current_row
    if filas:
        ws.append(["Total general", None, None, f"=SUM(D5:D{u})", f"=SUM(E5:E{u})", f"=SUM(F5:F{u})", None,
                   f"=SUM(H5:H{u})", f"=SUM(I5:I{u})"])
        for c in ws[ws._current_row]:
            c.font = Font(bold=True)
        for col in (5, 6, 8, 9):
            ws.cell(ws._current_row, col).number_format = MON
        dv = DataValidation(type="list", formula1='"SÍ,NO"', allow_blank=False)
        ws.add_data_validation(dv)
        dv.add(f"G5:G{u}")
    else:
        ws.append(["No hay compras confirmadas con comisión en el período."])
    for i, w in enumerate((34, 14, 16, 12, 18, 18, 10, 14, 18, 44, 30, 6, 9, 11), 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for col in "LMN":
        ws.column_dimensions[col].hidden = True
    ws.freeze_panes = "A5"

    # --- Para Daniela: formato de «Importar movimientos (Excel)» de la app de cuentas corrientes (modelo «vinculación
    # comercial»): Fecha · CUIT · Cliente · Tipo · Concepto · Importe · Medio de pago · Comprobante. Fecha = último día
    # del mes de cada comisión (así cae en el mes correcto). Solo Incluir = SÍ, con fórmulas; los renglones que sobran
    # quedan vacíos y la app los saltea. Sin renglón «Total»: la app lo tomaría como un cliente.
    R = "'Resumen comisiones'"
    wd.append([f"Para Daniela · subir en la app de cuentas corrientes: Clientes → Importar movimientos (Excel) · {per_txt}"])
    wd["A1"].font = Font(bold=True, size=12)
    wd.append(["Suma a cargar", None, None, None, None, f"=SUM(F4:F{3 + max(1, len(filas))})"])
    wd.cell(2, 6).number_format = MON
    cabecera(wd, ["Fecha", "CUIT", "Cliente", "Tipo", "Concepto", "Importe", "Medio de pago", "Comprobante"])
    for k in range(1, len(filas) + 1):
        i = wd._current_row + 1
        m = f"MATCH({k},{R}!$L:$L,0)"
        wd.append([f'=IFERROR(INDEX({R}!N:N,{m}),"")', f'=IFERROR(INDEX({R}!B:B,{m}),"")', f'=IFERROR(INDEX({R}!A:A,{m}),"")',
                   f'=IF(C{i}="","","Vinculación comercial")', f'=IFERROR(INDEX({R}!J:J,{m}),"")',
                   f'=IFERROR(INDEX({R}!I:I,{m}),"")', None, None])
        wd.cell(i, 6).number_format = MON
    for i, w in enumerate((12, 16, 34, 22, 44, 16, 16, 14), 1):
        wd.column_dimensions[get_column_letter(i)].width = w

    # --- A revisar: no suman
    wr.append([f"A revisar · {per_txt} · ventas sin confirmar (sin % cargado o marcadas «a consultar»): NO suman"])
    wr["A1"].font = Font(bold=True)
    wr.append([])
    cabecera(wr, ["Comprador", "CUIT comprador", "Mes", "Vendedor", "CUIT vendedor", "Fecha", "Comprobante", "Importe (total)",
                  "Motivo", "Nota"])
    for o, p in sorted(revisar, key=lambda x: (x[0]["nombre_comprador"], x[0]["periodo"], x[0]["fecha"])):
        wr.append([o["nombre_comprador"], o["comprador"], o["periodo"], o["nombre_vendedor"], o["vendedor"], o["fecha"],
                   f"{o['tipo_txt'][:20]} {o['comprobante']}".strip(), o["total"],
                   "a consultar" if p["consultar"] else "sin porcentaje", p["nota"]])
        wr.cell(wr._current_row, 8).number_format = MON
    if not revisar:
        wr.append(["No hay ventas sin confirmar en el período."])
    for i, w in enumerate((34, 14, 9, 34, 14, 12, 28, 16, 16, 40), 1):
        wr.column_dimensions[get_column_letter(i)].width = w
    for h in wb.worksheets:
        for fila in h.iter_rows():
            for c in fila:
                c.font = c.font.copy(name="Arial")
    import io
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()
