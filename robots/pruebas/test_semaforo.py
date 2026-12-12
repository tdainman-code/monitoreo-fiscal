"""Semáforo compartido de sesiones de ARCA (12/12/2026): una clave, un programa a la vez. Datos inventados."""
import multiprocessing as mp
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from robots import semaforo  # noqa: E402

semaforo.DIR = tempfile.mkdtemp()
res = []


def ok(c, m):
    print(("✔ " if c else "✘ ") + m)
    res.append(bool(c))


def _tener(d, seg):
    semaforo.DIR = d
    with semaforo.ocupar("20999999990", quien="sueldos: prueba"):
        time.sleep(seg)


ok(semaforo.libre("20999999990") and semaforo.estado() == [], "al principio está libre")
p = mp.Process(target=_tener, args=(semaforo.DIR, 4))
p.start()
time.sleep(1)
e = semaforo.estado()
ok(not semaforo.libre("20999999990") and e and e[0]["quien"] == "sueldos: prueba", f"otro programa la tiene y se ve quién ({e})")
try:
    with semaforo.ocupar("20999999990", quien="monitoreo", espera_max=1):
        ok(False, "con espera máxima, si está ocupada se rinde")
except semaforo.Ocupado as x:
    ok("sueldos: prueba" in str(x), "con espera máxima, si está ocupada se rinde y dice quién la tiene")
with semaforo.ocupar("20888888884", quien="monitoreo", espera_max=1):
    ok(True, "otra clave distinta se puede usar a la vez")
with semaforo.ocupar("20999999990", quien="monitoreo"):
    ok([x["quien"] for x in semaforo.estado()] == ["monitoreo"], "sin espera máxima, espera a que el otro termine y después entra")
p.join()
p2 = mp.Process(target=_tener, args=(semaforo.DIR, 30))
p2.start()
time.sleep(1)
p2.kill()
p2.join()
ok(semaforo.libre("20999999990"), "si el programa que la tenía se cae, queda libre sola")
print(f"\n{sum(res)}/{len(res)} OK")
sys.exit(0 if all(res) else 1)
