"""Acreditaciones vs ventas facturadas (18/12/2026, Gaby: versión final del pedido del 17/12 «Cruce acreditaciones vs
ventas»). Es la FUENTE ÚNICA: Puesto («Bordes de la pileta») toma de acá las acreditaciones y lo facturado de cada mes.

Por cliente y mes:
- Acreditaciones (bancos y billeteras) = la MAYOR de: desagio SIRCREB / SIRCUPA (retenido / alícuota del padrón del
  mes, Biblioteca fuente «sircreb»), impuesto al cheque sobre créditos (pendiente: el Monitoreo todavía no lo baja) y
  extractos / acreditaciones cargadas a mano. No se suman: se pisarían.
- Ventas facturadas = total final de cada comprobante (gravado + IVA + exento + no gravado + percepciones) menos notas
  de crédito (vienen en negativo). Libro IVA ventas; exentos y monotributistas: Mis Comprobantes emitidos. Las cuentas
  de venta y líquido producto (tipos 60 y 61) no son venta del cliente: no suman.
- Diferencia = acreditaciones − ventas (positiva: EXCEDENTE; negativa: FALTANTE).
Índice ACUMULADO de 12 y 24 meses (no mes por mes) = acreditaciones / ventas, sobre los meses que tienen los dos datos;
bruto y neto de justificados (créditos que no son venta que carga el encargado). Semáforo, topes del régimen de
información financiera y monotributo: parámetros editables (los carga un administrador).
"""
from __future__ import annotations

import calendar
import datetime as dt
import json
import os
import re

from . import analisis, datos

BASE = lambda: os.path.join(os.environ.get("ROBOTS_WEB_DATOS", "/var/lib/robots-web"), "acred_ventas")   # noqa: E731
TIPOS_LP = {60, 61}
TIPOS_JUSTIFICADO = {"prestamo": "Préstamo", "aporte": "Aporte de socios / capital",
                     "entre_cuentas": "Transferencia entre cuentas propias", "bien_de_uso": "Venta de bienes de uso",
                     "terceros": "Fondos para pagar por cuenta de terceros", "otro": "Otro"}
ROLES_LP = {"": "Consignatario o sin LP: las LP del libro de ventas NO suman (como hasta ahora)",
            "productor": "Productor (o productor y consignatario): las LP del libro de ventas son su venta y SUMAN"}
MARCAS = {"": "Sin definir", "puede_explicar": "Puede explicar diferencias (profesionales, mandatarios)",
          "no_deberia": "No debería tener diferencias (revende o fabrica)"}
PARAMETROS_DEFECTO = {
    "verde_hasta": 1.05, "amarillo_hasta": 1.15,
    "tope_excedente": None,            # excedente (12 meses, neto de justificados) que pone en rojo: lo fija Gabriel
    "tope_acred_humana": 50_000_000.0, "tope_acred_juridica": 30_000_000.0,      # RG 5814/2026, mensual
    "tope_extracciones": 10_000_000.0,
    "tope_saldo_humana": 50_000_000.0, "tope_saldo_juridica": 30_000_000.0,
    "norma": "RG 5814/2026",
}


class ErrorAV(Exception):
    pass


# ------------------------------------------------------------------ guardado
def _leer(ruta: str, defecto):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


def _guardar(ruta: str, d) -> None:
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    tmp = ruta + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, ruta)


def parametros() -> dict:
    return {**PARAMETROS_DEFECTO, **_leer(os.path.join(BASE(), "parametros.json"), {})}


def guardar_parametros(p: dict, por: str) -> None:
    v, a = float(p["verde_hasta"]), float(p["amarillo_hasta"])
    if not (0 < v < a < 10):
        raise ErrorAV("El verde tiene que ser menor que el amarillo (por ejemplo 1,05 y 1,15)")
    out = {k: p.get(k) for k in PARAMETROS_DEFECTO}
    for k in PARAMETROS_DEFECTO:
        if k.startswith("tope_") and out[k] not in (None, ""):
            out[k] = float(out[k])
            if out[k] <= 0:
                raise ErrorAV("Los topes tienen que ser mayores que cero (vacío: sin tope)")
        elif k.startswith("tope_"):
            out[k] = None
    out.update(verde_hasta=v, amarillo_hasta=a, norma=str(p.get("norma") or PARAMETROS_DEFECTO["norma"])[:60],
               actualizado={"por": por, "fecha": dt.date.today().isoformat()})
    _guardar(os.path.join(BASE(), "parametros.json"), out)


def _ruta_cliente(cuit: str) -> str:
    if not re.fullmatch(r"\d{11}", cuit or ""):
        raise ErrorAV("CUIT inválido")
    return os.path.join(BASE(), f"{cuit}.json")


def cliente_datos(cuit: str) -> dict:
    return _leer(_ruta_cliente(cuit), {"marca": "", "justificados": []})


def poner_marca(cuit: str, marca: str, por: str) -> None:
    if marca not in MARCAS:
        raise ErrorAV("Marca desconocida")
    d = cliente_datos(cuit)
    d["marca"] = marca
    d["marca_por"] = {"por": por, "fecha": dt.date.today().isoformat()}
    _guardar(_ruta_cliente(cuit), d)


def poner_rol_lp(cuit: str, rol: str, por: str) -> None:
    """19/12/2026 (Gaby): las LP del Libro IVA de VENTAS son la venta del productor (se las emite el consignatario);
    las que emite un consignatario van a su libro de compras. Se elige por cliente (productor, o productor y
    consignatario: suman; solo consignatario: no suman)."""
    if rol not in ROLES_LP:
        raise ErrorAV("Opción desconocida")
    d = cliente_datos(cuit)
    d["rol_lp"] = rol
    d["rol_lp_por"] = {"por": por, "fecha": dt.date.today().isoformat()}
    _guardar(_ruta_cliente(cuit), d)


def agregar_justificado(cuit: str, periodo: str, importe: float, tipo: str, respaldo: str, nota: str, por: str) -> None:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", periodo or ""):
        raise ErrorAV("Mes inválido (AAAA-MM)")
    if not importe or importe <= 0:
        raise ErrorAV("El importe tiene que ser mayor que cero")
    if tipo not in TIPOS_JUSTIFICADO:
        raise ErrorAV("Elegí el tipo de crédito")
    if not (respaldo or "").strip():
        raise ErrorAV("Indicá el respaldo (contrato, extracto, acta…)")
    d = cliente_datos(cuit)
    n = max((j.get("id", 0) for j in d["justificados"]), default=0) + 1
    d["justificados"].append({"id": n, "periodo": periodo, "importe": round(float(importe), 2), "tipo": tipo,
                              "respaldo": respaldo.strip()[:200], "nota": (nota or "").strip()[:500], "por": por,
                              "fecha": dt.datetime.now().isoformat(timespec="seconds")})
    d["justificados"].sort(key=lambda j: (j["periodo"], j["id"]))
    _guardar(_ruta_cliente(cuit), d)


def borrar_justificado(cuit: str, ident: int) -> None:
    d = cliente_datos(cuit)
    d["justificados"] = [j for j in d["justificados"] if j.get("id") != ident]
    _guardar(_ruta_cliente(cuit), d)


# ------------------------------------------------------------------ datos del mes
def acreditaciones(cuit: str, per: str) -> dict:
    """La mayor entre el desagio SIRCREB / SIRCUPA, el impuesto al cheque (créditos) y los extractos cargados.
    {total, padron, bancos, billeteras, cheque, extractos, origen, hay_dato, alicuota}"""
    from . import puesto_pileta as pl
    a = pl.acreditaciones_mes(cuit, per)
    cand = {"SIRCREB / SIRCUPA": a["padron"] or 0.0, "impuesto al cheque": a.get("cheque") or 0.0,
            "extractos": a["manual"] or 0.0}
    origen = max(cand, key=cand.get)
    tot = cand[origen]
    return {**a, "extractos": a["manual"], "total": round(tot, 2), "origen": origen if tot else "",
            "hay_dato": bool(a["hay_dato"] or a["manual"] or a.get("cheque"))}


def _es_inscripto(cuit: str) -> bool:
    try:
        return not datos._no_inscripto_iva(cuit, os.path.join(datos.DATOS, cuit))
    except Exception:       # noqa: BLE001
        return True


def lp_en_ventas(cuit: str, pers: list[str]) -> dict[str, float]:
    """LP (60 / 61) del Libro IVA de VENTAS de cada mes: la venta del productor que le liquida el consignatario."""
    out = {}
    for per in pers:
        l = _leer(os.path.join(datos.DATOS, cuit, "libro_iva", f"{per}.json"), None)
        comps = (l or {}).get("comprobantes_ventas") if isinstance(l, dict) else None
        out[per] = round(sum(float(c.get("total") or 0) for c in comps or []
                             if int(float(c.get("tipo") or 0)) in TIPOS_LP), 2)
    return out


def ventas(cuit: str, pers: list[str]) -> tuple[dict[str, float | None], str]:
    """{periodo: ventas facturadas o None si no está el dato} y la fuente. Las LP del libro de ventas suman solo si el
    cliente está marcado como productor (rol_lp)."""
    out: dict[str, float | None] = {}
    con_lp = cliente_datos(cuit).get("rol_lp") == "productor" if re.fullmatch(r"\d{11}", cuit or "") else False
    if _es_inscripto(cuit):
        for per in pers:
            l = _leer(os.path.join(datos.DATOS, cuit, "libro_iva", f"{per}.json"), None)
            if not isinstance(l, dict):
                out[per] = None
                continue
            comps = l.get("comprobantes_ventas")
            if comps is not None:
                out[per] = round(sum(float(c.get("total") or 0) for c in comps
                                     if con_lp or int(float(c.get("tipo") or 0)) not in TIPOS_LP), 2)
            else:
                out[per] = round(float((l.get("ventas") or {}).get("TOTAL COMPROBANTES") or 0), 2)
        return out, "Libro IVA" + (" (con LP: productor)" if con_lp else "")
    mc, _ = analisis.libro_o_mis_comprobantes(cuit)
    for per in pers:
        out[per] = round(float(mc[per]["ventas"].get("TOTAL COMPROBANTES") or 0), 2) if per in mc else None
    return out, "Mis Comprobantes"


def ventas_mes(cuit: str, per: str) -> float | None:
    return ventas(cuit, [per])[0][per]


# ------------------------------------------------------------------ cálculo
def ultimo_mes_cerrado(hoy: dt.date | None = None) -> str:
    h = (hoy or dt.date.today()).replace(day=1) - dt.timedelta(days=1)
    return f"{h.year}-{h.month:02d}"


def _pers(hasta: str, n: int) -> list[str]:
    return analisis.meses_rango(analisis._mas_meses(hasta, -(n - 1)), hasta, tope=36)


def _semaforo(indice: float | None, excedente: float, p: dict, ventas_tot: float, acred_tot: float) -> str:
    if acred_tot <= 0 and ventas_tot <= 0:
        return "sin_dato"
    if p.get("tope_excedente") and excedente > p["tope_excedente"]:
        return "rojo"
    if indice is None:                        # acreditó sin facturar nada
        return "rojo" if acred_tot > 0 else "verde"
    return "verde" if indice <= p["verde_hasta"] else "amarillo" if indice <= p["amarillo_hasta"] else "rojo"


def _acumulado(filas: list[dict], p: dict) -> dict:
    con = [f for f in filas if f["ventas"] is not None and f["acred_dato"]]
    a = sum(f["acreditaciones"] for f in con)
    v = sum(f["ventas"] for f in con)
    j = sum(f["justificados"] for f in con)
    ib = round(a / v, 4) if v > 0 else None
    ineto = round((a - j) / v, 4) if v > 0 else None
    exc = round(a - j - v, 2)
    sem = _semaforo(ineto, exc, p, v, a - j)
    return {"meses": len(filas), "meses_con_dato": len(con), "acreditaciones": round(a, 2), "ventas": round(v, 2),
            "justificados": round(j, 2), "diferencia": round(a - v, 2), "excedente_neto": exc,
            "indice_bruto": ib, "indice_neto": ineto, "semaforo": sem, **_senales(con, sem)}


def _senales(con: list[dict], semaforo: str) -> dict:
    """19/12/2026 (Gaby): las señales que mira él, en palabras para los operadores.
    - Persistencia: en cuántos meses entró más plata que la facturada (neto de justificados).
    - Tendencia: si la diferencia acumulada de los últimos 3 meses sube o baja (con los desfasajes de cobro tiene que
      tender a cero: el índice en el tiempo tiene que ser 1 o menos)."""
    if not con:
        return {"meses_excedente": 0, "tendencia": "", "lectura": ""}
    difs = [f["acreditaciones"] - f["justificados"] - f["ventas"] for f in con]
    exc = sum(1 for d in difs if d > 0)
    acum, a = [], 0.0
    for d in difs:
        a += d
        acum.append(a)
    tend = ""
    if len(acum) >= 4:
        base = sum(f["ventas"] for f in con[-3:]) or 1.0
        cambio = acum[-1] - acum[-4]
        tend = "sube" if cambio > 0.05 * base else "baja" if cambio < -0.05 * base else "estable"
    persistente = len(con) >= 4 and exc / len(con) >= 0.6 and acum[-1] > 0
    if semaforo == "sin_dato":
        lectura = ""
    elif persistente and tend == "sube":
        lectura = (f"Entra más plata que la facturada en {exc} de {len(con)} meses y la diferencia sigue creciendo. "
                   "Prioridad: preguntarle al cliente de dónde viene (préstamos, aportes, cuentas propias) y cargarlo "
                   "en justificados; si no hay explicación, falta facturar.")
    elif persistente and tend == "baja":
        lectura = (f"Entró más plata que la facturada en {exc} de {len(con)} meses, pero los últimos meses se viene "
                   "acomodando. Seguir mirando el mes que viene.")
    elif persistente:
        lectura = (f"Entra más plata que la facturada en {exc} de {len(con)} meses y la diferencia no baja. "
                   "Preguntarle al cliente y cargar los justificados.")
    elif semaforo in ("rojo", "amarillo") and exc <= len(con) / 2:
        lectura = (f"La diferencia viene de pocos meses ({exc} de {len(con)}): puede ser un cobro adelantado o "
                   "atrasado. Si no se acomoda en los próximos meses, preguntarle al cliente.")
    elif semaforo == "verde":
        lectura = "Lo que entra al banco coincide con lo facturado."
    else:
        lectura = f"Entró más plata que la facturada en {exc} de {len(con)} meses."
    return {"meses_excedente": exc, "tendencia": tend, "persistente": persistente, "lectura": lectura}


def calcular(cuit: str, hasta: str | None = None, n: int = 24, p: dict | None = None) -> dict:
    """Detalle mes por mes (los últimos `n`, hasta 36) y los acumulados de 12 y 24 meses."""
    p = p or parametros()
    hasta = hasta or ultimo_mes_cerrado()
    n = max(24, min(36, n))
    pers = _pers(hasta, n)
    vt, fuente = ventas(cuit, pers)
    lpv = lp_en_ventas(cuit, pers)
    cd = cliente_datos(cuit)
    just: dict[str, float] = {}
    for j in cd["justificados"]:
        just[j["periodo"]] = just.get(j["periodo"], 0.0) + float(j["importe"])
    juridica = cuit[:2] in ("30", "33", "34")
    tope_mes = p["tope_acred_juridica" if juridica else "tope_acred_humana"]
    filas, acum = [], 0.0
    for per in pers:
        a = acreditaciones(cuit, per)
        v = vt.get(per)
        dif = round(a["total"] - v, 2) if v is not None and a["hay_dato"] else None
        acum += dif or 0.0
        filas.append({"periodo": per, "acreditaciones": a["total"], "acred_dato": a["hay_dato"], "origen": a["origen"],
                      "detalle": a, "ventas": v, "diferencia": dif, "dif_acumulada": round(acum, 2),
                      "justificados": round(just.get(per, 0.0), 2), "lp_ventas": lpv.get(per, 0.0),
                      "supera_tope": bool(tope_mes and a["total"] > tope_mes)})
    r12, r24 = _acumulado(filas[-12:], p), _acumulado(filas[-24:], p)
    informado = [f["periodo"] for f in filas[-12:] if f["supera_tope"]]
    marca = cd.get("marca", "")
    prioridad = ("alta" if (r12["semaforo"] == "rojo" and marca == "no_deberia")
                 or (informado and r12["semaforo"] in ("amarillo", "rojo")) else "")
    mono = None
    try:
        cat = str((datos.monotributo_datos(cuit) or {}).get("categoria") or "").strip().upper()[:1]
    except Exception:       # noqa: BLE001
        cat = ""
    if cat:
        from . import monotributistas as mt
        topes = mt.categorias()["topes"]
        if cat in topes:
            a12 = round(sum(f["acreditaciones"] for f in filas[-12:]), 2)
            mono = {"categoria": cat, "acreditado_12m": a12, "tope_categoria": topes[cat], "tope_maximo": topes[mt.ORDEN[-1]],
                    "supera_categoria": a12 > topes[cat], "supera_maximo": a12 > topes[mt.ORDEN[-1]],
                    "corresponde": mt.categoria_para(a12)}
    return {"cuit": cuit, "hasta": hasta, "fuente_ventas": fuente, "filas": filas, "r12": r12, "r24": r24,
            "marca": marca, "marca_texto": MARCAS.get(marca, ""), "justificados": cd["justificados"],
            "rol_lp": cd.get("rol_lp", ""), "lp_total": round(sum(lpv.values()), 2),
            "informado_arca": informado, "tope_mensual": tope_mes, "juridica": juridica, "prioridad": prioridad,
            "monotributo": mono, "parametros": p}


def resumen(cuit: str, hasta: str | None = None, p: dict | None = None) -> dict:
    """Lo que va en la lista general y en el recuadro de la ficha."""
    r = calcular(cuit, hasta, 24, p)
    return {k: r[k] for k in ("cuit", "r12", "r24", "marca", "informado_arca", "prioridad", "monotributo", "fuente_ventas")}


def dias_mes(per: str) -> int:
    return calendar.monthrange(int(per[:4]), int(per[5:]))[1]


# ------------------------------------------------------------------ resumen guardado para el Tablero (18/12/2026)
# El Tablero (409 clientes) no puede calcular 24 meses de cada uno en el momento: lo calcula un hilo en segundo plano y
# lo guarda; el Tablero lee lo guardado. Se recalcula a las 6 horas, si cambian los parámetros o los datos del cliente.
EDAD_RESUMEN = 6 * 3600
_CORRIENDO = {"v": False}


def _ruta_res(cuit: str) -> str:
    return os.path.join(BASE(), "resumenes", f"{cuit}.json")


def _vigente(cuit: str) -> bool:
    import time
    try:
        t = os.path.getmtime(_ruta_res(cuit))
    except OSError:
        return False
    for dep in (os.path.join(BASE(), "parametros.json"), os.path.join(BASE(), f"{cuit}.json")):
        if os.path.exists(dep) and os.path.getmtime(dep) >= t:
            return False
    return time.time() - t < EDAD_RESUMEN


def resumen_guardado(cuit: str) -> dict | None:
    r = _leer(_ruta_res(cuit), None)
    return r if isinstance(r, dict) and r.get("hasta") == ultimo_mes_cerrado() else None


def guardar_resumen(cuit: str, r: dict) -> None:
    _guardar(_ruta_res(cuit), {**r, "hasta": ultimo_mes_cerrado()})


def calcular_todos(cuits: list[str]) -> None:
    """Para el hilo del Tablero: recalcula los que no tengan resumen vigente. Uno solo a la vez."""
    if _CORRIENDO["v"]:
        return
    _CORRIENDO["v"] = True
    try:
        p = parametros()
        for c in cuits:
            if _vigente(c):
                continue
            try:
                guardar_resumen(c, resumen(c, p=p))
            except Exception:       # noqa: BLE001
                continue
    finally:
        _CORRIENDO["v"] = False
