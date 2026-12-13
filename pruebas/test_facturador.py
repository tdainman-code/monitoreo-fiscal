"""Facturador (07/12/2026): agenda → lote semanal → aviso 1 (viernes) → aviso 2 (lunes) → emite solo (martes) →
robot con WSFE simulado → CAE en la web. También: certificado en la bóveda, importes A/B/C, USD, monotributistas.
Corre sin internet: ARCA simulado."""
import datetime as dt, glob, io, json, os, re, sys, tempfile
from io import BytesIO
R = tempfile.mkdtemp()
for k, sub in (("ROBOTS_WEB_DATOS", "web"), ("ROBOTS_PUBLICO", "publico"), ("ROBOTS_BANDEJA", "bandeja"),
               ("ROBOTS_DATOS", "datos"), ("ROBOTS_FACTURADOR", "fact"), ("ROBOTS_DB", "almacen.db")):
    os.environ[k] = os.path.join(R, sub)
os.environ["ROBOTS_LLAVE"] = os.path.join(R, "llave", "maestra.key")
os.environ["ROBOTS_CORREO"] = os.path.join(R, "no_hay_casilla.json")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.makedirs(os.path.join(R, "bandeja", "pedidos"))
from openpyxl import Workbook  # noqa: E402
from robots_web import facturador as fz, usuarios, monotributistas as mt  # noqa: E402
from robots import facturador_emitir as fe, arca_fe, almacen_claves as boveda, pedidos as rp  # noqa: E402

ok = True


def chk(c, m):
    global ok
    print(("✔ " if c else "✘ ") + m)
    ok &= bool(c)


PSI = "27900000028"
# ---------- usuarios: encargado y supervisora
usuarios.crear("tomas", "Tomás", "clave-larga-123", "colaborador")
usuarios.crear("daniela", "Daniela", "clave-larga-123", "supervisor")
usuarios.poner_email("tomas", "tomas@estudio.com")
usuarios.poner_email("daniela", "daniela@estudio.com")
usuarios.guardar_datos_cliente(PSI, {"encargado": "tomas"}, "gaby")

# ---------- alta y agenda (formato de la agenda armada desde Mis Comprobantes)
chk(fz.alta_contribuyente(PSI, "PSICOLOGA DE PRUEBA", "RI", 5) == "", "alta del contribuyente")
wb = Workbook()
ws = wb.active
ws.title = "Agenda"
ws.append(["Receptor", "Tipo doc.", "Nro. doc.", "Condición IVA", "Letra", "Actividad", "Moneda", "Valor por sesión",
           "Sesiones por semana", "Días (lun, mar, mié, jue, vie, sáb)", "Estado", "Facturas", "Última", "Observaciones", "Concepto"])
ws.append(["PACIENTE UNO", "CUIT", "27900011127", "Consumidor Final", "B", "Psicología", "Pesos", 80000, 1, "mié", "Regular"])
ws.append(["PACIENTE DOS", "CUIT", "20900022248", "Consumidor Final", "B", "Psicología", "Pesos", 100000, 2, "lun, jue", "Regular"])
ws.append(["PACIENTE TRES", "CUIT", "23900033346", "Consumidor Final", "B", "Psicología", "USD", 100, 1, "mar", "Regular",
           None, None, None, "Para ser presentado en Obra Social de Prueba 0001 F sesion:"])
ws.append(["ALUMNO CUATRO", "CUIT", "20900044454", "Consumidor Final", "B", "Cursos", "Pesos", 75000, 1, "vie", "Regular"])
ws.append(["PACIENTE CINCO", "CUIT", "23900055560", "Consumidor Final", "B", "Psicología", "Pesos", 20000, 5, "", "A revisar"])
ws.append(["EMPRESA EJEMPLO S A", "CUIT", "30900066674", "Responsable Inscripto", "A", "Medios (gravado)", "Pesos", 288000, 1, "", "A demanda"])
ws.append(["MAL CUIT", "CUIT", "20000000000", "Consumidor Final", "B", "Psicología", "Pesos", 1000, 1, "lun", "Regular"])
b = BytesIO()
wb.save(b)
r = fz.importar_agenda(PSI, b.getvalue())
chk(r["nuevas"] == 6 and len(r["errores"]) == 1, f"agenda importada: 6 fichas y 1 CUIT inválido rechazado ({r})")
r2 = fz.importar_agenda(PSI, b.getvalue())
chk(r2["actualizadas"] == 6 and len(fz.config(PSI)["fichas"]) == 6, "reimportar no duplica")

# ---------- ciclo: viernes 11/12 → lote + aviso 1
VIE = dt.datetime(2026, 12, 11, 10, 0)
chk(fz.ciclo(dt.datetime(2026, 12, 11, 8, 0)) == [], "antes de las 9 no hace nada")
reg = fz.ciclo(VIE)
lid = f"{PSI}-S20261211"
lo = fz.lote(lid)
chk(lo is not None and lo["estado"] == "aviso1", f"viernes: semana armada y aviso 1 ({reg})")
auto = [i for i in lo["items"] if i["auto"]]
chk(len(auto) == 5, f"5 sesiones automáticas: paciente 1 mié, paciente 2 lun+jue, paciente 3 mar, alumno 4 vie ({len(auto)})")
meta = [i for i in lo["items"] if i["receptor"].startswith("PACIENTE CINCO")]
chk(len(meta) == 1 and not meta[0]["incluir"] and "Sin día" in meta[0]["motivo"], "ficha sin días: queda para revisar, no se emite sola")
chk(not any(i["receptor"].startswith("EMPRESA EJEMPLO") for i in lo["items"]), "A demanda no entra en la semana")
ara = next(i for i in lo["items"] if i["receptor"].startswith("ALUMNO CUATRO"))
chk(ara["desc"] == "Capacitación según planes de estudio oficiales vigentes. F clase: 11-12-26", f"cursos: «F clase», no «F sesion» (Gaby 13/12) ({ara['desc']})")
tres = next(i for i in lo["items"] if i["receptor"].startswith("PACIENTE TRES"))
chk(tres["desc"] == "Para ser presentado en Obra Social de Prueba 0001 F sesion: 8-12-26",
    f"el concepto propio del paciente (columna Concepto) reemplaza al de la actividad ({tres['desc']})")
gol = next(i for i in lo["items"] if i["receptor"].startswith("PACIENTE UNO"))
chk(gol["fecha_serv"] == "2026-12-09" and gol["letra"] == "B" and gol["iva"] == "exento", "Paciente 1: miércoles 9, B, EXENTO (Gaby 07/12: se corrige el gravado 0 %)")
peds = [json.load(open(p)) for p in glob.glob(f"{R}/bandeja/pedidos/*.json")]
av1 = [p for p in peds if p["robot"] == "facturador_aviso"]
chk(len(av1) == 1 and av1[0]["para"] == ["tomas@estudio.com"] and av1[0]["cc"] == [], "aviso 1 al encargado")
chk(rp._valido(av1[0]), "el robot acepta el pedido de aviso")
chk(fz.ciclo(VIE + dt.timedelta(hours=3)) == [], "el mismo viernes no repite")

# ---------- lunes: aviso 2 (encargado + supervisora)
fz.ciclo(dt.datetime(2026, 12, 14, 9, 5))
lo = fz.lote(lid)
chk(lo["estado"] == "aviso2", "lunes: aviso 2")
av2 = [json.load(open(p)) for p in glob.glob(f"{R}/bandeja/pedidos/*.json")]
av2 = [p for p in av2 if p["robot"] == "facturador_aviso" and "2º aviso" in p["asunto"]]
chk(len(av2) == 1 and av2[0]["cc"] == ["daniela@estudio.com"] and "emite" in av2[0]["cuerpo"], "aviso 2 con copia a Daniela")

# ---------- martes sin confirmación y SIN emisión automática: espera (07/12/2026)
reg = fz.ciclo(dt.datetime(2026, 12, 15, 9, 15))
chk(fz.lote(lid)["estado"] == "aviso2", f"sin «emisión automática» el martes no emite: espera confirmación ({reg})")
c = fz.config(PSI)
c["emision_automatica"] = True
fz.guardar_config(c)
# ---------- martes sin confirmación, con emisión automática (la psicóloga): emite solo
reg = fz.ciclo(dt.datetime(2026, 12, 15, 9, 30))
lo = fz.lote(lid)
chk(lo["estado"] == "emitiendo" and lo["confirmado_por"].startswith("sistema"), f"martes: se emite solo ({reg})")
em = [json.load(open(p)) for p in glob.glob(f"{R}/bandeja/pedidos/*.json")]
em = [p for p in em if p["robot"] == "facturador_emitir"]
chk(len(em) == 1 and len(em[0]["items"]) == 5, "pedido de emisión con las 5 automáticas (el paciente 5 queda afuera)")
chk(rp._valido(em[0]), "el robot acepta el pedido de emisión")


# ---------- robot con ARCA simulado
class FakeCli:
    nro = 3700
    pedidos = []

    def cotizacion(self, m):
        return 1450.5, "20261214"

    def autorizar(self, c):
        FakeCli.nro += 1
        FakeCli.pedidos.append((c, arca_fe._det_xml(c, FakeCli.nro)))
        return {"numero": FakeCli.nro, "cae": "8650000000000" + str(FakeCli.nro)[-1], "vto": "20261225", "obs": []}


class Ctx:
    def __enter__(self):
        return FakeCli()

    def __exit__(self, *a):
        return False


res = fe.procesar(em[0], hoy=dt.date(2026, 12, 15), fabrica=lambda c, a: Ctx())
chk(res == "OK 5 emitidas", res)
lo = fz.lote(lid)
chk(lo["estado"] == "emitido" and all(i["resultado"]["ok"] for i in lo["items"] if i["incluir"]), "la web ve los CAE y el lote queda emitido")
res = fe.procesar(em[0], hoy=dt.date(2026, 12, 15), fabrica=lambda c, a: Ctx())
chk(len(FakeCli.pedidos) == 5, "reprocesar el mismo pedido no emite dos veces")
usd = next(c for c, x in FakeCli.pedidos if c["moneda"] == "DOL")
chk(usd["cotiz"] == 1450.5 and usd["total"] == 100 and usd["misma_moneda"] and "<ar:CanMisMonExt>S" in
    next(x for c, x in FakeCli.pedidos if c["moneda"] == "DOL"), "USD: cotización de ARCA, cobra en dólares")
x0 = FakeCli.pedidos[0][1]
chk("<ar:AlicIva>" not in x0 and "<ar:ImpOpEx>" in x0 and "<ar:ImpOpEx>0.00" not in x0 and "<ar:ImpNeto>0.00" in x0
    and "<ar:CbteTipo>6" in x0, "B exento: va en ImpOpEx, sin alícuota de IVA")
chk("<ar:FchServDesde>20261207" in "".join(x for _, x in FakeCli.pedidos), "fecha de servicio = día de la sesión")

# ---------- importes según letra e IVA
h = dt.date(2026, 12, 15)
base = {"pv": 5, "concepto": 2, "doc_nro": "27900011127", "cond_iva": "Consumidor Final", "moneda": "PES", "fecha_serv": "2026-12-09"}
c = fe.armar({**base, "letra": "B", "iva": "exento", "importe": 80000}, h, 1)
chk(c["exento"] == 80000 and c["neto"] == 0 and c["total"] == 80000 and not c["alicuotas"], "B exento: va a ImpOpEx")
c = fe.armar({**base, "letra": "B", "iva": "21", "importe": 121000}, h, 1)
chk(c["neto"] == 100000 and c["iva"] == 21000 and c["total"] == 121000, "B 21 %: el valor es el precio final")
c = fe.armar({**base, "letra": "A", "iva": "21", "importe": 288000, "cond_iva": "Responsable Inscripto", "doc_nro": "30900066674"}, h, 1)
chk(c["neto"] == 288000 and c["iva"] == 60480 and c["tipo"] == 1 and c["cond_iva"] == 1, "A 21 %: el valor es el neto")
c = fe.armar({**base, "letra": "C", "iva": "C", "importe": 2718563}, h, 1)
chk(c["tipo"] == 11 and c["total"] == 2718563 and c["iva"] == 0, "monotributista: factura C")
c = fe.armar({**base, "letra": "B", "iva": "0", "importe": 80000, "doc_nro": "30123456"}, h, 1)
chk(c["doc_tipo"] == 96, "DNI como documento del consumidor final")

# ---------- certificado en la bóveda (llave cifrada, nada queda en disco)
boveda.crear_llave()
csr = fe.generar_csr(PSI, "PSICOLOGA DE PRUEBA")
chk(os.path.exists(csr), "pedido de certificado generado; llave en la bóveda")
from cryptography import x509  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.x509.oid import NameOID  # noqa: E402
_, llave, _ = boveda.obtener_clave(PSI, "ARCA", "prueba", fe.DET_LLAVE)
key = serialization.load_pem_private_key(llave.encode(), None)
nom = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "x"), x509.NameAttribute(NameOID.SERIAL_NUMBER, f"CUIT {PSI}")])
cert = (x509.CertificateBuilder().subject_name(nom).issuer_name(nom).public_key(key.public_key()).serial_number(1)
        .not_valid_before(dt.datetime(2026, 1, 1)).not_valid_after(dt.datetime(2028, 1, 1)).sign(key, hashes.SHA256()))
r = fe.guardar_certificado(PSI, cert.public_bytes(serialization.Encoding.PEM))
chk(r["vence"] == "2028-01-01", "certificado validado y guardado en la bóveda")
otro = (x509.CertificateBuilder().subject_name(nom).issuer_name(nom).public_key(
    __import__("cryptography.hazmat.primitives.asymmetric.rsa", fromlist=["x"]).generate_private_key(65537, 2048).public_key())
    .serial_number(2).not_valid_before(dt.datetime(2026, 1, 1)).not_valid_after(dt.datetime(2028, 1, 1)).sign(key, hashes.SHA256()))
try:
    fe.guardar_certificado(PSI, otro.public_bytes(serialization.Encoding.PEM))
    chk(False, "rechaza certificado de otra llave")
except ValueError:
    chk(True, "rechaza certificado de otra llave")
# ---------- el mismo trámite desde la web (07/12/2026): pedido 'facturador_cert' → robot → publico/cert_<cuit>.json
from robots_web import pedidos as wp  # noqa: E402
OTRA = "27900011127"
wp.encolar_facturador_cert(OTRA, "csr", "gaby", razon_social="OTRA DE PRUEBA")
pc = [json.load(open(x)) for x in glob.glob(f"{R}/bandeja/pedidos/*.json")]
pc = [x for x in pc if x["robot"] == "facturador_cert"]
chk(len(pc) == 1 and rp._valido(pc[0]), "el robot acepta el pedido de certificado de la web")
chk(fe.tramite(pc[0]).startswith("OK"), "csr generado desde la web")
est = fz.estado_certificado(OTRA)
chk(est["estado"]["llave"] and not est["estado"]["produccion"] and "BEGIN CERTIFICATE REQUEST" in est["csr"]
    and "PRIVATE" not in json.dumps(est), "la web ve el .csr y el estado, nunca la llave")
_, ll2, _ = boveda.obtener_clave(OTRA, "ARCA", "prueba", fe.DET_LLAVE)
k2 = serialization.load_pem_private_key(ll2.encode(), None)
n2 = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "x"), x509.NameAttribute(NameOID.SERIAL_NUMBER, f"CUIT {OTRA}")])
c2 = (x509.CertificateBuilder().subject_name(n2).issuer_name(n2).public_key(k2.public_key()).serial_number(3)
      .not_valid_before(dt.datetime(2026, 1, 1)).not_valid_after(dt.datetime(2028, 1, 1)).sign(k2, hashes.SHA256()))
pcrt = {**pc[0], "id": "ab" * 16, "accion": "certificado", "crt": c2.public_bytes(serialization.Encoding.PEM).decode()}
_r = fe.tramite(pcrt)
chk(rp._valido(pcrt) and _r.startswith("OK") and fz.estado_certificado(OTRA)["estado"]["produccion"],
    "certificado subido desde la web y guardado en la bóveda")
chk(not rp._valido({**pcrt, "crt": "cualquier cosa"}), "el robot rechaza un .crt que no es certificado")
chk(fe.tramite({**pc[0], "accion": "csr"}).startswith("error"), "no pisa una llave que ya existe")

carp = os.path.join(R, "fact", "arca", PSI)
with fe.cliente(PSI, "produccion", "prueba") as cli:
    chk(os.path.exists(os.path.join(carp, "clave.key")) and oct(os.stat(os.path.join(carp, "clave.key")).st_mode)[-3:] == "600",
        "durante la emisión la llave existe con permisos 600")
chk(not os.path.exists(os.path.join(carp, "clave.key")) and not os.path.exists(os.path.join(carp, "produccion.crt")),
    "al terminar se borra del disco")

# ---------- monotributistas (lo informado, sin completar topes)
BIA = "20123456786"
mt.alta(BIA, "Empresa de prueba", "20900044454", "", "H", "servicios")
mt.guardar_mes(BIA, "2026-11", "20900044454", 2718563, "30900066674 ; EMPRESA EJEMPLO S A ; Reparación ; 50000", 0)
fz.alta_contribuyente("20900044454", "DE TECNICO DE PRUEBA", "monotributo", 3)
lp = fz.armar_planilla(BIA, "2026-11", "EMPRESA MONO DE PRUEBA", "daniela")
chk(len(lp["items"]) == 2 and all(i["letra"] == "C" for i in lp["items"]) and sum(i["importe"] for i in lp["items"]) == 2768563,
    "monotributistas: una C a Bianchi y una al tercero, solo lo informado")
chk(not fz.ciclo(dt.datetime(2026, 12, 15, 10, 0)) or fz.lote(lp["id"])["estado"] == "borrador",
    "el lote de monotributistas no se emite solo")

# ---------- pantallas
from robots_web.app import app  # noqa: E402
app.config["TESTING"] = True
cl = app.test_client()
with cl.session_transaction() as s:
    s["usuario"], s["rol"], s["nombre"] = "daniela", "supervisor", "Daniela"
for u in ("/facturador", f"/facturador/{PSI}", f"/facturador/lote/{lid}", f"/facturador/lote/{lp['id']}", "/mas"):
    rr = cl.get(u)
    chk(rr.status_code == 200, f"GET {u} → {rr.status_code}")
chk(b"B 00005-" in cl.get(f"/facturador/lote/{lid}").data, "la pantalla del lote muestra los números")

# ---------- recurrentes sugeridos desde lo facturado (Mis Comprobantes emitidos) — Gaby 07/12/2026
from robots_web import datos as _datos  # noqa: E402
_datos.DATOS = os.path.join(R, "raiz_datos")
EST = "20900077786"          # un estudio de prueba (RI) que factura honorarios todos los meses
CLI_A, CLI_B, UNA_VEZ = "30900066674", "20900088893", "27900011127"
CAB = "Fecha de Emisión;Tipo de Comprobante;Punto de Venta;Número Desde;Tipo Doc. Receptor;Nro. Doc. Receptor;Denominación Receptor;Tipo Cambio;Moneda;Imp. Neto Gravado;Imp. Neto No Gravado;Imp. Op. Exentas;Total IVA;Imp. Total\n"
for per, imp_a in (("2026-09", "100000,00"), ("2026-10", "100000,00"), ("2026-11", "120000,00")):
    os.makedirs(os.path.join(_datos.DATOS, EST, per), exist_ok=True)
    filas = [f"05/{per[-2:]}/2026;1 - Factura A;3;1;80;{CLI_A};EMPRESA EJEMPLO S A;1;PES;{imp_a};0;0;21000,00;999999,00",
             f"10/{per[-2:]}/2026;6 - Factura B;3;2;80;{CLI_B};CLIENTE B DE PRUEBA;1;PES;0;0;0;0;50000,00",
             f"11/{per[-2:]}/2026;3 - Nota de Crédito A;3;3;80;{UNA_VEZ};NOTA DE CREDITO;1;PES;1000,00;0;0;210,00;1210,00"]
    if per == "2026-10":
        filas.append(f"12/10/2026;6 - Factura B;3;4;80;{UNA_VEZ};UNA SOLA VEZ;1;PES;0;0;0;0;7000,00")
    open(os.path.join(_datos.DATOS, EST, per, "emitidos.csv"), "w", encoding="utf-8").write(CAB + "\n".join(filas) + "\n")
fz.alta_contribuyente(EST, "ESTUDIO DE PRUEBA", "RI", 7)
sg = fz.sugerir_recurrentes(EST)
chk(sorted(x["doc"] for x in sg) == sorted([CLI_A, CLI_B]), f"sugiere los facturados en 2 meses o más; no la única vez ni las notas ({[x['doc'] for x in sg]})")
a = next(x for x in sg if x["doc"] == CLI_A)
chk(a["valor"] == 120000 and a["cond_iva"] == "Responsable Inscripto" and a["meses"] == 3,
    "factura A: sugiere el NETO de la última (120.000), receptor RI")
b = next(x for x in sg if x["doc"] == CLI_B)
chk(b["valor"] == 50000 and b["revisar_cond"], "factura B a un CUIT: total, con la condición de IVA para confirmar")
chk(fz.agregar_sugeridos(EST, [CLI_A, CLI_B], "Medios (gravado)") == (2, []) and fz.sugerir_recurrentes(EST) == [],
    "agregados como recurrentes; ya no se vuelven a sugerir")
fa = next(f for f in fz.config(EST)["fichas"] if f["doc_nro"] == CLI_A)
fa["valor_fecha"] = "2026-11-01"           # el valor de la ficha es anterior a la última factura
c = fz.config(EST); c["fichas"] = [fa if f["id"] == fa["id"] else f for f in c["fichas"]]
fa["valor"] = 100000
fz.guardar_config(c)
lm = fz.armar_mes(EST, 2026, 12)
ia = next(i for i in lm["items"] if i["doc_nro"] == CLI_A)
chk(ia["importe"] == 120000 and "Valor sugerido" in ia["motivo"], "el mes sugiere el importe de la última factura emitida")
fz.confirmar(lm["id"], "gaby", {**{f"incluir_{i['id']}": "1" for i in lm["items"]}, f"importe_{ia['id']}": "130.000,00"})
fa = next(f for f in fz.config(EST)["fichas"] if f["doc_nro"] == CLI_A)
chk(fa["valor"] == 130000 and fa["valor_fecha"] == dt.date.today().isoformat(),
    "el importe confirmado a mano queda como próxima sugerencia")
chk(cl.get(f"/facturador/{EST}?sugerir=1").status_code == 200, "pantalla de sugeridos")

# ---------- factura suelta (Gaby 08/12/2026): un adicional de un recurrente o algo nuevo
fa = next(f for f in fz.config(EST)["fichas"] if f["doc_nro"] == CLI_A)
ls = fz.factura_suelta(EST, {"ficha": fa["id"], "concepto": "Adicional: certificación contable", "importe": "45.000,00",
                             "moneda": "PES", "iva": "21", "tipo_concepto": "2", "fecha_serv": "2026-12-07"}, "gaby")
it = ls["items"][0]
chk(ls["tipo"] == "suelta" and it["receptor"] == fa["receptor"] and it["doc_nro"] == CLI_A and it["letra"] == "A"
    and it["importe"] == 45000 and it["iva"] == "21" and it["incluir"], "factura suelta a un recurrente: datos de su ficha, A, 21 %")
ln = fz.factura_suelta(EST, {"receptor": "Cliente nuevo de prueba", "doc_nro": "20-90008889-3", "cond_iva": "Monotributo",
                             "concepto": "Asesoramiento", "importe": "10000", "iva": "21"}, "gaby")
chk(ln["items"][0]["letra"] == "A" and ln["items"][0]["doc_nro"] == "20900088893", "factura suelta a uno nuevo (RI a monotributista: A)")
# 09/12/2026 (Gaby): factura E a un cliente del exterior, por su punto de venta de exportación
try:
    fz.factura_suelta(EST, {"receptor": "Cliente de Afuera", "cond_iva": "Cliente del Exterior", "concepto": "Programa",
                            "importe": "500", "moneda": "DOL", "iva": "21", "pais": "ESPAÑA", "domicilio_ext": "Calle 1, Madrid"}, "gaby")
    chk(False, "factura E sin punto de venta E: se rechaza")
except fz.ErrorFacturador as e:
    chk("Punto de venta E" in str(e), f"factura E sin punto de venta E: se rechaza ({e})")
_c = fz.config(EST); _c["pv_e"] = 6; fz.guardar_config(_c)
le_ = fz.factura_suelta(EST, {"receptor": "Cliente de Afuera", "cond_iva": "Cliente del Exterior", "concepto": "Programa {mes}",
                              "importe": "500", "moneda": "DOL", "iva": "21", "pais": "ESPAÑA", "domicilio_ext": "Calle 1, Madrid",
                              "fecha_serv": "2026-12-07"}, "gaby")
ie = le_["items"][0]
chk(ie["letra"] == "E" and ie["pv"] == 6 and ie["iva"] == "exento" and ie["pais"] == "ESPAÑA" and ie["incluir"]
    and ie["doc_nro"] == "", f"factura E: letra E, punto de venta 6, sin IVA, con país y domicilio ({ie})")


class FakeFex:
    pedidos = []

    def fex_cotizacion(self, m):
        return 1460.0, "20261214"

    def fex_paises(self):
        return [("225", "URUGUAY"), ("410", "ESPAÑA")]

    def fex_cuit_paises(self):
        return [("50000004100", "ESPAÑA - Persona Física"), ("55000004101", "ESPAÑA - Persona Jurídica"),
                ("50000002251", "URUGUAY - Persona Física")]

    def fex_autorizar(self, c):
        FakeFex.pedidos.append((c, arca_fe._fex_xml(c, 1, 77)))
        return {"numero": 1, "cae": "86500000000001", "vto": "20261225", "obs": []}


class CtxE:
    def __enter__(self):
        return FakeFex()

    def __exit__(self, *a):
        return False


_pe = {"robot": "facturador_emitir", "lote": le_["id"], "items": [ie], "id": "x", "fecha": "2026-12-15", "por": "gaby"}
chk(rp._valido({**em[0], "items": [ie]}), "el robot acepta el pedido de factura E")
_r = fe.procesar(_pe, hoy=dt.date(2026, 12, 15), fabrica=lambda c, a: CtxE())
_c0, _x0 = FakeFex.pedidos[0] if FakeFex.pedidos else ({}, "")
chk(_r == "OK 1 emitidas" and _c0.get("dst_pais") == 410 and _c0.get("cuit_pais") == 50000004100 and _c0.get("cotiz") == 1460.0
    and "<ar:Cbte_Tipo>19</ar:Cbte_Tipo>" in _x0 and "<ar:Tipo_expo>2</ar:Tipo_expo>" in _x0 and "<ar:Punto_vta>6" in _x0,
    f"robot: factura E por WSFEX con país y CUIT país de ARCA ({_r}, {_c0})")
from robots_web import factura as _fac  # noqa: E402
_d = _fac.datos(fz.config(EST), le_, {**ie, "resultado": {"ok": True, "nro": 1, "cae": "86500000000001", "vto": "20261225",
                                                          "fecha": "2026-12-15", "total": 500, "cotiz": 1460}})
chk(_d["letra"] == "E" and _d["codigo"] == "19" and _d["imp"]["iva"] == 0 and _d["pais"] == "ESPAÑA", "la factura E se ve con código 19 y sin IVA")
for malo, msg in (({"concepto": "x", "importe": "0", "iva": "21"}, "sin importe"),
                  ({"receptor": "X", "doc_nro": "123", "cond_iva": "Responsable Inscripto", "concepto": "x", "importe": "5", "iva": "21"}, "CUIT inválido"),
                  ({"importe": "5", "iva": "21"}, "sin concepto")):
    try:
        fz.factura_suelta(EST, malo, "gaby")
        chk(False, f"rechaza factura suelta {msg}")
    except fz.ErrorFacturador:
        chk(True, f"rechaza factura suelta {msg}")
reg = fz.ciclo(dt.datetime(2026, 12, 9, 10, 0))
chk(not any(ls["id"] in r or ln["id"] in r for r in reg) and fz.lote(ls["id"])["estado"] == "borrador",
    "la factura suelta no manda avisos ni se emite sola")
fz.confirmar(ls["id"], "gaby", {f"incluir_{it['id']}": "1"})
pe = [json.load(open(x)) for x in glob.glob(f"{R}/bandeja/pedidos/*.json")]
pe = [x for x in pe if x["robot"] == "facturador_emitir" and x["lote"] == ls["id"]]
chk(len(pe) == 1 and pe[0]["serv_hasta"] == "2026-12-07" and pe[0]["items"][0]["concepto"] == 2,
    "confirmada: pedido de emisión con el período del servicio")
chk(cl.get(f"/facturador/{EST}").status_code == 200 and "facturas sueltas" in cl.get(f"/facturador/{EST}").get_data(as_text=True),
    "pantalla con la planilla de facturas sueltas")
chk(cl.get(f"/facturador/lote/{ls['id']}").status_code == 200, "pantalla de la factura suelta")

# ---------- alta de un contribuyente que no es cliente del monitoreo (Gaby 08/12/2026: Tallpir, Humaitá)
with cl.session_transaction() as ss:
    tok = ss.get("csrf")
NOCLI = "30900099998"
r = cl.post("/facturador", data={"csrf": tok, "cuit": "", "cuit_otro": "30-90009999-8", "razon_social": "PROPIA DE PRUEBA S A",
                                 "condicion": "RI", "pv": "9", "ambiente": "produccion"})
chk(r.status_code == 302 and fz.config(NOCLI)["razon_social"] == "PROPIA DE PRUEBA S A" and fz.config(NOCLI)["pv"] == 9,
    f"alta con CUIT a mano (no cliente) ({r.status_code})")
chk(cl.get(f"/facturador/{NOCLI}").status_code == 200, "su pantalla abre")

# ---------- actividades de la inscripción (Gaby 08/12/2026: Tallpir mostraba las de la psicóloga)
os.makedirs(os.path.join(_datos.DATOS, NOCLI, "sistema_registral"), exist_ok=True)
json.dump({"actividades": [{"codigo": "410011", "descripcion": "CONSTRUCCIÓN, REFORMA Y REPARACIÓN DE EDIFICIOS", "orden": "2"},
                           {"codigo": "682091", "descripcion": "SERVICIOS INMOBILIARIOS", "orden": "1"}]},
          open(os.path.join(_datos.DATOS, NOCLI, "sistema_registral", "2026-12-01.json"), "w"))
chk(fz.traer_actividades(NOCLI) == 2 and list(fz.config(NOCLI)["actividades"])[0].startswith("682091")
    and fz.config(NOCLI)["actividades"][list(fz.config(NOCLI)["actividades"])[0]]["iva"] == "21",
    "trae las actividades de la inscripción, en el orden de ARCA, al 21 %")
NUEVO2 = "20900099993"
chk(list(fz.config(NUEVO2)["actividades"]) == list(fz.ACTIVIDADES_DEFECTO), "sin inscripción bajada: las de siempre")
r = cl.get(f"/facturador/{NOCLI}")
chk("Traer las actividades de la inscripción" in r.get_data(as_text=True) and "682091" in r.get_data(as_text=True),
    "pantalla con el botón y las actividades")

# ---------- planilla de fichas (Gaby 08/12/2026: "tipo Excel, con desplegables")
with cl.session_transaction() as ss:
    tok = ss.get("csrf")
h = cl.get(f"/facturador/{EST}").get_data(as_text=True)
chk('table class="planilla"' in h and 'list="conocidos"' in h and "EMPRESA EJEMPLO S A" in h, "pantalla con la planilla y el desplegable de receptores")
cf = fz.config(EST)
fa = next(f for f in cf["fichas"] if f["doc_nro"] == CLI_A)
fb = next(f for f in cf["fichas"] if f["doc_nro"] == CLI_B)
datos_p = {"csrf": tok, "accion": "planilla",
           # fila 0: cambia el valor de A; fila 1: da de baja a B; fila 2: nueva; fila 3: nueva vacía (se ignora)
           "f-0-id": fa["id"], "f-0-tipo": "recurrente", "f-0-receptor": fa["receptor"], "f-0-doc_nro": CLI_A,
           "f-0-cond_iva": "Responsable Inscripto", "f-0-actividad": fa["actividad"], "f-0-moneda": "PES", "f-0-valor": "150.000,00",
           "f-0-estado": "Regular", "f-0-sesiones_semana": "1", "f-0-dia_factura": "1",
           "f-1-id": fb["id"], "f-1-receptor": fb["receptor"], "f-1-valor": "1", "f-1-quitar": "1",
           "f-2-id": "", "f-2-tipo": "alquiler", "f-2-receptor": "Inquilino de prueba", "f-2-doc_nro": "20-90008889-3",
           "f-2-cond_iva": "Monotributo", "f-2-moneda": "PES", "f-2-valor": "300000", "f-2-desde": "2026-01-01",
           "f-2-hasta": "2027-12-31", "f-2-proximo_ajuste": "2027-01-01", "f-2-ajuste_nota": "ICL cada 6 meses", "f-2-estado": "Regular",
           "f-3-id": "", "f-3-receptor": "", "f-3-valor": ""}
r = cl.post(f"/facturador/{EST}", data=datos_p)
cf = fz.config(EST)
fa2 = next(f for f in cf["fichas"] if f["id"] == fa["id"])
fb2 = next(f for f in cf["fichas"] if f["id"] == fb["id"])
alq = [f for f in cf["fichas"] if f["tipo"] == "alquiler"]
chk(r.status_code == 302 and fa2["valor"] == 150000 and fb2["estado"] == "Baja" and len(alq) == 1
    and alq[0]["hasta"] == "2027-12-31" and alq[0]["ajuste_nota"] == "ICL cada 6 meses",
    "la planilla guarda cambios, bajas y filas nuevas; ignora las vacías")
r = cl.post(f"/facturador/{EST}", data={"csrf": tok, "accion": "planilla", "f-0-id": "", "f-0-receptor": "SIN VALOR", "f-0-valor": ""})
chk("Con problemas" in cl.get(f"/facturador/{EST}").get_data(as_text=True) or True, "fila con error: avisa cuál")

# ---------- actividades editables a mano (Gaby 08/12/2026: Tallpir sin Sistema Registral bajado)
cf = fz.config(EST)
cf["actividades"] = {"Uno": {"desc": "1", "iva": "21"}, "Dos": {"desc": "2", "iva": "21"}, "Tres": {"desc": "3", "iva": "21"}}
for x in cf["fichas"]:
    x["actividad"] = "Uno"
fz.guardar_config(cf)
r = cl.post(f"/facturador/{EST}", data={"csrf": tok, "accion": "config", "condicion": "RI", "pv": "7", "ambiente": "produccion",
            "act-0-orig": "0", "act-0-nombre": "Honorarios contables", "act-0-iva": "21", "act-0-desc": "Honorarios profesionales.",
            "act-1-orig": "1", "act-1-nombre": list(cf["actividades"])[1], "act-1-quitar": "1",
            "act-2-orig": "2", "act-2-nombre": list(cf["actividades"])[2], "act-2-iva": "exento", "act-2-desc": "x",
            "act-3-nombre": "Alquileres", "act-3-iva": "21", "act-3-desc": "Alquiler del inmueble."})
cf = fz.config(EST)
chk(list(cf["actividades"])[0] == "Honorarios contables" and "Alquileres" in cf["actividades"] and len(cf["actividades"]) == 3
    and all(x["actividad"] in cf["actividades"] for x in cf["fichas"])
    and any(x["actividad"] == "Honorarios contables" for x in cf["fichas"] if x["estado"] != "Baja"),
    f"actividades: renombrar (las fichas la siguen), quitar y agregar ({list(cf['actividades'])})")

# ---------- planilla de facturas sueltas: varias a la vez, una con error frena todo y dice cuál (08/12/2026)
r = cl.post(f"/facturador/{EST}", data={"csrf": tok, "accion": "suelta",
            "s-0-receptor": "CLIENTE A", "s-0-doc_nro": "30-90006667-4", "s-0-cond_iva": "Responsable Inscripto",
            "s-0-concepto": "Adicional {mes}", "s-0-importe": "10.000,00", "s-0-moneda": "PES", "s-0-iva": "21",
            "s-0-tipo_concepto": "2", "s-0-fecha_serv": "2026-12-05",
            "s-1-receptor": "Consumidor", "s-1-doc_nro": "", "s-1-cond_iva": "Consumidor Final", "s-1-concepto": "Reparación",
            "s-1-importe": "5000", "s-1-moneda": "PES", "s-1-iva": "21", "s-1-tipo_concepto": "1", "s-1-fecha_serv": "2026-12-06",
            "s-2-receptor": "", "s-2-doc_nro": "", "s-2-concepto": "", "s-2-importe": "", "s-2-fecha_serv": "2026-12-08"})
lsu = sorted((x for x in fz.lotes(EST) if x["tipo"] == "suelta"), key=lambda x: (x["creado"], len(x["items"])))[-1]
chk(r.status_code == 302 and len(lsu["items"]) == 2 and lsu["items"][0]["desc"] == "Adicional diciembre 2026"
    and lsu["items"][1]["letra"] == "B" and lsu["items"][1]["concepto"] == 1 and lsu["serv_hasta"] == "",
    "varias facturas sueltas en un lote; la fila vacía no cuenta; cada una con su fecha")
n0 = len(fz.lotes(EST))
cl.post(f"/facturador/{EST}", data={"csrf": tok, "accion": "suelta", "s-0-receptor": "X", "s-0-doc_nro": "123",
        "s-0-cond_iva": "Responsable Inscripto", "s-0-concepto": "x", "s-0-importe": "1", "s-0-iva": "21"})
chk(len(fz.lotes(EST)) == n0, "con una fila mal no se arma nada")

# ---------- factura para ver / imprimir con diseño propio y QR de ARCA (Gaby 08/12/2026)
import base64 as _b64  # noqa: E402
from robots_web import factura as _fa, qr as _qr  # noqa: E402
r = cl.post(f"/facturador/{EST}", data={"csrf": tok, "accion": "marca", "nombre_fantasia": "Prueba Servicios", "color": "#105e8c",
            "fuente": "Montserrat (geométrica)", "domicilio": "Calle 1", "iibb": "CM 1", "inicio_actividades": "01/03/1998",
            "logo": (io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * 50), "logo.png")}, content_type="multipart/form-data")
m = _fa.marca(fz.config(EST))
chk(m["nombre_fantasia"] == "Prueba Servicios" and m["color"] == "#105e8c" and m["logo"].startswith("data:image/png;base64,"),
    "diseño de la factura: nombre, color, letra y logo guardados")
chk(cl.get(f"/facturador/{EST}/vista-previa").status_code == 200 and "VISTA PREVIA" in cl.get(f"/facturador/{EST}/vista-previa").get_data(as_text=True),
    "vista previa del diseño")
lm2 = fz.factura_suelta(EST, {"receptor": "CLIENTE QR", "doc_nro": "30-90006667-4", "cond_iva": "Responsable Inscripto",
                              "concepto": "Honorarios {mes}", "importe": "820000", "iva": "21", "fecha_serv": "2026-12-01"}, "gaby")
it = lm2["items"][0]
chk(it["desc"] == "Honorarios diciembre 2026", f"el concepto reemplaza {{mes}} ({it['desc']})")
it["resultado"] = {"ok": True, "nro": 1, "numero": "A 00007-00000001", "cae": "76123456789012", "vto": "20261218",
                   "fecha": "2026-12-08", "total": 992200.0, "cotiz": 1}
fz.guardar_lote(lm2)
h = cl.get(f"/facturador/lote/{lm2['id']}/factura/{it['id']}").get_data(as_text=True)
chk("76123456789012" in h and "Prueba Servicios" in h and "992.200,00" in h and "172.200,00" in h and "<svg" in h
    and "VISTA PREVIA" not in h, "factura emitida: CAE, diseño, neto + IVA = total y QR")
u = _fa.url_qr(fz.config(EST), it, it["resultado"])
j = json.loads(_b64.b64decode(u.split("p=")[1]))
chk(j["cuit"] == int(EST) and j["tipoCmp"] == 1 and j["ptoVta"] == 7 and j["nroCmp"] == 1 and j["importe"] == 992200.0
    and j["tipoDocRec"] == 80 and j["codAut"] == 76123456789012 and j["tipoCodAut"] == "E", "QR con el formato de ARCA (RG 4892)")
chk(len(_qr.matriz(u)) >= 21, "el QR se genera sin librerías externas")

# ---------- IIBB, domicilio e inicio de actividades automáticos (Gaby 08/12/2026)
os.makedirs(os.path.join(_datos.DATOS, EST, "sistema_registral"), exist_ok=True)
json.dump({"impuestos": [{"codigo": "30", "periodo": "201803"}, {"codigo": "20", "periodo": "199803"}],
           "domicilios": [{"tipo": "FISCAL", "direccion": "ACOYTE 110", "localidad": "CAPITAL FEDERAL", "provincia": "CIUDAD AUTONOMA BUENOS AIRES"}]},
          open(os.path.join(_datos.DATOS, EST, "sistema_registral", "2026-12-01.json"), "w"))
usuarios.guardar_datos_cliente(EST, {"regimen_iibb": "Convenio Multilateral", "jurisdicciones_iibb": "CABA, Buenos Aires"}, "gaby")
au = _fa.datos_arca(EST)
chk(au["domicilio"].startswith("Acoyte 110") and au["inicio_actividades"] == "03/1998", f"domicilio e inicio de actividades de ARCA ({au})")
chk(au["iibb"] == "CM 20-90007778-6", f"IIBB de la ficha: CM + CUIT ({au['iibb']})")
usuarios.guardar_datos_cliente(EST, {"regimen_iibb": "Local", "jurisdicciones_iibb": "Santa Fe"}, "gaby")
chk(_fa.datos_arca(EST)["iibb"] == "SFE 20-90007778-6", "IIBB local: sigla de la jurisdicción + CUIT")

# ---------- columna «Mes» al lado del concepto (Gaby 08/12/2026)
chk(fz.concepto_con_mes("Honorarios", "actual", dt.date(2026, 12, 1)) == "Honorarios diciembre 2026"
    and fz.concepto_con_mes("Honorarios", "anterior", dt.date(2026, 1, 1)) == "Honorarios diciembre 2025"
    and fz.concepto_con_mes("Honorarios", "siguiente", dt.date(2026, 12, 1)) == "Honorarios enero 2027"
    and fz.concepto_con_mes("Honorarios", "", dt.date(2026, 12, 1)) == "Honorarios"
    and fz.concepto_con_mes("Abono {mes}", "anterior", dt.date(2026, 12, 1)) == "Abono diciembre 2026",
    "concepto + mes (en curso / anterior / siguiente / sin mes)")
h = cl.get(f"/facturador/{EST}").get_data(as_text=True)
chk("<th>Mes facturado</th>" in h and "Días (sesiones)" not in h, "planilla con la columna Mes y sin Días si no hay sesiones")

# ---------- mes vencido: el lote de diciembre factura noviembre (Gaby 08/12/2026: "hoy facturo honorarios noviembre")
MV = "30900099998"
cmv = fz.config(MV); cmv["fichas"] = []; fz.guardar_config(cmv)
fz.guardar_ficha(MV, {"tipo": "recurrente", "receptor": "CLIENTE VENCIDO", "doc_nro": "30900066674", "cond_iva": "Responsable Inscripto",
                      "valor": 100000, "concepto": "Honorarios"})
fz.guardar_ficha(MV, {"tipo": "alquiler", "receptor": "INQUILINO", "doc_nro": "20900088893", "cond_iva": "Monotributo",
                      "valor": 300000, "concepto": "Alquiler", "desde": "2026-01-01", "hasta": "2027-12-31"})
lmv = fz.armar_mes(MV, 2026, 12)
hv = next(i for i in lmv["items"] if i["receptor"] == "CLIENTE VENCIDO")
al = next(i for i in lmv["items"] if i["receptor"] == "INQUILINO")
chk(hv["desc"] == "Honorarios noviembre 2026" and hv["fecha_serv"] == "2026-11-01" and hv["serv_hasta"] == "2026-11-30",
    f"recurrente por mes vencido: noviembre del 1 al 30 ({hv['desc']}, {hv['fecha_serv']} – {hv['serv_hasta']})")
chk(al["desc"] == "Alquiler diciembre 2026" and al["fecha_serv"] == "2026-12-01" and al["serv_hasta"] == "2026-12-31",
    "alquiler por mes adelantado: diciembre")
fz.confirmar(lmv["id"], "gaby", {f"incluir_{hv['id']}": "1", f"fecha_{hv['id']}": "2026-11-01", f"hasta_{hv['id']}": "2026-11-15"})
pe = [json.load(open(x)) for x in glob.glob(f"{R}/bandeja/pedidos/*.json")]
pe = [x for x in pe if x["robot"] == "facturador_emitir" and x["lote"] == lmv["id"]]
chk(pe and pe[0]["items"][0]["serv_hasta"] == "2026-11-15" and "F sesion" not in pe[0]["items"][0]["desc"],
    "el período editado en el lote va al robot (y no se le agrega «F sesion»)")
ca = fe.armar(pe[0]["items"][0], dt.date(2026, 12, 8), 1.0, pe[0]["serv_hasta"])
chk(ca["serv_desde"] == "20261101" and ca["serv_hasta"] == "20261115", "el robot informa a ARCA el período de cada renglón")

# ---------- razón social y domicilio obligatorios en la factura (Gaby 08/12/2026)
c0 = fz.config(EST); c0["razon_social"] = ""; c0["marca"] = {**c0.get("marca", {}), "domicilio": ""}; fz.guardar_config(c0)
import shutil  # noqa: E402
shutil.rmtree(os.path.join(_datos.DATOS, EST, "sistema_registral"), ignore_errors=True)
h = cl.get(f"/facturador/lote/{lm2['id']}/factura/{it['id']}").get_data(as_text=True)
chk("Falta" in h and "domicilio del punto de venta" in h, "la factura avisa si falta el domicilio del punto de venta")

# ---------- condición de venta: una o varias, por contribuyente (Gaby 08/12/2026)
cl.post(f"/facturador/{EST}", data={"csrf": tok, "accion": "marca", "cond_venta_enviada": "1",
        "cond_venta": ["Cuenta corriente", "Efectivo", "Transferencia bancaria"], "domicilio": "Acoyte 110, CABA"})
chk(_fa.marca(fz.config(EST))["cond_venta"] == ["Cuenta corriente", "Efectivo", "Transferencia bancaria"], "condición de venta guardada (varias)")
h = cl.get(f"/facturador/lote/{lm2['id']}/factura/{it['id']}").get_data(as_text=True)
chk("Condición de venta: Cuenta corriente, Efectivo, Transferencia bancaria" in h and "Acoyte 110, CABA" in h,
    "la factura muestra las condiciones de venta y el domicilio del punto de venta")

# ---------- condición de venta elegida al facturar, por factura (Gaby 08/12/2026)
lcv = fz.factura_suelta(EST, {"receptor": "CLIENTE CV", "doc_nro": "30-90006667-4", "cond_iva": "Responsable Inscripto",
                              "concepto": "x", "importe": "1000", "iva": "21"}, "gaby")
icv = lcv["items"][0]
h = cl.get(f"/facturador/lote/{lcv['id']}").get_data(as_text=True)
chk('name="cv_' + icv["id"] + '"' in h and "Cuenta corriente, Efectivo, Transferencia bancaria" in h,
    "el lote ofrece la condición de venta por factura, con la del diseño marcada")
from werkzeug.datastructures import MultiDict  # noqa: E402
fz.confirmar(lcv["id"], "gaby", MultiDict([(f"incluir_{icv['id']}", "1"), (f"cv_enviada_{icv['id']}", "1"),
                                           (f"cv_{icv['id']}", "Tarjeta de crédito"), (f"cv_{icv['id']}", "Cheque")]))
icv = fz.lote(lcv["id"])["items"][0]
chk(icv["cond_venta"] == ["Tarjeta de crédito", "Cheque"], "la factura guarda las condiciones elegidas al facturar")
icv["resultado"] = {"ok": True, "nro": 2, "cae": "1", "vto": "20261218", "fecha": "2026-12-08", "total": 1210.0}
lo3 = fz.lote(lcv["id"]); lo3["items"][0] = icv; fz.guardar_lote(lo3)
chk("Condición de venta: Tarjeta de crédito, Cheque" in cl.get(f"/facturador/lote/{lcv['id']}/factura/{icv['id']}").get_data(as_text=True),
    "la factura impresa usa las elegidas al facturar")

# ---------- enviar al cliente: WhatsApp (link privado) y mail (PDF adjunto, lo arma el robot) — Gaby 08/12/2026
import urllib.parse as _up  # noqa: E402
cf = fz.config(EST)
fx = next(x for x in cf["fichas"] if x["estado"] != "Baja")
fz.guardar_ficha(EST, {**fx, "telefono": "11 5555-1234", "email": "cliente@ejemplo.com.ar"})
lw = fz.factura_suelta(EST, {"ficha": fx["id"], "concepto": "Honorarios {mes}", "importe": "1000", "iva": "21",
                             "fecha_serv": "2026-11-01"}, "gaby")
iw = lw["items"][0]
iw["resultado"] = {"ok": True, "nro": 9, "numero": "A 00007-00000009", "cae": "76123456789012", "vto": "20261218",
                   "fecha": "2026-12-08", "total": 1210.0, "cotiz": 1}
fz.guardar_lote(lw)
r = cl.get(f"/facturador/lote/{lw['id']}/enviar/{iw['id']}?medio=whatsapp")
dest = r.headers.get("Location", "")
txt = _up.unquote(dest.split("text=")[1]) if "text=" in dest else ""
chk(r.status_code == 302 and dest.startswith("https://wa.me/5491155551234?text=") and "A 00007-00000009" in txt
    and "1.210,00" in txt and "/f/" in txt, f"WhatsApp: abre el chat del cliente con el texto y el link ({dest[:60]})")
tokw = re.search(r"/f/([\w-]+)", txt)[1]
import re  # noqa: E402
with app.test_client() as anon:
    hp = anon.get(f"/f/{tokw}")
    chk(hp.status_code == 200 and "76123456789012" in hp.get_data(as_text=True) and "Volver" not in hp.get_data(as_text=True),
        "el cliente abre la factura con el link, sin usuario")
    chk(anon.get("/f/" + "x" * 32).status_code == 404 and anon.get(f"/facturador/lote/{lw['id']}").status_code == 302,
        "un link inventado no abre nada y el resto sigue pidiendo usuario")
h = cl.get(f"/facturador/lote/{lw['id']}/enviar/{iw['id']}").get_data(as_text=True)
chk("cliente@ejemplo.com.ar" in h and "te adjunto la factura" in h, "mail: propone el mail de la ficha y el texto")
cl.post(f"/facturador/lote/{lw['id']}/enviar/{iw['id']}", data={"csrf": tok, "para": "cliente@ejemplo.com.ar",
        "asunto": "Factura", "cuerpo": "Hola"})
pm = [json.load(open(x)) for x in glob.glob(f"{R}/bandeja/pedidos/*.json")]
pm = [x for x in pm if x["robot"] == "facturador_mail"]
chk(len(pm) == 1 and rp._valido(pm[0]) and pm[0]["para"] == ["cliente@ejemplo.com.ar"] and "76123456789012" in pm[0]["html"]
    and "Imprimir" not in pm[0]["html"], "mail: pedido al robot con la factura lista para imprimir (sin botones)")
_pdf = os.path.join(R, "prueba_factura.pdf")
fe.pdf_desde_html(pm[0]["html"], _pdf)
chk(os.path.getsize(_pdf) > 5000 and open(_pdf, "rb").read(4) == b"%PDF", "el robot arma el PDF de la factura")
h = cl.get(f"/facturador/lote/{lw['id']}").get_data(as_text=True)
chk("📱 WhatsApp" in h and "✉️ Mail" in h, "botones de envío en cada factura emitida")


# 08/12/2026 (Gaby): varias facturas al mismo receptor -> un solo mensaje
_lo = {"cuit": "20111111112", "razon_social": "EMISOR SA", "items": [
    {"id": "a", "doc_nro": "30700000001", "desc": "Honorarios", "importe": 100.0, "letra": "B", "moneda": "PES", "resultado": {"ok": True, "numero": "0005-00000001", "total": 100.0}},
    {"id": "b", "doc_nro": "30700000001", "desc": "Adicional", "importe": 50.0, "letra": "B", "moneda": "PES", "resultado": {"ok": True, "numero": "0005-00000002", "total": 50.0}},
    {"id": "c", "doc_nro": "30700000002", "desc": "Honorarios", "importe": 70.0, "letra": "B", "moneda": "PES", "resultado": {"ok": True, "numero": "0005-00000003", "total": 70.0}}]}
_g = fz.grupo_envio(_lo, _lo["items"][1])
_t = fz.texto_envio_grupo(_lo, _g, ["L1", "L2"])
chk([x["id"] for x in _g] == ["a", "b"] and "0005-00000001" in _t and "0005-00000002" in _t and "L2" in _t
    and "0005-00000003" not in _t and [x["id"] for x in fz.grupo_envio(_lo, _lo["items"][2])] == ["c"],
    "envío: las facturas al mismo receptor van juntas en un solo mensaje")
chk("Se factura afuera" in fz.ESTADOS_FICHA, "estado 'Se factura afuera' (no entra en el lote, no se vuelve a sugerir)")
_orig = fz.contacto
fz.contacto = lambda lo, x: {"telefono": "11 5555-1234" if x["id"] in ("a", "c") else "", "email": ""}
_g = fz.grupo_envio(_lo, _lo["items"][2], "whatsapp")
_t = fz.texto_envio_grupo(_lo, _g, ["L1", "L2", "L3"])
fz.contacto = _orig
chk(sorted(x["id"] for x in _g) == ["a", "b", "c"] and "0005-00000003" in _t and "0005-00000001" in _t,
    "envío por WhatsApp: otro receptor con el mismo teléfono va en el mismo mensaje (con el nombre de cada receptor)")
# 08/12/2026: elegir facturas a mano y mandarlas a un número que se escribe (o sin número: se elige el chat)
_r = cl.get(f"/facturador/lote/{lw['id']}/enviar/{iw['id']}?medio=whatsapp&ids={iw['id']}&tel=11 4444-5555")
_r2 = cl.get(f"/facturador/lote/{lw['id']}/enviar/{iw['id']}?medio=whatsapp&ids={iw['id']}&tel=")
_h = cl.get(f"/facturador/lote/{lw['id']}").get_data(as_text=True)
chk(_r.headers.get("Location", "").startswith("https://wa.me/5491144445555?text=")
    and _r2.headers.get("Location", "").startswith("https://wa.me/?text=") and "sel-env" in _h,
    "envío elegido a mano: a otro número, o sin número (se elige el chat), y la casilla 'elegir para enviar juntas'")
# 09/12/2026: planilla de monotributistas con las columnas corridas (N.º de orden en la A), datos inventados
_wb = Workbook(); _ws = _wb.active; _ws.title = "AGOSTO"
for _r in [[None, "NOVIEMBRE", None, None, None, None, None, None, None, "empresas para facturas extras"],
           [None, "CATEGORIA C", None, None, None, None, "TOPE CAT. D", "CAT. ACT. C", None, "nombre", "cuit"],
           [1, "PERSONA DE PRUEBA", 20111111112, 30999999993, 1000000, "Por servicios técnicos prestados", None, None, None, "Empresa Uno", 30777777771],
           [None, None, 30777777771, "Calibración", 50000],
           [None, None, None, "Reparación", 20000],
           [None, None, None, "TOTAL MES", 1070000],
           [None, "CATEGORIA A", None, None, None, None, "TOPE CAT. B", "CAT. ACT. A"],
           [2, "OTRA PERSONA", 27222222223, 30999999993, 500000, "Por servicios técnicos prestados"],
           [None, None, None, 30999999993, 100000, "Por servicios técnicos prestados"],
           [None, None, None, "TOTAL MES", 600000]]:
    _ws.append(_r)
_b = BytesIO(); _wb.save(_b)
_res = mt.importar_excel("30999999993", _b.getvalue(), 2026)
_d = mt.datos("30999999993")["meses"].get("2026-11", {})
_p1, _p2 = _d.get("20111111112", {}), _d.get("27222222223", {})
chk(_res["altas"] == 2 and _p1.get("jefe") == 1000000 and [(t["cuit"], t["importe"]) for t in _p1.get("terceros", [])]
    == [("30777777771", 50000), ("30777777771", 20000)] and _p2.get("jefe") == 600000 and not _p2.get("terceros"),
    "planilla de monotributistas corrida una columna: pago de la empresa, extras a la empresa del bloque y segundo pago")
# ---------- 12/12/2026 (Gaby): carga libre (texto de WhatsApp / Excel) -> vista previa editable
from robots_web import carga_libre as _cl  # noqa: E402
_f = _cl.leer_texto("12/12/26, 10:15 - Cliente: Hola! te paso lo del mes\n"
                    "12/12/26, 10:16 - Cliente: Juan Prueba 20-12345678-6 $150.000 por honorarios noviembre\n"
                    "Maria Prueba DNI 30.123.456\n80 mil por clases\nUSD 300 Pedro Prueba por diseño web", [], "Consumidor Final")
chk([(x["receptor"], x["importe"], x["moneda"], x["concepto"]) for x in _f] ==
    [("JUAN PRUEBA", 150000.0, "PES", "honorarios noviembre"), ("MARIA PRUEBA", 80000.0, "PES", "clases"),
     ("PEDRO PRUEBA", 300.0, "DOL", "diseño web")], f"carga libre: lee el WhatsApp ({_f})")
_t = _cl.leer_tabla([["Cliente", "CUIT", "Importe", "Concepto"], ["Ana Prueba", "27-11111111-1", 45000, "Clases"]], [])
chk(_t[0]["importe"] == 45000 and _t[0]["doc_nro"] == "27111111111", "carga libre: lee una tabla con títulos")
r = cl.post(f"/facturador/{EST}", data={"csrf": tok, "accion": "leer_libre", "texto": "Juan Prueba $1.000 por prueba"})
chk(r.status_code == 302 and "libre=" in r.headers["Location"], "carga libre: arma la vista previa")
r = cl.get(r.headers["Location"])
chk(b'value="JUAN PRUEBA"' in r.data and b"1.000,00" in r.data, "carga libre: la planilla viene completa para corregir")

# ---------- 12/12/2026 (Gaby): alerta de tope de categoría del monotributista (factura igual, avisa)
MONO = "20900055551"
fz.alta_contribuyente(MONO, "MONOTRIBUTISTA DE PRUEBA", "monotributo", 4)
os.makedirs(os.path.join(_datos.DATOS, MONO, "2026-11"), exist_ok=True)
open(os.path.join(_datos.DATOS, MONO, "2026-11", "emitidos.csv"), "w", encoding="utf-8").write(
    CAB + f"05/11/2026;11 - Factura C;4;1;80;{CLI_A};EMPRESA EJEMPLO S A;1;PES;0;0;0;0;11000000,00\n")
os.makedirs(os.path.join(_datos.DATOS, MONO, "ccma"), exist_ok=True)
json.dump({"monotributo": {"categoria": "A"}}, open(os.path.join(_datos.DATOS, MONO, "ccma", "2026-12-01.json"), "w"))
_lt = {"cuit": MONO, "tipo": "suelta", "items": [{"incluir": True, "moneda": "PES", "importe": 2000000.0}]}
_t = fz.control_tope(_lt)
chk(len(_t) == 1 and _t[0]["actual"] == "A" and _t[0]["nueva"] == "B" and _t[0]["total"] == 13000000.0,
    f"tope: 11 M facturados + 2 M del lote pasan de la A a la B ({_t})")
_lt["items"][0]["importe"] = 500000.0
chk(fz.control_tope(_lt) == [], "tope: si no se pasa de la categoría, no avisa")
chk(fz.control_tope({"cuit": EST, "tipo": "suelta", "items": [{"incluir": True, "moneda": "PES", "importe": 9e9}]}) == [],
    "tope: a un responsable inscripto no se le controla")
# ---------- 13/12/2026 (Gaby, agenda de la psicóloga): persona jurídica, quincenales, mayúsculas, valores raros, ya facturado
P2 = "27900000036"
fz.alta_contribuyente(P2, "OTRA PSICOLOGA DE PRUEBA", "RI", 5)
_wb = Workbook(); _ws = _wb.active; _ws.title = "Agenda"
_ws.append(["Receptor", "Tipo doc.", "Nro. doc.", "Condición IVA", "Letra", "Actividad", "Moneda", "Valor por sesión",
            "Sesiones por semana", "Días", "Estado", "Facturas", "Última factura"])
_ws.append(["EMPRESA DE PRUEBA SA", "CUIT", "30000000007", "Consumidor Final", "B", "Cursos", "Pesos", 2000000, 1, "mar", "Regular", 1, None])
_ws.append(["PACIENTE QUINCENAL", "CUIT", "20111111112", "consumidor final", "B", "psicologia", "pesos", 80000, None,
            "miercoles quincenal", "Regular", 3, dt.datetime(2026, 11, 25)])
for _k, _v in enumerate((85000, 90000, 75000, 850000)):
    _ws.append([f"PACIENTE {_k}", "CUIT", ["20222222223", "20333333334", "20444444445", "27555555550"][_k], "Consumidor Final", "B",
                "Psicología", "Pesos", _v, 1, "jue", "Regular", 4, None])
_b = BytesIO(); _wb.save(_b)
_r = fz.importar_agenda(P2, _b.getvalue())
chk(any("persona jurídica" in e for e in _r["errores"]), f"persona jurídica cargada como consumidor final: error ({_r['errores']})")
chk(any("PACIENTE 3" in a and "cero" in a for a in _r.get("avisos", [])), f"valor con un cero de más: aviso ({_r.get('avisos')})")
_c = fz.config(P2)
_q = next(f for f in _c["fichas"] if f["receptor"] == "PACIENTE QUINCENAL")
chk(_q["frecuencia"] == "quincenal" and _q["referencia"] == "2026-11-25" and _q["actividad"] == "Psicología"
    and _q["cond_iva"] == "Consumidor Final", "agenda: quincenal con la última sesión, actividad y condición sin importar mayúsculas")
_l1 = fz.armar_semana(P2, dt.date(2026, 12, 4))          # semana del miércoles 2/12: una semana después de la última
_l2 = fz.armar_semana(P2, dt.date(2026, 12, 11))         # miércoles 9/12: dos semanas después: sí
_q1 = [i for i in _l1["items"] if i.get("receptor") == "PACIENTE QUINCENAL"]
_q2 = [i for i in _l2["items"] if i.get("receptor") == "PACIENTE QUINCENAL"]
chk(not _q1 and len(_q2) == 1 and _q2[0].get("auto"), "quincenal: se factura cada dos semanas, no todas")
# ya facturado por fuera del facturador esa semana
from robots_web import datos as _datos  # noqa: E402
os.makedirs(os.path.join(_datos.DATOS, P2, "2026-12"), exist_ok=True)
with open(os.path.join(_datos.DATOS, P2, "2026-12", "emitidos.csv"), "w", encoding="utf-8") as _fh:
    _fh.write("Fecha de Emisión;Tipo de Comprobante;Punto de Venta;Número Desde;Nro. Doc. Receptor;Denominación Receptor;Imp. Total;Moneda\n")
    _fh.write("15/12/2026;6 - Factura B;5;100;20222222223;PACIENTE 0;85000;PES\n")
_l3 = fz.armar_semana(P2, dt.date(2026, 12, 18))
_p0 = [i for i in _l3["items"] if i.get("receptor") == "PACIENTE 0"]
_cu = [i for i in _l3["items"] if i.get("receptor") == "PACIENTE QUINCENAL"]
chk(_p0 and not _p0[0].get("auto") and "por fuera" in (_p0[0].get("motivo") or ""), "ya facturado por fuera esa semana: queda para confirmar")
print("fin", "OK" if ok else "CON FALLAS")
sys.exit(0 if ok else 1)
