"""Certificados de exclusión de IVA (12/12/2026): lectura de la tabla, vigente y avisos. Datos inventados."""
import datetime as dt
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
T = tempfile.mkdtemp()
os.environ["ROBOTS_DATOS"] = T
from robots import robot_exclusion_iva as ex  # noqa: E402
ex.DATOS = T
res = []


def ok(c, m):
    print(("✔ " if c else "✘ ") + m)
    res.append(bool(c))


C = "30999999993"
filas = [["Cuit", "Nombre o razón social", "Nº de Solicitud", "Nro Certificado", "Tipo de Notificación", "Fecha de Emisión",
          "Fecha Vigencia Desde", "Fecha Vigencia Hasta", "Fecha de Caducidad", "Reimprimir"],
         [C, "EMPRESA DE PRUEBA S.A.", "1000001", "099/2026/11111/12", "Cnr Pymes", "03/12/2026", "01/01/2027", "30/06/2027", "", "Imprimir"],
         [C, "EMPRESA DE PRUEBA S.A.", "1000002", "099/2026/22222/12", "Cnr Pymes", "30/06/2026", "01/07/2026", "31/12/2026", "", "Imprimir"]]
cs = ex.leer_certificados(filas, "CNR_PYME")
ok(len(cs) == 2 and cs[1]["desde"] == "2026-07-01" and cs[1]["hasta"] == "2026-12-31", "lee la tabla de certificados emitidos")
ok(ex.vigente(cs, dt.date(2026, 12, 12))["certificado"] == "099/2026/22222/12", "vigente hoy: el que cubre la fecha")
from robots_web import datos  # noqa: E402
datos.DATOS = T
os.makedirs(os.path.join(T, C, "exclusion_iva"))
json.dump({"fecha": "2026-12-01", "certificados": [cs[1]]}, open(os.path.join(T, C, "exclusion_iva", "2026-12-01.json"), "w"))
a1 = datos.alertas_exclusion_iva(C, dt.date(2026, 12, 2))
a2 = datos.alertas_exclusion_iva(C, dt.date(2026, 12, 16))
ok(a1 and a1[0]["prioridad"] == "Media" and "vence el 31/12/2026" in a1[0]["texto"], "día 1 del mes en que vence: aviso")
ok(a2 and a2[0]["prioridad"] == "ALTA" and a2[0]["texto"].startswith("Recordatorio"), "a mitad de mes: recordatorio")
json.dump({"fecha": "2026-12-16", "certificados": cs}, open(os.path.join(T, C, "exclusion_iva", "2026-12-16.json"), "w"))
ok(datos.alertas_exclusion_iva(C, dt.date(2026, 12, 17)) == [], "si ya salió el siguiente, no avisa")
ok(datos.alertas_exclusion_iva(C, dt.date(2026, 11, 10)) == [], "otro mes: nada")
print(f"\n{sum(res)}/{len(res)} OK")
sys.exit(0 if all(res) else 1)
