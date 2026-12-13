"""Control del archivo de ventas del Portal IVA / Libro IVA Digital antes de presentarlo (13/12/2026).

Formato RG 3685 (ancho fijo, el que importa el Portal IVA):
  · ALÍCUOTAS de ventas (62 car.): tipo 3, punto de venta 5, número 20, neto gravado 15 (2 dec.), alícuota 4, IVA 15.
    Alícuota: 0003 = 0 %, 0004 = 10,5 %, 0005 = 21 %, 0006 = 27 %, 0008 = 5 %, 0009 = 2,5 %.
  · COMPROBANTES de ventas (266 car.): fecha 8, tipo 3, punto de venta 5, número desde 20, número hasta 20, código de
    documento 2, documento 20, nombre 30, total 15, no gravado 15, percepción a no categorizados 15, exento 15,
    percepciones nacionales 15, percepciones IIBB 15, percepciones municipales 15, impuestos internos 15, moneda 3,
    tipo de cambio 10 (6 dec.), cantidad de alícuotas 1, código de operación 1, otros tributos 15, vencimiento 8.
Revisa cada renglón (IVA = neto × alícuota), duplicados, saltos de numeración, que cada comprobante tenga sus alícuotas
y que el total cierre, y, si el robot ya bajó Mis Comprobantes del mes, que esté todo lo emitido en ARCA. Para los
puesteros, además, que no haya ventas al 21 % (frutas y verduras van al 10,5 %, y la comisión sigue a lo principal).
"""
from __future__ import annotations

import re

ALICUOTAS = {3: 0.0, 4: 0.105, 5: 0.21, 6: 0.27, 8: 0.05, 9: 0.025}
NOMBRE_ALIC = {3: "0 %", 4: "10,5 %", 5: "21 %", 6: "27 %", 8: "5 %", 9: "2,5 %"}
LARGO_ALIC, LARGO_CBTE = 62, 266
TOLERANCIA = 1.0               # pesos de diferencia por redondeo
TIPOS_NC = {3, 8, 13, 53}
TIPOS_LP = {60, 61}                # cuenta de venta y líquido producto A y B: no salen en Mis Comprobantes


class ErrorPortal(ValueError):
    pass


def _texto(crudo) -> str:
    if isinstance(crudo, bytes):
        for enc in ("utf-8", "latin-1"):
            try:
                return crudo.decode(enc)
            except UnicodeDecodeError:
                continue
    return crudo or ""


def _renglones(crudo) -> list[str]:
    return [r.rstrip("\r") for r in _texto(crudo).split("\n") if r.strip()]


def _imp(s: str, dec: int = 2) -> float:
    s = s.strip()
    neg = s.startswith("-")
    v = int(re.sub(r"\D", "", s) or 0) / 10 ** dec
    return -v if neg else v


def tipo_archivo(crudo) -> str:
    """'alicuotas', 'comprobantes' o '' según el largo de los renglones."""
    rs = _renglones(crudo)
    if not rs:
        return ""
    largos = {len(r) for r in rs}
    if largos <= {LARGO_ALIC}:
        return "alicuotas"
    if largos <= {LARGO_CBTE}:
        return "comprobantes"
    m = max(largos, key=lambda l: sum(1 for r in rs if len(r) == l))
    return "alicuotas" if m == LARGO_ALIC else "comprobantes" if m == LARGO_CBTE else ""


def leer_alicuotas(crudo) -> dict:
    out, malos = [], []
    for i, r in enumerate(_renglones(crudo), 1):
        if len(r) != LARGO_ALIC or not r.isdigit():
            malos.append(i)
            continue
        out.append({"renglon": i, "tipo": int(r[0:3]), "pv": int(r[3:8]), "numero": int(r[8:28]),
                    "neto": _imp(r[28:43]), "alic": int(r[43:47]), "iva": _imp(r[47:62])})
    return {"renglones": out, "malos": malos}


def leer_comprobantes(crudo) -> dict:
    out, malos = [], []
    for i, r in enumerate(_renglones(crudo), 1):
        if len(r) != LARGO_CBTE:
            malos.append(i)
            continue
        try:
            out.append({"renglon": i, "fecha": r[0:8], "tipo": int(r[8:11]), "pv": int(r[11:16]),
                        "numero": int(r[16:36]), "hasta": int(r[36:56]), "doc_tipo": int(r[56:58]),
                        "doc": r[58:78].lstrip("0"), "nombre": r[78:108].strip(), "total": _imp(r[108:123]),
                        "no_gravado": _imp(r[123:138]), "perc_nc": _imp(r[138:153]), "exento": _imp(r[153:168]),
                        "perc_nac": _imp(r[168:183]), "perc_iibb": _imp(r[183:198]), "perc_muni": _imp(r[198:213]),
                        "internos": _imp(r[213:228]), "moneda": r[228:231], "cambio": _imp(r[231:241], 6) or 1.0,
                        "cant_alic": int(r[241:242] or 0), "cod_op": r[242:243], "otros": _imp(r[243:258])})
        except ValueError:
            malos.append(i)
    return {"renglones": out, "malos": malos}


def _f(v: float) -> str:
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _cbte(t, pv, n) -> str:
    return f"tipo {t} {pv:05d}-{n:08d}"


def controlar(alic: dict | None, cbtes: dict | None = None, emitidos_arca: set | None = None,
              puestero: bool = False, pv_otras: set | None = None) -> dict:
    """Alertas [(nivel, texto)] y totales por alícuota. emitidos_arca: {(tipo, pv, número)} de Mis Comprobantes."""
    al: list[tuple[str, str]] = []
    ra = (alic or {}).get("renglones") or []
    rc = (cbtes or {}).get("renglones") or []
    if alic and alic.get("malos"):
        al.append(("error", f"{len(alic['malos'])} renglón(es) del archivo de alícuotas no tienen el formato "
                            f"(62 caracteres, solo números): renglón {', '.join(map(str, alic['malos'][:5]))}"))
    if cbtes and cbtes.get("malos"):
        al.append(("error", f"{len(cbtes['malos'])} renglón(es) del archivo de comprobantes no tienen 266 caracteres: "
                            f"renglón {', '.join(map(str, cbtes['malos'][:5]))}"))
    # --- renglón por renglón
    totales: dict[int, dict] = {}
    mal_cod, mal_iva, vistos, dup = [], [], set(), []
    for x in ra:
        t = totales.setdefault(x["alic"], {"neto": 0.0, "iva": 0.0, "n": 0})
        signo = -1 if x["tipo"] in TIPOS_NC else 1
        t["neto"] += signo * x["neto"]
        t["iva"] += signo * x["iva"]
        t["n"] += 1
        if x["alic"] not in ALICUOTAS:
            mal_cod.append(x)
        elif abs(x["neto"] * ALICUOTAS[x["alic"]] - x["iva"]) > TOLERANCIA:
            mal_iva.append(x)
        k = (x["tipo"], x["pv"], x["numero"], x["alic"])
        if k in vistos:
            dup.append(x)
        vistos.add(k)
    if mal_cod:
        al.append(("error", f"{len(mal_cod)} renglón(es) con código de alícuota que no existe "
                            f"(p. ej. {mal_cod[0]['alic']:04d} en el renglón {mal_cod[0]['renglon']})"))
    if mal_iva:
        x = mal_iva[0]
        al.append(("error", f"{len(mal_iva)} renglón(es) donde el IVA no es el neto por la alícuota: p. ej. "
                            f"{_cbte(x['tipo'], x['pv'], x['numero'])}, neto {_f(x['neto'])} al {NOMBRE_ALIC[x['alic']]} "
                            f"da {_f(x['neto'] * ALICUOTAS[x['alic']])} y dice {_f(x['iva'])}"))
    if dup:
        x = dup[0]
        al.append(("error", f"{len(dup)} comprobante(s) repetido(s) con la misma alícuota: p. ej. "
                            f"{_cbte(x['tipo'], x['pv'], x['numero'])} (renglón {x['renglon']})"))
    otras = pv_otras or set()
    x21 = [x for x in ra if x["alic"] == 5 and x["pv"] not in otras] if puestero else []
    if puestero and otras and any(x["alic"] == 5 and x["pv"] in otras for x in ra):
        al.append(("info", "ventas al 21 % de los puntos de venta de otras actividades ("
                           + ", ".join(f"{p:05d}" for p in sorted(otras)) + "): no se controlan como verdura"))
    if x21:                                      # 13/12/2026 (Gaby): puede ser legítimo (fletes, alquiler de vehículos…)
        al.append(("revisar", f"{len(x21)} renglón(es) al 21 % (neto {_f(sum(x['neto'] for x in x21))}): la fruta y verdura va al "
                              "10,5 % y la comisión sigue a lo principal; si es otra actividad (flete, alquiler), facturala por su "
                              "propio punto de venta y cargalo en la ficha del puestero; ver el detalle de "
                              + ", ".join(_cbte(x["tipo"], x["pv"], x["numero"]) for x in x21[:8])
                              + (" …" if len(x21) > 8 else "")))
    # --- numeración (con el archivo de comprobantes, con desde/hasta; si no, con los números de alícuotas)
    nums: dict[tuple, set] = {}
    if rc:
        for c in rc:
            for n in range(c["numero"], min(c["hasta"], c["numero"] + 5000) + 1):
                nums.setdefault((c["tipo"], c["pv"]), set()).add(n)
    else:
        for x in ra:
            nums.setdefault((x["tipo"], x["pv"]), set()).add(x["numero"])
    for (t, pv), ns in sorted(nums.items()):
        faltan = [n for n in range(min(ns), max(ns) + 1) if n not in ns]
        if faltan and (rc or t in (1, 2, 3, 201, 202, 203)):     # B/C sin el archivo de comprobantes: no es concluyente
            al.append(("revisar", f"tipo {t} punto de venta {pv:05d}: faltan {len(faltan)} número(s) entre el "
                                  f"{min(ns)} y el {max(ns)} (p. ej. {faltan[0]}): ¿anulados o sin declarar?"))
    # --- comprobantes contra alícuotas
    if rc:
        por_cbte: dict[tuple, list] = {}
        for x in ra:
            por_cbte.setdefault((x["tipo"], x["pv"], x["numero"]), []).append(x)
        sin_alic, cant_mal, total_mal, huerfanas = [], [], [], []
        claves_c = set()
        for c in rc:
            k = (c["tipo"], c["pv"], c["numero"])
            claves_c.add(k)
            ls = por_cbte.get(k, [])
            if c["cant_alic"] and not ls:
                sin_alic.append(c)
            elif ls and len(ls) != c["cant_alic"]:
                cant_mal.append(c)
            if ls:
                suma = (sum(x["neto"] + x["iva"] for x in ls) + c["no_gravado"] + c["perc_nc"] + c["exento"]
                        + c["perc_nac"] + c["perc_iibb"] + c["perc_muni"] + c["internos"] + c["otros"])
                if abs(suma - c["total"]) > TOLERANCIA:
                    total_mal.append((c, suma))
        huerfanas = sorted({k for k in por_cbte if k not in claves_c})
        if sin_alic:
            c = sin_alic[0]
            al.append(("error", f"{len(sin_alic)} comprobante(s) sin sus renglones en el archivo de alícuotas "
                                f"(p. ej. {_cbte(c['tipo'], c['pv'], c['numero'])})"))
        if cant_mal:
            c = cant_mal[0]
            al.append(("error", f"{len(cant_mal)} comprobante(s) donde la cantidad de alícuotas no coincide con los "
                                f"renglones (p. ej. {_cbte(c['tipo'], c['pv'], c['numero'])} dice {c['cant_alic']})"))
        if total_mal:
            c, s = total_mal[0]
            al.append(("error", f"{len(total_mal)} comprobante(s) cuyo total no cierra con neto + IVA + los demás "
                                f"importes (p. ej. {_cbte(c['tipo'], c['pv'], c['numero'])}: total {_f(c['total'])}, "
                                f"suma {_f(s)})"))
        if huerfanas:
            k = huerfanas[0]
            al.append(("error", f"{len(huerfanas)} renglón(es) de alícuotas de comprobantes que no están en el archivo "
                                f"de comprobantes (p. ej. {_cbte(*k)})"))
        a_cf = [c for c in rc if c["tipo"] in (1, 2, 3) and c["doc_tipo"] == 99]
        if a_cf:
            c = a_cf[0]
            al.append(("error", f"{len(a_cf)} factura(s) A sin CUIT del comprador (p. ej. "
                                f"{_cbte(c['tipo'], c['pv'], c['numero'])})"))
    # --- contra Mis Comprobantes
    if emitidos_arca is not None:
        en_archivo = set()
        for (t, pv), ns in nums.items():
            en_archivo |= {(t, pv, n) for n in ns}
        if rc:
            falta = sorted(emitidos_arca - en_archivo)
        else:                                      # solo alícuotas: B/C a consumidor final pueden ir agrupados
            falta = sorted(k for k in emitidos_arca - en_archivo if k[0] in (1, 2, 3, 201, 202, 203))
        sobra_todo = sorted(en_archivo - emitidos_arca)
        sobra = [k for k in sobra_todo if k[0] not in TIPOS_LP]
        lp = len(sobra_todo) - len(sobra)
        if lp:
            al.append(("info", f"{lp} líquido(s) producto (tipo 60/61) en el archivo: no salen en Mis Comprobantes, no se controlan contra ARCA"))
        if falta:
            al.append(("error", f"{len(falta)} comprobante(s) emitidos en ARCA (Mis Comprobantes) que no están en el "
                                f"archivo (p. ej. {_cbte(*falta[0])}): débito sin declarar"))
        if sobra:
            al.append(("revisar", f"{len(sobra)} comprobante(s) del archivo que no figuran emitidos en Mis Comprobantes "
                                  f"(p. ej. {_cbte(*sobra[0])}): ¿tienen CAE?"))
    tot = [{"alic": NOMBRE_ALIC.get(a, f"{a:04d}"), "n": v["n"], "neto": round(v["neto"], 2), "iva": round(v["iva"], 2)}
           for a, v in sorted(totales.items())]
    return {"alertas": al, "totales": tot, "n_alicuotas": len(ra), "n_comprobantes": len(rc),
            "neto": round(sum(t["neto"] for t in tot), 2), "iva": round(sum(t["iva"] for t in tot), 2),
            "errores": sum(1 for n, _ in al if n == "error"), "revisar": sum(1 for n, _ in al if n == "revisar")}


def cuit_periodo_de_nombre(nombre: str) -> tuple[str, str]:
    """'20-12345678-9_2026-10_..._rg3685_alicuotas.txt' -> ('20123456789', '2026-10'), si el nombre los trae."""
    m = re.search(r"(\d{2})-?(\d{8})-?(\d)", nombre or "")
    p = re.search(r"(20\d{2})-?(0[1-9]|1[0-2])", (nombre or "")[m.end():] if m else (nombre or ""))
    return ("".join(m.groups()) if m else "", f"{p[1]}-{p[2]}" if p else "")
