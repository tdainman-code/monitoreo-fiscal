"""Semáforos de compras (DTV contra LP) y de ventas por puesto (B2, 18/12/2026). Datos inventados."""
import datetime as dt
import json
import os
import sys
import tempfile

T = tempfile.mkdtemp()
os.environ["ROBOTS_WEB_DATOS"] = os.path.join(T, "web")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from robots_web import datos, puesto as pu, puesto_pileta as pl, puesto_semaforos as ps, puesto_productores as pp  # noqa: E402

datos.DATOS = os.path.join(T, "datos")
pu.BASE = os.path.join(T, "web", "puesto")
ok = True


def chk(c, m):
    global ok
    print(("✔ " if c else "✘ ") + m)
    ok = ok and bool(c)


C = "20999999995"
pu.alta(C, "prueba", "PUESTERO INVENTADO")
# precios: tomate 1.000 $/kg, papa 500 $/kg
pu._guardar(pl.RUTA_PRECIOS(), {"productos": {"TOMATE": {"nombre": "Tomate", "semanas": {"2026-11-02": 1000}},
                                              "PAPA": {"nombre": "Papa", "semanas": {"2026-11-02": 500}}}})
DT = [{"carga": "2026-11-03", "estado": "Emitido", "procedencia": {"titular": "PRODUCTOR UNO SA"},
       "carga_detalle": [{"producto": "TOMATE REDONDO - CONSUMO", "envio": {"total": 1000}}]},
      {"carga": "2026-11-04", "estado": "Emitido", "procedencia": {"titular": "PRODUCTOR DOS SRL"},
       "carga_detalle": [{"producto": "PAPA - CONSUMO", "envio": {"total": 2000}}]},
      {"carga": "2026-11-05", "estado": "Anulado", "procedencia": {"titular": "PRODUCTOR DOS SRL"},
       "carga_detalle": [{"producto": "PAPA - CONSUMO", "envio": {"total": 9999}}]}]
pu.dtv_lista = lambda cuit: DT
LPS = {"2026-11": [{"tipo": 60, "cuit": "30000000017", "nombre": "PRODUCTOR UNO S.A.", "total": 950000.0},
                   {"tipo": 60, "cuit": "30000000025", "nombre": "PRODUCTOR DOS SRL", "total": 600000.0}]}
pp._lps = lambda cuit, per, d: LPS.get(per, [])
p = ps.parametros()
m = ps.compras_mes(C, "2026-11", "PUESTERO INVENTADO", DT, pl.precios(), p)
uno = next(r for r in m["productores"] if "UNO" in r["productor"])
dos = next(r for r in m["productores"] if "DOS" in r["productor"])
chk(uno["kg_dtv"] == 1000 and uno["lp"] == 950000 and uno["dif_valor"] == 50000 and uno["color"] == "verde",
    "productor uno: DTV $ 1.000.000 contra LP $ 950.000 → 5 %, verde")
chk(dos["kg_dtv"] == 2000 and dos["dif_valor"] == 400000 and dos["pct_valor"] == round(400000 / 600000, 4) and dos["color"] == "rojo",
    "productor dos: DTV $ 1.000.000 contra LP $ 600.000 → 67 %, rojo (el DTV anulado no cuenta)")
chk(m["productores"][0]["productor"] == dos["productor"], "ordenado por diferencia en $")
chk(m["total"]["dif_valor"] == 450000 and m["total"]["pct_valor"] == 0.2903 and m["total"]["color"] == "amarillo",
    "total del mes: 29 % en valor, amarillo")
# kilos liquidados con avisos de proveedores: 2.000 kg de papa liquidados → kilos parejos, la diferencia es de precio
from robots_web import puesto_avisos as pa  # noqa: E402
pa.lista = lambda cuit: [{"proveedor": "PRODUCTOR DOS SRL", "producto": "PAPA NEGRA BOLSA 20 KG", "fecha": "2026-11-04",
                          "bultos": 100, "kg_bulto": 20, "precio": 6000, "importe": 600000}]
m = ps.compras_mes(C, "2026-11", "PUESTERO INVENTADO", DT, pl.precios(), p)
dos = next(r for r in m["productores"] if "DOS" in r["productor"])
chk(dos["kg_lp"] == 2000 and dos["dif_kg"] == 0 and "precio" in dos["lectura"], "kilos parejos: la diferencia es de precio")
papa = dos["productos"][0]
chk(papa["producto"] == "PAPA" and papa["kg_dtv"] == 2000 and papa["kg_lp"] == 2000, "por producto: kilos DTV contra kilos LP")
pa.lista = lambda cuit: [{"proveedor": "PRODUCTOR DOS SRL", "producto": "PAPA", "fecha": "2026-11-04", "bultos": 80, "kg_bulto": 20}]
m = ps.compras_mes(C, "2026-11", "PUESTERO INVENTADO", DT, pl.precios(), p)
dos = next(r for r in m["productores"] if "DOS" in r["productor"])
chk(dos["pct_kg"] == 0.25 and dos["color"] == "rojo" and "más mercadería" in dos["lectura"],
    "kilos DTV 25 % más que los liquidados: entró más mercadería que la comprada en blanco (rojo)")
# sin precio para la mayoría de los kilos: el valor no se compara
pu._guardar(pl.RUTA_PRECIOS(), {"productos": {}})
m = ps.compras_mes(C, "2026-11", "PUESTERO INVENTADO", DT, pl.precios(), p)
chk(m["total"]["pct_valor"] is None, "sin precios de referencia: el valor no se compara (no inventa)")
pu._guardar(pl.RUTA_PRECIOS(), {"productos": {"TOMATE": {"nombre": "Tomate", "semanas": {"2026-11-02": 1000}},
                                              "PAPA": {"nombre": "Papa", "semanas": {"2026-11-02": 500}}}})
ps.guardar_parametros({**ps.parametros(), "tope_dif": 10000}, "prueba")
pa.lista = lambda cuit: []
m = ps.compras_mes(C, "2026-11", "PUESTERO INVENTADO", DT, pl.precios(), ps.parametros())
uno = next(r for r in m["productores"] if "UNO" in r["productor"])
chk(uno["color"] == "rojo", "rojo si la diferencia en $ supera el monto de Gabriel aunque el % sea chico")
s = ps.puesto(C, hoy=dt.date(2026, 12, 18))
chk("2026-11" in s["por_mes"] and s["acumulado"]["dif_valor"] == 450000 and s["acumulado"]["color"] == "rojo",
    "acumulado 12 meses (rojo por el monto de Gabriel)")
chk(ps.en_rojo(C) == ["compras"], "aviso de rojo guardado para el inicio y la ficha")
t = ps.todos(hoy=dt.date(2026, 12, 18))
ps.guardar_parametros({**ps.parametros(), "tope_dif": None}, "prueba")
chk(t and t[0]["cuit"] == C and t[0]["compras"] == "rojo", "vista de todos los puestos")
# 18/12/2026: total del puesto aunque los nombres no coincidan, precio aproximado de otra semana y mes sin DTV
LPS["2026-10"] = [{"tipo": 60, "cuit": "30000000033", "nombre": "OTRO NOMBRE SA", "total": 1000000.0}]
DT.append({"carga": "2026-10-06", "estado": "Emitido", "procedencia": {"titular": "PRODUCTOR TRES"},
           "carga_detalle": [{"producto": "TOMATE - CONSUMO", "envio": {"total": 1000}}]})
m = ps.compras_mes(C, "2026-10", "PUESTERO INVENTADO", DT, pl.precios(), ps.parametros())
chk(m["total"]["kg_dtv"] == 1000 and m["total"]["lp"] == 1000000 and m["total"]["dif_valor"] == 0 and m["total"]["aprox"] == 1.0,
    "total del puesto con nombres distintos y precio de la semana más cercana (aprox.)")
LPS["2026-09"] = [{"tipo": 60, "cuit": "30000000033", "nombre": "OTRO NOMBRE SA", "total": 500000.0}]
m = ps.compras_mes(C, "2026-09", "PUESTERO INVENTADO", DT, pl.precios(), ps.parametros())
chk(m["total"]["color"] == "sin_dato" and "faltan los DTV" in m["total"]["lectura"], "LP sin DTV bajados: «faltan los DTV del mes»")
print("fin", "OK" if ok else "CON FALLAS")
sys.exit(0 if ok else 1)
