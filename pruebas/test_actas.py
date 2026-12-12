"""Repositorio de actas (12/12/2026): modelos, historial, escaneo, Word y recordatorios. Datos inventados."""
import datetime as dt
import io
import os
import sys
import tempfile

R = tempfile.mkdtemp()
os.environ["ROBOTS_WEB_DATOS"] = R
os.environ.setdefault("ROBOTS_DATOS", os.path.join(R, "datos"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from robots_web import actas as ac  # noqa: E402

ac.BASE = os.path.join(R, "actas")
ok = True


def chk(c, m):
    global ok
    print(("✔ " if c else "✘ ") + m)
    ok = ok and bool(c)


chk(ac.en_letras(2400000) == "dos millones cuatrocientos mil", "en letras: 2.400.000")
chk(ac.pesos(21) == "pesos veintiún ($ 21.-)" and ac.pesos(32000, "DOL").startswith("USD 32.000 (dólares"), "pesos y dólares en letras")
C = "30999999993"
ac.guardar_sociedad(C, {"tipo": "S.R.L.", "denominacion": "EJEMPLO S.R.L.", "cierre": "31/12", "mandato_vence": "2026-07-01",
                        "autoridades-0-cargo": "Socio Gerente", "autoridades-0-nombre": "Juan Prueba",
                        "socios-0-nombre": "Juan Prueba", "socios-0-cantidad": "108000", "socios-0-valor": "1",
                        "socios-1-nombre": "Ana Prueba", "socios-1-cantidad": "12000", "socios-1-valor": "1"})
t = ac.armar(C, "balance", {"fecha": "2026-03-20", "cierre_ejercicio": "2025-12-31", "resultado": "10.000.000",
                            "honorarios": "2400000", "continuidad": "si"})
chk("REUNIÓN DE SOCIOS" in t and "EJEMPLO S.R.L." in t and "31 de Diciembre de 2025" in t, "balance: encabezado y ejercicio")
chk("Reserva Legal" in t and "($ 24.000.-)" in t, "balance: reserva legal 5 % con tope del 20 % del capital (art. 70)")
chk("108.000 Cuotas Sociales" in t and "90 % del Capital Social" in t and "Juan Prueba y Ana Prueba" in t,
    "asistencia con cuotas, porcentajes y los dos firmantes")
chk("art. 237" not in t, "S.R.L.: sin la convocatoria del art. 237 (es de S.A.)")
ac.guardar_sociedad(C, {"tipo": "S.A."})
t = ac.armar(C, "aumento_capital", {"monto": "1.000.000", "aportes": "Juan Prueba: 900000\nAna Prueba: 100000"})
chk("ACTA DE ASAMBLEA" in t and "art. 237" in t and "Acciones" in t and "ANEXO" in t and "⚠" not in t,
    "S.A.: asamblea con art. 237, acciones y anexo del aumento que cuadra")
for tipo in ac.MODELOS:
    chk(len(ac.armar(C, tipo, {"fecha": "2026-05-01"})) > 200, f"modelo {tipo}: arma sin datos opcionales")
a = ac.nueva(C, "balance", {"fecha": "2026-04-10", "cierre_ejercicio": "2025-12-31"}, "prueba")
chk(not [x for x in ac.recordatorios(C, dt.date(2026, 4, 20)) if "balance" in x["texto"]],
    "con el acta del balance hecha, no hay recordatorio del balance")
ac.actualizar(C, a["id"], {"texto": "texto corregido"}, "prueba")
chk(ac.acta(C, a["id"])[1]["texto"] == "texto corregido", "el borrador se puede corregir")
ac.guardar_escaneo(C, a["id"], "firmada.pdf", b"%PDF-1.4 prueba", "prueba")
chk(ac.acta(C, a["id"])[1]["estado"] == "firmada", "al subir el escaneo pasa a firmada")
ac.actualizar(C, a["id"], {"texto": "otro"}, "prueba")
chk(ac.acta(C, a["id"])[1]["texto"] == "texto corregido", "firmada: el texto ya no cambia")
try:
    ac.guardar_escaneo(C, a["id"], "virus.exe", b"x", "prueba")
    chk(False, "rechaza archivos que no son escaneos")
except ac.ErrorActas:
    chk(True, "rechaza archivos que no son escaneos")
r = ac.recordatorios(C, dt.date(2026, 6, 20))
chk(any("mandato" in x["texto"] and x["nivel"] == "amarillo" for x in r) and any("transcribir" in x["texto"] for x in r),
    f"recordatorios: mandato por vencer y firmada sin transcribir ({r})")
C2 = "30888888884"
ac.guardar_sociedad(C2, {"tipo": "S.A.", "cierre": "31/12"})
chk(any(x["nivel"] == "rojo" and "balance" in x["texto"] for x in ac.recordatorios(C2, dt.date(2026, 6, 1))),
    "sin acta del balance pasados 4 meses del cierre: rojo")
try:
    import docx  # noqa: F401
    chk(ac.docx(C, a["id"])[:2] == b"PK", "baja el acta en Word")
except ImportError:
    print("(sin python-docx: no se prueba el Word)")
try:
    ac.ruta_escaneo(C, "../../etc/passwd")
    chk(False, "no deja leer archivos de afuera")
except ac.ErrorActas:
    chk(True, "no deja leer archivos de afuera")
# estatuto y balance (Gaby 12/12/2026: "subir estatutos y modificaciones y sacás la fecha en que debe renovar")
m = ac.leer_mandato("ARTÍCULO NOVENO: La administración está a cargo de un directorio. Los directores duran tres (3) "
                    "ejercicios en sus funciones y pueden ser reelegidos.")
chk(m.get("ejercicios") == 3, f"estatuto: los directores duran tres ejercicios ({m})")
chk(ac.leer_mandato("La gerencia estará a cargo de uno o más gerentes, socios o no, por tiempo indeterminado.").get("indeterminado"),
    "estatuto: gerentes por tiempo indeterminado")
chk(ac.leer_mandato("Duran en sus cargos 2 ejercicios").get("ejercicios") == 2, "estatuto: con número")
C3 = "30777777771"
ac.guardar_sociedad(C3, {"tipo": "S.A.", "cierre": "31/12", "socios-0-nombre": "Juan Prueba", "socios-0-cantidad": "100", "socios-0-valor": "1"})
doc = ac.subir_documento(C3, "estatuto", "estatuto.txt", "Los directores duran tres ejercicios en sus funciones.".encode(), "prueba")
chk(doc.get("ejercicios") == 3 and ac.leer(C3)["sociedad"]["mandato_ejercicios"] == "3", "estatuto subido: guarda 3 ejercicios")
ac.nueva(C3, "autoridades", {"fecha": "2024-04-20", "nuevas_autoridades": "Presidente: Juan Prueba"}, "prueba")
mv, como = ac.vencimiento_mandato(ac.leer(C3))
chk(mv == dt.date(2027, 4, 30), f"mandato: elegido en 04/2024 (ejercicio 2023) x 3 ejercicios → asamblea del balance 2026, hasta el 30/04/2027 ({mv}, {como})")
r = ac.recordatorios(C3, dt.date(2027, 1, 10))
chk(any("Vence el mandato" in x["texto"] for x in r), "aviso del mandato 4 meses antes")
txt = "ESTADO DE RESULTADOS | 31/12/2025 | 31/12/2024\nVentas | 50.000.000 | 40.000.000\nResultado del ejercicio | 3.250.000,50 | (1.000.000)\n" \
      "Capital social | 100 | 100\nTotal del Patrimonio Neto | 9.876.543,21 | 6.000.000"
b = ac.leer_balance(txt)
chk(b == {"resultado": 3250000.5, "capital": 100.0, "patrimonio_neto": 9876543.21}, f"balance: resultado, capital y PN del año actual ({b})")
chk(ac.leer_balance("Ganancia (Pérdida) del ejercicio | (1.234,00)")["resultado"] == -1234.0, "balance: pérdida entre paréntesis")
ac.subir_documento(C3, "balance", "balance.txt", txt.encode(), "prueba", "2025-12-31")
r = ac.recordatorios(C3, dt.date(2026, 2, 10))
chk(any("Se subió el balance" in x["texto"] for x in r), f"con el balance subido avisa que falta el acta ({r})")
try:
    ac.subir_documento(C3, "estatuto", "viejo.doc", b"x", "prueba")
    chk(False, "un .doc viejo pide guardarlo como .docx")
except ac.ErrorActas as e:
    chk(".docx" in str(e), "un .doc viejo pide guardarlo como .docx")
# importar actas ya hechas (Gaby 12/12/2026)
_acta = ("ACTA DE ASAMBLEA\nEn la ciudad Autónoma de Buenos Aires a los 20 días del mes de Mayo de 2024 y siendo las 12:00 horas se "
         "reúnen en la sede social, en Asamblea General Ordinaria los Señores Socios de PRUEBA IMPORTADA S.A. que figuran en el "
         "Registro de Asistencia. Preside el Acto el Sr. Juan Prueba, quien pone a consideración los puntos del ORDEN DEL DIA:\n"
         "1. Designación de Autoridades societarias. Se propone al Sr. Juan Prueba como Presidente y la Sra. Ana Prueba como "
         "Director Suplente. Los que son aprobados por unanimidad.\n2. Designación de dos Accionistas para firmar el Acta.\n"
         "ASISTENCIA A ASAMBLEA:\nJuan Prueba: 500 Acciones de $ 1 c/u, representando $ 500, equivalente al 50% del Capital Social.\n"
         "Ana Prueba: 500 Acciones de $ 1 c/u, representando $ 500, equivalente al 50% del Capital Social.")
_a = ac.analizar_acta(_acta)
chk(_a["tipo"] == "autoridades" and _a["fecha"] == "2024-05-20" and _a["denominacion"] == "PRUEBA IMPORTADA S.A."
    and len(_a["socios"]) == 2 and [x["cargo"] for x in _a["autoridades"]] == ["Presidente", "Director Suplente"],
    f"importar: lee tipo, fecha, sociedad, socios y autoridades ({_a})")
C4 = "30555555551"
_r = ac.importar_lote([("acta.txt", _acta.encode()), ("modelo.txt", _acta.replace("2024", "202x").encode()),
                       ("otra.txt", _acta.replace("PRUEBA IMPORTADA", "DESCONOCIDA").encode())],
                      [(C4, "PRUEBA IMPORTADA SA"), (C3, "OTRA COSA SRL")], "prueba")
chk([x[0] for x in _r["cargadas"]] == [C4] and len(_r["sin_sociedad"]) == 1 and len(_r["errores"]) == 1,
    f"importar en lote: busca la sociedad por la razón social; el modelo no se carga ({_r})")
_s = ac.leer(C4)["sociedad"]
chk(_s["tipo"] == "S.A." and len(_s["socios"]) == 2 and _s["autoridades"][0]["nombre"] == "Juan Prueba", "importar: completa los datos de la sociedad")
ac.guardar_sociedad(C4, {"mandato_ejercicios": "3", "cierre": "31/12"})
chk(ac.designacion(ac.leer(C4)) == dt.date(2024, 5, 20), "importar: la designación importada cuenta para el mandato")
chk(ac.importar_lote([("acta2.txt", _acta.encode())], [(C4, "PRUEBA IMPORTADA SA")], "prueba")["errores"], "importar: no duplica")
print("fin", "OK" if ok else "CON FALLAS")
sys.exit(0 if ok else 1)
