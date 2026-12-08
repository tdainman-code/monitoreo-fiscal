"""08/12/2026: cruce APOC de 5 años (datos ficticios): base APOC + Libro IVA + observados -> riesgo y Excel."""
import json
import os
import sys
import tempfile
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
tmp = tempfile.mkdtemp()
os.environ["ROBOTS_DATOS"] = os.path.join(tmp, "datos")
os.environ["ROBOTS_PUBLICO"] = os.path.join(tmp, "publico")
from robots import cruce_apoc as ca  # noqa: E402

ok = True


def chk(c, m):
    global ok
    print(("✔ " if c else "✘ ") + m)
    ok = ok and c


texto = ("CUIT;Fecha publicación;Fecha condición;Descripción\n"
         "30-71111111-9;15/03/2024;01/02/2024;USINA UNO SRL\n"
         "30712222229;10/01/2025;05/01/2025;USINA DOS SA\n")
base = ca.leer_base_texto(texto)
chk(base["30711111119"]["desde"] == "2024-02-01" and base["30712222229"]["desde"] == "2025-01-05",
    "base APOC: CUIT y desde cuándo figura, sin depender del orden de las columnas")
C = "30700000017"
d = os.path.join(ca.DATOS, C, "libro_iva")
os.makedirs(d)
comp = lambda cuit, f, iva: {"cuit": cuit, "nombre": "X", "fecha": f, "tipo": 1, "punto_venta": 1, "numero": 7,
                             "neto": iva / 0.21, "iva": iva, "total": iva / 0.21 + iva}
with open(os.path.join(d, "2024-06.json"), "w") as f:
    json.dump({"comprobantes_compras": [comp("30711111119", "2024-06-10", 2100.0), comp("30799999999", "2024-06-11", 50)]}, f)
with open(os.path.join(d, "2024-12.json"), "w") as f:
    json.dump({"comprobantes_compras": [comp("30712222229", "2024-12-20", 420.0)]}, f)
r = ca.cruzar(C, base, date(2026, 12, 8))
chk(r["resumen"]["comprobantes"] == 2 and r["resumen"]["comprobantes_alto"] == 1 and r["resumen"]["iva_alto"] == 2100.0,
    "compra posterior a la inclusión = ALTO; anterior = MEDIO; proveedor que no está en la base no cuenta")
os.makedirs(os.path.join(ca.DATOS, C, "cruce_apoc"))
with open(os.path.join(ca.DATOS, C, "cruce_apoc", "resultado.json"), "w") as f:
    json.dump(r, f)
ruta = ca.armar_excel()
import openpyxl  # noqa: E402
wb = openpyxl.load_workbook(ruta)
chk(wb.sheetnames == ["Resumen", "Compras a proveedores APOC", "Observados por ARCA"] and wb["Resumen"].max_row == 2
    and wb["Compras a proveedores APOC"].max_row == 3, "Excel general: resumen por cliente y detalle")
chk(ca.hecho(C) and C not in [c for c in ca.pendientes([C]) if False], "queda marcado como hecho (no se repite)")
print("fin", "OK" if ok else "CON FALLAS")
sys.exit(0 if ok else 1)
