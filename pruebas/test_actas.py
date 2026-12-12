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
chk(ac.recordatorios(C, dt.date(2026, 4, 20)) == [], "con el acta del balance hecha, no hay recordatorio del balance")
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
print("fin", "OK" if ok else "CON FALLAS")
sys.exit(0 if ok else 1)
