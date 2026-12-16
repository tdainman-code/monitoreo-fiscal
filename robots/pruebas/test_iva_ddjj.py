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
    print(("OK  " if c else "✘ FALLA ") + t)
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
import json  # noqa: E402
# 03/12/2026: el mes que hoy no figura en la lista de presentadas no es pendiente hasta mañana
C2 = "30888888885"
os.makedirs(os.path.join(os.environ["ROBOTS_DATOS"], C2, "libro_iva"))
open(os.path.join(os.environ["ROBOTS_DATOS"], C2, "libro_iva", "2026-08.json"), "w").write("{}")
r._guardar(C2, {**d, "periodo": "2026-10"})
ok(r.falta_leer(C2, dt.date(2026, 12, 3)), "sin la lista de hoy, noviembre cuenta como pendiente")
json.dump([{"periodo": "2026-10"}], open(os.path.join(os.environ["ROBOTS_DATOS"], C2, "iva_ddjj", "presentadas.json"), "w"))
json.dump({"fecha": dt.date.today().isoformat() + "T08:00:00", "estado": "ok"}, open(os.path.join(os.environ["ROBOTS_DATOS"], C2, "iva_ddjj", "_estado.json"), "w"))
ok(not r._necesita(C2, "2026-11", dt.date.today()) and r._necesita(C2, "2026-11", dt.date.today() + dt.timedelta(days=1)),
   "noviembre no presentado según la lista de hoy: no es pendiente hasta mañana")
# 16/12/2026 (Gaby): sin representación hoy → no se reintenta cada hora y media; mañana sí
_hoy = dt.date.today()
r._estado(C2, estado="error", error="ingreso a ARCA: SinRepresentado: Portal IVA: 30-88888888-5 no está entre las personas que puede representar el usuario")
ok(r.bloqueado_hoy(C2, _hoy) and not r.falta_leer(C2, _hoy) and not r.bloqueado_hoy(C2, _hoy + dt.timedelta(days=1)),
   "sin representación: no es pendiente el resto del día (la automática no vuelve a entrar)")
r._estado(C2, estado="error", error="ingreso a ARCA: TimeoutError: se cortó")
ok(not r.bloqueado_hoy(C2, _hoy), "un corte de ARCA sí se reintenta")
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
rp = correr.repartir(["a1", "b", "a2", "c", "d", "a3"], 2, {"a1": "U", "a2": "U", "a3": "U"})
ok(any(set(p) >= {"a1", "a2", "a3"} for p in rp) and sorted(sum(rp, [])) == sorted(["a1", "b", "a2", "c", "d", "a3"]),
   f"paralelo: los que entran con la misma clave van al mismo trabajador ({rp})")
# la diaria baja el Libro IVA de las DDJJ presentadas que no lo tienen (Gaby 03/12/2026, Peuya)
from robots import robot_todo  # noqa: E402
_C5 = "30555555551"
os.makedirs(os.path.join(os.environ["ROBOTS_DATOS"], _C5, "iva_ddjj"))
os.makedirs(os.path.join(os.environ["ROBOTS_DATOS"], _C5, "libro_iva"))
json.dump([{"periodo": p} for p in ("2025-10", "2026-08", "2026-09", "2026-10", "2026-12")],
          open(os.path.join(os.environ["ROBOTS_DATOS"], _C5, "iva_ddjj", "presentadas.json"), "w"))
open(os.path.join(os.environ["ROBOTS_DATOS"], _C5, "libro_iva", "2026-09.json"), "w").write("{}")
ok(robot_todo.libros_iva_faltantes(_C5, dt.date(2026, 12, 3)) == ["2026-08", "2026-10"],
   "diaria: Libro IVA a bajar = DDJJ presentadas de los últimos 12 meses sin su libro")
ok(robot_todo.libros_iva_faltantes("30666666661", dt.date(2026, 12, 3)) == [], "sin lista de presentadas no pide nada")
# Mis Comprobantes del mes en curso: el rango termina hoy, no a fin de mes (04/12/2026, Affinito / Kioto)
from robots import robot_mis_comprobantes as _rmc  # noqa: E402
ok(_rmc._rango("2026-12", dt.date(2026, 12, 4)) == "01/12/2026 - 04/12/2026"
   and _rmc._rango("2026-11", dt.date(2026, 12, 4)) == "01/11/2026 - 30/11/2026",
   "Mis Comprobantes: mes en curso hasta hoy (sin fecha futura); meses cerrados completos")
# 10/12/2026: la última DDJJ de IVA presentada es de hace más de 2 años (hoy monotributo): no se la busca más
_C9 = "20999999990"
os.makedirs(os.path.join(os.environ["ROBOTS_DATOS"], _C9, "iva_ddjj"))
json.dump([{"periodo": "2014-04"}, {"periodo": "2013-12"}], open(os.path.join(os.environ["ROBOTS_DATOS"], _C9, "iva_ddjj", "presentadas.json"), "w"))
ok(r.sin_iva_hace_2_anios(_C9) and not r.es_inscripto(_C9) and not r.falta_leer(_C9),
   "DDJJ de IVA: si la última presentada es de 2014, no se la abre ni se lo cuenta como inscripto")
print("FALLAS:", fallas)
sys.exit(1 if fallas else 0)
