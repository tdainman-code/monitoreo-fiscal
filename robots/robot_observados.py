"""Robot Nuestra Parte: comprobantes electrónicos observados (facturas de proveedores sin capacidad = APOC).

Recorrido (relevado el 16/11/2026):
  Mis servicios -> NUESTRA PARTE (cgpf-webv2-fe.arca.gob.ar/#/)  encabezado "NOMBRE [20-27311121-3]"
  "Tenés N mensajes importantes" -> Ver Detalle               (#/mensajes-cumplimiento)
  "Comprobantes electrónicos observados" -> Ver Detalle       (#/comprobantes_observados)
     "Comprobantes observados: tenés 9 al 11/11/2026."   tabla + EXPORTAR ▾ (Solo columnas visualizadas /
     FORMATO XLSX / GENERAR XLSX) -> exportacion_<fecha>.xlsx  (lector_observados)
Si la exportación no baja, lee la tabla de la pantalla página por página (mismo resultado).
Guarda DATOS/<cuit>/observados/observados.json (+ el xlsx). Solo consulta.

APODERADOS (relevado con Gaby el 17/11/2026, 20-38893131-1): al entrar abre #/seleccionRepresentado
"Seleccioná la persona con la que vas a operar", tarjetas "BH SOLUCIONES EMPRESARIALES / 30-71746863-1".
Al elegir, el encabezado dice "REPRESENTANDO A: BH SOLUCIONES EMPRESARIALES [30-71746863-1]".
Sin observados: "Tenés 1 mensaje importante" puede ser otra cosa (p. ej. "Registrás deuda"): sin la tarjeta
"Comprobantes electrónicos observados" queda "sin observados".
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import date

from . import arca
from .lector_observados import leer
from .robot_libro_iva import PROHIBIDO, _controlar_cuit, _xp_texto

DATOS = os.environ.get("ROBOTS_DATOS", "/var/lib/robots/datos")
TITULO = re.compile(r"Comprobantes electr[oó]nicos observados", re.I)
SIN_DATOS = re.compile(r"no (ten[eé]s|registr|hay|se encontraron|existen) .{0,40}comprobantes|ten[eé]s 0 ", re.I)

JS_TABLA = r"""() => {
  const t = [...document.querySelectorAll('table')].find(x => /cuit del emisor/i.test(x.innerText)) ;
  if (!t) return null;
  const cab = [...t.querySelectorAll('thead th, thead td')].map(c => c.innerText.trim());
  const filas = [...t.querySelectorAll('tbody tr')].map(tr => [...tr.querySelectorAll('td')].map(c => c.innerText.trim()))
                 .filter(f => f.length >= 4);
  return {cab, filas};
}"""


RE_CARTEL = re.compile(r"Comprobantes observados:?\s*ten[eé]s\s*(\d+)", re.I)


def cantidad_cartel(texto: str):
    m = RE_CARTEL.search(texto or "")
    return int(m.group(1)) if m else None


def filas_con_datos(page) -> int:
    try:
        return page.evaluate("""() => [...document.querySelectorAll('table tbody tr')]
            .filter(tr => /\\d{11}/.test((tr.innerText || '').replace(/[-\\s.]/g, ''))).length""")
    except Exception:
        return 0


def _pantalla(page, base: str) -> str:
    """Abre la pantalla de observados. Devuelve 'ok' o 'sin observados'."""
    page.goto(base + "#/comprobantes_observados", wait_until="domcontentloaded")
    # 07/12/2026 (Gaby, Hernán Rodríguez: ARCA muestra "tenés 9 al 11/11/2026" y el sistema decía "nunca tuvo"): la
    # tabla aparece vacía ("no se encontraron…") ANTES de que lleguen los datos, y el robot se iba con "sin
    # observados". Ahora manda el cartel "Comprobantes observados: tenés N": con N > 0 se esperan las filas; "sin
    # observados" solo si el cartel dice 0 o si la tabla sigue vacía 20 s después de cargar y no hay cartel con N.
    limite = time.time() + 60
    vacia_desde, n = None, None
    while time.time() < limite:
        t = page.inner_text("body") if page.locator("body").count() else ""
        n = cantidad_cartel(t)
        filas = page.locator("table tbody tr").count()
        if n is not None and n > 0:
            if filas_con_datos(page):
                return "ok"
        elif n == 0:
            return "sin observados"
        elif TITULO.search(t) and filas_con_datos(page):
            return "ok"
        elif TITULO.search(t) and SIN_DATOS.search(t) and not filas_con_datos(page):
            vacia_desde = vacia_desde or time.time()
            if time.time() - vacia_desde > 20:
                return "sin observados"
        page.wait_for_timeout(1500)
    if n:                                            # el cartel dice que hay y la tabla no cargó: no es "sin observados"
        raise arca.ErrorRobot(f"Nuestra Parte: ARCA informa {n} comprobantes observados pero la tabla no cargó")
    # Camino por menús: Mensajes importantes -> Comprobantes electrónicos observados
    page.goto(base + "#/", wait_until="domcontentloaded")
    page.wait_for_timeout(3000)
    t = page.inner_text("body")
    if not re.search(r"mensajes importantes", t, re.I):
        return "sin observados"                      # sin mensajes importantes: no hay observados
    page.locator(f"xpath=//{_xp_texto('ver detalle')}").first.click()
    arca.pausa(1.0, 2.0)
    tit = page.get_by_text(TITULO).first
    try:
        tit.wait_for(state="visible", timeout=30_000)
    except Exception:
        return "sin observados"
    tit.locator(f"xpath=ancestor::*[.//{_xp_texto('ver detalle')}][1]").locator(f"xpath=.//{_xp_texto('ver detalle')}").first.click()
    page.get_by_text(re.compile(r"cuit del emisor", re.I)).first.wait_for(timeout=45_000)
    return "ok"


def _exportar(page, ruta: str) -> bool:
    """EXPORTAR ▾ -> todas las columnas, formato XLSX -> descarga. Devuelve False si no bajó."""
    try:
        page.locator(f"xpath=//{_xp_texto('exportar')}").first.click()
        arca.pausa(0.8, 1.5)
        solo = page.get_by_label(re.compile(r"solo columnas visualizadas", re.I))
        if solo.count() and solo.first.is_checked():
            solo.first.uncheck()
        fmt = page.get_by_text(re.compile(r"FORMATO\s+XLSX", re.I))
        if not (fmt.count() and fmt.first.is_visible()):
            page.get_by_text(re.compile(r"^\s*FORMATO", re.I)).first.click()
            page.get_by_text(re.compile(r"XLSX", re.I)).last.click()
        # Botón del panel relevado el 16/11/2026: "GENERAR XLSX" (exactamente ese texto; nada más se toca)
        gen = page.locator(f"xpath=//{_xp_texto('generar xlsx')}")
        gen.first.wait_for(state="visible", timeout=15_000)
        with page.expect_download(timeout=90_000) as dl:
            gen.first.click()
        dl.value.save_as(ruta)
        return True
    except Exception:
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        return False


def _leer_pantalla(page) -> list[dict]:
    """Plan B: lee la tabla de la pantalla, todas las páginas."""
    try:                                              # mostrar el máximo de filas por página
        sel = page.locator("select").filter(has=page.locator("option"))
        if sel.count():
            opciones = sel.first.locator("option").all_inner_texts()
            nums = [o for o in opciones if o.strip().isdigit()]
            if nums:
                sel.first.select_option(label=max(nums, key=int))
                page.wait_for_timeout(1500)
    except Exception:
        pass
    filas, cab, vistas = [], None, set()
    for _ in range(100):
        d = page.evaluate(JS_TABLA)
        if not d:
            break
        cab = d["cab"]
        nuevas = [f for f in d["filas"] if tuple(f) not in vistas]
        if not nuevas:
            break
        for f in nuevas:
            vistas.add(tuple(f))
            filas.append(f)
        sig = page.locator("button[aria-label*='iguiente'], button[aria-label*='ext'], li.next a, .pagination-next")
        if not sig.count() or not sig.first.is_enabled():
            break
        sig.first.click()
        page.wait_for_timeout(1500)
    if not cab:
        return []
    from openpyxl import Workbook
    import tempfile
    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append(cab)
    for f in filas:
        ws.append(f)
    tmp = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False).name
    wb.save(tmp)
    try:
        return leer(tmp)
    finally:
        os.remove(tmp)


def _clave(c: dict) -> str:
    return f"{c.get('cuit')}|{c.get('tipo')}|{c.get('punto_venta')}|{c.get('numero')}"


def historial(carpeta: str, comps: list[dict], hoy: str) -> dict:
    """Todos los comprobantes observados que se vieron alguna vez (Gaby 26/11/2026): si hoy hay 0, saber si es porque
    nunca hubo o porque se rectificó y dejaron de figurar. Cada uno: primera_vez, ultima_vez, dejo_de_figurar."""
    ruta = os.path.join(carpeta, "observados_historial.json")
    try:
        with open(ruta, encoding="utf-8") as f:
            h = json.load(f)
    except (OSError, ValueError):
        h = {"comprobantes": {}}
    vistos = h.setdefault("comprobantes", {})
    actuales = set()
    for c in comps:
        k = _clave(c)
        actuales.add(k)
        previo = vistos.get(k) or {}
        vistos[k] = {**{x: (str(v) if x == "fecha" else v) for x, v in c.items()},
                     "primera_vez": previo.get("primera_vez") or hoy, "ultima_vez": hoy, "dejo_de_figurar": ""}
    for k, v in vistos.items():
        if k not in actuales and not v.get("dejo_de_figurar"):
            v["dejo_de_figurar"] = hoy
    h["desde"] = h.get("desde") or hoy
    h["fecha"] = hoy
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(h, f, ensure_ascii=False, indent=1, default=str)
    return h


def guardar(cuit: str, comps: list[dict], origen: str, aviso: str = "") -> str:
    carpeta = os.path.join(DATOS, cuit, "observados")
    os.makedirs(carpeta, exist_ok=True)
    historial(carpeta, comps, date.today().isoformat())
    ruta = os.path.join(carpeta, "observados.json")
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump({"cuit": cuit, "fecha": date.today().isoformat(), "origen": origen, "aviso": aviso,
                   "comprobantes": comps}, f, ensure_ascii=False, indent=1, default=str)
    return ruta


def elegir_representado(page, cuit: str, espera_s: int = 40) -> None:
    """Nuestra Parte con apoderado: elige la tarjeta del cliente en #/seleccionRepresentado."""
    from .robot_libro_iva import _RE_REPRESENTANDO
    fmt = arca.cuit_fmt(cuit)
    limite = time.time() + espera_s
    while time.time() < limite:
        t = page.inner_text("body") if page.locator("body").count() else ""
        m = _RE_REPRESENTANDO.search(t[:1500])
        if m and m[1] == fmt:
            return
        lista = "seleccionRepresentado" in page.url or re.search(r"Seleccion[aá] la persona", t, re.I)
        if m and m[1] != fmt and not lista:
            page.goto(page.url.split("#")[0] + "#/seleccionRepresentado", wait_until="domcontentloaded")
            arca.pausa(1.0, 2.0)
            continue
        if lista:
            tarjeta = page.get_by_text(re.compile(rf"^\s*{re.escape(fmt)}\s*$"))
            try:
                tarjeta.first.wait_for(state="visible", timeout=15_000)
            except Exception:
                raise arca.SinRepresentado(f"Nuestra Parte: {fmt} no está entre las personas que puede representar")
            tarjeta.first.click()
            arca.pausa(1.5, 3.0)
            continue
        if not m and fmt in t[:400]:                  # sin apoderados: el encabezado ya es del cliente
            return
        page.wait_for_timeout(1000)
    raise arca.SinRepresentado(f"Nuestra Parte: no se pudo elegir {fmt}")


def paso(cuit: str, estado: dict):
    def fn(ctx, portal):
        try:
            page = arca.abrir_servicio(ctx, portal, "nuestra_parte")
        except arca.RequiereIntervencion:
            estado["resultado"] = "sin servicio Nuestra Parte"
            return dict(estado)
        page.wait_for_load_state("domcontentloaded")
        elegir_representado(page, cuit)
        _controlar_cuit(page, cuit, "Nuestra Parte")
        base = page.url.split("#")[0]
        if _pantalla(page, base) == "sin observados":
            guardar(cuit, [], "pantalla")
            estado["resultado"] = "sin observados"
            page.close()
            return dict(estado)
        aviso = ""
        m = re.search(r"ten[eé]s\s+(\d+)\s+al\s+(\d{2}/\d{2}/\d{4})", page.inner_text("body"), re.I)
        if m:
            aviso = f"{m.group(1)} al {m.group(2)}"
        carpeta = os.path.join(DATOS, cuit, "observados")
        os.makedirs(carpeta, exist_ok=True)
        ruta = os.path.join(carpeta, f"observados_{date.today().isoformat()}.xlsx")
        if _exportar(page, ruta):
            comps, origen = leer(ruta), "exportación XLSX"
        else:
            comps, origen = _leer_pantalla(page), "lectura de pantalla"
        if m and int(m.group(1)) != len(comps):
            raise arca.ErrorRobot(f"Observados: ARCA dice {m.group(1)} y se leyeron {len(comps)}")
        guardar(cuit, comps, origen, aviso)
        estado["resultado"] = f"{len(comps)} observados ({origen})"
        page.close()
        return dict(estado)
    return fn


def correr(cuit, periodo, usuario, clave, metodo="Directo", visible=False, **_):
    estado: dict = {}
    r = arca.ejecutar(usuario, clave, [("observados", paso(cuit, estado))], os.path.join(DATOS, cuit, "capturas"), visible)
    return {"cuit": cuit, "periodos": {"observados": estado.get("resultado", "")}, "reingresos": r["_reingresos"],
            "archivos": {"observados": {"alertas": []}}}
