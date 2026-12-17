"""Análisis que la web calcula con lo que ya bajaron los robots (no entra a ningún organismo).

Traído de Radar fiscal (17/11/2026), con los mismos criterios por defecto que TributIA:
  - Relación débito/crédito de IVA de los últimos 12 meses: menos de 0,8 = Crítico, menos de 1,2 = Advertencia.
  - Proyección de IVA: tendencia lineal (mínimos cuadrados) del débito y del crédito, extendida un mes.
  - Resultado mensual:  Ventas netas − Compras netas − Sueldos netos − F.931 (aportes + contribuciones).
      Ventas y compras: neto gravado + exento + no gravado del Libro IVA (sin IVA). Ventas: además los comprobantes
      sin desglose (facturas C, alquileres de vivienda): la utilidad es TODO lo vendido sin IVA contra erogaciones. Las compras B/C
      (sin IVA discriminado) se toman por el total, igual que en la relación D/C del estudio.
      Sueldos netos: remuneración (Rem. 1 del F.931) menos aportes retenidos (ESTIMADO: el robot todavía no
      baja el Libro de Sueldos Digital). F.931: aportes + cargas sociales (contribuciones, ART, SCVO, RENATRE).
  - Deuda mínima: por debajo de $15.000 se considera "sin deuda" (redondeos, intereses chicos).

Fuentes (las deja el robot en DATOS/<cuit>/):
  libro_iva/AAAA-MM.json   (robot_libro_iva: ventas y compras de cada DJ presentada)
  f931/AAAA-MM.json        (robot_f931)
"""
from __future__ import annotations

import glob
import json
import os
import re
from datetime import date, timedelta

from . import datos

REGLAS = {
    "deuda_minima": 15_000.0,
    "ratio_critico": 0.8,
    "ratio_advertencia": 1.2,
    "meses": 12,
    "ventas_sin_iva_no_representativo": 0.30,   # 30% o más de las ventas sin IVA: el D/C no sirve como alerta
}
_PER = re.compile(r"^\d{4}-\d{2}$")


def _leer(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _meses(cuit: str, carpeta: str) -> dict[str, dict]:
    out = {}
    for ruta in glob.glob(os.path.join(datos.DATOS, cuit, carpeta, "*.json")):
        per = os.path.basename(ruta)[:-5]
        if _PER.match(per):
            d = _leer(ruta)
            if isinstance(d, dict):
                out[per] = d
    return out


def _hay_libro(cuit: str, per: str) -> bool:
    """17/12/2026: ¿está el Libro IVA (DDJJ presentada) de ese mes? Mira si existe el archivo, sin leer todos los meses."""
    return os.path.isfile(os.path.join(datos.DATOS, cuit, "libro_iva", f"{per}.json"))


DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def dia_de_corrida(cuit: str, monotributo: bool = False) -> str:
    """Cuándo le toca la corrida completa (lo asigna el robot en publico/grupos.json): inscriptos todas las semanas,
    monotributistas semana por medio (dos veces por mes)."""
    import datetime as _dt
    d = (_leer(os.path.join(datos.PUBLICO, "grupos.json")) or {}).get(cuit)
    if d is None:
        return "a asignar en la próxima corrida"
    if not isinstance(d, dict):
        d = {"dia": int(d), "semana": int(cuit[-1]) % 2}
    dia = DIAS[int(d["dia"])]
    plural = dia + "s" if dia in ("sábado", "domingo") else dia
    if not monotributo:
        return f"todos los {plural}"
    f = _dt.date.today()
    while not (f.weekday() == int(d["dia"]) and f.isocalendar()[1] % 2 == int(d.get("semana", 0))):
        f += _dt.timedelta(days=1)
    return f"{plural} por medio (dos veces por mes; próxima: {f.strftime('%d/%m')})"


def periodo_txt(p: str) -> str:
    meses = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
    try:
        a, m = p.split("-")
        return f"{meses[int(m) - 1]}-{a[2:]}"
    except (ValueError, IndexError):
        return p


def _pesos(v: float) -> str:
    t = f"{abs(v):,.0f}".replace(",", ".")
    return f"{'-' if v < 0 else ''}$ {t}"


def pct(v) -> str:
    if v is None:
        return "—"
    return f"{v * 100:.1f} %".replace(".", ",")


# ---------------------------------------------------------------- IVA
def iva_mensual(cuit: str) -> list[dict]:
    """[{periodo, debito, credito, saldo}] del más viejo al más nuevo (solo DJ presentadas)."""
    out = []
    for per, d in sorted(_meses(cuit, "libro_iva").items()):
        v, c = d.get("ventas") or {}, d.get("compras") or {}
        deb = _num(v.get("Total IVA"))
        cred = _num(c.get("Crédito fiscal computable") or c.get("Total IVA"))
        # 22/11/2026 (Gaby, Humaitá): ventas que no generan débito (exentas, no gravadas, alícuota 0%, sin desglose);
        # el D/C no las ve y da "crítico" a quien vende mucho sin IVA
        claves = ("Neto gravado 21%", "Neto gravado 10,5%", "Neto gravado 27%")
        if any(k in v for k in claves):
            con_iva = sum(_num(v.get(k)) for k in claves)
            cero = max(0.0, _num(v.get("Neto gravado total")) - con_iva)     # alícuota 0% o neto sin IVA
        else:                                    # resumen sin el detalle por alícuota: todo el neto se toma con IVA
            con_iva, cero = _num(v.get("Neto gravado total")), 0.0
        sin_iva = _num(v.get("Exento")) + _num(v.get("No gravado")) + ventas_sin_desglose(d) + cero
        out.append({"periodo": per, "debito": deb, "credito": cred, "saldo": deb - cred,
                    "ventas_con_iva": round(con_iva, 2), "ventas_sin_iva": round(sin_iva, 2)})
    return out


def iva_en_curso(cuit: str, hoy=None) -> list[dict]:
    """25/11/2026 (Tomás): cómo viene el IVA de los meses SIN DJ presentada (el mes en curso y el anterior), con lo que
    baja la corrida diaria de Mis Comprobantes. Provisorio: crédito = IVA de las facturas A recibidas (las B no se
    computan); débito = IVA de las A emitidas + el IVA contenido en las B emitidas (estimado al 21%)."""
    import datetime as _dt
    hoy = hoy or _dt.date.today()
    liva = _meses(cuit, "libro_iva")
    if not liva and not os.path.isdir(os.path.join(datos.DATOS, cuit, "libro_iva")):
        return []                                  # monotributo / sin Portal IVA: no corresponde
    ant = (hoy.replace(day=1) - _dt.timedelta(days=1)).strftime("%Y-%m")
    out = []
    for per in (ant, hoy.strftime("%Y-%m")):
        if per in liva:
            continue
        d = _leer(os.path.join(datos.DATOS, cuit, per, "resultado.json"))
        if not isinstance(d, dict):
            continue
        arch = d.get("archivos") or {}
        em = (arch.get("emitidos") or {}).get("resumen") or {}
        rc = (arch.get("recibidos") or {}).get("resumen") or {}
        b_emit = _num(em.get("Comprobantes B/C (sin IVA discriminado)"))
        deb = _num(em.get("Total IVA")) + round(b_emit * 21 / 121, 2)
        cred = _num(rc.get("Total IVA"))
        # 25/11/2026 (especificación de Gaby, parte 2): saldos del mes anterior y retenciones / percepciones del mes
        ant_iva = (_saldos_iva_anteriores(cuit, per) if _mes_anterior(per) in liva or _saldos_iva_ddjj(cuit, per)  # 17/12/2026
                   else {"saldo_tecnico": None, "sld": None, "periodo": "", "al": ""})
        ret = _retenciones_iva_mes(cuit, per)
        ano_ant = liva.get(f"{int(per[:4]) - 1}{per[4:]}") or {}
        vaa, caa = ano_ant.get("ventas") or {}, ano_ant.get("compras") or {}
        neto = deb - cred
        # retenciones y percepciones del mes: NO se restan (Tomás, 25/11/2026: en el mes en curso no aparecen todavía)
        estimado = neto - (ant_iva["saldo_tecnico"] or 0) - (ant_iva["sld"] or 0)
        out.append({"periodo": per, "al": d.get("fecha", ""), "debito": round(deb, 2), "credito": round(cred, 2),
                    "saldo_tecnico_ant": ant_iva["saldo_tecnico"], "sld_ant": ant_iva["sld"], "saldos_de": ant_iva["periodo"],
                    "saldos_al": ant_iva["al"], "retenciones": ret["importe"], "retenciones_al": ret["al"],
                    "estimado": round(estimado, 2),
                    "ano_anterior": ({"debito": _num(vaa.get("Total IVA")), "credito": _num(caa.get("Crédito fiscal computable")
                                      or caa.get("Total IVA")), "ventas": _num(vaa.get("Neto gravado total")) + _num(vaa.get("No gravado"))
                                      + _num(vaa.get("Exento")), "compras": _num(caa.get("Neto gravado total"))} if ano_ant else None),
                    "saldo": round(deb - cred, 2), "b_estimado": round(b_emit * 21 / 121, 2),
                    "ventas": round(_num(em.get("Neto gravado total")) + _num(em.get("No gravado")) + _num(em.get("Exento"))
                                    + b_emit / 1.21, 2),
                    "compras": round(_num(rc.get("Neto gravado total")) + _num(rc.get("No gravado")) + _num(rc.get("Exento")), 2),
                    "en_curso": per == hoy.strftime("%Y-%m")})
    return out


def _mes_anterior(per: str) -> str:
    a, m_ = int(per[:4]), int(per[5:7])
    return f"{a - (m_ == 1)}-{(m_ - 2) % 12 + 1:02d}"


def proyeccion_iva_mes(cuit: str, per: str, ajustes: list | None = None, _encadenar: bool = True,
                       _foto: dict | None = None) -> dict | None:
    """02/12/2026 (Gaby, solapa "Proyección de IVA"): resultado del IVA de un mes con lo que baja la corrida diaria de Mis
    Comprobantes, el saldo a favor de la DJ anterior (Cuentas Tributarias) y lo que carga el equipo a mano (IVA de tickets
    y de despachos de importación, que no están en Mis Comprobantes). None si no hay datos del mes."""
    d = _foto if _foto is not None else _leer(os.path.join(datos.DATOS, cuit, per, "resultado.json"))
    if not isinstance(d, dict):
        return None
    arch = d.get("archivos") or {}
    em = (arch.get("emitidos") or {}).get("resumen") or {}
    rc = (arch.get("recibidos") or {}).get("resumen") or {}
    b_emit = _num(em.get("Comprobantes B/C (sin IVA discriminado)"))
    deb_a, b_est, cred_a = _num(em.get("Total IVA")), round(b_emit * 21 / 121, 2), _num(rc.get("Total IVA"))
    aj = list(ajustes or [])
    deb_aj = round(sum(_num(a.get("importe")) for a in aj if a.get("lado") == "debito"), 2)
    cred_aj = round(sum(_num(a.get("importe")) for a in aj if a.get("lado") != "debito"), 2)
    deb, cred = round(deb_a + b_est + deb_aj, 2), round(cred_a + cred_aj, 2)
    # Gaby 02/12/2026: el saldo anterior se lee de la DDJJ de IVA del mes anterior (Portal IVA); Cuentas Tributarias
    # (que el robot lee en la corrida semanal) sirve para contrastarlo. Mientras no haya DDJJ leída, se usa Cuentas Tributarias.
    dj = _saldos_iva_ddjj(cuit, per)
    # 17/12/2026 (Gaby): nada de Cuentas Tributarias hasta que la DDJJ del mes anterior esté presentada (leída del Portal IVA
    # o en el Libro IVA presentado). Sin DDJJ presentada, el saldo anterior queda vacío (cero, con la marca).
    presentada_ant = bool(dj) or _hay_libro(cuit, _mes_anterior(per))
    sct = _saldos_iva_anteriores(cuit, per) if presentada_ant else {"saldo_tecnico": None, "sld": None, "periodo": "", "al": ""}
    ant = dj or sct
    fuente = "DDJJ" if dj else "Cuentas Tributarias"
    estimado = False
    # 17/12/2026 (Gaby): el saldo anterior se toma SOLO de una DDJJ presentada (Portal IVA o Cuentas Tributarias).
    # Ya no se arrastra la proyección del mes anterior si su DDJJ no está presentada: queda en cero, con la marca ⚠.
    st, sld = ant["saldo_tecnico"] or 0.0, ant["sld"] or 0.0
    diferencia_sct = None
    if dj and sct["saldo_tecnico"] is not None:
        dd = round((dj["saldo_tecnico"] or 0) + (dj["sld"] or 0) - (sct["saldo_tecnico"] or 0) - (sct["sld"] or 0), 2)
        if abs(dd) >= 1:
            diferencia_sct = {"importe": dd, "sct_tecnico": sct["saldo_tecnico"], "sct_sld": sct["sld"], "al": sct["al"]}
    resultado = round(deb - cred - st - sld, 2)
    return {"periodo": per, "corrida": d.get("fecha", ""), "debito_mc": round(deb_a, 2), "b_estimado": b_est,
            "credito_mc": round(cred_a, 2), "debito_ajustes": deb_aj, "credito_ajustes": cred_aj, "ajustes": aj,
            "debito": deb, "credito": cred, "iva": round(deb - cred, 2), "saldo_tecnico_ant": st, "sld_ant": sld,
            "saldo_ant_cargado": ant["saldo_tecnico"] is not None or ant["sld"] is not None,
            "saldo_ant_periodo": ant["periodo"], "saldo_ant_al": ant["al"],
            "saldo_ant_fuente": fuente, "saldo_ant_estimado": estimado, "diferencia_sct": diferencia_sct,
            "resultado": resultado,
            "dj_presentada": _hay_libro(cuit, per),
            # 17/12/2026 (Gaby): si la DDJJ del mes ANTERIOR ya está presentada (leída del Portal IVA), para la lista
            # 17/12/2026: netos (gravado + exento) para los objetivos por % de la venta o por costos
            "ventas_netas": round(_num(em.get("Neto gravado total")) + _num(em.get("Exento")) + b_emit / 1.21, 2),
            "compras_netas": round(_num(rc.get("Neto gravado total")) + _num(rc.get("Exento")), 2),
            "dj_anterior_periodo": _mes_anterior(per),
            "dj_anterior_presentada": presentada_ant}


def evolucion_proy_iva(cuit: str, per: str, ajustes: list | None = None, hist_db: list | None = None) -> list[dict]:
    """04/12/2026 (Gaby): evolución de la proyección de un mes: T-3 (3 días antes de fin de mes), T (fin de mes) y la
    última corrida. Cada punto es la proyección con los comprobantes que había a esa fecha (historial.json que deja
    cada corrida; si no, lo guardado al mirar la pantalla). Un punto que todavía no llegó (mes en curso) no aparece."""
    import calendar as _cal
    a, m = int(per[:4]), int(per[5:7])
    t = date(a, m, _cal.monthrange(a, m)[1])
    marcas = [("T-3", (t - timedelta(days=3)).isoformat()), ("T", t.isoformat())]
    fotos = sorted((h for h in (_leer(os.path.join(datos.DATOS, cuit, per, "historial.json")) or []) if isinstance(h, dict)),
                   key=lambda h: str(h.get("fecha") or ""))
    db = sorted((fe[:10], res) for fe, res in (hist_db or []) if fe)
    out = []
    for nom, lim in marcas:
        if date.today().isoformat() < lim:
            continue
        f_ = [h for h in fotos if str(h.get("fecha") or "")[:10] <= lim]
        pr = None
        if f_:
            try:
                pr = proyeccion_iva_mes(cuit, per, ajustes, _foto=f_[-1])
            except Exception:
                pr = None
        if pr:
            out.append({"marca": nom, "fecha": str(f_[-1].get("fecha"))[:10], "resultado": pr["resultado"], "fecha_t": lim})
            continue
        d_ = [x for x in db if x[0] <= lim]
        if d_:
            out.append({"marca": nom, "fecha": d_[-1][0], "resultado": d_[-1][1], "fecha_t": lim})
    actual = proyeccion_iva_mes(cuit, per, ajustes)
    if actual:
        out.append({"marca": "Última corrida", "fecha": str(actual.get("corrida") or "")[:10], "resultado": actual["resultado"]})
    return out


ALICUOTA_OBJETIVO = 0.21


def costos_mes(cuit: str, per: str) -> dict:
    """Sueldos + cargas sociales (F.931: remuneración + contribuciones) e IIBB determinado (SIFERE o ARBA) de un mes."""
    from . import asientos
    f = asientos.f931_con_manual(cuit).get(per)
    sueldos = cargas = None
    if f:
        sueldos = _num(f.get("Remuneración total (con no remunerativos)", f.get("Remuneración total (Rem. 1)")))
        cargas = _num(f.get("TOTAL CARGAS SOCIALES"))
    iibb, fuente_iibb = None, ""
    sf = _meses(cuit, "sifere").get(per)
    if sf:
        iibb = round(sum(_num((v or {}).get("determinado")) for v in (sf.get("jurisdicciones") or {}).values()), 2)
        fuente_iibb = "SIFERE"
    elif _meses(cuit, "arba").get(per):
        iibb, fuente_iibb = _num(_meses(cuit, "arba")[per].get("impuesto_determinado")), "ARBA"
    faltan = [n for n, v in (("F.931", sueldos), ("IIBB", iibb)) if v is None]
    total = round((sueldos or 0) + (cargas or 0) + (iibb or 0), 2)
    return {"periodo": per, "sueldos": sueldos, "cargas": cargas, "iibb": iibb, "fuente_iibb": fuente_iibb,
            "total": total, "faltan": faltan}


def objetivo_iva(cuit: str, per: str, p: dict, regla: dict | None) -> dict | None:
    """17/12/2026 (Gaby): objetivo del mes según la regla del cliente.
    fijo: IVA a pagar = monto. pct_venta: diferencia neta (ventas − compras, gravado + exento) = % de las ventas netas.
    costos: diferencia neta = sueldos + cargas + IIBB del mes anterior. En las dos últimas, IVA objetivo = diferencia × 21 %."""
    if not regla or not p:
        return None
    t, v = regla.get("tipo"), regla.get("valor")
    real = round(p["ventas_netas"] - p["compras_netas"], 2)
    o = {"tipo": t, "dif_neta_real": real, "dif_neta_objetivo": None, "iva_objetivo": None, "detalle": "", "faltan": []}
    if t == "fijo":
        o.update(iva_objetivo=float(v), detalle="IVA a pagar fijo")
    elif t == "pct_venta":
        dif = round(p["ventas_netas"] * float(v or 0) / 100, 2)
        o.update(dif_neta_objetivo=dif, iva_objetivo=round(dif * ALICUOTA_OBJETIVO, 2),
                 detalle=f"{float(v or 0):g} % de las ventas netas del mes")
    elif t == "costos":
        c = costos_mes(cuit, _mes_anterior(per))
        o.update(dif_neta_objetivo=c["total"], iva_objetivo=round(c["total"] * ALICUOTA_OBJETIVO, 2), costos=c,
                 faltan=c["faltan"], detalle=f"sueldos + cargas + IIBB de {periodo_txt(c['periodo'])}")
    else:
        return None
    o["dif_neta_falta"] = round(o["dif_neta_objetivo"] - real, 2) if o["dif_neta_objetivo"] is not None else None
    o["dif_iva"] = round(p["resultado"] - o["iva_objetivo"], 2) if o["iva_objetivo"] is not None else None
    return o


def _saldos_iva_ddjj(cuit: str, per: str) -> dict | None:
    """Saldo técnico y de libre disponibilidad que arrastra la DDJJ de IVA del mes anterior a 'per' (Portal IVA, F.2002),
    si el robot ya la leyó: DATOS/<cuit>/iva_ddjj/<AAAA-MM>.json {"saldo_tecnico", "sld", "presentada", "fecha"}."""
    a, m_ = int(per[:4]), int(per[5:7])
    ant = f"{a - (m_ == 1)}-{(m_ - 2) % 12 + 1:02d}"
    d = _leer(os.path.join(datos.DATOS, cuit, "iva_ddjj", f"{ant}.json"))
    if not isinstance(d, dict) or (d.get("saldo_tecnico") is None and d.get("sld") is None) or d.get("presentada") is False:
        return None
    return {"saldo_tecnico": round(_num(d.get("saldo_tecnico")), 2), "sld": round(_num(d.get("sld")), 2),
            "periodo": ant, "al": d.get("fecha", "")}


def _saldos_iva_anteriores(cuit: str, per: str) -> dict:
    """Saldo técnico a favor y saldo de libre disponibilidad de IVA del último período ANTERIOR a 'per', como los muestra
    Cuentas Tributarias (estado de cumplimiento, que refleja la DJ presentada): lo lee el robot de deuda histórica."""
    rutas = sorted(glob.glob(os.path.join(datos.DATOS, cuit, "sct_historico", "[0-9]*.json")))
    d = _leer(rutas[-1]) if rutas else None
    vacio = {"saldo_tecnico": None, "sld": None, "periodo": "", "al": ""}
    if not isinstance(d, dict):
        return vacio
    a, m_ = int(per[:4]), int(per[5:7])
    ult = f"{a - (m_ == 1)}{(m_ - 2) % 12 + 1:02d}00"           # SOLO el mes inmediato anterior (25/11/2026)
    del_mes = [m for m in d.get("movimientos") or [] if m.get("impuesto") == "30" and str(m.get("periodo", "")) == ult]
    if not del_mes:
        return {**vacio, "al": d.get("fecha", "")}
    return {"saldo_tecnico": round(sum(_num(m.get("saldo_tecnico")) for m in del_mes), 2),
            "sld": round(sum(_num(m.get("sld")) for m in del_mes), 2),
            "periodo": f"{ult[:4]}-{ult[4:6]}", "al": d.get("fecha", "")}


def _retenciones_iva_mes(cuit: str, per: str) -> dict:
    """Retenciones y percepciones de IVA sufridas en el mes (Mis Retenciones: SICORE 767 y SIRE 216, también aduaneras)."""
    rutas = sorted(glob.glob(os.path.join(datos.DATOS, cuit, "mis_retenciones", "[0-9]*.json")))
    d = _leer(rutas[-1]) if rutas else None
    if not isinstance(d, dict):
        return {"importe": None, "al": ""}
    mm, aa = per[5:7], per[:4]
    tot = 0.0
    for f in d.get("filas") or []:
        fecha = str(f.get("fecha") or "")
        if str(f.get("impuesto", "")).strip()[:3] in ("767", "216") and fecha[3:5] == mm and fecha[6:10] == aa:
            tot += _num(f.get("importe"))
    return {"importe": round(tot, 2), "al": d.get("fecha", "")}


def nivel_ratio(ratio: float) -> str:
    if ratio < REGLAS["ratio_critico"]:
        return "Crítico"
    if ratio < REGLAS["ratio_advertencia"]:
        return "Advertencia"
    return "Adecuado"


def ratio_dc(iva: list[dict], meses: int | None = None) -> dict | None:
    r = iva[-(meses or REGLAS["meses"]):]
    if not r:
        return None
    deb = sum(m["debito"] for m in r)
    cred = sum(m["credito"] for m in r)
    ratio = deb / cred if cred else (float("inf") if deb else 0.0)
    con = sum(m.get("ventas_con_iva") or 0 for m in r)
    sin = sum(m.get("ventas_sin_iva") or 0 for m in r)
    parte_sin = sin / (con + sin) if (con + sin) else 0.0
    nivel = nivel_ratio(ratio)
    if parte_sin >= REGLAS.get("ventas_sin_iva_no_representativo", 0.30) and nivel != "Adecuado":
        nivel = "No representativo"          # vende mucho sin IVA: el crédito no tiene débito contra qué ir (22/11/2026)
    return {"debito": deb, "credito": cred, "ratio": ratio, "desde": r[0]["periodo"], "hasta": r[-1]["periodo"],
            "meses": len(r), "nivel": nivel, "ventas_sin_iva": round(sin, 2), "ventas_con_iva": round(con, 2),
            "parte_sin_iva": parte_sin}


def tendencia(vals: list[float]) -> tuple[list[float], float]:
    """Recta de mínimos cuadrados sobre los valores y el valor proyectado del período siguiente."""
    n = len(vals)
    if n < 2:
        return list(vals), (vals[0] if vals else 0.0)
    xm = (n - 1) / 2
    ym = sum(vals) / n
    num = sum((x - xm) * (y - ym) for x, y in enumerate(vals))
    den = sum((x - xm) ** 2 for x in range(n))
    m = num / den if den else 0.0
    b = ym - m * xm
    return [b + m * x for x in range(n)], max(0.0, b + m * n)


def _siguiente(per: str) -> str:
    a, m = map(int, per.split("-"))
    a, m = (a + 1, 1) if m == 12 else (a, m + 1)
    return f"{a}-{m:02d}"


def proyectar_iva(iva: list[dict]) -> dict | None:
    r = iva[-REGLAS["meses"]:]
    if len(r) < 3:
        return None
    ld, d = tendencia([m["debito"] for m in r])
    lc, c = tendencia([m["credito"] for m in r])
    d, c = round(d), round(c)
    return {"periodo": _siguiente(r[-1]["periodo"]), "debito": d, "credito": c, "saldo": d - c,
            "ratio": (d / c) if c else None, "linea_debito": ld, "linea_credito": lc, "base": r}


# ---------------------------------------------------------------- resultado mensual
TIPOS_C = {11, 12, 13, 15, 111, 211, 212, 213}      # facturas C de compra (las B no se toman jamás: Gaby 17/11/2026)


def _compras_c(l: dict) -> float | None:
    cc = l.get("comprobantes_compras")
    if cc is None:
        return None
    return sum(_num(c.get("total")) for c in cc if c.get("b_c") and int(_num(c.get("tipo"))) in TIPOS_C)


def ventas_sin_desglose(l: dict) -> float:
    """Ventas sin IVA que no figuran como neto, no gravado ni exento (facturas C, alquileres de vivienda...).
    Libros IVA bajados antes del 20/11/2026 no traen el dato: se calcula con los comprobantes guardados (los que no
    tienen neto ni IVA) menos lo que ya figura como no gravado + exento."""
    v = l.get("ventas") or {}
    if "Otras ventas sin IVA (sin desglose)" in v:
        return _num(v.get("Otras ventas sin IVA (sin desglose)"))
    comps = l.get("comprobantes_ventas")
    if not comps:
        return 0.0
    sin = sum(_num(c.get("total")) for c in comps if not _num(c.get("neto")) and not _num(c.get("iva")))
    return round(max(0.0, sin - _num(v.get("No gravado")) - _num(v.get("Exento"))), 2)


def _neto(res: dict, compras: bool) -> float:
    """Igual que la planilla 'Relación DC': ventas = neto gravado + no gravado + exento;
    compras = lo mismo + comprobantes B/C + impuesto a los combustibles."""
    n = _num(res.get("Neto gravado total")) + _num(res.get("Exento")) + _num(res.get("No gravado"))
    if compras:
        n += _num(res.get("Comprobantes B/C (sin IVA discriminado)")) + _num(res.get("Impuesto a los combustibles"))
    return n


def _iibb(cuit: str) -> dict[str, float]:
    """Impuesto determinado de IIBB por período: SIFERE (todas las jurisdicciones) + ARBA (contribuyente local)."""
    out: dict[str, float] = {}
    for per, d in _meses(cuit, "sifere").items():
        out[per] = out.get(per, 0.0) + sum(_num((v or {}).get("determinado")) for v in (d.get("jurisdicciones") or {}).values())
    for per, d in _meses(cuit, "arba").items():
        if d.get("impuesto_determinado") is not None:
            out[per] = out.get(per, 0.0) + _num(d.get("impuesto_determinado"))
    return out


def _mes_cierre_cliente(cuit: str) -> int:
    try:
        from . import venc_anuales
        return venc_anuales._mes_cierre(cuit) or 12
    except Exception:
        return 12


def _mas_meses(per: str, n: int) -> str:
    a, m = int(per[:4]), int(per[5:7]) + n
    while m > 12:
        a, m = a + 1, m - 12
    while m < 1:
        a, m = a - 1, m + 12
    return f"{a}-{m:02d}"


MAX_MESES_RANGO = 36                                  # rango especial (Gaby 05/12/2026): hasta 3 años


def meses_rango(desde: str, hasta: str, tope: int = 36) -> list[str]:
    """Meses seguidos de desde a hasta (AAAA-MM), a lo sumo 'tope' (los últimos). Vacío si el rango no sirve."""
    if not (_PER.match(desde or "") and _PER.match(hasta or "")) or desde > hasta:
        return []
    out = [hasta]
    while out[-1] > desde and len(out) < tope:
        out.append(_mas_meses(out[-1], -1))
    return out[::-1]


def estado_f931(cuit: str) -> tuple[str, str]:
    """06/12/2026 (Gaby, Asociación Civil): sin F.931 bajados NO quiere decir sin empleados: puede que el robot no
    haya entrado. Según las últimas corridas: ('sin_empleados', '') si ARCA no tiene DJ; ('sin_servicio', motivo) /
    ('error', motivo) si no se pudo bajar; ('ok', '') si bajó; ('sin_dato', '') si nunca corrió."""
    import glob as _g
    for ruta in sorted(_g.glob(os.path.join(datos.DATOS, cuit, "corrida_todo_*.json")), reverse=True)[:8]:
        c = _leer(ruta) or {}
        err = (c.get("errores") or {}).get("f931") if isinstance(c.get("errores"), dict) else None
        if err:
            return "error", str(err)[:200]
        f = c.get("f931")
        if not isinstance(f, dict) or not f:
            continue
        if str(f.get("_servicio") or "").startswith("no corresponde"):
            return "sin_empleados", ""                    # no es empleador según el Sistema Registral (07/12/2026)
        if f.get("_servicio"):
            return "sin_servicio", str(f["_servicio"])
        pers = {k: v for k, v in f.items() if not str(k).startswith("_")}
        if pers and all(str(v) == "sin DJ" for v in pers.values()):
            return "sin_empleados", ""
        if pers:
            return "ok", ""
    return "sin_dato", ""


def ultimo_mes_cerrado(hoy=None) -> str:
    from datetime import date as _d
    h = (hoy or _d.today()).replace(day=1) - timedelta(days=1)
    return f"{h.year}-{h.month:02d}"


def ventana_resultado(cuit: str, disponibles: list[str], ejercicio: int | None = None,
                      desde: str = "", hasta: str = "") -> list[str]:
    """Meses SEGUIDOS a mirar (Gaby 02/12/2026: no saltar de 2023 a 2026). Sin ejercicio: los 12 meses calendario
    que terminan en el último mes con datos. Con ejercicio: el balance que cierra en el mes de cierre de ese año.
    Con desde/hasta: el rango especial que se eligió (papeles de trabajo de inspecciones, 05/12/2026)."""
    if desde and hasta:
        return meses_rango(desde, hasta)
    if ejercicio:
        fin = f"{int(ejercicio)}-{_mes_cierre_cliente(cuit):02d}"
    elif disponibles:
        # 06/12/2026 (Gaby): el mes en curso no va (está a medias: dic-26 salía "negativo" en la Asociación Civil)
        fin = min(max(disponibles), ultimo_mes_cerrado())
    else:
        return []
    return [_mas_meses(fin, -k) for k in range(REGLAS["meses"] - 1, -1, -1)]


def ejercicios_resultado(cuit: str) -> list[dict]:
    """Balances (ejercicios) con algún dato, según el mes de cierre de la ficha: [{anio, desde, hasta, texto}]."""
    mc = _mes_cierre_cliente(cuit)
    disp = set(_meses(cuit, "libro_iva"))
    try:
        from . import asientos
        disp |= set(asientos.f931_con_manual(cuit))
    except Exception:
        pass
    anios = sorted({int(p[:4]) + (1 if int(p[5:7]) > mc else 0) for p in disp if _PER.match(p)}, reverse=True)
    meses_txt = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
    return [{"anio": a, "desde": _mas_meses(f"{a}-{mc:02d}", -11), "hasta": f"{a}-{mc:02d}",
             "texto": f"Balance que cierra en {meses_txt[mc - 1]}-{a}"} for a in anios]


def libro_o_mis_comprobantes(cuit: str) -> tuple[dict, str]:
    """04/12/2026 (Gaby, Asociación Civil exenta): el responsable inscripto se mira SIEMPRE con su Libro IVA declarado.
    El exento / monotributista no tiene Libro IVA: sus ventas son lo que factura, y eso está en Mis Comprobantes
    (emitidos). Devuelve {periodo: resumen con las mismas claves del Libro IVA} y la fuente."""
    if not datos._no_inscripto_iva(cuit, os.path.join(datos.DATOS, cuit)):
        return _meses(cuit, "libro_iva"), "Libro IVA"     # responsable inscripto: el Portal IVA es la fuente
    out = {}
    for ruta in glob.glob(os.path.join(datos.DATOS, cuit, "[0-9][0-9][0-9][0-9]-[0-9][0-9]", "resultado.json")):
        per = os.path.basename(os.path.dirname(ruta))
        arch = (_leer(ruta) or {}).get("archivos") or {}
        emi = arch.get("emitidos") or {}
        rec = arch.get("recibidos") or {}
        if not (emi.get("resumen") or emi.get("registros") == 0):
            continue                                 # mes sin Mis Comprobantes emitidos bajado
        v = dict(emi.get("resumen") or {})
        # facturas C / B de un exento: no traen neto ni IVA discriminado (en emitidos el lector las deja como
        # "diferencia sin identificar"): todo lo facturado sin IVA es venta exenta. 04/12/2026 (Asociación Civil)
        sin_iva = (_num(v.get("TOTAL COMPROBANTES")) - _num(v.get("Neto gravado total")) - _num(v.get("Total IVA"))
                   - _num(v.get("No gravado")) - _num(v.get("Exento")) - _num(v.get("Otros tributos / percepciones")))
        v.pop("Comprobantes B/C (sin IVA discriminado)", None)
        v["Exento"] = round(_num(v.get("Exento")) + max(0.0, sin_iva), 2)
        c = rec.get("resumen") or {}
        # el exento no computa crédito fiscal: la compra es el total del comprobante
        out[per] = {"ventas": v, "compras": {"Comprobantes B/C (sin IVA discriminado)": _num(c.get("TOTAL COMPROBANTES"))},
                    "fuente": "Mis Comprobantes"}
    return out, "Mis Comprobantes"


def resultado_mensual(cuit: str, ejercicio: int | None = None, desde: str = "", hasta: str = "") -> list[dict]:
    """Relación débito/crédito con las MISMAS fórmulas que el Excel del robot (informe_cliente.relacion_dc):
    erogaciones = compras + (remuneraciones + cargas sociales) + IIBB determinado;
    saldo = ventas − erogaciones; índice = erogaciones / ventas; margen = 1 − índice; y sus acumulados.
    Fuentes: Libro IVA (Portal IVA), F.931 y SIFERE/ARBA. Mis Comprobantes solo para exentos / monotributistas
    (no tienen Libro IVA; 04/12/2026)."""
    liva, _fuente = libro_o_mis_comprobantes(cuit)
    from . import asientos                           # F.931 + lo que completó a mano el encargado (19/11/2026)
    f931 = asientos.f931_con_manual(cuit)
    iibb = _iibb(cuit)
    bc_mc = ((_leer(os.path.join(datos.DATOS, cuit, "conciliacion", "compras_bc_fuera_libro.json")) or {})
             .get("por_mes") or {})
    fuentes = {f["periodo"]: f for f in ((_leer(os.path.join(datos.DATOS, cuit, "conciliacion", "fuentes.json")) or {})
                                           .get("meses") or [])}
    ajustes = ((_leer(os.path.join(datos.DATOS, cuit, "conciliacion", "ajustes_conciliacion.json")) or {})
               .get("por_mes") or {})
    hay_iibb = bool(iibb) or os.path.isdir(os.path.join(datos.DATOS, cuit, "sifere"))
    est931, _mot931 = estado_f931(cuit) if not f931 else ("ok", "")
    sin_empleados = not f931 and est931 in ("sin_empleados", "sin_dato")
    out = []
    acum_v = acum_e = acum_s = 0.0
    # 03/12/2026 (Gaby, Peuya): la fuente es SIEMPRE el Libro IVA declarado (Portal IVA); Mis Comprobantes y las
    # percepciones son para conciliar contra él, nunca lo reemplazan. Sin Libro IVA el mes queda "falta Libro IVA".
    disponibles = sorted(set(liva) | set(f931))
    ventana = set(ventana_resultado(cuit, disponibles, ejercicio, desde, hasta))
    # rango especial: TODOS los meses pedidos, también los que no tienen nada bajado (quedan como "falta")
    # 06/12/2026: con un balance elegido también (Gaby: elegía 2025 y solo se veía dic-25, sin aviso de lo que falta)
    meses_ver = sorted(ventana) if ((desde and hasta) or ejercicio) else [p for p in disponibles if p in ventana]
    if ejercicio and not (desde and hasta):            # el balance en curso: hasta el último mes cerrado
        meses_ver = [p for p in meses_ver if p <= ultimo_mes_cerrado() or p in disponibles]
    for per in meses_ver:
        faltan = []
        l, f = liva.get(per), f931.get(per)
        if l:
            ventas, compras = _neto(l.get("ventas") or {}, False), _neto(l.get("compras") or {}, True)
            ventas += ventas_sin_desglose(l)               # ingresos totales sin IVA (Gaby 20/11/2026)
            solo_c = _compras_c(l)
            if solo_c is not None:                         # saca las facturas B (datos bajados antes del 17/11)
                compras += solo_c - _num((l.get("compras") or {}).get("Comprobantes B/C (sin IVA discriminado)"))
        else:
            ventas = compras = 0.0
            faltan.append("Libro IVA")
        if f or sin_empleados:                            # sin F.931 y ARCA sin DJ (o nunca corrió) = sin empleados
            f = f or {}
            sueldos = _num(f.get("Remuneración total (con no remunerativos)", f.get("Remuneración total (Rem. 1)")))
            cargas = _num(f.get("TOTAL CARGAS SOCIALES"))
        else:
            sueldos = cargas = 0.0
            faltan.append("F.931")
            if _mot931 and per == meses_ver[-1]:
                faltan[-1] = f"F.931 (no se pudo bajar: {_mot931})"
        ib = iibb.get(per)
        if ib is None and hay_iibb and ventas:
            faltan.append("IIBB")
        bc = _num(bc_mc.get(per)) if l else 0.0     # facturas B/C de Mis Comprobantes que no están en el Libro IVA
        erog = compras + bc + sueldos + cargas + (ib or 0.0)
        saldo = ventas - erog
        if ventas or erog:                         # 20/11/2026: un mes sin ventas igual suma sus gastos al acumulado
            acum_v += ventas
            acum_e += erog
            acum_s += saldo
        indice = erog / ventas if ventas else None
        # Ajustes de la conciliación (informativos: el informe principal sale del Portal IVA)
        aj = ajustes.get(per) or {} if l else {}
        aj_dup, aj_nc, aj_nt = (_num(aj.get(f"{k}_neto")) for k in ("duplicados", "nc", "no_tomadas"))
        aj_iva = sum(_num(aj.get(f"{k}_iva")) for k in ("duplicados", "nc", "no_tomadas"))
        erog_aj = erog + aj_dup + aj_nc + aj_nt
        # segunda fuente (Mis Comprobantes, misma fórmula) para la revisión cruzada (20/11/2026)
        fu = fuentes.get(per) or {}
        mc = fu.get("mis_comprobantes")
        out_mc = {"ventas_mc": mc["ventas"] if mc else None, "compras_mc": mc["compras"] if mc else None,
                  "resultado_mc": (mc["ventas"] - mc["compras"] - sueldos - cargas - (ib or 0.0)) if mc else None,
                  "fuentes_estado": fu.get("estado", "sin comparar")}
        out.append({**out_mc, "aj_duplicados": aj_dup, "aj_nc": aj_nc, "aj_no_tomadas": aj_nt, "aj_iva_credito": aj_iva,
                    "erogaciones_ajustadas": erog_aj, "resultado_ajustado": ventas - erog_aj,
                    "indice_ajustado": erog_aj / ventas if ventas else None,
                    "debito": _num((l or {}).get("ventas", {}).get("Total IVA")),
                    "credito": _num((l or {}).get("compras", {}).get("Total IVA")),
                    "saldo_tecnico": _num((l or {}).get("ventas", {}).get("Total IVA"))
                    - _num((l or {}).get("compras", {}).get("Total IVA")),
                    "saldo_tecnico_ajustado": _num((l or {}).get("ventas", {}).get("Total IVA"))
                    - _num((l or {}).get("compras", {}).get("Total IVA")) - aj_iva,"periodo": per, "ventas": ventas, "compras": compras, "compras_bc_mc": bc, "sueldos": sueldos, "cargas": cargas,
                    "f931": cargas, "iibb": ib, "erogaciones": erog, "resultado": saldo, "saldo_acumulado": acum_s,
                    "indice": indice, "indice_acumulado": (acum_e / acum_v) if acum_v else None,
                    "margen": (1 - indice) if indice is not None else None,
                    "faltantes": faltan, "completo": not faltan})
    return out


def analizar_resultado(meses: list[dict]) -> dict | None:
    if not meses:
        return None
    tot = {k: sum((m.get(k) or 0) for m in meses) for k in ("ventas", "compras", "compras_bc_mc", "sueldos", "cargas", "f931", "iibb",
                                                          "erogaciones", "resultado", "aj_duplicados", "aj_nc",
                                                          "aj_no_tomadas", "aj_iva_credito", "erogaciones_ajustadas",
                                                          "resultado_ajustado", "debito", "credito", "saldo_tecnico",
                                                          "saldo_tecnico_ajustado")}
    tot["indice_ajustado"] = tot["erogaciones_ajustadas"] / tot["ventas"] if tot["ventas"] else None
    tot["hay_ajustes"] = any(tot[k] for k in ("aj_duplicados", "aj_nc", "aj_no_tomadas"))
    tot["indice"] = tot["erogaciones"] / tot["ventas"] if tot["ventas"] else None
    tot["margen"] = (1 - tot["indice"]) if tot["indice"] is not None else None
    negativos = [m for m in meses if m["resultado"] < 0]
    orden = sorted([m for m in meses if m["completo"]] or meses, key=lambda m: m["resultado"], reverse=True)
    mejor, peor = orden[0], orden[-1]
    incompletos = [m for m in meses if not m["completo"]]
    prom = lambda xs: sum(m["resultado"] for m in xs) / len(xs) if xs else 0.0
    ult3, ant3 = meses[-3:], meses[-6:-3]
    var3 = (prom(ult3) - prom(ant3)) / abs(prom(ant3)) if len(ant3) == 3 and prom(ant3) else None
    linea, _ = tendencia([m["resultado"] for m in meses])
    pend = linea[1] - linea[0] if len(linea) > 1 else 0.0

    c = [f"Entre {periodo_txt(meses[0]['periodo'])} y {periodo_txt(meses[-1]['periodo'])} vendió {_pesos(tot['ventas'])} "
         f"y le quedó {_pesos(tot['resultado'])} después de compras, sueldos, cargas sociales e IIBB "
         f"(índice erogaciones/ventas {pct(tot['indice'])}, margen {pct(tot['margen'])})."]
    if tot["ventas"]:
        c.append(f"De cada $100 vendidos: ${round((tot['compras'] + tot['compras_bc_mc']) / tot['ventas'] * 100)} en compras, "
                 f"${round(tot['sueldos'] / tot['ventas'] * 100)} en remuneraciones, ${round(tot['cargas'] / tot['ventas'] * 100)} "
                 f"en cargas sociales y ${round(tot['iibb'] / tot['ventas'] * 100)} en IIBB.")
    if tot["resultado"] < 0:
        c.append("El resultado acumulado es NEGATIVO: los costos superan a las ventas declaradas. Conviene revisar si faltan "
                 "ventas o si hay costos que no corresponden.")
    c.append(f"{len(negativos)} de {len(meses)} meses dieron negativo: {', '.join(periodo_txt(m['periodo']) for m in negativos)}."
             if negativos else "Ningún mes dio negativo.")
    if mejor is not peor:
        c.append(f"Mejor mes: {periodo_txt(mejor['periodo'])} ({_pesos(mejor['resultado'])}). "
                 f"Peor mes: {periodo_txt(peor['periodo'])} ({_pesos(peor['resultado'])}).")
    if var3 is not None:
        c.append("Los últimos 3 meses están en línea con los 3 anteriores." if abs(var3) < 0.05 else
                 f"El promedio de los últimos 3 meses {'mejoró' if var3 > 0 else 'empeoró'} un {pct(abs(var3))} "
                 "respecto de los 3 anteriores.")
    if len(meses) >= 6 and pend:
        c.append(f"Tendencia de los {len(meses)} meses: el resultado {'sube' if pend > 0 else 'baja'} en promedio "
                 f"{_pesos(abs(pend))} por mes.")
    if incompletos:
        c.append(f"Atención: {len(incompletos)} mes(es) con datos incompletos ("
                 + "; ".join(f"{periodo_txt(m['periodo'])}: falta {', '.join(m['faltantes'])}" for m in incompletos)
                 + "). El resultado de esos meses no es confiable."
                 + (" Falta el Libro IVA declarado: tocá «Actualizar: Libro IVA» en esta pantalla."
                    if any("Libro IVA" in m["faltantes"] for m in incompletos) else ""))
    if tot["sueldos"] or tot["cargas"]:
        c.append("Remuneraciones (Rem. 1) y cargas sociales (contribuciones S.S., O.S., ART, seguro de vida y RENATRE) "
                 "tomadas del F.931, igual que en la planilla Relación DC.")
    elif any(any(str(x).startswith("F.931") for x in m.get("faltantes") or []) for m in meses):
        c.append("No hay F.931 bajados y el robot no pudo entrar a «Declaración en línea»: los sueldos y cargas sociales "
                 "NO están sumados. Revisar que el servicio esté delegado al estudio y tocar «Actualizar» / «Bajar este rango».")
    else:
        c.append("No hay F.931 bajados: se toma como cliente sin empleados (ARCA no tiene DJ de F.931, o el robot "
                 "todavía no lo revisó). Si tiene empleados, tocá «Actualizar: F.931».")
    return {"meses": meses, "total": tot, "negativos": negativos, "mejor": mejor, "peor": peor,
            "incompletos": incompletos, "variacion_3m": var3, "tendencia_mensual": pend, "conclusiones": c}


# ---------------------------------------------------------------- gráfico (SVG simple, sin librerías)
def grafico_iva(iva: list[dict], proy: dict | None = None, ancho: int = 720, alto: int = 240) -> str:
    """Barras de débito y crédito por mes (+ el mes proyectado con borde punteado). Devuelve SVG."""
    meses = iva[-REGLAS["meses"]:]
    if not meses:
        return ""
    serie = [(m["periodo"], m["debito"], m["credito"], False) for m in meses]
    if proy:
        serie.append((proy["periodo"], proy["debito"], proy["credito"], True))
    tope = max(max(d, c) for _, d, c, _ in serie) or 1.0
    mi, md, ms, mb = 56, 8, 10, 28
    w, h = ancho - mi - md, alto - ms - mb
    paso = w / len(serie)
    bw = max(4.0, paso * 0.34)
    y = lambda v: ms + h - (v / tope) * h
    partes = [f'<svg viewBox="0 0 {ancho} {alto}" class="grafico" role="img" aria-label="Débito y crédito fiscal por mes">']
    for i in range(5):
        v = tope * i / 4
        yy = y(v)
        partes.append(f'<line x1="{mi}" x2="{ancho - md}" y1="{yy:.1f}" y2="{yy:.1f}" class="g-guia"/>'
                      f'<text x="{mi - 6}" y="{yy + 4:.1f}" class="g-eje" text-anchor="end">{_corto(v)}</text>')
    for i, (per, d, c, es_proy) in enumerate(serie):
        x0 = mi + i * paso + (paso - 2 * bw) / 2
        extra = ' stroke-dasharray="4 3"' if es_proy else ""
        cls = " g-proy" if es_proy else ""
        partes.append(f'<rect x="{x0:.1f}" y="{y(d):.1f}" width="{bw:.1f}" height="{max(0.5, ms + h - y(d)):.1f}" '
                      f'class="g-deb{cls}"{extra}><title>{periodo_txt(per)} débito {_pesos(d)}</title></rect>')
        partes.append(f'<rect x="{x0 + bw:.1f}" y="{y(c):.1f}" width="{bw:.1f}" height="{max(0.5, ms + h - y(c)):.1f}" '
                      f'class="g-cred{cls}"{extra}><title>{periodo_txt(per)} crédito {_pesos(c)}</title></rect>')
        partes.append(f'<text x="{mi + i * paso + paso / 2:.1f}" y="{alto - 8}" class="g-eje" text-anchor="middle">'
                      f'{periodo_txt(per)}{"*" if es_proy else ""}</text>')
    partes.append("</svg>")
    return "".join(partes)


def _corto(v: float) -> str:
    if v >= 1e9:
        return f"{v / 1e9:.1f} mM".replace(".", ",")
    if v >= 1e6:
        return f"{v / 1e6:.1f} M".replace(".", ",")
    if v >= 1e3:
        return f"{v / 1e3:.0f} mil"
    return f"{v:.0f}"


def _division_naes(codigo: str) -> int | None:
    c = re.sub(r"\D", "", str(codigo or ""))
    return int(c[:2]) if len(c) >= 5 else None


def es_industria(codigo: str) -> bool:
    d = _division_naes(codigo)
    return d is not None and 10 <= d <= 33          # NAES: industria manufacturera (divisiones 10 a 33)


def es_reventa(codigo: str) -> bool:
    d = _division_naes(codigo)
    return d is not None and 45 <= d <= 47          # NAES: comercio mayorista y minorista


def alicuotas_iibb(cuits_nombres: list[tuple[str, str]], hoy=None) -> list[dict]:
    """Gaby 02/12/2026: revisión de alícuotas de IIBB. Última DDJJ de Convenio (SIFERE CM03) de cada cliente con sus
    actividades por jurisdicción (código, alícuota, base). Se compara cada alícuota con la MENOR que declaran otros
    clientes del estudio para el mismo código y jurisdicción: si es mayor, puede haber una alícuota reducida o un
    encuadre distinto (industria, PyME, otra actividad) -> posible ahorro = base del mes × diferencia.
    12/12/2026 (Gaby): también los locales de ARBA (DJ con actividades), las actividades sin movimiento en 12 meses (dar
    de baja) y reventa contra industria del mismo cliente en la misma jurisdicción."""
    import datetime as _dt
    hoy = hoy or _dt.date.today()
    corte = f"{hoy.year - 1}-{hoy.month:02d}"
    filas = []
    for cuit, nombre in cuits_nombres:
        movs: dict = {}          # (jur, codigo) -> [bases de los últimos 12 meses]
        ult: dict = {}           # fuente -> (periodo, ddjj, actividades) de la última con actividades
        for fuente, patron in (("Convenio", os.path.join(datos.DATOS, cuit, "sifere", "[0-9][0-9][0-9][0-9]-[0-9][0-9].json")),
                               ("Local ARBA", os.path.join(datos.DATOS, cuit, "arba", "[0-9][0-9][0-9][0-9]-[0-9][0-9].json")),
                               ("Local AGIP", os.path.join(datos.DATOS, cuit, "agip_ddjj", "[0-9][0-9][0-9][0-9]-[0-9][0-9].json"))):
            rutas = sorted(glob.glob(patron))
            for ruta in rutas:
                per = os.path.basename(ruta)[:7]
                d = _leer(ruta) or {}
                acts = []
                if fuente == "Convenio":
                    for j, v in ((d.get("jurisdicciones") or {}).items()):
                        acts += [(j, a) for a in (v or {}).get("actividades") or []]
                else:
                    acts = [("902" if fuente == "Local ARBA" else "901", a) for a in d.get("actividades") or []]
                if not acts:
                    continue
                if per > corte:
                    for j, a in acts:
                        movs.setdefault((j, str(a.get("codigo") or "")), []).append(float(a.get("base_imponible") or 0))
                ult[fuente] = (per, d, acts)       # rutas ordenadas: queda la última
        fuentes = ["Convenio"] if "Convenio" in ult else [f_ for f_ in ("Local ARBA", "Local AGIP") if f_ in ult]
        for fuente in fuentes:
            per, d, acts = ult[fuente]
            _agregar(filas, cuit, nombre, fuente, per, d, acts, movs)
    return _comparar(filas)


def _agregar(filas, cuit, nombre, fuente, per, d, acts, movs):
    for j, a in acts:
        if a.get("alicuota") is None:
            continue
        k = (j, str(a.get("codigo") or ""))
        bases = movs.get(k) or []
        filas.append({"cuit": cuit, "nombre": nombre, "periodo": d.get("periodo", "") or per, "jur": j, "fuente": fuente,
                      "codigo": k[1], "descripcion": a.get("descripcion") or "",
                      "alicuota": float(a["alicuota"]), "base": a.get("base_imponible") or 0.0,
                      "impuesto": a.get("impuesto"),
                      "sin_movimiento": len(bases) >= 6 and not any(b > 0 for b in bases), "meses_vistos": len(bases),
                      "alicuota_informada": a.get("alicuota_informada"), "motivo_alicuota": a.get("motivo_alicuota") or ""})


def _comparar(filas: list[dict]) -> list[dict]:
    minimo: dict = {}
    for f in filas:
        k = (f["jur"], f["codigo"])
        if f["alicuota"] > 0 and (k not in minimo or f["alicuota"] < minimo[k][0]):
            minimo[k] = (f["alicuota"], f["nombre"])
    for f in filas:
        m = minimo.get((f["jur"], f["codigo"]))
        f["minima"], f["minima_de"] = (m if m else (None, ""))
        f["otros"] = sum(1 for g in filas if (g["jur"], g["codigo"]) == (f["jur"], f["codigo"]) and g["cuit"] != f["cuit"])
        dif = (f["alicuota"] - m[0]) if m and m[1] != f["nombre"] else 0.0
        f["diferencia"] = round(dif, 4) if dif > 0 else 0.0
        f["ahorro_mes"] = round((f["base"] or 0) * f["diferencia"] / 100, 2)
        f["industria"] = None
        if es_reventa(f["codigo"]) and f["base"]:
            ind = [g for g in filas if g["cuit"] == f["cuit"] and g["jur"] == f["jur"] and es_industria(g["codigo"])
                   and g["alicuota"] < f["alicuota"]]
            if ind:
                g = min(ind, key=lambda x: x["alicuota"])
                f["industria"] = {"codigo": g["codigo"], "alicuota": g["alicuota"],
                                  "ahorro_mes": round(f["base"] * (f["alicuota"] - g["alicuota"]) / 100, 2)}
    filas.sort(key=lambda f: (-max(f["ahorro_mes"], (f["industria"] or {}).get("ahorro_mes", 0)), -int(f["sin_movimiento"]),
                              f["nombre"].upper(), f["jur"], f["codigo"]))
    return filas


def motivo_iva_ddjj(cuit: str) -> str:
    """Por qué no está leída la DDJJ de IVA anterior (último intento del robot), para mostrarlo en la Proyección."""
    d = _leer(os.path.join(datos.DATOS, cuit, "iva_ddjj", "_estado.json"))
    if not isinstance(d, dict):
        return "el robot todavía no intentó leerla"
    if d.get("estado") == "ok":
        return f"el {str(d.get('fecha', ''))[:10]} el robot leyó las DDJJ presentadas y la del mes todavía no estaba presentada"
    return f"último intento {str(d.get('fecha', ''))[:16].replace('T', ' ')}: {d.get('error') or d.get('estado')}"
