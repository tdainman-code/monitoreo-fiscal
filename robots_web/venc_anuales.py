"""Alertas previas de presentaciones anuales y regímenes de información (Gaby, 30/11/2026). Por ahora personas jurídicas.

Obligaciones (pedido de Gaby): Ganancias sociedades, Estados contables, Precios de transferencia, Participaciones
societarias y rentas pasivas, Bienes Personales Acciones y Participaciones, Fideicomisos, CM05.

De dónde sale cada fecha, en este orden:
  1. Los "Vencimientos" de Cuentas Tributarias del propio cliente (los lee el robot en cada corrida): es la fecha de
     ARCA para ese CUIT.
  2. La agenda del año (AGENDA, cargada de la "Agenda Vencimientos ANUAL 2026" del Consejo, v10, que trae lo publicado
     por ARCA, AGIP, ARBA y Comisión Arbitral) por terminación de CUIT y, en Ganancias, por mes de cierre
     (la DDJJ vence en el 5° mes posterior al cierre). Se actualiza una vez por mes (agenda_extra.json).
Avisos: 20, 15 y 10 días antes al encargado; si faltan 5 días o menos y no está marcada como presentada, también a los
administradores y al supervisor.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, timedelta

from . import datos

BASE = os.environ.get("ROBOTS_WEB_DATOS", "/var/lib/robots-web")
AVISOS_DIAS = (20, 15, 10)
# Precios de transferencia (Gaby 1/12/2026): solo importadores habituales con ventas anuales de al menos este importe.
# None = todavía no definido: se muestran todos los importadores con la marca "revisar umbral".
UMBRAL_VENTAS_PT: float | None = None
CM05_MES_ESTIMADO = 7          # Gaby: el CM05 vence después de Ganancias de las personas jurídicas, en general en julio
URGENTE = 5

# Agenda 2026 (Consejo, v10). Ganancias sociedades: día del mes por terminación de CUIT (0-3 / 4-6 / 7-9).
AGENDA = {
    2026: {
        "ganancias_soc": {1: (13, 14, 15), 2: (13, 18, 19), 3: (13, 16, 17), 4: (13, 14, 15), 5: (13, 14, 15),
                          6: (16, 17, 18), 7: (13, 14, 15), 8: (13, 14, 18), 9: (14, 15, 16), 10: (13, 14, 15),
                          11: (13, 16, 17), 12: (14, 15, 16)},
        "bp_acciones": ("2026-06-11", "2026-06-12", "2026-06-16"),          # período 2025, presentación
        "part_soc": ("2026-07-28", "2026-07-29", "2026-07-30"),             # participaciones societarias y rentas pasivas 2025
        "cm05": None, "precios_transf": None, "fideicomisos": None,          # a completar (no están en la agenda)
    },
}
NOMBRES = {"ganancias_soc": "Ganancias sociedades (DDJJ)", "eecc": "Estados contables (presentación en ARCA)",
           "bp_acciones": "Bienes Personales Acciones y Participaciones", "part_soc": "Participaciones societarias y rentas pasivas",
           "cm05": "CM05 (DDJJ anual Convenio Multilateral)", "precios_transf": "Precios de transferencia",
           "fideicomisos": "Régimen de información de fideicomisos"}
# cómo se reconoce cada una en los Vencimientos de Cuentas Tributarias (impuesto / concepto)
EN_SCT = {"ganancias_soc": r"^\s*0*10\s*-.*GANANCIAS\s+SOC|GANANCIAS\s+SOCIEDADES",
          "bp_acciones": r"^\s*0*211\b|ACCIONES\s+Y\s+PARTICIPACIONES",
          "part_soc": r"PARTICIPACIONES\s+SOCIETARIAS|RENTAS\s+PASIVAS",
          "precios_transf": r"PRECIOS\s+DE\s+TRANSFERENCIA",
          "fideicomisos": r"FIDEICOMISO"}
MESES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
         "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}


def _ruta(n: str) -> str:
    os.makedirs(os.path.join(BASE, "venc_anuales"), exist_ok=True)
    return os.path.join(BASE, "venc_anuales", n)


def _leer(n: str, defecto):
    try:
        with open(_ruta(n), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


def _guardar(n: str, v) -> None:
    tmp = _ruta(n) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(v, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _ruta(n))


def agenda(anio: int) -> dict:
    """La agenda del año: la del código más lo cargado después (agenda_extra.json, la actualización mensual)."""
    a = json.loads(json.dumps(AGENDA.get(anio) or {}))
    if "ganancias_soc" in a:
        a["ganancias_soc"] = {int(m): tuple(x) for m, x in a["ganancias_soc"].items()}
    extra = (_leer("agenda_extra.json", {}) or {}).get(str(anio)) or {}
    for k, v in extra.items():
        if k == "ganancias_soc" and isinstance(v, dict):
            a.setdefault("ganancias_soc", {}).update({int(m): tuple(x) for m, x in v.items()})
        else:
            a[k] = v
    return a


def guardar_agenda_extra(anio: int, datos_: dict) -> None:
    d = _leer("agenda_extra.json", {}) or {}
    d.setdefault(str(anio), {}).update(datos_)
    _guardar("agenda_extra.json", d)


def _grupo(cuit: str) -> int:
    u = int(cuit[-1])
    return 0 if u <= 3 else (1 if u <= 6 else 2)


def es_persona_juridica(cuit: str) -> bool:
    return cuit[:2] in ("30", "33", "34")


def _mes_cierre(cuit: str) -> int:
    from . import usuarios
    t = str((usuarios.datos_cliente(cuit) or {}).get("mes_cierre") or "").strip().lower()
    if t.isdigit() and 1 <= int(t) <= 12:
        return int(t)
    return MESES.get(t, 12)                            # sin mes de cierre en la ficha: 31/12 (como Deuda al cierre)


def _desde_sct(cuit: str) -> dict:
    """{obligación: fecha} de los Vencimientos de Cuentas Tributarias del cliente."""
    out = {}
    s = datos.situacion(cuit)
    for v in (s.get("sct") or {}).get("vencimientos") or []:
        txt = f"{v.get('impuesto') or ''} {v.get('concepto') or ''} {v.get('subconcepto') or ''}"
        f = str(v.get("vencimiento") or "")[:10]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", f):
            continue
        for k, pat in EN_SCT.items():
            if re.search(pat, txt, re.I) and (k not in out or f < out[k]):
                out[k] = f
    return out


def proximos(cuit: str, hoy: date | None = None, horizonte: int = 30) -> list[dict]:
    """Obligaciones anuales del cliente que vencen en los próximos `horizonte` días."""
    hoy = hoy or date.today()
    if not es_persona_juridica(cuit):
        return []
    g = _grupo(cuit)
    fechas: dict[str, tuple[str, str]] = {k: (f, "Cuentas Tributarias") for k, f in _desde_sct(cuit).items()}
    for anio in (hoy.year, hoy.year + 1):
        ag = agenda(anio)
        if not ag:
            continue
        mc = _mes_cierre(cuit)
        mv = (mc + 5 - 1) % 12 + 1                     # 5° mes posterior al cierre (cae en este año o en el siguiente)
        dias = (ag.get("ganancias_soc") or {}).get(mv)
        if dias:
            f = date(anio, mv, dias[g]).isoformat()
            if "ganancias_soc" not in fechas and f >= hoy.isoformat():
                fechas["ganancias_soc"] = (f, f"agenda {anio}")
        if not ag.get("cm05") and "cm05" not in fechas:          # sin fecha publicada: julio, estimado (Gaby)
            f = date(anio, CM05_MES_ESTIMADO, 15).isoformat()
            if f >= hoy.isoformat():
                fechas["cm05"] = (f, "estimada (en general en julio): confirmar la fecha de la Comisión Arbitral")
        for k in ("bp_acciones", "part_soc", "cm05", "precios_transf", "fideicomisos"):
            v = ag.get(k)
            if not v or k in fechas:
                continue
            f = v[g] if isinstance(v, (list, tuple)) else str(v)
            if f >= hoy.isoformat():
                fechas[k] = (f, f"agenda {anio}")
    if "ganancias_soc" in fechas:
        fechas.setdefault("eecc", fechas["ganancias_soc"])    # los estados contables se presentan con la DDJJ
    from . import usuarios
    d = usuarios.datos_cliente(cuit) or {}
    if "convenio" not in str(d.get("regimen_iibb") or "").lower():
        fechas.pop("cm05", None)
    es_fideicomiso = re.search(r"fideicomiso", f"{datos.registral(cuit).get('forma_juridica') or ''} {d.get('forma_juridica') or ''}", re.I)
    if not es_fideicomiso and (fechas.get("fideicomisos") or ("", ""))[1] != "Cuentas Tributarias":
        fechas.pop("fideicomisos", None)
    if "precios_transf" in fechas:
        ok_pt, nota_pt = aplica_precios_transf(cuit)
        if not ok_pt:
            fechas.pop("precios_transf")
        elif nota_pt:
            fechas["precios_transf"] = (fechas["precios_transf"][0], f"{fechas['precios_transf'][1]} · {nota_pt}")
    hechas = _leer("presentadas.json", {}) or {}
    out = []
    for k, (f, fuente) in fechas.items():
        dd = (date.fromisoformat(f) - hoy).days
        if 0 <= dd <= horizonte:
            clave = f"{cuit}:{k}:{f[:4]}"
            out.append({"cuit": cuit, "obligacion": k, "nombre": NOMBRES.get(k, k), "fecha": f, "dias": dd, "fuente": fuente,
                        "presentada": hechas.get(clave), "clave": clave})
    return sorted(out, key=lambda x: x["fecha"])


def es_importador(cuit: str) -> bool:
    """Operador aduanero IMPORTADOR según el Sistema Registral (Registro Aduanero) que baja el robot."""
    adu = (datos.registral(cuit).get("aduana") or {})
    return bool(re.search(r"IMPORT", str(adu.get("operador") or ""), re.I))


def ventas_anuales(cuit: str) -> float | None:
    try:
        from . import analisis
        meses = analisis.resultado_mensual(cuit)[-12:]
    except Exception:
        return None
    return round(sum(m.get("ventas") or 0 for m in meses), 2) if meses else None


def aplica_precios_transf(cuit: str) -> tuple[bool, str]:
    """(corresponde avisar, nota). Solo importadores habituales y, si hay umbral definido, con ventas desde ese importe."""
    if not es_importador(cuit):
        return False, ""
    if UMBRAL_VENTAS_PT is None:
        return True, "importador: revisar si supera el umbral de ventas"
    v = ventas_anuales(cuit)
    if v is None:
        return True, "importador: sin ventas leídas para comparar con el umbral"
    return (v >= UMBRAL_VENTAS_PT), ""


def marcar(clave: str, usuario: str, presentada: bool = True) -> None:
    d = _leer("presentadas.json", {}) or {}
    if presentada:
        d[clave] = {"por": usuario, "fecha": date.today().isoformat()}
    else:
        d.pop(clave, None)
    _guardar("presentadas.json", d)


def para_avisar(cuits: list[str], hoy: date | None = None) -> dict:
    """{'encargado': [...], 'urgentes': [...]} de lo que hay que avisar hoy (20, 15 y 10 días; urgentes ≤ 5 días)."""
    hoy = hoy or date.today()
    enc, urg = [], []
    for c in cuits:
        for x in proximos(c, hoy, 20):
            if x["presentada"]:
                continue
            if x["dias"] in AVISOS_DIAS:
                enc.append(x)
            if x["dias"] <= URGENTE:
                urg.append(x)
    return {"encargado": enc, "urgentes": urg}
