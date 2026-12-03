"""Lectura del comprobante de la DDJJ de IVA (F.2051) y uso del saldo en la proyección. Datos inventados."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
os.environ["ROBOTS_DATOS"] = tempfile.mkdtemp()
from robots import robot_iva_ddjj as r  # noqa: E402

TXT = """ARCA IVA SIMPLE
USUARIO DE PRUEBA [CUIT 20-11111111-2]
REPRESENTANDO A: EMPRESA DE PRUEBA S.R.L. [CUIT 30-99999999-7]
Comprobante Declaración Jurada | 09/2026
Original - Presentada

IMPUESTO AL VALOR AGREGADO
F.2051
CUIT

30-99999999-7

Período

202609

Fecha de Presentación

19/10/2026

Secuencia

Original

Determinación del impuesto

Total del débito fiscal del período

$ 1.000.000,50

Total del crédito fiscal del período

$ 1.500.000,00

Saldo técnico a favor del contribuyente del período anterior

$ 200.000,00

Saldo técnico a favor del contribuyente

$ 699.999,50

Determinación de la posición mensual

Saldo técnico a favor de ARCA

$ 0,00

Saldo técnico a favor del contribuyente

$ 699.999,50

Saldo a favor de libre disponibilidad del período anterior neto de usos

$ 10.000,00

Total de retenciones, percepciones y pagos a cuenta neto de restituciones

$ 5.000,25

Saldo de libre disponibilidad a favor del contribuyente del período

$ 15.000,25
VOLVER"""

fallas = 0


def ok(c, t):
    global fallas
    print(("OK  " if c else "FALLA ") + t)
    fallas += 0 if c else 1


d = r.leer_comprobante(TXT)
ok(d["periodo"] == "2026-09" and d["cuit"] == "30-99999999-7" and d["fecha_presentacion"] == "19/10/2026", f"encabezado {d}")
ok(d["debito"] == 1000000.5 and d["credito"] == 1500000.0 and d["saldo_tecnico_anterior"] == 200000.0, "determinación del impuesto")
ok(d["saldo_tecnico"] == 699999.5 and d["saldo_tecnico_arca"] == 0.0 and d["sld_anterior"] == 10000.0
   and d["retenciones"] == 5000.25 and d["sld"] == 15000.25, "posición mensual")
ok(r._num("$ -1.234,50") == -1234.5 and r._num("$ 0,00") == 0.0, "importes")
# falta_leer: solo inscriptos y si no está la DDJJ del mes anterior
import datetime as dt  # noqa: E402
C = "30999999997"
os.makedirs(os.path.join(os.environ["ROBOTS_DATOS"], C, "libro_iva"))
open(os.path.join(os.environ["ROBOTS_DATOS"], C, "libro_iva", "2026-08.json"), "w").write("{}")
ok(r.falta_leer(C, dt.date(2026, 10, 25)), "falta leer la DDJJ del mes anterior")
d0 = r.leer_comprobante(TXT.replace("Saldo técnico a favor del contribuyente", "Saldo técnico a favor de ARCA"))
ok(r.completo(d0) and "saldo_tecnico" not in d0, "DDJJ sin renglón de saldo a favor del contribuyente igual se toma (03/12/2026)")
d.update({"fecha": "2026-10-25", "formulario": "2051"})
r._guardar(C, d)
r._guardar(C, {**d, "periodo": "2026-08"})
ok(not r.falta_leer(C, dt.date(2026, 10, 25)) and r._ya_leida(C, {"periodo": "2026-09", "fecha": "19/10/2026"})
   and not r._ya_leida(C, {"periodo": "2026-09", "fecha": "28/10/2026"}), "ya leída (una rectificativa nueva se vuelve a leer)")
# repechaje: también los que quedaron pendientes por tiempo en la corrida del fin de semana (02/12/2026)
import json as _j  # noqa: E402
reg = os.path.join(os.environ["ROBOTS_DATOS"], "ejecuciones.jsonl")
os.environ["ROBOTS_REGISTRO"] = reg
from robots import correr  # noqa: E402
correr.REGISTRO = reg
ahora = dt.datetime.now().isoformat(timespec="seconds")
with open(reg, "w") as f:
    for e in ({"fecha": ahora, "cuit": "20111111112", "estado": "Error"}, {"fecha": ahora, "cuit": "20222222223", "estado": "OK"},
              {"fecha": ahora, "estado": "Pendientes por tiempo", "cuits": ["20333333334", "20222222223"]},
              {"fecha": ahora, "cuit": "20333333334", "estado": "OK"}):
        f.write(_j.dumps(e) + "\n")
ok(correr.fallidos_recientes() == {"20111111112", "20222222223"}, "repechaje: errores + pendientes por tiempo que no volvieron a correr")
print("FALLAS:", fallas)
sys.exit(1 if fallas else 0)
