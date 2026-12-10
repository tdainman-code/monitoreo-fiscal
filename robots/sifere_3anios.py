"""Corrida especial (Gaby, 10/12/2026): Convenio Multilateral de los últimos 3 años de cada cliente.

Lee en SIFERE Web Consultas, mes por mes, las DDJJ mensuales (CM03) de los últimos 36 meses con la liquidación de cada
jurisdicción: impuesto determinado, saldo a favor anterior, retenciones, recaudaciones bancarias (SIRCREB),
percepciones y percepciones aduaneras tomadas, y lo que quedó a favor o a pagar. Todo queda en la Biblioteca del cliente
(DATOS/<cuit>/sifere/<periodo>.json), con el detalle de cada retención y percepción tomada; además
SIRCREB de los 36 meses y SIRCAR (lo que informaron los agentes, DATOS/<cuit>/sircar/) para comparar alícuotas, conciliar retenciones/percepciones y armar el ranking de
saldos a favor de Ingresos Brutos. Es el mismo robot de SIFERE de todos los meses, con 36 meses en vez de 12; lo ya
bajado no se vuelve a bajar. Corre una vez por cliente (marca _tres_anios.json), de noche y de a tandas.
"""
from __future__ import annotations

import datetime as dt
import glob
import json
import os

from . import arca, robot_sifere

DATOS = robot_sifere.DATOS
MESES = 36


def _marca(cuit: str) -> str:
    return os.path.join(DATOS, cuit, "sifere", "_tres_anios.json")


def hecho(cuit: str) -> bool:
    return os.path.exists(_marca(cuit))


def es_convenio(cuit: str) -> bool:
    """Ya tiene alguna DDJJ de Convenio leída por el robot de SIFERE."""
    return bool(glob.glob(os.path.join(DATOS, cuit, "sifere", "[0-9][0-9][0-9][0-9]-[0-9][0-9].json")))


def pendientes(cuits: list[str]) -> list[str]:
    return [c for c in cuits if es_convenio(c) and not hecho(c)]


def correr(cuit, periodo, usuario, clave, metodo="Directo", visible=False, **_):
    periodos = arca.periodos_ultimos(MESES)
    r = robot_sifere.correr(cuit, None, usuario, clave, metodo, visible, periodos=periodos, tres_anios=True)
    est = r.get("periodos") or {}
    faltan = [p for p in periodos if p not in est or str(est[p]).startswith("sin dato")]
    if not faltan:
        os.makedirs(os.path.dirname(_marca(cuit)), exist_ok=True)
        with open(_marca(cuit), "w", encoding="utf-8") as f:
            json.dump({"fecha": dt.date.today().isoformat(), "meses": est}, f, ensure_ascii=False)
    r["sifere_3anios"] = ("OK " if not faltan else f"faltan {len(faltan)} mes(es); ") + \
        f"{sum(1 for v in est.values() if v not in ('no presentada',) and not str(v).startswith('sin dato'))} DDJJ de Convenio"
    return r
