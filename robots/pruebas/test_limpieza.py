"""08/12/2026: limpieza de la biblioteca mensual (solo lo anterior a 12 meses y solo de quien ya no necesita 5 años)."""
import os
import sys
import tempfile
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
tmp = tempfile.mkdtemp()
os.environ["ROBOTS_DATOS"] = tmp
from robots import limpieza as l  # noqa: E402
ok = True


def chk(c, m):
    global ok
    print(("✔ " if c else "✘ ") + m)
    ok = ok and c


def tocar(p):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w").close()


A, B = "30700000017", "30700000025"            # A ya tiene los dos cruces de 5 años; B no
for c in (A, B):
    for per in ("2025-10", "2025-12", "2026-11"):
        tocar(os.path.join(tmp, c, per, "recibidos.csv"))
        tocar(os.path.join(tmp, c, "libro_iva", f"{per}.json"))
        tocar(os.path.join(tmp, c, "iva_ddjj", f"{per}.json"))
tocar(os.path.join(tmp, A, "cruce_apoc", "resultado.json"))
tocar(os.path.join(tmp, A, "percepciones_hist", "historico.json"))
n = l.limpiar(forzar=True, hoy=date(2026, 12, 8))
chk(n == 3 and not os.path.exists(os.path.join(tmp, A, "2025-10")) and os.path.exists(os.path.join(tmp, A, "2025-12"))
    and os.path.exists(os.path.join(tmp, A, "libro_iva", "2026-11.json")), "A: se borra solo lo anterior a los últimos 12 meses")
chk(os.path.exists(os.path.join(tmp, B, "2025-10", "recibidos.csv")), "B (le falta un cruce de 5 años): no se toca")
print("fin", "OK" if ok else "CON FALLAS")
sys.exit(0 if ok else 1)
