"""Libro IVA (17/12/2026, Gaby): el permiso del Portal IVA vence a los 5 minutos («HTTP ERROR 401 - Token expirado»).
Antes la lista quedaba vacía y los meses salían «no presentado»; ahora el robot entra de nuevo al servicio."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
os.environ.setdefault("ROBOTS_DATOS", tempfile.mkdtemp())
from robots import arca, robot_libro_iva as li  # noqa: E402

fallas = 0


def ok(c, t):
    global fallas
    print(("✔ " if c else "✘ ") + t)
    fallas += 0 if c else 1


class Pagina:
    def __init__(self, texto, url="https://portaliva.arca.gob.ar/iva/#/"):
        self.texto, self.url, self.cerrada = texto, url, False

    def inner_text(self, _):
        return self.texto

    def goto(self, url, **_):
        self.url = url

    def close(self):
        self.cerrada = True

    def wait_for_load_state(self, *_ , **__):
        pass


class Ctx:
    def __init__(self, paginas):
        self.pages = paginas


vencida = Pagina("HTTP ERROR 401 Problem accessing /iva/. Reason: 401 - Token expirado. gen_time: ...")
ok(li._vencido(vencida) and not li._vencido(Pagina("Libro IVA · Declaraciones juradas presentadas")), "reconoce el permiso vencido")

nueva = Pagina("Libro IVA", "https://portaliva.arca.gob.ar/iva/?token=nuevo#/")
abiertas = []
arca.abrir_servicio = lambda ctx, portal, nombre: (abiertas.append(nombre), nueva)[1]
li.elegir_representado = lambda *a, **k: None
li._controlar_cuit = lambda *a, **k: None
li._ir_a_lista = lambda page: None
pg, base = li._volver_a_la_lista(Ctx([vencida]), object(), vencida, "https://portaliva.arca.gob.ar/iva/", "30000000007")
ok(abiertas == ["portal_iva"] and pg is nueva and vencida.cerrada and "token=nuevo" in base,
   "con el permiso vencido entra de nuevo al Portal IVA desde ARCA (y sigue con la página nueva)")
abiertas.clear()
sana = Pagina("Libro IVA")
pg, _ = li._volver_a_la_lista(Ctx([sana]), object(), sana, "https://portaliva.arca.gob.ar/iva/", "30000000007")
ok(not abiertas and pg is sana, "sin permiso vencido vuelve a la lista como siempre (no reabre)")
print("fin", "OK" if not fallas else f"{fallas} fallas")
sys.exit(1 if fallas else 0)
