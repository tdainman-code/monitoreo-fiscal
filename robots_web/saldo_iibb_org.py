"""Saldo a favor de Ingresos Brutos: el del ORGANISMO contra el de la DDJJ (Gaby, 15/12/2026, caso Gamparts).

El saldo que vale es el del organismo: ARBA desde la cuenta corriente de Autogestión (robot_arba_dfe,
cuenta.saldo_favor_total, con marca de juicios) y AGIP desde la Cuenta Corriente Tributaria (robot_agip, cct.saldo_favor).
La DDJJ (SIFERE CM03 o DJ local de ARBA) puede arrastrar un saldo que el organismo ya compensó o imputó.

comparar(cuit) -> filas por jurisdicción con: ddjj, organismo, diferencia, estado y texto.
Estados: "coincide", "no_coincide", "sin_clave" (no hay lectura del organismo), "no_anda" (la lectura falló),
"sin_portal" (jurisdicción de Convenio sin portal relevado: queda el de la DDJJ "sin verificar en el organismo").
"""
from __future__ import annotations

import glob
import json
import os

from . import datos

TOLERANCIA_PESOS = 25_000.0
TOLERANCIA_PCT = 0.02
ORGANISMOS = {"902": ("ARBA", "ARBA"), "901": ("AGIP", "AGIP")}      # jurisdicción -> (nombre, organismo de la clave)
ROBOT = {"902": "arba_dfe", "901": "agip"}


def difiere(ddjj: float, org: float) -> bool:
    """Gaby 15/12/2026: no coinciden si la diferencia pasa los $25.000 o el 2 % (Gun Part: DDJJ 7.668.510,62 contra AGIP
    7.607.700,98: $60.809 de diferencia, 0,8 % → no coincide). Menos de $1.000 nunca es diferencia (redondeos)."""
    dif = abs(ddjj - org)
    if dif < 1000:
        return False
    return dif > TOLERANCIA_PESOS or dif > TOLERANCIA_PCT * max(abs(ddjj), abs(org))


def _leer(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError, TypeError):
        return None


def _ultimo(patron):
    r = sorted(glob.glob(patron))
    return r[-1] if r else None


def _pesos(x: float) -> str:
    return f"$ {x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _ddjj(cuit: str) -> tuple[dict, str]:
    """{jurisdicción: saldo a favor} de la última DDJJ: SIFERE (CM03) o, si no tiene, la DJ local de ARBA."""
    base = os.path.join(datos.DATOS, cuit)
    out, fuente = {}, ""
    r = _ultimo(os.path.join(base, "sifere", "[0-9][0-9][0-9][0-9]-[0-9][0-9].json"))
    sif = _leer(r) if r else None
    if sif:
        per = os.path.basename(r)[:7]
        for j, v in (sif.get("jurisdicciones") or {}).items():
            fav = ((v or {}).get("liquidacion") or {}).get("favor_contribuyente")
            if fav is not None:
                out[j] = float(fav)
        fuente = f"SIFERE (CM03) {per}"
    if "902" not in out:
        r = _ultimo(os.path.join(base, "arba", "[0-9][0-9][0-9][0-9]-[0-9][0-9].json"))
        arba = _leer(r) if r else None
        if arba and arba.get("saldo_favor") is not None:
            out["902"] = float(arba["saldo_favor"])
            fuente = (fuente + " · " if fuente else "") + f"DJ ARBA {os.path.basename(r)[:7]}"
    return out, fuente


def _organismo(cuit: str, jur: str) -> dict:
    base = os.path.join(datos.DATOS, cuit)
    if jur == "902":
        r = _leer(_ultimo(os.path.join(base, "arba_dfe", "[0-9]*", "resultado.json")) or "")
        c = (r or {}).get("cuenta") or {}
        if c.get("saldo_favor_total") is not None:
            return {"saldo": float(c["saldo_favor_total"]), "juicios": bool(c.get("juicios")), "fecha": r.get("fecha", "")}
    elif jur == "901":
        r = _leer(_ultimo(os.path.join(base, "agip", "[0-9]*", "resultado.json")) or "")
        c = (r or {}).get("cct") or {}
        if c.get("saldo_favor") is not None or c.get("saldo_deudor") is not None:
            return {"saldo": float(c.get("saldo_favor") or 0.0), "juicios": False, "fecha": (r or {}).get("fecha", "")}
    return {}


def _error(cuit: str, jur: str) -> str:
    r = _ultimo(os.path.join(datos.DATOS, cuit, "corrida_todo_*.json"))
    err = ((_leer(r) if r else None) or {}).get("errores") or {}
    return str(err.get(ROBOT.get(jur, "")) or "")


def comparar(cuit: str) -> dict:
    dj, fuente = _ddjj(cuit)
    filas = []
    jurs = set(dj)
    for j in ORGANISMOS:                               # aunque la DDJJ no tenga saldo, el organismo puede tenerlo
        if _organismo(cuit, j).get("saldo"):
            jurs.add(j)
    for j in sorted(jurs):
        nombre = datos_jur(j)
        d = dj.get(j)
        if j not in ORGANISMOS:
            if d:
                filas.append({"jur": j, "nombre": nombre, "ddjj": d, "organismo": None, "diferencia": None,
                              "estado": "sin_portal", "texto": "sin verificar en el organismo (portal no relevado)"})
            continue
        o = _organismo(cuit, j)
        if not o:
            err = _error(cuit, j)
            if not d:
                continue
            filas.append({"jur": j, "nombre": nombre, "ddjj": d, "organismo": None, "diferencia": None,
                          "estado": "no_anda" if err else "sin_clave", "organismo_clave": ORGANISMOS[j][1],
                          "texto": (f"No anda la clave de {ORGANISMOS[j][0]} ({err[:120]})" if err
                                    else f"Sin lectura de {ORGANISMOS[j][0]}: ¿falta cargar la clave?")
                                   + " · el saldo de la DDJJ queda sin verificar en el organismo"})
            continue
        d0, o0 = d or 0.0, o["saldo"]
        dif = round(d0 - o0, 2)
        ok = not difiere(d0, o0)
        texto = "coincide" if ok else (
            f"El saldo a favor de la DDJJ ({_pesos(d0)}) no coincide con el del organismo ({_pesos(o0)}). Si el "
            "organismo compensó o imputó ese saldo, la DDJJ lo está arrastrando mal: corregir en la próxima DDJJ.")
        if o.get("juicios"):
            texto += " Hay deuda en juicio en ARBA."
        filas.append({"jur": j, "nombre": nombre, "ddjj": d, "organismo": o0, "diferencia": dif, "juicios": o.get("juicios"),
                      "estado": "coincide" if ok else "no_coincide", "fecha_organismo": o.get("fecha", ""), "texto": texto})
    return {"filas": filas, "fuente_ddjj": fuente}


def datos_jur(j: str) -> str:
    from .biblioteca import JUR_NOMBRE
    return JUR_NOMBRE.get(j, j)


def avisos(cuit: str) -> list[dict]:
    """Para las revisiones del encargado: saldos que no coinciden y claves que faltan o no andan."""
    out = []
    for f in comparar(cuit)["filas"]:
        if f["estado"] == "no_coincide":
            out.append({"tema": f"IIBB {f['nombre']}: saldo a favor DDJJ ≠ organismo", "texto": f["texto"],
                        "clave": f"iibbsaldo:{cuit}:{f['jur']}:{round(f['ddjj'] or 0)}:{round(f['organismo'] or 0)}"})
        elif f["estado"] in ("sin_clave", "no_anda"):
            out.append({"tema": f"IIBB {f['nombre']}: cargar la clave", "texto": f["texto"],
                        "clave": f"iibbclave:{cuit}:{f['jur']}:{f['estado']}"})
    return out
