"""Pruebas de Sueldos (control de cargas sociales) con datos inventados."""
import datetime as dt
import json
import os
import sys
import tempfile

TMP = tempfile.mkdtemp()
os.environ["ROBOTS_RAIZ"] = TMP
os.environ["ROBOTS_DATOS"] = os.path.join(TMP, "datos")
os.environ["ROBOTS_WEB_DATOS"] = os.path.join(TMP, "web")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from robots_web import sueldos as su  # noqa: E402

su.datos.DATOS = os.environ["ROBOTS_DATOS"]
ok = True


def chk(cond, nombre):
    global ok
    ok = ok and bool(cond)
    print(("✔ " if cond else "✘ ") + nombre)


C = "30000000007"
d = os.path.join(su.datos.DATOS, C, "f931")
os.makedirs(d)


def mes(per, emp, rem, nrem=0.0, sec=0, ctrl="OK"):
    with open(os.path.join(d, f"{per}.json"), "w") as fh:
        json.dump({"Periodo": per, "Secuencia": sec, "Empleados": emp, "Remuneración total (con no remunerativos)": rem,
                   "No remunerativo": nrem, "Total aportes (retenidos al empleado)": rem * 0.17,
                   "TOTAL CARGAS SOCIALES": rem * 0.25, "Control SIPA+NoSIPA": ctrl}, fh)


mes("2026-01", 5, 5_000_000)
mes("2026-02", 5, 5_000_000)
mes("2026-03", 5, 5_100_000)
mes("2026-05", 5, 5_100_000)             # falta abril
mes("2026-06", 6, 6_000_000)
mes("2026-07", 6, 3_000_000)             # cae el promedio con la misma nómina
mes("2026-08", 6, 6_000_000, nrem=2_500_000, sec=2)
mes("2026-09", 6, 6_000_000, ctrl="DIFERENCIA 1.000,00")
mes("2026-10", 6, 6_000_000)
os.makedirs(os.path.join(su.datos.DATOS, C, "pagos_sct"))
with open(os.path.join(su.datos.DATOS, C, "pagos_sct", "2026-12-01.json"), "w") as fh:
    json.dump({"desde": "2026-01-01", "pagos": [
        {"impuesto": "351 - CONTRIBUCIONES SEG. SOCIAL", "periodo": "202609", "importe": 6_000_000 * 0.42},
        {"impuesto": "351", "periodo": "202610", "importe": 1_000_000.0},
        {"impuesto": "30 - IVA", "periodo": "202610", "importe": 9_000_000.0}]}, fh)
c = su.control(C, dt.date(2026, 12, 15))
m = {x["periodo"]: x for x in c["meses"]}
t = lambda p: " | ".join(m[p]["alertas"])  # noqa: E731
chk("hueco" in t("2026-04"), "F.931: hueco entre meses presentados")
chk("sin presentar" in t("2026-11"), "F.931: el último mes vencido sin presentar")
chk("empleados: 5 → 6" in t("2026-06"), "empleados que cambian")
chk("promedio cayó" in t("2026-07"), "sueldo promedio que cae con la misma nómina")
chk("2 rectificativas" in t("2026-08") and "no remunerativo alto" in t("2026-08"), "rectificativas y no remunerativo alto")
chk("no cierra" in t("2026-09") and "pagado" not in t("2026-09"), "F.931 que no cierra; pagado completo sin alerta")
chk("pagado 1.000.000 contra" in t("2026-10"), "pagos de seguridad social que no alcanzan (el IVA no cuenta)")
chk(C in su.clientes_con_sueldos(), "lista de clientes con F.931")


# ------------------------------------------------------------------ Libro de Sueldos Digital (reporte de control de Onvio)
import io as _io  # noqa: E402
from openpyxl import Workbook  # noqa: E402
from robots_web import lsd  # noqa: E402


def _reporte():
    wb = Workbook()
    ws = wb.active
    ws.title = "Registro 1"
    ws.append(["Identificador de registro", "CUIT", "Identificación del envío", "Período", "Tipo liquidación",
               "Número de liquidación", "Días base", "Cantidad Registros 04"])
    ws.append(["01", C, "SJ", "202611", "M", "00001", "30", "000003"])
    ws = wb.create_sheet("Registro 2")
    ws.append(["Identificador de registro", "CUIL", "Legajo", "Dependencia de Revista", "CBU",
               "Cant. de días para proporcionar el tope", "Fecha de pago", "Fecha de rúbrica", "Forma de pago"])
    for cuil, leg, fp, cbu in (("20000000019", "1", "3", "0000000000000000000001"), ("20000000027", "2", "1", ""),
                               ("20000000035", "3", "3", "")):
        ws.append(["02", cuil, leg, "ADMINISTRACION", cbu, "030", "20261204", "", fp])
    ws = wb.create_sheet("Registro 3")
    ws.append(["Identificador de registro", "CUIL", "Código Concepto", "Cantidad", "Unidades", "Importe", "Débito/Crédito", "Período ajuste"])
    ws.append(["03", "20000000019", "100", "0", "", "1000000,00", "C", ""])
    ws.append(["03", "20000000019", "400", "0", "", "170000,00", "D", ""])
    ws.append(["03", "20000000027", "100", "0", "", "500000,00", "C", ""])
    ws.append(["03", "20000000035", "100", "0", "", "1000000,00", "C", ""])
    ws.append(["03", "20000000035", "108", "0", "", "700000,00", "D", ""])
    ws.append(["03", "20000000035", "400", "0", "", "51000,00", "D", ""])
    ws = wb.create_sheet("Registro 4")
    cab = ["Identificador de registro", "CUIL", "Marca CCT", "Marca SCVO", "Código Obra social", "Situación de Revista 1",
           "Día inicio Situación de Revista 1", "Situación de Revista 2", "Día inicio Situación de Revista 2",
           "Cant. días trabajados", "Remuneración bruta", "Base imponible 1", "Base imponible 9", "Importe a detraer"]
    ws.append(cab)
    ws.append(["04", "20000000019", "1", "1", "119302", "1", "01", "", "00", "30", "1000000", "1000000", "1000000", "7003.68"])
    ws.append(["04", "20000000027", "0", "0", "000000", "1", "01", "", "00", "30", "500000", "500000", "500000", "7003.68"])
    ws.append(["04", "20000000035", "1", "1", "119302", "1", "01", "", "00", "09", "300000", "300000", "300000", "2101.10"])
    wb.create_sheet("Registro 5").append(["Identificador de registro", "CUIL del trabajador"])
    b = _io.BytesIO()
    wb.save(b)
    return b.getvalue()


_r = lsd.controlar(lsd.leer(_reporte()), {"Empleados": 4, "Remuneración total (con no remunerativos)": 1_800_000})
_al = {e["legajo"]: " | ".join(t for _, t in e["alertas"]) for e in _r["empleados"]}
chk(_r["totales"]["empleados"] == 3 and _r["totales"]["bruta"] == 1_800_000, "LSD: lee envío, empleados, conceptos y registro 04")
chk(not _al["1"], f"LSD: un empleado bien no tiene alertas ({_al['1']})")
chk("sin obra social" in _al["2"] and "ningún descuento" in _al["2"], "LSD: sin obra social y sin descuentos (¿empleado o socio?)")
chk("a favor suman" in _al["3"] and "situación de revista no cambia" in _al["3"] and "sin CBU" in _al["3"],
    "LSD: descuento de días cargado como débito, días parciales sin cambio de revista, acreditación sin CBU")
chk(any("4 empleados" in t for _, t in _r["alertas"]) and any("rúbrica" in t for _, t in _r["alertas"]),
    "LSD: contra el F.931 presentado y fecha de rúbrica vacía")
_r2 = lsd.controlar(lsd.leer(_reporte()), None, ["20000000027"])
_a2 = {e["legajo"]: " | ".join(t for _, t in e["alertas"]) for e in _r2["empleados"]}
chk("es SOCIO y va al F.931" in _a2["2"] and "obra social" not in _a2["2"], f"LSD: socio marcado en el F.931 con base: sacarlo ({_a2['2']})")
su.BASE = os.path.join(TMP, "web", "sueldos")
su.marcar_socio(C, "20000000027", True, "prueba")
chk(su.socios(C) == ["20000000027"], "socios: se marcan por cliente")
su.marcar_socio(C, "20000000027", False, "prueba")
chk(su.socios(C) == [], "socios: se desmarcan")
_wc = Workbook(); _s = _wc.active; _s.title = "Configuración de LSD"
_s.append(["Días base", "Tipo de Empleador", "Corresponde Reducciones", "Cantidad de días Trabajados",
           "Cantidad de días no trabajados (Base días calendario)", "Remuneración bruta", "Base imponible 1", "Base imponible 6"])
_s.append(["30", "1", "False", "L250 - Días", "Ninguno", "L210 - Bruta", "L360 - Base 1", "Ninguno"])
_s2 = _wc.create_sheet("Conf. de Bases Imp. para LSD"); _s2.append(["Detracción Contribución Mes", "Detracción Contribución SAC"])
_s2.append(["B976 - Detracción", "Ninguno"])
_bc = _io.BytesIO(); _wc.save(_bc)
_cf = lsd.controlar_config(lsd.leer_config(_bc.getvalue()))
_tc = " | ".join(t for _, t in _cf["alertas"])
chk("días no trabajados" in _tc and "aguinaldo" not in _tc and "Base imponible 1" not in _tc and "Base imponible 6" in _cf["vacios"],
    f"configuración del LSD: avisa días no trabajados sin concepto; la detracción del SAC vacía no es problema ({_tc})")


# ------------------------------------------------------------------ TXT del Libro de Sueldos Digital (largo fijo)
def _r04(cuil, os_, dias, bruta, base, detraer):
    l = "04" + cuil + "0" + "00" + "1" + "1" + "0" + "1" + "0" + "1 " + "1 " + "049" + "008" + "0 " + "01" + "1 " + "01" + "  00  00"
    l += f"{dias:02d}" + "000" + "00000" + "00000" + os_ + "00"
    montos = [0] * 6 + [bruta] + [base] * 5 + [0, 0] + [base, bruta] + [0, 0] + [base - detraer, detraer]
    return l + "".join(f"{round(m * 100):015d}" for m in montos)


def _txt():
    ls = ["01" + C + "SJ202611M00001" + "30" + "000002"]
    for cuil, leg, os_, bruta, desc in (("20000000019", 1, "119302", 1_000_000, 170_000), ("20000000027", 2, "000000", 500_000, 0)):
        ls.append("02" + cuil + f"{leg:010d}" + "ADMINISTRACION".ljust(50) + "".ljust(22) + "030" + "20261204" + " " * 8 + "1")
        ls.append("03" + cuil + "100".ljust(10) + "00000" + " " + f"{bruta * 100:015d}" + "C" + " " * 6)
        if desc:
            ls.append("03" + cuil + "400".ljust(10) + "00000" + " " + f"{desc * 100:015d}" + "D" + " " * 6)
        ls.append(_r04(cuil, os_, 30, bruta, bruta, 7003.68))
    return ("\r\n".join(ls) + "\r\n").encode("latin-1")


_tx = _txt()
chk(lsd.es_txt(_tx) and len(_tx.splitlines()[-1]) == 370, "TXT: registro 04 de 370 caracteres")
_dt = lsd.leer_txt(_tx)
chk(_dt["envio"]["cantidad_04"] == 2 and {e["legajo"]: e["bruta"] for e in _dt["empleados"]} == {"1": 1_000_000, "2": 500_000}
    and _dt["empleados"][0]["obra_social"] == "119302" and _dt["empleados"][0]["detraer"] == 7003.68, "TXT: lee 01, 02, 03 y 04")
_rt = lsd.controlar(_dt, None, ["20000000027"])
chk(any("es SOCIO" in t for e in _rt["empleados"] for _, t in e["alertas"]), "TXT: socio en el F.931")
_sin = lsd.sin_cuils(_tx, ["20000000027"])
_d2 = lsd.leer_txt(_sin)
chk(_d2["envio"]["cantidad_04"] == 1 and [e["legajo"] for e in _d2["empleados"]] == ["1"] and _sin.startswith(_tx[:29])
    and _sin.endswith(b"\r\n") and set(_sin.splitlines()[1:]) <= set(_tx.splitlines()[1:]),
    "TXT sin los socios: saca sus renglones, corrige la cantidad y deja todo lo demás igual")
_d3 = lsd.leer_txt(_tx)
_d3["empleados"][0].update({"base4": 2_000_000.0, "base8": 2_000_000.0, "dif_os": 1_000_000.0})
_r3 = lsd.controlar(_d3)
chk(not any("obra social" in t for _, t in _r3["empleados"][0]["alertas"]), "LSD: tiempo parcial con diferencial: base de obra social mayor es correcta")
_d3["empleados"][0].update({"dif_os": 0.0})
_r3 = lsd.controlar(_d3)
chk(any("no hay base diferencial" in t for _, t in _r3["empleados"][0]["alertas"]), "LSD: base de obra social mayor sin diferencial que la explique")
# Varios envíos del mes: el registro 04 del último es el acumulado
_e1 = lsd.leer_txt(_tx)
_e2 = json.loads(json.dumps(_e1))
_e2["envio"]["numero"] = "00002"
for _e in _e2["empleados"]:
    _e["conceptos"] = [{"codigo": "SAC", "cantidad": 0, "importe": _e["bruta"] / 2, "dc": "C"}]
    _e["bruta"] = _e["bruta"] * 1.5
_rc = lsd.controlar(lsd.combinar([_e2, _e1]))
chk(_rc["envio"]["envios"] == ["00001", "00002"] and not any("a favor suman" in t for e in _rc["empleados"] for _, t in e["alertas"]),
    "varios envíos: conceptos de todos contra el registro 04 acumulado del último")
_e3 = json.loads(json.dumps(_e2))
for _e in _e3["empleados"]:
    _e["bruta"] = _e["bruta"] / 3
_rc3 = lsd.controlar(lsd.combinar([_e1, _e3]))
chk(any("no acumula el mes" in t for _, t in _rc3["alertas"]), "varios envíos: avisa si el último no acumula el mes")
print("fin", "OK" if ok else "CON FALLAS")
sys.exit(0 if ok else 1)
