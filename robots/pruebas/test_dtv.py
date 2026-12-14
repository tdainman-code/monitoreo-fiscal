"""Pruebas del lector del SIGDTV (datos inventados)."""
import datetime as dt
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
TMP = tempfile.mkdtemp()
os.environ["ROBOTS_DATOS"] = TMP
from robots import robot_dtv as r  # noqa: E402

ok = 0
total = 0


def prueba(nombre, cond):
    global ok, total
    total += 1
    ok += bool(cond)
    print(("✔ " if cond else "✘ ") + nombre)


LISTA = [["# Movimiento", "Tipo", "Origen", "Destino", "Fecha de Emision", "Fecha de Carga", "Fecha de Vencimiento", "Pagado", "Estado", "Requiere Intervención"],
         ["0099000001-1", "EST - MER", "01.001.0.00001/00", "9999", "12/12/2026 12:14", "12/12/2026", "17/12/2026", "", "Emitido", "No"],
         ["0099000002-2", "MER - MER", "9998", "9999", "10/12/2026 11:51", "10/12/2026", "15/12/2026", "", "Anulado", "No"],
         ["Resultado # 2 Elemento/s"]]
l = r.leer_lista(LISTA)
prueba("lista: 2 DTV", len(l) == 2)
prueba("lista: fechas", l[0]["emision"] == "2026-12-12 12:14" and l[0]["vencimiento"] == "2026-12-17")
prueba("lista: estado", l[1]["estado"] == "Anulado")

TEXTO = """Ver Movimiento
DATOS DEL MOVIMIENTO
DTV 0099000001-1
Emitido
Motivo: S/D
Tipo: PRODUCCIÓN - MERCADO
Motivo: COMERCIALIZACIÓN
EXENTO DE ARANCELES
FECHA CARGA:
12/12/2026
FECHA VENCIMIENTO:
17/12/2026
DATOS DE PROCEDENCIA
ID PROCEDENCIA: 01.001.0.00001/00
Nombre: CAMPO EJEMPLO
Titular: PRODUCTORA INVENTADA S A
Localidad: PUEBLO
Provincia: CORDOBA
Oficina: 1.000 - PUEBLO
Propietario de la mercadería: PRODUCTORA INVENTADA S A
DATOS DE DESTINO
ID DESTINO: 9999
Nombre: MERCADO DE PRUEBA
Titular: MERCADO DE PRUEBA
Comercializador en Destino: 20-11111111-2
Puesto en Destino: 1 / 2
DETALLES DE CARGA
DATOS DEL TRANSPORTISTA
Nombre Empresa: TRANSPORTE X
# DNI: 1
"""
FILAS = [["", "Envio", "Arribo", ""],
         ["Producto-Uso", "Variedad", "Acondicionamiento", "Cantidad", "Peso/Cant", "Total", "Cantidad", "Peso/Cant", "Total", "U. Medida"],
         ["Papa (Solanum tuberosum)", "VARIEDAD X", "Bolsas/Bolsitas", "1600", "17", "27200", "", "", "", "Kg."]]
d = r.leer_detalle(TEXTO, FILAS)
prueba("detalle: número y estado", d["numero"] == "0099000001-1" and d["estado"] == "Emitido")
prueba("detalle: motivo (no el S/D)", d["motivo"] == "COMERCIALIZACIÓN")
prueba("detalle: fechas", d["carga"] == "2026-12-12" and d["vencimiento"] == "2026-12-17")
prueba("detalle: propietario", d["propietario"] == "PRODUCTORA INVENTADA S A")
prueba("detalle: procedencia", d["procedencia"]["id"] == "01.001.0.00001/00" and d["procedencia"]["provincia"] == "CORDOBA")
prueba("detalle: comercializador", d["comercializador_destino"] == "20111111112")
prueba("detalle: puesto", d["destino"]["puesto"] == "1 / 2" and d["destino"]["id"] == "9999")
prueba("detalle: carga", len(d["carga_detalle"]) == 1 and d["carga_detalle"][0]["envio"]["total"] == 27200)
prueba("detalle: sin transportista", "TRANSPORTE" not in json.dumps(d) and "DNI" not in json.dumps(d))
prueba("kilos: envío si no hay arribo", r.kilos(d) == 27200)
d2 = json.loads(json.dumps(d))
d2["carga_detalle"][0]["arribo"]["total"] = 26900
prueba("kilos: arribo si lo hay", r.kilos(d2) == 26900)
prueba("número: miles con punto", r.numero("27.200") == 27200 and r.numero("1,5") == 1.5 and r.numero("27.200,5") == 27200.5)

os.makedirs(os.path.join(TMP, "20111111112", "dtv"))
hoy = dt.date(2026, 12, 12)
with open(os.path.join(TMP, "20111111112", "dtv", "0099000001-1.json"), "w") as fh:
    json.dump(d, fh)
prueba("releer: emitido sin arribo se relee", not r._ya_leido("20111111112", "0099000001-1", hoy))
with open(os.path.join(TMP, "20111111112", "dtv", "0099000002-2.json"), "w") as fh:
    json.dump({**d, "numero": "0099000002-2", "estado": "Anulado"}, fh)
prueba("releer: anulado no", r._ya_leido("20111111112", "0099000002-2", hoy))
prueba("releer: viejo no", r._ya_leido("20111111112", "0099000001-1", dt.date(2027, 3, 1)))
prueba("guardados", len(r.guardados("20111111112")) == 2)

# 14/12/2026 (capturas de Gaby, DTV 0015036648-8): Detalles de carga con Envío lleno y Arribo vacío, columna «#» al final
_f = [["", "Envio", "Arribo", ""], ["Producto-Uso", "Variedad", "Acondicionamiento", "Cantidad", "Peso/Cant", "Total",
      "Cantidad", "Peso/Cant", "Total", "U. Medida", "#"],
      ["Banana / Plátano (Musa x paradisiaca)", "", "Cajas", "42", "20", "840", "", "", "", "Kg.", ""]]
_d = r.leer_detalle("DATOS DEL MOVIMIENTO\nDTV 0015036648-8\nEmitido\nFECHA CARGA:\n14/12/2026\nDETALLES DE CARGA\n", _f)
_d["kilos"] = r.kilos(_d)
prueba("detalle real de SIGDTV: 840 kg de banana (envío, sin arribo)", _d["kilos"] == 840 and _d["carga"] == "2026-12-14"
       and _d["carga_detalle"][0]["acondicionamiento"] == "Cajas")
print(f"{ok}/{total} OK")
sys.exit(0 if ok == total else 1)
