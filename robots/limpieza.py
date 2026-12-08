"""Limpieza de la biblioteca mensual (Gaby, 08/12/2026): Mis Comprobantes, Portal IVA (Libro IVA) y DDJJ de IVA se
guardan mes a mes y se reutilizan; si falta espacio en el disco, se borra lo anterior a los últimos 12 meses.

Solo actúa con el disco por encima de UMBRAL. Nunca toca a un cliente al que todavía le falta el cruce APOC de 5 años o
el cruce histórico de percepciones (los dos usan los 5 años). Lo que se borra se anota en DATOS/_limpieza.log.
Uso: python -m robots.limpieza [--forzar] [--simular]
"""
from __future__ import annotations

import argparse
import glob
import os
import re
import shutil
from datetime import date, datetime

DATOS = os.environ.get("ROBOTS_DATOS", "/var/lib/robots/datos")
UMBRAL = 0.85
MESES = 12


def ocupado() -> float:
    u = shutil.disk_usage(DATOS)
    return u.used / u.total if u.total else 0.0


def _corte(hoy: date) -> str:
    m = hoy.year * 12 + hoy.month - 1 - MESES
    return f"{m // 12}-{m % 12 + 1:02d}"


def _necesita_5_anios(cuit: str) -> bool:
    if not os.path.exists(os.path.join(DATOS, cuit, "cruce_apoc", "resultado.json")):
        return True
    return not os.path.exists(os.path.join(DATOS, cuit, "percepciones_hist", "historico.json"))


def viejos(cuit: str, hoy: date | None = None) -> list[str]:
    corte = _corte(hoy or date.today())
    base = os.path.join(DATOS, cuit)
    out = []
    for d in glob.glob(os.path.join(base, "[0-9][0-9][0-9][0-9]-[0-9][0-9]")):          # Mis Comprobantes del mes
        if os.path.basename(d) < corte and os.path.isdir(d):
            out.append(d)
    for carpeta in ("libro_iva", "iva_ddjj"):
        for f in glob.glob(os.path.join(base, carpeta, "[0-9][0-9][0-9][0-9]-[0-9][0-9]*")):
            m = re.match(r"(\d{4}-\d{2})", os.path.basename(f))
            if m and m[1] < corte:
                out.append(f)
    return sorted(out)


def limpiar(forzar: bool = False, simular: bool = False, hoy: date | None = None) -> int:
    if not forzar and ocupado() < UMBRAL:
        print(f"Disco al {ocupado():.0%}: no hace falta limpiar (umbral {UMBRAL:.0%})")
        return 0
    n = 0
    log = []
    for base in sorted(glob.glob(os.path.join(DATOS, "[0-9]" * 11))):
        cuit = os.path.basename(base)
        if _necesita_5_anios(cuit):
            continue
        for r in viejos(cuit, hoy):
            log.append(r)
            n += 1
            if simular:
                continue
            if os.path.isdir(r):
                shutil.rmtree(r, ignore_errors=True)
            else:
                try:
                    os.remove(r)
                except OSError:
                    pass
    if log and not simular:
        with open(os.path.join(DATOS, "_limpieza.log"), "a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now():%Y-%m-%d %H:%M} borrados {n}:\n" + "\n".join(log) + "\n")
    print(f"{'Se borrarían' if simular else 'Borrados'} {n} archivo(s)/carpeta(s) anteriores a los últimos {MESES} meses")
    return n


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--forzar", action="store_true", help="limpiar aunque haya espacio")
    ap.add_argument("--simular", action="store_true", help="solo mostrar qué se borraría")
    a = ap.parse_args()
    limpiar(a.forzar, a.simular)
