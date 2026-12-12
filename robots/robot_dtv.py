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


def paso(cuit: str, estado: dict, hoy: dt.date | None = None, maximo: int = 150):
    hoy = hoy or dt.date.today()

    def fn(ctx, portal):
        page = arca.abrir_servicio(ctx, portal, "sigdtv")
        page.wait_for_load_state("domcontentloaded")
        arca.pausa(2.0, 3.0)
        base = re.match(r"(https?://[^#]+)", page.url)
        base = base[1] if base else "https://aps2.senasa.gov.ar/sigdtv/home.jsp"
        page.goto(base + "#/movimientos", wait_until="domcontentloaded")
        page.get_by_role("button", name=re.compile(r"Buscar", re.I)).first.wait_for(timeout=30_000)
        page.get_by_role("button", name=re.compile(r"Buscar", re.I)).first.click()
        arca.pausa(2.0, 3.0)
        try:                                                  # de a 100 por página
            page.get_by_role("button", name=re.compile(r"^\s*100\s*$")).first.click(timeout=5_000)
            arca.pausa(1.5, 2.5)
        except Exception:
            pass
        lista, links = [], {}
        for _ in range(20):                                   # páginas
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
                ahora = leer_lista(page.evaluate(JS_FILAS))
                if not ahora or ahora[-1]["numero"] == antes:
                    break
            except Exception:
                break
        vistos = {}
        for x in lista:
            vistos[x["numero"]] = x
        lista = list(vistos.values())
        carpeta = os.path.join(DATOS, cuit, "dtv")
        os.makedirs(carpeta, exist_ok=True)
        leidos, errores = 0, []
        for x in lista:
            if leidos >= maximo or _ya_leido(cuit, x["numero"], hoy):
                continue
            try:
                h = links.get(x["numero"], "")
                if h.startswith("#"):
                    page.goto(base + h, wait_until="domcontentloaded")
                else:
                    page.goto(base + "#/movimientos", wait_until="domcontentloaded")
                    page.get_by_role("button", name=re.compile(r"Buscar", re.I)).first.click()
                    arca.pausa(1.5, 2.5)
                    page.get_by_text(x["numero"], exact=True).first.click(timeout=15_000)
                page.get_by_text(re.compile(r"DETALLES DE CARGA", re.I)).first.wait_for(timeout=30_000)
                arca.pausa(0.8, 1.5)
                d = leer_detalle(page.inner_text("body"), page.evaluate(JS_FILAS))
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
        res = {"fecha": hoy.isoformat(), "en_lista": len(lista), "leidos": leidos, "errores": errores, "lista": lista}
        with open(os.path.join(carpeta, "_ultima.json"), "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
        if lista and errores and not leidos:
            raise arca.ErrorRobot(f"SIGDTV: no se pudo abrir ningún DTV ({errores[0]})")
        estado["resultado"] = (f"OK DTV: {len(lista)} en el último mes, {leidos} leídos ahora"
                               + (f", {len(errores)} con error" if errores else ""))
        page.close()
        return dict(estado)
    return fn


def correr(cuit, periodo, usuario, clave, metodo="Directo", visible=False, **_):
    estado: dict = {}
    arca.ejecutar(usuario, clave, [("sigdtv", paso(cuit, estado))], os.path.join(DATOS, cuit, "capturas"), visible)
    return {"cuit": cuit, "dtv": estado.get("resultado")}
