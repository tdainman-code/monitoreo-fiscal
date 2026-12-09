"""Monotributistas de los clientes (Gaby 29/11/2026: Bianchi y Techsite le pagan a sus técnicos / vendedores
monotributistas y el estudio les arma las facturas).

Por empresa cliente: el padrón de sus monotributistas (nombre, CUIT, puesto, categoría actual, servicios o bienes) y, por
mes, lo que hay que facturar según lo que INFORMA el encargado del cliente:
  - a la empresa ("el jefe"): lo que le pagó ese mes;
  - a terceros: los trabajos que hizo para clientes de la empresa (CUIT, nombre, concepto, importe);
  - a consumidor final: lo que vendió / cobró a consumidores finales.
El sistema no completa montos solo: arma las facturas con lo informado y controla el tope de cada uno.

Control: tope mensual de su categoría (anual / 12) y margen del mes; acumulado de los últimos 12 meses registrados
contra el tope anual; categoría que le correspondería en la próxima recategorización (y aviso si supera la K).
Tabla de categorías vigente editable por un administrador (se actualiza cada semestre, febrero y agosto).
Datos: ROBOTS_WEB_DATOS/monotributistas/<cuit>.json y categorias.json
"""
from __future__ import annotations

import json
import os
import re
from datetime import date

BASE = os.path.join(os.environ.get("ROBOTS_WEB_DATOS", "/var/lib/robots-web"), "monotributistas")

# Vigentes desde el 1/8/2026 (ARCA, actualización semestral; rige hasta enero de 2027). Topes de ingresos brutos anuales.
CATEGORIAS_DEFECTO = {
    "vigencia": "2026-08-01",
    "topes": {"A": 12009410.45, "B": 17595182.74, "C": 24670494.31, "D": 30628651.43, "E": 36028231.32,
              "F": 45151659.36, "G": 53995798.87, "H": 81924660.37, "I": 91699761.90, "J": 105012519.20,
              "K": 126610838.75},
}
ORDEN = "ABCDEFGHIJK"


def _ruta(n: str) -> str:
    os.makedirs(BASE, exist_ok=True)
    return os.path.join(BASE, n)


def _leer(n: str, defecto):
    try:
        with open(_ruta(n), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


def _guardar(n: str, v) -> None:
    r = _ruta(n)
    with open(r + ".tmp", "w", encoding="utf-8") as f:
        json.dump(v, f, ensure_ascii=False, indent=1)
    os.replace(r + ".tmp", r)


# ---------------------------------------------------------------- categorías
def categorias() -> dict:
    c = _leer("categorias.json", None)
    return c if isinstance(c, dict) and c.get("topes") else CATEGORIAS_DEFECTO


def guardar_categorias(vigencia: str, topes: dict[str, float]) -> None:
    if set(topes) != set(ORDEN) or any(v <= 0 for v in topes.values()):
        raise ValueError("Faltan categorías o hay topes en cero")
    if [topes[k] for k in ORDEN] != sorted(topes[k] for k in ORDEN):
        raise ValueError("Los topes tienen que ir de menor a mayor (A a K)")
    _guardar("categorias.json", {"vigencia": vigencia, "topes": {k: round(float(topes[k]), 2) for k in ORDEN}})


def categoria_para(anual: float) -> str | None:
    """La categoría más baja cuyo tope anual alcanza. None = supera la K (queda fuera del monotributo)."""
    t = categorias()["topes"]
    return next((k for k in ORDEN if anual <= t[k] + 0.005), None)


# ---------------------------------------------------------------- datos por empresa
def datos(cuit: str) -> dict:
    d = _leer(f"{cuit}.json", {})
    d.setdefault("monotributistas", [])
    d.setdefault("meses", {})
    return d


def guardar(cuit: str, d: dict) -> None:
    _guardar(f"{cuit}.json", d)


def empresas() -> list[str]:
    try:
        return sorted(n[:-5] for n in os.listdir(BASE) if re.fullmatch(r"\d{11}\.json", n))
    except OSError:
        return []


def _cuit(t) -> str:
    return re.sub(r"\D", "", str(t or ""))


def _num(t) -> float:
    s = str(t or "").strip().replace("$", "").replace(" ", "")
    if not s:
        return 0.0
    if "," in s:                                    # 1.234.567,89
        s = s.replace(".", "").replace(",", ".")
    elif s.count(".") > 1 or re.fullmatch(r"\d{1,3}(\.\d{3})+", s):   # 1.234.567
        s = s.replace(".", "")
    try:
        return round(float(s), 2)
    except ValueError:
        return 0.0


def alta(cuit: str, nombre: str, cuit_m: str, puesto: str, categoria: str, actividad: str) -> str:
    cuit_m = _cuit(cuit_m)
    if len(cuit_m) != 11:
        return "El CUIT del monotributista tiene que tener 11 números"
    categoria = (categoria or "").strip().upper()
    if categoria not in ORDEN:
        return "Categoría inválida (A a K)"
    d = datos(cuit)
    otros = [m for m in d["monotributistas"] if m["cuit"] != cuit_m]
    otros.append({"nombre": nombre.strip()[:80] or cuit_m, "cuit": cuit_m, "puesto": puesto.strip()[:40],
                  "categoria": categoria, "actividad": "bienes" if actividad == "bienes" else "servicios"})
    d["monotributistas"] = sorted(otros, key=lambda m: m["nombre"].upper())
    guardar(cuit, d)
    return ""


def baja(cuit: str, cuit_m: str) -> None:
    d = datos(cuit)
    d["monotributistas"] = [m for m in d["monotributistas"] if m["cuit"] != cuit_m]
    guardar(cuit, d)


def leer_terceros(texto: str) -> list[dict]:
    """Un trabajo por renglón: CUIT ; nombre ; concepto ; importe (separado por ; o tabulador)."""
    out = []
    for l in (texto or "").splitlines():
        p = [x.strip() for x in re.split(r"[;\t]", l)]
        if len(p) < 2 or not any(p):
            continue
        imp = _num(p[-1])
        if imp <= 0:
            continue
        c = _cuit(p[0]) if len(_cuit(p[0])) == 11 else ""
        nombre = p[1] if c and len(p) > 2 else (p[0] if not c else "")
        concepto = p[2] if c and len(p) > 3 else (p[1] if not c and len(p) > 2 else "")
        out.append({"cuit": c, "nombre": nombre[:80], "concepto": concepto[:120], "importe": imp})
    return out


def guardar_mes(cuit: str, periodo: str, cuit_m: str, jefe, terceros_txt: str, cf, concepto_jefe: str = "") -> None:
    d = datos(cuit)
    d["meses"].setdefault(periodo, {})[cuit_m] = {"jefe": _num(jefe), "concepto_jefe": (concepto_jefe or "").strip()[:120],
                                                  "terceros": leer_terceros(terceros_txt), "cf": _num(cf)}
    guardar(cuit, d)


def completar_cf(cuit: str, periodo: str, cuit_m: str) -> float:
    """Pone a consumidor final lo que falta facturar hasta el tope del mes (lo de Techsite). Devuelve lo agregado."""
    x = next((r for r in control(cuit, periodo) if r["cuit"] == _cuit(cuit_m)), None)
    if not x or x["falta_facturar"] <= 0:
        return 0.0
    d = datos(cuit)
    reg = d["meses"].setdefault(periodo, {}).setdefault(x["cuit"], {"jefe": 0.0, "terceros": [], "cf": 0.0})
    reg["cf"] = round((reg.get("cf") or 0) + x["falta_facturar"], 2)
    guardar(cuit, d)
    return x["falta_facturar"]


def pegar_pagos(cuit: str, periodo: str, texto: str) -> int:
    """Pega la lista que manda el encargado del cliente ("Nombre   $ 2.718.563,00" o "CUIT ; importe"): carga
    'pagado por la empresa' de cada monotributista que reconoce por CUIT o por nombre."""
    d = datos(cuit)
    n = 0
    for l in (texto or "").splitlines():
        m = re.search(r"\$?\s*([\d.]+(?:,\d{1,2})?)\s*$", l.strip())
        if not m:
            continue
        cab = l[:m.start()].strip(" \t;:$")
        c = _cuit(cab)
        mono = next((x for x in d["monotributistas"] if (len(c) == 11 and x["cuit"] == c)
                     or (cab and _norm(cab) and (_norm(cab) in _norm(x["nombre"]) or _norm(x["nombre"]) in _norm(cab)))), None)
        if not mono:
            continue
        reg = d["meses"].setdefault(periodo, {}).setdefault(mono["cuit"], {"jefe": 0.0, "terceros": [], "cf": 0.0})
        reg["jefe"] = _num(m[1])
        n += 1
    guardar(cuit, d)
    return n


def _norm(t: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFD", str(t or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z ]", "", re.sub(r"\s+", " ", t)).strip()


# ---------------------------------------------------------------- control
def _total(reg: dict) -> float:
    return round((reg.get("jefe") or 0) + sum(t["importe"] for t in reg.get("terceros") or []) + (reg.get("cf") or 0), 2)


def _ultimos_12(periodo: str) -> list[str]:
    a, m = int(periodo[:4]), int(periodo[5:7])
    out = []
    for _ in range(12):
        out.append(f"{a:04d}-{m:02d}")
        m -= 1
        if not m:
            a, m = a - 1, 12
    return out


def control(cuit: str, periodo: str) -> list[dict]:
    """Por monotributista: lo del mes, tope mensual, margen, acumulado 12 meses y categoría que corresponde."""
    d, cat = datos(cuit), categorias()
    out = []
    for mono in d["monotributistas"]:
        reg = (d["meses"].get(periodo) or {}).get(mono["cuit"]) or {"jefe": 0.0, "terceros": [], "cf": 0.0}
        tope_anual = cat["topes"].get(mono["categoria"], 0)
        meses = [p for p in _ultimos_12(periodo) if mono["cuit"] in (d["meses"].get(p) or {})]
        acum = round(sum(_total(d["meses"][p][mono["cuit"]]) for p in meses), 2)
        anualizado = round(acum / len(meses) * 12, 2) if meses else 0.0
        corresponde = categoria_para(acum if len(meses) >= 12 else anualizado)
        total = _total(reg)
        # Gaby 29/11/2026: hacen más trabajos de los que facturan; se factura la diferencia hasta el tope mensual de la
        # categoría. Si lo de la empresa sola ya pasa la categoría, se recategoriza y la diferencia se mide con el tope nuevo.
        jefe = reg.get("jefe") or 0.0
        cat_trabajo = mono["categoria"]
        if jefe * 12 > tope_anual + 0.005:
            cat_trabajo = categoria_para(jefe * 12)
        tope_trabajo = cat["topes"].get(cat_trabajo, 0) / 12 if cat_trabajo else 0.0
        diferencia = round(max(0.0, tope_trabajo - jefe), 2) if cat_trabajo else 0.0
        falta_facturar = round(max(0.0, tope_trabajo - total), 2) if cat_trabajo else 0.0
        aviso = ""
        if corresponde is None:
            aviso = "supera la categoría K: quedaría fuera del monotributo"
        elif ORDEN.index(corresponde) > ORDEN.index(mono["categoria"]):
            aviso = f"tendría que recategorizarse a {corresponde}"
        elif total > tope_anual / 12:
            aviso = "este mes supera el promedio mensual de su categoría"
        if cat_trabajo != mono["categoria"]:
            aviso = (f"lo de la empresa solo ya pasa la categoría {mono['categoria']}: recategorizar a {cat_trabajo}"
                     if cat_trabajo else "lo de la empresa solo ya supera la categoría K: quedaría fuera del monotributo")
        out.append({**mono, "reg": reg, "total": total, "cat_trabajo": cat_trabajo, "tope_trabajo": round(tope_trabajo, 2),
                    "diferencia": diferencia, "falta_facturar": falta_facturar, "tope_mensual": round(tope_anual / 12, 2),
                    "margen": round(tope_anual / 12 - total, 2), "acumulado": acum, "meses_registrados": len(meses),
                    "anualizado": anualizado, "tope_anual": tope_anual, "corresponde": corresponde, "aviso": aviso})
    return out


def facturas(cuit: str, periodo: str, razon_social: str = "") -> list[dict]:
    """Las facturas a emitir del mes, con lo informado: a la empresa, a terceros y a consumidor final."""
    d = datos(cuit)
    out = []
    for mono in d["monotributistas"]:
        reg = (d["meses"].get(periodo) or {}).get(mono["cuit"])
        if not reg:
            continue
        if reg.get("jefe"):
            out.append({"monotributista": mono["nombre"], "cuit_monotributista": mono["cuit"], "receptor": razon_social or cuit,
                        "cuit_receptor": cuit, "concepto": reg.get("concepto_jefe") or "Por servicios prestados",
                        "importe": reg["jefe"]})
        for t in reg.get("terceros") or []:
            out.append({"monotributista": mono["nombre"], "cuit_monotributista": mono["cuit"], "receptor": t["nombre"],
                        "cuit_receptor": t["cuit"], "concepto": t["concepto"], "importe": t["importe"]})
        if reg.get("cf"):
            out.append({"monotributista": mono["nombre"], "cuit_monotributista": mono["cuit"], "receptor": "Consumidor final",
                        "cuit_receptor": "", "concepto": "", "importe": reg["cf"]})
    return out


# ---------------------------------------------------------------- importar el Excel que manda el cliente (29/11/2026)
MESES = {m: i + 1 for i, m in enumerate(("ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO", "JULIO", "AGOSTO",
                                          "SEPTIEMBRE", "OCTUBRE", "NOVIEMBRE", "DICIEMBRE"))}


def importar_excel(cuit: str, contenido: bytes, anio: int | None = None) -> dict:
    """Lee las dos planillas que usan los clientes:
    - la de Techsite: columnas MONOTRIBUTISTA / CUIT / puesto / ... / CATEGORIA ACTUAL → alta de cada uno;
    - la de Bianchi: bloques 'CATEGORIA X' + renglón nombre / CUIT / CUIT de la empresa / importe / concepto, y debajo los
      trabajos extra hasta 'TOTAL MES'; a la derecha la lista de empresas para facturas extras. Carga el alta, lo que pagó
      la empresa en el mes del título y los extras (como terceros a asignar). No pisa monotributistas ya cargados."""
    from io import BytesIO
    from datetime import date
    from openpyxl import load_workbook
    wb = load_workbook(BytesIO(contenido), data_only=True, read_only=True)
    d = datos(cuit)
    ya = {m["cuit"] for m in d["monotributistas"]}
    res = {"altas": 0, "meses": 0, "receptores": 0, "periodo": ""}
    for ws in wb.worksheets:
        filas = [list(r) for r in ws.iter_rows(values_only=True)]
        if not any(any(v is not None for v in r) for r in filas):
            continue
        # ¿planilla con encabezados (Techsite)?
        cab = next(((i, [str(v or "").strip().upper() for v in r]) for i, r in enumerate(filas[:10])
                    if any("MONOTRIBUTISTA" == str(v or "").strip().upper() for v in r)), None)
        if cab:
            i0, h = cab
            ix = {k: next((j for j, t in enumerate(h) if t.startswith(k)), None) for k in ("MONOTRIBUTISTA", "CUIT", "PUESTO", "CATEGORIA")}
            for r in filas[i0 + 1:]:
                cu = _cuit(r[ix["CUIT"]] if ix["CUIT"] is not None else "")
                if len(cu) != 11 or cu in ya:
                    continue
                cat = str(r[ix["CATEGORIA"]] if ix["CATEGORIA"] is not None else "").strip().upper()
                d["monotributistas"].append({"nombre": str(r[ix["MONOTRIBUTISTA"]]).strip().title(), "cuit": cu,
                                             "puesto": str(r[ix["PUESTO"]] or "").strip() if ix["PUESTO"] is not None else "",
                                             "categoria": cat if cat in ORDEN else "A", "actividad": ""})
                ya.add(cu)
                res["altas"] += 1
            continue
        # planilla por bloques (Bianchi)
        txt0 = " ".join(str(v or "") for v in filas[0]).upper()
        mes = next((n for m, n in MESES.items() if m in txt0), None) or next((n for m, n in MESES.items() if m in ws.title.upper()), None)
        if not mes:
            continue
        a = anio or (date.today().year if mes <= date.today().month else date.today().year - 1)
        per = f"{a:04d}-{mes:02d}"
        res["periodo"] = per
        rec = d.setdefault("receptores", [])
        cu_rec = {x["cuit"] for x in rec}
        ancho = max(len(r) for r in filas)
        filas = [r + [None] * (ancho + 6 - len(r)) for r in filas]
        # 09/12/2026 (planilla de Dani, noviembre): las columnas pueden estar corridas (un N.º de orden en la A).
        # c0 = columna donde dice "CATEGORIA X"; nombre en c0, CUIT en c0+1, CUIT de la empresa o concepto en c0+2,
        # importe en c0+3, concepto en c0+4. Lista de empresas: columnas "nombre" / "cuit" (antes I/J).
        c0 = next((j for r in filas for j, v in enumerate(r) if re.match(r"CATEGOR[IÍ]A\s+[A-K]\b", str(v or "").strip().upper())), 0)
        cn = next((j for r in filas[:4] for j, v in enumerate(r[:-1]) if str(v or "").strip().lower() == "nombre"
                   and str(r[j + 1] or "").strip().lower() == "cuit"), 8)
        for r in filas:
            if len(_cuit(r[cn + 1])) == 11 and r[cn] and _cuit(r[cn + 1]) not in cu_rec:
                rec.append({"nombre": str(r[cn]).strip(), "cuit": _cuit(r[cn + 1])})
                cu_rec.add(_cuit(r[cn + 1]))
                res["receptores"] += 1
        nombre_rec = {x["cuit"]: x["nombre"] for x in rec}
        cat, actual, bloque = "", None, []

        def cerrar():
            # los trabajos extra sin CUIT van a la empresa que figura en el bloque (si hay una sola)
            if actual is None:
                return
            ruts = list(dict.fromkeys(c for c in bloque if c and c != cuit))
            for t in actual["terceros"]:
                if not t["cuit"] and len(ruts) == 1:
                    t["cuit"], t["nombre"] = ruts[0], nombre_rec.get(ruts[0], ruts[0])

        for r in filas:
            a0 = str(r[c0] or "").strip().upper()
            m = re.match(r"CATEGOR[IÍ]A\s+([A-K])\b", a0)
            if m:
                cerrar()
                cat, actual, bloque = m.group(1), None, []
                ca = next((re.search(r"CAT\.\s*ACT\.\s*([A-K])", str(v or "").upper()) for v in r if "CAT. ACT" in str(v or "").upper()), None)
                cat = ca.group(1) if ca else cat
                continue
            nom, cu_col, emp, imp_col, conc = r[c0], r[c0 + 1], r[c0 + 2], r[c0 + 3], r[c0 + 4]
            if nom and not str(nom).strip().upper().startswith("CATEGOR") and len(_cuit(cu_col)) == 11:
                cerrar()
                cu = _cuit(cu_col)
                if cu not in ya:
                    d["monotributistas"].append({"nombre": str(nom).strip().title(), "cuit": cu, "puesto": "",
                                                 "categoria": cat or "A", "actividad": ""})
                    ya.add(cu)
                    res["altas"] += 1
                actual, bloque = {"jefe": 0.0, "concepto_jefe": "", "terceros": [], "cf": 0.0}, []
                d["meses"].setdefault(per, {})[cu] = actual
                res["meses"] += 1
            elif actual is not None and len(_cuit(cu_col)) == 11:
                bloque.append(_cuit(cu_col))          # empresa del trabajo extra (puede venir en otro renglón)
            if actual is None:
                continue
            if "TOTAL MES" in str(emp or "").upper():
                cerrar()
                actual = None
                continue
            imp = imp_col if isinstance(imp_col, (int, float)) else 0
            if not imp:
                continue
            if _cuit(emp) == cuit:
                actual["jefe"] = round(actual["jefe"] + float(imp), 2)
                actual["concepto_jefe"] = actual["concepto_jefe"] or str(conc or "").strip()[:120]
            else:
                c_t = _cuit(cu_col) if len(_cuit(cu_col)) == 11 and not nom else ""
                actual["terceros"].append({"cuit": c_t, "nombre": nombre_rec.get(c_t, "a asignar") if c_t else "a asignar",
                                           "concepto": str(emp or "").strip()[:120], "importe": round(float(imp), 2)})
        cerrar()
    guardar(cuit, d)
    return res
