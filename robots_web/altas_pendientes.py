"""Altas pendientes (19/12/2026, Gaby): clientes que están en cuentas corrientes y faltan en el Monitoreo. Se pega la
lista (Cliente / CUIT, como sale de Excel) y cada uno queda con un botón que abre «Nuevo cliente» con nombre y CUIT ya
cargados: el encargado solo pone la clave fiscal (las claves no pasan por acá). Sale de la lista solo cuando el CUIT
ya está en el Monitoreo."""
from __future__ import annotations

import datetime as dt
import json
import os
import re

RUTA = lambda: os.path.join(os.environ.get("ROBOTS_WEB_DATOS", "/var/lib/robots-web"), "altas_pendientes.json")  # noqa: E731


def cuit_valido(c: str) -> bool:
    if not re.fullmatch(r"\d{11}", c or ""):
        return False
    d = [int(x) for x in c]
    v = 11 - sum(a * b for a, b in zip(d[:10], (5, 4, 3, 2, 7, 6, 5, 4, 3, 2))) % 11
    return {11: 0, 10: 9}.get(v, v) == d[10]


def lista() -> list[dict]:
    try:
        with open(RUTA(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def _guardar(d: list[dict]) -> None:
    os.makedirs(os.path.dirname(RUTA()), exist_ok=True)
    tmp = RUTA() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, RUTA())


def leer_texto(texto: str) -> list[dict]:
    """Renglones «Nombre<TAB>CUIT» (o nombre y CUIT separados por espacios). Sin CUIT también entra."""
    out = []
    for linea in (texto or "").splitlines():
        if not linea.strip():
            continue
        m = re.search(r"(\d{2})[-\s.]?(\d{8})[-\s.]?(\d)\s*$", linea.strip())
        cuit = "".join(m.groups()) if m else ""
        nombre = (linea.strip()[:m.start()] if m else linea).split("\t")[0].strip(" \t-;,|")
        if not nombre or (re.match(r"(?i)(cliente|nombre|raz[oó]n social)\b", nombre) and not cuit):
            continue                                       # renglón de títulos
        out.append({"nombre": nombre[:120], "cuit": cuit})
    return out


def agregar(texto: str, por: str) -> tuple[int, int]:
    """Devuelve (agregados, repetidos). Un CUIT ya en la lista actualiza el nombre; sin CUIT, se compara el nombre."""
    d = lista()
    nuevos, rep = 0, 0
    for x in leer_texto(texto):
        # mismo nombre: se actualiza (le pone el CUIT si ahora lo tiene). Mismo CUIT con OTRO nombre no se pisa: queda
        # «CUIT repetido» para revisar (caso Matías y Micaela Manes con el mismo CUIT).
        prev = next((y for y in d if y["nombre"].upper() == x["nombre"].upper()), None)
        if prev:
            prev.update({k: v for k, v in x.items() if v})
            rep += 1
            continue
        d.append({**x, "id": max((y.get("id", 0) for y in d), default=0) + 1, "por": por,
                  "fecha": dt.date.today().isoformat()})
        nuevos += 1
    _guardar(d)
    return nuevos, rep


def poner_cuit(ident: int, cuit: str) -> None:
    cuit = re.sub(r"\D", "", cuit or "")
    if not cuit_valido(cuit):
        raise ValueError("El CUIT no es válido: revisá los números")
    d = lista()
    for y in d:
        if y.get("id") == ident:
            y["cuit"] = cuit
    _guardar(d)


def borrar(ident: int) -> None:
    _guardar([y for y in lista() if y.get("id") != ident])


def estado(cuits_monitoreo: set[str]) -> list[dict]:
    """La lista con el estado de cada uno; los que ya están en el Monitoreo se sacan solos."""
    d = lista()
    quedan = [y for y in d if y["cuit"] not in cuits_monitoreo]
    if len(quedan) != len(d):
        _guardar(quedan)
    cuits = [y["cuit"] for y in quedan if y["cuit"]]
    out = []
    for y in quedan:
        if not y["cuit"]:
            e = "falta CUIT"
        elif not cuit_valido(y["cuit"]):
            e = "CUIT inválido"
        elif cuits.count(y["cuit"]) > 1:
            e = "CUIT repetido"
        else:
            e = "listo para dar de alta"
        out.append({**y, "estado": e})
    return sorted(out, key=lambda y: (y["estado"] != "listo para dar de alta", y["nombre"].upper()))
