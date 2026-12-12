"""Semáforo compartido de sesiones de ARCA (Gaby 12/12/2026).

ARCA corta la sesión si dos programas entran con la misma clave fiscal (el mismo CUIT de ingreso) a la vez. Este
semáforo es el único lugar donde se pide permiso para entrar: lo usan los robots del Monitoreo (corridas, trabajadores
y pedidos) y lo van a usar los subsistemas que corran en el mismo servidor (sueldos, verduleros, contabilidad).

Uso desde cualquier programa en Python del servidor:

    from robots import semaforo
    with semaforo.ocupar("20123456789", quien="sueldos: F.931 de noviembre"):
        ... entrar a ARCA con esa clave ...

Si otro programa tiene esa clave, el que llega espera (con `espera_max` en segundos se rinde y levanta Ocupado).
Si el programa que la tiene se cae, el sistema operativo la libera solo (flock), así que no quedan candados colgados.

Desde la consola:  python -m robots.semaforo estado     (qué claves están en uso, por quién y desde cuándo)
"""
from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
import sys
import time

DIR = os.environ.get("ROBOTS_CANDADOS_ARCA", "/tmp/robots_arca")


class Ocupado(Exception):
    """La clave está en uso por otro programa y se cumplió la espera máxima."""


def _base(clave_cuit: str) -> str:
    return os.path.join(DIR, hashlib.sha256(str(clave_cuit).encode()).hexdigest()[:16])


def _preparar() -> None:
    if not os.path.isdir(DIR):
        os.makedirs(DIR, exist_ok=True)
        try:                                  # compartido entre los usuarios del servidor (robot, web, subsistemas)
            os.chmod(DIR, 0o1777)
        except OSError:
            pass


def _abrir(ruta: str):
    f = open(ruta, "a")
    try:
        os.chmod(ruta, 0o666)
    except OSError:
        pass
    return f


def quien_tiene(clave_cuit: str) -> dict | None:
    try:
        with open(_base(clave_cuit) + ".quien", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


@contextlib.contextmanager
def ocupar(clave_cuit: str, quien: str = "monitoreo", espera_max: float | None = None):
    """Toma la clave para entrar a ARCA. Espera a que se libere (o hasta `espera_max` segundos)."""
    _preparar()
    base = _base(clave_cuit)
    with _abrir(base + ".lock") as f:
        if espera_max is None:
            fcntl.flock(f, fcntl.LOCK_EX)
        else:
            limite = time.time() + espera_max
            while True:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.time() >= limite:
                        q = quien_tiene(clave_cuit) or {}
                        raise Ocupado(f"La clave {clave_cuit} está en uso por {q.get('quien', 'otro programa')} "
                                      f"desde {q.get('desde', '?')}")
                    time.sleep(2)
        try:
            try:
                with open(base + ".quien", "w", encoding="utf-8") as q:
                    json.dump({"cuit": str(clave_cuit), "quien": quien[:120], "pid": os.getpid(),
                               "desde": dt.datetime.now().isoformat(timespec="seconds")}, q)
                os.chmod(base + ".quien", 0o666)
            except OSError:
                pass
            yield
        finally:
            try:
                os.remove(base + ".quien")
            except OSError:
                pass
            fcntl.flock(f, fcntl.LOCK_UN)


def libre(clave_cuit: str) -> bool:
    """True si nadie tiene esa clave en este momento (no la toma)."""
    _preparar()
    try:
        with _abrir(_base(clave_cuit) + ".lock") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(f, fcntl.LOCK_UN)
            return True
    except BlockingIOError:
        return False
    except OSError:
        return True


def estado() -> list[dict]:
    """Las claves en uso ahora: [{cuit, quien, desde, pid}]."""
    out = []
    try:
        nombres = os.listdir(DIR)
    except OSError:
        return out
    for n in nombres:
        if not n.endswith(".lock"):
            continue
        ruta = os.path.join(DIR, n)
        try:
            with open(ruta, "a") as f:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(f, fcntl.LOCK_UN)
                continue                      # libre
        except BlockingIOError:
            pass
        except OSError:
            continue
        try:
            with open(ruta[:-5] + ".quien", encoding="utf-8") as fh:
                out.append(json.load(fh))
        except (OSError, ValueError):
            out.append({"cuit": "?", "quien": "(sin datos)", "desde": ""})
    return sorted(out, key=lambda x: x.get("desde") or "")


if __name__ == "__main__":
    if sys.argv[1:2] == ["estado"]:
        e = estado()
        print("Ninguna clave de ARCA en uso" if not e else "\n".join(f"{x['cuit']}  {x['quien']}  desde {x['desde']}" for x in e))
    else:
        print(__doc__)
