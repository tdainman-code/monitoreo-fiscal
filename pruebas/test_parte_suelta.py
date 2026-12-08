"""08/12/2026: un pedido de un robot suelto que sale bien borra su error viejo de "Para corregir"."""
import json, os, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
tmp = tempfile.mkdtemp()
os.environ["ROBOTS_DATOS"] = tmp
from robots import correr  # noqa: E402
from robots_web import datos  # noqa: E402
correr.DATOS = datos.DATOS = tmp
C = "20900000017"
os.makedirs(os.path.join(tmp, C))
for _d in ("2026-12-05", "2026-12-06"):     # una falla de delegación se informa a la segunda vez
  with open(os.path.join(tmp, C, f"corrida_todo_{_d}_completo.json"), "w") as _f:
    json.dump({"cuit": C, "fecha": "2026-12-06", "modo": "completo", "mis_retenciones": "x", "sifere": "x",
           "errores": {"mis_retenciones": "SinRepresentado: no figura", "sifere": "SinRepresentado: no está"}},
          _f)
ok = True
def chk(c, m):
    global ok
    print(("✔ " if c else "✘ ") + m); ok = ok and c
antes = {f["parte"] for f in datos.fallas(C)}
time.sleep(0.05)
correr._anotar_parte("mis_retenciones", C, None)
correr._anotar_parte("sifere", C, "SinRepresentado: sigue sin estar")
despues = {f["parte"]: f for f in datos.fallas(C)}
chk({"mis_retenciones", "sifere"} <= antes, "antes: los dos errores")
chk("mis_retenciones" not in despues, "Mis Retenciones salió bien por pedido -> sale de Para corregir")
chk("sifere" in despues and "sigue sin estar" in despues["sifere"].get("texto", ""), "SIFERE falló de nuevo -> queda con el texto nuevo")
chk("cuentas_tributarias" not in despues or "cuentas_tributarias" in antes, "un pedido suelto no toca Cuentas Tributarias")
print("fin", "OK" if ok else "CON FALLAS"); sys.exit(0 if ok else 1)
