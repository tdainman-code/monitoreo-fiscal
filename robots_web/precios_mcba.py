"""Precios de referencia del Mercado Central de Buenos Aires (18/12/2026, Gaby).

Baja las planillas mensuales que publica el MCBA en https://mercadocentral.gob.ar/información/precios-mayoristas
(un ZIP de frutas y uno de hortalizas por mes), saca el precio en $/kg de cada especie y lo guarda por semana en los
precios de referencia de Puesto (los mismos que se cargan a mano en «💲 Precios de referencia»).

- Los nombres de los ZIP son irregulares (FRUTRAS_AGOSTO-26_0.zip, HORTALIZA_SEPTIENBRE_26_0.zip…): se toman de los
  enlaces de la página, no se arman.
- El formato de adentro no está documentado: se busca la fila de títulos (ESPECIE / ESP) y la columna de precio. Si hay
  precio por kilo se usa ese (el modal si hay); si no, el precio modal del bulto dividido los kilos del envase.
- Por especie y semana queda la MEDIANA de todas las variedades, calidades y días (un número representativo).
- Si un archivo no se entiende, queda un diagnóstico (nombres de archivos y primeras filas) que se ve en la pantalla
  de precios, para corregir el lector sin adivinar.

Uso: python -m robots_web.precios_mcba [--meses 2]   (lo corre el servidor todos los días a las 7:20)
"""
from __future__ import annotations

import datetime as dt
import html
import io
import json
import os
import re
import statistics
import sys
import threading
import traceback
import urllib.parse
import urllib.request
import zipfile

from . import puesto as pu
from . import puesto_pileta as pl

PAGINA = "https://mercadocentral.gob.ar/informaci%C3%B3n/precios-mayoristas"
AGENTE = "Mozilla/5.0 (Monitoreo fiscal; precios de referencia)"
MESES = {"ENERO": 1, "FEBRERO": 2, "MARZO": 3, "ABRIL": 4, "MAYO": 5, "JUNIO": 6, "JULIO": 7, "AGOSTO": 8,
         "SEPTIEMBRE": 9, "SETIEMBRE": 9, "SEPTIENBRE": 9, "SETIENBRE": 9, "OCTUBRE": 10, "NOVIEMBRE": 11,
         "DICIEMBRE": 12}
RUTA = lambda: os.path.join(pu.BASE, "mcba")   # noqa: E731


class ErrorMCBA(Exception):
    pass


# ------------------------------------------------------------------ enlaces de la página
def enlaces(pagina_html: str, base: str = PAGINA) -> dict:
    """{(tipo, año, mes): url} con tipo «frutas» u «hortalizas». Si un mes aparece dos veces, queda el último."""
    out = {}
    for href in re.findall(r"""href\s*=\s*["']([^"']+\.zip)["']""", pagina_html, flags=re.I):
        url = urllib.parse.urljoin(base, html.unescape(href))
        nombre = pu._norm(urllib.parse.unquote(url.rsplit("/", 1)[-1]))
        tipo = "frutas" if re.search(r"\bFRU", nombre) else "hortalizas" if "HORTALIZ" in nombre else None
        clave = next((k for k in sorted(MESES, key=len, reverse=True) if k in nombre), None)
        mes = MESES.get(clave)
        anio = None
        if clave:      # el año va después del mes: «DICIEMBRE 26 0», «ABRIL2026», «MAYO 2026»
            num = re.search(r"\d+", nombre[nombre.index(clave) + len(clave):])
            if num and len(num.group()) >= 4 and num.group()[:2] == "20":
                anio = int(num.group()[:4])
            elif num and len(num.group()) == 2:
                anio = 2000 + int(num.group())
        if tipo and mes and anio:
            out[(tipo, anio, mes)] = url
    return out


def _bajar(url: str, tope: int = 60_000_000) -> bytes:
    url = urllib.parse.quote(url, safe=":/%?&=#")
    req = urllib.request.Request(url, headers={"User-Agent": AGENTE})
    with urllib.request.urlopen(req, timeout=120) as r:
        b = r.read(tope + 1)
    if len(b) > tope:
        raise ErrorMCBA(f"archivo demasiado grande: {url}")
    return b


# ------------------------------------------------------------------ lectura de planillas
def _tablas(nombre: str, b: bytes) -> list[tuple[str, list[list]]]:
    """[(nombre de hoja, filas)] de un .xls/.xlsx/.csv/.txt. Lo que no es planilla se ignora."""
    n = nombre.lower()
    if n.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(b), data_only=True, read_only=True)
        return [(ws.title, [list(r) for r in ws.iter_rows(values_only=True)]) for ws in wb.worksheets]
    if n.endswith((".xls", ".dbf")):
        # 18/12/2026: los .XLS diarios del MCBA (RF011226.XLS) no son Excel de verdad: se prueba Excel, dBase, HTML y texto
        errores = []
        for lector in (_excel_viejo, _dbf, _html, _texto):
            try:
                t = lector(nombre, b)
                if t and any(len(f) > 2 for _, filas in t for f in filas[:40]):
                    return t
            except Exception as e:      # noqa: BLE001
                errores.append(f"{lector.__name__[1:]}: {type(e).__name__}")
        raise ErrorMCBA("formato desconocido (" + ", ".join(errores) + f"). Empieza con: {b[:120]!r}")
    if n.endswith((".csv", ".txt")):
        return _texto(nombre, b)
    return []


def _excel_viejo(nombre: str, b: bytes):
    try:
        from python_calamine import CalamineWorkbook
        wb = CalamineWorkbook.from_filelike(io.BytesIO(b))
        return [(h, wb.get_sheet_by_name(h).to_python()) for h in wb.sheet_names]
    except Exception:       # noqa: BLE001
        import xlrd
        wb = xlrd.open_workbook(file_contents=b)
        return [(s.name, [s.row_values(i) for i in range(s.nrows)]) for s in wb.sheets()]


def _dbf(nombre: str, b: bytes):
    """dBase III/IV (lo que usan los sistemas viejos del MCBA aunque el archivo diga .XLS)."""
    import struct
    if len(b) < 65 or b[0] not in (0x02, 0x03, 0x04, 0x05, 0x30, 0x31, 0x43, 0x63, 0x83, 0x8B, 0xCB, 0xF5, 0xFB):
        raise ValueError("no es dBase")
    nreg, lcab, lreg = struct.unpack("<IHH", b[4:12])
    campos, i = [], 32
    while i + 32 <= lcab and b[i] != 0x0D:
        campos.append((b[i:i + 11].split(b"\0")[0].decode("latin-1").strip(), chr(b[i + 11]), b[i + 16]))
        i += 32
    if not campos or lcab + nreg * lreg > len(b) + lreg:
        raise ValueError("dBase inválido")
    filas = [[c[0] for c in campos]]
    for k in range(nreg):
        r = b[lcab + k * lreg: lcab + (k + 1) * lreg]
        if len(r) < lreg or r[:1] == b"*":
            continue
        pos, fila = 1, []
        for _, tipo, largo in campos:
            v = r[pos:pos + largo].decode("latin-1").strip()
            pos += largo
            if tipo in "NF" and v:
                try:
                    v = float(v)
                except ValueError:
                    pass
            elif tipo == "D" and len(v) == 8 and v.isdigit():
                v = dt.date(int(v[:4]), int(v[4:6]), int(v[6:]))
            fila.append(v)
        filas.append(fila)
    return [(nombre, filas)]


def _html(nombre: str, b: bytes):
    t = b.decode("utf-8", errors="replace") if b[:3] == b"\xef\xbb\xbf" else b.decode("latin-1")
    if "<td" not in t.lower() and "<th" not in t.lower():
        raise ValueError("no es HTML")
    filas = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t, flags=re.I | re.S):
        celdas = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.I | re.S)
        filas.append([html.unescape(re.sub(r"<[^>]+>", " ", c)).strip() for c in celdas])
    return [(nombre, filas)]


def _texto(nombre: str, b: bytes):
    import csv
    if b"\0" in b[:2000]:
        raise ValueError("binario")
    try:
        t = b.decode("utf-8-sig")
    except UnicodeDecodeError:
        t = b.decode("latin-1")
    lineas = [x for x in t.splitlines() if x.strip()]
    if not lineas:
        raise ValueError("vacío")
    muestra = "\n".join(lineas[:50])
    sep = max((";", ",", "\t", "|"), key=muestra.count)
    if muestra.count(sep) >= len(lineas[:50]):
        return [(nombre, list(csv.reader(io.StringIO("\n".join(lineas)), delimiter=sep)))]
    return [(nombre, [re.split(r"\s{2,}", x.strip()) for x in lineas])]      # columnas separadas por espacios


def _num(v) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    return pl._num(v)


def _fecha_de(texto: str) -> dt.date | None:
    """Fecha en el nombre de un archivo u hoja: 17-12-2026, 17122026, 171226, 2026-12-17."""
    t = str(texto or "")
    for rx, orden in ((r"(20\d{2})[-_.]?(\d{2})[-_.]?(\d{2})", "amd"), (r"(\d{2})[-_.]?(\d{2})[-_.]?(20\d{2})", "dma"),
                      (r"(?<!\d)(\d{2})[-_.]?(\d{2})[-_.]?(\d{2})(?!\d)", "dmy")):
        for m in re.finditer(rx, t):
            a, b, c = m.groups()
            try:
                if orden == "amd":
                    return dt.date(int(a), int(b), int(c))
                if orden == "dma":
                    return dt.date(int(c), int(b), int(a))
                return dt.date(2000 + int(c), int(b), int(a))
            except ValueError:
                continue
    return None


def _a_fecha(v) -> dt.date | None:
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    return pu._fecha(v) or _fecha_de(v)


def _columnas(cab: list[str]) -> dict | None:
    """Índices de especie, kilos del envase, precio y fecha según los títulos (normalizados)."""
    def primera(cond):
        return next((i for i, c in enumerate(cab) if c and cond(c)), None)
    esp = primera(lambda c: c.startswith("ESP"))
    if esp is None:
        esp = primera(lambda c: c.startswith("PRODUCTO"))
    if esp is None:
        return None
    sin_esp = lambda f: (lambda c: f(c) and cab.index(c) != esp)   # noqa: E731
    precios = [i for i, c in enumerate(cab) if c and ("PREC" in c.replace(" ", "") or c.startswith("PRECIO")
                                                      or c in ("MODAL", "MAXIMO", "MINIMO", "PROMEDIO"))]
    kgcol = [i for i in precios if "KG" in cab[i] or "KILO" in cab[i]]
    modal = lambda lst: next((i for i in lst if "MO" in cab[i].replace("MINIMO", "").replace("MAXIMO", "")   # noqa: E731
                              or "MODAL" in cab[i] or "PROM" in cab[i]), lst[0] if lst else None)
    p_kg = modal(kgcol) if kgcol else None
    p_bulto = modal([i for i in precios if i not in kgcol]) if not p_kg else None
    if p_kg is None and p_bulto is None:
        return None
    kg = primera(sin_esp(lambda c: c in ("KG", "KGS", "KILOS", "PESO") or c.startswith("KG ") or c.startswith("PESO")))
    if p_kg is None and kg is None:
        return None
    return {"esp": esp, "kg": kg, "p_kg": p_kg, "p_bulto": p_bulto,
            "fecha": primera(lambda c: c.startswith("FECHA") or c == "DIA"), "var": primera(lambda c: c.startswith("VAR"))}


def leer_tabla(filas: list[list], fecha_defecto: dt.date | None) -> list[tuple[str, dt.date, float]]:
    """[(especie, fecha, $/kg)] de una hoja. La fila de títulos puede no ser la primera."""
    for i, f in enumerate(filas[:40]):
        cab = [pu._norm(str(c if c is not None else "")) for c in f]
        col = _columnas(cab)
        if col:
            break
    else:
        return []
    out = []
    for f in filas[i + 1:]:
        if len(f) <= col["esp"]:
            continue
        esp = pu._norm(str(f[col["esp"]] or ""))
        if not esp or not re.search(r"[A-Z]{3}", esp) or esp.startswith(("TOTAL", "FUENTE", "PROMEDIO")):
            continue
        fe = _a_fecha(f[col["fecha"]]) if col["fecha"] is not None and len(f) > col["fecha"] else None
        fe = fe or fecha_defecto
        if not fe:
            continue
        if col["p_kg"] is not None:
            v = _num(f[col["p_kg"]]) if len(f) > col["p_kg"] else None
        else:
            p = _num(f[col["p_bulto"]]) if len(f) > col["p_bulto"] else None
            k = _num(f[col["kg"]]) if len(f) > col["kg"] else None
            v = p / k if p and k and k > 0 else None
        if v and 5 <= v <= 1_000_000:
            out.append((esp, fe, v))
    return out


def leer_zip(b: bytes, anio: int, mes: int) -> tuple[list[tuple[str, dt.date, float]], str]:
    """Precios de un ZIP del MCBA y un diagnóstico (qué archivos trae y cómo se ve el primero que no se entendió)."""
    out, diag, vistos = [], [], 0
    pend = [("", b)]
    while pend:
        pref, datos_zip = pend.pop()
        with zipfile.ZipFile(io.BytesIO(datos_zip)) as z:
            for info in z.infolist():
                if info.is_dir() or info.file_size > 80_000_000:
                    continue
                nombre = pref + info.filename
                cont = z.read(info)
                if nombre.lower().endswith(".zip"):
                    pend.append((nombre + "/", cont))
                    continue
                try:
                    tablas = _tablas(nombre, cont)
                except Exception as e:      # noqa: BLE001
                    if not any("no se pudo abrir" in d for d in diag):
                        diag.append(f"{nombre}: no se pudo abrir ({type(e).__name__}: {e})")
                    else:
                        malos = diag.pop() if diag[-1].startswith("(y ") else "(y 0 archivos más igual)"
                        diag.append(f"(y {int(malos.split()[1]) + 1} archivos más igual)")
                    continue
                if not tablas:
                    diag.append(f"{nombre}: no es planilla")
                    continue
                for hoja, filas in tablas:
                    vistos += 1
                    defecto = _fecha_de(os.path.basename(nombre)) or _fecha_de(hoja)
                    if defecto and (defecto.year, defecto.month) != (anio, mes):
                        defecto = None
                    rs = leer_tabla(filas, defecto or dt.date(anio, mes, 15))
                    if rs:
                        out += rs
                        diag.append(f"{nombre} [{hoja}]: {len(rs)} precios")
                    else:
                        muestra = "\n".join("  | " + " | ".join(str(c) for c in (f or [])[:16]) for f in filas[:12])
                        diag.append(f"{nombre} [{hoja}]: no encontré títulos (ESPECIE y precio). Primeras filas:\n{muestra}")
    if not vistos:
        diag.append("el ZIP no trae planillas")
    return out, "\n".join(diag)


def por_semana(precios: list[tuple[str, dt.date, float]]) -> dict:
    """{especie: {lunes ISO: mediana $/kg}}"""
    g: dict = {}
    for esp, fe, v in precios:
        g.setdefault(esp, {}).setdefault(pl._lunes(fe).isoformat(), []).append(v)
    return {e: {s: round(statistics.median(vs), 2) for s, vs in sem.items()} for e, sem in g.items()}


def guardar(semanas: dict, archivos: list[str]) -> int:
    """Agrega o pisa las semanas en los precios de referencia. Devuelve cuántos precios (especie x semana) quedaron."""
    d = pl.precios()
    n = 0
    for esp, sem in semanas.items():
        x = d["productos"].setdefault(esp, {"nombre": esp.capitalize()[:60], "semanas": {}})
        x["semanas"].update(sem)
        x["origen"] = "MCBA"
        n += len(sem)
    if n:
        d["actualizado"] = {"por": "robot MCBA", "fecha": dt.date.today().isoformat(),
                            "archivo": ", ".join(os.path.basename(urllib.parse.unquote(a)) for a in archivos)[:200]}
        pu._guardar(pl.RUTA_PRECIOS(), d)
    return n


# ------------------------------------------------------------------ corrida
def estado() -> dict:
    return pu._leer(os.path.join(RUTA(), "estado.json"), {})


def _estado(**k) -> None:
    os.makedirs(RUTA(), exist_ok=True)
    e = estado()
    e.update(k)
    pu._guardar(os.path.join(RUTA(), "estado.json"), e)


def correr(meses: int = 2, hoy: dt.date | None = None, bajar=_bajar) -> dict:
    """Baja los últimos `meses` meses (frutas y hortalizas) y los guarda. Devuelve el resumen que queda en estado.json."""
    hoy = hoy or dt.date.today()
    _estado(corriendo=True, inicio=dt.datetime.now().isoformat(timespec="seconds"))
    res = {"fecha": dt.datetime.now().isoformat(timespec="seconds"), "archivos": [], "precios": 0, "especies": 0,
           "error": "", "diagnostico": "", "corriendo": False}
    try:
        links = enlaces(bajar(PAGINA).decode("utf-8", errors="replace"))
        if not links:
            raise ErrorMCBA("La página del Mercado Central no tiene enlaces a planillas (¿cambió?)")
        quiero = []
        a, m = hoy.year, hoy.month
        for _ in range(max(1, min(meses, 24))):
            quiero.append((a, m))
            a, m = (a, m - 1) if m > 1 else (a - 1, 12)
        todo, diags, faltan = [], [], []
        for a, m in quiero:
            for tipo in ("frutas", "hortalizas"):
                url = links.get((tipo, a, m))
                if not url:
                    faltan.append(f"{tipo} {m:02d}/{a}")
                    continue
                try:
                    b = bajar(url)
                    os.makedirs(RUTA(), exist_ok=True)
                    with open(os.path.join(RUTA(), f"{tipo}_{a}-{m:02d}.zip"), "wb") as f:
                        f.write(b)
                    try:
                        rs, dg = leer_zip(b, a, m)
                    except zipfile.BadZipFile as e:
                        rs, dg = [], f"ZIP dañado en el Mercado Central ({e})"
                    todo += rs
                    res["archivos"].append(url)
                    diags.append(f"== {tipo} {m:02d}/{a} ({len(rs)} precios)\n{dg}")
                except Exception as e:      # noqa: BLE001
                    diags.append(f"== {tipo} {m:02d}/{a}: {type(e).__name__}: {e}")
        sem = por_semana(todo)
        res["precios"] = guardar(sem, res["archivos"])
        res["especies"] = len(sem)
        res["semanas"] = sorted({s for x in sem.values() for s in x})[-6:]
        res["faltan"] = faltan
        res["diagnostico"] = "\n".join(diags)[:20000]
        if not res["precios"]:
            res["error"] = "No se pudo leer ningún precio de las planillas del Mercado Central (ver diagnóstico)"
    except Exception as e:      # noqa: BLE001
        res["error"] = f"{type(e).__name__}: {e}"
        res["diagnostico"] = traceback.format_exc()[-4000:]
    _estado(**res)
    return res


def correr_en_segundo_plano(meses: int = 2) -> bool:
    """Para el botón de la web: no frena la página. False si ya hay una bajada en curso (menos de 15 minutos)."""
    e = estado()
    if e.get("corriendo") and e.get("inicio", "") > (dt.datetime.now() - dt.timedelta(minutes=15)).isoformat():
        return False
    threading.Thread(target=correr, kwargs={"meses": meses}, daemon=True).start()
    return True


if __name__ == "__main__":
    n = 2
    if "--meses" in sys.argv:
        n = int(sys.argv[sys.argv.index("--meses") + 1])
    r = correr(n)
    print(json.dumps({k: v for k, v in r.items() if k != "diagnostico"}, ensure_ascii=False))
    print(r.get("diagnostico", ""))
    sys.exit(1 if r.get("error") else 0)
