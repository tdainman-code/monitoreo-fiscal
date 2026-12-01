"""CM05: papeles de trabajo de la distribución de ingresos y gastos por jurisdicción (Gaby, 30/11/2026).

Cómo lo hace Gaby (Piña Colada Outfit SRL 2024, hoja 1 de su planilla):
  - del "Resumen anual del período fiscal" que genera SIFERE WEB (DDJJ Anuales -> Nueva DJ -> Resumen anual del
    Período Fiscal -> Generar Resumen Anual) se sacan índices por jurisdicción:
      · base imponible / total;
      · "Prorrateo ventas"  = retenciones de la jurisdicción / total de retenciones;
      · "Prorrateo compras" = percepciones de la jurisdicción / total de percepciones;
  - los ingresos se prorratean con el índice de ventas;
  - las COMPRAS van siempre entre 901 y 902 (en general compran en Capital o Buenos Aires), salvo un cliente del
    interior; los índices de percepciones se usan para los gastos que pueden hacerse en provincias (fletes,
    hospedaje, combustible: Gaby 30/11/2026);
  - los gastos de estructura (sueldos, cargas, alquileres, servicios...) NO se prorratean si la empresa no tiene
    locales o plantas en otras jurisdicciones: van a la jurisdicción donde está (la sede). Solo se prorratean los
    que tienen lógica (combustible, viajes y estadías, fletes...);
  - los gastos salen del balance (cuadro de gastos y cuadro de costos);
  - las ventas del balance tienen que dar EXACTAMENTE lo mismo que la base imponible del resumen; si no, hay algo raro.
Resultado: un Excel con los índices, el control de ventas, la distribución renglón por renglón y el modelo de COMARB
("CM05 - Detalle de ingresos y gastos") completo para importar en SIFERE WEB (Determinación del Coeficiente
Unificado -> Agregar Ingresos y Gastos). Es un papel de trabajo: lo revisa y termina el encargado.
"""
from __future__ import annotations

import io
import os
import re

JUR = ["901", "902", "903", "904", "905", "906", "907", "908", "909", "910", "911", "912", "913", "914", "915", "916",
       "917", "918", "919", "920", "921", "922", "923", "924"]
NOMBRE = {"901": "CABA", "902": "Buenos Aires", "903": "Catamarca", "904": "Córdoba", "905": "Corrientes", "906": "Chaco",
          "907": "Chubut", "908": "Entre Ríos", "909": "Formosa", "910": "Jujuy", "911": "La Pampa", "912": "La Rioja",
          "913": "Mendoza", "914": "Misiones", "915": "Neuquén", "916": "Río Negro", "917": "Salta", "918": "San Juan",
          "919": "San Luis", "920": "Santa Cruz", "921": "Santa Fe", "922": "Santiago del Estero", "923": "Tierra del Fuego",
          "924": "Tucumán"}
MODELO = os.path.join(os.path.dirname(__file__), "plantillas", "cm05_modelo_gastos_ingresos.xlsx")

# Renglones del modelo de COMARB que se cargan (los demás son subtotales con fórmula) y criterio por defecto.
# Criterios: "ventas" (índice de retenciones), "compras" (solo 901 y 902, en la proporción de sus percepciones),
# "percepciones" (índice de percepciones de todas las jurisdicciones: fletes, hospedaje, combustible; y las compras de
# un cliente del interior), "base" (índice de base imponible),
# "sede" (todo a la jurisdicción sede), "no computable" (columna NO COMPUTABLE) o un código de jurisdicción (901...).
RENGLONES = [
    ("1101", "Ventas Mayoristas", "ventas"), ("1102", "Ventas Minoristas", "ventas"),
    ("1103", "Ventas por corredores, comisionistas", "ventas"), ("1104", "Ventas entre ausentes", "ventas"),
    ("1105", "Exportaciones", "no computable"), ("1106", "Ingresos por servicios", "ventas"),
    ("1201", "Intereses Plazo Fijo, caja de ahorros, etc", "no computable"), ("1202", "Intereses financieros", "no computable"),
    ("1203", "Ventas bienes de uso", "no computable"), ("1204", "Otros ingresos", "sede"),
    ("2101", "Compras de Materias Primas", "compras"), ("2102", "Compras de Materiales", "compras"),
    ("2103", "Compras de Mercadería de Reventa", "compras"), ("2104", "Gastos de Fletes por compras de bienes de cambio", "compras"),
    ("2201", "Sueldos y jornales fabricación", "sede"), ("2202", "Sueldos y jornales administración", "sede"),
    ("2203", "Sueldos y jornales comercialización", "sede"), ("2204", "Cargas sociales fabricación", "sede"),
    ("2205", "Cargas sociales administración", "sede"), ("2206", "Cargas sociales comercialización", "sede"),
    ("2207", "Honorarios por retribuciones y servicios", "sede"), ("2208", "Honorarios de Directores y Síndicos", "no computable"),
    ("2209", "Comisiones", "ventas"), ("2210", "Servicios Públicos (Luz,Gas,Telefono,etc)", "sede"),
    ("2211", "Publicidad y propaganda", "no computable"), ("2212", "Impuestos, tasas y contribuciones", "no computable"),
    ("2213", "Gastos de papelería y material de oficina", "sede"), ("2214", "Alquileres", "sede"),
    ("2215", "Seguros", "sede"), ("2216", "Transportes y fletes", "percepciones"), ("2217", "Regalías", "sede"),
    ("2218", "Reparaciones y mantenimientos", "sede"), ("2219", "Deudores incobrables", "no computable"),
    ("2220", "Amortizaciones Bienes de uso", "sede"), ("2221", "Amortizaciones Intagibles", "sede"),
    ("2222", "Gastos Bancarios", "sede"), ("2223", "Intereses por operaciones financieras", "no computable"),
    ("2224", "Otros interes", "no computable"), ("2225", "Viajes y estadías", "percepciones"), ("2226", "Otros gastos", "sede"),
]
CODIGOS = {c for c, _, _ in RENGLONES}
VENTAS = {"1101", "1102", "1103", "1104", "1105", "1106"}


def _num(v) -> float:
    if v is None or v == "":
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r"[^\d,.\-]", "", str(v))
    if s.count(",") and (s.rfind(",") > s.rfind(".")):
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return 0.0


def _abrir(contenido: bytes):
    from openpyxl import load_workbook
    return load_workbook(io.BytesIO(contenido), data_only=True)


def leer_resumen(contenido: bytes) -> dict:
    """Resumen anual del período fiscal de SIFERE WEB (CM05 - Resumen Anual): una fila por jurisdicción."""
    wb = _abrir(contenido)
    ws = wb.worksheets[0]
    out = {"jurisdicciones": {}, "cuit": "", "razon_social": "", "anio": ""}
    for row in ws.iter_rows(values_only=True):
        celdas = list(row)
        for i, v in enumerate(celdas):
            t = str(v or "")
            nxt = next((x for x in celdas[i + 1:] if x not in (None, "")), "")
            if re.search(r"CUIT", t, re.I) and not out["cuit"]:
                out["cuit"] = re.sub(r"\D", "", str(nxt or ""))
            elif re.search(r"Raz[oó]n Social", t, re.I) and not out["razon_social"]:
                out["razon_social"] = str(nxt or "").strip()
            elif re.search(r"Per[ií]odo", t, re.I) and not out["anio"] and re.search(r"\d{4}", str(nxt or "")):
                out["anio"] = re.search(r"\d{4}", str(nxt))[0]
        cod = next((str(int(v)) if isinstance(v, (int, float)) else str(v).strip() for v in celdas
                    if v is not None and re.fullmatch(r"9\d\d(\.0)?", str(v).strip())), None)
        if not cod or cod not in JUR:
            continue
        nums = [v for v in celdas[celdas.index(next(v for v in celdas if v is not None and str(v).strip().startswith(cod))) + 1:]
                if isinstance(v, (int, float)) or (isinstance(v, str) and re.fullmatch(r"-?[\d.,]+", v.strip()))]
        nums = [_num(v) for v in nums] + [0.0] * 6
        out["jurisdicciones"][cod] = {"coeficiente": nums[0], "base": nums[1], "impuesto": nums[2], "retenciones": nums[3],
                                      "percepciones": nums[4], "saldo": nums[5]}
    if not out["jurisdicciones"]:
        raise ValueError("No encontré las jurisdicciones (901 a 924): ¿es el 'Resumen anual del período fiscal' de SIFERE WEB?")
    return out


def indices(res: dict) -> dict:
    """{'base': {jur: %}, 'ventas': {...}, 'compras': {...}} (en tanto por uno). Si no hay retenciones (o percepciones)
    se usa la base imponible, y se avisa."""
    j = res["jurisdicciones"]
    out, avisos = {}, []
    for k, campo in (("base", "base"), ("ventas", "retenciones"), ("percepciones", "percepciones")):
        tot = sum(max(v[campo], 0.0) for v in j.values())
        if tot <= 0:
            if k != "base":
                avisos.append(f"no hay {campo} en el resumen: el índice de {k} se toma de la base imponible")
            tot = sum(max(v["base"], 0.0) for v in j.values())
            campo = "base"
        out[k] = {c: (max(v[campo], 0.0) / tot if tot else 0.0) for c, v in j.items()}
    # compras: solo Capital y Buenos Aires, en la proporción de sus percepciones (si no hay, de su base imponible)
    for campo in ("percepciones", "base"):
        a, b = (max((j.get(x) or {}).get(campo, 0.0), 0.0) for x in ("901", "902"))
        if a + b > 0:
            out["compras"] = {c: 0.0 for c in j}
            out["compras"].update({"901": a / (a + b), "902": b / (a + b)})
            if campo == "base":
                avisos.append("no hay percepciones en 901/902: las compras se reparten entre CABA y Buenos Aires por la base imponible")
            break
    else:
        out["compras"] = {c: (1.0 if c == "901" else 0.0) for c in j}
        avisos.append("sin datos de 901/902: las compras van enteras a CABA (revisar)")
    out["avisos"] = avisos
    return out


def plantilla_balance(anio: str = "") -> bytes:
    """Excel para cargar los importes del balance (cuadro de gastos y cuadro de costos) con el criterio de cada renglón."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    wb = Workbook()
    ws = wb.active
    ws.title = "Balance"
    ws.append(["Código CM05", "Concepto", "Importe del balance", "Criterio", "Notas"])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E78")
    for cod, nom, crit in RENGLONES:
        ws.append([cod, nom, None, crit, ""])
    dv = DataValidation(type="list", formula1='"ventas,compras,percepciones,base,sede,no computable"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"D2:D{ws.max_row}")
    for col, w in zip("ABCDE", (12, 46, 20, 16, 50)):
        ws.column_dimensions[col].width = w
    ay = wb.create_sheet("Cómo se usa")
    for l in ["Completá el importe de cada renglón con el balance" + (f" {anio}" if anio else "") + " (cuadro de gastos y cuadro de costos).",
              "Criterio: ventas = índice de retenciones · compras = entre CABA (901) y Buenos Aires (902) en la proporción de sus percepciones ·",
              "percepciones = índice de percepciones de todas las jurisdicciones (fletes, hospedaje, combustible; y las compras de un cliente del interior) ·",
              "base = índice de base imponible ·",
              "sede = todo a la jurisdicción sede (gastos de estructura si no hay locales/plantas en otras jurisdicciones) ·",
              "no computable = columna NO COMPUTABLE · o un código de jurisdicción (ej. 902) para cargarlo entero ahí.",
              "Si la empresa tiene un local o planta en otra jurisdicción, poné el código de esa jurisdicción en los gastos de ese lugar,",
              "o separá el renglón en dos (mismo código, dos filas) con el importe de cada lugar.",
              "Las ventas (1101 a 1106) tienen que sumar lo mismo que la base imponible del resumen anual de SIFERE."]:
        ay.append([l])
    ay.column_dimensions["A"].width = 140
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def leer_balance(contenido: bytes) -> list[dict]:
    wb = _abrir(contenido)
    ws = wb["Balance"] if "Balance" in wb.sheetnames else wb.worksheets[0]
    out = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row or row[0] is None:
            continue
        cod = re.sub(r"\D", "", str(int(row[0]) if isinstance(row[0], float) else row[0]))
        imp = _num(row[2] if len(row) > 2 else 0)
        if cod not in CODIGOS or not imp:
            continue
        crit = str((row[3] if len(row) > 3 else "") or "").strip().lower() or next(c for k, _, c in RENGLONES if k == cod)
        out.append({"codigo": cod, "concepto": str(row[1] or ""), "importe": imp, "criterio": crit})
    return out


def distribuir(res: dict, balance: list[dict], sede: str) -> dict:
    idx = indices(res)
    filas, errores = [], []
    for b in balance:
        c = b["criterio"]
        reparto = {j: 0.0 for j in JUR}
        nc = 0.0
        if c in ("ventas", "compras", "percepciones", "base"):
            for j, p in idx[c].items():
                reparto[j] = round(b["importe"] * p, 2)
            dif = round(b["importe"] - sum(reparto.values()), 2)       # redondeo: a la jurisdicción con más peso
            if dif and any(idx[c].values()):
                reparto[max(idx[c], key=idx[c].get)] += dif
        elif c == "sede":
            if sede not in JUR:
                errores.append(f"{b['codigo']}: falta la jurisdicción sede")
            reparto[sede if sede in JUR else "901"] = b["importe"]
        elif c.startswith("no"):
            nc = b["importe"]
        elif re.fullmatch(r"9\d\d", c) and c in JUR:
            reparto[c] = b["importe"]
        else:
            errores.append(f"{b['codigo']}: criterio '{c}' no reconocido (se cargó a la sede)")
            reparto[sede if sede in JUR else "901"] = b["importe"]
        filas.append({**b, "no_computable": nc, "reparto": {j: round(v, 2) for j, v in reparto.items()}})
    ventas_bal = round(sum(b["importe"] for b in balance if b["codigo"] in VENTAS and not b["criterio"].startswith("no")), 2)
    base = round(sum(v["base"] for v in res["jurisdicciones"].values()), 2)
    return {"indices": idx, "filas": filas, "errores": errores, "ventas_balance": ventas_bal, "base_resumen": base,
            "diferencia_ventas": round(ventas_bal - base, 2)}


def generar(res: dict, balance: list[dict], sede: str, razon_social: str = "") -> bytes:
    """Papel de trabajo: Control · Índices · Distribución · y el modelo de COMARB completo (hoja GASTOS_INGRESOS)."""
    from openpyxl import load_workbook
    from openpyxl.styles import Font, PatternFill
    d = distribuir(res, balance, sede)
    wb = load_workbook(MODELO)
    mod = wb["GASTOS_INGRESOS"] if "GASTOS_INGRESOS" in wb.sheetnames else wb.worksheets[0]
    mod["J1"], mod["J2"], mod["J3"] = res.get("cuit") or "", razon_social or res.get("razon_social") or "", res.get("anio") or ""
    cols = {}
    for c in range(1, mod.max_column + 1):
        m = re.match(r"\s*(9\d\d)", str(mod.cell(7, c).value or ""))
        if m:
            cols[m[1]] = c
        elif re.search(r"NO COMPUTABLE", str(mod.cell(7, c).value or ""), re.I):
            cols["nc"] = c
    fila_de = {str(mod.cell(r, 2).value).strip(): r for r in range(8, mod.max_row + 1) if mod.cell(r, 2).value}
    tot: dict = {}
    for f in d["filas"]:
        t = tot.setdefault(f["codigo"], {"nc": 0.0, **{j: 0.0 for j in JUR}})
        t["nc"] += f["no_computable"]
        for j, v in f["reparto"].items():
            t[j] += v
    for cod, t in tot.items():
        r = fila_de.get(cod)
        if not r:
            continue
        mod.cell(r, cols["nc"]).value = round(t["nc"], 2)
        for j in JUR:
            if j in cols:
                mod.cell(r, cols[j]).value = round(t[j], 2)
    azul = PatternFill("solid", fgColor="1F4E78")
    bold_w = Font(bold=True, color="FFFFFF")

    ctl = wb.create_sheet("Control", 0)
    ctl.append([f"CM05 {res.get('anio', '')} · {razon_social or res.get('razon_social', '')} · CUIT {res.get('cuit', '')}"])
    ctl["A1"].font = Font(bold=True, size=13)
    ctl.append([])
    ctl.append(["Ventas del balance (1101 a 1106, sin las no computables)", d["ventas_balance"]])
    ctl.append(["Base imponible del resumen anual de SIFERE (total país)", d["base_resumen"]])
    ctl.append(["Diferencia", d["diferencia_ventas"]])
    ctl.append(["Control", "OK: coinciden" if abs(d["diferencia_ventas"]) < 1 else "⚠ NO COINCIDEN: revisar (hay algo raro)"])
    if abs(d["diferencia_ventas"]) >= 1:
        ctl["B6"].font = Font(bold=True, color="C00000")
    ctl.append([])
    ctl.append(["Jurisdicción sede (gastos de estructura)", f"{sede} {NOMBRE.get(sede, '')}"])
    for a in d["indices"]["avisos"] + d["errores"]:
        ctl.append(["Aviso", a])
    ctl.append([])
    ctl.append(["Es un papel de trabajo: revisar los criterios (sobre todo si la empresa tiene locales o plantas en otras "
                "jurisdicciones) antes de importar la hoja GASTOS_INGRESOS en SIFERE WEB."])
    ctl.column_dimensions["A"].width = 62
    ctl.column_dimensions["B"].width = 40

    ix = wb.create_sheet("Índices", 1)
    ix.append(["Jurisdicción", "Nombre", "Base imponible", "Retenciones", "Percepciones", "Índice base", "Índice ventas (retenciones)",
               "Índice gastos en provincias (percepciones)", "Compras (solo 901 / 902)"])
    for c in ix[1]:
        c.font, c.fill = bold_w, azul
    for j in JUR:
        v = res["jurisdicciones"].get(j) or {"base": 0, "retenciones": 0, "percepciones": 0}
        ix.append([int(j), NOMBRE[j], v["base"], v["retenciones"], v["percepciones"], d["indices"]["base"].get(j, 0),
                   d["indices"]["ventas"].get(j, 0), d["indices"]["percepciones"].get(j, 0), d["indices"]["compras"].get(j, 0)])
    for r in range(2, ix.max_row + 1):
        for c in (6, 7, 8, 9):
            ix.cell(r, c).number_format = "0.00%"
        for c in (3, 4, 5):
            ix.cell(r, c).number_format = "#,##0.00"
    for col, w in zip("ABCDEFGHI", (12, 22, 18, 16, 16, 12, 24, 30, 22)):
        ix.column_dimensions[col].width = w

    ds = wb.create_sheet("Distribución", 2)
    ds.append(["Código", "Concepto", "Importe balance", "Criterio", "No computable"] + [f"{j} {NOMBRE[j]}" for j in JUR])
    for c in ds[1]:
        c.font, c.fill = bold_w, azul
    for f in d["filas"]:
        ds.append([f["codigo"], f["concepto"], f["importe"], f["criterio"], f["no_computable"]] + [f["reparto"][j] for j in JUR])
    for r in range(2, ds.max_row + 1):
        for c in range(3, 6 + len(JUR)):
            if c != 4:
                ds.cell(r, c).number_format = "#,##0.00"
    ds.column_dimensions["B"].width = 40
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()
