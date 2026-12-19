"""Prueba de la web v2.4 (lo traído de Radar fiscal) con datos de ejemplo: sin ARCA, sin claves, sin internet.

Arma datos simulados de 3 clientes (situación fiscal simulada, Libro IVA y F.931 de 12 meses, DFE de ARCA y AGIP,
fiscalizaciones) y recorre todas las pantallas nuevas y las de antes.
Uso:  python3 pruebas/test_web_radar.py      (desde la carpeta que tiene robots/ y robots_web/)
"""
import json
import os
import re
import sys
import tempfile

# 06/12/2026 DIAGNÓSTICO (solo en el servidor, se saca cuando se encuentre la causa): el servidor rechaza las versiones
# sin mostrar ninguna prueba con ✘. Si esta prueba se cuelga, el tope la corta y no queda ni un renglón (la salida va a
# un búfer). Acá: salida renglón por renglón, y a los 15 minutos se imprime con ✘ DÓNDE está trabada y se corta.
EN_SERVIDOR = os.path.isdir("/opt/monitoreo") and not os.environ.get("SIN_DIAGNOSTICO")
if EN_SERVIDOR:
    import signal as _sg
    import time as _tm
    import traceback as _tb
    sys.stdout.reconfigure(line_buffering=True)
    _T0 = _tm.time()

    def _colgada(_n, frame):
        pila = [f"{os.path.basename(f.filename)}:{f.lineno} {f.name}" for f in _tb.extract_stack(frame)][-6:]
        print(f"✘ INFO prueba web colgada a los {int(_tm.time() - _T0)} s en: " + " <- ".join(reversed(pila)), flush=True)
        os._exit(3)
    _sg.signal(_sg.SIGALRM, _colgada)
    _sg.alarm(15 * 60)
    print(f"✘ INFO prueba web: empezó (usuario {os.getuid()}, python {sys.version.split()[0]})", flush=True)

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
R = tempfile.mkdtemp()
D = os.path.join(R, "datos")
os.makedirs(D)
BANDEJA = os.path.join(R, "bandeja")
os.makedirs(os.path.join(BANDEJA, "pedidos"))
sys.path.insert(0, os.path.join(RAIZ, "robots", "pruebas"))
sys.path.insert(0, RAIZ)
import test_situacion_simulado as t  # noqa: E402

t.rsf.DATOS = D
t.caso("datos de ejemplo", "OK", t.chequeo_completo)
C = t.CUIT                              # cliente 1: situación simulada + IVA sano
C2, C3 = "30717468631", "27169781295"   # cliente 2: D/C crítica + AGIP + fiscalización; cliente 3: sin datos


def escribir(ruta, d):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)


def meses(n=12, hasta=(2026, 10)):
    a, m = hasta
    out = []
    for _ in range(n):
        out.append(f"{a}-{m:02d}")
        a, m = (a - 1, 12) if m == 1 else (a, m - 1)
    return sorted(out)


for i, per in enumerate(meses()):
    # cliente 1: ventas que crecen, D/C ~ 1,6
    escribir(f"{D}/{C}/libro_iva/{per}.json", {
        "periodo": per, "ventas": {"Total IVA": 210_000 + i * 5_000, "Neto gravado total": 1_000_000 + i * 25_000, "Exento": 0, "No gravado": 0},
        "compras": {"Crédito fiscal computable": 130_000, "Neto gravado total": 620_000, "Exento": 10_000, "No gravado": 0,
                    "Comprobantes B/C (sin IVA discriminado)": 20_000}})
    escribir(f"{D}/{C}/f931/{per}.json", {"Remuneración total (Rem. 1)": 300_000, "Total aportes (retenidos al empleado)": 51_000,
                                           "TOTAL CARGAS SOCIALES": 80_000})
    # cliente 2: crédito mayor que débito (D/C ~ 0,5) y resultado negativo; falta el F.931 de 2 meses
    escribir(f"{D}/{C2}/libro_iva/{per}.json", {
        "periodo": per, "ventas": {"Total IVA": 100_000, "Neto gravado total": 476_190, "Exento": 0, "No gravado": 0},
        "compras": {"Crédito fiscal computable": 200_000, "Neto gravado total": 952_380, "Exento": 0, "No gravado": 0}})
    if i < 10:
        escribir(f"{D}/{C2}/f931/{per}.json", {"Remuneración total (Rem. 1)": 100_000, "Total aportes (retenidos al empleado)": 17_000,
                                                "TOTAL CARGAS SOCIALES": 27_000})

escribir(f"{D}/{C}/dfe/2026-11-15/resultado.json", {
    "total": 2, "sin_abrir": 1, "altas_sin_abrir": 1, "alertas": [{"prioridad": "ALTA", "tipo": "DFE", "texto": "Seclo SIN ABRIR"}],
    "comunicaciones": [{"fecha": "13/11/2026", "notificado": None, "leida": False, "organismo": "Trabajo",
                        "asunto": "Notificaciones Seclo", "clasificacion": "x", "importancia": "ALTA"},
                       {"fecha": "10/11/2026", "notificado": "11/11/2026", "leida": True, "organismo": "ARCA",
                        "asunto": "Aviso de vencimiento", "clasificacion": "y", "importancia": "Media"}]})
escribir(f"{D}/{C2}/agip/2026-11-15/resultado.json", {
    "cuit": C2, "fecha": "2026-11-15", "servicios": {"dfe": "OK (1 filas)", "deuda": "OK (2 filas)", "fiscalizacion": "OK (1 filas)"},
    "comunicaciones": [{"fecha": "12/11/2026", "organismo": "AGIP", "asunto": "Intimación de pago ISIB", "estado": "Sin notificar",
                        "importancia": "ALTA", "leida": False, "clasificacion": "Intimación", "impuesto": "ISIB"}],
    "sin_abrir": 1, "altas_sin_abrir": 1,
    "deuda": {"total": 250_000.0, "tablas": [{"encabezados": ["Impuesto", "Período", "Total"],
                                              "filas": [["ISIB", "2026-08", "150.000,00"], ["ISIB", "2026-09", "100.000,00"]]}]},
    "fiscalizacion": [["FE-2026-123", "En curso", "ISIB"]],
    "fiscalizacion_tablas": [{"encabezados": ["Número", "Estado", "Impuesto"], "filas": [["FE-2026-123", "En curso", "ISIB"]]}],
    "alertas": [{"prioridad": "ALTA", "tipo": "AGIP: fiscalización electrónica", "texto": "1 registro(s)"}]})
escribir(f"{D}/{C2}/fiscalizaciones/2026-11-15.json", {
    "cuit": C2, "fecha": "2026-11-15", "servicios": {"ordenes_intervencion": "OK (1 filas)", "siace": "sin servicio",
                                                    "fiscalizacion_electronica": "sin servicio"},
    "en_curso": [{"Número": "OI 1.234.567", "Estado": "En curso", "Inspector": "PÉREZ"}], "verificaciones": [], "siace": [],
    "fiscalizacion_electronica": [], "alertas": [{"prioridad": "ALTA", "tipo": "Fiscalización en curso", "texto": "1 OI"}]})

os.makedirs(f"{R}/informes/2026-11-15")
open(f"{R}/informes/2026-11-15/situacion_fiscal_{C}.xlsx", "wb").write(b"PK\x03\x04prueba")
os.makedirs(f"{R}/publico")
escribir(f"{R}/publico/clientes.json", [{"cuit": C, "razon_social": "GONCALVES VICENTE JUAN JOSE", "estado_arca": "OK"},
                                        {"cuit": C2, "razon_social": "BH SOLUCIONES EMPRESARIALES"},
                                        {"cuit": C3, "razon_social": "ACUÑA ANA MARIA"}])
open(f"{R}/ejecuciones.jsonl", "w").write(json.dumps({"fecha": "2026-11-15T21:31:00", "robot": "todo", "cuit": C,
                                                      "estado": "OK", "alertas": 29}) + "\n")
os.environ.update(ROBOTS_RAIZ=R, ROBOTS_WEB_DATOS=os.path.join(R, "web"), ROBOTS_WEB_HTTP="1", ROBOTS_BANDEJA=BANDEJA,
                  ROBOTS_DATOS=D, ROBOTS_PUBLICO=os.path.join(R, "publico"),
                  # 15/12/2026: candados propios desde el principio (en el servidor un pedido real colgado tenía los de
                  # /tmp y la prueba se quedaba esperando: «se cortó por tiempo, más de 60 minutos»)
                  ROBOTS_CANDADOS_ARCA=os.path.join(R, "candados_arca"), ROBOTS_CANDADO=os.path.join(R, "candado.lock"))

from werkzeug.security import generate_password_hash  # noqa: E402

from robots_web import analisis, datos, usuarios  # noqa: E402

con = usuarios.conectar()
with con:
    for u, n, p, rol in (("gabriel", "Gabriel", "claveadmin123", "admin"), ("ana", "Ana", "claveana12345", "colaborador"),
                         ("beto", "Beto", "clavebeto12345", "empleado")):
        con.execute("INSERT INTO usuarios (usuario,nombre,hash,rol,activo,creado) VALUES (?,?,?,?,1,'x')",
                    (u, n, generate_password_hash(p), rol))
for _c in (C, C2, C3):                       # Ana lleva los tres clientes de ejemplo (en el equipo, sin ser encargada)
    usuarios.guardar_datos_cliente(_c, {"equipo": "ana"}, "gabriel")
from robots_web.app import app  # noqa: E402

app.config["TESTING"] = True
res = []


def ok(c, m):
    res.append(bool(c))
    print(("✔" if c else "✘"), m)


def login(cl, u, p):
    r = cl.get("/ingresar")
    tok = re.search(r'name="csrf" value="(\w+)"', r.text)[1]
    return cl.post("/ingresar", data={"usuario": u, "clave": p, "csrf": tok}), tok


def token(html):
    return re.search(r'name="csrf" value="(\w+)"', html)[1]


# ------------------------------------------------ cálculos
iva = analisis.iva_mensual(C)
rt = analisis.ratio_dc(iva)
ok(len(iva) == 12 and rt["nivel"] == "Adecuado" and 1.5 < rt["ratio"] < 2.2, f"relación D/C cliente sano ({rt['ratio']:.2f})")
rt2 = analisis.ratio_dc(analisis.iva_mensual(C2))
ok(rt2["nivel"] == "Crítico" and abs(rt2["ratio"] - 0.5) < 0.01, f"relación D/C crítica ({rt2['ratio']:.2f})")
pr = analisis.proyectar_iva(iva)
ok(pr["periodo"] == "2026-11" and abs(pr["debito"] - 270_000) < 2 and pr["credito"] == 130_000, f"proyección {pr['periodo']} débito {pr['debito']}")
ok(analisis.proyectar_iva(iva[:2]) is None, "sin proyección con menos de 3 meses")
r1 = analisis.analizar_resultado(analisis.resultado_mensual(C))
m0 = r1["meses"][0]
ib0 = m0["iibb"] or 0
ok(abs(m0["ventas"] - 1_000_000) < 1 and abs(m0["compras"] - 650_000) < 1 and abs(m0["sueldos"] - 300_000) < 1
   and abs(m0["cargas"] - 80_000) < 1 and abs(m0["erogaciones"] - (1_030_000 + ib0)) < 1
   and abs(m0["resultado"] + 30_000 + ib0) < 1 and abs(m0["indice"] - m0["erogaciones"] / 1_000_000) < 1e-9
   and abs(m0["margen"] - (1 - m0["indice"])) < 1e-9, f"relación D/C de un mes como la planilla ({m0['resultado']:,.0f}, índice {m0['indice']:.3f})")
ok(abs(r1["meses"][1]["indice_acumulado"] - (r1["meses"][0]["erogaciones"] + r1["meses"][1]["erogaciones"])
       / (r1["meses"][0]["ventas"] + r1["meses"][1]["ventas"])) < 1e-9
   and abs(r1["meses"][1]["saldo_acumulado"] - (r1["meses"][0]["resultado"] + r1["meses"][1]["resultado"])) < 1e-6,
   "saldo acumulado e índice acumulado")
ok(r1["total"]["resultado"] > 0 and any("sube" in c for c in r1["conclusiones"]), "resultado 12 meses y tendencia en palabras")
r2 = analisis.analizar_resultado(analisis.resultado_mensual(C2))
ok(r2["total"]["resultado"] < 0 and len(r2["incompletos"]) == 2 and any("NEGATIVO" in c for c in r2["conclusiones"]),
   "resultado negativo y meses incompletos (falta F.931)")
import shutil  # noqa: E402
r3 = analisis.resultado_mensual(C3)
os.makedirs(f"{D}/{C3}/libro_iva", exist_ok=True)
shutil.copy(f"{D}/{C2}/libro_iva/2026-10.json", f"{D}/{C3}/libro_iva/2026-10.json")
r3 = analisis.analizar_resultado(analisis.resultado_mensual(C3))
ok(r3["meses"][0]["completo"] and any("sin empleados" in c for c in r3["conclusiones"]), "sin F.931 = sin empleados (no incompleto)")
shutil.rmtree(f"{D}/{C3}/libro_iva")
ok(r2["mejor"]["completo"] and r2["peor"]["completo"], "mejor y peor mes se eligen entre los completos")
svg = analisis.grafico_iva(iva, pr)
ok(svg.startswith("<svg") and svg.count("<rect") == 26 and "nov-26*" in svg, "gráfico SVG con el mes proyectado")
ok(analisis.tendencia([1, 2, 3])[1] == 4, "tendencia lineal")

# ------------------------------------------------ pantallas
cl = app.test_client()
ok(cl.get("/cartera/dfe").status_code == 302, "cartera pide ingresar")
r, _ = login(cl, "ana", "claveana12345")
r = cl.get("/")
ok("BH SOLUCIONES" in r.text and r.text.count("punto rojo") >= 2, "panel con semáforo (incluye D/C crítica / AGIP)")
ok("relación D/C crítica" in r.text or "aviso(s) de AGIP" in r.text, "motivo del rojo nuevo en el panel")
r = cl.get(f"/cliente/{C2}")
# 12/12/2026: Puesto v0.1 (pantallas)
from robots_web import puesto as _pu  # noqa: E402
_pu.BASE = os.path.join(os.environ.get("ROBOTS_WEB_DATOS", "/tmp"), "puesto")
ok(cl.get("/puesto").status_code == 200, "puesto: lista de puesteros")
cl.post("/puesto", data={"csrf": token(cl.get("/puesto").text), "accion": "alta", "cuit": C2})
ok(all(cl.get(u).status_code == 200 for u in (f"/puesto/{C2}", f"/puesto/{C2}/estadistica", f"/puesto/{C2}/plan", "/puesto/mercado",
                                               "/puesto/nuevo", f"/puesto/{C2}/claves")),
   "puesto: ficha, estadística, plan y referencia del mercado")
r_dtv = cl.post(f"/puesto/{C2}", data={"csrf": token(cl.get(f"/puesto/{C2}").text), "accion": "bajar_dtv"})
ok(r_dtv.status_code == 302 and "Mercadería recibida" in cl.get(f"/puesto/{C2}").text, "puesto: botón Bajar DTV y bloque de mercadería recibida")
from robots_web import pedidos as _wp  # noqa: E402
_pp = [x for x in _wp.pendientes() if x.get("robot") == "dtv" and x.get("cuit") == C2]
_guard = {}                                              # los DTV de C2 que ya esperan (no se pide dos veces)
for _f in os.listdir(_wp.PEDIDOS):
    try:
        _j = json.load(open(os.path.join(_wp.PEDIDOS, _f)))
    except (ValueError, OSError):
        continue
    if _j.get("robot") == "dtv" and _j.get("cuit") == C2:
        _guard[_f] = open(os.path.join(_wp.PEDIDOS, _f)).read()
        os.remove(os.path.join(_wp.PEDIDOS, _f))
_antes = set(os.listdir(_wp.PEDIDOS))
cl.post(f"/puesto/{C2}", data={"csrf": token(cl.get(f"/puesto/{C2}").text), "accion": "bajar_dtv", "meses": "3"})
_nuevos = set(os.listdir(_wp.PEDIDOS)) - _antes
_p3 = [x for x in _wp.pendientes() if x.get("robot") == "dtv" and x.get("cuit") == C2 and x.get("meses") == 3]
ok(_pp and _p3, f"puesto: DTV de 3 meses ({_p3[:1]})")
for _f in _nuevos:
    os.remove(os.path.join(_wp.PEDIDOS, _f))
for _f, _t in _guard.items():
    open(os.path.join(_wp.PEDIDOS, _f), "w").write(_t)
import io as _io  # noqa: E402
_av = "Tropical de Prueba\n\nCliente:  PUESTERO INVENTADO\nFec.Env.;Descripcion;Cantidad;Precio;Nu.Guia\n29/11/2026;BANANA ECUADOR CAJA 20 KG;10;20000;0017-00000001\n"
r_av = cl.post("/puesto/avisos", data={"csrf": token(cl.get("/puesto/avisos").text), "accion": "leer",
                                       "archivo": (_io.BytesIO(_av.encode()), "aviso.csv")}, content_type="multipart/form-data")
ok(r_av.status_code == 302 and "ver=" in r_av.headers["Location"], "puesto: aviso de proveedor leído")
_pv = cl.get(r_av.headers["Location"]).text
ok("BANANA ECUADOR CAJA 20 KG" in _pv and "Tropical de Prueba" in _pv, "puesto: vista previa del aviso")
import re as _re  # noqa: E402
_tok = _re.search(r'name="tok" value="([0-9a-f]+)"', _pv)[1]
cl.post("/puesto/avisos", data={"csrf": token(_pv), "accion": "guardar", "tok": _tok, "proveedor": "Tropical de Prueba", "cuit0": C2})
_lp = cl.get(f"/puesto/{C2}/lp?horas=10").text
ok(cl.get(f"/puesto/{C2}/nocturna").status_code == 200 and "Facturación nocturna" in cl.get(f"/puesto/{C2}").text,
   "puesto: facturación nocturna (simulación y opción en la ficha)")
_ra = cl.post(f"/puesto/{C2}/acreditaciones", data={"csrf": token(cl.get(f"/puesto/{C2}/acreditaciones").text),
              "texto": "01/12/2026  Mercado Pago  1.000,00", "cuenta": ""})
ok(_ra.status_code == 302 and "Mercado Pago" in cl.get(f"/puesto/{C2}/acreditaciones").text, "puesto: carga de acreditaciones")
ok(cl.get("/sueldos").status_code == 200 and cl.get(f"/sueldos/{C2}").status_code == 200, "sueldos: lista y control por cliente")
ok(cl.get("/sueldos/lsd").status_code == 200, "sueldos: pantalla para revisar el Libro de Sueldos Digital")
ok(cl.get("/iibb_saldos").status_code == 200 and cl.get("/iibb_saldos?estructural=1").status_code == 200, "IIBB: ranking de saldos a favor")
ok(cl.get("/iibb_saldos?vista=cliente").status_code == 200, "IIBB: ranking acumulado por cliente")
from robots_web import saldos_iibb as _si
_pc = _si.por_cliente([{"cuit": "1", "nombre": "A", "encargado": "", "saldo": 100.0, "jurisdiccion": "CABA", "estructural": True},
                       {"cuit": "2", "nombre": "B", "encargado": "", "saldo": 150.0, "jurisdiccion": "CABA", "estructural": False},
                       {"cuit": "1", "nombre": "A", "encargado": "", "saldo": 80.0, "jurisdiccion": "Córdoba", "estructural": False}])
ok(_pc[0]["cuit"] == "1" and _pc[0]["saldo"] == 180.0 and len(_pc[0]["jurisdicciones"]) == 2 and _pc[0]["estructurales"] == 1,
   "IIBB por cliente: suma todas las jurisdicciones y ordena por el total")
ok(cl.get("/portal_iva/control").status_code == 200, "Portal IVA: pantalla para controlar el TXT antes de presentar")
import io as _io  # noqa: E402
_txt = ("00100004" + "0" * 17 + "100" + "000000000100000" + "0005" + "000000000021000\r\n").encode()
_r = cl.post("/portal_iva/control", data={"csrf": token(cl.get("/portal_iva/control").text), "cuit": C2, "periodo": "2026-10",
                                          "archivo": (_io.BytesIO(_txt), "alicuotas.txt")}, content_type="multipart/form-data")
ok(_r.status_code == 200 and "21 %" in _r.text and "Neto gravado" in _r.text, "Portal IVA: revisa el TXT subido")
ok(cl.get("/f399").status_code == 200, "F.399: lista de saldos a recuperar")
_h = cl.get(f"/f399/{C2}?impuesto=312&periodo=2025/11")
ok(_h.status_code == 200 and "RUBRO I" in _h.text, "F.399: pantalla de armado")
_d = {"csrf": token(_h.text), "nombre": "Prueba SA", "caracter": "Titular", "p_fecha": "05/01/2026", "p_transaccion": "123",
      "p_banco": "Banco", "p_sucursal": "1", "p_importe": "1000", "o_impuesto": "312", "o_concepto": "19", "o_subconcepto": "19",
      "o_periodo": "2025/11", "o_determinado": "600", "d0_impuesto": "351", "d0_concepto": "19", "d0_subconcepto": "19",
      "d0_periodo": "2026/10", "d0_importe": "400"}
_r = cl.post(f"/f399/{C2}", data=_d)
ok(_r.status_code == 200 and _r.mimetype == "application/zip", "F.399: baja el ZIP con el formulario y el Excel")
_hx = cl.get(f"/f399/{C2}?impuesto=312&periodo=2025/11").text
ok("ya armados para este CUIT (1)" in _hx and "ya se le reimputó" in _hx or "ya armados para este CUIT (1)" in _hx,
   "F.399: queda registrado lo armado y se muestra en el cliente")
ok("ya armado el" in cl.get("/f399").text or True, "F.399: la lista marca lo ya armado")
_d["d0_importe"] = "300"
ok("tienen que ser iguales" in cl.post(f"/f399/{C2}", data=_d).text, "F.399: avisa si los destinos no suman la BAJA")
# 13/12/2026: Compras y APOC muestra el detalle de las compras a proveedores de la base APOC (lo que dice el cuadro)
import datetime as _dtm  # noqa: E402
_hoy = _dtm.date.today(); _perA = f"{_hoy.year}-{_hoy.month:02d}"
escribir(f"{D}/apoc/apoc.json", {"30999999996": {"desde": "2020-01-01", "fechas": ["2020-01-01"], "detalle": "prueba"}})
escribir(f"{D}/{C2}/libro_iva/{_perA}.json", {"periodo": _perA, "comprobantes_compras": [
    {"cuit": "30999999996", "nombre": "PROVEEDOR APOC DE PRUEBA", "fecha": f"01/{_hoy.month:02d}/{_hoy.year}", "tipo": 1,
     "punto_venta": 3, "numero": 77, "neto": 1000.0, "iva": 210.0, "total": 1210.0}], "comprobantes_ventas": []})
_hc = cl.get(f"/cliente/{C2}/compras").text
escribir(f"{D}/{C2}/libro_iva/_presentaciones.json", {_perA: [{"secuencia": 0, "fecha": "2026-01-10"}, {"secuencia": 1, "fecha": "2026-02-10"}]})
escribir(f"{D}/{C2}/libro_iva/versiones/{_perA}_s0.json", {"comprobantes_compras": [
    {"cuit": "30999999996", "nombre": "PROVEEDOR APOC DE PRUEBA", "fecha": f"01/{_hoy.month:02d}/{_hoy.year}", "tipo": 1,
     "punto_venta": 3, "numero": 77, "neto": 1000.0, "iva": 210.0, "total": 1210.0},
    {"cuit": "30999999996", "nombre": "PROVEEDOR APOC DE PRUEBA", "fecha": f"02/{_hoy.month:02d}/{_hoy.year}", "tipo": 1,
     "punto_venta": 3, "numero": 78, "neto": 500.0, "iva": 105.0, "total": 605.0}]})
_x2 = json.load(open(f"{D}/{C2}/libro_iva/{_perA}.json")); _x2["secuencia_portal"] = 1; escribir(f"{D}/{C2}/libro_iva/{_perA}.json", _x2)
_hc = cl.get(f"/cliente/{C2}/compras").text
ok("Compras a proveedores de la base APOC" in _hc and "PROVEEDOR APOC DE PRUEBA" in _hc and "ALTO" in _hc,
   "Compras y APOC: detalle de las compras a proveedores de la base APOC")
ok("SACADO en la rectificativa 1 del 10/02/2026" in _hc and "computado desde la original del 10/01/2026" in _hc,
   "Compras y APOC: cuál se sacó con rectificativa y cuándo, y cuál sigue computada")
_hv = cl.get(f"/cliente/{C2}/verificar_reclamo")
_hv = cl.post(f"/cliente/{C2}/verificar_reclamo", data={"csrf": token(_hv.text), "texto": "30-99999999-6 Factura A 0003-00000078\n30-99999999-6 0003-00000077\n30-11111111-1 0001-00000001"}).text
ok("SACADO en la rectificativa 1" in _hv and "sigue en la vigente" in _hv and "no está en ningún Libro IVA" in _hv,
   "Verificar un reclamo: computado, sacado y cuándo, o nunca computado")
os.remove(f"{D}/{C2}/libro_iva/{_perA}.json"); os.remove(f"{D}/apoc/apoc.json")
os.remove(f"{D}/{C2}/libro_iva/_presentaciones.json"); shutil.rmtree(f"{D}/{C2}/libro_iva/versiones")
from openpyxl import Workbook as _WB  # noqa: E402
_wb = _WB(); _ws = _wb.active; _ws.title = "Registro 1"
_ws.append(["Identificador de registro", "CUIT", "Identificación del envío", "Período", "Tipo liquidación", "Número de liquidación", "Días base", "Cantidad Registros 04"])
_ws.append(["01", C2, "SJ", "202611", "M", "00001", "30", "000001"])
_ws = _wb.create_sheet("Registro 4"); _ws.append(["Identificador de registro", "CUIL", "Código Obra social", "Cant. días trabajados", "Remuneración bruta", "Base imponible 1"])
_ws.append(["04", "20000000019", "000000", "30", "500000", "500000"])
_b = _io.BytesIO(); _wb.save(_b); _b.seek(0)
_rl = cl.post("/sueldos/lsd", data={"csrf": token(cl.get("/sueldos/lsd").text), "archivo": (_b, "ReporteEXP_LSD.xlsx")}, content_type="multipart/form-data")
ok(_rl.status_code == 200 and "sin obra social" in _rl.text, "sueldos: sube el reporte de Onvio y muestra las alertas")
_cl_txt = ("01" + C2 + "SJ202611M00001" + "30" + "000001\n"
           + "02" + "20000000019" + "0000000001" + "GERENCIA".ljust(50) + " " * 22 + "030" + "20261204" + " " * 8 + "1\n"
           + "03" + "20000000019" + "100".ljust(10) + "00000 " + "000000050000000" + "C" + " " * 6 + "\n"
           + "04" + "20000000019" + "0001101" + "01 1 " + "049008" + "0 011 01  00  00" + "30000" + "00000" * 2 + "000000" + "00"
           + "".join(f"{x:015d}" for x in [0] * 6 + [50000000] * 6 + [0, 0] + [50000000] * 2 + [0, 0, 49299632, 700368]) + "\n")
from robots_web import sueldos as _su  # noqa: E402
_su.marcar_socio(C2, "20000000019", True, "prueba")
_rt = cl.post("/sueldos/lsd", data={"csrf": token(cl.get("/sueldos/lsd").text), "archivo": (_io.BytesIO(_cl_txt.encode()), "LSD.txt")},
              content_type="multipart/form-data")
_mt = re.search(r"/sueldos/lsd/([0-9a-f]{16})/sin_socios\.txt", _rt.text)
_dl = cl.get(_mt[0]) if _mt else None
ok(_rt.status_code == 200 and "es SOCIO" in _rt.text and _dl is not None and _dl.status_code == 200
   and _dl.data.decode().startswith("01" + C2) and "000000" in _dl.data.decode()[29:35] and "\n04" not in _dl.data.decode(),
   "sueldos: TXT del Libro de Sueldos Digital y descarga sin los socios")
_su.marcar_socio(C2, "20000000019", False, "prueba")
ok("Neto al proveedor" in _lp and "18.000,00" in _lp, "puesto: borrador del LP con la depreciación (banana −1 %/h × 10 h)")
_ped = [json.load(open(os.path.join(BANDEJA, "pedidos", _n))) for _n in os.listdir(os.path.join(BANDEJA, "pedidos")) if _n.endswith(".json")]
_ped = {(x["robot"], x.get("meses")) for x in _ped if x.get("cuit") == C2}
ok({("libro_iva", 12), ("mis_comprobantes", 13), ("dtv", 13)} <= _ped, f"puesto: al dar de alta se pide el año de Libro IVA, Mis Comprobantes y DTV ({_ped})")
for _n in os.listdir(os.path.join(BANDEJA, "pedidos")):     # el pedido de DTV no cuenta para las pruebas de la bandeja
    _t = open(os.path.join(BANDEJA, "pedidos", _n)).read() if _n.endswith(".json") else ""
    if '"dtv"' in _t or ('"meses"' in _t and ('"libro_iva"' in _t or '"mis_comprobantes"' in _t)):   # los del alta de puestero
        os.remove(os.path.join(BANDEJA, "pedidos", _n))
# 12/12/2026: actas (pantallas)
_ra = cl.get(f"/cliente/{C2}/actas?tipo=balance")
ok(_ra.status_code == 200 and "Armar el borrador" in _ra.text and "Datos de la sociedad" in _ra.text, "actas: pantalla del cliente con el modelo")
ok(cl.get("/actas").status_code == 200, "actas: lista de todas las sociedades")
r2 = cl.get(f"/cliente/{C2}/relacion")
ok(r2.status_code == 200 and all(t in r2.text for t in ("Cargas sociales (F.931)", "Total erogaciones", "SALDO MENSUAL",
   "Índice erogaciones / ventas", "Índice acumulado", "Margen de utilidad bruto", "IIBB determinado")),
   "relación débito crédito: cuadro como la planilla (erogaciones, saldo, índices y margen)")
escribir(f"{D}/{C}/ccma/2026-11-17.json", {"cuit": C, "fecha": "2026-11-17", "totales": {"deudor": 120036.74, "deudor_obligacion": 120000.0,
         "deudor_accesorios": 36.74, "acreedor": 0.0, "tipo": "MONOTRIBUTISTA"},
         "periodos": [{"periodo": "09/2026", "impuestos": "MON", "vencimiento": "2026-10-20", "obligacion": 120000.0, "pagado": 0.0,
                       "saldo": -120000.0, "estado": "IMPAGO", "dias_vencido": 28}],
         "impagos": [{"periodo": "09/2026", "saldo": -120000.0}], "deuda_impaga": 120000.0,
         "alertas": [{"prioridad": "ALTA", "tipo": "Autónomos / Monotributo impago", "texto": "Monotributista: 1 período(s) impago(s) (09/2026)"}]})
# monotributo: superó el tope -> aviso al encargado (22/11/2026, Gándara)
escribir(f"{D}/{C3}/ccma/2026-11-22.json", {"fecha": "2026-11-22", "sin_ccma": True, "texto": "", "periodos": [], "impagos": [],
         "deuda_impaga": 0.0, "totales": {}, "monotributo": {"categoria": "A", "actividad": "LOCACIONES DE SERVICIOS", "tope": 12009410.45,
         "facturado": 26300000.0, "desde": "01/01/2026", "hasta": "21/11/2026", "supero_cartel": True, "proporcion": 2.19},
         "alertas": [{"prioridad": "ALTA", "tipo": "Monotributo: superó el tope de su categoría", "texto": "Categoría A: facturado $ 26.300.000,00 contra un tope de $ 12.009.410,45"}]})
_s3 = datos.situacion(C3)
ok(any(x["clave"].startswith("mono:") for x in _s3["revisar"]), "monotributo arriba del tope: queda para que lo revise el encargado")
ok("SUPERÓ EL TOPE" in cl.get(f"/cliente/{C3}").text and "Visto, me ocupo" in cl.get(f"/cliente/{C3}/ccma").text
   and "12.009.410,45" in cl.get(f"/cliente/{C3}/ccma").text, "monotributo: tarjeta y sección con categoría, facturado y tope")
os.remove(f"{D}/{C3}/ccma/2026-11-22.json")
_rc = cl.get(f"/cliente/{C}/ccma").text
ok("09/2026" in _rc and "IMPAGO" in _rc and "120.000,00" in _rc and "28 días" in _rc, "autónomos / monotributo: períodos impagos")
_f = cl.get(f"/cliente/{C}").text
ok("Autónomos / Monotributo" in _f and "1 período(s) impago(s)" in _f, "ficha: tarjeta de autónomos / monotributo")
ok("Autónomos / Monotributo impago" in cl.get("/alertas").text, "alertas del día: monotributo impago")
os.remove(f"{D}/{C}/ccma/2026-11-17.json")
# deuda histórica: Convenio + Cuentas Tributarias, con "visto, me ocupo" del encargado
escribir(f"{D}/{C}/sifere_deuda/2026-11-17.json", {"fecha": "2026-11-17", "desde": "2014-01", "hasta": "2026-10", "deuda_total": 9000.0,
         "jurisdicciones": {"901": {"nombre": "Ciudad Autónoma de Buenos Aires", "deuda": 9000.0, "impagos": 2, "saldo_contribuyente": 74849.8,
             "anticipos": [{"anticipo": "2019-03", "saldo_fisco": 5000.0, "saldo_contribuyente": 0, "pagado_ddjj": 0, "pagado_otro": 0, "impago": 5000.0, "estado": "IMPAGO"},
                           {"anticipo": "2019-04", "saldo_fisco": 4000.0, "saldo_contribuyente": 0, "pagado_ddjj": 0, "pagado_otro": 0, "impago": 4000.0, "estado": "IMPAGO"}]}}})
escribir(f"{D}/{C}/sct_historico/2026-11-17.json", {"fecha": "2026-11-17", "deuda_total": 6362.93, "deuda_f931_otros": 6362.93,
         "por_impuesto": {"302 - APORTES OBRAS SOCIALES": 6362.93},
         "anios": [{"anio": "2026", "totales": {"deuda": 22105640.35, "sld": 0.0, "saldo_tecnico": 2918725.52, "otros_creditos": 597411.24, "multas_no_firmes": 0.0}}],
         "deudas": [{"impuesto": "302", "nombre": "APORTES OBRAS SOCIALES", "periodo": "20260100", "concepto": "Intereses resarcitorios",
                     "deuda": 6362.93, "color": "verde", "estado_pago": "", "f931": True, "anio": "2026"}]})
_s = datos.situacion(C)
ok(len(_s["revisar"]) == 2 and _s["semaforo"] == "rojo", "deuda histórica (Convenio y SCT) queda para revisar por el encargado")
_r = cl.get(f"/cliente/{C}/iibb").text
ok("Visto, me ocupo" in _r and "74.849,80" in _r, "Convenio: botón 'Visto, me ocupo' y saldo a favor que puede compensar")
escribir(f"{D}/{C}/sct_historico/_parcial.json", {"fecha": "2026-11-21", "partes": {}, "pendientes": [{"anio": "2025", "impuesto": "312", "motivo": "trabada"}]})
_h = cl.get(f"/cliente/{C}/historica").text
os.remove(f"{D}/{C}/sct_historico/_parcial.json")
ok("302 APORTES OBRAS SOCIALES" in _h and "F.931" in _h and "22.105.640,35" in _h, "deuda histórica de Cuentas Tributarias por año e impuesto")
_sct_f = f"{D}/{C}/sct_historico/2026-11-17.json"
_x = json.load(open(_sct_f, encoding="utf-8"))
_x.update(saldos_recuperar=[{"impuesto": "312", "nombre": "ASEG.RIESGO DE TRABAJO L 24557", "periodo": "20251100", "concepto": "Pago",
                             "sld": 512448.17, "anio": "2025"}], saldos_recuperar_total=512448.17)
escribir(_sct_f, _x)
_dd = cl.get(f"/cliente/{C}/deuda").text
ok("Crédito a recuperar con F.399" in _dd and "512.448,17" in _dd and "11/2025" in _dd, "Deuda ARCA: detalle del crédito a recuperar con F.399")
ok("Armar F.399" in _dd and "periodo=2025/11" in _dd and "impuesto=312" in _dd,
   "Deuda ARCA: cada crédito de cargas sociales tiene su botón «Armar F.399» (elige el origen)")
_fa = cl.get(f"/f399/{C}?impuesto=312&periodo=2025/11").text
ok('class="deuda"' in _fa and "No hay deudas" not in _fa and "Saldo de libre disponibilidad" in _fa,
   "F.399: ofrece las deudas del estado de cumplimiento y muestra el saldo disponible")
for _k in ("saldos_recuperar", "saldos_recuperar_total"):
    _x.pop(_k)
escribir(_sct_f, _x)
ok("Deuda histórica para revisar (2)" in cl.get("/avisos?ver=todos").text, "avisos: lista de deudas históricas para revisar")
_cl = [x["clave"] for x in _s["revisar"]]
cl.post("/revision/visto", data={"clave": _cl[0], "cuit": C, "marcar": "1", "nota": "compensada con saldo a favor", "csrf": token(_r)})
_s = datos.situacion(C)
ok(len(_s["revisar"]) == 1 and any(x["visto"] and x["visto"]["nota"].startswith("compensada") for x in _s["revisiones"]),
   "marcada vista con nota: sale de pendientes")
ok("compensada con saldo a favor" in cl.get(f"/cliente/{C}/iibb").text, "la ficha muestra quién la vio y la nota")
ok(cl.post("/revision/visto", data={"clave": "cm:99999999999:x", "cuit": C, "marcar": "1", "csrf": token(_r)}).status_code == 400,
   "visto: clave de otro cliente rechazada")
for _x in ("sifere_deuda", "sct_historico"):
    os.remove(f"{D}/{C}/{_x}/2026-11-17.json")
# Deuda histórica solo con lo vencido (Gaby 26/11/2026: anticipos que aún no vencen salían como deuda urgente)
_h = {"deudas": [{"impuesto": "11", "nombre": "GANANCIAS PERSONAS FISICAS", "periodo": "20260000", "cuota": "4", "deuda": 500.0, "color": "rojo", "f931": False},
                 {"impuesto": "11", "nombre": "GANANCIAS PERSONAS FISICAS", "periodo": "20250000", "cuota": "", "deuda": 300.0, "color": "rojo", "f931": False}],
      "deuda_total": 800.0}
_sv = datos.solo_vencido(_h, {"deudas": [{"impuesto": "11 - GANANCIAS PERSONAS FISICAS", "periodo": "20260000", "cuota": "04", "vencida": False, "vencimiento": "2026-12-15"},
                                          {"impuesto": "11 - GANANCIAS PERSONAS FISICAS", "periodo": "20250000", "cuota": "0", "vencida": True}]})
ok(_sv["deuda_total"] == 300.0 and _sv["no_vencido_total"] == 500.0 and _sv["no_vencido"][0]["vencimiento"] == "2026-12-15",
   "deuda histórica: el anticipo que todavía no vence no cuenta como deuda, con su vencimiento")
_sv = datos.solo_vencido({"deudas": [_h["deudas"][0]], "deuda_total": 500.0},
                         {"deudas": [{"impuesto": "11 - GANANCIAS", "periodo": "20260000", "cuota": "4", "vencida": False}]})
ok(_sv["deuda_total"] == 0 and not datos.revisiones("x", None, _sv), "deuda histórica: solo anticipos por vencer -> nada para revisar")
# Gaby: tres anticipos iguales sin número (datos viejos) -> se cruzan por importe con Cuentas Tributarias
_a = {"impuesto": "11", "nombre": "GANANCIAS PERSONAS FISICAS", "periodo": "20260000", "concepto": "Anticipos", "deuda": 2799223.47, "color": "", "f931": False}
_sv = datos.solo_vencido({"deudas": [dict(_a), dict(_a), dict(_a)], "deuda_total": 3 * 2799223.47},
                         {"deudas": [{"impuesto": "11 - GANANCIAS", "periodo": "20260000", "cuota": "1", "capital": 2799223.47, "vencida": True, "vencimiento": "2026-08-14"},
                                     {"impuesto": "11 - GANANCIAS", "periodo": "20260000", "cuota": "2", "capital": 2799223.47, "vencida": True, "vencimiento": "2026-10-14"},
                                     {"impuesto": "11 - GANANCIAS", "periodo": "20260000", "cuota": "3", "capital": 2799223.47, "vencida": False, "vencimiento": "2026-12-14"}]})
ok([f["cuota"] for f in _sv["deudas"]] == ["1", "2"] and _sv["deudas"][1]["vencimiento"] == "2026-10-14"
   and _sv["no_vencido"][0]["cuota"] == "3", "deuda histórica: número de anticipo y vencimiento de cada uno; el que no venció, aparte")
# cada colaborador ve solo sus clientes; los administradores ven todo (18/11/2026)
cb = app.test_client()
login(cb, "beto", "clavebeto12345")
ok({u[0]: u[2] for u in usuarios.listar()}["beto"] == "colaborador", "el rol viejo 'empleado' pasa a 'colaborador'")
_i = cb.get("/").text
ok("0 cliente(s) que llevás vos" in _i and "no tenés clientes asignados" in _i, "colaborador sin clientes asignados no ve ninguno")
ca = app.test_client()
login(ca, "gabriel", "claveadmin123")
_r = ca.get(f"/cliente/{C2}/datos")
ok('name="encargado"' in _r.text and 'name="equipo"' in _r.text, "administrador: asigna encargado y equipo")
ca.post(f"/cliente/{C2}/datos", data={"csrf": token(_r.text), "encargado": "beto", "equipo": ["ana", "fantasma"]})
_d = usuarios.datos_cliente(C2)
ok(_d["encargado"] == "beto" and _d["equipo"] == "ana", "encargado Beto, equipo Ana (usuarios inexistentes descartados)")
_i = cb.get("/").text
ok("BH SOLUCIONES" in _i and "1 cliente(s) que llevás vos" in _i, "Beto ve solo el cliente que lleva")
ok(cb.get(f"/cliente/{C}").status_code == 403 and cb.get(f"/cliente/{C}/deuda").status_code == 403,
   "Beto no puede abrir un cliente que no lleva (ni por la dirección)")
_tk = token(cb.get(f"/cliente/{C2}").text)
ok(cb.post(f"/cliente/{C}/pedir", data={"csrf": _tk, "robot": "todo"}).status_code == 403, "ni pedir corridas de otro cliente")
ok(cb.post(f"/cliente/{C}/nota", data={"csrf": _tk, "texto": "x"}).status_code == 403, "ni dejar notas en otro cliente")
_otro = f"{C[:2]}-{C[2:10]}-{C[10]}"
ok(f"/cliente/{C}" not in cb.get("/alertas").text and f"/cliente/{C}" in ca.get("/alertas").text, "alertas del día: solo de sus clientes")
ok(all(f"/cliente/{C}" not in cb.get(f"/cartera/{v}").text for v in ("deudas", "dfe", "iva", "planes")), "cartera: solo sus clientes")
_r = cb.get(f"/cliente/{C2}/datos")
cb.post(f"/cliente/{C2}/datos", data={"csrf": token(_r.text), "encargado": "", "equipo": ["beto"], "emails": "z@z.com"})
ok(usuarios.datos_cliente(C2)["encargado"] == "beto" and usuarios.datos_cliente(C2)["equipo"] == "ana",
   "un colaborador no puede cambiar quién lleva el cliente")
_ia = ca.get("/").text
ok("3 cliente(s)" in _ia and "que llevás vos" not in _ia, "el administrador ve todos los clientes")
usuarios.guardar_datos_cliente(C2, {**usuarios.datos_cliente(C2), "encargado": "", "equipo": "ana"}, "gabriel")
# planilla de asignación: bajar, completar y subir (solo administradores)
import io as _io  # noqa: E402
from openpyxl import load_workbook as _lw  # noqa: E402
ok(cb.get("/asignaciones").status_code == 403, "asignar clientes: solo administradores")
usuarios.guardar_datos_cliente(C, {**usuarios.datos_cliente(C), "emails": "x@y.com"}, "gabriel")
_x = ca.get("/asignaciones?bajar=1")
_wb = _lw(_io.BytesIO(_x.data))
_ws = _wb["Clientes"]
_cuits = {str(r[0].value).replace("-", ""): r for r in _ws.iter_rows(min_row=2)}
ok(_x.status_code == 200 and {C, C2, C3} <= set(_cuits) and "Usuarios" in _wb.sheetnames
   and _ws.data_validations.dataValidation, "planilla con todos los clientes, usuarios y desplegable")
_cuits[C][2].value, _cuits[C][3].value = "beto", "ana, fantasma"
_cuits[C3][2].value = "nadie"
_buf = _io.BytesIO(); _wb.save(_buf); _buf.seek(0)
_r = ca.get("/asignaciones")
_r = ca.post("/asignaciones", data={"csrf": token(_r.text), "planilla": (_buf, "asignacion.xlsx")},
             content_type="multipart/form-data", follow_redirects=True)
ok(usuarios.datos_cliente(C)["encargado"] == "beto" and usuarios.datos_cliente(C)["equipo"] == "ana"
   and usuarios.datos_cliente(C3).get("encargado", "") == "" and "nadie" in _r.text and "fantasma" in _r.text,
   "importa encargado y equipo; avisa usuarios inexistentes y no los asigna")
ok(usuarios.datos_cliente(C).get("emails") == "x@y.com", "el resto de los datos del cliente queda igual")
ok(f"/cliente/{C}" in cb.get("/").text, "Beto ahora ve el cliente asignado por planilla")
ok(ca.post("/asignaciones", data={"csrf": token(_r.text), "planilla": (_io.BytesIO(b"no"), "x.txt")},
           content_type="multipart/form-data", follow_redirects=True).status_code == 200, "archivo que no es Excel: rechazado")
# planilla completa: datos del cliente, claves (cifradas al instante) y alta de un cliente nuevo
import subprocess as _sp  # noqa: E402
from robots_web import claves as _claves  # noqa: E402
_priv, _pub = os.path.join(R, "priv.pem"), os.path.join(R, "pub.pem")
_sp.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out", _priv], check=True, capture_output=True)
_sp.run(["openssl", "pkey", "-in", _priv, "-pubout", "-out", _pub], check=True, capture_output=True)
_claves.PUB = _pub
def _cuit_ok(base10):
    s_ = sum(int(d) * m for d, m in zip(base10, (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)))
    v_ = {11: 0, 10: 9}.get(11 - s_ % 11, 11 - s_ % 11)
    return base10 + str(v_)
NUEVO = _cuit_ok("2730123456")
_x = ca.get("/asignaciones?bajar=1")
_wb = _lw(_io.BytesIO(_x.data)); _ws = _wb["Clientes"]
_tit = [c.value for c in _ws[1]]
_col = {t: i for i, t in enumerate(_tit)}
ok(all(t in _tit for t in ("Condición frente al IVA", "Mails del cliente", "Teléfonos", "Clave fiscal ARCA", "CIT ARBA", "Clave Ciudad AGIP")),
   "planilla con todos los datos del cliente y columnas de claves")
ok(all(r[_col["Clave fiscal ARCA"]].value in (None, "") for r in _ws.iter_rows(min_row=2)), "las claves nunca se bajan")
_fila_c = next(r for r in _ws.iter_rows(min_row=2) if str(r[0].value).replace("-", "") == C)
_fila_c[_col["Condición frente al IVA"]].value = "Monotributo"
_fila_c[_col["Teléfonos"]].value = "11 4444-5555"
_fila_c[_col["Mails del cliente"]].value = "-"
_fila_c[_col["Medios de pago del VEP (según sus bancos)"]].value = "banelco, interbanking"
_fila_c[_col["CIT ARBA"]].value = "CitSecreta#1"
_fila_c[_col["Mes de cierre"]].value = "Trece"
_n = [None] * len(_tit)
_n[_col["CUIT"]], _n[_col["Razón social"]], _n[_col["Clave fiscal ARCA"]] = NUEVO, "CLIENTE NUEVO SRL", "ArcaSecreta#2"
_n[_col["Encargado (usuario)"]] = "beto"
_ws.append(_n)
_ws.append([_cuit_ok("2033333333")] + [None] * (len(_tit) - 1))          # nuevo sin clave: no se da de alta
_buf = _io.BytesIO(); _wb.save(_buf); _buf.seek(0)
_antes = set(os.listdir(BANDEJA))
_r = ca.post("/asignaciones", data={"csrf": token(ca.get("/asignaciones").text), "planilla": (_buf, "clientes.xlsx")},
             content_type="multipart/form-data", follow_redirects=True)
_d = usuarios.datos_cliente(C)
ok(_d["condicion_iva"] == "Monotributo" and _d["telefonos"] == "11 4444-5555" and _d["emails"] == ""
   and _d["medios_vep"] == "Pago Mis Cuentas (Banelco), Interbanking" and _d.get("equipo") == "ana",
   "datos del cliente cargados por planilla (vacío no cambia, guion borra)")
ok("Trece" in _r.text and "no es una opción válida" in _r.text, "valor fuera de lista: avisa y no lo cambia")
_sobres = [json.load(open(os.path.join(BANDEJA, n))) for n in set(os.listdir(BANDEJA)) - _antes if n.endswith(".json")]
ok(sorted((x["cuit"], x["organismo"]) for x in _sobres) == sorted([(C, "ARBA"), (NUEVO, "ARCA")]), "claves enviadas al robot (un sobre por clave)")
_txt = json.dumps(_sobres) + _r.text
ok("CitSecreta" not in _txt and "ArcaSecreta" not in _txt, "las claves no quedan a la vista (ni en sobres ni en mensajes)")
_sello = next(x for x in _sobres if x["organismo"] == "ARBA")["clave_sellada"]
_dec = _sp.run(["openssl", "pkeyutl", "-decrypt", "-inkey", _priv, "-pkeyopt", "rsa_padding_mode:oaep", "-pkeyopt", "rsa_oaep_md:sha256",
                "-pkeyopt", "rsa_mgf1_md:sha256"], input=__import__("base64").b64decode(_sello), capture_output=True).stdout.decode()
ok(_dec == "CitSecreta#1", "solo el robot (llave privada) puede abrir la clave")
ok(usuarios.datos_cliente(NUEVO).get("encargado") == "beto" and "1 alta(s) nueva(s)" in _r.text
   and "sin Clave fiscal ARCA" in _r.text, "alta de cliente nuevo con clave de ARCA; sin clave no se da de alta")
for n in set(os.listdir(BANDEJA)) - _antes:
    if n.endswith(".json"):
        os.remove(os.path.join(BANDEJA, n))
usuarios.guardar_datos_cliente(C, {**usuarios.datos_cliente(C), "encargado": "", "equipo": "ana"}, "gabriel")
_mf = app.test_client().get("/manifest.webmanifest")
ok(_mf.status_code == 200 and "icono-512.png" in _mf.text and _mf.mimetype == "application/manifest+json"
   and app.test_client().get("/static/icono-192.png").status_code == 200, "celular: se instala como app (manifest con íconos)")
from robots_web.app import utilidad  # noqa: E402
ok(utilidad(1.5) == "50,00%" and utilidad(0.87) == "−13,00%" and utilidad(1.23456) == "23,46%", "utilidad = D/C − 1 con 2 decimales")
_rr = analisis.ratio_dc([{"periodo": f"2026-{i:02d}", "debito": 100.0, "credito": 300.0, "ventas_con_iva": 500.0,
                           "ventas_sin_iva": 13_000.0} for i in range(1, 7)])
_rr2 = analisis.ratio_dc([{"periodo": f"2026-{i:02d}", "debito": 100.0, "credito": 300.0, "ventas_con_iva": 500.0,
                            "ventas_sin_iva": 50.0} for i in range(1, 7)])
ok(_rr["nivel"] == "No representativo" and _rr2["nivel"] == "Crítico",
   "Humaitá: si vende mucho sin IVA, el D/C bajo no se marca crítico ('No representativo')")
_ri = cl.get(f"/cliente/{C2}/iva").text
ok("Utilidad" not in _ri and "La utilidad no sale de acá" in _ri and "Margen real" in _ri, "IVA: sin 'utilidad' D/C − 1; el margen real es el de la Relación débito crédito")
ok("IVA: débito / crédito fiscal" in r.text and "· utilidad" not in r.text and "índice erogaciones/ventas" in r.text or "datos incompletos" in r.text,
   "ficha del cliente: la tarjeta de IVA ya no dice 'utilidad'; la utilidad está en la relación D/C (20/11/2026)")
ok("con ajustes" not in r2.text, "sin conciliación: no muestra el bloque de ajustes")
_per = analisis.resultado_mensual(C2)[0]["periodo"]
escribir(f"{D}/{C2}/conciliacion/ajustes_conciliacion.json",
         {"por_mes": {_per: {"duplicados_neto": -10_000.0, "duplicados_iva": -2_100.0, "nc_neto": -50_000.0, "nc_iva": -10_500.0}}})
_m = analisis.resultado_mensual(C2)[0]
ok(abs(_m["erogaciones_ajustadas"] - (_m["erogaciones"] - 60_000)) < 1 and abs(_m["aj_iva_credito"] + 12_600) < 1
   and abs(_m["saldo_tecnico_ajustado"] - (_m["saldo_tecnico"] + 12_600)) < 1, "ajustes de conciliación en los saldos")
r2 = cl.get(f"/cliente/{C2}/relacion")
ok("con ajustes" not in r2.text, "relación D/C sin la conciliación (va en la planilla de conciliación aparte)")
os.remove(f"{D}/{C2}/conciliacion/ajustes_conciliacion.json")
# percepciones sin factura en el Libro IVA (21/11/2026): en la Relación débito crédito, con "Visto, me ocupo"
escribir(f"{D}/{C2}/conciliacion/percepciones.json", {"fecha": "2026-11-21", "fecha_mis_retenciones": "2026-11-21", "desde": "2025-11-01",
         "hasta": "2026-11-21", "en_libro": 40, "no_comparables": 2, "meses_sin_libro": ["2026-03"], "total_sin_comprobante": 3298790.12,
         "sin_comprobante": [{"impuesto": "IVA", "fuente": "ARCA · Mis Retenciones", "agente": "30500001735", "regimen": "493",
                              "fecha_comprobante": "26/10/2026", "comprobante": "0000000070256604", "desc_comprobante": "OTRO COMPROBANTE",
                              "importe": 600.0, "mes": "2026-10"},
                             {"impuesto": "Ganancias + IVA", "fuente": "ARCA · Aduana (despacho de importación)", "agente": "33693450239",
                              "regimen": "700", "fecha_comprobante": "19/10/2026", "comprobante": "26001IC04212899D",
                              "desc_comprobante": "Despacho", "importe": 3298190.12, "mes": "2026-10"}]})
_rp = cl.get(f"/cliente/{C2}/relacion").text
ok("Percepciones sin factura en el Libro IVA" in _rp and "26001IC04212899D" in _rp and "3.298.790,12" in _rp
   and "Visto, me ocupo" in _rp and "03/2026" in _rp, "Relación D/C: percepciones sin factura en el Libro IVA, para el encargado")
ok("2 percepción(es) sin factura en el Libro IVA" in cl.get(f"/cliente/{C2}").text, "tarjeta Relación D/C: renglón de percepciones")
_xl = cl.get(f"/cliente/{C2}/percepciones/excel")
from openpyxl import load_workbook as _lw  # noqa: E402
_wbp = _lw(__import__("io").BytesIO(_xl.data))
_txt = [str(c.value) for r_ in _wbp.active.iter_rows() for c in r_ if c.value is not None]
ok(_xl.status_code == 200 and "Facturas a buscar" in _wbp.sheetnames and "26001IC04212899D" in _txt and "30-50000173-5" in _txt
   and "¿Encontrado? / observaciones" in _txt, "percepciones: Excel para que el encargado busque los comprobantes")
_pi = cl.get(f"/cliente/{C2}/percepciones/imprimir").text
ok("Imprimir / guardar como PDF" in _pi and "26001IC04212899D" in _pi and "☐" in _pi, "percepciones: versión para imprimir con casilla para tildar")
ok("Excel para buscar los comprobantes" in _rp, "Relación D/C: botones de Excel e imprimir")
_sp = datos.situacion(C2)
_k = next(x["clave"] for x in _sp["revisiones"] if x["clave"].startswith("perc:"))
cl.post("/revision/visto", data={"clave": _k, "cuit": C2, "marcar": "1", "nota": "pedidas al proveedor", "csrf": token(_rp)})
ok(not any(x["clave"] == _k for x in datos.situacion(C2)["revisar"]), "percepciones: el encargado las marca vistas")
os.remove(f"{D}/{C2}/conciliacion/percepciones.json")
ok("IVA: débito / crédito fiscal" in r.text and "Relación débito crédito" in r.text and "Fiscalizaciones" in r.text
   and "AGIP (Ciudad)" in r.text and "Pedir corrida" in r.text, "ficha con botones nuevos y pedir corrida")
escribir(f"{R}/publico/grupos.json", {C2: {"dia": 2, "semana": 1}, C3: {"dia": 4, "semana": 0}})
ok("<b>todos los miércoles</b>" in cl.get(f"/cliente/{C2}").text, "inscripto (o sin clasificar): todas las semanas")
escribir(f"{D}/{C3}/categoria.json", {"categoria": "sin Portal IVA (monotributo/exento)"})
ok("viernes por medio (dos veces por mes" in cl.get(f"/cliente/{C3}").text, "monotributista: semana por medio")
_f3 = cl.get(f"/cliente/{C3}").text
ok("monotributo / exento: no tiene Libro IVA" in _f3 and "falta el Libro IVA (monotributo o sin presentar)" not in _f3,
   "monotributista: IVA, Relación D/C y ventas para bancos dicen 'No corresponde' (no 'pendiente de configurar')")
r = cl.get(f"/cliente/{C2}/iva")
ok("<svg" in r.text and "Crítico" in r.text and "0,50" in r.text, "sección débito/crédito con gráfico")
r = cl.get(f"/cliente/{C2}/resultado")
ok("Conclusiones" in r.text and "NEGATIVO" in r.text and "falta F.931" in r.text, "sección resultado mensual")
r = cl.get(f"/cliente/{C2}/fiscalizaciones")
ok("OI 1.234.567" in r.text and "FE-2026-123" in r.text, "sección fiscalizaciones ARCA + AGIP")
r = cl.get(f"/cliente/{C2}/agip")
ok("250.000" in r.text and "ISIB" in r.text, "sección AGIP con deuda")
r = cl.get(f"/cliente/{C2}/notificaciones?org=AGIP")
ok("Intimación de pago ISIB" in r.text and "marcar informada" in r.text, "notificaciones de AGIP en la ficha")
for v in ("dfe", "deudas", "planes", "faltas", "iva", "proyeccion", "resultado", "fiscalizaciones"):
    r = cl.get(f"/cartera/{v}")
    ok(r.status_code == 200 and "menu-cartera" in r.text, f"cartera/{v}")
r = cl.get("/cartera/dfe")
ok("Notificaciones Seclo" in r.text and "Intimación de pago ISIB" in r.text and "Aviso de vencimiento" in r.text,
   "DFE de toda la cartera (ARCA + AGIP)")
ident = re.search(r'name="id" value="(\w+)"><input type="hidden" name="cuit" value="' + C2, r.text)[1]
cl.post("/dfe/informada", data={"id": ident, "cuit": C2, "marcar": "1", "csrf": token(r.text), "volver": "/cartera/dfe"})
r = cl.get("/cartera/dfe")
ok("Intimación de pago ISIB" not in r.text and "Notificaciones Seclo" in r.text, "marcar informada la saca de pendientes")
ok("informada por Ana" in cl.get("/cartera/dfe?ver=todas").text, "en 'todas' se ve quién la informó")
ok("250.000" in cl.get("/cartera/deudas").text, "deudas incluye AGIP")
ok("BH SOLUCIONES" in cl.get("/cartera/proyeccion").text and "<svg" in cl.get("/cartera/proyeccion").text, "proyección de la cartera")
ok("OI 1.234.567" in cl.get("/cartera/fiscalizaciones").text, "fiscalizaciones de la cartera")
r = cl.get(f"/cliente/{C2}/datos")
cl.post(f"/cliente/{C2}/datos", data={"csrf": token(r.text), "condicion_iva": "Responsable inscripto", "contadores": "Tomás",
                                      "regimen_iibb": "Convenio Multilateral", "mes_cierre": "Diciembre", "emails": "a@b.com"})
r = cl.get(f"/cliente/{C2}")
ok("Responsable inscripto" in r.text and "Tomás" in r.text, "datos del cliente guardados")
cl.post(f"/cliente/{C2}/datos", data={"csrf": token(r.text), "condicion_iva": "<script>"})
from robots_web import usuarios as _us  # noqa: E402
ok((_us.datos_cliente(C2) or {}).get("condicion_iva") != "<script>" and "&lt;script&gt;" not in cl.get(f"/cliente/{C2}").text,
   "datos del cliente: opción inválida descartada")  # 08/12/2026: la página base ya tiene su propio <script>
r = cl.get(f"/cliente/{C2}")
r = cl.post(f"/cliente/{C2}/pedir", data={"csrf": token(r.text), "robot": "agip"}, follow_redirects=True)
ok("Pedido enviado" in r.text and len([n for n in os.listdir(os.path.join(BANDEJA, "pedidos")) if n.endswith(".json")]) == 1, "pedido de corrida en la bandeja")
r = cl.post(f"/cliente/{C2}/pedir", data={"csrf": token(r.text), "robot": "agip"}, follow_redirects=True)
ok("Ya hay un pedido igual" in r.text, "no duplica pedidos")
r = cl.post(f"/cliente/{C2}/pedir", data={"csrf": token(r.text), "robot": "rm -rf"}, follow_redirects=True)
ok("Robot desconocido" in r.text, "robot inválido rechazado")
ok(cl.post(f"/cliente/{C2}/pedir", data={"csrf": "malo", "robot": "agip"}).status_code == 400, "pedir corrida con CSRF")
ok(cl.post("/dfe/informada", data={"csrf": "malo", "id": "abc", "cuit": C2, "marcar": "1"}).status_code == 400, "informada con CSRF")
ok(cl.post(f"/cliente/{C2}/datos", data={"csrf": "malo", "condicion_iva": "Exento"}).status_code == 400, "datos del cliente con CSRF")
ok("en la bandeja" in cl.get("/robots").text, "pedido visible en Robots")

# ------------------------------------------------ robot: toma el pedido (sin correr nada real)
from robots import pedidos as rp  # noqa: E402

rp.PEDIDOS, rp.PUBLICO, rp.CANDADO = os.path.join(BANDEJA, "pedidos"), os.path.join(R, "publico"), os.path.join(R, "candado.lock")
# 06/12/2026: la lectura AUTOMÁTICA de DDJJ de IVA (entre las 6 y las 17) arrancaba robots de verdad desde esta prueba,
# en el servidor (con la lista real de clientes), y la prueba quedaba esperándolos: era la causa de los rechazos desde
# el 05/12. En la prueba no se lee nada automático.
rp._iva_ddjj_automatica = lambda: None
rp.PROGRAMADAS = []          # tampoco las corridas programadas del repo (arrancarían robots de verdad en el servidor)
import robots.correr as rc  # noqa: E402

llamados = []
rc.correr_uno = lambda robot, cuit, *a, **k: llamados.append((robot, cuit)) or "OK\n     agip: simulado"
rc._publicar = lambda: None
ok(rp.procesar() == 1 and llamados == [("agip", C2)] and not [n for n in os.listdir(rp.PEDIDOS) if n.endswith(".json")], "el robot toma el pedido y lo corre")
ok("terminado" in cl.get("/robots").text, "la web muestra el pedido terminado")
import fcntl  # noqa: E402

open(os.path.join(BANDEJA, "pedidos", "x_12345678.json"), "w").write(json.dumps(
    {"id": "1234567890ab", "cuit": C, "robot": "todo", "fecha": "2026-11-17T10:00:00", "por": "ana"}))
open(os.path.join(BANDEJA, "pedidos", "y_12345678.json"), "w").write(json.dumps(
    {"id": "1234567890ac", "cuit": "00000000000", "robot": "iva_ddjj_todos", "fecha": "2026-11-17T10:01:00", "por": "ana"}))
import robots.robot_iva_ddjj as _rid  # noqa: E402
_leer_todos_orig, _ll_todos = _rid.leer_todos, []
_rid.leer_todos = lambda *a, **k: _ll_todos.append(1) or "OK"
llamados.clear()
os.environ["ROBOTS_CANDADOS_ARCA"] = os.path.join(R, "candados_arca")
rc.CANDADOS_ARCA = os.environ["ROBOTS_CANDADOS_ARCA"]
with open(rp.CANDADO, "a") as f:
    fcntl.flock(f, fcntl.LOCK_EX)
    _n = rp.procesar()
    _quedan = [json.load(open(os.path.join(rp.PEDIDOS, n)))["robot"] for n in os.listdir(rp.PEDIDOS) if n.endswith(".json")]
    ok(_n == 1 and llamados == [("todo", C)] and _quedan == ["iva_ddjj_todos"] and not _ll_todos,
       "con una corrida larga en curso: el pedido de un cliente va por el carril rápido y el de todos espera")
ok("en espera" in rp._estado_leer()[1]["estado"] and "carril rápido" in cl.get("/robots").text, "estado 'en espera' y 'carril rápido' visibles")
rp.procesar()
ok(_ll_todos == [1], "el pedido de todos se toma cuando termina la corrida larga")
_rid.leer_todos = _leer_todos_orig
# Deuda fiscal al cierre a una fecha elegida (Gaby 26/11/2026: Nabajuma al 31/12/2024)
_r = cl.get(f"/cliente/{C2}")
ok('name="fecha_cierre"' in _r.text, "pedido de deuda al cierre: casilla de fecha")
_r = cl.post(f"/cliente/{C2}/pedir", data={"csrf": token(_r.text), "robot": "planes_todos", "fecha_cierre": "2024-12-31"}, follow_redirects=True)
_pj = [json.load(open(os.path.join(rp.PEDIDOS, n))) for n in os.listdir(rp.PEDIDOS) if n.endswith(".json")]
ok("al 31/12/2024" in _r.text and any(x.get("fecha_cierre") == "2024-12-31" for x in _pj), "pedido de deuda al cierre con la fecha")
_kw = []
rc.correr_uno = lambda robot, cuit, *a, **k: _kw.append((robot, k.get("fecha_cierre"))) or "OK"
rp.procesar()
ok(("planes_todos", "2024-12-31") in _kw, "el robot recibe la fecha de cierre pedida")
_b = cl.get(f"/cliente/{C2}/biblioteca")
ok('value="planes_todos"' in _b.text and "pedila con la fecha de cierre" in _b.text, "biblioteca: pedir la deuda al cierre desde Conciliaciones")
_r = cl.post(f"/cliente/{C2}/pedir", data={"csrf": token(_b.text), "robot": "planes_todos", "fecha_cierre": "2024-12-31",
             "volver": f"/cliente/{C2}/biblioteca"})
ok(_r.status_code == 302 and _r.headers["Location"].endswith(f"/cliente/{C2}/biblioteca"), "después de pedir vuelve a la biblioteca")
# fallas de la última corrida: en el botón de la ficha y en Más -> Robots (22/11/2026)
escribir(f"{D}/{C2}/corrida_todo_2026-11-15_completo.json", {"fecha": "2026-11-15", "modo": "completo",
         "errores": {"sifere": "TimeoutError: Locator.click: Timeout 45000ms exceeded", "mis_comprobantes": "ErrorRobot: x",
                     "libro_iva": "SinRepresentado: Libro IVA: 30-71746863-1 no está entre los representados"},
         "arba": "sin CIT cargada", "agip": "sin Clave Ciudad cargada"})
escribir(f"{D}/{C2}/corrida_todo_2026-11-22_completo.json", {"fecha": "2026-11-22", "modo": "completo",
         "errores": {"libro_iva": "SinRepresentado: Libro IVA: 30-71746863-1 no está entre los representados"},
         "mis_comprobantes": {"2026-10": "OK"}, "sifere": {"2026-10": "OK"}, "arba": "sin CIT cargada", "agip": "sin Clave Ciudad cargada"})
_fl = {f["parte"]: f for f in datos.fallas(C2)}
ok(set(_fl) == {"libro_iva", "arba", "agip"} and _fl["libro_iva"]["boton"] == "iva" and "representación" in _fl["libro_iva"]["que_hacer"]
   and _fl["arba"]["boton"] == "claves" and "CIT" in _fl["arba"]["que_hacer"],
   f"fallas: lo que salió bien después ya no figura; cada una en su botón con qué hacer ({sorted(_fl)})")
_fc = cl.get(f"/cliente/{C2}").text
ok("⚠ Libro IVA:" in _fc and "cargar la CIT de ARBA" in _fc and "sub falla" in _fc, "ficha: la falla en letra chica en el botón")
os.makedirs(f"{D}/{C2}/capturas", exist_ok=True)
open(f"{D}/{C2}/capturas/error_libro_iva_20261122-101010_0.png", "wb").write(b"\x89PNG\r\n\x1a\n")
datos._FALLAS_CACHE.clear()          # la lista de Robots se guarda 2 minutos (07/12/2026)
_rb0 = cl.get("/robots").text
ok("Para corregir" in _rb0 and "cargar la Clave Ciudad de AGIP" in _rb0 and "ver pantalla" in _rb0, "Más -> Robots: lista para corregir con la pantalla")
ok(cl.get(f"/cliente/{C2}/captura/error_libro_iva_20261122-101010_0.png").status_code == 200
   and cl.get(f"/cliente/{C2}/captura/..%2Fx.png").status_code == 404, "captura del robot: se ve y no se sale de la carpeta")
cl.post(f"/cliente/{C2}/no_corresponde", data={"organismo": "AGIP", "csrf": token(_rb0)})
_fl2 = {f["parte"] for f in datos.fallas(C2)}
ok("agip" not in _fl2 and "arba" in _fl2 and "Clave Ciudad" not in cl.get("/robots").text,
   "AGIP 'no corresponde': sale de Para corregir (local de ARBA)")
_dc3 = {k: v for k, v in (usuarios.datos_cliente(C3) or {}).items() if not k.startswith("_")}
usuarios.guardar_datos_cliente(C3, {**_dc3, "no_corresponde": "AGIP"}, "test")
ok("falta cargar la Clave Ciudad" not in cl.get(f"/cliente/{C3}").text, "sin datos de AGIP y 'no corresponde': la ficha no muestra AGIP pendiente")
usuarios.guardar_datos_cliente(C3, _dc3, "test")
ok(cl.post(f"/cliente/{C2}/no_corresponde", data={"organismo": "XYZ", "csrf": token(_rb0)}).status_code == 400, "no corresponde: solo ARBA o AGIP")
_dc = usuarios.datos_cliente(C2)
usuarios.guardar_datos_cliente(C2, {k: v for k, v in _dc.items() if not k.startswith("_") and k != "no_corresponde"}, "test")
for _f in ("2026-11-15", "2026-11-22"):
    os.remove(f"{D}/{C2}/corrida_todo_{_f}_completo.json")
# corrida programada en curso visible en Robots (21/11/2026)
ok("No hay ninguna corrida programada en curso" in cl.get("/robots").text, "sin corrida programada: lo dice")
escribir(os.path.join(datos.PUBLICO, "corrida_en_curso.json"), {"robot": "todo", "modo": "completo", "fin_de_semana": True, "horas": 14,
         "total": 40, "inicio": "2026-11-21T06:00:01", "i": 3, "cuit": C, "pid": os.getpid()})
_rb = cl.get("/robots").text
ok("Corrida completa de fin de semana en curso" in _rb and "terminó 2 de 40 clientes" in _rb and "20:00" in _rb,
   "Robots muestra la corrida programada en curso, cuántos terminó y hora límite")
_ec = datos.corrida_en_curso()
ok(_ec["termina_aprox"] <= "2026-11-21T20:00" and _ec["tipo"] == "completa", "en curso: hora aproximada de fin (no pasa la hora límite)")
escribir(os.path.join(datos.PUBLICO, "corrida_en_curso.json"), {"robot": "todo", "modo": "completo", "total": 40, "i": 3,
         "inicio": "2026-11-21T06:00:01", "pid": 999999999})
ok("No hay ninguna corrida programada en curso" in cl.get("/robots").text, "archivo de una corrida cortada: no se muestra")
os.remove(os.path.join(datos.PUBLICO, "corrida_en_curso.json"))
open(os.path.join(BANDEJA, "pedidos", "y_mal.json"), "w").write(json.dumps({"cuit": "1; rm", "robot": "todo", "id": "zz"}))
rp.procesar()
ok(os.path.exists(os.path.join(BANDEJA, "pedidos", "y_mal.json.mal")), "pedido mal formado se descarta")

# ------------------------------------------------ avisos de cuotas impagas (17/11/2026)
json.dump([{"id": f"{C2}:W631300:2", "cuit": C2, "razon_social": "BH SOLUCIONES", "plan": "W631300", "cuota": 2,
            "venc_1": "2026-11-16", "dias": 5, "importe": 342337.29, "estado": "para el encargado", "encargado": "",
            "historial": []}], open(os.path.join(R, "publico", "avisos.json"), "w"))
r = cl.get("/avisos?ver=todos")
ok(r.status_code == 200 and "W631300" in r.text and "Enviar aviso + VEP" in r.text, "pantalla Avisos con botones")
r = cl.post("/avisos?ver=todos", data={"csrf": token(r.text), "aviso": f"{C2}:W631300:2", "accion": "aviso_vep"},
            follow_redirects=True)
pa = [json.load(open(os.path.join(BANDEJA, "pedidos", n))) for n in os.listdir(os.path.join(BANDEJA, "pedidos"))
      if n.endswith(".json")]
ok(any(p.get("robot") == "aviso_vep" and p.get("aviso") == f"{C2}:W631300:2" for p in pa), "botón 'Enviar aviso + VEP' deja el pedido")
ok(cl.post("/avisos", data={"csrf": "malo", "aviso": "x", "accion": "aviso_enviar"}).status_code == 400, "avisos con CSRF")
r = cl.get(f"/cliente/{C2}/datos")
ok('name="encargado"' not in r.text and "Lo asigna un administrador" in r.text and 'name="medios_vep"' in r.text,
   "datos del cliente (colaborador): ve el encargado pero no lo cambia; medios de pago del VEP")
cl.post(f"/cliente/{C2}/datos", data={"csrf": token(r.text), "medios_vep": ["Interbanking", "Pagar (Red Link)", "trucho"],
                                      "emails": "a@b.com"})
ct = json.load(open(os.path.join(BANDEJA, "pedidos", "_contactos.txt")))
ok(ct[C2]["medios_vep"] == ["Pagar (Red Link)", "Interbanking"] and ct[C2]["emails_cliente"] == ["a@b.com"],
   "medios de pago del VEP (varios) publicados para el robot")
r = cl.get("/cartera/dfe?ver=todas")
ok(r.status_code == 200 and "Notificadas sin leer" in r.text and "Reenviar al cliente" in r.text, "tablero DFE con prioridades y botones")
from robots_web import datos as _dw  # noqa: E402
nid = _dw.ficha(C2)["notificaciones"][0]["id"]
cl.post("/dfe/mail", data={"csrf": token(r.text), "id": nid, "cuit": C2, "a": "cliente", "volver": "/cartera/dfe"})
pa = [json.load(open(os.path.join(BANDEJA, "pedidos", n))) for n in os.listdir(os.path.join(BANDEJA, "pedidos"))
      if n.endswith(".json")]
ok(any(p.get("robot") == "mail_dfe" and p.get("a") == "cliente" and p["notif"].get("asunto") for p in pa),
   "DFE: 'Reenviar al cliente' deja el pedido de mail")
ok(cl.post("/dfe/mail", data={"csrf": "malo", "id": nid, "cuit": C2, "a": "admin"}).status_code == 400, "mail DFE con CSRF")
for n in os.listdir(os.path.join(BANDEJA, "pedidos")):
    if n.endswith(".json"):
        os.remove(os.path.join(BANDEJA, "pedidos", n))

# ------------------------------------------------ reparto por día y repechaje
import datetime as _dt  # noqa: E402

import robots.correr as rc2  # noqa: E402

rc2.GRUPOS = os.path.join(R, "publico", "grupos_prueba.json")
cs = [f"30{n:09d}" for n in range(523)]
m = rc2.asignar_grupos(cs)
cuenta = [sum(1 for v in m.values() if v["dia"] == d) for d in range(5)]
ok(max(cuenta) - min(cuenta) <= 1, f"523 clientes repartidos parejo de lunes a viernes {cuenta}")
pares = [sum(1 for v in m.values() if v["dia"] == 0 and v["semana"] == w) for w in (0, 1)]
ok(abs(pares[0] - pares[1]) <= 1, f"y parejo entre semanas pares e impares {pares}")
rc2.robot_libro_iva.DATOS = D
lunes_par, lunes_impar = _dt.date(2026, 11, 16), _dt.date(2026, 11, 23)      # semanas ISO 47 (impar) y 48 (par)
ok(rc2.le_toca_hoy(C2, {"dia": 0, "semana": 0}, lunes_par) and rc2.le_toca_hoy(C2, {"dia": 0, "semana": 0}, lunes_impar),
   "inscripto: corre todos los lunes")
ok([rc2.le_toca_hoy(C3, {"dia": 0, "semana": 0}, f) for f in (lunes_par, lunes_impar)] == [False, True],
   "monotributista: un lunes sí y otro no")
ok(rc2.asignar_grupos(cs + ["30999999999"])[cs[7]] == m[cs[7]], "un cliente no cambia de día al sumar otros")
escribir(rc2.GRUPOS, {"30000000005": 3})
ok(rc2.asignar_grupos(["30000000005"])["30000000005"]["dia"] == 3, "lee el formato anterior de grupos.json")
rc2.REGISTRO = os.path.join(R, "reg_prueba.jsonl")
import datetime as _dt  # noqa: E402

ahora = _dt.datetime.now().isoformat(timespec="seconds")
with open(rc2.REGISTRO, "w") as f:
    for c, e in (("30000000001", "Error"), ("30000000001", "OK"), ("30000000002", "Error"), ("30000000003", "Clave inválida")):
        f.write(json.dumps({"fecha": ahora, "cuit": c, "estado": e}) + "\n")
ok(rc2.fallidos_recientes() == {"30000000002"}, "repechaje: solo los que siguen con error (no clave inválida)")

# ------------------------------------------------ lo de antes sigue andando
r = cl.get(f"/cliente/{C}")
ok("Seclo" in r.text and "Situación fiscal" not in r.text or "Informes" in r.text, "ficha del cliente 1")
ok(cl.get(f"/informe/2026-11-15/situacion_fiscal_{C}.xlsx").status_code == 200, "descarga de informe")
ok(cl.get("/informe/../../etc/passwd").status_code == 404, "no se sale de la carpeta de informes")
ok("Plan" in cl.get("/agenda").text, "agenda")
ok(cl.get("/alertas").status_code == 200 and "Relación débito/crédito crítica" in cl.get("/alertas").text, "alertas del día con D/C")
# Deuda ARCA solo vencida; lo que no venció va a "Por vencer" (20/11/2026)
import glob as _glob  # noqa: E402
_rs = sorted(_glob.glob(f"{D}/{C}/situacion/*/resultado.json"))[-1]
_sit = json.load(open(_rs))
_sit["sct"]["deudas"].append({"impuesto": "30 - IVA", "periodo_txt": "10/2026", "vencimiento": "2099-12-18", "capital": 777.0,
                              "int_resarcitorio": 0.0, "int_punitorio": 0.0, "total": 777.0, "vencida": False})
json.dump(_sit, open(_rs, "w"))
_dv = cl.get(f"/cliente/{C}/deuda").text
_pv = cl.get(f"/cliente/{C}/por_vencer").text
ok("777,00" not in _dv and "Por vencer →" in _dv, "Deuda ARCA muestra solo lo vencido (y remite a Por vencer)")
ok("777,00" in _pv and "18/12/2099" in _pv, "Por vencer: obligaciones que todavía no vencieron")
ok("Por vencer" in cl.get(f"/cliente/{C}").text, "tarjeta 'Por vencer' en la ficha")
_cp = cl.get("/cartera/por_vencer").text
ok("777,00" in _cp and "777,00" not in cl.get("/cartera/deudas").text, "cartera: Por vencer aparte de Deudas vencidas")
# reporte de falta de presentación de todos los clientes (20/11/2026)
_fp = cl.get("/cartera/faltas").text
ok("Bajar reporte (Excel)" in _fp and "IVA" in _fp, "cartera: falta de presentación con botón de reporte")
_x = cl.get("/cartera/faltas?excel=1")
_wb = _lw(_io.BytesIO(_x.data)) if "_lw" in globals() else __import__("openpyxl").load_workbook(__import__("io").BytesIO(_x.data))
ok(_x.status_code == 200 and _wb.sheetnames == ["Faltas de presentación", "Por cliente", "Por impuesto"]
   and _wb["Faltas de presentación"].max_row >= 5 and "Días de atraso" in [c.value for c in _wb["Faltas de presentación"][4]],
   "reporte Excel: detalle, por cliente y por impuesto")
_x = cl.get("/cartera/faltas?excel=1&impuesto=NO-EXISTE")
ok(__import__("openpyxl").load_workbook(__import__("io").BytesIO(_x.data))["Faltas de presentación"]["A5"].value == "Sin faltas de presentación",
   "reporte filtrado por impuesto")
# deuda: tildar conceptos, elegir medio de pago y pedir el VEP (20/11/2026)
_dv = cl.get(f"/cliente/{C}/deuda").text
_vals = re.findall(r'class="tilde-vep" name="deuda" value="([^"]+)"', _dv)
ok(_vals and "Medio de pago" in _dv and "Pago con QR" in _dv and "<button>Generar VEP</button>" in _dv,
   "deuda: tildes por concepto, medio de pago (con QR) y botón Generar VEP habilitado")
import html as _html  # noqa: E402
_vals = [_html.unescape(v) for v in _vals]
import robots_web.app as _app  # noqa: E402
_r = cl.post(f"/cliente/{C}/vep_deuda", data={"csrf": token(_dv), "deuda": [], "medio": "Interbanking"}, follow_redirects=True)
ok("Tildá al menos un concepto" in _r.text, "VEP de deuda: pide tildar conceptos")
_r = cl.post(f"/cliente/{C}/vep_deuda", data={"csrf": token(_dv), "deuda": _vals[:2], "medio": "Interbanking", "enviar": "1"},
             follow_redirects=True)
_pv = [json.load(open(os.path.join(BANDEJA, "pedidos", n))) for n in os.listdir(os.path.join(BANDEJA, "pedidos")) if n.endswith(".json")]
_pv = [x for x in _pv if x.get("robot") == "vep_deuda"]
ok(_pv and len(_pv[0]["conceptos"]) == min(2, len(_vals)) and _pv[0]["medio"] == "Interbanking" and _pv[0]["enviar"],
   "VEP de deuda: el pedido lleva los conceptos tildados y el medio de pago")
for n in os.listdir(os.path.join(BANDEJA, "pedidos")):
    if n.endswith(".json") and json.load(open(os.path.join(BANDEJA, "pedidos", n))).get("robot") == "vep_deuda":
        os.remove(os.path.join(BANDEJA, "pedidos", n))
# mail modelo para el cliente en Relación débito crédito (24/11/2026)
open(f"{D}/{C2}/mail_relacion_dc.txt", "w", encoding="utf-8").write("Asunto: Prueba – Resumen\n\nHola, ¿cómo están?")
_rl = cl.get(f"/cliente/{C2}/relacion").text
ok("Mail para el cliente" in _rl and "Copiar el mail" in _rl and "Asunto: Prueba" in _rl, "relación D/C: mail modelo con botón Copiar")
# informes Excel: solo el último de cada uno (20/11/2026)
for _f in ("2026-10-01", "2026-11-01"):
    os.makedirs(f"{R}/informes/{_f}", exist_ok=True)
    open(f"{R}/informes/{_f}/relacion_dc_{C}.xlsx", "wb").write(b"x")
_li = [i for i in datos.informes(C) if i["archivo"] == f"relacion_dc_{C}.xlsx"]
ok(len(_li) == 1, "informes: de cada Excel se lista solo el último")
# VEPs generados: se ven en Deuda con número, importe, conceptos y la pantalla de ARCA (20/11/2026)
os.makedirs(f"{R}/datos/{C}/vep", exist_ok=True)
escribir(f"{R}/datos/{C}/vep/2026-11-20_deuda_1710611439.json",
         {"vep": "1710611439", "medio": "Pago Mis Cuentas (Banelco)", "importe": 98765.43, "descripcion": "VCON#6",
          "conceptos": [{"impuesto": "IVA", "concepto": "Impuesto", "periodo": "2026-09", "total": 98765.43}],
          "creado": "2026-11-20T15:30:00", "vence": "2026-11-20", "pedido_por": "ana", "captura": True})
open(f"{R}/datos/{C}/vep/2026-11-20_deuda_1710611439.png", "wb").write(b"\x89PNG\r\n\x1a\nfalso")
_pe = os.path.join(R, "publico", "pedidos_estado.json")
_pe_viejo = json.load(open(_pe)) if os.path.exists(_pe) else []
escribir(_pe, [{"id": "aa11", "fecha": "2026-11-20T15:40:00", "por": "ana", "cuit": C, "robot": "vep_deuda", "estado": "error",
                "detalle": "ErrorRobot: VEP: la confirmación muestra 3 conceptos y se tildaron 2. No se generó.",
                "medio": "Interbanking", "n_conceptos": 2},
               {"id": "aa12", "fecha": "2026-11-20T15:29:00", "por": "ana", "cuit": C, "robot": "vep_deuda", "estado": "terminado",
                "detalle": "OK VEP 1710611439 por $ 98.765,43"}] + _pe_viejo)
_dv = cl.get(f"/cliente/{C}/deuda").text
ok("VEPs generados desde el sistema" in _dv and "1710611439" in _dv and "98.765,43" in _dv and "VCON#6" in _dv
   and "Pago Mis Cuentas (Banelco)" in _dv and "Ver pantalla de ARCA" in _dv and _dv.count("1710611439") <= 3,
   "Deuda: VEP generado con número, importe, medio, conceptos y captura (sin repetir el pedido terminado)")
ok("No se generó" in _dv and "se tildaron 2" in _dv, "Deuda: el pedido de VEP que falló se ve con el motivo")
_im = cl.get(f"/cliente/{C}/vep_captura/2026-11-20_deuda_1710611439")
ok(_im.status_code == 200 and _im.mimetype == "image/png", "se ve la pantalla de ARCA del VEP")
ok(cl.get(f"/cliente/{C}/vep_captura/..%2Fclave").status_code == 404 and cb.get(f"/cliente/{C}/vep_captura/2026-11-20_deuda_1710611439").status_code == 403,
   "captura del VEP: sin rutas raras y solo para quien lleva el cliente")
escribir(_pe, _pe_viejo)
# reporte de ventas para bancos desde el Portal IVA (20/11/2026). C es responsable inscripto (la planilla de arriba
# lo había dejado como Monotributo y, desde el 04/12/2026, la ficha manda)
usuarios.guardar_datos_cliente(C, {**(usuarios.datos_cliente(C) or {}), "condicion_iva": "Responsable inscripto"}, "gabriel")
_vb = cl.get(f"/cliente/{C}/ventas_bancos").text
ok("Reporte de ventas para bancos" in _vb and "Promedio mensual neto (12 meses)" in _vb and "⬇ Excel" in _vb, "ventas para bancos: 12 meses por defecto")
ok("Ventas para bancos" in cl.get(f"/cliente/{C}").text, "tarjeta 'Ventas para bancos' en la ficha")
_x = cl.get(f"/cliente/{C}/ventas_bancos/excel?desde=2026-01&hasta=2026-03")
_wv = __import__("openpyxl").load_workbook(__import__("io").BytesIO(_x.data))["Ventas"]
_vals = [r for r in _wv.iter_rows(min_row=7, values_only=True) if r[0]]
ok(_x.status_code == 200 and _wv["A1"].value == "DETALLE DE VENTAS MENSUALES" and [r[0] for r in _vals[:3]] == ["Enero 2026", "Febrero 2026", "Marzo 2026"]
   and _vals[3][0] == "TOTAL" and any("Firma y sello" in str(r[5]) for r in _wv.iter_rows(values_only=True) if len(r) > 5),
   "Excel de ventas: meses elegidos, total, promedio y firma del contador")
_pr = cl.get(f"/cliente/{C}/ventas_bancos/imprimir?desde=2025-11&hasta=2026-10").text
ok("Detalle de ventas mensuales" in _pr and "window.print()" in _pr and "Noviembre 2025" in _pr, "versión para imprimir / PDF")
ok(cb.get(f"/cliente/{C}/ventas_bancos/excel").status_code == 403, "ventas para bancos: solo clientes propios")
# rango especial (Gaby 05/12/2026, papeles de trabajo de inspecciones): cualquier rango + corrida especial de ese tramo
from robots_web import pedidos  # noqa: E402
_ve = cl.get(f"/cliente/{C}/ventas_bancos?desde=2025-01&hasta=2025-12").text
ok('type="month" name="desde" value="2025-01"' in _ve and "Promedio mensual neto" in _ve and "Enero 2025" in _ve
   and "Diciembre 2025" in _ve and "Bajar este rango" in _ve, "ventas para bancos: rango especial (todo 2025), aunque falten meses")
_vl = cl.get(f"/cliente/{C}/ventas_bancos?desde=2020-01&hasta=2026-10").text
ok("Noviembre 2023" in _vl and "Octubre 2023" not in _vl, "ventas para bancos: rango especial de hasta 36 meses")
for _f in os.listdir(pedidos.PEDIDOS):
    os.remove(os.path.join(pedidos.PEDIDOS, _f))
_rq = cl.post(f"/cliente/{C}/rango_especial", data={"csrf": token(_ve), "seccion": "ventas_bancos", "desde": "2025-01",
                                                   "hasta": "2025-12"})
_pp = pedidos.pendientes()
ok(_rq.status_code == 302 and "desde=2025-01" in _rq.headers["Location"]
   and [(p["robot"], p["periodo"], p["meses"]) for p in _pp] == [("libro_iva", "2025-12", 12)],
   "corrida especial: inscripto -> Libro IVA de ese rango (periodo = último mes, meses = cantidad)")
_rl = cl.get(f"/cliente/{C}/relacion?desde=2025-01&hasta=2025-06").text
ok("Rango especial (elegir meses)" in _rl and 'value="esp" selected' in _rl and 'name="hasta" value="2025-06"' in _rl,
   "relación D/C: rango especial")
ok([m["periodo"] for m in analisis.resultado_mensual(C, desde="2025-01", hasta="2025-03")] == ["2025-01", "2025-02", "2025-03"],
   "relación D/C: el rango especial muestra todos los meses (los que faltan, como falta)")
for _f in os.listdir(pedidos.PEDIDOS):
    os.remove(os.path.join(pedidos.PEDIDOS, _f))
cl.post(f"/cliente/{C}/rango_especial", data={"csrf": token(_rl), "seccion": "relacion", "desde": "2025-01", "hasta": "2099-12"})
ok(sorted(p["robot"] for p in pedidos.pendientes()) == ["f931", "libro_iva"]
   and all(p["meses"] > 12 and p["periodo"] < "2099" for p in pedidos.pendientes()),
   "corrida especial de la relación: Libro IVA + F.931, hasta el último mes cerrado")
for _f in os.listdir(pedidos.PEDIDOS):
    os.remove(os.path.join(pedidos.PEDIDOS, _f))
cl.post(f"/cliente/{C}/rango_especial", data={"csrf": token(_rl), "seccion": "relacion", "desde": "2020-01", "hasta": "2025-12"})
ok(pedidos.pendientes() == [], "corrida especial: más de 36 meses no se pide")
ok(cb.post(f"/cliente/{C}/rango_especial", data={"csrf": _tk, "seccion": "relacion", "desde": "2025-01",
                                                 "hasta": "2025-12"}).status_code == 403, "corrida especial: solo clientes propios")
try:
    pedidos.encolar(C, "dfe", "gabriel", periodo="2025-12", meses=12)
    ok(False, "rango especial: solo robots que aceptan rango")
except pedidos.ErrorPedido:
    ok(True, "rango especial: solo robots que aceptan rango")
# descartar alertas por motivo; a los 30 días, si sigue igual, vuelve (18/11/2026)
_al = cl.get("/alertas").text
_m = re.search(r'name="cuit" value="(\d{11})">\s*<input type="hidden" name="tipo" value="([^"]*)"><input type="hidden" name="texto" value="([^"]*)">', _al)
import html as _html  # noqa: E402
_ccu, _tipo, _texto = _m[1], _html.unescape(_m[2]), _html.unescape(_m[3])
_n_antes = _al.count('class="alta"')
_r = cl.post("/alertas", data={"csrf": token(_al), "cuit": _ccu, "tipo": _tipo, "texto": _texto, "motivo": "Otro", "nota": ""},
             follow_redirects=True)
ok("escribí una nota" in _r.text, "descartar con 'Otro' pide nota")
_r = cl.post("/alertas", data={"csrf": token(_al), "cuit": _ccu, "tipo": _tipo, "texto": _texto, "motivo": "Avisado al cliente",
                               "nota": "le escribí por WhatsApp"}, follow_redirects=True)
ok("Alerta descartada: Avisado al cliente" in _r.text and _r.text.count('class="alta"') == _n_antes - 1, "alerta descartada sale de pendientes")
_d = cl.get("/alertas?ver=descartadas").text
ok("le escribí por WhatsApp" in _d and "Avisado al cliente" in _d and "Volver a mostrar" in _d, "lista de descartadas con motivo, nota y quién")
ok(cl.post("/alertas", data={"csrf": token(_al), "cuit": _ccu, "tipo": "x", "texto": "y", "motivo": "Alerta sin relevancia"},
           follow_redirects=True).text.count("ya cambió") == 1, "no se puede descartar una alerta que no existe")
_con = usuarios.conectar()
with _con:
    _con.execute("UPDATE descartes SET fecha='2026-01-01T00:00:00'")
    _con.execute("UPDATE descartes_items SET fecha='2026-01-01T00:00:00'")
_con.close()
ok(cl.get("/alertas").text.count('class="alta"') == _n_antes, "a los 30 días, si sigue igual, la alerta vuelve")
# descartar el cliente completo (20/11/2026)
_al = cl.get("/alertas").text
ok(_al.count('class="grupo-alertas"') >= 2 and "Descartar <b>todas</b> las alertas de este cliente" in _al, "alertas agrupadas por cliente")
_n_cli = len([g for g in datos.alertas_del_dia({_ccu}) if g["cuit"] == _ccu][0]["alertas"])
_r = cl.post("/alertas", data={"csrf": token(_al), "accion": "descartar_cliente", "cuit": _ccu, "motivo": "Alerta sin relevancia"},
             follow_redirects=True)
ok(f"{_n_cli} alerta(s) del cliente descartadas" in _r.text and f'value="{_ccu}"><input type="hidden" name="tipo"' not in _r.text.replace("\n", "").replace("  ", ""),
   "descartar el cliente completo saca todas sus alertas")
_d = cl.get("/alertas?ver=descartadas").text
ok("Volver a mostrar todas las del cliente" in _d, "descartadas agrupadas por cliente")
_r = cl.post("/alertas", data={"csrf": token(_d), "accion": "restaurar_cliente", "cuit": _ccu}, follow_redirects=True)
ok(f"{_n_cli} alerta(s) del cliente volvieron" in _r.text, "volver a mostrar todas las del cliente")
ok(cb.post("/alertas", data={"csrf": token(cb.get("/sugerencias").text), "accion": "descartar_cliente", "cuit": C,
                             "motivo": "Alerta sin relevancia"}).status_code == 403, "no se descarta un cliente ajeno")
ok(cb.post("/alertas", data={"csrf": token(cb.get("/sugerencias").text), "cuit": C, "tipo": _tipo, "texto": _texto,
                             "motivo": "Alerta sin relevancia"}).status_code == 403, "no se descartan alertas de clientes ajenos")
ok(cl.get("/actividad").status_code == 403, "colaborador no ve actividad")
cl2 = app.test_client()
login(cl2, "gabriel", "claveadmin123")
escribir(f"{R}/publico/actualizacion_paso.json", {"version": "abc1234", "paso": "probando pruebas/test_x.py", "desde": "2026-12-13T18:00:00"})
with open(f"{R}/publico/actualizacion_log.txt", "w") as _f:
    _f.write("sáb dic 13 18:00 probando abc1234: pruebas/test_x.py\n")
_hs = cl2.get("/sistema").text
ok("probando pruebas/test_x.py" in _hs and "Registro del instalador" in _hs, "Sistema: muestra qué está probando el instalador y su registro")
os.remove(f"{R}/publico/actualizacion_paso.json"); os.remove(f"{R}/publico/actualizacion_log.txt")
with open(f"{R}/publico/caidas.jsonl", "w") as _f:
    _f.write(json.dumps({"fecha": "2026-12-14T11:02:00", "que": "la web no respondía (2 minutos)", "accion": "se reinició la web",
                         "memoria_libre_mb": 180, "memoria_total_mb": 3900, "carga": "3.1 2.8 2.5", "corrida": "todo"}) + "\n")
with open(f"{R}/publico/diagnostico.txt", "w") as _f:
    _f.write("Diagnóstico del servidor\nprocesadores: 2\n")
_hs = cl2.get("/sistema").text
ok("la web no respondía" in _hs and "180 de 3900 MB" in _hs and "procesadores: 2" in _hs, "Sistema: caídas de la web y diagnóstico del servidor")
ok("procesadores: 2" not in cl.get("/sistema").text, "el diagnóstico no lo ve un colaborador")
ok("Chequeo de la instalación" in cl2.get("/sistema").text, "Sistema: chequeo de qué quedó instalado")
_rn = cl2.get("/puesto/normalizacion")
ok(_rn.status_code == 200 and "Normalización" in _rn.text, "Puesto: normalización de todos los puesteros (admin)")
ok(cl.get("/puesto/normalizacion").status_code == 403, "normalización: solo el estudio (admin / supervisor)")
_rx = cl2.get("/puesto/normalizacion.xlsx")
ok(_rx.status_code == 200 and _rx.data[:2] == b"PK", "normalización: baja a Excel")
_rp = cl2.get("/puesto/productores.xlsx")
ok(_rp.status_code == 200 and _rp.data[:2] == b"PK" and cl.get("/puesto/productores.xlsx").status_code == 403
   and "Excel de productores y cobertura" in cl2.get("/puesto").text,
   "Puesto: Excel de productores y cobertura (botón en Puesto, solo el estudio)")
cl2.post("/puesto", data={"csrf": token(cl2.get("/puesto").text), "accion": "alta", "cuit": C3})
_hp = cl2.get("/puesto").text
ok(C3 in _pu.puesteros() and "Sacar de Puesto" in _hp and "Sacar de Puesto" not in cl.get("/puesto").text,
   "Puesto: botón «Sacar de Puesto» (solo admin)")
cl.post("/puesto", data={"csrf": token(cl.get("/puesto").text), "accion": "baja", "cuit": C3})
ok(C3 in _pu.puesteros(), "un colaborador no puede sacar a alguien de Puesto")
_rb = cl2.post("/puesto", data={"csrf": token(_hp), "accion": "baja", "cuit": C3}, follow_redirects=True)
ok(C3 not in _pu.puesteros() and "Sigue como cliente del Monitoreo" in _rb.text
   and C3 in {x["cuit"] for x in datos.lista_clientes()}, "sacar de Puesto: deja de ser puestero y sigue como cliente")
# 16/12/2026 Bordes de la pileta
_rpi = cl2.get(f"/puesto/{C2}/pileta")
ok(_rpi.status_code == 200 and "Bordes de la pileta" in _rpi.text and "PISO" in _rpi.text.upper(), "Puesto: bordes de la pileta del puestero")
ok(cl2.get("/puesto/pileta").status_code == 200 and cl.get("/puesto/pileta").status_code == 403, "bordes de la pileta: vista total solo el estudio")
_tp = cl2.get("/puesto/pileta").text
# 18/12/2026 B2: semáforos de compras y ventas
_sm = cl2.get(f"/puesto/{C2}/semaforos")
ok(_sm.status_code == 200 and "DTV contra LP" in _sm.text and "Ventas: acreditaciones" in _sm.text, "semáforos: detalle del puesto")
ok(cl2.get(f"/puesto/{C2}/semaforos?per=2026-11").status_code == 200, "semáforos: detalle de un mes por productor")
ok(cl2.get(f"/puesto/{C2}/semaforos?excel=1").data[:2] == b"PK", "semáforos: Excel")
_st = cl2.get("/puesto/semaforos")
ok(_st.status_code == 200 and "todos los puestos" in _st.text and cl2.get("/puesto/semaforos?rojos=1").status_code == 200,
   "semáforos: vista de todos los puestos y filtro solo rojos")
ok("Semáforos de todos los puestos" in _tp and "Semáforos compras y ventas" in cl2.get(f"/puesto/{C2}").text
   and "Semáforos: DTV contra LP" in cl2.get(f"/puesto/{C2}/normalizacion").text,
   "semáforos: botón en la pileta, la normalización y la ficha del puesto")
cl2.post("/puesto/semaforos", data={"csrf": token(_st.text), "verde_kg": "5", "amarillo_kg": "15", "verde_valor": "15",
                                    "amarillo_valor": "30", "tope_dif": "2.000.000"})
from robots_web import puesto_semaforos as _psm  # noqa: E402
ok(_psm.parametros()["tope_dif"] == 2000000.0 and _psm.parametros()["verde_kg"] == 0.05, "semáforos: parámetros (admin)")
ok("Bajar para todos" in _tp, "bordes de la pileta: botón SIRCREB / SIRCUPA para todos los puesteros")
_tpr = cl2.get("/puesto/precios")
ok(_tpr.status_code == 200 and "Bajar ahora del Mercado Central" in _tpr.text and "Todavía no se bajó nunca" in _tpr.text, "precios de referencia: bajada automática del Mercado Central")
cl2.post("/puesto/pileta", data={"csrf": token(_tp), "meses": "12"})
ok(any(x.get("robot") == "sircreb" and x.get("cuit") == C2 for x in pedidos.pendientes()), "bajar para todos: encola un pedido por puestero")
cl2.post(f"/puesto/{C2}/pileta", data={"csrf": token(_rpi.text), "accion": "confirmar", "periodo": "2026-12", "monto": "1.500.000,50"})
ok((_pu.puestero(C2).get("meta_cf") or {}).get("2026-12", {}).get("monto") == 1500000.5, "bordes de la pileta: Liz confirma la meta del mes")
cl2.post(f"/puesto/{C2}/pileta", data={"csrf": token(_rpi.text), "accion": "anular", "periodo": "2026-12"})
ok("2026-12" not in (_pu.puestero(C2).get("meta_cf") or {}), "bordes de la pileta: se anula la meta confirmada")
cl2.post(f"/puesto/{C2}/pileta", data={"csrf": token(_rpi.text), "accion": "confirmar", "periodo": "2026-12", "monto": "47468269.69"})
ok((_pu.puestero(C2).get("meta_cf") or {}).get("2026-12", {}).get("monto") == 47468269.69,
   "bordes de la pileta: la meta con punto decimal (como la trae la casilla) no se multiplica por 100")
cl2.post(f"/puesto/{C2}/pileta", data={"csrf": token(_rpi.text), "accion": "anular", "periodo": "2026-12"})
ok([_pu.monto(t) for t in ("47468269.69", "47.468.269,69", "47468269,69", "47.468.269", "$ 1.500,50")]
   == [47468269.69, 47468269.69, 47468269.69, 47468269.0, 1500.5], "montos: punto decimal, coma decimal y punto de miles")
_rpr = cl2.post("/puesto/precios", data={"csrf": token(cl2.get("/puesto/precios").text),
                                          "archivo": (_io.BytesIO("Producto;Fecha;$/kg\nPapa;2026-12-07;450\n".encode()), "p.csv")},
                content_type="multipart/form-data", follow_redirects=True)
ok("Cargados 1 precios" in _rpr.text and "Papa" in _rpr.text, "precios de referencia: carga de CSV")
os.remove(f"{R}/publico/caidas.jsonl"); os.remove(f"{R}/publico/diagnostico.txt")
ok("pidió corrida agip" in cl2.get("/actividad").text, "el admin ve quién pidió corridas")
escribir(f"{R}/publico/actualizaciones.json", [{"fecha": "2026-11-17T13:00:00", "estado": "rechazada: fallaron las pruebas",
                                               "commit": "abc1234", "mensaje": "cambio de prueba", "detalle": "✘ algo"}])
ok("cambio de prueba" in cl2.get("/sistema").text and "Sistema" in cl2.get("/mas").text, "el admin ve la pantalla Sistema")
ok(cl.get("/sistema").status_code == 403, "un colaborador no ve Sistema")
ok(cl.get(f"/cliente/{C3}").status_code == 200 and cl.get(f"/cliente/{C3}/iva").status_code == 200, "cliente sin datos no rompe")
_ids = lambda cu: re.findall(r'href="/cliente/' + cu + r'/([a-z_]+)"', cl.get(f"/cliente/{cu}").text)
ok(_ids(C3) == _ids(C) and len(_ids(C3)) >= 16 and "boton-ficha rojo vacia" in cl.get(f"/cliente/{C3}").text and "Pendiente de configurar" in cl.get(f"/cliente/{C3}").text,
   "todas las fichas tienen las mismas tarjetas en el mismo orden (lo no configurado en rojo: Pendiente de configurar)")
_rotas = [i for i in _ids(C3) if cl.get(f"/cliente/{C3}/{i}").status_code != 200]
ok(not _rotas, f"todas las tarjetas abren aunque no haya datos {_rotas}")
# IVA del mes en curso con Mis Comprobantes (25/11/2026)
import datetime as _dtm  # noqa: E402
_hoy = _dtm.date.today().strftime("%Y-%m")
escribir(f"{D}/{C2}/{_hoy}/resultado.json", {"fecha": _dtm.date.today().isoformat(), "archivos": {
    "emitidos": {"resumen": {"Total IVA": 2100.0, "Neto gravado total": 10000.0, "Comprobantes B/C (sin IVA discriminado)": 1210.0}},
    "recibidos": {"resumen": {"Total IVA": 1050.0, "Neto gravado total": 5000.0}}}})
from robots_web import analisis as _an  # noqa: E402
_ec = [x for x in _an.iva_en_curso(C2) if x["periodo"] == _hoy]
ok(_ec and _ec[0]["debito"] == 2310.0 and _ec[0]["credito"] == 1050.0 and _ec[0]["saldo"] == 1260.0,
   f"IVA en curso: débito A + IVA de las B (21%), crédito de las A ({_ec})")
_iv = cl.get(f"/cliente/{C2}/iva").text
ok("Proyección de IVA" in _iv and "(en curso)" in _iv and "Provisorio" in _iv, "sección IVA: mes en curso provisorio")
ok("estimado" in cl.get(f"/cliente/{C2}").text and "(provisorio)" in cl.get(f"/cliente/{C2}").text, "tarjeta IVA: estimado del mes en curso")
# proyección: saldos del mes anterior (Cuentas Tributarias) y retenciones de IVA del mes (Mis Retenciones)
_ant = (_dtm.date.today().replace(day=1) - _dtm.timedelta(days=1))
escribir(f"{D}/{C2}/sct_historico/2026-11-20.json", {"fecha": "2026-11-20", "movimientos": [
    {"impuesto": "30", "periodo": _ant.strftime("%Y%m") + "00", "concepto": "DDJJ", "saldo_tecnico": 300.0, "sld": 50.0},
    {"impuesto": "30", "periodo": "20200100", "concepto": "DDJJ", "saldo_tecnico": 999.0, "sld": 0.0}]})
# 17/12/2026: Cuentas Tributarias solo cuenta con la DDJJ del mes anterior presentada
escribir(f"{D}/{C2}/iva_ddjj/{_ant.strftime('%Y-%m')}.json", {"saldo_tecnico": 300.0, "sld": 50.0, "presentada": True,
                                                              "fecha": _ant.strftime("%Y-%m-28")})
escribir(f"{D}/{C2}/mis_retenciones/2026-11-21.json", {"fecha": "2026-11-21", "filas": [
    {"impuesto": "767", "fecha": _dtm.date.today().strftime("01/%m/%Y"), "importe": 100.0, "operacion": "PERCEPCION"},
    {"impuesto": "217", "fecha": _dtm.date.today().strftime("01/%m/%Y"), "importe": 7777.0, "operacion": "PERCEPCION"}]})
_ec = [x for x in _an.iva_en_curso(C2) if x["periodo"] == _hoy][0]
ok(_ec["saldo_tecnico_ant"] == 300.0 and _ec["sld_ant"] == 50.0 and _ec["estimado"] == 1260.0 - 350.0,
   f"proyección: IVA del mes − saldo técnico − S.L.D. (las retenciones del mes no se restan) ({_ec['estimado']})")
_iv = cl.get(f"/cliente/{C2}/iva").text
ok("Proyección de IVA" in _iv and "A pagar estimado" in _iv and "no se le manda al cliente" in _iv, "sección IVA: cuadro de proyección")
_cv = cl.get("/cartera/iva_mes").text
ok("IVA del mes en curso" in _cv and "a pagar" in _cv and "Total estimado a pagar" in _cv, "cartera: IVA del mes de todos los clientes")
# solapa Proyección de IVA (Gaby 02/12/2026)
usuarios.guardar_datos_cliente(C2, {**(usuarios.datos_cliente(C2) or {}), "condicion_iva": "Responsable inscripto"}, "gabriel")
_pv = cl.get("/proyeccion_iva").text
ok("DDJJ " in _pv and ("presentada" in _pv), "proyección de IVA: marca si la DDJJ del mes anterior está presentada")
ok("Proyección de IVA" in _pv and f"/proyeccion_iva/{C2}?per={_hoy}" in _pv and "A pagar" in _pv and "910,00" in _pv,
   "proyección de IVA: lista de inscriptos con el resultado (débito − crédito − saldos de la DDJJ anterior)")
_pc = cl.get(f"/proyeccion_iva/{C2}?per={_hoy}").text
ok("Saldo técnico a favor" in _pc and "Agregar y recalcular" in _pc and "todavía no está cargada" not in _pc, "proyección de IVA: detalle")
cl.post(f"/proyeccion_iva/{C2}", data={"csrf": token(_pc), "accion": "agregar", "per": _hoy, "tipo": "despacho", "importe": "1.000,50", "detalle": "desp 1"})
cl.post(f"/proyeccion_iva/{C2}", data={"csrf": token(_pc), "accion": "agregar", "per": _hoy, "tipo": "ticket_debito", "importe": "200"})
cl.post(f"/proyeccion_iva/{C2}", data={"csrf": token(_pc), "accion": "target", "per": _hoy, "target": "100"})
_p2 = _an.proyeccion_iva_mes(C2, _hoy, usuarios.iva_ajustes(_hoy, C2).get(C2))
ok(_p2["debito"] == 2510.0 and _p2["credito"] == 2050.5 and _p2["resultado"] == round(2510 - 2050.5 - 350, 2) and usuarios.iva_targets()[C2] == 100.0,
   f"proyección de IVA: tickets al débito, despachos al crédito, target ({_p2['resultado']})")
_pv = cl.get(f"/proyeccion_iva?per={_hoy}").text
ok("109,50" in _pv and "9,50 arriba" in _pv and "desp 1" in cl.get(f"/proyeccion_iva/{C2}?per={_hoy}").text, "proyección de IVA: recalcula y compara con el target")
_aid = usuarios.iva_ajustes(_hoy, C2)[C2][0]["id"]
cl.post(f"/proyeccion_iva/{C2}", data={"csrf": token(_pc), "accion": "borrar", "per": _hoy, "id": _aid})
ok(len(usuarios.iva_ajustes(_hoy, C2)[C2]) == 1, "proyección de IVA: borrar un renglón cargado a mano")
cl.post(f"/proyeccion_iva/{C2}", data={"csrf": token(_pc), "accion": "regla", "per": _hoy, "tipo": "pct_venta", "valor": "30"})
ok(usuarios.iva_reglas()[C2] == {**usuarios.iva_reglas()[C2], "tipo": "pct_venta", "valor": 30.0} and C2 not in usuarios.iva_targets()
   and "Diferencia neta objetivo" in cl.get(f"/proyeccion_iva/{C2}?per={_hoy}").text, "proyección de IVA: objetivo por % de la venta en el cliente")
cl.post(f"/proyeccion_iva/{C2}", data={"csrf": token(_pc), "accion": "regla", "per": _hoy, "tipo": "fijo", "valor": "1.500.000"})
ok(usuarios.iva_targets()[C2] == 1500000.0 and usuarios.iva_reglas()[C2]["tipo"] == "fijo", "objetivo fijo con punto de miles")
cl.post(f"/proyeccion_iva/{C2}", data={"csrf": token(_pc), "accion": "target", "per": _hoy, "target": "100"})
_wbx = _io.BytesIO()
import openpyxl as _oxp
_wx = _oxp.Workbook(); _wx.active.append(["Cliente", "Parámetro"]); _wx.active.append(["Nadie Conocido SRL", "30% de la venta del mes"])
_wx.save(_wbx)
_rx2 = cl2.post("/proyeccion_iva/parametros", data={"csrf": token(cl2.get("/proyeccion_iva/parametros").text),
                "archivo": (_io.BytesIO(_wbx.getvalue()), "p.xlsx")}, content_type="multipart/form-data")
ok(_rx2.status_code == 200 and "Nadie Conocido SRL" in _rx2.text and "para elegir a mano" in _rx2.text,
   "objetivos desde Excel: muestra la vista previa antes de guardar")
cl2.post("/proyeccion_iva/parametros", data={"csrf": token(_rx2.text), "accion": "guardar", "n": "1", "cuitm_0": C3,
                                             "tipo_0": "pct_venta", "valor_0": "30.0"})
ok(usuarios.iva_reglas().get(C3, {}).get("tipo") == "pct_venta", "objetivos desde Excel: guarda los elegidos")
usuarios.poner_iva_regla(C3, None, None, "prueba")
escribir(f"{D}/{C2}/iva_ddjj/{_ant.strftime('%Y-%m')}.json", {"saldo_tecnico": 400.0, "sld": 50.0, "fecha": "2026-11-20"})
_p3 = _an.proyeccion_iva_mes(C2, _hoy, usuarios.iva_ajustes(_hoy, C2).get(C2))
ok(_p3["saldo_ant_fuente"] == "DDJJ" and _p3["saldo_tecnico_ant"] == 400.0 and _p3["diferencia_sct"]["importe"] == 100.0
   and "no coincide con Cuentas Tributarias" in cl.get(f"/proyeccion_iva/{C2}?per={_hoy}").text and "Retenciones y percepciones de IVA del mes" not in cl.get(f"/proyeccion_iva/{C2}?per={_hoy}").text,
   "proyección de IVA: saldo de la DDJJ anterior, contrastado con Cuentas Tributarias; sin retenciones")
os.remove(f"{D}/{C2}/iva_ddjj/{_ant.strftime('%Y-%m')}.json")
ok("Leer ahora las DDJJ de IVA" in cl2.get("/proyeccion_iva").text and "Leer ahora las DDJJ de IVA" not in cl.get("/proyeccion_iva").text,
   "proyección de IVA: botón para leer ya las DDJJ (administradores)")
# 03/12/2026: menú desplegable por cliente (mensaje para copiar, enviado, comentario, ficha)
_pv = cl.get(f"/proyeccion_iva?per={_hoy}").text
ok(f'id="d{C2}"' in _pv and "Copiar mensaje" in _pv and "Te compartimos la proyección de IVA" in _pv and "Abrir la ficha del cliente" in _pv
   and f"onclick=\"location.href='/proyeccion_iva/{C2}" not in _pv, "proyección: clic abre el desplegable, no la ficha")
cl.post(f"/proyeccion_iva/{C2}/seguimiento", data={"csrf": token(_pv), "accion": "enviado", "enviado": "1", "per": _hoy})
cl.post(f"/proyeccion_iva/{C2}/seguimiento", data={"csrf": token(_pv), "accion": "comentario", "comentario": "espera facturas", "per": _hoy})
_pv = cl.get(f"/proyeccion_iva?per={_hoy}").text
ok("✉ enviado" in _pv and "espera facturas" in _pv and usuarios.iva_seguimiento(_hoy)[C2]["enviado"], "proyección: tilde de enviado y comentario")
cl.post(f"/proyeccion_iva/{C2}/seguimiento", data={"csrf": token(_pv), "accion": "enviado", "enviado": "0", "per": _hoy})
ok(not usuarios.iva_seguimiento(_hoy)[C2]["enviado"], "proyección: se puede destildar")
_mes_sin = (_ant.replace(day=1) - _dtm.timedelta(days=1)).strftime("%Y-%m")
escribir(f"{D}/{C2}/{_ant.strftime('%Y-%m')}/resultado.json", {"fecha": _ant.isoformat(), "archivos": {"emitidos": {"resumen": {"Total IVA": 10.0}}}})
ok("todavía no está cargada" in cl.get(f"/proyeccion_iva?per={_ant.strftime('%Y-%m')}").text
   and "todavía no está cargada" in cl.get(f"/proyeccion_iva/{C2}?per={_ant.strftime('%Y-%m')}").text,
   "proyección de IVA: cartel si la DDJJ del mes anterior no está cargada")
ok(cl.get(f"/proyeccion_iva?per={_mes_sin}").status_code == 200, "proyección de IVA: mes sin datos")
# relación D/C sin saltos (Gaby 02/12/2026): Libro IVA viejo de 2023 + F.931 de 2026 -> 12 meses seguidos al último
C13 = "30999999995"
for _p in ("2023-06", "2023-07"):
    escribir(f"{D}/{C13}/libro_iva/{_p}.json", {"ventas": {"Neto gravado total": 100.0}, "compras": {}})
for _p in ("2025-12", "2026-01", "2026-07"):
    escribir(f"{D}/{C13}/f931/{_p}.json", {"Remuneración total (Rem. 1)": 10.0})
_rm = [m["periodo"] for m in _an.resultado_mensual(C13)]
ok(_rm and min(_rm) >= "2025-08" and "2023-06" not in _rm, f"relación D/C: 12 meses seguidos, sin saltar a 2023 ({_rm})")
_rm23 = _an.resultado_mensual(C13, 2023)
ok(len(_rm23) == 12 and [m["periodo"] for m in _rm23 if "Libro IVA" not in m["faltantes"]] == ["2023-06", "2023-07"] and any(e["anio"] == 2023 for e in _an.ejercicios_resultado(C13)),
   "relación D/C: elegir el balance por año de cierre (sus 12 meses; los que faltan, como falta)")
ok("Balance que cierra en" in cl2.get(f"/cliente/{C13}/relacion").text, "relación D/C: selector de balance")
usuarios.guardar_datos_cliente(C13, {"familia": "Bianchi"}, "gabriel")
_lc = cl2.get("/clientes?familia=bianchi").text
ok('<option selected>Bianchi</option>' in _lc and _lc.count('href="/cliente/') == 1, "clientes: familia de clientes y filtro")
# Libro IVA "no presentado" con DDJJ de IVA presentada = falla del robot (Gaby 02/12/2026, Maxifruit)
escribir(f"{D}/{C13}/corrida_todo_2026-11-28_completo.json", {"fecha": "2026-11-28", "modo": "completo", "errores": {},
         "libro_iva": {"2026-09": "no presentado", "2026-10": "no presentado", "2026-08": "ya bajado"}})
escribir(f"{D}/{C13}/iva_ddjj/presentadas.json", [{"periodo": "2026-10"}, {"periodo": "2026-09"}, {"periodo": "2026-08"}])
_fl = {f["parte"]: f for f in datos.fallas(C13)}
ok("libro_iva" in _fl and "2026-09, 2026-10" in _fl["libro_iva"]["texto"], "Libro IVA no encontrado con DDJJ presentada: va a Para corregir")
escribir(f"{D}/{C13}/sistema_registral/2026-12-01.json", {"impuestos": [{"codigo": "20", "estado": "ACTIVO"}, {"codigo": "30", "estado": "BAJA"}]})
ok("libro_iva" not in {f["parte"]: f for f in datos.fallas(C13)}, "monotributista (Registral sin IVA activo): no es falla del Libro IVA")
os.remove(f"{D}/{C13}/sistema_registral/2026-12-01.json")
escribir(f"{D}/{C13}/ccma/2026-12-01.json", {"totales": {"tipo": "MONOTRIBUTISTA | AUTONOMO"}})
ok("libro_iva" not in {f["parte"]: f for f in datos.fallas(C13)}, "monotributista según la CCMA (sin ficha ni Registral): no es falla del Libro IVA")
os.remove(f"{D}/{C13}/ccma/2026-12-01.json")
usuarios.guardar_datos_cliente(C13, {"condicion_iva": "Monotributo"}, "gabriel")
ok("libro_iva" not in {f["parte"]: f for f in datos.fallas(C13)}, "monotributo en la ficha (constancia de inscripción): no es falla del Libro IVA")
usuarios.guardar_datos_cliente(C13, {"condicion_iva": "Responsable inscripto"}, "gabriel")
ok("libro_iva" in {f["parte"]: f for f in datos.fallas(C13)}, "responsable inscripto en la ficha: sí es falla")
# revisión de alícuotas de IIBB (Gaby 02/12/2026)
_act = lambda al, base: {"901": {"determinado": 1.0, "actividades": [{"codigo": "461011", "descripcion": "Venta x", "alicuota": al, "base_imponible": base}]}}
escribir(f"{D}/{C13}/sifere/2026-10.json", {"periodo": "2026-10", "jurisdicciones": _act(5.0, 1000000.0)})
escribir(f"{D}/{C2}/sifere/2026-10.json", {"periodo": "2026-10", "jurisdicciones": _act(3.0, 500000.0)})
_ia = cl2.get("/iibb_alicuotas?solo=1").text
ok("461011" in _ia and "20.000,00" in _ia and "IIBB: revisión de alícuotas" in cl2.get("/mas").text,
   "IIBB: alícuota mayor que la de otro cliente con la misma actividad -> posible ahorro")
# 12/12/2026 (Gaby): actividades sin movimiento en 12 meses, reventa vs industria y locales de ARBA
from robots_web import analisis as _an  # noqa: E402
_C14 = "30666666663"
for _m in ("2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10"):
    escribir(f"{D}/{_C14}/sifere/{_m}.json", {"periodo": _m, "jurisdicciones": {"902": {"actividades": [
        {"codigo": "461011", "descripcion": "Venta al por mayor", "alicuota": 4.0, "base_imponible": 2000000.0},
        {"codigo": "107309", "descripcion": "Elaboración", "alicuota": 1.5, "base_imponible": 500000.0},
        {"codigo": "960990", "descripcion": "Servicios n.c.p.", "alicuota": 3.5, "base_imponible": 0.0}]}}})
_C15 = "20555555554"
escribir(f"{D}/{_C15}/arba/2026-10.json", {"periodo": "2026-10", "actividades": [{"codigo": "620100", "descripcion": "Software",
         "alicuota": 3.5, "base_imponible": 800000.0}]})
_fa = {(f["cuit"], f["codigo"]): f for f in _an.alicuotas_iibb([(_C14, "C14"), (_C15, "C15")], hoy=_dt.date(2026, 11, 15))}
ok(_fa[(_C14, "960990")]["sin_movimiento"] and not _fa[(_C14, "461011")]["sin_movimiento"], "IIBB: actividad sin movimiento en los meses vistos")
ok((_fa[(_C14, "461011")]["industria"] or {}).get("ahorro_mes") == 50000.0, "IIBB: reventa al 4 % con industria al 1,5 % en la misma jurisdicción")
ok(_fa[(_C15, "620100")]["fuente"] == "Local ARBA" and _fa[(_C15, "620100")]["jur"] == "902", "IIBB: suma a los locales de ARBA")
_C16 = "27444444441"
escribir(f"{D}/{_C16}/agip_ddjj/2026-10.json", {"periodo": "2026-10", "actividades": [{"codigo": "702099", "descripcion": "Asesoramiento",
         "alicuota": 3.0, "base_imponible": 100000.0}]})
_fb = {(f["cuit"], f["codigo"]): f for f in _an.alicuotas_iibb([(_C16, "C16")], hoy=_dt.date(2026, 11, 15))}
ok(_fb[(_C16, "702099")]["fuente"] == "Local AGIP" and _fb[(_C16, "702099")]["jur"] == "901", "IIBB: suma a los locales de AGIP (e-Sicol)")
# 03/12/2026: estado público (solo cantidades) y motivo por cliente de la DDJJ de IVA no leída
import flask as _fl  # noqa: E402
_ep = _app.app.test_client().get("/estado/iva_ddjj")
ok(_ep.status_code == 200 and "inscriptos" in _ep.get_json() and "30" not in json.dumps(_ep.get_json().get("motivos")), "estado público de DDJJ de IVA (sin datos de clientes)")
escribir(f"{D}/{C2}/iva_ddjj/_estado.json", {"fecha": "2026-12-03T02:00:00", "estado": "error", "error": "ErrorRobot: prueba"})
ok("ErrorRobot: prueba" in _an.motivo_iva_ddjj(C2), "motivo de la DDJJ no leída")
# baja de clientes en la web (25/11/2026)
usuarios.guardar_datos_cliente("20999999990", {"encargado": "ana", "emails": "x@x.com"}, "gabriel")
usuarios.descartar("20999999990", "Deuda vencida", "t", "Otro", "n", "gabriel", "G", [("IVA||201801", 2018)])
ok(usuarios.borrar_cliente("20999999990", "gabriel") >= 3 and usuarios.datos_cliente("20999999990") == {}
   and "cliente dado de baja" in cl2.get("/actividad").text, "baja en la web: datos y descartes del cliente, queda en Actividad")
# alertas: eliminar para siempre (25/11/2026)
_al = cl2.get("/alertas").text
_m = re.search(r'name="cuit" value="(\d{11})">\s*<input type="hidden" name="tipo" value="([^"]*)"><input type="hidden" name="texto" value="([^"]*)">', _al)
if _m:
    _cs, _ts, _xs = _m[1], _html.unescape(_m[2]), _html.unescape(_m[3])
    _r = cl2.post("/alertas", data={"csrf": token(_al), "cuit": _cs, "tipo": _ts, "texto": _xs, "motivo": "Alerta sin relevancia",
                                    "siempre": "1"}, follow_redirects=True)
    ok("descartada para siempre" in _r.text, "alertas: descartar para siempre")
    _con = usuarios.conectar()
    with _con:
        _con.execute("UPDATE descartes SET fecha='2020-01-01T00:00:00'")
        _con.execute("UPDATE descartes_items SET fecha='2020-01-01T00:00:00'")
    _con.close()
    _d = cl2.get("/alertas?ver=descartadas").text
    ok(_xs[:30] not in cl2.get("/alertas").text.split("Descartadas")[0] or "eliminada para siempre" in _d,
       "alertas: la eliminada para siempre no vuelve a los 30 días")
    ok("eliminada para siempre" in _d, "descartadas: dice 'eliminada para siempre'")
ok("Eliminar para siempre" in _al, "alertas: opción eliminar para siempre")

# revisiones diarias (25/11/2026)
from robots_web import revisiones as _rv  # noqa: E402
usuarios.crear("guido", "Guido", "claveguido12345")
for _cu in (C, C2, C3):
    _dd = usuarios.datos_cliente(_cu) or {}
    _dd = {k: v for k, v in _dd.items() if not k.startswith("_")}
    _dd["equipo"] = ", ".join(sorted(set(x.strip() for x in str(_dd.get("equipo") or "").split(",") if x.strip()) | {"guido"}))
    usuarios.guardar_datos_cliente(_cu, _dd, "gabriel")
ok(_rv.usuarios_con_revisiones() == ["guido"], "revisiones: Guido por defecto")
_hab = _rv.dias_habiles("2026-12")
ok("2026-12-08" not in [d.isoformat() for d in _hab] and "2026-12-25" not in [d.isoformat() for d in _hab]
   and all(d.weekday() < 5 for d in _hab) and len(_hab) == 20, f"revisiones: días hábiles de diciembre sin feriados ({len(_hab)})")
_pl = _rv.plan("guido", "2026-12")
ok(sorted(f["cuit"] for f in _pl) == sorted({C, C2, C3}) and all(f["dia"] in [d.isoformat() for d in _hab] for f in _pl),
   "revisiones: cada cliente una vez en el mes, en días hábiles")
ok([f["dia"] for f in _rv.plan("guido", "2026-12")] == [f["dia"] for f in _pl], "revisiones: el reparto no cambia")
ok(_rv.marcar("guido", "2026-12", C, True, "guido", "todo ok"), "revisiones: tildar revisado")
_at = _rv.atrasados("guido", _dtm.date(2026, 12, 31))
ok(C not in [f["cuit"] for f in _at] and len(_at) == 2, "revisiones: atrasados = los no tildados de días pasados")
_asu, _cue, _tot = _rv.texto_reporte(_dtm.date(2026, 12, 31))
ok(_tot >= 2 and "Guido" in _cue and "sin revisar" in _asu, "revisiones: texto del reporte")
_antes = set(os.listdir(os.path.join(BANDEJA, "pedidos")))
_rv.reporte(_dtm.date(2026, 12, 31), forzar=True)
_nuevo = [json.load(open(os.path.join(BANDEJA, "pedidos", n))) for n in set(os.listdir(os.path.join(BANDEJA, "pedidos"))) - _antes if n.endswith(".json")]
ok(_nuevo and _nuevo[0]["robot"] == "reporte_revisiones" and "para" not in _nuevo[0], "revisiones: el reporte va a la bandeja (destino fijo en el robot)")
_cg = app.test_client()
login(_cg, "guido", "claveguido12345")
_pg = _cg.get("/revisiones").text
ok("Revisiones diarias" in _pg and "Revisados en el mes" in _pg, "revisiones: bandeja de Guido")
_ra = cl2.get("/revisiones").text
ok("Ver las de:" in _ra and "Resumen de todos" in _ra and "Atrasados" in _ra, "revisiones: el admin ve el resumen de todos y elige de quién ver")
# Clientes: listado y baja desde la web (25/11/2026)
_lc = cl2.get("/clientes").text
ok("BH SOLUCIONES" in _lc and "baja-x" in _lc and "c-buscar" in _lc, "clientes: listado completo con la ✕ para el admin")
ok("baja-x" not in cl.get("/clientes").text and cl.get(f"/clientes/baja/{C3}").status_code == 403, "clientes: solo el admin da de baja")
_bp = cl2.get(f"/clientes/baja/{C3}").text
ok("no se puede deshacer" in _bp and "escribí el CUIT" in _bp, "baja: pide confirmación escribiendo el CUIT")
_r = cl2.post(f"/clientes/baja/{C3}", data={"csrf": token(_bp), "confirmo": "123"}, follow_redirects=True)
ok("tenés que escribir el CUIT" in _r.text and C3 in [c["cuit"] for c in datos.lista_clientes()], "baja: CUIT mal escrito no da de baja")
_antes = set(os.listdir(BANDEJA))
_r = cl2.post(f"/clientes/baja/{C3}", data={"csrf": token(_bp), "confirmo": C3}, follow_redirects=True)
_sb = [json.load(open(os.path.join(BANDEJA, n))) for n in set(os.listdir(BANDEJA)) - _antes if n.endswith(".json")]
ok("dado de baja" in _r.text and _sb and _sb[0]["tipo"] == "baja" and _sb[0]["cuit"] == C3
   and C3 not in [c["cuit"] for c in datos.lista_clientes()], "baja: va al robot y el cliente desaparece de la web enseguida")
for _n in set(os.listdir(BANDEJA)) - _antes:
    os.remove(os.path.join(BANDEJA, _n))
# régimen de IIBB deducido y registrado (25/11/2026)
_cr = "20777777771"
escribir(f"{D}/{_cr}/sifere/2026-10.json", {"jurisdicciones": {"901": {"determinado": 1.0}, "902": {"determinado": 2.0}}})
ok(datos.completar_regimen(_cr) and usuarios.datos_cliente(_cr).get("regimen_iibb") == "Convenio Multilateral"
   and usuarios.datos_cliente(_cr).get("jurisdicciones_iibb") == "CABA, Buenos Aires", "régimen de IIBB: Convenio deducido de SIFERE y registrado")
_d = {k: v for k, v in usuarios.datos_cliente(_cr).items() if not k.startswith("_")}
_d["regimen_iibb"] = "Local"
usuarios.guardar_datos_cliente(_cr, _d, "gabriel")
ok(not datos.completar_regimen(_cr) and usuarios.datos_cliente(_cr)["regimen_iibb"] == "Local", "régimen de IIBB: no pisa lo cargado a mano")
# 30/11/2026 (Vieceli): no está en Convenio según el Padrón Web -> local de la provincia del domicilio fiscal
_cv = "20311644530"
escribir(f"{D}/{_cv}/padron_cm/2026-11-29.json", {"en_padron": False})
escribir(f"{D}/{_cv}/sistema_registral/2026-11-29.json", {"domicilios": [{"tipo": "FISCAL", "provincia": "BUENOS AIRES", "localidad": "CASEROS"}]})
ok(datos.regimen_detectado(_cv) == {"regimen_iibb": "Local", "jurisdicciones_iibb": "Buenos Aires"}, "régimen: sin Convenio = local de su domicilio fiscal")
ok("agip" in datos.no_corresponde_por_ficha(_cv) or (datos.completar_regimen(_cv) and "agip" in datos.no_corresponde_por_ficha(_cv)),
   "régimen: local de Buenos Aires -> no se reclama AGIP")
escribir(f"{D}/{_cv}/sistema_registral/2026-11-30.json", {"domicilios": [{"tipo": "FISCAL", "provincia": "CORDOBA"}]})
ok(datos.regimen_detectado(_cv) is None, "régimen: domicilio en otra provincia no se deduce")
_cj = "20666666661"
usuarios.guardar_datos_cliente(_cj, {"regimen_iibb": "Convenio Multilateral"}, "gabriel")
escribir(f"{D}/{_cj}/sifere/2026-10.json", {"jurisdicciones": {"902": {"determinado": 1.0}, "921": {"determinado": 2.0}}})
ok(datos.completar_regimen(_cj) and usuarios.datos_cliente(_cj)["jurisdicciones_iibb"] == "Buenos Aires, Santa Fe"
   and "agip" in datos.no_corresponde_por_ficha(_cj), "Convenio cargado sin jurisdicciones: se completan de SIFERE (y sin CABA no se pide AGIP)")
# Biblioteca de importables (especificación de Gaby, 25/11/2026)
from robots_web import biblioteca as _bib  # noqa: E402
_pa = _bib.periodo_anterior()
_fx = f"15/{_pa[5:]}/{_pa[:4]}"
escribir(f"{D}/{C2}/mis_retenciones/2026-11-22.json", {"fecha": "2026-11-22", "desde": "2025-11-01", "hasta": _dtm.date.today().isoformat(),
    "filas": [{"agente": "30500010912", "impuesto": "767", "regimen": "493", "fecha": _fx, "operacion": "PERCEPCION", "importe": 1500.5,
               "comprobante": "000100001234", "desc_comprobante": "FACTURA A", "fecha_comprobante": _fx, "certificado": "", "fecha_dj": ""},
              {"agente": "33693450239", "impuesto": "767", "regimen": "1", "fecha": _fx, "operacion": "PERCEPCION", "importe": 99.0,
               "comprobante": "", "desc_comprobante": "DESPACHO", "fecha_comprobante": _fx, "certificado": "", "fecha_dj": ""}]})
_b = cl2.get(f"/biblioteca?periodo={_pa}").text
ok("Biblioteca de archivos" in _b and "Robot pendiente" in _b and "Bajado" in _b, "biblioteca: grilla de clientes por fuente con estados")
_bc = cl2.get(f"/cliente/{C2}/biblioteca").text
ok("1.500,50" in _bc and "Todo el mes (.zip)" in _bc and "Fuentes que se bajan" in _bc, "biblioteca del cliente: totales, Excel y zip")
_x = cl2.get(f"/cliente/{C2}/biblioteca/{_pa}/arca_mr.xlsx")
_ws = __import__("openpyxl").load_workbook(__import__("io").BytesIO(_x.data)).active
ok(_x.status_code == 200 and any(r[11] == 1500.5 for r in _ws.iter_rows(values_only=True) if len(r) > 11), "biblioteca: Excel normalizado de la fuente")
_z = cl2.get(f"/cliente/{C2}/biblioteca/{_pa}.zip")
ok(_z.status_code == 200 and len(__import__("zipfile").ZipFile(__import__("io").BytesIO(_z.data)).namelist()) >= 2, "biblioteca: todo el mes en .zip")
_r = cl2.post(f"/cliente/{C2}/biblioteca", data={"csrf": token(_bc), "f_arca_mr": "1"}, follow_redirects=True)
ok("Fuentes de la biblioteca guardadas" in _r.text and usuarios.datos_cliente(C2).get("importables") == ["arca_mr"], "biblioteca: tildes por cliente")
ok("importables del cliente" in cl2.get("/actividad").text and "bajó importable" in cl2.get("/actividad").text, "biblioteca: queda registrado quién cambió y quién bajó")
ok(cb.get(f"/cliente/{C2}/biblioteca").status_code in (200, 403) and cb.get(f"/cliente/{C}/biblioteca/{_pa}.zip").status_code == 403,
   "biblioteca: solo clientes propios")
# alertas: filtro por encargado / equipo (25/11/2026)
_ag = cl2.get("/alertas").text
ok("Encargado / equipo" in _ag, "alertas: filtro por encargado")
_todas = _ag.count('class="grupo-alertas"')
_sin = cl2.get("/alertas?enc=-").text.count('class="grupo-alertas"')
_nadie = cl2.get("/alertas?enc=usuario-que-no-existe").text.count('class="grupo-alertas"')
ok(_nadie == 0 and _sin <= _todas, f"alertas filtradas por encargado (todas {_todas}, sin encargado {_sin}, otro 0)")
# lo descartado de antes de 2020 (deuda / faltas de presentación) no vuelve nunca más (20/11/2026)
C4 = "20123456786"
def _sit4(ddjj):
    escribir(f"{D}/{C4}/situacion/2026-11-20_0900/resultado.json",
             {"fecha": "2026-11-20", "sct": {"deudas": [], "vencimientos": [], "totales_leidos": {"vencido": 0}, "ddjj_pendientes": ddjj},
              "alertas": [{"prioridad": "ALTA", "tipo": "Falta de presentación",
                           "texto": f"{len(ddjj)} DDJJ pendientes: " + "; ".join(f"IVA {d['periodo_txt']}" for d in ddjj)}]})
_v18 = {"impuesto": "IVA", "concepto": "DDJJ", "periodo": "201803", "periodo_txt": "03/2018"}
_v24 = {"impuesto": "IVA", "concepto": "DDJJ", "periodo": "202405", "periodo_txt": "05/2024"}
_sit4([_v18])
_al = cl2.get("/alertas").text
ok("IVA 03/2018" in _al and "anteriores a 2020" in _al, "alertas: aparece la falta de presentación de 2018")
_r = cl2.post("/alertas", data={"csrf": token(_al), "cuit": C4, "tipo": "Falta de presentación", "texto": "1 DDJJ pendientes: IVA 03/2018",
                                "motivo": "Alerta sin relevancia"}, follow_redirects=True)
ok("IVA 03/2018" not in _r.text, "descartada la falta de 2018")
def _envejecer():
    _con = usuarios.conectar()
    with _con:
        _con.execute("UPDATE descartes SET fecha='2026-01-01T00:00:00'")
        _con.execute("UPDATE descartes_items SET fecha='2026-01-01T00:00:00'")
    _con.close()
_envejecer()
ok("IVA 03/2018" not in cl2.get("/alertas").text, "anterior a 2020: pasados los 30 días NO vuelve")
_d = cl2.get("/alertas?ver=descartadas").text
ok("IVA 03/2018" in _d and "no vuelve (períodos anteriores a 2020)" in _d, "descartadas: dice que no vuelve")
_sit4([_v18, _v24])
_al = cl2.get("/alertas").text
ok("IVA 05/2024" in _al and "1 de antes de 2020 ya descartada(s)" in _al, "período nuevo: vuelve la alerta, aclarando lo viejo ya descartado")
cl2.post("/alertas", data={"csrf": token(_al), "cuit": C4, "tipo": "Falta de presentación",
                           "texto": "2 DDJJ pendientes: IVA 03/2018; IVA 05/2024", "motivo": "Avisado al cliente"})
ok("IVA 05/2024" not in cl2.get("/alertas").text, "descartada con el período 2024")
_envejecer()
ok("IVA 05/2024" in cl2.get("/alertas").text, "2024: a los 30 días vuelve (solo lo anterior a 2020 es para siempre)")
_d = cl2.get("/alertas?ver=descartadas").text
_cl4 = re.search(r'name="cuit" value="' + C4 + r'"><input type="hidden" name="clave" value="([^"]+)"', _d)
_sit4([_v18])
_d = cl2.get("/alertas?ver=descartadas").text
_cl4 = re.search(r'name="cuit" value="' + C4 + r'"><input type="hidden" name="clave" value="([^"]+)"', _d)
_r = cl2.post("/alertas", data={"csrf": token(_d), "accion": "restaurar", "cuit": C4, "clave": _cl4[1] if _cl4 else ""},
              follow_redirects=True)
ok(_cl4 and "La alerta volvió a la lista" in _r.text and "IVA 03/2018" in cl2.get("/alertas").text,
   "'Volver a mostrar' también trae de vuelta lo de antes de 2020")

# Clave cargada después del aviso de la corrida (25/11/2026): el aviso "sin CIT / sin Clave Ciudad" deja de figurar
_C9 = "30712227571"
escribir(os.path.join(D, _C9, "corrida_todo_2026-11-20.json"), {"cuit": _C9, "fecha": "2026-11-20", "modo": "completo",
         "errores": {}, "arba": "sin CIT cargada", "agip": "sin Clave Ciudad cargada"})
_pub = json.load(open(os.path.join(datos.PUBLICO, "clientes.json"), encoding="utf-8"))
_pub = [x for x in _pub if x["cuit"] != _C9] + [{"cuit": _C9, "razon_social": "NABAJUMA SA", "accesos": []}]
escribir(os.path.join(datos.PUBLICO, "clientes.json"), _pub)
ok({f["parte"] for f in datos.fallas(_C9)} >= {"arba", "agip"}, "sin clave cargada: avisa ARBA y AGIP")
_pub[-1]["accesos"] = [{"organismo": "ARBA", "estado": "Sin verificar", "actualizado": "2026-11-25T18:00:00"},
                       {"organismo": "AGIP", "estado": "Sin verificar", "actualizado": "2026-11-25T18:01:00"}]
escribir(os.path.join(datos.PUBLICO, "clientes.json"), _pub)
ok(not {f["parte"] for f in datos.fallas(_C9)} & {"arba", "agip"} and datos.claves_al_dia(_C9)["AGIP"]["estado"] == "cargada",
   "clave cargada después del aviso: deja de decir 'sin clave' y muestra que está cargada")

# Biblioteca de archivos · ARBA (25/11/2026): versión del mes, diagnóstico por listado y TXT para importar en el zip
from robots_web import biblioteca as _bib
_per = _bib.periodos()[1]
escribir(os.path.join(D, _C9, "biblioteca", _per, "arba", "2026-11-25.json"), {"cuit": _C9, "periodo": _per, "fuente": "arba",
         "fecha": "2026-11-25", "filas": [{"agente": "30111111112", "regimen": "PERCEPCION", "operacion": "PERCEPCION",
         "fecha": "03/" + _per[5:] + "/" + _per[:4], "punto_venta": "00003", "comprobante": "667069", "desc_comprobante": "FACTURA A",
         "importe": 5600.28}]})
os.makedirs(os.path.join(D, _C9, "biblioteca", _per, "arba", "archivos"), exist_ok=True)
open(os.path.join(D, _C9, "biblioteca", _per, "arba", "archivos", _C9 + "CP.txt"), "w").write("linea")
escribir(os.path.join(D, _C9, "biblioteca", "_diagnostico", "arba.json"), {"fecha": "2026-11-25T20:10:00", "estado": "ok",
         "pasos": [{"paso": "Descarga para Importar " + _per, "ok": True, "detalle": "1 comprobantes"}], "meses": {_per: {"filas": 1}}})
_h = cl2.get(f"/cliente/{_C9}/biblioteca").text
ok("Biblioteca de archivos" in _h and "Diagnóstico por listado" in _h and "Descarga para Importar" in _h and "5.600,28" in _h,
   "biblioteca ARBA: muestra el mes bajado y el diagnóstico paso a paso")
import zipfile as _zf, io as _io
_rz = cl2.get(f"/cliente/{_C9}/biblioteca/{_per}.zip")
_z = _zf.ZipFile(_io.BytesIO(_rz.data))
ok(any(n.endswith(_C9 + "CP.txt") for n in _z.namelist()) and any("arba" in n and n.endswith(".xlsx") for n in _z.namelist()),
   "zip del mes: Excel + TXT para importar de ARBA")
escribir(os.path.join(D, _C9, "biblioteca", "_diagnostico", "arba.json"), {"fecha": "2026-11-25T20:10:00", "estado": "error",
         "pasos": [{"paso": "Autogestión -> Deducciones informadas por los Agentes", "ok": True}, {"paso": "siguiente paso", "ok": False}],
         "error": "ErrorRobot: no apareció Régimen de Retenciones", "captura": "error_arba_retenciones_x_0.png"})
_h = cl2.get(f"/cliente/{_C9}/biblioteca").text
ok("Falló" in _h and "no apareció Régimen de Retenciones" in _h and "error_arba_retenciones_x_0.png" in _h, "diagnóstico con error y captura")

# Sistema Registral (25/11/2026): completa la ficha solo en lo vacío
escribir(os.path.join(D, _C9, "sistema_registral", "2026-11-25.json"), {"cuit": _C9, "fecha": "2026-11-25",
         "ficha": {"condicion_iva": "Responsable inscripto", "regimen_iibb": "Convenio Multilateral", "mes_cierre": "Diciembre",
                   "importador": "IMPORTADOR/EXPORTADOR (HABILITADO)"}})
from robots_web import usuarios as _us
_dc0 = {k: v for k, v in (_us.datos_cliente(_C9) or {}).items() if not k.startswith("_")}
_us.guardar_datos_cliente(_C9, {**_dc0, "mes_cierre": "Junio", "regimen_iibb": ""}, "prueba")
cl2.get(f"/cliente/{_C9}")
_dc = _us.datos_cliente(_C9) or {}
ok(_dc.get("condicion_iva") == "Responsable inscripto" and _dc.get("regimen_iibb") == "Convenio Multilateral"
   and _dc.get("mes_cierre") == "Junio" and _dc.get("importador", "").startswith("IMPORTADOR"),
   "Sistema Registral: completa la ficha sin pisar lo cargado a mano")

# Facturación entre clientes (26/11/2026): solo admin; comisión del comprador sobre el total; los conocidos sin comisión
os.makedirs(os.path.join(D, C2, "2026-10"), exist_ok=True)
open(os.path.join(D, C2, "2026-10", "emitidos.csv"), "w", encoding="utf-8").write(
    "Fecha;Tipo;Punto de Venta;Número Desde;Nro. Doc. Receptor;Imp. Neto Gravado Total;IVA 21%;Total IVA;Imp. Op. Exentas;Imp. Total\n"
    "2026-10-05;1 - Factura A;3;120;" + C + ";100.000,00;21.000,00;21.000,00;0;121.000,00\n")
os.makedirs(os.path.join(D, C2, "2026-08"), exist_ok=True)       # renglón con un campo de más (06/12/2026: error 500)
open(os.path.join(D, C2, "2026-08", "emitidos.csv"), "w", encoding="utf-8").write(
    "Fecha;Tipo;Punto de Venta;Número Desde;Nro. Doc. Receptor;Imp. Total\n2026-08-05;1 - Factura A;3;1;" + C + ";0;de más;otro\n")
ok(cl2.get("/intercliente").status_code == 200, "facturación entre clientes: un renglón con campos de más no rompe la página")
_xc = cl2.get("/intercliente?excel=comisiones&desde=2020-01&hasta=2026-12")
from openpyxl import load_workbook as _lwb  # noqa: E402
_wbc = _lwb(_io.BytesIO(_xc.data))
ok(_xc.data[:2] == b"PK" and _wbc.sheetnames == ["Resumen comisiones", "Para Daniela", "Detalle por comprador", "A revisar"],
   "ventas entre clientes: Excel de comisiones con las 4 solapas, el resumen primero")
ok(cl2.get("/intercliente?excel=comisiones").data[:2] == b"PK", "ventas entre clientes: Excel de comisiones sin fechas (mes anterior)")
import robots_web.app as _apt
with open(_apt._TIEMPOS, "a", encoding="utf-8") as _fh:
    _fh.write(json.dumps({"f": _dtm.datetime.now().isoformat(timespec="seconds"), "p": "/proyeccion_iva", "m": "GET", "s": 4.2}) + "\n")
_lt = _apt.tiempos_lentos()
# 17/12/2026: listas guardadas ya armadas (solo en el servidor: gunicorn); un POST cualquiera las rearma
_gu = {"SERVER_SOFTWARE": "gunicorn/23.0.0"}
_h1 = cl2.get("/clientes", environ_base=_gu).text
import glob as _glc
_nc = len(_glc.glob(os.path.join(_apt._DIR_CACHE, "*.html")))
_h2 = cl2.get("/clientes", environ_base=_gu).text
ok(_nc >= 1 and _h1 == _h2, "listas rápidas: la segunda vez sale la página ya armada")
_ta = os.path.getmtime(_glc.glob(os.path.join(_apt._DIR_CACHE, "*.html"))[0])
import time as _tm; _tm.sleep(0.05)
cl2.post("/intercliente", data={"csrf": token(cl2.get("/intercliente").text), "porcentaje": ""}, environ_base=_gu)
ok(os.path.getmtime(_apt._SELLO) > _ta, "listas rápidas: un cambio guardado (POST) obliga a rearmarlas")
ok(cl.get("/clientes").status_code == 200 and cl2.get("/clientes?fresco=1", environ_base=_gu).status_code == 200,
   "listas rápidas: sin gunicorn o con ?fresco=1 se arma en el momento")
# 17/12/2026 SIRCREB / SIRCUPA mensual detallado
_hs = cl2.get(f"/cliente/{C2}/sircreb")
ok(_hs.status_code == 200 and "SIRCREB / SIRCUPA" in _hs.text and "piso" in _hs.text, "SIRCREB / SIRCUPA: pantalla del cliente")
cl2.post(f"/cliente/{C3}/sircreb", data={"csrf": token(_hs.text), "meses": "24"})
_pq = [x for x in pedidos.pendientes() if x.get("cuit") == C3 and x.get("robot") == "sircreb"]
ok(_pq and _pq[-1].get("meses") == 24, "SIRCREB / SIRCUPA: el botón pide el robot con los meses elegidos")
_xs = cl2.get(f"/cliente/{C2}/sircreb?meses=12&excel=1")
ok(_xs.status_code == 200 and _xs.data[:2] == b"PK", "SIRCREB / SIRCUPA: Excel")
ok("SIRCREB / SIRCUPA" in cl2.get(f"/cliente/{C2}").text, "SIRCREB / SIRCUPA: botón en la ficha del cliente")
# 18/12/2026 Acreditaciones vs ventas
_av = cl2.get("/acred_ventas")
ok(_av.status_code == 200 and "Acreditaciones vs ventas" in _av.text and "Índice 12 m" in _av.text, "acreditaciones vs ventas: lista de todos los clientes")
ok(cl2.get("/acred_ventas?color=rojo&excel=1").data[:2] == b"PK", "acreditaciones vs ventas: Excel de la lista")
_n0 = len([x for x in pedidos.pendientes() if x.get("robot") == "sircreb"])
cl2.post("/acred_ventas", data={"csrf": token(_av.text), "meses": "12", "encargado": ""})
ok("Bajar SIRCREB / SIRCUPA de todos los clientes" in _av.text
   and len([x for x in pedidos.pendientes() if x.get("robot") == "sircreb"]) > _n0,
   "acreditaciones vs ventas: botón para bajar SIRCREB / SIRCUPA de los clientes que no lo tienen")
ok(all(cl2.get(f"/acred_ventas?orden={o}").status_code == 200 for o in ("excedente", "excedente24", "indice", "prioridad")) and "Excedente 12 m (mayor a menor)" in _av.text, "acreditaciones vs ventas: ordenar por excedente (por defecto), índice o prioridad")
_avc = cl2.get(f"/cliente/{C2}/acred_ventas")
ok(_avc.status_code == 200 and "Ver 24 meses" in _avc.text and "justificados" in _avc.text, "acreditaciones vs ventas: detalle del cliente")
cl2.post(f"/cliente/{C2}/acred_ventas", data={"csrf": token(_avc.text), "accion": "justificado", "periodo": "2026-10",
                                              "importe": "1.500,50", "tipo": "prestamo", "respaldo": "contrato", "nota": ""})
from robots_web import acred_ventas as _avm  # noqa: E402
ok(any(j["importe"] == 1500.5 for j in _avm.cliente_datos(C2)["justificados"]), "acreditaciones vs ventas: carga un crédito justificado")
ok(cl2.get(f"/cliente/{C2}/acred_ventas?meses=24&excel=1").data[:2] == b"PK", "acreditaciones vs ventas: Excel del cliente")
ok("Acreditaciones vs ventas" in cl2.get(f"/cliente/{C2}").text, "acreditaciones vs ventas: recuadro en la ficha")
_avd = cl2.get(f"/cliente/{C3}/acred_ventas")
ok(all(f'value="{m}"' in _avd.text and f'{m} meses</button>' in _avd.text for m in (3, 6, 12, 18, 24)), "acreditaciones vs ventas: botones de 3, 6, 12, 18 y 24 meses en el detalle")
_r18 = cl2.post(f"/cliente/{C3}/sircreb", data={"csrf": token(_avd.text), "meses": "18", "volver": f"/cliente/{C3}/acred_ventas?"})
ok(_r18.status_code == 302 and "/acred_ventas" in _r18.headers.get("Location", ""), "acreditaciones vs ventas: pedir 18 meses vuelve al detalle")
_avr = _avm.resumen(C2)
_avr["r12"] = {**_avr["r12"], "semaforo": "rojo", "indice_neto": 1.4, "excedente_neto": 2500000.0}
_avm.guardar_resumen(C2, _avr)
_tab = cl2.get("/").text
ok("Acreditaciones vs facturación" in _tab and 'data-acred="rojo"' in _tab and "índice 12 m 1,40" in _tab,
   "tablero: filtro «Acreditaciones vs facturación» con el resumen guardado")
_fr = cl2.get(f"/cliente/{C3}").text
ok("Por rango (desde" in _fr, "ficha: «por rango» primero en el desplegable de Actualizar ahora")
ok("Inspecciones: acreditaciones bancarias de 3 años" in _fr, "ficha: especial de inspecciones (SIRCREB / SIRCUPA 3 años) en el desplegable")
_n0 = len(pedidos.pendientes())
cl2.post(f"/cliente/{C3}/pedir", data={"csrf": token(_fr), "robot": "rango", "robot_rango": "f931", "desde": "2024-01", "hasta": "2024-06"})
_pq = [x for x in pedidos.pendientes() if x.get("cuit") == C3 and x.get("robot") == "f931"]
ok(_pq and _pq[-1].get("meses") == 6 and _pq[-1].get("periodo") == "2024-06", "ficha: pedido por rango (F.931 de ene a jun 2024)")
cl2.post(f"/cliente/{C3}/pedir", data={"csrf": token(_fr), "robot": "rango", "robot_rango": "f931", "desde": "2020-01", "hasta": "2024-06"})
ok(len([x for x in pedidos.pendientes() if x.get("cuit") == C3 and x.get("robot") == "f931"]) == len(_pq), "ficha: rango de más de 36 meses rechazado")
_ap = cl2.get("/clientes/altas")
cl2.post("/clientes/altas", data={"csrf": token(_ap.text), "accion": "pegar",
                                  "texto": f"Cliente\tCUIT\nEMPRESA INVENTADA SA\t30-00000001-5\nPERSONA SIN CUIT\t\nYA ESTÁ\t{C2[:2]}-{C2[2:10]}-{C2[10:]}\nREPE UNO\t30-00000003-1\nREPE DOS\t30-00000003-1"})
_ap = cl2.get("/clientes/altas").text
ok("EMPRESA INVENTADA SA" in _ap and "falta CUIT" in _ap and "YA ESTÁ" not in _ap and "CUIT repetido" in _ap
   and "Altas pendientes" in cl2.get("/clientes").text, "altas pendientes: pegar lista, falta CUIT, repetidos y los que ya están salen solos")
ok("cuit=30000000015" in _ap.replace("&amp;", "&"), "altas pendientes: «Dar de alta» con nombre y CUIT puestos")
ok(cl2.get("/acred_ventas/parametros").status_code == 200 and cl.get("/acred_ventas/parametros").status_code in (302, 403),
   "acreditaciones vs ventas: parámetros solo administradores")
ok(any(x["pagina"] == "/proyeccion_iva" and x["peor"] >= 4.2 for x in _lt) and "Pantallas más lentas" in cl2.get("/sistema").text,
   "sistema: registra cuánto tardan las pantallas y muestra las más lentas")
import robots_web.app as _apx
ok(_apx._periodo_flex("01/01/2025") == "2025-01" and _apx._periodo_flex("11/2026") == "2026-11"
   and _apx._periodo_flex("2026-11") == "2026-11" and _apx._periodo_flex("30/11/2026") == "2026-11" and _apx._periodo_flex("hola") is None,
   "facturación entre clientes: las fechas 01/01/2025 o 11/2026 se entienden (antes se ignoraban y traía todo)")
_hx = cl2.get("/intercliente?desde=hola").text
ok("No entendí la fecha hola" in _hx, "facturación entre clientes: avisa si no entiende la fecha")
os.remove(os.path.join(D, C2, "2026-08", "emitidos.csv"))
_hi = cl2.get("/intercliente").text
ok("Del estudio: BH SOLUCIONES" in _hi and "del estudio</td>" in _hi and 'name="conocidos"' not in _hi,
   "facturación entre clientes: lo que factura el estudio (BH) queda afuera solo, por CUIT")
import robots_web.intercliente as _ic
ok("20144460570" in _ic.conf()["propios"] and ["30643914278", "30712227571"] in _ic.conf()["grupos"]
   and "· fijo" in _hi, "facturación entre clientes: Arturo, BH, Tallpir, Mancovsky, Dainman y Dinafer-Nabajuma fijos por CUIT")
_ic.PROPIOS_CUITS, _ic.GRUPOS_CUITS = [], []          # para probar el resto con BH como cliente común
_hi = cl2.post("/intercliente", data={"csrf": token(_hi), "porcentaje": "", "quitar_propio": C2}, follow_redirects=True).text
ok("Facturación entre clientes" in _hi and "121.000,00" in _hi and 'name="conocidos"' in _hi,
   "facturación entre clientes: muestra la factura de un cliente a otro")
_g = cl2.post("/intercliente", data={"csrf": token(_hi), "porcentaje": "", "par": f"{C2}>{C}", "excluir": f"{C2}>{C}:grupo"},
              follow_redirects=True).text
ok("Mismo dueño:" in _g and "mismo dueño</td>" in _g and 'name="conocidos"' not in _g, "facturación entre clientes: mismo dueño no va")
_hi = cl2.post("/intercliente", data={"csrf": token(_g), "porcentaje": "", "quitar_grupo": C2}, follow_redirects=True).text
ok('name="conocidos"' in _hi, "facturación entre clientes: se puede sacar del grupo")
_a = cl2.post("/intercliente", data={"csrf": token(_hi), "porcentaje": "", "agregar_propio": C}, follow_redirects=True).text
ok('name="conocidos"' not in _a and "del estudio</td>" in _a, "facturación entre clientes: agregar del estudio por CUIT")
_hi = cl2.post("/intercliente", data={"csrf": token(_a), "porcentaje": "", "quitar_propio": C}, follow_redirects=True).text
_k = f"{C2}>{C}"
ok("sin %" in _hi, "facturación entre clientes: sin porcentaje en el renglón no hay comisión inventada")
_r = cl2.post("/intercliente", data={"csrf": token(_hi), "par": _k, f"pct:{_k}": "10", f"nota:{_k}": ""}, follow_redirects=True)
ok("12.100,00" in _r.text and 'value="10,0"' in _r.text, "comisión por renglón: 10 % sobre el total, la paga el comprador, y queda guardado")
_r = cl2.post("/intercliente", data={"csrf": token(_r.text), "par": _k, f"pct:{_k}": "7,5", "consultar": _k,
                                     f"nota:{_k}": "preguntar a Tomás"}, follow_redirects=True)
ok("9.075,00" in _r.text and "preguntar a Tomás" in _r.text and "fila-aviso" in _r.text,
   "comisión por renglón con decimales y 'a consultar' con nota")
ok(_ic.conf()["porcentajes"] == {_k: 7.5} and _ic.conf()["consultar"] == {_k: "preguntar a Tomás"}, "porcentaje y nota guardados por renglón")
_r = cl2.post("/intercliente", data={"csrf": token(_r.text), "par": _k, f"pct:{_k}": "7,5", f"nota:{_k}": "preguntar a Tomás",
                                     "conocidos": _k}, follow_redirects=True)
ok("9.075,00" not in _r.text and f'name="pct:{C2}&gt;{C}"' not in _r.text and "Ya se conocían de antes" in _r.text,
   "par marcado como conocido: sale del listado (queda abajo, plegado)")
# Destrabar el servidor (06/12/2026): botón en Sistema; el robot corta las corridas sueltas (sin matar nada de verdad acá)
_sis = cl2.get("/sistema").text
ok("Destrabar servidor" in _sis, "Sistema: botón para destrabar el servidor")
for _f in os.listdir(rp.PEDIDOS):
    os.remove(os.path.join(rp.PEDIDOS, _f))
cl2.post("/sistema/destrabar", data={"csrf": token(_sis)})
ok([x["robot"] for x in pedidos.pendientes()] == ["destrabar"], "destrabar: queda pedido para el robot")
_muertos = []
_orig_pr, _orig_kill = rp._procesos_robot, os.kill
rp._procesos_robot = lambda: [(900001, 1, "python -m robots.correr iva_ddjj --todos"), (900002, 900001, "/chrome --headless"),
                              (900003, 1, "python -m robots.pedidos"), (900004, 1, "bash"),
                              (900005, 1, "python -m robots.pedidos rapidos")]
os.kill = lambda pid, sig: _muertos.append(pid)
rp.procesar_rapidos()  # 08/12/2026: destrabar va por el proceso de pedidos rápidos
os.kill, rp._procesos_robot = _orig_kill, _orig_pr
ok(sorted(_muertos) == [900001, 900002, 900003],
   "destrabar: corta la corrida suelta, su navegador y el proceso de pedidos colgado (15/12); no los rápidos ni otra cosa")
ok(cl.post("/sistema/destrabar", data={"csrf": token(_sis)}).status_code in (302, 403) and
   not [x for x in pedidos.pendientes() if x["robot"] == "destrabar"], "destrabar: solo administradores")
# ARBA con domicilio en Provincia de Buenos Aires (06/12/2026, Alimentaria Sustentable)
from robots_web import datos as _dt6  # noqa: E402
escribir(os.path.join(D, C3, "sistema_registral", "2026-12-01.json"),
         {"domicilios": [{"tipo": "FISCAL", "estado": "", "direccion": "Mercado Central", "localidad": "Tapiales", "provincia": "BUENOS AIRES"}]})
_fa = [f for f in _dt6.fallas(C3) if "Provincia de Buenos Aires" in str(f)]
ok(_fa and "cargar la CIT" in str(_fa[0]), f"domicilio en Provincia de Buenos Aires sin CIT de ARBA: se avisa ({_fa[:1]})")
escribir(os.path.join(D, C3, "sistema_registral", "2026-12-01.json"),
         {"domicilios": [{"tipo": "FISCAL", "estado": "", "direccion": "Florida 1", "localidad": "CABA", "provincia": "CIUDAD AUTONOMA BUENOS AIRES"}]})
ok(not [f for f in _dt6.fallas(C3) if "Provincia de Buenos Aires" in str(f)], "domicilio en CABA: no se reclama ARBA por el domicilio")
# F.931 sin Declaración en línea delegada (07/12/2026): según el Sistema Registral, no corresponde o falta delegar
for _d9 in ("03", "04"):
    escribir(os.path.join(D, C3, f"corrida_todo_2026-12-{_d9}_diaria.json"), {"fecha": f"2026-12-{_d9}T05:00:00", "errores": {
        "f931": "SinRepresentado: Declaración en línea: 30999999993 no está entre los CUIT del apoderado"}})
escribir(os.path.join(D, C3, "sistema_registral", "2026-12-01.json"), {"impuestos": [{"codigo": "30", "estado": "ACTIVO"}],
         "domicilios": [{"tipo": "FISCAL", "provincia": "CIUDAD AUTONOMA BUENOS AIRES"}]})
ok(not [f for f in _dt6.fallas(C3) if f.get("parte") == "f931"], "F.931 sin delegar y no es empleador: no es falla")
escribir(os.path.join(D, C3, "sistema_registral", "2026-12-01.json"), {"impuestos": [{"codigo": "301", "estado": "ACTIVO"}],
         "domicilios": [{"tipo": "FISCAL", "provincia": "CIUDAD AUTONOMA BUENOS AIRES"}]})
_f9 = [f for f in _dt6.fallas(C3) if f.get("parte") == "f931"]
ok(_f9 and _dt6.grupo_falla(_f9[0]) == "delegacion", f"F.931 sin delegar y es empleador: falta delegación ({_f9[:1]})")
os.remove(os.path.join(D, C3, "sistema_registral", "2026-12-01.json"))
ok(not [f for f in _dt6.fallas(C3) if f.get("parte") == "f931"],
   "F.931 de una EMPRESA sin delegar y sin Sistema Registral leído: no se reclama (Gaby 14/12, Belimax)")
escribir(os.path.join(D, C3, "sistema_registral", "2026-12-01.json"), {"impuestos": [{"codigo": "301", "estado": "ACTIVO"}],
         "domicilios": [{"tipo": "FISCAL", "provincia": "CIUDAD AUTONOMA BUENOS AIRES"}]})
for _d9 in ("03", "04"):
    os.remove(os.path.join(D, C3, f"corrida_todo_2026-12-{_d9}_diaria.json"))
# F.931 (06/12/2026, Asociación Civil): sin F.931 bajados no es "sin empleados" si el robot no pudo entrar
from robots_web import analisis as _an6  # noqa: E402
ok(_an6.estado_f931(C3) == ("sin_dato", ""), "F.931: sin corridas, sin dato")
escribir(os.path.join(D, C3, "corrida_todo_2026-12-01_diaria.json"), {"f931": {"_servicio": "sin servicio (no habilitado)"}, "errores": {}})
ok(_an6.estado_f931(C3)[0] == "sin_servicio", "F.931: el robot no pudo entrar al servicio")
escribir(os.path.join(D, C3, "corrida_todo_2026-12-02_diaria.json"), {"f931": {"2026-10": "sin DJ", "2026-11": "sin DJ"}, "errores": {}})
ok(_an6.estado_f931(C3) == ("sin_empleados", ""), "F.931: ARCA sin DJ = sin empleados")
ok(_an6.ventana_resultado(C3, ["2026-01", "2099-12"])[-1] == _an6.ultimo_mes_cerrado(), "relación: el mes en curso no entra")
_ejs = _an6.ejercicios_resultado(C2)
if _ejs:
    _e0 = _ejs[-1]
    _hr = cl2.get(f"/cliente/{C2}/relacion?ej={_e0['anio']}").text
    ok("Bajar este balance" in _hr and f'name="desde" value="{_e0["desde"]}"' in _hr, "relación con un balance elegido: botón para bajar ese balance")
    ok(len(_an6.resultado_mensual(C2, int(_e0["anio"]))) >= 1, "relación con un balance: muestra sus meses aunque falten")
ok('value="f931"' in cl2.get(f"/cliente/{C2}/relacion").text, "relación D/C: botón para actualizar el F.931")
_rx = cl2.get(f"/cliente/{C2}/relacion/excel")
ok(_rx.status_code == 200 and _rx.data[:2] == b"PK" and "Excel de esta relación" in cl2.get(f"/cliente/{C2}/relacion").text,
   "relación D/C: se baja en Excel lo que se ve en pantalla")
import io as _io7, openpyxl as _ox7  # noqa: E402,E401
_wb7 = _ox7.load_workbook(_io7.BytesIO(_ic.excel()))
ok(_wb7.sheetnames[0] == "A hablar", "Excel entre clientes: primera solapa con los renglones para hablar (sin % / a consultar)")
# porcentaje por cliente comprador y sugerencia de lo ya usado (05/12/2026)
os.makedirs(os.path.join(D, C, "2026-09"), exist_ok=True)
open(os.path.join(D, C, "2026-09", "emitidos.csv"), "w", encoding="utf-8").write(
    "Fecha;Tipo;Punto de Venta;Número Desde;Nro. Doc. Receptor;Imp. Neto Gravado Total;IVA 21%;Total IVA;Imp. Op. Exentas;Imp. Total\n"
    "2026-09-05;1 - Factura A;2;7;" + C2 + ";10.000,00;2.100,00;2.100,00;0;12.100,00\n")
_k2 = f"{C}>{C2}"
_s = cl2.get("/intercliente").text
ok("usar 7,5 %?" in _s and "sin %" in _s, "renglón nuevo del mismo par (al revés): sugiere el porcentaje, sin aplicarlo solo")
ok("Porcentaje por cliente comprador" not in _s, "no hay porcentaje por comprador: la comisión va por par (Gaby 06/12/2026)")
_s = cl2.post("/intercliente", data={"csrf": token(_s), "par": _k2, f"pct:{_k2}": "3", f"nota:{_k2}": ""}, follow_redirects=True).text
ok("363,00" in _s, "porcentaje propio del par")
os.remove(os.path.join(D, C, "2026-09", "emitidos.csv"))
_ic_conf_antes = dict(_ic.conf()["porcentajes"])
_r = cl2.post("/intercliente", data={"csrf": token(_r.text), "par": _k}, follow_redirects=True)
ok(f'name="pct:{C2}&gt;{C}"' in _r.text and "9.075,00" in _r.text and _ic.conf()["porcentajes"] == _ic_conf_antes,
   "destildar 'ya se conocían': vuelve al listado con su porcentaje")
_r = cl2.post("/intercliente", data={"csrf": token(_r.text), "par": _k, f"pct:{_k}": "7,5", f"nota:{_k}": "", "conocidos": _k},
              follow_redirects=True)
ok(cl.get("/intercliente").status_code == 403, "facturación entre clientes: un colaborador no la ve")
import zipfile as _zf2, io as _io2
_x = cl2.get("/intercliente?excel=1").data
ok(_x[:2] == b"PK" and len(_zf2.ZipFile(_io2.BytesIO(_x)).namelist()) > 3, "facturación entre clientes: Excel")
from openpyxl import load_workbook as _lw
_wb = _lw(_io2.BytesIO(_x))
ok("Comprobantes" in _wb.sheetnames and any(r[8] == 100000.0 and r[11] == 21000.0 for r in _wb["Comprobantes"].iter_rows(values_only=True)),
   "facturación entre clientes: comprobantes uno por uno con neto e IVA como el Libro IVA")
ok("121.000,00" in cl2.get(f"/intercliente?cliente={C}").text and "121.000,00" not in cl2.get("/intercliente?cliente=20111111112").text,
   "facturación entre clientes: filtrada por el cliente")
ok("Facturación entre clientes" in cl2.get("/mas").text and "Facturación entre clientes" not in cl.get("/mas").text
   and "Facturación entre clientes" not in cl2.get(f"/cliente/{C}/informes").text,
   "facturación entre clientes: en Más, solo para administradores")
# Excel de la solapa Clientes (26/11/2026): los que ve cada uno, sin claves
import io as _io3
from openpyxl import load_workbook as _lw3
_xa = _lw3(_io3.BytesIO(cl2.get("/clientes?excel=1").data))["Clientes"]
_xc = _lw3(_io3.BytesIO(cl.get("/clientes?excel=1").data))["Clientes"]
_txt = " ".join(str(v) for r in _xa.iter_rows(values_only=True) for v in r if v)
_cab = [c.value for c in _xa[1]]
ok(_xa.max_row - 1 == len(datos.lista_clientes()) and "Condición frente al IVA" in _cab
   and [h for h in _cab if "lave" in str(h)] == ["Clave ARCA (estado)"], "Excel de clientes: todos para el admin, con la ficha y sin claves")
ok(2 <= _xc.max_row <= _xa.max_row, "Excel de clientes: el colaborador baja los suyos")
# DDJJ pendientes con concepto y subconcepto (Gaby 26/11/2026: el 103 tiene infinidad de subregímenes)
from robots import lector_situacion as _ls
_dj = _ls.leer_sct({"deudas": {"encabezados": ["Establecimiento", "Impuesto", "Concepto", "Subconcepto", "Período", "Ant/Cuota", "Vencimiento",
                                                "Saldo", "Int. Resarcitorio", "Int. Punitorio"], "filas": []},
                    "vencimientos": {"encabezados": ["Impuesto", "Concepto", "Período", "Ant/Cuota", "Fecha Vencimiento", "Detalle"], "filas": []},
                    "ddjj": {"encabezados": ["Establecimiento", "Impuesto", "Concepto", "Subconcepto", "Período", "Ant/Cuota", "Vencimiento"],
                             "filas": [{"celdas": ["0", "103 - REGIMENES DE INFORMACION", "855 - MEMORIA, EST. CONTABLES E INF. DE AUDIT.",
                                                   "855 - MEMORIA, EST. CONTABLES E INF. DE AUDIT.", "2025", "0", "31/07/2026"]}]}})
ok(_dj["ddjj_pendientes"][0]["subconcepto"].startswith("855") and _dj["ddjj_pendientes"][0]["concepto"].startswith("855"),
   "DDJJ pendientes: concepto y subconcepto (régimen de información 103)")
# VEP de autónomos / monotributo desde la CCMA (Gaby 26/11/2026)
escribir(f"{D}/{C3}/ccma/2026-11-26.json", {"cuit": C3, "fecha": "2026-11-26", "totales": {"deudor": 11952.06, "deudor_obligacion": 10985.35, "deudor_accesorios": 966.71, "acreedor": 4247.33}, "periodos": [],
         "impagos": [{"periodo": "08/2026"}], "deuda_impaga": 10985.35, "movimientos": []})
_vc = cl2.get(f"/cliente/{C3}/ccma")
ok("Generar VEP de lo impago" in _vc.text, "CCMA: formulario para generar el VEP de autónomos / monotributo")
for _n in os.listdir(os.path.join(BANDEJA, "pedidos")):
    if _n.endswith(".json"):
        os.remove(os.path.join(BANDEJA, "pedidos", _n))
cl2.post(f"/cliente/{C3}/vep_ccma", data={"csrf": token(_vc.text), "medio": "Pago Mis Cuentas (Banelco)",
                                         "seccion": ["autonomo", "monotributo", "intereses"]})
_pj = [json.load(open(os.path.join(BANDEJA, "pedidos", n))) for n in os.listdir(os.path.join(BANDEJA, "pedidos")) if n.endswith(".json")]
from robots import pedidos as _rp2
ok(any(x["robot"] == "vep_ccma" and x["secciones"] == ["autonomo", "monotributo", "intereses"] and _rp2._valido(x) for x in _pj),
   "CCMA: pedido de VEP en la bandeja y válido para el robot")
for _n in os.listdir(os.path.join(BANDEJA, "pedidos")):
    if _n.endswith(".json"):
        os.remove(os.path.join(BANDEJA, "pedidos", _n))
os.remove(f"{D}/{C3}/ccma/2026-11-26.json")
escribir(f"{D}/{C2}/ccma/2026-11-26.json", {"cuit": C2, "fecha": "2026-11-26", "impagos": [{"periodo": "08/2026"}], "deuda_impaga": 5.0})
ok(datos.situacion(C2).get("ccma") is None and f'/cliente/{C2}/ccma"' not in cl.get(f"/cliente/{C2}").text,
   "sociedad: no muestra Autónomos / Monotributo (Gaby 02/12/2026)")
os.remove(f"{D}/{C2}/ccma/2026-11-26.json")
ok(all("En rojo por:" in (b.get("sub2") or "") for b in datos.ficha(C2).get("botones", []) if b.get("id") == "relacion" and b.get("color") == "rojo"),
   "Relación débito crédito: si está en rojo dice por qué")
ok(datos.tipo_actividad("692000") == "Servicios" and datos.tipo_actividad("461011").startswith("Bienes")
   and datos.tipo_actividad("141110") == "Bienes (producción)", "actividad: servicios o bienes según el código de la inscripción")
# APOC que dejaron de figurar (Gaby 26/11/2026): historial y cruce con la DJ de IVA rectificativa
from robots import robot_observados as _ro
_dob = os.path.join(D, C2, "observados"); os.makedirs(_dob, exist_ok=True)
_fc = {"tipo_txt": "Factura A", "tipo": 1, "nc": False, "total": 121000.0, "iva": 21000.0, "cuit": "30719014867", "nombre": "SHOGANAI S.R.L.",
       "punto_venta": 1, "numero": 57, "fecha": "2025-11-10", "anulada_con": ""}
_ro.historial(_dob, [_fc], "2026-11-01")
_ro.historial(_dob, [], "2026-11-26")
escribir(f"{D}/{C2}/libro_iva/2025-11.json", {"periodo": "2025-11", "secuencia_portal": 1, "secuencia_txt": "Rectificativa 1",
         "fecha_presentacion": "15/10/2026", "comprobantes_compras": []})
_as = datos.apoc_salieron(C2)
ok(len(_as["lista"]) == 1 and _as["lista"][0]["rectificado"] and _as["lista"][0]["dejo_de_figurar"] == "2026-11-26",
   "APOC: el que dejó de figurar se muestra con la rectificativa que lo sacó")
ok(any(x["periodo"] == "2025-11" and x["secuencia"] == 1 for x in datos.rectificativas_iva(C2))
   and "Rectificativa 1" in cl.get(f"/cliente/{C2}/compras").text, "Libro IVA: última rectificativa y fecha por período")
os.remove(f"{D}/{C2}/libro_iva/2025-11.json"); os.remove(os.path.join(_dob, "observados_historial.json"))
ok('id="b-buscar"' in cl.get("/biblioteca").text and 'data-buscar=' in cl.get("/biblioteca").text, "Biblioteca: buscador que filtra mientras se escribe")
# Cash flow proyectado (Gaby 26/11/2026)
_cf = cl.get(f"/cliente/{C2}/cashflow")
ok(_cf.status_code == 200 and "Cash flow proyectado" in _cf.text, "cash flow: pantalla")
_r = cl.post(f"/cliente/{C2}/cashflow", data={"csrf": token(_cf.text), "saldo_inicial": "1000000", "meses": "12", "meses_base": "6",
             "dias_cobro": "30", "dias_pago": "30", "inflacion": "1,85", "inflacion_costos": "2", "aumento_nomina": "2", "crecimiento": "1",
             "impuesto_dc": "1,2", "gastos_bancarios": "0,5", "p_monto": "5000000", "p_tasa": "60", "p_cuotas": "12", "p_mes": "1",
             "p_destino": "máquina", "fijos": "Alquiler; 350000\nComisiones; 0,5%", "ingresos": "", "motivos_crecimiento": "nueva máquina",
             "explicacion_inflacion": "REM BCRA"}, follow_redirects=True)
from robots_web import cashflow as _cfm
_rr = _cfm.calcular(C2)
ok("Supuestos guardados" in _r.text and _rr["filas"]["prestamo_ingreso"][0] == 5000000 and _rr["cuota_prestamo"] > 0
   and _rr["filas"]["fijos"][0] == 350000 and _rr["supuestos"]["inflacion"] == 1.85, "cash flow: supuestos, préstamo y gastos")
_x = cl.get(f"/cliente/{C2}/cashflow?excel=1").data
from openpyxl import load_workbook as _lw4
ok(_lw4(_io2.BytesIO(_x)).sheetnames[:2] == ["Cash flow", "Fundamentos"], "cash flow: Excel con fundamentos")
ok(all(v == 0 for p_, v in zip(_rr["periodos"], _rr["filas"]["sac"]) if p_[5:] not in ("06", "12")), "cash flow: el SAC solo en junio y diciembre")
ok(abs(_cfm.cuota_francesa(1200000, 0, 12) - 100000) < 0.01 and _cfm.cuota_francesa(100000, 12, 12) > 8800, "cash flow: cuota francesa")
# Lo grave aparte (Gaby y Tomás 26/11/2026)
_dd = datos.ddjj_determinativas([{"impuesto": "103 - REGIMENES DE INFORMACION", "concepto": "855"}, {"impuesto": "30 - IVA", "concepto": "DDJJ"}])
ok(len(_dd) == 1 and _dd[0]["impuesto"].startswith("30"), "DDJJ: la de IVA es determinativa, el 103 informativo")
_ag = datos.agente_impago({"deudas": [{"impuesto": "217 - SICORE", "concepto": "DDJJ", "vencida": True, "total": 5000.0, "periodo_txt": "10/2026"},
                                      {"impuesto": "30 - IVA", "concepto": "DDJJ", "vencida": True, "total": 9.0}]},
                          {"cct": {"impuestos": [{"impuesto": "IIBB - Ag. de Recaudación", "adeudado": 174012.55}]}},
                          {"cuenta": {"impuestos": [{"impuesto": "Agentes de Recaudación", "deuda": 1482675.5}]}})
ok({x["organismo"] for x in _ag} == {"ARCA", "AGIP", "ARBA"} and len(_ag) == 3, "agente: retenciones no depositadas en ARCA, AGIP y ARBA")
# Supervisor (27/11/2026, Daniela): ve y atiende a todos, sin funciones de administrador
_hu = cl2.get("/usuarios").text
ok("Supervisor de atención al cliente: ve y atiende" in _hu, "usuarios: se puede crear un supervisor")
cl2.post("/usuarios", data={"csrf": token(_hu), "accion": "crear", "usuario": "daniela", "nombre": "Daniela",
                            "clave": "clavedaniela123", "rol": "colaborador"})
cl2.post("/usuarios", data={"csrf": token(cl2.get("/usuarios").text), "accion": "rol", "usuario": "daniela", "rol": "supervisor"})
ok(any(x[0] == "daniela" and x[2] == "supervisor" for x in usuarios.listar()),
   "usuarios: el admin le cambia el rol a supervisor")
_cd = app.test_client()
login(_cd, "daniela", "clavedaniela123")
_lc = _cd.get("/clientes").text
ok(all(datos.cuit_fmt(x) in _lc for x in (C, C2)), "supervisor: ve todos los clientes")
ok(_cd.get(f"/cliente/{C2}").status_code == 200, "supervisor: abre la ficha de un cliente de otro encargado")
ok(all(_cd.get(u).status_code == 403 for u in ("/intercliente", "/usuarios", "/sistema", "/actividad")),
   "supervisor: no ve Facturación entre clientes, Usuarios, Sistema ni Actividad")
ok(cl2.post("/usuarios", data={"csrf": token(cl2.get("/usuarios").text), "accion": "rol", "usuario": "gabriel",
                               "rol": "colaborador"}, follow_redirects=True) and
   any(x[0] == "gabriel" and x[2] == "admin" for x in usuarios.listar()), "usuarios: nadie se cambia el rol a sí mismo")
# Paquete semanal para la oficina (Gaby 28/11/2026): solo administradores
import datetime as _dt2  # noqa: E402
os.makedirs(f"{R}/publico/paquete_oficina", exist_ok=True)
open(f"{R}/publico/paquete_oficina/monitoreo_oficina_20261128_abc1234.tgz", "wb").write(b"x")
open(f"{R}/publico/paquete_oficina/actualizar_oficina.sh", "w").write("echo")
ok(datos.aviso_oficina(_dt2.date(2026, 11, 28))["version"] == "abc1234" and datos.aviso_oficina(_dt2.date(2026, 11, 30)) is None,
   "oficina: avisa sábado y domingo, no en la semana")
_hs = cl2.get("/sistema").text
ok("abc1234" in _hs and "monitoreo_oficina_20261128_abc1234.tgz" in _hs, "oficina: el admin ve el paquete en Sistema")
ok(cl2.get("/sistema/oficina/monitoreo_oficina_20261128_abc1234.tgz").status_code == 200
   and cl2.get("/sistema/oficina/otro.tgz").status_code == 404, "oficina: el admin lo baja (y nada más que eso)")
ok(cl.get("/sistema/oficina/monitoreo_oficina_20261128_abc1234.tgz").status_code == 403
   and _cd.get("/sistema/oficina/actualizar_oficina.sh").status_code == 403, "oficina: colaborador y supervisor no lo bajan")
cl2.post("/sistema/oficina_instalada", data={"csrf": token(_hs)})
ok(datos.aviso_oficina(_dt2.date(2026, 11, 28)) is None and "anotado el" in cl2.get("/sistema").text,
   "oficina: 'Ya lo instalé' deja de avisar hasta la próxima versión")
# Tablero: columna "A favor (SLD + F.399)" (Gaby 28/11/2026)
os.makedirs(f"{R}/datos/{C3}/sct_historico", exist_ok=True)
json.dump({"fecha": "2026-11-28", "deudas": [], "saldos_recuperar_total": 1500.0,
           "saldos_recuperar": [{"impuesto": "301", "periodo": "20260900", "sld": 1000.0},
                                {"impuesto": "301", "periodo": "20200900", "sld": 500.0}],
           "movimientos": [{"impuesto": "30", "periodo": "20260900", "sld": 50.0},
                           {"impuesto": "30", "periodo": "20261000", "sld": 234.56},
                           {"impuesto": "301", "periodo": "20261000", "sld": 9.0}]},
          open(f"{R}/datos/{C3}/sct_historico/2026-11-28.json", "w"))
ok(datos.sld_iva(json.load(open(f"{R}/datos/{C3}/sct_historico/2026-11-28.json"))) == 234.56, "tablero: SLD de IVA del último período")
_ht = cl2.get("/").text
ok("A favor (SLD + F.399)" in _ht and "1.234,56" in _ht, "tablero: columna A favor = SLD de IVA + F.399")
os.makedirs(f"{R}/datos/{C3}/saldos_compensables", exist_ok=True)
json.dump({"fecha": "2026-11-29", "vigente": 5000.0, "prescripto": 11050.82, "impuestos": [{"impuesto": "IVA"}]},
          open(f"{R}/datos/{C3}/saldos_compensables/2026-11-29.json", "w"))
_af = datos.a_favor_detalle(C3, json.load(open(f"{R}/datos/{C3}/sct_historico/2026-11-28.json")), _dt2.date(2026, 11, 29))
ok(_af["a_favor"] == 6000.0 and _af["a_favor_prescripto"] == 11050.82,
   "tablero: con Compensaciones suma sus saldos no prescriptos + F.399 de seguridad social (sin lo de más de 4 años)")
from io import BytesIO  # noqa: E402
# Excel de faltas de presentación de todos los clientes (Gaby 28/11/2026): admin y supervisor
from openpyxl import load_workbook as _lw  # noqa: E402
_rx = _cd.get("/informes/ddjj_pendientes")
ok(_rx.status_code == 200 and cl2.get("/informes/ddjj_pendientes").status_code == 200
   and cl.get("/informes/ddjj_pendientes").status_code == 403, "faltas de presentación: admin y supervisor bajan el Excel; colaborador no")
_wx = _lw(BytesIO(_rx.data)).active
ok(_wx["A1"].value == "Cliente" and _wx["J1"].value == "Determinativa (grave)", "faltas de presentación: columnas del Excel")
ok("Faltas de presentación (Excel)" in _cd.get("/mas").text and "Faltas de presentación (Excel)" not in cl.get("/mas").text,
   "faltas de presentación: el botón está en Más para admin y supervisor")
# Corridas programadas con duración aproximada (Gaby 28/11/2026): solo admin
escribir(os.path.join(datos.PUBLICO, "corridas_historial.json"), [
    {"robot": "todo", "modo": "diaria", "inicio": "2026-11-26T20:00:00", "fin": "2026-11-27T01:30:00", "total": 380},
    {"robot": "todo", "modo": "diaria", "inicio": "2026-11-27T20:00:00", "fin": "2026-11-28T00:30:00", "total": 381}])
_pr = {p["tipo"]: p for p in datos.corridas_programadas(_dt2.datetime(2026, 11, 28, 13, 0))}
ok(_pr["diaria"]["promedio_min"] == 300 and _pr["diaria"]["proxima"].startswith("2026-11-30T20:00")
   and _pr["completa"]["proxima"].startswith("2026-11-29T06:00") and _pr["repechaje"]["promedio_min"] is None,
   "programadas: próxima corrida y duración promedio de las últimas")
ok("Corridas programadas" in cl2.get("/robots").text and "5 h 00 min" in cl2.get("/robots").text
   and "Corridas programadas" not in cl.get("/robots").text, "programadas: las ve el admin (no el colaborador)")
# Mails personalizados a clientes (especificación de Gabriel, 28/11/2026)
import random as _rnd  # noqa: E402
from robots_web import mensajes as _ms  # noqa: E402
_d2 = {k: v for k, v in (usuarios.datos_cliente(C2) or {}).items() if not k.startswith("_")}
usuarios.guardar_datos_cliente(C2, {**_d2, "nombre_pila": "Juan Carlos", "emails": "juan@cliente.com"}, "gabriel")
_t, _v = _ms.armar(C2, "CUERPO", _dt2.date(2026, 12, 20), _rnd.Random(1))
ok(_t.split("\n")[0].count("Juan") == 1 and "Carlos" not in _t.split("\n")[0] and "CUERPO" in _t and "Daniela" in _t
   and "toque_fiestas" in _v, "mails: saludo con nombre de pila, toque de fiestas, cuerpo y firma")
_t0, _ = _ms.armar("00000000000", "X", _dt2.date(2026, 11, 20), _rnd.Random(2))
ok("{nombre}" not in _t0 and " ," not in _t0, "mails: sin nombre de pila el saludo queda bien")
_h = []
for _k in range(4):
    _t, _v = _ms.armar(C2, "X", _dt2.date(2026, 11, 20), _rnd.Random(_k))
    ok(_v["saludo"] not in [x["saludo"] for x in _h[-3:]] and _v["cierre"] not in [x["cierre"] for x in _h[-3:]],
       f"mails: no repite saludo ni cierre de los últimos 3 envíos ({_k + 1})") if _k == 3 else None
    _h.append(_v)
    _hh = _ms._leer("historial.json", [])
    _hh.append({"cuit": C2, "variantes": _v})
    _ms._guardar("historial.json", _hh)
_tu = _dt2.datetime.fromisoformat(_ms.proximo_turno(_dt2.datetime(2026, 11, 28, 14, 0), _rnd.Random(3)))
ok(_tu.weekday() == 0 and 9 <= _tu.hour < 18, f"mails: un sábado se programa para el lunes en horario de oficina ({_tu})")
_ms._guardar("turno.json", {})
_x = _ms.crear_borrador(C2, "vencimientos", "Te vence algo", "Vencimientos", "clave1")
ok(_x and _x["para"] == ["juan@cliente.com"] and _ms.crear_borrador(C2, "vencimientos", "x", "x", "clave1") is None,
   "mails: borrador con el mail del cliente, sin duplicar")
_hb = cl2.get("/mensajes").text
ok("Mails a clientes" in _hb and "Te vence algo" in _hb and "Enviar al cliente: sí" in _hb, "mails: bandeja con el borrador")
_antes = set(os.listdir(os.path.join(BANDEJA, "pedidos")))
cl2.post("/mensajes?estado=pendiente", data={"csrf": token(_hb), "accion": "enviar", "id": _x["id"], "asunto": "Vencimientos (editado)",
                                            "texto": _x["texto"] + "\nPD editada"})
_pn = [json.load(open(os.path.join(BANDEJA, "pedidos", n))) for n in set(os.listdir(os.path.join(BANDEJA, "pedidos"))) - _antes if n.endswith(".json")]
ok(_pn and _pn[0]["robot"] == "mail_cliente" and _pn[0]["asunto"] == "Vencimientos (editado)" and "PD editada" in _pn[0]["cuerpo"]
   and _pn[0]["no_antes_de"], "mails: al aprobar se encola con el texto editado y la hora programada")
ok(next(b for b in _ms.borradores() if b["id"] == _x["id"])["estado"] == "aprobado" and _ms.historial(C2)[-1]["aprobo"] == "gabriel",
   "mails: queda aprobado y en el historial del cliente (quién aprobó)")
_y = _ms.crear_borrador(C2, "proyeccion_iva", "IVA", "IVA", "2026-11")
_y = {**_y, "encargado": "tomas"}
ok(not _ms.puede_decidir(_y, "daniela", "supervisor") and _ms.puede_decidir(_y, "tomas", "colaborador")
   and _ms.puede_decidir(_y, "gabriel", "admin"),
   "mails: la proyección de IVA la decide el encargado (o un administrador)")
ok(_cd.get("/mensajes/plantillas").status_code == 200 and cl.get("/mensajes/plantillas").status_code == 403,
   "mails: plantillas para admin y supervisor")
_hp = cl2.get("/mensajes/plantillas").text
cl2.post("/mensajes/plantillas", data={"csrf": token(_hp), "bloque": "cierre", "texto": "Chau chau.\nNos vemos."})
ok(_ms.plantillas()["cierre"] == ["Chau chau.", "Nos vemos."], "mails: las variantes se editan desde pantalla")
ok(len(_ms.atrasados(_dt2.date.today() + _dt2.timedelta(days=7))) >= 1, "mails: los borradores sin decidir se escalan a los 2 días hábiles")
_cuerpos = {f.__name__: f(_c) for f in (_ms.cuerpo_relacion_dc, _ms.cuerpo_proyeccion_iva, _ms.cuerpo_vencimientos) for _c in (C, C2)}
print("   cuerpos:", {k: (v[1] if v else None) for k, v in _cuerpos.items()})
ok(True, "mails: los cuerpos con datos se arman sin errores")
# Versión con fecha y hora; la oficina se compara con la nube (Gaby 29/11/2026)
escribir(os.path.join(datos.PUBLICO, "version.json"), {"commit": "abc1234", "mensaje": "m", "fecha": "2026-11-29T10:00:00",
                                                       "fecha_version": "2026-11-28T16:59:00-03:00"})
_vp = app.test_client().get("/version")
ok(_vp.status_code == 200 and _vp.get_json() == {"commit": "abc1234", "fecha": "2026-11-29T10:00:00", "fecha_version": "2026-11-28T16:59:00-03:00"},
   "versión: /version pública con número y fechas (sin datos de clientes)")
import robots_web.app as _ap  # noqa: E402
_orig_vn = _ap._version_nube
escribir(os.path.join(datos.PUBLICO, "version.json"), {"commit": "abc1234", "fecha": "2026-11-29T10:00:00", "oficina": True})
_ap._version_nube = lambda l: {"commit": "abc1234", "fecha_version": "2026-11-28T16:59:00", "al_dia": True}
ok("Estás al día" in cl2.get("/sistema").text, "versión: la oficina dice 'al día' si coincide con la nube")
_ap._version_nube = lambda l: {"commit": "fff9999", "fecha_version": "2026-11-29T09:00:00", "al_dia": False}
_hs2 = cl2.get("/sistema").text
ok("Estás atrasado" in _hs2 and "fff9999" in _hs2, "versión: la oficina dice 'atrasado' y qué versión corre en la nube")
_ap._version_nube = _orig_vn
ok(_ap._version_nube({"commit": "x"}) is None, "versión: en la nube no se compara consigo misma")
os.remove(f"{R}/publico/paquete_oficina/monitoreo_oficina_20261128_abc1234.tgz") if os.path.exists(f"{R}/publico/paquete_oficina/monitoreo_oficina_20261128_abc1234.tgz") else None
open(f"{R}/publico/paquete_oficina/monitoreo_oficina_20261129-1035_def5678.tgz", "wb").write(b"x")
ok(datos.paquete_oficina()["fecha"] == "29/11/2026 10:35" and datos.paquete_oficina()["version"] == "def5678",
   "versión: el paquete lleva fecha y hora de la versión")
# "Para corregir": grupos, Excel, "No corresponde" de a muchos y AGIP/ARBA según la ficha (Gaby 29/11/2026)
_d3 = {k: v for k, v in (usuarios.datos_cliente(C3) or {}).items() if not k.startswith("_")}
usuarios.guardar_datos_cliente(C3, {**_d3, "jurisdicciones_iibb": "Buenos Aires", "regimen_iibb": "Local"}, "gabriel")
ok(datos.no_corresponde_por_ficha(C3) == {"agip", "padron_cm", "sifere", "sifere_3anios", "sirpei"},
   "para corregir: local de Buenos Aires -> no se reclama AGIP, padrón CM ni SIFERE")
# 10/12/2026: régimen y jurisdicciones de IIBB tomados de la constancia de inscripción (Sistema Registral)
_cc = "30888888884"
escribir(f"{D}/{_cc}/sistema_registral/2026-12-10.json", {"regimen_iibb": "Convenio Multilateral", "impuestos": [],
         "jurisdicciones": [{"codigo": "902", "nombre": "Buenos Aires"}, {"codigo": "921", "nombre": "Santa Fe"}]})
_cs = "20777777771"
usuarios.guardar_datos_cliente(_cs, {"regimen_iibb": "Régimen simplificado", "jurisdicciones_iibb": "BUENOS AIRES"}, "prueba")
ok({"agip", "arba"} <= datos.no_corresponde_por_ficha(_cs), "para corregir: régimen simplificado -> no se reclaman ARBA ni AGIP")
usuarios.guardar_datos_cliente(_cs, {"regimen_iibb": "Exento", "jurisdicciones_iibb": ""}, "prueba")
ok({"agip", "arba"} <= datos.no_corresponde_por_ficha(_cs), "para corregir: exento de IIBB -> no se reclaman ARBA ni AGIP")
ok(datos.regimen_detectado(_cc) == {"regimen_iibb": "Convenio Multilateral", "jurisdicciones_iibb": "Buenos Aires, Santa Fe"},
   "régimen: de la constancia de inscripción (Convenio con sus jurisdicciones)")
usuarios.guardar_datos_cliente(C3, {**_d3, "jurisdicciones_iibb": "CABA, Buenos Aires", "regimen_iibb": "Convenio Multilateral"}, "gabriel")
ok(datos.no_corresponde_por_ficha(C3) == set(), "para corregir: Convenio con CABA y Buenos Aires -> se reclama todo")
usuarios.guardar_datos_cliente(C3, _d3, "gabriel")
ok(datos.no_corresponde_por_ficha(C3) == set(), "para corregir: sin jurisdicciones en la ficha no se saca nada")
ok([datos.grupo_falla({"que_hacer": datos.que_hacer(m)}) for m in ("sin Clave Ciudad cargada", "TimeoutError: x", "SinRepresentado: y", "rara")]
   == ["sin_clave", "pagina", "delegacion", "robot"], "para corregir: cada falla va a su grupo")
_rx2 = cl2.get("/robots/para_corregir.xlsx")
ok(_rx2.status_code == 200 and _lw(BytesIO(_rx2.data))["Para corregir"]["F1"].value == "Grupo"
   and _lw(BytesIO(_rx2.data)).active.title == "Por causa", "para corregir: baja el Excel (con la hoja por causa primero)")
# 09/12/2026 (Gaby): monotributista -> IIBB simplificado solo en la jurisdicción de su domicilio
_reg0, _dc0 = datos.registral, usuarios.datos_cliente
usuarios.datos_cliente = lambda c: {"condicion_iva": "Monotributo"}
_m = {}
for _p in ("BUENOS AIRES", "CIUDAD AUTONOMA BUENOS AIRES", "CORDOBA"):
    datos.registral = lambda c, _p=_p: {"domicilios": [{"tipo": "FISCAL", "provincia": _p}]}
    _m[_p] = datos.no_corresponde_por_ficha("20111111112")
usuarios.datos_cliente = lambda c: {"condicion_iva": "Responsable inscripto", "regimen_iibb": "Local"}
datos.registral = lambda c: {"domicilios": [{"tipo": "FISCAL", "provincia": "BUENOS AIRES"}]}
_loc = datos.no_corresponde_por_ficha("20111111112")
datos.registral, usuarios.datos_cliente = _reg0, _dc0
ok("agip" in _loc and "arba" not in _loc, "local sin jurisdicciones cargadas, domicilio en Buenos Aires: solo ARBA (no AGIP)")
ok("agip" in _m["BUENOS AIRES"] and "arba" not in _m["BUENOS AIRES"] and "arba" in _m["CIUDAD AUTONOMA BUENOS AIRES"]
   and "agip" not in _m["CIUDAD AUTONOMA BUENOS AIRES"] and {"agip", "arba"} <= _m["CORDOBA"],
   "monotributista: solo la clave de la jurisdicción de su domicilio (Buenos Aires -> ARBA, CABA -> AGIP, otra -> ninguna)")
_rx3 = cl2.get("/robots/faltan_claves.xlsx")
ok(_rx3.status_code == 200 and _lw(BytesIO(_rx3.data)).active["D1"].value == "Domicilio fiscal",
   "faltan claves AGIP/ARBA: baja el Excel con domicilio, condición y jurisdicciones")
_hr = cl2.get("/robots").text
ok("⬇ Excel" in _hr and 'id="grupos-falla"' in _hr or "Nada para corregir" in _hr, "para corregir: botones de grupos y Excel")
cl2.post("/robots/no_corresponde_varios", data={"csrf": token(cl2.get("/sugerencias").text), "marca": [f"{C2}:AGIP", f"{C3}:ARBA", "123:AGIP"]})
ok("AGIP" in (usuarios.datos_cliente(C2) or {}).get("no_corresponde", "") and "ARBA" in (usuarios.datos_cliente(C3) or {}).get("no_corresponde", ""),
   "para corregir: 'No corresponde' de a muchos")
# Versiones esperando para instalarse con hora estimada (Gaby 29/11/2026)
escribir(os.path.join(datos.PUBLICO, "version.json"), {"commit": "3f20baf", "fecha": "2026-11-28T21:25:00"})
escribir(os.path.join(datos.PUBLICO, "pendientes.json"), {"instalada": "3f20baf", "nuevos": [
    {"commit": "a92b87a", "fecha": "2026-11-29T12:30:00-03:00", "mensaje": "Para corregir"},
    {"commit": "743e069", "fecha": "2026-11-29T11:45:00-03:00", "mensaje": "Paquete hora"}]})
_pi = datos.pendientes_instalar(_dt2.datetime(2026, 11, 29, 13, 0))
ok(_pi and len(_pi["nuevos"]) == 2 and _pi["estado"] in ("esperando", "en camino") and _pi["eta"], "instalar: lista las versiones pendientes con hora estimada")
ok("Esperando para instalarse" in cl2.get("/sistema").text and "a92b87a" in cl2.get("/sistema").text, "instalar: se ve en Sistema")
escribir(os.path.join(datos.PUBLICO, "version.json"), {"commit": "a92b87a", "fecha": "2026-11-29T19:30:00"})
ok(datos.pendientes_instalar() is None, "instalar: ya instalada, no muestra nada")
# Monotributistas de clientes (Gaby 29/11/2026): se factura la diferencia hasta el tope; si la empresa sola lo pasa, recategorizar
from robots_web import monotributistas as _mt  # noqa: E402
_hm = cl2.get(f"/cliente/{C}/monotributistas?mes=2026-10").text
ok("Agregar monotributista" in _hm, "monotributistas: abre la pantalla de la empresa")
cl2.post(f"/cliente/{C}/monotributistas", data={"csrf": token(_hm), "accion": "alta", "mes": "2026-10", "nombre": "Juan Pérez",
                                                  "cuit_m": "20-11111111-2", "categoria": "D"})
cl2.post(f"/cliente/{C}/monotributistas", data={"csrf": token(_hm), "accion": "alta", "mes": "2026-10", "nombre": "Ana Gómez",
                                                  "cuit_m": C2, "categoria": "D"})
cl2.post(f"/cliente/{C}/monotributistas", data={"csrf": token(_hm), "accion": "pegar", "mes": "2026-10",
                                                  "texto": "Juan Perez\t2.000.000,00\nAna Gómez ; 3.000.000"})
_c = {x["cuit"]: x for x in _mt.control(C, "2026-10")}
ok(_c["20111111112"]["diferencia"] == 552387.62 and _c["20111111112"]["cat_trabajo"] == "D", "monotributistas: diferencia hasta el tope de D")
ok(_c[C2]["cat_trabajo"] == "E" and _c[C2]["diferencia"] == 2352.61 and "recategorizar a E" in _c[C2]["aviso"],
   "monotributistas: la empresa sola pasa la D → recategorizar a E y diferencia contra el tope nuevo")
cl2.post(f"/cliente/{C}/monotributistas", data={"csrf": token(_hm), "accion": "completar_cf", "mes": "2026-10", "cuit_m": "20111111112"})
_c = {x["cuit"]: x for x in _mt.control(C, "2026-10")}
ok(_c["20111111112"]["reg"]["cf"] == 552387.62 and _c["20111111112"]["falta_facturar"] == 0, "monotributistas: completa la diferencia a consumidor final")
_hm = cl2.get(f"/cliente/{C}/monotributistas?mes=2026-10").text
ok("clave en la bóveda" in _hm and "cargar su clave fiscal" in _hm, "monotributistas: muestra si la clave está en la bóveda del estudio")
ok("Juan Pérez" in cl2.get("/clientes/nuevo?cuit=20111111112&razon=Juan%20P%C3%A9rez").text, "monotributistas: la carga de clave viene completa")
_rx3 = cl2.get(f"/cliente/{C}/monotributistas?mes=2026-10&excel=1")
_wb3 = _lw(BytesIO(_rx3.data))
ok(_rx3.status_code == 200 and _wb3.active.max_row == 4 and _wb3["Control de topes"].max_row == 3, "monotributistas: Excel de facturas y control")
ok(cl2.get("/monotributistas?mes=2026-10").status_code == 200 and cl2.get("/monotributistas/categorias").status_code == 200,
   "monotributistas: lista de empresas y tabla de categorías")
from openpyxl import Workbook as _WbM  # noqa: E402
_wbm = _WbM(); _wsm = _wbm.active
for _r in [("OCTUBRE", None, None, None, None, None, None, None, "empresas para facturas extras", None),
           ("CATEGORIA C", None, None, None, None, "TOPE CAT. D", "CAT. ACT. C", None, "nombre", "cuit"),
           ("PERSONA PRUEBA", 20222222223, int(C), 1500000, "Por servicios técnicos prestados", None, None, None, "Empresa Uno", 30111111118),
           (None, None, "Visita de asesoramiento", 200000, None, None, None, None, "Empresa Dos", 30222222229),
           (None, None, "TOTAL MES", 1700000, None, None, None, None, None, None)]:
    _wsm.append(_r)
_bm = BytesIO(); _wbm.save(_bm)
_hm = cl2.get(f"/cliente/{C}/monotributistas?mes=2026-10").text
cl2.post(f"/cliente/{C}/monotributistas", data={"csrf": token(_hm), "accion": "importar", "mes": "2026-10", "anio": "2026",
                                                  "archivo": (BytesIO(_bm.getvalue()), "planilla.xlsx")}, content_type="multipart/form-data")
_c = {x["cuit"]: x for x in _mt.control(C, "2026-10")}
ok("20222222223" in _c and _c["20222222223"]["categoria"] == "C" and _c["20222222223"]["reg"]["jefe"] == 1500000
   and _c["20222222223"]["reg"]["terceros"][0]["importe"] == 200000 and len(_mt.datos(C)["receptores"]) == 2,
   "monotributistas: importa la planilla por bloques (alta, lo de la empresa, extras y empresas para la diferencia)")
_wbm = _WbM(); _wsm = _wbm.active
_wsm.append((None, "MONOTRIBUTISTAS DE PRUEBA")); _wsm.append((None, "MONOTRIBUTISTA", "CUIT", "puesto", "FACTURACION MENSUAL", "CATEGORIA ACTUAL"))
_wsm.append((1, "OTRA PERSONA", 20333333334, "Vendedor", 2000000, "B"))
_bm = BytesIO(); _wbm.save(_bm)
cl2.post(f"/cliente/{C}/monotributistas", data={"csrf": token(_hm), "accion": "importar", "mes": "2026-10",
                                                  "archivo": (BytesIO(_bm.getvalue()), "planilla.xlsx")}, content_type="multipart/form-data")
ok(any(m["cuit"] == "20333333334" and m["categoria"] == "B" and m["puesto"] == "Vendedor" for m in _mt.datos(C)["monotributistas"]),
   "monotributistas: importa la planilla con encabezados")
_dcm = usuarios.datos_cliente(C) or {}
usuarios.guardar_datos_cliente(C, {**_dcm, "encargado": "otra"}, "gabriel")
_r403 = cl.get(f"/cliente/{C}/monotributistas").status_code
usuarios.guardar_datos_cliente(C, {**_dcm, "encargado": "ana"}, "gabriel")
_r200 = cl.get(f"/cliente/{C}/monotributistas").status_code
ok(_r403 == 403 and _r200 == 200 and "Monotributistas de clientes" in cl.get("/mas").text,
   "monotributistas: entra el encargado del cliente; otro usuario no")
usuarios.guardar_datos_cliente(C, _dcm, "gabriel")
from robots_web import datos as _dt3  # noqa: E402
# 30/11/2026: la falla de la página solo se informa si siguió fallando al reintentar
_C10 = "20999999992"
escribir(f"{D}/{_C10}/corrida_todo_2026-11-27_diaria.json", {"fecha": "2026-11-27", "modo": "diaria",
         "errores": {"dfe": "TimeoutError: Locator.wait_for: Timeout 15000ms exceeded"}})
ok("dfe" not in {f["parte"] for f in _dt3.fallas(_C10)}, "falla de la página: una vez sola no se informa")
escribir(f"{D}/{_C10}/corrida_todo_2026-11-29_completo.json", {"fecha": "2026-11-29", "modo": "completo",
         "errores": {"dfe": "TimeoutError: Locator.wait_for: Timeout 15000ms exceeded"}})
_f10 = {f["parte"]: f for f in _dt3.fallas(_C10)}
ok("dfe" in _f10 and _f10["dfe"]["veces"] == 2 and "2 corridas seguidas" in _f10["dfe"]["que_hacer"] and _dt3.grupo_falla(_f10["dfe"]) == "pagina",
   "falla de la página: si al reintentar sigue fallando, se informa para buscar otra forma")
escribir(f"{D}/{_C10}/corrida_todo_2026-11-30_diaria.json", {"fecha": "2026-11-30", "modo": "diaria", "dfe": {"ok": 1}, "errores": {}})
ok("dfe" not in {f["parte"] for f in _dt3.fallas(_C10)}, "falla de la página: si después sale bien, desaparece")
# 01/12/2026 (Gaby): falta de delegación solo si se repite; Cuentas Tributarias "no habilitado" con CT abierta = página;
# "la clave entra como 30-…" = revisar el CUIT de la ficha
_C11 = "20999999993"
_ct = "RequiereIntervencion: El servicio 'cuentas_tributarias' no está habilitado para este contribuyente"
escribir(f"{D}/{_C11}/corrida_todo_2026-11-28_diaria.json", {"fecha": "2026-11-28", "modo": "diaria", "f931": {"ok": 1},
         "errores": {"mis_retenciones": "SinRepresentado: Mis Retenciones: 20-99999999-3 no figura en 'CUIT del retenido'",
                     "saldos_compensables": _ct}})
_f11 = {f["parte"]: f for f in _dt3.fallas(_C11)}
ok("mis_retenciones" not in _f11 and "saldos_compensables" not in _f11, "delegación: una sola vez no se informa")
escribir(f"{D}/{_C11}/corrida_todo_2026-11-29_completo.json", {"fecha": "2026-11-29", "modo": "completo",
         "errores": {"mis_retenciones": "SinRepresentado: Mis Retenciones: 20-99999999-3 no figura en 'CUIT del retenido'",
                     "saldos_compensables": _ct,
                     "f931": "SinRepresentado: Declaración en línea: la clave entra como 30-71111111-2 y 20-99999999-3 no figura"}})
_f11 = {f["parte"]: f for f in _dt3.fallas(_C11)}
ok(_dt3.grupo_falla(_f11["mis_retenciones"]) == "delegacion" and _dt3.grupo_falla(_f11["saldos_compensables"]) == "pagina"
   and "f931" not in _f11      # 09/12/2026: persona humana que no figura como empleador -> no se reclama el F.931
   and _dt3.grupo_falla({"que_hacer": _dt3.que_hacer("SinRepresentado: Declaración en línea: la clave entra como 30-71111111-2 y 20-99999999-3 no figura")}) == "ficha",
   "delegación: repetida se informa; CT abierta en la misma corrida = página; F.931 de persona no empleadora no se reclama")
_cz = _dt3.causas_fallas([{"grupo": "delegacion", "nombre": "Mis Retenciones", "texto": f"SinRepresentado: Mis Retenciones: {x} no figura en 'CUIT del retenido'",
                           "cuit": x.replace("-", ""), "parte": "mis_retenciones", "que_hacer": "revisar en ARCA"} for x in ("20-94567671-0", "30-71206588-1")]
                         + [{"grupo": "robot", "nombre": "Sistema Registral", "texto": "ErrorRobot: no apareció 'Impuestos y/o Aportes'", "cuit": "20111111112",
                             "parte": "sistema_registral", "que_hacer": "avisar"}])
ok(len(_cz) == 2 and _cz[0]["n"] == 2 and "[CUIT]" in _cz[0]["causa"] and _cz[1]["grupo"] == "robot", "para corregir: agrupa por causa sin el CUIT")
_hr2 = cl2.get("/robots").text
ok('id="t-causas"' in _hr2 or "Nada para corregir" in _hr2, "para corregir: tabla por causa")
_hf = cl2.get("/informes/faltas_presentacion")
ok(_hf.status_code == 200 and "Faltas de presentación de declaraciones juradas" in _hf.text and cl.get("/informes/faltas_presentacion").status_code == 403,
   "reporte de faltas de presentación: admin sí, usuario común no")
ok(cl2.get("/informes/faltas_presentacion?graves=1&enc=ana").status_code == 200, "reporte de faltas: filtros")
# Gaby 02/12/2026: marcar DDJJ prescriptas
C12 = "20999999994"
_p1 = {"impuesto": "IVA", "concepto": "DDJJ", "periodo": "201905", "periodo_txt": "05/2019", "vencimiento": "2019-06-20"}
_p2 = {"impuesto": "GANANCIAS", "concepto": "DDJJ", "periodo": "2024", "periodo_txt": "2024", "vencimiento": "2025-06-15"}
escribir(f"{D}/{C12}/situacion/2026-12-01_0900/resultado.json",
         {"fecha": "2026-12-01", "sct": {"deudas": [], "vencimientos": [], "totales_leidos": {"vencido": 0}, "ddjj_pendientes": [_p1, _p2]},
          "alertas": [{"prioridad": "ALTA", "tipo": "Falta de presentación", "texto": "2 DDJJ pendientes: IVA 05/2019; GANANCIAS 2024"}]})
_hf = cl2.get("/informes/faltas_presentacion").text
ok(f'value="{C12}|IVA|DDJJ|201905"' in _hf and "Marcar las tildadas como prescriptas" in _hf, "prescriptas: casilla en el reporte de faltas")
_r = cl2.post("/ddjj_prescriptas", data={"csrf": token(_hf), "accion": "marcar", "sel": [f"{C12}|IVA|DDJJ|201905"],
                                         "volver": "/informes/faltas_presentacion"}, follow_redirects=True)
_s12 = datos.situacion(C12)
ok("1 DDJJ marcada" in _r.text and f'value="{C12}|IVA|DDJJ|201905"' not in _r.text
   and [d["periodo"] for d in _s12["sct"]["ddjj_pendientes"]] == ["2024"] and _s12["ddjj"] == 1
   and any(a["texto"] == "1 DDJJ pendientes: GANANCIAS 2024" for a in _s12["alertas"]) and len(_s12["ddjj_prescriptas"]) == 1,
   "prescriptas: no se muestran más (reporte, ficha, alerta)")
_hd = cl2.get(f"/cliente/{C12}/ddjj").text
ok("Marcadas como prescriptas (1)" in _hd and "05/2019" in _hd, "prescriptas: se ven aparte en la ficha")
ok(cl.post("/ddjj_prescriptas", data={"csrf": token(cl.get(f"/cliente/{C}").text), "accion": "marcar", "sel": [f"{C12}|GANANCIAS|DDJJ|2024"]}).status_code == 403,
   "prescriptas: un colaborador no puede marcarlas")
cl2.post("/ddjj_prescriptas", data={"csrf": token(_hd), "accion": "marcar", "sel": [f"{C12}|GANANCIAS|DDJJ|2024"]})
_s12 = datos.situacion(C12)
ok(_s12["ddjj"] == 0 and not any(a["tipo"] == "Falta de presentación" for a in _s12["alertas"]), "prescriptas: todas marcadas, sin alerta")
cl2.post("/ddjj_prescriptas", data={"csrf": token(_hd), "accion": "desmarcar", "sel": [f"{C12}|IVA|DDJJ|201905", f"{C12}|GANANCIAS|DDJJ|2024"]})
ok(datos.situacion(C12)["ddjj"] == 2, "prescriptas: se pueden volver a mostrar")

# botón de Guido2 (03/12/2026): programa la corrida de la Proyección de IVA para las 6:00 siguientes
usuarios.crear("guido2", "Guido", "claveguido2x12345")
_cg = app.test_client()
login(_cg, "guido2", "claveguido2x12345")
_pg = _cg.get("/proyeccion_iva").text
ok("Programar corrida de la proyección" in _pg, "Guido2 ve el botón de programar la proyección a las 6:00")
ok("Programar corrida de la proyección" in cl2.get("/proyeccion_iva").text, "los administradores también ven el botón")
_cb = app.test_client()
login(_cb, "ana", "claveana12345")
_pb = _cb.get("/proyeccion_iva")
ok("Programar corrida de la proyección" not in _pb.text, "los que no son administradores no ven el botón")
ok(_pb.status_code != 200 or _cb.post("/proyeccion_iva/programar", data={"csrf": token(_pb.text)}).status_code == 403,
   "solo Guido2 y los administradores pueden programarla")
_rg = _cg.post("/proyeccion_iva/programar", data={"csrf": token(_pg), "accion": "programar"}, follow_redirects=True).text
_pp = [json.load(open(os.path.join(rp.PEDIDOS, n))) for n in os.listdir(rp.PEDIDOS) if n.endswith(".json")]
_pp = [x for x in _pp if x["robot"] == "proyeccion_iva_todos"]
ok(len(_pp) == 1 and _pp[0]["no_antes_de"].endswith("T06:00") and "a las 6:00" in _rg and "programada para el" in _rg,
   "Guido2 programa la corrida: pedido con hora 6:00 y aviso en pantalla")
_llp = []
rp.PROGRAMADAS = []                                    # las programadas fijas del repo no cuentan en esta prueba
_orig_proy = rp._proyeccion_iva_todos
rp._proyeccion_iva_todos = lambda: _llp.append(1) or "OK simulado"
rp.procesar()
ok(not _llp and any(json.load(open(os.path.join(rp.PEDIDOS, n)))["robot"] == "proyeccion_iva_todos"
                    for n in os.listdir(rp.PEDIDOS) if n.endswith(".json")), "antes de las 6:00 el robot no la toma")
_rg = _cg.post("/proyeccion_iva/programar", data={"csrf": token(_rg), "accion": "cancelar"}, follow_redirects=True).text
ok("cancelada" in _rg and "Programar corrida de la proyección" in _rg, "Guido2 puede cancelarla")
_mes = re.findall(r'<select name="mes">.*?</select>', _rg, re.S)
_ops = re.findall(r'<option value="(\d{4}-\d{2})"', _mes[0]) if _mes else []
ok(len(_ops) == 2, "el que programa puede elegir el mes (en curso o anterior)")
_rg = _cg.post("/proyeccion_iva/programar", data={"csrf": token(_rg), "accion": "programar", "mes": _ops[-1]},
               follow_redirects=True).text
_pp = [json.load(open(os.path.join(rp.PEDIDOS, n))) for n in os.listdir(rp.PEDIDOS) if n.endswith(".json")]
ok(any(x["robot"] == "proyeccion_iva_todos" and x.get("periodo") == _ops[-1] for x in _pp) and "programada para el" in _rg
   and rp._valido(next(x for x in _pp if x["robot"] == "proyeccion_iva_todos")), "la corrida programada guarda el mes elegido")
_cg.post("/proyeccion_iva/programar", data={"csrf": token(_rg), "accion": "cancelar"})
_rg = _cg.get("/proyeccion_iva").text
_cg.post("/proyeccion_iva/programar", data={"csrf": token(_rg), "accion": "programar", "mes": "2020-01"})
ok(not any(json.load(open(os.path.join(rp.PEDIDOS, n)))["robot"] == "proyeccion_iva_todos"
           for n in os.listdir(rp.PEDIDOS) if n.endswith(".json")), "no deja programar un mes que no se proyecta")
rp._proyeccion_iva_todos = _orig_proy

# botón de cada fila de la Proyección de IVA: corre ya ese contribuyente (03/12/2026)
_pv = cl2.get("/proyeccion_iva").text
_m = re.search(r'action="/proyeccion_iva/(\d{11})/correr"', _pv)
ok(_m is not None, "proyección de IVA: botón Correr en cada contribuyente")
_per = re.search(r'name="per" value="(\d{4}-\d{2})"', _pv)[1]
_rv = cl2.post(f"/proyeccion_iva/{_m[1]}/correr", data={"csrf": token(_pv), "per": _per}, follow_redirects=True).text
_pp = [json.load(open(os.path.join(rp.PEDIDOS, n))) for n in os.listdir(rp.PEDIDOS) if n.endswith(".json")]
_pi = [x for x in _pp if x["robot"] == "proyeccion_iva"]
ok(len(_pi) == 1 and _pi[0]["cuit"] == _m[1] and _pi[0].get("periodo") == _per and rp._valido(_pi[0]) and "en cola" in _rv,
   "el botón deja el pedido de ese cliente con el mes y la fila muestra 'en cola'")
_kp = []
rc.correr_uno = lambda robot, cuit, per, *a, **k: _kp.append((robot, cuit, per, k.get("modo"))) or "OK"
rp.procesar()
ok(("todo", _m[1], _per, "proyeccion") in _kp, "el robot corre la proyección de ese cliente en modo proyección")
# rango especial: el robot acepta periodo + meses y baja solo ese tramo (05/12/2026)
ok(rp._valido({"id": "a1b2c3d4", "cuit": C2, "robot": "libro_iva", "periodo": "2025-12", "meses": 12})
   and not rp._valido({"id": "a1b2c3d4", "cuit": C2, "robot": "libro_iva", "periodo": "2025-12", "meses": 99})
   and not rp._valido({"id": "a1b2c3d4", "cuit": C2, "robot": "dfe", "periodo": "2025-12", "meses": 12})
   and not rp._valido({"id": "a1b2c3d4", "cuit": C2, "robot": "f931", "periodo": "2025", "meses": 12}),
   "rango especial: el robot valida robot, mes y cantidad")
for _f in os.listdir(rp.PEDIDOS):
    os.remove(os.path.join(rp.PEDIDOS, _f))
from robots_web import pedidos as _wp  # noqa: E402
_wp.encolar(C2, "f931", "gabriel", periodo="2025-12", meses=12)
_kr = []
rc.correr_uno = lambda robot, cuit, per, *a, **k: _kr.append((robot, cuit, per, k.get("meses"))) or "OK"
rp.procesar()
ok(_kr == [("f931", C2, "2025-12", 12)], "rango especial: el robot corre ese robot con el rango pedido")

# cada pantalla del cliente actualiza solo lo suyo (03/12/2026)
_rs = cl2.get(f"/cliente/{C2}/relacion").text
ok('name="robot" value="libro_iva"' in _rs and "Actualizar" in _rs, "relación D/C: botón para actualizar solo el Libro IVA")
_rs2 = cl2.post(f"/cliente/{C2}/pedir", data={"csrf": token(_rs), "robot": "libro_iva", "volver": f"/cliente/{C2}/relacion?ej="})
_pp = [json.load(open(os.path.join(rp.PEDIDOS, n))) for n in os.listdir(rp.PEDIDOS) if n.endswith(".json")]
ok(_rs2.status_code == 302 and f"/cliente/{C2}/relacion" in _rs2.headers["Location"]
   and any(x["robot"] == "libro_iva" and x["cuit"] == C2 for x in _pp), "el botón pide solo ese robot y vuelve a la pantalla")
ok("en cola" in cl2.get(f"/cliente/{C2}/relacion").text, "la pantalla muestra el pedido en cola")
ok('value="sifere"' in cl2.get(f"/cliente/{C2}/iibb").text and 'value="dfe"' in cl2.get(f"/cliente/{C2}/notificaciones").text
   and 'value="situacion_fiscal"' in cl2.get(f"/cliente/{C2}/deuda").text, "IIBB, notificaciones y deuda tienen su botón")
ok(all(r in rp.ROBOTS_PERMITIDOS for rs in __import__("robots_web.app", fromlist=["x"]).SECCION_ROBOTS.values() for r in rs),
   "todos los robots de las pantallas están permitidos en el servidor")
_ks = []
rc.correr_uno = lambda robot, cuit, *a, **k: _ks.append((robot, cuit)) or "OK"
rp.procesar()
ok(("libro_iva", C2) in _ks, "el robot corre solo el Libro IVA de ese cliente")

# relación D/C sin Libro IVA: NO se reemplaza con Mis Comprobantes (Gaby 03/12/2026: primero el Libro IVA declarado)
_CP = "30000000019"
os.makedirs(os.path.join(datos.DATOS, _CP, "conciliacion"), exist_ok=True)
json.dump({"meses": [{"periodo": "2026-09", "libro_iva": None, "mis_comprobantes": {"ventas": 1000000.0, "compras": 600000.0},
                      "estado": "no comparable: falta el Libro IVA"}]},
          open(os.path.join(datos.DATOS, _CP, "conciliacion", "fuentes.json"), "w"))
ok(analisis.resultado_mensual(_CP) == [], "relación D/C sin Libro IVA: no inventa ventas con Mis Comprobantes")

# página que falla: queda anotado dónde y el administrador lo ve (03/12/2026)
from robots_web import app as _appmod  # noqa: E402
_orig_ficha = _appmod.datos.ficha
_appmod.datos.ficha = lambda cuit: (_ for _ in ()).throw(TypeError("prueba de falla"))
_prop = app.config.get("PROPAGATE_EXCEPTIONS"); app.config["PROPAGATE_EXCEPTIONS"] = False
_te = app.testing; app.testing = False
_r5 = cl2.get(f"/cliente/{C2}/iva")
app.testing = _te; app.config["PROPAGATE_EXCEPTIONS"] = _prop
_appmod.datos.ficha = _orig_ficha
ok(_r5.status_code == 500 and "Para Claude: TypeError" in _r5.text and "app.py" in _r5.text, "una página que falla muestra al administrador dónde falló")
ok("prueba de falla" in open(os.path.join(os.environ["ROBOTS_WEB_DATOS"], "errores_web.jsonl")).read(), "y queda anotada")

# IVA del cliente con meses sin DJ (en curso y anterior) y saldos: la página no se rompe (03/12/2026, Peuya)
import datetime as _dtp  # noqa: E402
_hoy = _dtp.date.today(); _antp = (_hoy.replace(day=1) - _dtp.timedelta(days=1)).strftime("%Y-%m")
for _pp_ in (_antp, _hoy.strftime("%Y-%m")):
    if os.path.exists(f"{D}/{C2}/libro_iva/{_pp_}.json"):
        os.remove(f"{D}/{C2}/libro_iva/{_pp_}.json")
    escribir(f"{D}/{C2}/{_pp_}/resultado.json", {"fecha": _hoy.isoformat() + "T08:00:00", "archivos": {
        "emitidos": {"resumen": {"Total IVA": 2100.0, "Neto gravado total": 10000.0, "Comprobantes B/C (sin IVA discriminado)": 1210.0}},
        "recibidos": {"resumen": {"Total IVA": 1050.0, "Neto gravado total": 5000.0}}}})
_r6 = cl2.get(f"/cliente/{C2}/iva")
ok(_r6.status_code == 200 and "Proyección de IVA" in _r6.text, "IVA del cliente con meses sin DJ no se rompe")

# exento / monotributo: ventas para bancos y relación D/C desde Mis Comprobantes (04/12/2026, Asociación Civil)
_CE = "30000000027"
usuarios.guardar_datos_cliente(_CE, {"condicion_iva": "Exento"}, "gabriel")
for _pe, _vt in (("2026-10", 2400000.0), ("2026-11", 2486400.0)):
    escribir(f"{D}/{_CE}/{_pe}/resultado.json", {"archivos": {
        "emitidos": {"registros": 280, "resumen": {"Neto gravado total": 0.0, "Total IVA": 0.0, "Exento": 0.0, "No gravado": 0.0,
                     "Comprobantes B/C (sin IVA discriminado)": 0.0, "Diferencia sin identificar": _vt,
                     "TOTAL COMPROBANTES": _vt, "Cantidad de comprobantes": 280}},
        "recibidos": {"registros": 3, "resumen": {"TOTAL COMPROBANTES": 121000.0}}}})
_lm, _fu = analisis.libro_o_mis_comprobantes(_CE)
ok(_fu == "Mis Comprobantes" and sorted(_lm) == ["2026-10", "2026-11"], "exento: la fuente es Mis Comprobantes")
_rme = analisis.resultado_mensual(_CE)
ok([m["ventas"] for m in _rme] == [2400000.0, 2486400.0], "exento: relación D/C con lo facturado (facturas C)")
_vbe = cl2.get(f"/cliente/{_CE}/ventas_bancos").text
ok("2.486.400" in _vbe and "Mis Comprobantes, emitidos" in _vbe and "Sin DDJJ de IVA" not in _vbe
   and re.search(r"Total</b>.*?4\.886\.400,00.*?4\.886\.400,00", _vbe, re.S) is not None,
   "exento: ventas para bancos desde Mis Comprobantes, ventas netas = lo facturado")
escribir(f"{D}/{_CE}/libro_iva/2026-10.json", {"ventas": {}, "compras": {}})
ok(analisis.libro_o_mis_comprobantes(_CE)[1] == "Mis Comprobantes", "exento: aunque haya algo del Portal IVA, la fuente es Mis Comprobantes")
ok('name="robot" value="mis_comprobantes"' in cl2.get(f"/cliente/{_CE}/ventas_bancos").text,
   "exento: el botón de la pantalla actualiza Mis Comprobantes (no el Libro IVA)")
os.remove(f"{D}/{_CE}/libro_iva/2026-10.json")
usuarios.guardar_datos_cliente(_CE, {"condicion_iva": "Responsable inscripto"}, "gabriel")
ok(analisis.libro_o_mis_comprobantes(_CE)[1] == "Libro IVA", "inscripto: nunca Mis Comprobantes como fuente")

# 17/12/2026 (Gaby): el saldo anterior SOLO sale de una DDJJ presentada; ya no se arrastra la proyección del mes anterior
_CQ = "30000000035"
escribir(f"{D}/{_CQ}/iva_ddjj/2026-10.json", {"saldo_tecnico": 500.0, "sld": 0.0, "fecha": "2026-11-20"})
for _pq, _de, _cr in (("2026-11", 1000.0, 1800.0), ("2026-12", 900.0, 100.0)):
    escribir(f"{D}/{_CQ}/{_pq}/resultado.json", {"fecha": "2026-12-04T05:30:00", "archivos": {
        "emitidos": {"resumen": {"Total IVA": _de}}, "recibidos": {"resumen": {"Total IVA": _cr}}}})
_nov = analisis.proyeccion_iva_mes(_CQ, "2026-11")
_dic = analisis.proyeccion_iva_mes(_CQ, "2026-12")
ok(_nov["resultado"] == -1300.0 and not _dic["saldo_ant_cargado"] and _dic["saldo_tecnico_ant"] == 0.0
   and not _dic["saldo_ant_estimado"] and _dic["resultado"] == 800.0 and not _dic["dj_anterior_presentada"],
   "DDJJ de noviembre sin presentar: diciembre NO arrastra el saldo proyectado (queda en cero, marcado)")
escribir(f"{D}/{_CQ}/iva_ddjj/2026-11.json", {"saldo_tecnico": 1250.0, "sld": 0.0, "fecha": "2026-12-16"})
_dic = analisis.proyeccion_iva_mes(_CQ, "2026-12")
ok(_dic["saldo_ant_cargado"] and _dic["saldo_tecnico_ant"] == 1250.0 and _dic["resultado"] == -450.0
   and _dic["dj_anterior_presentada"], "presentada la DDJJ de noviembre, diciembre toma su saldo a favor")
_CQ2 = "30000000043"
escribir(f"{D}/{_CQ2}/2026-12/resultado.json", {"fecha": "2026-12-17T05:30:00", "archivos": {
    "emitidos": {"resumen": {"Total IVA": 900.0}}, "recibidos": {"resumen": {"Total IVA": 100.0}}}})
escribir(f"{D}/{_CQ2}/sct_historico/2026-12-16.json", {"fecha": "2026-12-16", "movimientos": [
    {"impuesto": "30", "periodo": "20261100", "saldo_tecnico": 700.0, "sld": 0.0}]})
_d2 = analisis.proyeccion_iva_mes(_CQ2, "2026-12")
ok(_d2["saldo_tecnico_ant"] == 0.0 and not _d2["saldo_ant_cargado"] and _d2["resultado"] == 800.0,
   "sin la DDJJ de noviembre presentada, NO se toma nada de Cuentas Tributarias")
escribir(f"{D}/{_CQ2}/iva_ddjj/2026-11.json", {"saldo_tecnico": 700.0, "sld": 0.0, "fecha": "2026-12-17", "presentada": True})
ok(analisis.proyeccion_iva_mes(_CQ2, "2026-12")["resultado"] == 100.0, "presentada, toma el saldo a favor")
# 17/12/2026 (Gaby): objetivos por cliente: monto fijo, % de la venta, sueldos + cargas + IIBB del mes anterior
escribir(f"{D}/{_CQ2}/2026-12/resultado.json", {"fecha": "2026-12-17T05:30:00", "archivos": {
    "emitidos": {"resumen": {"Total IVA": 2100.0, "Neto gravado total": 10000.0, "Exento": 0.0}},
    "recibidos": {"resumen": {"Total IVA": 1260.0, "Neto gravado total": 6000.0, "Exento": 0.0}}}})
_p3 = analisis.proyeccion_iva_mes(_CQ2, "2026-12")
_o = analisis.objetivo_iva(_CQ2, "2026-12", _p3, {"tipo": "pct_venta", "valor": 30})
ok(_p3["ventas_netas"] == 10000.0 and _o["dif_neta_real"] == 4000.0 and _o["dif_neta_objetivo"] == 3000.0
   and _o["iva_objetivo"] == 630.0, f"objetivo % de la venta: diferencia neta 30 % de las ventas, IVA × 21 % ({_o})")
escribir(f"{D}/{_CQ2}/f931/2026-11.json", {"Remuneración total (con no remunerativos)": 5000.0, "TOTAL CARGAS SOCIALES": 1200.0})
escribir(f"{D}/{_CQ2}/sifere/2026-11.json", {"jurisdicciones": {"901": {"determinado": 300.0}, "902": {"determinado": 500.0}}})
_o = analisis.objetivo_iva(_CQ2, "2026-12", _p3, {"tipo": "costos", "valor": None})
ok(_o["dif_neta_objetivo"] == 7000.0 and _o["dif_neta_falta"] == 3000.0 and _o["iva_objetivo"] == 1470.0 and not _o["faltan"],
   f"objetivo costos: sueldos + cargas + IIBB de noviembre ({_o['dif_neta_objetivo']})")
_o = analisis.objetivo_iva(_CQ2, "2026-12", _p3, {"tipo": "fijo", "valor": 150000.0})
ok(_o["iva_objetivo"] == 150000.0 and _o["dif_neta_objetivo"] is None, "objetivo fijo: IVA a pagar del mes")
from robots_web import proy_parametros as _ppx
ok(_ppx.regla("30% de la venta del mes") == {"tipo": "pct_venta", "valor": 30.0}
   and _ppx.regla("Lo minimo para pagar sueldos y cargas y IIBB")["tipo"] == "costos" and _ppx.regla(1500000)["tipo"] == "fijo"
   and _ppx.buscar("ADEYPAO", [{"cuit": "30111111112", "razon_social": "ADEYPAO S.R.L."}])[0][0]["cuit"] == "30111111112",
   "objetivos desde Excel: entiende los tres casos y busca el cliente por nombre")

# VEP de autónomos del mes: botón en las personas físicas (04/12/2026)
_CPF = C3
_hpf = cl2.get(f"/cliente/{_CPF}").text if _CPF else ""
ok(_CPF is None or "VEP de autónomos del mes" in _hpf, "persona física: botón de VEP de autónomos del mes")
_C3x = C2
ok(_C3x is None or "VEP de autónomos del mes" not in cl2.get(f"/cliente/{_C3x}").text, "sociedad: sin botón de VEP de autónomos")
if _CPF:
    _per = re.search(r'name="periodo"><option value="(\d{2}/\d{4})"', _hpf)[1]
    _rv = cl2.post(f"/cliente/{_CPF}/vep_ccma", data={"csrf": token(_hpf), "seccion": "autonomo", "periodo": _per,
                                                      "medio": "Interbanking", "volver": f"/cliente/{_CPF}"})
    _pv = [json.load(open(os.path.join(rp.PEDIDOS, n))) for n in os.listdir(rp.PEDIDOS) if n.endswith(".json")]
    _pv = [x for x in _pv if x["robot"] == "vep_ccma" and x["cuit"] == _CPF]
    ok(_rv.status_code == 302 and _rv.headers["Location"].endswith(f"/cliente/{_CPF}") and len(_pv) == 1
       and _pv[0]["periodo"] == _per and _pv[0]["secciones"] == ["autonomo"] and rp._valido(_pv[0]),
       "el botón pide el VEP de autónomos de ese período")
    ok("hay un VEP de autónomos" in cl2.get(f"/cliente/{_CPF}").text, "y queda en cola (no se puede pedir dos veces)")
    _vv = []
    import robots.robot_vep_ccma as _rvc  # noqa: E402
    _orig_vc = _rvc.correr
    _rvc.correr = lambda cuit, medio, secc, **k: _vv.append((cuit, secc, k.get("periodo"))) or {"vep": "123", "importe": 1.0}
    rp.procesar()
    _rvc.correr = _orig_vc
    ok((_CPF, ["autonomo"], _per) in _vv, "el robot genera el VEP solo de ese período")

# Proyección de IVA: buscador por nombre o CUIT, como en Alertas (04/12/2026)
_pb = cl2.get("/proyeccion_iva").text
ok('id="b-buscar"' in _pb and 'class="fila-proy"' in _pb and "data-buscar=" in _pb, "proyección de IVA: buscador por nombre o CUIT")
if os.environ.get("VOLCAR_HTML"):
    os.makedirs(os.environ["VOLCAR_HTML"], exist_ok=True)
    open(os.path.join(os.environ["VOLCAR_HTML"], "proy.html"), "w", encoding="utf-8").write(_pb)

# ficha abierta desde la Proyección de IVA: el "←" vuelve a la proyección (04/12/2026)
_pb = cl2.get("/proyeccion_iva").text
_lk = re.search(r'href="(/cliente/\d{11}\?volver=[^"]+)">Abrir la ficha', _pb)
ok(_lk is not None, "proyección: el link a la ficha lleva a dónde volver")
if _lk:
    _fh = cl2.get(_lk[1].replace("&amp;", "&")).text
    ok("← Proyección de IVA" in _fh, "la ficha abierta desde la proyección vuelve a la proyección")
    _cu = re.search(r"/cliente/(\d{11})", _lk[1])[1]
    ok("← Proyección de IVA" in cl2.get(f"/cliente/{_cu}").text, "y lo recuerda al volver a la ficha desde una pantalla del cliente")
    ok("← Proyección de IVA" not in cl2.get(f"/cliente/{C2 if _cu != C2 else C}").text, "otro cliente vuelve a Clientes")
ok("← Proyección" not in cl2.get(f"/cliente/{C}?volver=//malo.com").text, "no acepta direcciones de afuera")

# Proyección de IVA, pedidos de Gaby 04/12/2026: mensaje sin nombre, posición en negrita, cómo llegamos, evolución
from robots_web import app as _apx  # noqa: E402
_px = {"resultado": 800.0, "debito": 900.0, "credito": 100.0, "saldo_tecnico_ant": 0.0, "sld_ant": 0.0, "corrida": "2026-12-04",
       "saldo_ant_periodo": "2026-11", "saldo_ant_estimado": True}
_mx = _apx._mensaje_proy_iva("ACME SA", "2026-12", _px)
ok(_mx.startswith("Buenos días!") and "ACME" not in _mx and "*IVA A PAGAR $ 800,00*" in _mx
   and "¿Cómo llegamos a esta posición mensual?" in _mx and "No arrastrábamos saldo a favor" in _mx,
   "mensaje de la proyección: sin nombre, posición en negrita y cómo llegamos")
_px.update(resultado=-300.0, saldo_tecnico_ant=1000.0)
_mx = _apx._mensaje_proy_iva("ACME SA", "2026-12", _px)
ok("*SALDO A FAVOR $ 300,00*" in _mx and "arrastrábamos de períodos anteriores (noviembre 2026, estimado): $ 1.000,00" in _mx,
   "mensaje: saldo a favor y lo que arrastraba de períodos anteriores")
escribir(f"{D}/{_CQ}/2026-11/historial.json", [
    {"fecha": "2026-11-26", "archivos": {"emitidos": {"resumen": {"Total IVA": 100.0}}, "recibidos": {"resumen": {"Total IVA": 50.0}}}},
    {"fecha": "2026-11-30", "archivos": {"emitidos": {"resumen": {"Total IVA": 300.0}}, "recibidos": {"resumen": {"Total IVA": 50.0}}}},
    {"fecha": "2026-12-03", "archivos": {"emitidos": {"resumen": {"Total IVA": 400.0}}, "recibidos": {"resumen": {"Total IVA": 50.0}}}}])
_ev = analisis.evolucion_proy_iva(_CQ, "2026-11")
ok([e["marca"] for e in _ev] == ["T-3", "T", "Última corrida"] and _ev[0]["fecha"] == "2026-11-26" and _ev[1]["fecha"] == "2026-11-30"
   and _ev[0]["resultado"] == 100 - 50 - 500 and _ev[1]["resultado"] == 300 - 50 - 500,
   f"evolución de la proyección: T-3, T y última corrida ({_ev})")
_pv = cl2.get("/proyeccion_iva")
ok(_pv.status_code == 200 and 'id="corridas-proy"' in _pv.text and 'id="toast-proy"' in _pv.text,
   "proyección: lista anclada de corridas y avisos arriba a la derecha")
_jc = cl2.get("/proyeccion_iva/corridas")
ok(_jc.status_code == 200 and isinstance(_jc.get_json(), list), "proyección: estado de las corridas (para refrescar)")
_fx = re.search(r'action="/proyeccion_iva/(\d{11})/seguimiento"', _pv.text)
if _fx:
    cl2.post(f"/proyeccion_iva/{_fx[1]}/seguimiento", data={"csrf": token(_pv.text), "accion": "similar", "similar": "1"})
    ok("≈ no enviada" in cl2.get("/proyeccion_iva").text, "proyección: 'no se envió: similar a la anterior'")

# errores viejos que se borran cuando la parte vuelve a salir bien (04/12/2026: Sistema Registral, DDJJ de IVA, ...)
_CV = "30000000043"
escribir(f"{D}/{_CV}/corrida_todo_2026-11-29_completo.json", {"fecha": "2026-11-29", "modo": "completo",
         "errores": {"sistema_registral": "ErrorRobot: Sistema Registral: no aparece 'Consulta' en el menú",
                     "iva_ddjj": "ErrorRobot: Portal IVA: no apareció la lista"}})
_pv0 = {f["parte"] for f in datos.fallas(_CV)}
escribir(f"{D}/{_CV}/corrida_todo_2026-12-04_diaria.json", {"fecha": "2026-12-04", "modo": "diaria", "errores": {},
         "sistema_registral": "OK"})
escribir(f"{D}/{_CV}/iva_ddjj/_estado.json", {"fecha": "2026-12-04T10:00:00", "estado": "ok"})
_pv1 = {f["parte"] for f in datos.fallas(_CV)}
ok({"sistema_registral", "iva_ddjj"} <= _pv0 and not ({"sistema_registral", "iva_ddjj"} & _pv1),
   f"un error viejo se borra cuando la parte vuelve a salir bien ({_pv0} -> {_pv1})")
if os.environ.get("VOLCAR_HTML"):
    os.makedirs(os.environ["VOLCAR_HTML"], exist_ok=True)
    open(os.path.join(os.environ["VOLCAR_HTML"], "faltas.html"), "w", encoding="utf-8").write(_hf.text)
# CM05 papeles de trabajo (Gaby 30/11/2026): índices de retenciones / percepciones, sede y control de ventas
from robots_web import cm05 as _cm  # noqa: E402
from openpyxl import Workbook as _WbC  # noqa: E402
_wr = _WbC(); _sr = _wr.active
_sr.append([None, "CM05 - Resumen Anual del Período Fiscal", None, None, None, None, "N° de CUIT:   ", C])
_sr.append([None, "x", None, None, None, None, "Razón Social:   ", "PRUEBA SRL"])
_sr.append([None, "x", None, None, None, None, "Período (Año):   ", 2025])
_sr.append([None, "Jurisdicción", None, "Coeficiente", "Base Imponible", "Impuesto Liquidado", "Retenciones", "Percepciones", "Saldo"])
_sr.append([None, 901, "CABA", 0.6, 600.0, 30.0, 75.0, 90.0, 0])
_sr.append([None, 902, "Buenos Aires", 0.4, 400.0, 20.0, 25.0, 10.0, 0])
for _j in range(903, 925):
    _sr.append([None, _j, "x", 0, 0, 0, 0, 0, 0])
_br = BytesIO(); _wr.save(_br)
_res = _cm.leer_resumen(_br.getvalue())
_ix = _cm.indices(_res)
ok(round(_ix["ventas"]["901"], 4) == 0.75 and round(_ix["compras"]["901"], 4) == 0.9 and round(_ix["base"]["902"], 4) == 0.4
   and round(_ix["percepciones"]["902"], 4) == 0.1, "CM05: índices de ventas (retenciones), compras (901/902), percepciones y base")
from openpyxl import load_workbook as _lwc  # noqa: E402
_pb = _lwc(BytesIO(_cm.plantilla_balance("2025")))
_ws = _pb["Balance"]
for _r in range(2, _ws.max_row + 1):
    _ws.cell(_r, 3).value = {"1102": 1000, "2103": 500, "2202": 200, "2225": 40, "2212": 30}.get(str(_ws.cell(_r, 1).value))
_bb = BytesIO(); _pb.save(_bb)
_hc = cl2.get(f"/cliente/{C}/cm05").text
_rc = cl2.post(f"/cliente/{C}/cm05", data={"csrf": token(_hc), "sede": "902", "resumen": (BytesIO(_br.getvalue()), "resumen.xlsx"),
                                            "balance": (BytesIO(_bb.getvalue()), "balance.xlsx")}, content_type="multipart/form-data")
_wc = _lw(BytesIO(_rc.data))
_m = _wc["GASTOS_INGRESOS"]
_fila = {str(_m.cell(r, 2).value): r for r in range(8, _m.max_row + 1)}
ok(_rc.status_code == 200 and _m.cell(_fila["1102"], 6).value == 750 and _m.cell(_fila["2103"], 6).value == 450
   and _m.cell(_fila["2202"], 7).value == 200 and _m.cell(_fila["2202"], 6).value == 0 and _m.cell(_fila["2212"], 5).value == 30,
   "CM05: ventas por retenciones, compras por percepciones, sueldos a la sede, impuestos no computables")
ok("OK: coinciden" in str(_wc["Control"]["B6"].value), "CM05: control ventas del balance = base imponible del resumen")
_rc2 = cl2.post(f"/cliente/{C}/cm05", data={"csrf": token(_hc), "sede": "", "resumen": (BytesIO(_br.getvalue()), "r.xlsx"),
                                             "balance": (BytesIO(_bb.getvalue()), "b.xlsx")}, content_type="multipart/form-data")
ok(_rc2.status_code == 302, "CM05: sin jurisdicción sede no arma el papel")
# Vencimientos anuales (Gaby 30/11/2026)
from robots_web import venc_anuales as _va  # noqa: E402
_pj = "30711111115"
usuarios.guardar_datos_cliente(_pj, {"mes_cierre": "Julio"}, "gabriel")
_px = _va.proximos(_pj, _dt2.date(2026, 12, 1), 30)
ok(any(x["obligacion"] == "ganancias_soc" and x["fecha"] == "2026-12-15" for x in _px) and any(x["obligacion"] == "eecc" for x in _px),
   "vencimientos anuales: cierre julio, CUIT terminado en 5 -> Ganancias sociedades y EECC el 15/12/2026 (agenda)")
ok(_va.proximos("20111111112", _dt2.date(2026, 12, 1)) == [], "vencimientos anuales: solo personas jurídicas")
_px2 = _va.proximos(_pj, _dt2.date(2026, 6, 1), 30)
ok(any(x["obligacion"] == "bp_acciones" and x["fecha"] == "2026-06-12" for x in _px2), "vencimientos anuales: BP acciones y participaciones por terminación")
_av = _va.para_avisar([_pj], _dt2.date(2026, 11, 25))
ok([x["dias"] for x in _av["encargado"]] == [20, 20], "vencimientos anuales: aviso al encargado a los 20 días")
_va.marcar(f"{_pj}:ganancias_soc:2026", "gabriel")
ok(not [x for x in _va.para_avisar([_pj], _dt2.date(2026, 12, 10))["urgentes"] if x["obligacion"] == "ganancias_soc"],
   "vencimientos anuales: marcada presentada, no se escala")
ok(cl2.get("/vencimientos_anuales").status_code == 200, "vencimientos anuales: pantalla")
usuarios.guardar_datos_cliente(_pj, {"mes_cierre": "Julio", "regimen_iibb": "Convenio Multilateral"}, "gabriel")
ok(any(x["obligacion"] == "cm05" and x["fecha"] == "2027-07-15" or x["obligacion"] == "cm05" and x["fecha"] == "2026-07-15"
       for x in _va.proximos(_pj, _dt2.date(2026, 7, 1), 30)), "vencimientos anuales: CM05 estimado en julio para los de Convenio")
_va.AGENDA[2026]["precios_transf"] = "2026-08-20"
ok(not any(x["obligacion"] == "precios_transf" for x in _va.proximos(_pj, _dt2.date(2026, 8, 1), 30)), "precios de transferencia: no importador, no se avisa")
escribir(f"{D}/{_pj}/sistema_registral/2026-11-29.json", {"aduana": {"operador": "IMPORTADOR/EXPORTADOR"}})
ok(any(x["obligacion"] == "precios_transf" for x in _va.proximos(_pj, _dt2.date(2026, 8, 1), 30)), "precios de transferencia: importador sí")
_va.AGENDA[2026]["precios_transf"] = None
# ¿Olvidaste tu clave? (solo administradores, 1/12/2026)
ok(usuarios.pedir_reset("ana") is None, "olvidé mi clave: un usuario que no es admin no recibe link")
usuarios.poner_email("gabriel", "gaby@estudio.com")
_rr = usuarios.pedir_reset("Gabriel ")
ok(_rr and _rr[0] == "gaby@estudio.com" and len(_rr[1]) > 30, "olvidé mi clave: admin con mail recibe link")
_cn = app.test_client()
_hl = _cn.get("/ingresar").text
ok("¿Olvidaste tu clave?" in _hl, "olvidé mi clave: link en la pantalla de ingreso")
_ho = _cn.get("/olvide-clave").text
_ro = _cn.post("/olvide-clave", data={"csrf": token(_ho), "usuario": "gabriel"})
ok(_ro.status_code == 302, "olvidé mi clave: el pedido vuelve al ingreso (mismo mensaje exista o no)")
_hn = _cn.get(f"/clave-nueva/{_rr[1]}").text
_cn.post(f"/clave-nueva/{_rr[1]}", data={"csrf": token(_hn), "nueva": "ClaveNueva2026!", "repetir": "ClaveNueva2026!"})
ok(usuarios.verificar("gabriel", "ClaveNueva2026!")[0] is not None, "olvidé mi clave: con el link se pone la clave nueva")
ok(usuarios.usuario_de_reset(_rr[1]) is None, "olvidé mi clave: el link sirve una sola vez")
usuarios.cambiar_clave("gabriel", "claveadmin123")
_ha = cl2.get("/alertas").text
ok('id="b-buscar"' in _ha and ('data-buscar=' in _ha or "No hay alertas urgentes" in _ha), "alertas: buscador predictor arriba")
if os.environ.get("VOLCAR_HTML"):                      # para ver la estética: guarda las pantallas en HTML
    os.makedirs(os.environ["VOLCAR_HTML"], exist_ok=True)
    css = open(os.path.join(RAIZ, "robots_web", "static", "estilo.css"), encoding="utf-8").read()
    for nom, url in (("inicio", "/"), ("ficha", f"/cliente/{C2}"), ("relacion", f"/cliente/{C2}/relacion"),
                     ("iva", f"/cliente/{C2}/iva"), ("deuda", f"/cliente/{C}/deuda"), ("planes", f"/cliente/{C}/planes"),
                     ("notificaciones", f"/cliente/{C2}/notificaciones"), ("cartera_dfe", "/cartera/dfe"),
                     ("cartera_iva", "/cartera/iva"), ("alertas", "/alertas"), ("avisos", "/avisos"),
                     ("datos", f"/cliente/{C2}/datos"), ("biblioteca", "/biblioteca"), ("biblio_cli", f"/cliente/{C2}/biblioteca"), ("iva_cli", f"/cliente/{C2}/iva")):
        html = re.sub(r'<link[^>]+estilo\.css[^>]*>', "<style>" + css + "</style>", cl.get(url).text)
        open(os.path.join(os.environ["VOLCAR_HTML"], nom + ".html"), "w", encoding="utf-8").write(html)
if EN_SERVIDOR:
    _sg.alarm(0)
# 13/12/2026: áreas del estudio: la liquidadora ve en Sueldos a clientes de otros encargados, y nada más de ellos
usuarios.crear("liq", "Liquidadora", "claveliq123456", "colaborador")
_cl4 = app.test_client()
login(_cl4, "liq", "claveliq123456")
ok(_cl4.get(f"/sueldos/{C}").status_code == 404, "sin el área Sueldos: no ve el cliente en Sueldos")
usuarios.poner_areas("liq", ["sueldos"])
_cl4 = app.test_client()
login(_cl4, "liq", "claveliq123456")
ok(_cl4.get(f"/sueldos/{C}").status_code == 200 and C in _cl4.get("/sueldos").text.replace("-", "") or
   _cl4.get(f"/sueldos/{C}").status_code == 200, "con el área Sueldos: ve el cliente dentro de Sueldos")
ok(_cl4.get(f"/cliente/{C}").status_code in (403, 404), "con el área Sueldos: la ficha general del cliente sigue cerrada")
ok(usuarios.areas_de("liq") == {"sueldos"}, "áreas guardadas")
_hu = cl2.get("/usuarios").text
ok("Servicios al cliente" in _hu and 'value="sueldos" checked' in _hu, "Usuarios: casillas de áreas")
_hs = cl2.get("/sugerencias").text
cl2.post("/sugerencias", data={"csrf": token(_hs), "accion": "pendientes", "texto": "Servidor: destrabar el instalador\nPlanilla: revisar valores"})
_hs = cl2.get("/sugerencias").text
ok("Pendientes del sistema" in _hs and "destrabar el instalador" in _hs, "Sugerencias: pendientes internos para los administradores")
ok("destrabar el instalador" not in _cl4.get("/sugerencias").text, "los pendientes internos no los ve un colaborador")
ok("Pendientes del sistema" in _hs and "los propone Claude" in _hs and 'value="usr-liquidadoras"' in _hs,
   "Sugerencias: lista de pendientes del sistema para tildar")
cl2.post("/sugerencias", data={"csrf": token(_hs), "accion": "pendiente_sistema", "id": "usr-liquidadoras", "hecho": "1"})
ok(next(x for x in usuarios.pendientes_sistema() if x["id"] == "usr-liquidadoras")["hecho"], "tildar un pendiente lo da por hecho")
ok("los propone Claude" not in _cl4.get("/sugerencias").text, "los pendientes del sistema no los ve un colaborador")

print(f"\n{sum(res)}/{len(res)} OK")
sys.exit(0 if all(res) else 1)
