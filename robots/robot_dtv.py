"""SENASA · SIGDTV: DTV-e (Documento de Tránsito Vegetal) recibidos por el puestero — Gaby 12/12/2026 (sistema Puesto).

Recorrido (capturas de Gaby, 12/12/2026):
  Portal ARCA -> Mis servicios -> "SIGDTV" (no "SIGDTV AWS", que es la gestión de tokens del web service) ->
  aps2.senasa.gov.ar/sigdtv/home.jsp#/ (página de una sola pantalla: Operaciones -> Movimientos -> Listado de movimientos)
  -> #/movimientos: búsqueda (por defecto: último mes, todos los movimientos del usuario) -> "Buscar" ->
     tabla: # Movimiento | Tipo | Origen | Destino | Fecha de Emisión | Fecha de Carga | Fecha de Vencimiento | Pagado |
     Estado (Emitido · Vencido · Anulado · Cerrado…) | Requiere Intervención; paginado 10/20/30/50/100.
  -> cada número abre #/verMovimiento/<id interno>: Datos del movimiento (tipo, motivo, estado, fechas), Datos de
     procedencia (ID = RENSPA o puesto, titular), propietario de la mercadería, Datos de destino (ID, titular,
     comercializador en destino, puesto en destino) y Detalles de carga (producto, variedad, acondicionamiento, cantidad,
     peso por unidad y total de envío y de arribo, unidad de medida).

Para el stock del puesto: propietario distinto del puestero = mercadería en consignación (corresponde líquido producto).
Solo lee: nunca toca "Nuevo Movimiento", "Cerrar", "Anular" ni nada del menú de operaciones.
No se guardan los datos del transporte (patentes, chofer, DNI): no hacen falta y son datos personales.

Guarda DATOS/<cuit>/dtv/<numero>.json (uno por DTV) y DATOS/<cuit>/dtv/_ultima.json (resumen de la última lectura).
Los DTV ya cerrados o anulados no se vuelven a abrir; los emitidos o vencidos sin arribo se releen hasta 30 días.
"""
from __future__ import annotations

import datetime as dt
import time
import glob
import json
import os
import re

from . import arca

DATOS = os.environ.get("ROBOTS_DATOS", "/var/lib/robots/datos")
arca.SERVICIOS.setdefault("sigdtv", r"texto:^\s*SIGDTV\s*$")
ESTADOS_FINALES = {"anulado", "cerrado", "no admitido", "rechazado"}
JS_FILAS = """() => [...document.querySelectorAll('tr')].map(r => [...r.cells].map(c => c.innerText.replace(/\\s+/g, ' ').trim()))"""
JS_LINKS = """() => [...document.querySelectorAll('tr td:first-child a')].map(a => [a.innerText.trim(), a.getAttribute('href') || ''])"""
SECCIONES = ["DATOS DEL MOVIMIENTO", "DATOS DE PROCEDENCIA", "DATOS DE DESTINO", "DETALLES DE CARGA",
             "INTERVENCI", "DATOS DEL TRANSPORTISTA", "OBSERVACIONES", "DETALLE ARANCEL"]


def _f(t: str) -> str:
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})(?:\s+(\d{1,2}:\d{2}))?", t or "")
    if not m:
        return ""
    return f"{m[3]}-{m[2]}-{m[1]}" + (f" {m[4]}" if m[4] else "")


def numero(t) -> float | None:
    """'27200' · '27.200' · '27.200,5' · '1,5' · '17' -> float."""
    s = re.sub(r"[^\d,.\-]", "", str(t or ""))
    if not s or not re.search(r"\d", s):
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif s.count(".") > 1 or re.fullmatch(r"-?\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None


def leer_lista(filas: list[list[str]]) -> list[dict]:
    """Filas de la tabla de "Gestión Movimientos"."""
    out = []
    for f in filas or []:
        if len(f) < 9 or not re.fullmatch(r"\d{10}-\d", (f[0] or "").strip()):
            continue
        out.append({"numero": f[0].strip(), "tipo": f[1], "origen": f[2], "destino": f[3], "emision": _f(f[4]),
                    "carga": _f(f[5]), "vencimiento": _f(f[6]), "pagado": f[7], "estado": f[8]})
    return out


def _seccion(texto: str, nombre: str) -> str:
    i = texto.upper().find(nombre)
    if i < 0:
        return ""
    resto = texto[i + len(nombre):]
    fin = len(resto)
    for s in SECCIONES:
        j = resto.upper().find(s)
        if 0 <= j < fin:
            fin = j
    return resto[:fin]


def _campo(texto: str, etiqueta: str) -> str:
    m = re.search(rf"(?im)^\s*{etiqueta}\s*:\s*(.*?)\s*$", texto)
    if m and m[1]:
        return m[1].strip()
    m = re.search(rf"(?im)^\s*{etiqueta}\s*:\s*\n\s*(.+?)\s*$", texto)      # la etiqueta en un renglón y el valor abajo
    return m[1].strip() if m else ""


def leer_carga(filas: list[list[str]]) -> list[dict]:
    """Renglones de "Detalles de carga": Producto-Uso | Variedad | Acondicionamiento | Cantidad | Peso/Cant | Total
    (envío) | Cantidad | Peso/Cant | Total (arribo) | U. Medida."""
    out = []
    for f in filas or []:
        if len(f) < 10 or numero(f[3]) is None or re.match(r"(?i)producto", f[0] or ""):
            continue
        out.append({"producto": f[0], "variedad": f[1], "acondicionamiento": f[2],
                    "envio": {"cantidad": numero(f[3]), "peso_unidad": numero(f[4]), "total": numero(f[5])},
                    "arribo": {"cantidad": numero(f[6]), "peso_unidad": numero(f[7]), "total": numero(f[8])},
                    "unidad": f[9]})
    return out


def leer_detalle(texto: str, filas: list[list[str]]) -> dict:
    """Pantalla #/verMovimiento/<id>. Lo del transportista no se lee."""
    mov = _seccion(texto, "DATOS DEL MOVIMIENTO")
    pro = _seccion(texto, "DATOS DE PROCEDENCIA")
    des = _seccion(texto, "DATOS DE DESTINO")
    num = re.search(r"DTV\s+(\d{10}-\d)", texto)
    est = re.search(r"(?im)^\s*(Emitido|Vencido|Anulado|Cerrado|Arribado|No admitido|Rechazado|Borrador)\s*$", mov or texto)
    car = re.search(r"FECHA\s+CARGA:?\s*(\d{2}/\d{2}/\d{4})", texto, re.I)
    ven = re.search(r"FECHA\s+VENCIMIENTO:?\s*(\d{2}/\d{2}/\d{4})", texto, re.I)
    comer = re.sub(r"\D", "", _campo(des, r"Comercializador en Destino"))
    return {
        "numero": num[1] if num else "",
        "estado": est[1] if est else "",
        "tipo": _campo(mov, "Tipo"),
        "motivo": next((m for m in re.findall(r"(?im)^\s*Motivo\s*:\s*(.+?)\s*$", mov) if m.strip().upper() != "S/D"), ""),
        "carga": _f(car[1]) if car else "", "vencimiento": _f(ven[1]) if ven else "",
        "procedencia": {"id": _campo(pro, "ID PROCEDENCIA"), "nombre": _campo(pro, "Nombre"), "titular": _campo(pro, "Titular"),
                        "localidad": _campo(pro, "Localidad"), "provincia": _campo(pro, "Provincia")},
        "propietario": _campo(pro, r"Propietario de la mercader[ií]a"),
        "destino": {"id": _campo(des, "ID DESTINO"), "titular": _campo(des, "Titular"), "puesto": _campo(des, "Puesto en Destino")},
        "comercializador_destino": comer,
        "carga_detalle": leer_carga(filas),
    }


def kilos(d: dict) -> float:
    """Kilos que entraron: los de arribo si se cerró el DTV, si no los de envío (solo renglones en Kg)."""
    t = 0.0
    for c in d.get("carga_detalle") or []:
        if not re.match(r"(?i)kg|kilo", c.get("unidad") or ""):
            continue
        v = (c.get("arribo") or {}).get("total") or (c.get("envio") or {}).get("total") or 0
        t += v
    return round(t, 2)


def _ya_leido(cuit: str, num: str, hoy: dt.date) -> bool:
    ruta = os.path.join(DATOS, cuit, "dtv", f"{num}.json")
    try:
        with open(ruta, encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return False
    if not d.get("carga_detalle"):          # 15/12/2026: leído sin el detalle de carga (antes no esperaba la tabla): de nuevo
        return False
    if (d.get("estado") or "").lower() in ESTADOS_FINALES:
        return True
    if any((c.get("arribo") or {}).get("total") for c in d.get("carga_detalle") or []):
        return True
    return bool(d.get("carga")) and d["carga"][:10] < (hoy - dt.timedelta(days=30)).isoformat()


def guardados(cuit: str) -> list[dict]:
    out = []
    for r in sorted(glob.glob(os.path.join(DATOS, cuit, "dtv", "[0-9]*.json"))):
        try:
            with open(r, encoding="utf-8") as fh:
                out.append(json.load(fh))
        except (OSError, ValueError):
            continue
    return out


JS_FECHAS = """(f) => { const ins = [...document.querySelectorAll('input')].filter(i => /^\\d{2}\\/\\d{2}\\/\\d{4}$/.test(i.value));
  if (ins.length < 2) return false;
  [[ins[0], f[0]], [ins[1], f[1]]].forEach(([el, v]) => { el.removeAttribute('readonly'); el.value = v;
    ['input', 'change', 'blur'].forEach(t => el.dispatchEvent(new Event(t, {bubbles: true}))); });
  return true; }"""


def rangos_meses(meses: int, hasta_periodo: str | None, hoy: dt.date) -> list[tuple[dt.date, dt.date]]:
    """Un tramo por mes (de más viejo a más nuevo) hasta el período indicado; el mes en curso, hasta hoy."""
    if hasta_periodo:
        a, m = int(hasta_periodo[:4]), int(hasta_periodo[5:7])
    else:
        a, m = hoy.year, hoy.month
    out = []
    for k in range(meses - 1, -1, -1):
        t = a * 12 + (m - 1) - k
        ini = dt.date(t // 12, t % 12 + 1, 1)
        fin = (dt.date(ini.year + (ini.month == 12), ini.month % 12 + 1, 1) - dt.timedelta(days=1))
        out.append((ini, min(fin, hoy)))
    return [r for r in out if r[0] <= hoy]


TOPE_MIN = int(os.environ.get("ROBOTS_DTV_TOPE_MIN", "90"))


def _esperar_filas(page, segundos: int = 40) -> int:
    """14/12/2026 (Gaby, Ormart y 20-10919480-9 con 20+ DTV en SIGDTV y el robot leía 0): la tabla arranca en
    «Resultado # 0» y los movimientos llegan unos segundos después de Buscar. Se espera a que aparezcan filas, o a que
    el contador «Resultado # N» diga cuántos hay (0 de verdad = sigue en 0 después de la espera)."""
    for _ in range(segundos):
        n = len(leer_lista(page.evaluate(JS_FILAS)))
        if n:
            return n
        try:
            m = re.search(r"Resultado\s*#\s*(\d+)", page.inner_text("body"), re.I)
            if m and int(m[1]) > 0:
                page.wait_for_timeout(1000)
                continue
        except Exception:
            pass
        page.wait_for_timeout(1000)
    return 0


def paso(cuit: str, estado: dict, hoy: dt.date | None = None, maximo: int = 150,
         rangos: list[tuple[dt.date, dt.date]] | None = None):
    hoy = hoy or dt.date.today()

    def buscar(page, base, rango):
        page.goto(base + "#/movimientos", wait_until="domcontentloaded")
        page.get_by_role("button", name=re.compile(r"Buscar", re.I)).first.wait_for(timeout=30_000)
        if rango:
            arca.pausa(0.8, 1.2)
            if not page.evaluate(JS_FECHAS, [rango[0].strftime("%d/%m/%Y"), rango[1].strftime("%d/%m/%Y")]):
                raise arca.ErrorRobot("SIGDTV: no encontré los campos de fecha de la búsqueda")
        page.get_by_role("button", name=re.compile(r"Buscar", re.I)).first.click()
        arca.pausa(2.0, 3.0)
        _esperar_filas(page)
        try:                                                  # de a 100 por página
            page.get_by_role("button", name=re.compile(r"^\s*100\s*$")).first.click(timeout=5_000)
            arca.pausa(1.5, 2.5)
            _esperar_filas(page)
        except Exception:
            pass
        try:
            m = re.search(r"Resultado\s*#\s*(\d+)", page.inner_text("body"), re.I)
            contadores.append(int(m[1]) if m else -1)
        except Exception:
            contadores.append(-1)
        lista, links = [], {}
        for _ in range(30):                                   # páginas
            lista += leer_lista(page.evaluate(JS_FILAS))
            for t, h in page.evaluate(JS_LINKS):
                if h:
                    links[t] = h
            sig = page.get_by_role("button", name=re.compile(r"Siguiente", re.I)).or_(
                page.get_by_role("link", name=re.compile(r"Siguiente", re.I))).first
            try:
                if not sig.count() or not sig.is_enabled() or "disabled" in (sig.get_attribute("class") or ""):
                    break
                antes = lista[-1]["numero"] if lista else ""
                sig.click(timeout=5_000)
                arca.pausa(1.5, 2.5)
                ahora = []
                for _ in range(20):                       # la página nueva tarda en llegar: esperar a que cambie
                    ahora = leer_lista(page.evaluate(JS_FILAS))
                    if ahora and ahora[-1]["numero"] != antes:
                        break
                    page.wait_for_timeout(1000)
                if not ahora or ahora[-1]["numero"] == antes:
                    break
            except Exception:
                break
        return lista, links

    contadores: list[int] = []         # lo que dice «Resultado # N» después de cada búsqueda (-1: no se vio)

    def buscar_numero(page, base, numero, rango):
        """La búsqueda con el campo «# Movimiento» (Numero DTV): queda un solo renglón, el del DTV."""
        page.goto(base + "#/movimientos", wait_until="domcontentloaded")
        page.get_by_role("button", name=re.compile(r"Buscar", re.I)).first.wait_for(timeout=30_000)
        arca.pausa(0.5, 1.0)
        if rango:
            page.evaluate(JS_FECHAS, [rango[0].strftime("%d/%m/%Y"), rango[1].strftime("%d/%m/%Y")])
        campo = page.get_by_placeholder(re.compile(r"N[uú]mero DTV", re.I)).first
        campo.fill(numero)
        page.get_by_role("button", name=re.compile(r"Buscar", re.I)).first.click()
        arca.pausa(1.5, 2.5)
        _esperar_filas(page, 30)

    def fn(ctx, portal):
        page = arca.abrir_servicio(ctx, portal, "sigdtv")
        page.wait_for_load_state("domcontentloaded")
        arca.pausa(2.0, 3.0)
        base = re.match(r"(https?://[^#]+)", page.url)
        base = base[1] if base else "https://aps2.senasa.gov.ar/sigdtv/home.jsp"
        lista, links, err_rangos = [], {}, []
        # 15/12/2026 (Belvedere: «0 en el último mes» y en SIGDTV hay decenas por semana): sin rango, las fechas que trae
        # la pantalla para el robot no son las de una persona; se ponen siempre: los últimos 35 días
        for r in (rangos or [(hoy - dt.timedelta(days=35), hoy)]):
            try:
                l_, k_ = buscar(page, base, r)
                lista += l_
                links.update(k_)
            except Exception as e:                            # un mes que falla no frena a los demás
                if not rangos:
                    raise
                err_rangos.append(f"{r[0]:%m/%Y}: {type(e).__name__}: {str(e)[:100]}")
        if not lista:
            # 14/12/2026 (Belvedere: 0 DTV y en SIGDTV hay cientos): queda la pantalla para «ver pantalla»
            try:
                os.makedirs(os.path.join(DATOS, cuit, "capturas"), exist_ok=True)
                page.screenshot(path=os.path.join(DATOS, cuit, "capturas",
                                                  f"error_dtv_vacio_{dt.datetime.now():%Y%m%d-%H%M%S}.png"), full_page=True)
            except Exception:
                pass
            if any(c > 0 for c in contadores):
                raise arca.ErrorRobot(f"SIGDTV dice que hay {max(contadores)} movimientos pero el robot no pudo leer la tabla")
        vistos = {}
        for x in lista:
            vistos[x["numero"]] = x
        lista = list(vistos.values())
        carpeta = os.path.join(DATOS, cuit, "dtv")
        os.makedirs(carpeta, exist_ok=True)
        leidos, errores = 0, list(err_rangos)
        prog = os.path.join(carpeta, "_progreso.json")
        # 15/12/2026 (Gaby: un pedido de DTV llevaba 553 minutos y frenaba a los demás): tope de tiempo por pedido. Lo
        # leído queda guardado; al volver a pedirlo sigue con los que faltan (los ya leídos no se vuelven a abrir)
        tope = time.time() + TOPE_MIN * 60
        cortado = 0
        sin_carga_captura: list = []
        for i, x in enumerate(lista):
            if time.time() > tope:
                cortado = len(lista) - i
                break
            if i % 5 == 0:                    # 15/12/2026: la barra de pedidos calcula cuánto falta con esto
                try:
                    with open(prog, "w", encoding="utf-8") as fh:
                        json.dump({"hechos": i, "total": len(lista), "hora": dt.datetime.now().isoformat(timespec="seconds")}, fh)
                except OSError:
                    pass
            if leidos >= maximo or _ya_leido(cuit, x["numero"], hoy):
                continue
            try:
                h = links.get(x["numero"], "")
                if h.startswith("#"):
                    page.goto(base + h, wait_until="domcontentloaded")
                else:
                    # 14/12/2026 (Gaby: 520 DTV, 410 con error «waiting for get_by_text(número)»): volver a buscar el mes
                    # entero dejaba la tabla en la ÚLTIMA página y el DTV casi nunca estaba ahí. Se busca por su número.
                    rr = next((r for r in (rangos or []) if r[0].isoformat() <= x["carga"][:10] <= r[1].isoformat()), None)
                    buscar_numero(page, base, x["numero"], rr)
                    page.get_by_text(x["numero"], exact=True).first.click(timeout=15_000)
                page.get_by_text(re.compile(r"DETALLES DE CARGA", re.I)).first.wait_for(timeout=30_000)
                arca.pausa(0.8, 1.5)
                # 15/12/2026 (Gaby: 46 de 46 DTV sin productos ni kilos): el título está antes que los renglones; se
                # espera a que llegue algún renglón de carga (hasta 20 s)
                filas = page.evaluate(JS_FILAS)
                for _ in range(20):
                    if leer_carga(filas):
                        break
                    page.wait_for_timeout(1000)
                    filas = page.evaluate(JS_FILAS)
                d = leer_detalle(page.inner_text("body"), filas)
                if not d.get("carga_detalle") and not sin_carga_captura:
                    sin_carga_captura.append(x["numero"])         # una pantalla para ver qué tiene (ver pantalla)
                    try:
                        os.makedirs(os.path.join(DATOS, cuit, "capturas"), exist_ok=True)
                        page.screenshot(path=os.path.join(DATOS, cuit, "capturas",
                                        f"error_dtv_sin_carga_{dt.datetime.now():%Y%m%d-%H%M%S}.png"), full_page=True)
                    except Exception:
                        pass
                if d["numero"] and d["numero"] != x["numero"]:
                    raise arca.ErrorRobot(f"abrió el DTV {d['numero']} en lugar del {x['numero']}")
                d.update({"numero": x["numero"], "estado": d["estado"] or x["estado"], "emision": x["emision"],
                          "tipo_corto": x["tipo"], "leido": hoy.isoformat(), "kilos": 0.0})
                d["kilos"] = kilos(d)
                with open(os.path.join(carpeta, f"{x['numero']}.json"), "w", encoding="utf-8") as fh:
                    json.dump(d, fh, ensure_ascii=False, indent=1)
                leidos += 1
            except Exception as e:                                  # un DTV que no abre no frena a los demás
                errores.append(f"{x['numero']}: {type(e).__name__}: {str(e)[:120]}")
        try:
            os.remove(prog)
        except OSError:
            pass
        res = {"fecha": hoy.isoformat(), "en_lista": len(lista), "leidos": leidos, "errores": errores, "lista": lista, "cortado": cortado,
               "contador_sigdtv": contadores,
               "rangos": [f"{a:%Y-%m-%d}/{b:%Y-%m-%d}" for a, b in (rangos or [])]}
        with open(os.path.join(carpeta, "_ultima.json"), "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
        # 14/12/2026: con rango de meses, si la búsqueda falló en TODOS los meses no es "OK con 0 DTV"
        if rangos and not lista and len(err_rangos) >= len(rangos):
            raise arca.ErrorRobot(f"SIGDTV: la búsqueda por fechas falló en los {len(rangos)} meses ({err_rangos[0]})")
        if lista and errores and not leidos and len(errores) >= len(lista):
            raise arca.ErrorRobot(f"SIGDTV: no se pudo abrir ningún DTV ({errores[0]})")
        estado["resultado"] = (f"OK DTV: {len(lista)} en {'los ' + str(len(rangos)) + ' meses' if rangos else 'el último mes'}, "
                               f"{leidos} leídos ahora" + (f", {len(errores)} con error" if errores else "")
                               + (f" · cortó a los {TOPE_MIN} min: faltan {cortado}, volver a pedirlo para seguir" if cortado else ""))
        page.close()
        return dict(estado)
    return fn


def correr(cuit, periodo, usuario, clave, metodo="Directo", visible=False, meses=None, **_):
    """Sin `meses`: el último mes (la búsqueda por defecto del SIGDTV). Con `meses` (pedido de rango, p. ej. el año al
    dar de alta un puestero): mes por mes hasta `periodo`, y lee el detalle de todos."""
    estado: dict = {}
    hoy = dt.date.today()
    rangos = rangos_meses(int(meses), periodo, hoy) if meses else None
    arca.ejecutar(usuario, clave, [("sigdtv", paso(cuit, estado, hoy, maximo=3000 if meses else 150, rangos=rangos))],
                  os.path.join(DATOS, cuit, "capturas"), visible)
    return {"cuit": cuit, "dtv": estado.get("resultado")}
