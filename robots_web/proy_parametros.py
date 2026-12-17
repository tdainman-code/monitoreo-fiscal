"""Proyección de IVA · carga de los parámetros de objetivo por cliente desde un Excel (Gaby, 17/12/2026).

Columnas: Cliente | Parámetro (en cualquier hoja). El parámetro puede ser:
  - un número → IVA a pagar fijo del mes;
  - «30% de la venta del mes» → diferencia neta (ventas − compras, gravado + exento) = 30 % de las ventas netas;
  - «lo mínimo para pagar sueldos y cargas y IIBB» → diferencia neta = sueldos + cargas + IIBB del mes anterior.
Los clientes se buscan por nombre entre los del Monitoreo; los que no se encuentran o son dudosos se muestran para
elegirlos a mano antes de guardar.
"""
from __future__ import annotations

import difflib
import io
import re
import unicodedata

FORMAS = r"\b(S\.?\s?A\.?\s?S?|S\.?\s?R\.?\s?L|SAS|SRL|SA|SAIC|SACIF|SOCIEDAD DE HECHO|SH|LTDA|LIMITADA)\b\.?"


def norma(t: str) -> str:
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().upper()
    t = re.sub(r"\(.*?\)", " ", t)
    t = re.sub(FORMAS, " ", t)
    t = re.sub(r"[^A-Z0-9 ]", " ", t)
    return " ".join(t.split())


def regla(valor) -> dict | None:
    if valor is None or str(valor).strip() == "":
        return None
    if isinstance(valor, (int, float)):
        return {"tipo": "fijo", "valor": float(valor)}
    t = str(valor).strip()
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*%", t)
    if m and re.search(r"vent", t, re.I):
        return {"tipo": "pct_venta", "valor": float(m[1].replace(",", "."))}
    if re.search(r"sueldo|carga|iibb", t, re.I):
        return {"tipo": "costos", "valor": None}
    n = re.sub(r"[^\d,.-]", "", t)
    if n:
        n = n.replace(".", "").replace(",", ".") if ("," in n or re.fullmatch(r"\d{1,3}(\.\d{3})+", n)) else n
        try:
            return {"tipo": "fijo", "valor": float(n)}
        except ValueError:
            pass
    return {"tipo": "?", "valor": None, "texto": t}


def buscar(nombre: str, clientes: list[dict]) -> tuple[list[dict], str]:
    """(candidatos, cómo): un solo candidato = encontrado; varios = dudoso; ninguno = no encontrado."""
    n = norma(nombre)
    if not n:
        return [], "vacío"
    idx = [(c, norma(c.get("razon_social") or "")) for c in clientes]
    exactos = [c for c, k in idx if k == n]
    if exactos:
        return exactos, "exacto"
    tok = set(n.split())
    cont = [c for c, k in idx if k and (tok <= set(k.split()) or set(k.split()) <= tok)]
    if len(cont) == 1:
        return cont, "contiene"
    ratios = sorted(((difflib.SequenceMatcher(None, n, k).ratio(), c) for c, k in idx if k), key=lambda x: -x[0])
    buenos = [c for r, c in ratios if r >= 0.86]
    if len(buenos) == 1:
        return buenos, "parecido"
    if cont or buenos:
        return (cont or buenos)[:5], "dudoso"
    return [c for r, c in ratios[:3] if r >= 0.6], "no encontrado"


def leer(contenido: bytes, clientes: list[dict]) -> list[dict]:
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(contenido), data_only=True, read_only=True)
    out = []
    for ws in wb.worksheets:
        filas = [list(r) for r in ws.iter_rows(values_only=True)]
        if not filas:
            continue
        cab = [str(c or "").strip().lower() for c in filas[0]]
        i_c = next((i for i, c in enumerate(cab) if c.startswith("client")), 0)
        i_p = next((i for i, c in enumerate(cab) if c.startswith("par")), 1)
        for f in filas[1:]:
            if len(f) <= max(i_c, i_p) or not f[i_c]:
                continue
            r = regla(f[i_p])
            if not r:
                continue
            cands, como = buscar(str(f[i_c]), clientes)
            out.append({"nombre": str(f[i_c]).strip(), "parametro": f[i_p], "regla": r, "como": como,
                        "candidatos": [{"cuit": c["cuit"], "razon_social": c.get("razon_social") or c["cuit"]} for c in cands],
                        "cuit": cands[0]["cuit"] if len(cands) == 1 and como in ("exacto", "contiene", "parecido") else ""})
    return out
