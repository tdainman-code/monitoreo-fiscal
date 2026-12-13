"""Sueldos · revisión del Libro de Sueldos Digital ANTES de subirlo a ARCA (13/12/2026).

Onvio (Sueldos y Jornales -> Aplicativos externos -> Libro de Sueldos Digital -> Emitir, con "Generar reporte de
control") baja una planilla con el contenido del envío, una hoja por registro:
  Registro 1  envío: CUIT, identificación (SJ), período, tipo de liquidación, número, días base, cantidad de reg. 04
  Registro 2  empleados: CUIL, legajo, dependencia, CBU, días para el tope, fecha de pago, fecha de rúbrica, forma de pago
  Registro 3  conceptos: CUIL, código, cantidad, unidades, importe, Débito/Crédito, período de ajuste
  Registro 4  datos para el F.931: situación de revista, días, obra social, remuneración bruta, bases imponibles 1 a 10,
              importe a detraer (art. 23 Ley 27.541)
  Registro 5  datos complementarios
Este módulo lo lee y controla lo que hace que el F.931 salga mal o que ARCA rebote el envío. No modifica nada: dice
qué revisar (y, más adelante, armará el archivo corregido).
"""
from __future__ import annotations

import io
import re

TOLERANCIA = 1.0


class ErrorLSD(Exception):
    pass


def _p(v: float) -> str:
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _num(v) -> float:
    t = str(v if v is not None else "").strip()
    if not t or t.lower() == "nan":
        return 0.0
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return 0.0


def _txt(v) -> str:
    t = "" if v is None else str(v)
    return "" if t.lower() == "nan" else t.strip()


def _hojas(contenido: bytes) -> dict[str, list[dict]]:
    """Planilla del reporte de control de Onvio -> {"1": [filas], "2": [...], ...} con los títulos como claves."""
    try:
        from python_calamine import CalamineWorkbook
        wb = CalamineWorkbook.from_filelike(io.BytesIO(contenido))
        hojas = {n: wb.get_sheet_by_name(n).to_python(skip_empty_area=False) for n in wb.sheet_names}
    except ImportError:
        try:
            import pandas as pd
            hojas = {n: [list(df.columns)] + df.astype(str).values.tolist()
                     for n, df in pd.read_excel(io.BytesIO(contenido), sheet_name=None, header=None, dtype=str).items()}
        except Exception as e:
            raise ErrorLSD(f"No pude abrir la planilla: {e}")
    out: dict[str, list[dict]] = {}
    for nombre, filas in hojas.items():
        m = re.match(r"(?i)\s*registro\s*(\d)", str(nombre))
        if not m or not filas:
            continue
        cab = [_txt(c) for c in filas[0]]
        out[m[1]] = [{cab[i]: (f[i] if i < len(f) else "") for i in range(len(cab)) if cab[i]}
                     for f in filas[1:] if any(_txt(x) for x in f)]
    if "1" not in out or "4" not in out:
        raise ErrorLSD("No es el reporte de control del Libro de Sueldos Digital (faltan las hojas Registro 1 y Registro 4)")
    return out


def _col(fila: dict, patron: str) -> str:
    for k, v in fila.items():
        if re.search(patron, k, re.I):
            return _txt(v)
    return ""


def leer(contenido: bytes) -> dict:
    h = _hojas(contenido)
    r1 = h["1"][0] if h["1"] else {}
    envio = {"cuit": _col(r1, r"^CUIT"), "identificacion": _col(r1, r"Identificaci"), "periodo": _col(r1, r"Per[ií]odo"),
             "tipo": _col(r1, r"Tipo"), "numero": _col(r1, r"N[uú]mero"), "dias_base": int(_num(_col(r1, r"D[ií]as base")) or 30),
             "cantidad_04": int(_num(_col(r1, r"Cantidad")))}
    emp: dict[str, dict] = {}
    for f in h.get("2", []):
        c = _col(f, r"^CUIL")
        emp[c] = {"cuil": c, "legajo": _col(f, r"Legajo").lstrip("0"), "dependencia": _col(f, r"Dependencia"),
                  "cbu": re.sub(r"\D", "", _col(f, r"CBU")), "fecha_pago": _col(f, r"Fecha de pago"),
                  "fecha_rubrica": _col(f, r"r[uú]brica"), "forma_pago": _col(f, r"Forma de pago"), "conceptos": []}
    for f in h.get("3", []):
        c = _col(f, r"^CUIL")
        e = emp.setdefault(c, {"cuil": c, "legajo": "", "dependencia": "", "conceptos": []})
        e["conceptos"].append({"codigo": _col(f, r"C[oó]digo"), "cantidad": _num(_col(f, r"Cantidad")),
                               "importe": _num(_col(f, r"Importe")), "dc": _col(f, r"D[eé]bito").upper()[:1]})
    for f in h["4"]:
        c = _col(f, r"^CUIL")
        e = emp.setdefault(c, {"cuil": c, "legajo": "", "dependencia": "", "conceptos": []})
        e.update({"obra_social": _col(f, r"C[oó]digo Obra social"), "dias": int(_num(_col(f, r"d[ií]as trabajados"))),
                  "revista": [(_col(f, rf"^Situaci[oó]n de Revista {i}$"), _col(f, rf"D[ií]a inicio Situaci[oó]n de Revista {i}"))
                              for i in (1, 2, 3)],
                  "bruta": _num(_col(f, r"Remuneraci[oó]n bruta")), "base1": _num(_col(f, r"^Base imponible 1$")),
                  "base9": _num(_col(f, r"^Base imponible 9$")), "detraer": _num(_col(f, r"detraer")),
                  "base4": _num(_col(f, r"^Base imponible 4$")), "base8": _num(_col(f, r"^Base imponible 8$")),
                  "dif_os": _num(_col(f, r"Diferencial Aportes OS")),
                  "cct": _col(f, r"Marca CCT"), "scvo": _col(f, r"Marca SCVO"), "modalidad": _col(f, r"modalidad")})
    return {"envio": envio, "empleados": list(emp.values()), "registro5": len(h.get("5", []))}


def controlar(d: dict, f931_presentado: dict | None = None, socios: list[str] | None = None) -> dict:
    """Alertas por empleado y del envío. Cada alerta: (nivel, texto); nivel 'error' (el F.931 sale mal o rebota) o
    'revisar' (puede estar bien, hay que mirarlo)."""
    env, al_env = d["envio"], list(d.get("alertas_previas") or [])
    emps = [e for e in d["empleados"] if e.get("cuil")]
    con04 = [e for e in emps if "bruta" in e]
    if env["cantidad_04"] and env["cantidad_04"] != len(con04):
        al_env.append(("error", f"el registro 01 dice {env['cantidad_04']} empleados y hay {len(con04)} en el registro 04"))
    if any(not e.get("fecha_rubrica") for e in emps if "fecha_pago" in e):
        al_env.append(("revisar", "fecha de rúbrica vacía"))
    detr_mes = max((e.get("detraer") or 0 for e in con04 if e.get("dias") == env["dias_base"]), default=0)
    for e in emps:
        al = []
        cred = sum(c["importe"] for c in e["conceptos"] if c["dc"] == "C")
        deb = sum(c["importe"] for c in e["conceptos"] if c["dc"] == "D")
        e.update({"creditos": round(cred, 2), "debitos": round(deb, 2), "neto": round(cred - deb, 2)})
        e["socio"] = e["cuil"] in (socios or [])
        if e["socio"]:
            # 13/12/2026 (Gaby): los socios no tributan cargas sociales: no van al F.931 (registro 04) con bases
            if e.get("base1") or e.get("base9"):
                al.append(("error", f"es SOCIO y va al F.931 con base imponible {_p(e.get('base1') or e.get('base9'))}: "
                                    "los socios no tributan cargas sociales, sacarlo del envío del F.931"))
        elif "bruta" not in e:
            al.append(("error", "tiene conceptos pero no está en el registro 04 (no va al F.931)"))
        else:
            if abs(cred - e["bruta"]) > TOLERANCIA:
                al.append(("error", f"los conceptos a favor suman {_p(cred)} y la remuneración bruta es {_p(e['bruta'])}: "
                                    "algún descuento (días no trabajados, ausencias) está cargado como débito en vez de "
                                    "restar del haber; revisar cómo está asociado el concepto"))
            if e["bruta"] > 0 and re.fullmatch(r"0*", e.get("obra_social") or ""):
                al.append(("error", "sin obra social (código 000000) y con remuneración"))
            if e["bruta"] > 0 and deb == 0:
                al.append(("error", "no tiene ningún descuento (ni jubilación ni obra social) y sí bases imponibles: el F.931 "
                                    "calcula aportes que no se retuvieron. ¿Es un socio? Si lo es, marcalo como socio"))
                e["posible_socio"] = True
            elif e.get("base1") and deb / e["base1"] < 0.15:
                al.append(("revisar", f"los descuentos son solo el {deb / e['base1']:.0%} de la base".replace("%", " %")))
            if e.get("dias") and e["dias"] < env["dias_base"]:
                rev = [r for r in e.get("revista") or [] if r[0]]
                if len(rev) <= 1:
                    al.append(("revisar", f"trabajó {e['dias']} días y la situación de revista no cambia en el mes "
                                          "(¿alta, baja o licencia sin la situación que corresponde?)"))
                if detr_mes and abs((e.get("detraer") or 0) - detr_mes * e["dias"] / env["dias_base"]) > 1:
                    al.append(("revisar", "el importe a detraer no es proporcional a los días"))
            b48 = max(e.get("base4") or 0, e.get("base8") or 0)
            if e["bruta"] and b48 > e["bruta"] * 1.5:
                al.append(("revisar", f"la base de obra social ({_p(b48)}) es casi el doble de la remuneración ({_p(e['bruta'])})"
                                      + (f": parece la base diferencial ({_p(e['dif_os'])}) sumada dos veces" if e.get("dif_os")
                                         and abs(b48 - 2 * e["dif_os"]) < 1 else "")
                                      + ". Si es tiempo parcial con aporte diferencial puede estar bien; si no, la obra social sale duplicada"))
            if e.get("cct") != e.get("scvo") and e.get("cct") in ("0", "1"):
                al.append(("revisar", "marca de convenio y de seguro de vida distintas"))
        fp = e.get("forma_pago")
        if fp == "3" and not e.get("cbu"):
            al.append(("error", "forma de pago por acreditación en cuenta sin CBU"))
        if any(c["cantidad"] >= 999 for c in e["conceptos"]):
            al.append(("revisar", "concepto con cantidad 999"))
        e["alertas"] = al
    tot = {"empleados": len(con04), "bruta": round(sum(e["bruta"] for e in con04), 2),
           "base1": round(sum(e.get("base1") or 0 for e in con04), 2), "neto": round(sum(e["neto"] for e in emps), 2)}
    if f931_presentado:
        rem = float(f931_presentado.get("Remuneración total (con no remunerativos)") or 0)
        n = int(f931_presentado.get("Empleados") or 0)
        if n and n != tot["empleados"]:
            al_env.append(("revisar", f"el F.931 presentado tiene {n} empleados y el envío {tot['empleados']}"))
        if rem and abs(rem - tot["bruta"]) > 100:
            al_env.append(("revisar", f"el F.931 presentado declara {_p(rem)} y el envío suma {_p(tot['bruta'])}"))
    return {"envio": env, "alertas": al_env, "empleados": emps, "totales": tot,
            "errores": sum(1 for a in al_env if a[0] == "error") + sum(1 for e in emps for a in e["alertas"] if a[0] == "error"),
            "revisar": sum(1 for a in al_env if a[0] == "revisar") + sum(1 for e in emps for a in e["alertas"] if a[0] == "revisar")}


# ------------------------------------------------------------------ configuración del LSD en Onvio (13/12/2026)
# Onvio: Libro de Sueldos Digital -> Configurar -> Exportar -> A Excel ("Empresa_NNNN_Configuración_LSD_AAAAMMDD.xls"):
#   hoja "Configuración de LSD": de qué concepto puente sale cada campo del registro 04 ("Ninguno" = vacío)
#   hoja "Conf. de Bases Imp. para LSD": conceptos de cada base (detracción, licencias, adelantos, indemnizaciones…)
#   hoja "Conf. de Bases Imp. Ap. y Cont.": aguinaldo, vacaciones y días que no generan cargas
CAMPOS_CLAVE = {
    "Cantidad de días no trabajados": ("revisar", "sin concepto de días no trabajados: quien trabaja parte del mes (alta, "
                                                  "baja, licencia) va con los días mal en el F.931"),
    "Remuneración bruta": ("error", "sin concepto para la remuneración bruta"),
    "Base imponible 1": ("error", "sin concepto para la base imponible 1"),
    "Cantidad de días Trabajados": ("error", "sin concepto para los días trabajados"),
}


def leer_config(contenido: bytes) -> dict:
    try:
        from python_calamine import CalamineWorkbook
        wb = CalamineWorkbook.from_filelike(io.BytesIO(contenido))
        hojas = {n: wb.get_sheet_by_name(n).to_python(skip_empty_area=False) for n in wb.sheet_names}
    except ImportError:
        import pandas as pd
        hojas = {n: [list(df.columns)] + df.astype(str).values.tolist()
                 for n, df in pd.read_excel(io.BytesIO(contenido), sheet_name=None, header=None, dtype=str).items()}
    campos: dict[str, list[str]] = {}
    for nombre, filas in hojas.items():
        if not filas or not re.match(r"(?i)conf", str(nombre)):
            continue
        cab = [_txt(c) for c in filas[0]]
        for i, k in enumerate(cab):
            if not k:
                continue
            vals = [_txt(f[i]) for f in filas[1:] if i < len(f) and _txt(f[i])]
            campos.setdefault(k, [])
            campos[k] += [v for v in vals if v not in campos[k]]
    if not any(re.search(r"(?i)base imponible 1", k) for k in campos):
        raise ErrorLSD("No es la configuración del Libro de Sueldos Digital exportada de Onvio")
    return campos


def controlar_config(campos: dict[str, list[str]]) -> dict:
    # 13/12/2026: "Detracción Contribución SAC" vacío NO es problema: con esa configuración Onvio igual detrae la mitad
    # sobre el aguinaldo (visto en el 2do SAC 2026 de un cliente: 3.501,84 del mes + 1.750,92 del SAC).
    al, vacios = [], []
    for k, vals in campos.items():
        if not vals or all(re.fullmatch(r"(?i)ninguno|nan|false", v) for v in vals):
            vacios.append(k)
    for clave, (nivel, texto) in CAMPOS_CLAVE.items():
        if any(k.startswith(clave) for k in vacios):
            al.append((nivel, f"{clave}: {texto}"))
    for b, dif in (("Base imponible 4", "L291"), ("Base imponible 8", "L282")):
        if any(v.startswith(dif) for v in campos.get(b) or []):
            al.append(("revisar", f"{b} suma la base diferencial de obra social ({dif}) además de la base común: a los de "
                                  "tiempo parcial con diferencial la base de obra social les sale casi al doble"))
    tipo = next((v[0] for k, v in campos.items() if k.startswith("Tipo de Empleador") and v), "")
    red = next((v[0] for k, v in campos.items() if k.startswith("Corresponde Reducciones") and v), "")
    dias_sin = next((v for k, v in campos.items() if re.search(r"(?i)d[ií]as que no generan cargas", k)), [])
    return {"alertas": al, "vacios": sorted(vacios), "tipo_empleador": tipo, "reducciones": red,
            "dias_sin_cargas": dias_sin, "campos": campos}


# ------------------------------------------------------------------ el TXT que se sube a ARCA (13/12/2026)
# Largo fijo (relevado con el archivo que genera Onvio, montos con 2 decimales sin coma):
#   01 (35): 01 CUIT(11) identificación(2) período(6) tipo(1) número(5) días base(2) cantidad de registros 04(6)
#   02 (115): 02 CUIL(11) legajo(10) dependencia(50) CBU(22) días tope(3) fecha pago(8) fecha rúbrica(8) forma pago(1)
#   03 (51): 03 CUIL(11) concepto(10) cantidad(5) unidades(1) importe(15) D/C(1) período ajuste(6)
#   04 (370): 04 CUIL(11) y los datos para el F.931 (ver R04)
R04 = [("cuil", 11), ("conyuge", 1), ("hijos", 2), ("cct", 1), ("scvo", 1), ("reduccion", 1), ("tipo_empresa", 1),
       ("tipo_operacion", 1), ("situacion", 2), ("condicion", 2), ("actividad", 3), ("modalidad", 3), ("siniestrado", 2),
       ("localidad", 2), ("rev1", 2), ("dia1", 2), ("rev2", 2), ("dia2", 2), ("rev3", 2), ("dia3", 2), ("dias", 2),
       ("horas", 3), ("pct_aporte_adic", 5), ("contrib_tarea_dif", 5), ("obra_social", 6), ("adherentes", 2)]
R04_MONTOS = (["aporte_adic_os", "contrib_adic_os", "dif_aporte_os", "dif_contrib_os", "dif_lrt", "maternidad", "bruta"]
              + [f"base{i}" for i in range(1, 10)] + ["dif_aporte_ss", "dif_contrib_ss", "base10", "detraer"])


def _cortar(l: str, campos: list[tuple[str, int]], desde: int = 2) -> tuple[dict, int]:
    d, p = {}, desde
    for k, n in campos:
        d[k] = l[p:p + n]
        p += n
    return d, p


def es_txt(contenido: bytes) -> bool:
    t = contenido[:200].decode("latin-1", "replace")
    return t.startswith("01") and bool(re.match(r"01\d{11}[A-Z]{2}\d{6}", t))


def leer_txt(contenido: bytes) -> dict:
    lineas = contenido.decode("latin-1").splitlines()
    if not lineas or not es_txt(contenido):
        raise ErrorLSD("No es un archivo del Libro de Sueldos Digital (tiene que empezar con el registro 01)")
    r1, _ = _cortar(lineas[0], [("cuit", 11), ("identificacion", 2), ("periodo", 6), ("tipo", 1), ("numero", 5),
                                ("dias_base", 2), ("cantidad_04", 6)])
    envio = {**r1, "dias_base": int(r1["dias_base"] or 30), "cantidad_04": int(r1["cantidad_04"] or 0)}
    emp: dict[str, dict] = {}
    for l in lineas[1:]:
        tipo = l[:2]
        if tipo == "02":
            d, _ = _cortar(l, [("cuil", 11), ("legajo", 10), ("dependencia", 50), ("cbu", 22), ("tope", 3),
                               ("fecha_pago", 8), ("fecha_rubrica", 8), ("forma_pago", 1)])
            e = emp.setdefault(d["cuil"], {"cuil": d["cuil"], "conceptos": []})
            e.update({"legajo": d["legajo"].lstrip("0"), "dependencia": d["dependencia"].strip(), "cbu": d["cbu"].strip(),
                      "fecha_pago": d["fecha_pago"].strip(), "fecha_rubrica": d["fecha_rubrica"].strip(),
                      "forma_pago": d["forma_pago"].strip()})
        elif tipo == "03":
            d, _ = _cortar(l, [("cuil", 11), ("codigo", 10), ("cantidad", 5), ("unidades", 1), ("importe", 15), ("dc", 1)])
            e = emp.setdefault(d["cuil"], {"cuil": d["cuil"], "legajo": "", "dependencia": "", "conceptos": []})
            e["conceptos"].append({"codigo": d["codigo"].strip(), "cantidad": int(d["cantidad"] or 0) / 100,
                                   "importe": int(d["importe"] or 0) / 100, "dc": d["dc"]})
        elif tipo == "04":
            d, p = _cortar(l, R04)
            for k in R04_MONTOS:
                d[k] = int(l[p:p + 15] or 0) / 100
                p += 15
            e = emp.setdefault(d["cuil"], {"cuil": d["cuil"], "legajo": "", "dependencia": "", "conceptos": []})
            e.update({"obra_social": d["obra_social"], "dias": int(d["dias"] or 0), "cct": d["cct"], "scvo": d["scvo"],
                      "modalidad": d["modalidad"], "revista": [(d[f"rev{i}"].strip(), d[f"dia{i}"]) for i in (1, 2, 3)],
                      "bruta": d["bruta"], "base1": d["base1"], "base9": d["base9"], "detraer": d["detraer"],
                      "base4": d["base4"], "base8": d["base8"], "dif_os": d["dif_aporte_os"]})
    return {"envio": envio, "empleados": list(emp.values()), "registro5": sum(1 for l in lineas if l[:2] == "05")}


def sin_cuils(contenido: bytes, cuils: list[str]) -> bytes:
    """El mismo TXT sin los registros 02, 03 y 04 (y 05) de esos CUIL, con la cantidad del registro 01 corregida.
    No toca nada más: el resto de las líneas sale igual, byte por byte."""
    texto = contenido.decode("latin-1")
    fin = "\r\n" if "\r\n" in texto else "\n"
    lineas = texto.splitlines()
    quedan = [l for l in lineas if not (l[:2] in ("02", "03", "04", "05") and l[2:13] in set(cuils))]
    n04 = sum(1 for l in quedan if l[:2] == "04")
    r1 = quedan[0]
    quedan[0] = r1[:29] + f"{n04:06d}" + r1[35:]
    return (fin.join(quedan) + (fin if texto.endswith(("\n", "\r")) else "")).encode("latin-1")


# ------------------------------------------------------------------ varios envíos del mismo mes (13/12/2026)
# Con dos liquidaciones en el mes (p. ej. diciembre y el 2do SAC) Onvio genera un envío por liquidación: los
# conceptos van en cada envío, pero el registro 04 del ÚLTIMO envío es el ACUMULADO del mes (es el que arma el F.931).
# Se controla todo junto: conceptos de todos los envíos contra el registro 04 del último.
def combinar(envios: list[dict]) -> dict:
    if not envios:
        raise ErrorLSD("No hay envíos")
    claves = {(d["envio"]["cuit"], d["envio"]["periodo"]) for d in envios}
    if len(claves) > 1:
        raise ErrorLSD("Los archivos son de distintos CUIT o períodos: subí juntos solo los envíos de un mismo mes")
    envios = sorted(envios, key=lambda d: int(d["envio"]["numero"] or 0))
    ult = envios[-1]
    emp: dict[str, dict] = {}
    for d in envios:
        for e in d["empleados"]:
            x = emp.setdefault(e["cuil"], {"cuil": e["cuil"], "conceptos": []})
            x["conceptos"] += [{**c, "envio": d["envio"]["numero"]} for c in e["conceptos"]]
            for k, v in e.items():
                if k != "conceptos" and (d is ult or k not in x):
                    x[k] = v
    alertas = []
    if len(envios) > 1:
        for x in emp.values():
            c_ult = sum(c["importe"] for c in x["conceptos"] if c["dc"] == "C" and c["envio"] == ult["envio"]["numero"])
            c_tot = sum(c["importe"] for c in x["conceptos"] if c["dc"] == "C")
            if x.get("bruta") and abs(x["bruta"] - c_ult) <= TOLERANCIA and abs(x["bruta"] - c_tot) > TOLERANCIA:
                alertas.append(("error", f"el último envío ({ult['envio']['numero']}) no acumula el mes: el F.931 saldría "
                                         f"solo con esa liquidación (legajo {x.get('legajo') or x['cuil']})"))
                break
    env = dict(ult["envio"])
    env["envios"] = [d["envio"]["numero"] for d in envios]
    return {"envio": env, "empleados": list(emp.values()), "alertas_previas": alertas,
            "registro5": sum(d.get("registro5", 0) for d in envios)}
