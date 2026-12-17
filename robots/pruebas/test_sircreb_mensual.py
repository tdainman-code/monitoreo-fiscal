"""SIRCREB / SIRCUPA mensual solo (17/12/2026): meses pedidos, tope de 36 y sin servicio SIFERE Consultas."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
os.environ.setdefault("ROBOTS_DATOS", tempfile.mkdtemp())
from robots import arca, robot_sircreb_mensual as m  # noqa: E402

fallas = 0


def ok(c, t):
    global fallas
    print(("✔ " if c else "✘ ") + t)
    fallas += 0 if c else 1


visto = {}


def falso_ejecutar(usuario, clave, pasos, capturas, visible=False, **_):
    nombre, fn = pasos[0]
    visto["paso"] = nombre
    return {"_reingresos": 0}


arca.ejecutar, original = falso_ejecutar, arca.ejecutar
orig_paso = m.paso
m.paso = lambda cuit, pers, estado: (visto.update(pers=pers) or (lambda ctx, portal: None))
r = m.correr("30000000007", "2026-11", "u", "c", meses=24)
ok(visto["paso"] == "sircreb" and len(visto["pers"]) == 24 and visto["pers"][0] == (2024, 12) and visto["pers"][-1] == (2026, 11),
   "pide los 24 meses que terminan en el último mes cerrado, en orden")
m.correr("30000000007", "2026-11", "u", "c", meses=99)
ok(len(visto["pers"]) == 36, "tope de 36 meses")
m.paso = orig_paso


class Portal:
    pass


class Ctx:
    def on(self, *_):
        pass

    def remove_listener(self, *_):
        pass


def sin_servicio(ctx, portal, nombre):
    raise arca.RequiereIntervencion("no tiene el servicio")


arca.abrir_servicio, orig_abrir = sin_servicio, arca.abrir_servicio
est = {}
m.paso("30000000007", [(2026, 11)], est)(Ctx(), Portal())
ok(est["sircreb"].startswith("SIN SERVICIO"), "sin el servicio SIFERE Consultas: lo dice claro (no es error del robot)")
arca.abrir_servicio, arca.ejecutar = orig_abrir, original
print("fin", "OK" if not fallas else f"{fallas} fallas")
sys.exit(1 if fallas else 0)
