"""SIRPEI (exención de percepción en importaciones): lectura de la tabla y quiénes corren. Datos inventados."""
import datetime as dt
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
tmp = tempfile.mkdtemp()
os.environ["ROBOTS_DATOS"] = tmp
from robots import robot_sirpei as s  # noqa: E402
s.DATOS = tmp
s.RECHAZOS = os.path.join(tmp, "_sirpei_rechazos.json")

filas = s.leer_filas([
    {"celdas": ["901 - Ciudad Autónoma de Buenos Aires", "0,5000", "2,50", "1,2500", ""], "boton": "Exento / Excluido"},
    {"celdas": ["902 - Buenos Aires", "0,5000", "0,00", "0,0000", ""], "boton": "Restablecer Alicuota"},
    {"celdas": ["Total", "1,0000", "", "1,2500", ""], "boton": ""},
    # tabla "Novedades en alícuotas" (sin botón): no es una fila de alícuotas
    {"celdas": ["902 - Buenos Aires", "0,00", "20-99999999-0", "10/12/2026", "Exención por el Contribuyente."], "boton": ""},
])
assert [(f["jur"], f["alicuota"]) for f in filas] == [("901", 2.5), ("902", 0.0)], filas


def ficha(cuit, aduana):
    d = os.path.join(tmp, cuit, "sistema_registral")
    os.makedirs(d, exist_ok=True)
    json.dump({"aduana": aduana}, open(os.path.join(d, "2026-12-01.json"), "w"))


ficha("30999999993", {"operador": "IMPORTADOR/EXPORTADOR", "estado": "HABILITADO"})
ficha("20999999990", {"operador": "", "no_operador": True})
assert s.es_importador("30999999993") and not s.es_importador("20999999990") and not s.es_importador("27999999995")
assert s.pendientes(["30999999993", "20999999990"], dt.date(2026, 12, 2)) == ["30999999993"]
assert s.pendientes(["30999999993"], dt.date(2026, 12, 20)) == []          # pasados los primeros días, no
os.makedirs(os.path.join(tmp, "30999999993", "sirpei"))
open(os.path.join(tmp, "30999999993", "sirpei", "2026-12.json"), "w").write("{}")
assert s.pendientes(["30999999993"], dt.date(2026, 12, 3)) == []           # ya pedido este mes
assert s.pendientes(["30999999993"], dt.date(2027, 1, 2)) == ["30999999993"]
print("fin OK")
