"""COMARB · SIFERE Web Consultas · SIRCAR: retenciones y percepciones de IIBB informadas por los agentes.

Mostrado por Gabriel el 10/12/2026 (un cliente de Convenio):
  menú DEDUCCIONES -> SIRCAR -> Retenciones / Percepciones
  srcRetencion.do?method=retencion|percepcion&juris=903&cuitAgente=&mesDesde=09&anioDesde=2024&mesHasta=12&anioHasta=2026
  tabla "Retenciones del Contribuyente" / "Percepciones del Contribuyente":
    Agente | Mes/Año | DDJJ | Rect | Nro Comprob | Tipo Comprob | (Letra Comprob) | Régimen | Monto Sujeto | Alícuota |
    Monto Retenido / Monto Percibido | Fecha Retención / Fecha Percepción | Tipo Op | (Fecha Constancia) | Nro Const |
    Nro Const Orig        (+ fila Total; "No se encontró nada que mostrar." si no hay)
Es lo que le HICIERON (lo que informaron los agentes), para conciliar contra lo TOMADO en cada DDJJ CM03.
Se consulta por jurisdicción (las del cliente) y por rango de meses. Solo consulta.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date
from urllib.parse import urljoin

from . import arca
from .lector_situacion import importe

DATOS = os.environ.get("ROBOTS_DATOS", "/var/lib/robots/datos")
JS_FILAS = """() => [...document.querySelectorAll('table')].map(t =>
    [...t.rows].map(r => [...r.cells].map(c => c.textContent.replace(/\\s+/g, ' ').trim())))"""


def leer_tabla(tablas: list[list[list[str]]]) -> list[dict]:
    for t in tablas:
        if not t or not any("Agente" == c for c in t[0]) or not any(re.match(r"Monto (Retenido|Percibido)", c) for c in t[0]):
            continue
        enc = [c.lower() for c in t[0]]

        def col(*pal):
            return next((i for i, c in enumerate(enc) if all(p in c for p in pal)), None)
        i = {"agente": col("agente"), "mes": col("mes"), "ddjj": col("ddjj"), "rect": col("rect"),
             "comprobante": col("nro comprob"), "tipo": col("tipo comprob"), "letra": col("letra"), "regimen": col("r", "gimen"),
             "sujeto": col("monto sujeto"), "alicuota": col("al", "cuota"), "importe": col("monto", "reten") if col("monto", "reten") is not None else col("monto", "perci"),
             "fecha": col("fecha reten") if col("fecha reten") is not None else col("fecha perc"), "const": col("nro const"),
             "const_orig": col("const orig")}
        out = []
        for r in t[1:]:
            ag = r[i["agente"]] if i["agente"] is not None and len(r) > i["agente"] else ""
            m = re.match(r"(\d{2}-?\d{8}-?\d)\s*-?\s*(.*)", ag)
            if not m:
                continue
            g = lambda k: (r[i[k]] if i[k] is not None and len(r) > i[k] else "")
            out.append({"cuit_agente": re.sub(r"\D", "", m[1]), "agente": m[2].strip(), "mes": g("mes"), "ddjj": g("ddjj"),
                        "rect": g("rect"), "comprobante": g("comprobante"), "tipo": g("tipo"), "letra": g("letra"),
                        "regimen": g("regimen"), "monto_sujeto": importe(g("sujeto")) or 0.0, "alicuota": g("alicuota"),
                        "importe": importe(g("importe")) or 0.0, "fecha": g("fecha"), "constancia": g("const"),
                        "constancia_orig": g("const_orig")})
        return out
    return []


def leer(page, cuit: str, ir, jurs: list[str], meses: int = 36, hoy: date | None = None) -> str:
    """ir(url): navega dentro de SIFERE Web Consultas. Guarda DATOS/<cuit>/sircar/<fecha>.json."""
    hoy = hoy or date.today()
    pers = arca.periodos_ultimos(meses)
    d0, d1 = pers[0], pers[-1]
    base = re.match(r"(https?://[^/]+/siferewebconsultas/)", page.url)
    base = base[1] if base else "https://app1.comarb.gob.ar/siferewebconsultas/"
    res = {"desde": d0, "hasta": d1, "retenciones": {}, "percepciones": {}, "errores": {}}
    for j in jurs:
        for tipo, metodo in (("retenciones", "retencion"), ("percepciones", "percepcion")):
            try:
                ir(urljoin(base, f"srcRetencion.do?method={metodo}&juris={j}&cuitAgente=&mesDesde={d0[5:]}&anioDesde={d0[:4]}"
                                 f"&mesHasta={d1[5:]}&anioHasta={d1[:4]}"))
                texto = page.inner_text("body")
                if cuit not in re.sub(r"\D", "", texto[:3000]):
                    raise arca.CuitEquivocado(f"SIRCAR: la pantalla no muestra el CUIT {arca.cuit_fmt(cuit)}")
                filas = leer_tabla(page.evaluate(JS_FILAS))
                if filas:
                    res[tipo][j] = filas
            except arca.CuitEquivocado:
                raise
            except Exception as e:
                res["errores"][f"{tipo}_{j}"] = f"{type(e).__name__}: {str(e).splitlines()[0][:120]}"
            arca.pausa(0.8, 1.5)
    carpeta = os.path.join(DATOS, cuit, "sircar")
    os.makedirs(carpeta, exist_ok=True)
    with open(os.path.join(carpeta, f"{hoy.isoformat()}.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    nr = sum(len(v) for v in res["retenciones"].values())
    npc = sum(len(v) for v in res["percepciones"].values())
    return f"OK SIRCAR {d0} a {d1}: {nr} retención(es), {npc} percepción(es)" + (f", {len(res['errores'])} error(es)" if res["errores"] else "")
