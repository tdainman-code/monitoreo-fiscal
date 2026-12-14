"""Pruebas del armado del F.399/PD y del Excel de reimputación (datos inventados)."""
import io
import os
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from robots_web import f399 as f  # noqa: E402

ok = True


def chk(c, n):
    global ok
    ok = ok and bool(c)
    print(("✔ " if c else "✘ ") + n)


BASE = {"cuit": "20111111112", "nombre": "Pérez Juan",
        "pago": {"fecha": "05/01/2026", "transaccion": "1234567890", "banco": "Banco de Prueba", "sucursal": "0001",
                 "importe": "1.000.000,00"},
        "origen": {"impuesto": "312", "concepto": "19", "subconcepto": "19", "periodo": "2025-11", "determinado": "600000"},
        "destinos": [{"impuesto": "351", "concepto": "19", "subconcepto": "19", "periodo": "2026/10", "importe": 300000},
                     {"impuesto": "301", "concepto": "19", "subconcepto": "19", "periodo": "10/2026", "importe": "100.000,00"}]}
d = f.normalizar(BASE)
chk(d["origen"]["importe"] == 400000 and d["origen"]["periodo"] == "2025/11" and d["destinos"][1]["periodo"] == "2026/10",
    "BAJA = pagado − determinado; períodos AAAA/MM")


def error(cambio, texto, nombre):
    import copy
    x = copy.deepcopy(BASE)
    cambio(x)
    try:
        f.normalizar(x)
        chk(False, nombre)
    except f.ErrorF399 as e:
        chk(texto in str(e), f"{nombre} ({e})")


error(lambda x: x["destinos"].pop(), "tienen que ser iguales", "destinos que no suman la BAJA")
error(lambda x: x["origen"].update(importe="500000"), "mayor que lo pagado de más", "BAJA mayor que lo pagado de más")
error(lambda x: x["pago"].update(transaccion=""), "F.800", "faltan los datos del pago")
error(lambda x: x["destinos"].extend([{"impuesto": "351", "concepto": "19", "subconcepto": "19", "periodo": "2026/09",
                                       "importe": 1}] * 9), "hasta 10", "más de 10 destinos")
import pypdf  # noqa: E402
r = pypdf.PdfReader(io.BytesIO(f.pdf(d))).get_fields()
chk(r["orig"]["/V"] == "20-11111111-2" and r["Impuesto.0"]["/V"] == "312" and r["ImporteBAJA.0"]["/V"] == "400000.00"
    and r["Impuesto.1.0.0.0.1"]["/V"] == "301" and r["Añoymes.1.0.0.1"]["/V"] == "2026/10"
    and r["N°Tique"]["/V"] == "1234567890" and r["Check Box1"]["/V"] == "/Yes" and r["Desplegable"]["/V"] == "Titular",
    "F.399/PD con los campos completos")
from openpyxl import load_workbook  # noqa: E402
ws = load_workbook(io.BytesIO(f.excel(d))).active
txt = " ".join(str(c.value) for row in ws.iter_rows() for c in row if c.value is not None)
chk("Saldo a reasignar" in txt and "=SUM(" in txt and "De nuestra consideración" in txt, "Excel con la explicación, controles y descargo")
z = zipfile.ZipFile(io.BytesIO(f.zip_archivos(d)[0]))
chk(len(z.namelist()) == 3 and any(n.endswith(".pdf") for n in z.namelist()), f"ZIP: {z.namelist()}")
chk("Destino: Contribuciones SIPA, período 10/2026, ítem 351-19-19: $ 300.000,00." in f.descargo(d), f"texto del descargo")
V = """VEP\nComprobante de Pago\nDatos del VEP:\nNro. VEP: 1111111111\nCUIT: 20-11111111-2\nConcepto: 19 OBLIGACION MENSUAL/ANUAL
Subconcepto: 19 OBLIGACION MENSUAL/ANUAL\nPeríodo: 2025-11\nASEG.RIESGO DE TRABAJO L 24557\n(312)\n$1.000,00
Entidad de Pago: BILLETERA\nDebito en cuenta del Banco: BANCO DE PRUEBA S.A.\nNro. de Transacción: 2222222222
Fecha de Pago: 2026-01-05 Hora: 18:14:26\nIMPORTE PAGADO $1.000,00"""
v = f.leer_vep(V)
chk(v and v["vep"] == "1111111111" and v["transaccion"] == "2222222222" and v["fecha"] == "05/01/2026"
    and v["impuesto"] == "312" and v["periodo"] == "2025-11" and v["banco"] == "BANCO DE PRUEBA S.A." and v["importe"] == "1.000,00",
    "comprobante del VEP: el N° de transacción va como tique")
from robots_web import f399_web as fw  # noqa: E402
chk(all(fw._va_por_f399(x) for x in ("301", "302", "312", "028", "28", "351", "352"))
    and not any(fw._va_por_f399(x) for x in ("10", "11", "180", "30", "767")),
    "F.399 solo cargas sociales; Ganancias, Bienes Personales, IVA y SICORE van a compensación")
import datetime as _d  # noqa: E402
_h = _d.date(2026, 12, 13)
chk(fw.prescripto("2010/00", _h) and fw.prescripto("2021/00", _h) and fw.prescripto("2022/05", _h) and not fw.prescripto("2022/12", _h)
    and not fw.prescripto("2025/00", _h), "más de 4 años: prescripto (no se ofrece)")
x = dict(BASE, origen=dict(BASE["origen"], determinado="1.000.000,00", saldo="1.000.000,00", importe="900000"),
         destinos=[{"impuesto": "10", "concepto": "191", "subconcepto": "191", "periodo": "2026", "anticipo": "7", "importe": 400000},
                   {"impuesto": "30", "concepto": "19", "subconcepto": "19", "periodo": "202611", "importe": "500.000,00"}])
y = f.normalizar(x)
chk("Destino: Ganancias sociedades, anticipo 7 del período 2026, ítem 10-191-191: $ 400.000,00." in f.descargo(y),
    "descargo: anticipo con su número y el nombre del impuesto")
chk(y["origen"]["importe"] == 900000 and y["destinos"][0]["periodo"] == "2026/00",
    "manda el saldo de Cuentas Tributarias aunque lo pagado sea igual a la DDJJ; anticipo anual AAAA/00")
error(lambda x: x["origen"].update(saldo="100000", importe="200000"), "saldo de libre disponibilidad", "BAJA mayor que el saldo de CT")
T1931 = """CUIT Nº: 30-11111111-8 Establecimiento: 0
EMPLEADOR DJ
Apellido y Nombre o Razón Social: PRUEBA S R L
F. 1931 Versión 0 Transacción:
1234567890
Fecha de Operación: 21/08/2025 Hora: 09:22
Datos del Pago
Período
Fiscal
Ant. /
Cuota Impuesto Concepto Subconcepto
2025/07 0 301 - EMPLEADOR-APORTES DE LA
SEGURIDAD SOCIAL LEY 24241
19 - DECLARACIÓN JURADA 19 - DECLARACIÓN JURADA
Fecha de Depósito Forma de Pago Moneda Importe de la Moneda Importe
21/08/2025 09:30:07 1 1 - Pesos $ 1.000,00 $ 1.000,00
Datos Bancarios
Banco Sucursal Tipo de sucursal Banco anexo operativo
285 - BANCO DE PRUEBA S.A. 1002 8 285
Observaciones"""
c = f.leer_comprobante_sct(T1931)
chk(c and c["transaccion"] == "1234567890" and c["sucursal"] == "1002" and c["banco"] == "BANCO DE PRUEBA S.A."
    and c["impuesto"] == "301" and c["periodo"] == "2025/07" and c["concepto"] == "19" and c["importe"] == "1.000,00",
    f"comprobante de Cuentas Tributarias (F.1931): tique, banco y sucursal (no el tipo de sucursal) ({c})")
_l = {"cuit": "20-11111111-2", "transaccion": "1234567890", "fecha": "05/01/2026", "importe": "1.000.000,00", "impuesto": "312", "periodo": "2025-11"}
chk(f.controlar_comprobante(d, _l) == [], "comprobante de pago que coincide con lo cargado")
chk(any("transacción" in x for x in f.controlar_comprobante(d, dict(_l, transaccion="999"))) and
    any("período" in x for x in f.controlar_comprobante(d, dict(_l, periodo="2025-10"))), "comprobante que no coincide: avisa qué")
_z = zipfile.ZipFile(io.BytesIO(f.zip_archivos(d, ("vep.pdf", b"%PDF-1.4 prueba"))[0]))
chk(any(n.endswith("_comprobante_pago.pdf") for n in _z.namelist()), "el comprobante de pago va dentro del ZIP")
from robots_web import f399_web as _fw
chk(_fw._cod_destino("Intereses") == ("19", "51") and _fw._cod_destino("DDJJ") == ("19", "19"),
    "concepto en palabras de Cuentas Tributarias: intereses 19-51, DDJJ 19-19")
chk(_fw._cod_destino("Intereses punitorios") == ("", ""), "punitorios: lo completa el operador")
chk(not pypdf.PdfReader(f.PLANTILLA).is_encrypted,
    "la plantilla del F.399 no está encriptada (en el servidor la web no tiene cryptography: «AES algorithm»)")
print("fin", "OK" if ok else "CON FALLAS")
sys.exit(0 if ok else 1)
