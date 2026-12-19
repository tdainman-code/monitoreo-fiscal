"""Acreditaciones vs ventas facturadas (18/12/2026). Cliente, Libro IVA y SIRCREB inventados."""
import json
import os
import sys
import tempfile

T = tempfile.mkdtemp()
os.environ["ROBOTS_WEB_DATOS"] = os.path.join(T, "web")
os.environ["ROBOTS_DATOS"] = os.path.join(T, "datos")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from robots_web import datos, puesto as pu, acred_ventas as av  # noqa: E402

datos.DATOS = os.path.join(T, "datos")
pu.BASE = os.path.join(T, "web", "puesto")
ok = True


def chk(c, m):
    global ok
    print(("✔ " if c else "✘ ") + m)
    ok = ok and bool(c)


C = "30999999993"      # persona jurídica inventada
datos._no_inscripto_iva = lambda cuit, base: False


def libro(per, comps):
    os.makedirs(os.path.join(datos.DATOS, C, "libro_iva"), exist_ok=True)
    json.dump({"comprobantes_ventas": comps, "ventas": {"TOTAL COMPROBANTES": 1}},
              open(os.path.join(datos.DATOS, C, "libro_iva", f"{per}.json"), "w"))


def sircreb(per, retenido, alic=2.0):
    b = os.path.join(datos.DATOS, C, "biblioteca", per, "sircreb")
    os.makedirs(b, exist_ok=True)
    json.dump({"fecha": f"{per}-28", "filas": [], "detalle": {"alicuota": alic, "agentes": [
        {"agente": "30500001735", "razon_social": "BANCO UNO S.A.", "cbu": "0070056620000009128695", "importe": retenido}]}},
        open(os.path.join(b, f"{per}-28.json"), "w"))


# 12 meses 2025-12..2026-11: factura 1.000.000 + NC −100.000 + un LP de 500.000 (no es venta); acredita 1.000.000
pers = [f"2025-12"] + [f"2026-{m:02d}" for m in range(1, 12)]
for per in pers:
    libro(per, [{"tipo": 1, "total": 1000000.0}, {"tipo": 3, "total": -100000.0}, {"tipo": 60, "total": 500000.0}])
    sircreb(per, 20000.0)             # 20.000 / 2 % = 1.000.000
chk(av.ventas_mes(C, "2026-11") == 900000.0, "ventas: total facturado menos NC, sin cuenta de venta / líquido producto")
a = av.acreditaciones(C, "2026-11")
chk(a["total"] == 1000000.0 and a["origen"] == "SIRCREB / SIRCUPA", "acreditaciones: desagio SIRCREB")
pu.agregar_acreditaciones(C, [{"fecha": "2026-11-05", "cuenta": "extracto", "importe": 1200000.0}], "prueba")
a = av.acreditaciones(C, "2026-11")
chk(a["total"] == 1200000.0 and a["origen"] == "extractos", "acreditaciones: la mayor entre SIRCREB y extractos (no se suman)")
r = av.calcular(C, "2026-11")
q = r["r12"]
chk(q["meses_con_dato"] == 12 and q["acreditaciones"] == 12200000.0 and q["ventas"] == 10800000.0
    and q["indice_bruto"] == round(12200000 / 10800000, 4), f"índice acumulado de 12 meses ({q['indice_bruto']})")
chk(q["semaforo"] == "amarillo", "semáforo: 1,13 es amarillo (verde hasta 1,05, amarillo hasta 1,15)")
chk(r["filas"][-1]["diferencia"] == 300000.0 and r["filas"][-1]["dif_acumulada"] == 1400000.0,
    "diferencia del mes y acumulada (positiva = excedente)")
chk(r["r24"]["meses_con_dato"] == 12, "24 meses: solo cuentan los meses con los dos datos")
av.agregar_justificado(C, "2026-11", 300000, "prestamo", "contrato de mutuo", "", "prueba")
q = av.calcular(C, "2026-11")["r12"]
chk(q["indice_neto"] == round(11900000 / 10800000, 4) and q["indice_bruto"] == round(12200000 / 10800000, 4)
    and q["excedente_neto"] == 1100000.0, "justificados: índice bruto y neto")
try:
    av.agregar_justificado(C, "2026-11", 1, "prestamo", "", "", "prueba")
    chk(False, "justificado sin respaldo: rechazado")
except av.ErrorAV:
    chk(True, "justificado sin respaldo: rechazado")
p = av.parametros()
p["tope_excedente"] = 1000000.0
chk(av.calcular(C, "2026-11", p=p)["r12"]["semaforo"] == "rojo", "rojo si el excedente supera el monto que fija Gabriel")
av.poner_marca(C, "no_deberia", "prueba")
p["tope_acred_juridica"] = 1100000.0
r = av.calcular(C, "2026-11", p=p)
chk(r["informado_arca"] == ["2026-11"] and r["prioridad"] == "alta",
    "supera el tope mensual del régimen de información: «informado a ARCA» y prioridad alta")
chk(av.calcular(C, "2026-11")["r12"]["semaforo"] == "amarillo", "sin tope de excedente cargado: vuelve a amarillo")
try:
    av.guardar_parametros({**av.parametros(), "verde_hasta": 1.2, "amarillo_hasta": 1.1}, "prueba")
    chk(False, "parámetros: verde mayor que amarillo rechazado")
except av.ErrorAV:
    chk(True, "parámetros: verde mayor que amarillo rechazado")
av.guardar_parametros({**av.parametros(), "tope_excedente": 2000000}, "prueba")
chk(av.parametros()["tope_excedente"] == 2000000.0, "parámetros guardados")
# un mes sin SIRCREB bajado no cuenta como cero
os.remove(os.path.join(datos.DATOS, C, "biblioteca", "2026-10", "sircreb", "2026-10-28.json"))
chk(av.calcular(C, "2026-11")["r12"]["meses_con_dato"] == 11, "mes sin SIRCREB bajado: queda afuera del índice, no suma cero")
# B1: la pileta toma acreditaciones y facturado de acá
from robots_web import puesto_pileta as pl  # noqa: E402
pu.alta(C, "prueba", "PUESTERO INVENTADO")
m = pl.puestero(C, hoy=__import__("datetime").date(2026, 12, 18))["meses"].get("2026-11")
chk(m and m["acreditaciones"]["total"] == 1200000.0 and m["facturado"] == 900000.0,
    "Bordes de la pileta: acreditaciones y facturado salen de Acreditaciones vs ventas")
# 19/12/2026: LP del libro de ventas: no suman salvo que sea productor
chk(av.calcular(C, "2026-11")["filas"][-1]["lp_ventas"] == 500000.0 and av.ventas_mes(C, "2026-11") == 900000.0,
    "LP del libro de ventas: se muestran y no suman (consignatario, como hasta ahora)")
av.poner_rol_lp(C, "productor", "prueba")
chk(av.ventas_mes(C, "2026-11") == 1400000.0 and "productor" in av.calcular(C, "2026-11")["fuente_ventas"],
    "productor: las LP del libro de ventas suman como venta")
av.poner_rol_lp(C, "", "prueba")
# 19/12/2026: señales (persistencia y tendencia) en palabras
sig = av._senales([{"acreditaciones": a_, "justificados": 0, "ventas": 100.0} for a_ in (130, 90, 140, 120, 135, 150)], "rojo")
chk(sig["meses_excedente"] == 5 and sig["tendencia"] == "sube" and "sigue creciendo" in sig["lectura"],
    "señales: excedente en 5 de 6 meses y la diferencia sube")
sig = av._senales([{"acreditaciones": a_, "justificados": 0, "ventas": 100.0} for a_ in (180, 160, 150, 110, 70, 60)], "amarillo")
chk(sig["tendencia"] == "baja" and "acomodando" in sig["lectura"], "señales: persistente pero se viene acomodando")
sig = av._senales([{"acreditaciones": a_, "justificados": 0, "ventas": 100.0} for a_ in (100, 100, 300, 95, 98, 100)], "rojo")
chk("pocos meses" in sig["lectura"], "señales: pico aislado (probable desfasaje de cobro)")
print("fin", "OK" if ok else "CON FALLAS")
sys.exit(0 if ok else 1)
