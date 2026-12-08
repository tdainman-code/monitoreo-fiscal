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

# 08/12/2026: la tabla de Nuestra Parte es una GRILLA (divs con role="row" / "cell" / "columnheader"), no un
# <table> con <tbody>: el robot leía "ARCA informa 9" pero contaba 0 filas. Se lee cualquiera de las dos formas.
JS_TABLA = r"""() => {
  // 08/12/2026: grilla de Nuestra Parte (divs role=row/cell con aria-colindex; el encabezado viene repetido): se arma
  // cada fila por número de columna, así no se duplican ni se corren las columnas.
  const esCab = el => el.matches('th, [role=columnheader]') || el.querySelector('th, [role=columnheader]');
  const conts = [...document.querySelectorAll('table, [role=grid], [role=table], [role=treegrid]')]
      .filter(x => /cuit del emisor/i.test(x.innerText));
  const t = conts.sort((a, b) => a.innerText.length - b.innerText.length)[0];
  if (!t) return null;
  const idx = (el, i) => parseInt(el.getAttribute('aria-colindex') || el.dataset.colindex || '', 10) || (i + 1);
  const cabM = new Map();
  [...t.querySelectorAll('th, [role=columnheader]')].forEach((c, i) => {
    const k = idx(c, i), v = (c.innerText || c.getAttribute('aria-label') || c.title || '').trim();
    if (v && !cabM.has(k)) cabM.set(k, v);
  });
  const claves = [...cabM.keys()].sort((a, b) => a - b);
  const cab = claves.map(k => cabM.get(k));
  const filas = [...t.querySelectorAll('tr, [role=row]')].filter(r => !esCab(r)).map(r => {
    const m = new Map();
    [...r.querySelectorAll('td, [role=cell], [role=gridcell]')].forEach((c, i) => { const k = idx(c, i); if (!m.has(k)) m.set(k, c.innerText.trim()); });
    return claves.map(k => m.get(k) ?? '');
  }).filter(f => f.filter(x => x).length >= 4);
  const crudas = [...t.querySelectorAll('tr, [role=row]')].filter(r => !esCab(r))
      .map(r => [...r.querySelectorAll('td, [role=cell], [role=gridcell]')].filter(c => !c.querySelector('td, [role=cell], [role=gridcell]'))
      .map(c => c.innerText.trim()).filter(x => x)).filter(f => f.length);
  return {cab, filas, crudas};
}"""


RE_CARTEL = re.compile(r"Comprobantes observados:?\s*ten[eé]s\s*(\d+)", re.I)


def cantidad_cartel(texto: str):
    m = RE_CARTEL.search(texto or "")
    return int(m.group(1)) if m else None


def filas_con_datos(page) -> int:
    try:
        return page.evaluate("""() => [...document.querySelectorAll('tr, [role=row]')]
            .filter(r => !r.matches('[role=columnheader]') && !r.querySelector('th, [role=columnheader]'))
            .filter(r => /(^|\\D)\\d{2}-?\\d{8}-?\\d(\\D|$)/.test(r.innerText || '')).length""")
    except Exception:
        return 0


INDICIO = re.compile(r"comprobantes?\s+(electr[oó]nicos\s+)?observados|ten[eé]s\s+[1-9]\d*\s+mensajes? importantes", re.I)


def _ir(page, base: str, ruta: str) -> None:
    """Cambia de pantalla DENTRO de la aplicación (solo el #), sin recargar: con apoderado, recargar puede perder el
    representado elegido y mostrar los datos del estudio (que no tiene observados)."""
    try:
        page.evaluate("(r) => { location.hash = r; }", ruta)
    except Exception:
        page.goto(base + "#" + ruta, wait_until="domcontentloaded")
    page.wait_for_timeout(1500)


def _esperar_tabla(page, segundos: int = 45) -> tuple[str, int | None, str]:
    """('ok' | 'cero' | 'vacia' | 'nada', N del cartel, texto). 'vacia': título + 'no se encontraron' 20 s seguidos."""
    limite = time.time() + segundos
    vacia_desde, n, t = None, None, ""
    while time.time() < limite:
        t = page.inner_text("body") if page.locator("body").count() else ""
        n = cantidad_cartel(t)
        if filas_con_datos(page) and (n is None or n > 0) and (n is not None or TITULO.search(t)):
            return "ok", n, t
        if n == 0:
            return "cero", n, t
        if n is None and TITULO.search(t) and SIN_DATOS.search(t):
            vacia_desde = vacia_desde or time.time()
            if time.time() - vacia_desde > 20:
                return "vacia", n, t
        page.wait_for_timeout(1500)
    return "nada", n, t


def _por_menu(page, base: str) -> bool:
    """Inicio -> 'Ver detalle' de los mensajes importantes -> 'Ver detalle' de 'Comprobantes electrónicos observados'."""
    _ir(page, base, "/")
    page.wait_for_timeout(2500)
    t = page.inner_text("body")
    if not INDICIO.search(t):
        return False
    try:
        tit = page.get_by_text(TITULO).first
        if not tit.count() or not tit.is_visible():
            # el "Ver Detalle" del cartel "Tenés N mensajes importantes" (el único del inicio)
            page.locator(f"xpath=//{_xp_texto('ver detalle')}").first.click()
            arca.pausa(1.0, 2.0)
            tit = page.get_by_text(TITULO).first
        try:
            tit.wait_for(state="visible", timeout=30_000)
        except Exception:
            return False                                  # mensajes importantes, pero ninguno de observados
        tit.locator(f"xpath=ancestor::*[.//{_xp_texto('ver detalle')}][1]").locator(f"xpath=.//{_xp_texto('ver detalle')}").first.click()
        return True
    except Exception:
        return False


def _dejar_constancia(page, cuit: str, texto: str) -> str:
    """Cuando el robot concluye 'sin observados', guarda la pantalla y su texto (para poder revisarlo después)."""
    carpeta = os.path.join(DATOS, cuit, "capturas")
    os.makedirs(carpeta, exist_ok=True)
    sello = time.strftime("%Y%m%d_%H%M%S")
    try:
        page.screenshot(path=os.path.join(carpeta, f"observados_sin_{sello}.png"), full_page=True)
    except Exception:
        pass
    with open(os.path.join(carpeta, f"observados_sin_{sello}.txt"), "w", encoding="utf-8") as f:
        f.write(texto or "")
    m = re.search(r".{0,80}observad.{0,80}", texto or "", re.I | re.S)
    return re.sub(r"\s+", " ", m[0] if m else (texto or "")[:160]).strip()


def _pantalla(page, base: str, cuit: str = "") -> str:
    """Abre la pantalla de observados. Devuelve 'ok' o 'sin observados: <lo que decía la pantalla>'.
    07/12/2026 (Gaby, Hernán Rodríguez: ARCA muestra "tenés 9 al 11/11/2026" y el sistema seguía diciendo 0):
    - se navega sin recargar (con apoderado, recargar puede perder al representado);
    - antes de aceptar un 0 se controla que el encabezado siga siendo el del cliente;
    - si la pantalla directa no da filas, se prueba por el menú (inicio -> mensajes importantes -> observados);
    - "sin observados" solo si ninguna de las dos muestra nada, y queda la captura y el texto de la pantalla."""
    # 07/12/2026 21:14 (Gaby, recorrido de Hernán con su propia clave): Inicio "Tenés 3 mensajes importantes" →
    # Ver Detalle → #/mensajes-cumplimiento (Registrás deuda / Regímenes de información [Ver Detalle] / Comprobantes
    # electrónicos observados "Tenés 9 al 11/11/2026" [Ver Detalle]) → #/comprobantes_observados. Ese es el camino que
    # carga los datos: entrando directo a la ruta la tabla puede quedar vacía. Primero el menú; después la ruta directa.
    n, t = None, ""
    if _por_menu(page, base):
        r, n, t = _esperar_tabla(page)
        if r == "ok":
            return "ok"
    if cuit:
        _controlar_cuit(page, cuit, "Nuestra Parte (observados)")
    _ir(page, base, "/comprobantes_observados")
    r2, n2, t2 = _esperar_tabla(page)
    if r2 == "ok":
        return "ok"
    n = n2 if n2 is not None else n
    t = t2 or t
    if n:                                            # el cartel dice que hay y la tabla no cargó: no es "sin observados"
        raise arca.ErrorRobot(f"Nuestra Parte: ARCA informa {n} comprobantes observados pero la tabla no cargó")
    if cuit:
        _controlar_cuit(page, cuit, "Nuestra Parte (observados)")
    return "sin observados: " + (_dejar_constancia(page, cuit, t) if cuit else "")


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


_IMP = re.compile(r"^\$?\s*-?\d{1,3}(\.\d{3})*,\d{2}$")
CAB_CANON = ["Tipo de comprobante", "Punto de venta", "Nro. de comprobante", "Fecha de emisión",
             "Importe Total Comprobante", "Importe IVA", "Cuit del emisor", "Denominación del emisor"]


def por_contenido(celdas: list[str]) -> dict:
    """08/12/2026 (Hernán Rodríguez: tipo con el número, importes en 0): la grilla de Nuestra Parte repite columnas
    y fija las primeras (CUIT y denominación) aparte, así que el orden de las celdas no es confiable. Cada dato se
    reconoce por su forma: CUIT (11 dígitos), fecha, tipo (Factura / Nota de...), importes (el mayor es el total y el
    otro el IVA), punto de venta (hasta 5 dígitos) y número (8 dígitos)."""
    d, imps, textos = {}, [], []
    for c in celdas:
        c = re.sub(r"\s+", " ", str(c or "")).strip()
        sd = re.sub(r"[\s-]", "", c)
        if not c:
            continue
        if re.fullmatch(r"\d{2}/\d{2}/\d{4}", c):
            d.setdefault("fecha", c)
        elif re.fullmatch(r"\d{11}", sd) and "cuit" not in d:
            d["cuit"] = sd
        elif _IMP.match(c.replace("\xa0", " ")):
            imps.append(c)
        elif re.fullmatch(r"\d{8}", c):
            d.setdefault("nro", c)
        elif re.fullmatch(r"\d{1,5}", c):
            d.setdefault("pv", c)
        elif re.match(r"(factura|nota de|recibo|ticket|liquidaci)", c, re.I):
            d.setdefault("tipo", c)
        elif re.search(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]", c):
            textos.append(c)
    vals = []
    for x in imps:
        if x not in vals:
            vals.append(x)
    if vals:
        from .lector_observados import _importe
        vals.sort(key=_importe, reverse=True)
        d["total"] = vals[0]
        d["iva"] = vals[1] if len(vals) > 1 else ""
    if textos:
        d["nombre"] = textos[0]
    return d


def _filas_por_contenido(crudas: list[list[str]]) -> list[list[str]]:
    """Filas canónicas (CAB_CANON). Si la grilla dibuja la parte fija (CUIT y nombre) en otra fila, se aparean en orden."""
    ds = [por_contenido(f) for f in crudas]
    completas = [x for x in ds if x.get("cuit") and x.get("total") and x.get("nro")]
    if not completas:
        izq = [x for x in ds if x.get("cuit") and not x.get("total")]
        der = [x for x in ds if x.get("total") and not x.get("cuit")]
        if izq and len(izq) == len(der):
            completas = [{**a, **b} for a, b in zip(izq, der)]
    return [[x.get("tipo", ""), x.get("pv", ""), x.get("nro", ""), x.get("fecha", ""), x.get("total", ""), x.get("iva", ""),
             x.get("cuit", ""), x.get("nombre", "")] for x in completas]


ULTIMA_GRILLA: dict = {}


def _leer_pantalla(page) -> list[dict]:
    """Plan B: lee la tabla de la pantalla, todas las páginas."""
    try:                     # 08/12/2026: ventana bien ancha: la grilla solo dibuja las columnas que entran a la vista
        page.set_viewport_size({"width": 3600, "height": 1400})
        page.wait_for_timeout(1500)
    except Exception:
        pass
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
    filas, cab, vistas, canon, crudas_todas = [], None, set(), [], []
    for _ in range(100):
        d = page.evaluate(JS_TABLA)
        if not d:
            break
        cab = d["cab"]
        crudas = d.get("crudas") or []
        nuevas = [f for f in d["filas"] if tuple(f) not in vistas]
        nuevas_c = [f for f in _filas_por_contenido(crudas) if ("c",) + tuple(f) not in vistas]
        if not nuevas and not nuevas_c:
            break
        for f in nuevas:
            vistas.add(tuple(f))
            filas.append(f)
        for f in nuevas_c:
            vistas.add(("c",) + tuple(f))
            canon.append(f)
        crudas_todas += crudas
        sig = page.locator("button[aria-label*='iguiente' i], button[aria-label*='next' i], [aria-label*='siguiente' i],"
                           " li.next a, .pagination-next, .p-paginator-next, .mat-paginator-navigation-next,"
                           " .mat-mdc-paginator-navigation-next, button:has-text('›'), button:has-text('chevron_right')")
        if not sig.count() or not sig.first.is_enabled():
            break
        sig.first.click()
        page.wait_for_timeout(1500)
    ULTIMA_GRILLA.clear()
    ULTIMA_GRILLA.update({"cab": cab, "filas": filas, "crudas": crudas_todas, "canon": canon})
    if canon:                                          # 08/12/2026: por contenido (no depende del orden de columnas)
        cab, filas = CAB_CANON, canon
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
    # 08/12/2026: lecturas malas de la grilla (número 0) no son comprobantes: se sacan del historial
    for k in [k for k, v in vistos.items() if not int(v.get("numero") or 0)]:
        vistos.pop(k)
    actuales = set()
    for c in [c for c in comps if int(c.get("numero") or 0)]:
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
        try:                    # 08/12/2026: base APOC de ARCA al día (una vez por semana) para el cruce de 12 meses
            from .cruce_apoc import asegurar_base
            asegurar_base()
        except Exception:
            pass
        try:
            page = arca.abrir_servicio(ctx, portal, "nuestra_parte")
        except arca.RequiereIntervencion:
            estado["resultado"] = "sin servicio Nuestra Parte"
            return dict(estado)
        page.wait_for_load_state("domcontentloaded")
        elegir_representado(page, cuit)
        _controlar_cuit(page, cuit, "Nuestra Parte")
        base = page.url.split("#")[0]
        r = _pantalla(page, base, cuit)
        if r.startswith("sin observados"):
            guardar(cuit, [], "pantalla", aviso=r[len("sin observados: "):][:200])
            estado["resultado"] = r[:250]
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
            try:                                        # lo que se leyó de la grilla, para revisarlo si algo no cuadra
                import json as _j
                os.makedirs(os.path.join(DATOS, cuit, "capturas"), exist_ok=True)
                with open(os.path.join(DATOS, cuit, "capturas", f"observados_grilla_{date.today().isoformat()}.json"), "w",
                          encoding="utf-8") as _f:
                    _j.dump(ULTIMA_GRILLA, _f, ensure_ascii=False, indent=1)
                page.screenshot(path=os.path.join(DATOS, cuit, "capturas", f"observados_grilla_{date.today().isoformat()}.png"),
                                full_page=True)
            except Exception:
                pass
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
