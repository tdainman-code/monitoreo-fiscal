"""Sueldos · control mensual de cargas sociales (13/12/2026; pendientes del 12/12: "primero controla, no liquida").

Etapa 1, con lo que el Monitoreo ya baja de cada cliente:
  · F.931 de cada mes (robot_f931 -> DATOS/<cuit>/f931/AAAA-MM.json, secuencia vigente)
  · pagos de Cuentas Tributarias (robot_pagos_sct -> DATOS/<cuit>/pagos_sct/AAAA-MM-DD.json)
Controles por mes: F.931 que falta presentar (o un hueco en el medio), rectificativas, empleados que cambian, sueldo
promedio que cae sin que cambie la nómina, no remunerativo alto, diferencia SIPA/No SIPA del propio formulario y
pagos de seguridad social que no alcanzan a lo declarado.
Próximas etapas (falta material): lector del TXT del Libro de Sueldos Digital y la conexión con Onvio.
Solo lee: no genera ni presenta nada.
"""
from __future__ import annotations

import datetime as dt
import glob
import json
import os
import re

from . import datos

DIA_VENCE = 13                # el F.931 vence alrededor del 9 al 13 del mes siguiente según el CUIT
CAIDA_PROMEDIO = 0.25         # alerta si el sueldo promedio cae más de 25 % contra los 3 meses anteriores
NO_REM_ALTO = 0.30            # alerta si lo no remunerativo pasa el 30 % del total
PAGO_MINIMO = 0.90            # alerta si los pagos de seguridad social cubren menos del 90 % de lo declarado
# Impuestos de seguridad social en Cuentas Tributarias: aportes y contribuciones SS y OS, ART, seguro de vida, RENATRE
IMPUESTOS_SS = re.compile(r"^\s*0*(301|302|351|352|312|028|28|360|270)\b")


BASE = os.path.join(os.environ.get("ROBOTS_WEB_DATOS", "/var/lib/robots-web"), "sueldos")


def socios(cuit: str) -> list[str]:
    """CUIL de los socios del cliente (Gaby, 13/12/2026: "los socios no tributan cargas sociales")."""
    return list((_leer(os.path.join(BASE, f"{cuit}.json")) or {}).get("socios") or [])


def marcar_socio(cuit: str, cuil: str, es: bool, por: str) -> None:
    if not re.fullmatch(r"\d{11}", cuit or "") or not re.fullmatch(r"\d{11}", cuil or ""):
        raise ValueError("CUIT o CUIL inválido")
    d = _leer(os.path.join(BASE, f"{cuit}.json")) or {}
    ls = [x for x in d.get("socios") or [] if x != cuil] + ([cuil] if es else [])
    d.update({"socios": sorted(ls), "modificado": dt.datetime.now().isoformat(timespec="seconds"), "por": por})
    os.makedirs(BASE, exist_ok=True)
    with open(os.path.join(BASE, f"{cuit}.json.tmp"), "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=1)
    os.replace(os.path.join(BASE, f"{cuit}.json.tmp"), os.path.join(BASE, f"{cuit}.json"))


def _leer(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _per(a: int, m: int, delta: int = 0) -> str:
    t = a * 12 + (m - 1) + delta
    return f"{t // 12}-{t % 12 + 1:02d}"


def f931(cuit: str) -> dict[str, dict]:
    try:
        from . import asientos
        return asientos.f931_con_manual(cuit)
    except Exception:
        out = {}
        for r in glob.glob(os.path.join(datos.DATOS, cuit, "f931", "????-??.json")):
            d = _leer(r)
            if isinstance(d, dict):
                out[os.path.basename(r)[:7]] = d
        return out


def pagos_ss(cuit: str) -> tuple[dict[str, float], str]:
    """Pagos de seguridad social por período (AAAA-MM) del último archivo de pagos bajado, y desde qué fecha cubre."""
    rutas = sorted(glob.glob(os.path.join(datos.DATOS, cuit, "pagos_sct", "????-??-??.json")))
    if not rutas:
        return {}, ""
    d = _leer(rutas[-1]) or {}
    out: dict[str, float] = {}
    for p in d.get("pagos") or []:
        if not IMPUESTOS_SS.match(str(p.get("impuesto") or "")):
            continue
        per = re.sub(r"\D", "", str(p.get("periodo") or ""))
        if len(per) >= 6:
            k = f"{per[:4]}-{per[4:6]}"
            out[k] = round(out.get(k, 0.0) + float(p.get("importe") or 0), 2)
    return out, d.get("desde") or ""


def _n(d: dict, k: str) -> float:
    try:
        return float(d.get(k) or 0)
    except (TypeError, ValueError):
        return 0.0


def control(cuit: str, hoy: dt.date | None = None, meses: int = 12) -> dict:
    hoy = hoy or dt.date.today()
    fs = f931(cuit)
    pagos, pagos_desde = pagos_ss(cuit)
    pers = [_per(hoy.year, hoy.month, -k) for k in range(meses, 0, -1)]       # del más viejo al último cerrado
    con_dato = [p for p in pers if p in fs]
    filas, alertas_tot = [], 0
    previas: list[dict] = []
    for per in pers:
        d = fs.get(per)
        al: list[str] = []
        fila = {"periodo": per, "presentado": bool(d)}
        a_, m_ = int(per[:4]), int(per[5:])
        vence = dt.date(a_ + (m_ == 12), m_ % 12 + 1, DIA_VENCE)
        if not d:
            if con_dato and con_dato[0] < per < con_dato[-1]:
                al.append("no hay F.931 de este mes (hueco entre meses presentados)")
            elif con_dato and per > con_dato[-1] and hoy > vence:
                al.append(f"F.931 sin presentar (venció alrededor del {vence:%d/%m})")
            fila["alertas"] = al
            alertas_tot += len(al)
            filas.append(fila)
            continue
        emp = int(d.get("Empleados") or 0)
        rem = _n(d, "Remuneración total (con no remunerativos)")
        nrem = _n(d, "No remunerativo")
        aportes = _n(d, "Total aportes (retenidos al empleado)")
        cargas = _n(d, "TOTAL CARGAS SOCIALES")
        prom = rem / emp if emp else 0.0
        fila.update({"secuencia": int(d.get("Secuencia") or 0), "empleados": emp, "remuneracion": round(rem, 2),
                     "no_remunerativo": round(nrem, 2), "promedio": round(prom, 2), "aportes": round(aportes, 2),
                     "cargas": round(cargas, 2), "declarado": round(aportes + cargas, 2), "manual": d.get("Carga manual")})
        if fila["secuencia"] >= 2:
            al.append(f"{fila['secuencia']} rectificativas")
        ant = [x for x in previas[-3:] if x.get("presentado")]
        if ant:
            e_ant = ant[-1].get("empleados") or 0
            if e_ant and emp != e_ant:
                al.append(f"empleados: {e_ant} → {emp} (ver altas y bajas)")
            proms = [x["promedio"] for x in ant if x.get("promedio")]
            if proms and prom and emp == e_ant:
                p3 = sum(proms) / len(proms)
                if prom < p3 * (1 - CAIDA_PROMEDIO):
                    al.append(f"el sueldo promedio cayó {1 - prom / p3:.0%} con la misma nómina".replace("%", " %"))
        if rem and nrem / rem > NO_REM_ALTO:
            al.append(f"no remunerativo alto: {nrem / rem:.0%} del total".replace("%", " %"))
        ctrl = str(d.get("Control SIPA+NoSIPA") or "OK")
        if ctrl != "OK":
            al.append(f"el F.931 no cierra: SIPA + No SIPA ({ctrl.lower()})")
        if d.get("Aviso"):
            al.append(str(d["Aviso"]))
        pag = pagos.get(per)
        fila["pagado"] = pag
        if pagos_desde and pagos_desde <= vence.isoformat() and hoy > vence + dt.timedelta(days=3) and fila["declarado"] > 0:
            if not pag:
                al.append("sin pagos de seguridad social para este período en Cuentas Tributarias")
            elif pag < fila["declarado"] * PAGO_MINIMO:
                al.append(f"pagado {pag:,.0f} contra {fila['declarado']:,.0f} declarado".replace(",", "."))
        fila["alertas"] = al
        alertas_tot += len(al)
        filas.append(fila)
        previas.append(fila)
    return {"cuit": cuit, "meses": filas, "alertas": alertas_tot, "con_f931": bool(con_dato),
            "pagos_desde": pagos_desde, "ultimo": con_dato[-1] if con_dato else ""}


def clientes_con_sueldos() -> list[str]:
    return sorted({os.path.basename(os.path.dirname(os.path.dirname(r)))
                   for r in glob.glob(os.path.join(datos.DATOS, "*", "f931", "????-??.json"))})
