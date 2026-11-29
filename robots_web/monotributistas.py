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
