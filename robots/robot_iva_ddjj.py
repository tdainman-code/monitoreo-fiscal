"""DDJJ de IVA presentadas: saldos a favor que arrastran al mes siguiente (Gaby 02/12/2026, solapa Proyección de IVA).

Recorrido (relevado con Gaby el 02/12/2026; cliente con apoderado, Portal IVA "REPRESENTANDO A: … [CUIT 30-…]"):
  Mis servicios -> PORTAL IVA -> "Declaraciones juradas presentadas" (#/declaraciones.anteriores)
     "Declaración Jurada de IVA": filas Período Fiscal | Formulario (2051 IVA Simple / 2002 viejo) | Secuencia | Presentación
     botones por fila (title): "Descargar acuse de recibo", "Ver declaración jurada", "Descargar formulario",
                               "Generar VEP" (NUNCA se toca), "Rectificar" (NUNCA se toca)
     Con rectificativa, el mismo período aparece dos veces: primero la rectificativa (la que vale).
  "Descargar formulario" (F.2051) abre en la MISMA pestaña api/app/f2051?operacion=COMPROBANTE_PRESENTACION… y termina en
     siapweb-f2051.afip.gob.ar/f2051/index.html#/report.comprobante: "Comprobante Declaración Jurada | 09/2026",
     CUIT, Período 202609, Fecha de Presentación, Secuencia, y los renglones con "$ 1.234,56":
       Determinación del impuesto: Total del débito fiscal del período · Total del crédito fiscal del período ·
         Saldo técnico a favor del contribuyente del período anterior · Saldo técnico a favor del contribuyente
       Determinación de la posición mensual: Saldo técnico a favor de ARCA · Saldo técnico a favor del contribuyente ·
         Saldo a favor de libre disponibilidad del período anterior neto de usos · Total de retenciones, percepciones y
         pagos a cuenta neto de restituciones · Saldo de libre disponibilidad a favor del contribuyente del período
     VOLVER vuelve a la lista.
Guarda DATOS/<cuit>/iva_ddjj/<AAAA-MM>.json con los saldos que quedan al cierre del período (los que usa el mes
siguiente). Solo consulta: no presenta, no rectifica, no genera VEP.
"""
from __future__ import annotations

import json
import os
import re
import time

from . import arca
from .robot_libro_iva import PROHIBIDO, _controlar_cuit, _texto, elegir_representado, prioridad

DATOS = os.environ.get("ROBOTS_DATOS", "/var/lib/robots/datos")

RENGLONES = {
    "debito": r"Total del d[eé]bito fiscal del per[ií]odo",
    "credito": r"Total del cr[eé]dito fiscal del per[ií]odo",
    "saldo_tecnico_anterior": r"Saldo t[eé]cnico a favor del contribuyente del per[ií]odo anterior",
    "saldo_tecnico_arca": r"Saldo t[eé]cnico a favor de (ARCA|AFIP)",
    "saldo_tecnico": r"Saldo t[eé]cnico a favor del contribuyente",
    "sld_anterior": r"Saldo a favor de libre disponibilidad del per[ií]odo anterior neto de usos",
    "retenciones": r"Total de retenciones, percepciones y pagos a cuenta neto de restituciones",
    "sld": r"Saldo de libre disponibilidad a favor del contribuyente del per[ií]odo",
    "saldo_impuesto_arca": r"Saldo (de|del) impuesto a favor de (ARCA|AFIP)",
}

# Botones de cada fila (título / aria-label / tooltip / texto): el de "Descargar formulario" (el F.2051 en pantalla) y,
# de respaldo, el "ojo" (Ver declaración jurada). Las filas se ubican subiendo desde CUALQUIER botón de la fila hasta el
# primer contenedor que muestra un período MM/AAAA (igual que el Libro IVA, que anda). 03/12/2026: antes se buscaba solo
# [title='Descargar formulario'] y, si el botón tenía el nombre por otro lado, la lista "no aparecía".
JS_FILAS = r"""() => {
  const etiqueta = b => ['innerText', 'title'].map(k => b[k] || '').concat(['aria-label', 'data-original-title',
      'uib-tooltip', 'tooltip', 'mattooltip', 'ng-reflect-message', 'alt'].map(a => b.getAttribute(a) || ''))
      .concat([...b.querySelectorAll('[title],[aria-label],[alt]')].map(x => (x.getAttribute('title') || '') + ' ' +
               (x.getAttribute('aria-label') || '') + ' ' + (x.getAttribute('alt') || ''))).join(' ').replace(/\s+/g, ' ').trim();
  const reP = /(?<![\d\/])(\d{2})\/(\d{4})(?![\d\/])/;
  const botones = [...document.querySelectorAll('button, a, [role=button]')]
      .filter(b => /formulario|declaraci[oó]n jurada|acuse|rectificar|vep/i.test(etiqueta(b)));
  const filas = [];
  botones.forEach(b => {
    let e = b.parentElement;
    while (e && !reP.test(e.innerText || '')) e = e.parentElement;
    if (!e || filas.includes(e)) return;
    filas.push(e);
  });
  return filas.map((e, i) => {
    e.setAttribute('data-robot-dj', String(i));
    const t = (e.innerText || '').replace(/\s+/g, ' ');
    const m = t.match(reP), f = t.match(/(\d{2}\/\d{2}\/\d{4})/), fo = t.match(/\b(2051|2002)\b/);
    const bs = [...e.querySelectorAll('button, a, [role=button]')];
    const lab = bs.map(etiqueta);
    let k = lab.findIndex(x => /descargar formulario|formulario/i.test(x) && !/vep|rectific/i.test(x));
    let via = 'formulario';
    if (k < 0) { k = lab.findIndex(x => /ver declaraci[oó]n|^ver$|visualizar/i.test(x)); via = 'ver'; }
    if (k >= 0) bs[k].setAttribute('data-robot-form', String(i));
    return {fila: String(i), boton: k >= 0 ? String(i) : null, via: via, periodo: m ? m[2] + '-' + m[1] : null,
            fecha: f ? f[1] : null, formulario: fo ? fo[1] : '', botones: lab, texto: t.slice(0, 200),
            secuencia: (t.match(/(\d+)\s*°?\s*rectificativa/i) || [0, 0])[1] | 0};
  });
}"""


def _num(t: str) -> float:
    t = t.replace("$", "").replace(" ", "").replace(" ", "")
    neg = t.startswith("-") or (t.startswith("(") and t.endswith(")"))
    t = t.strip("-()").replace(".", "").replace(",", ".")
    try:
        v = float(t)
    except ValueError:
        return 0.0
    return -v if neg else v


def leer_comprobante(texto: str) -> dict:
    """Lee la pantalla 'Comprobante Declaración Jurada' del F.2051 (texto de la página). Cada renglón es un rótulo y,
    en la línea siguiente (o en la misma), el importe '$ 1.234,56'."""
    m = re.search(r"Comprobante Declaraci[oó]n Jurada\s*\|\s*(\d{2})/(\d{4})", texto)
    m2 = m or re.search(r"Determinaci[oó]n del impuesto", texto, re.I)
    texto = texto[m2.start():] if m and m2 else texto   # el encabezado tiene el CUIT del usuario que ingresó
    lineas = [x.strip() for x in texto.splitlines() if x.strip()]
    out: dict = {}
    if m:
        out["periodo"] = f"{m[2]}-{m[1]}"
    else:
        mp = re.search(r"Per[ií]odo(?: Fiscal)?\s*\n?\s*(\d{4})(\d{2})\b", texto) or None
        mq = re.search(r"Per[ií]odo(?: Fiscal)?\s*\n?\s*(\d{2})/(\d{4})", texto)
        out["periodo"] = f"{mp[1]}-{mp[2]}" if mp else (f"{mq[2]}-{mq[1]}" if mq else "")
    mf = re.search(r"Fecha de Presentaci[oó]n\s*\n?\s*(\d{2}/\d{2}/\d{4})", texto)
    out["fecha_presentacion"] = mf[1] if mf else ""
    ms = re.search(r"Secuencia\s*\n?\s*([^\n]+)", texto)
    out["secuencia"] = ms[1].strip() if ms else ""
    mc = re.search(r"CUIT\s*\n?\s*(\d{2}-\d{8}-\d)", texto)
    out["cuit"] = mc[1] if mc else ""
    for i, ln in enumerate(lineas):
        imp = re.search(r"-?\$\s*-?[\d.]+,\d{2}", ln)
        rotulo = ln[:imp.start()].strip() if imp else ln
        if not imp and i + 1 < len(lineas) and re.fullmatch(r"-?\$\s*-?[\d.]+,\d{2}", lineas[i + 1]):
            imp_txt = lineas[i + 1]
        elif imp and rotulo:
            imp_txt = imp[0]
        else:
            continue
        for clave, rx in RENGLONES.items():
            if re.fullmatch(rx, rotulo, re.I):
                out[clave] = _num(imp_txt)         # "Saldo técnico a favor del contribuyente" aparece dos veces: igual
                break
    return out


def completo(d: dict) -> bool:
    """¿Se leyó la liquidación? Alcanza con algún renglón conocido; lo que no figura vale 0 (por ejemplo, con saldo a
    pagar no hay saldo técnico a favor del contribuyente). 03/12/2026: antes se exigía 'saldo técnico a favor del
    contribuyente' y una DDJJ con otro formato quedaba sin leer."""
    return any(k in d for k in ("debito", "credito", "saldo_tecnico", "saldo_tecnico_arca", "sld", "saldo_impuesto_arca"))


def _guardar(cuit: str, d: dict) -> None:
    carpeta = os.path.join(DATOS, cuit, "iva_ddjj")
    os.makedirs(carpeta, exist_ok=True)
    d = {**d, "saldo_tecnico": d.get("saldo_tecnico", 0.0), "sld": d.get("sld", 0.0)}
    with open(os.path.join(carpeta, f"{d['periodo']}.json"), "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=1)


def _estado(cuit: str, **kw) -> None:
    """Último resultado por cliente (la web lo muestra: por qué no se leyó)."""
    import datetime as _dt
    carpeta = os.path.join(DATOS, cuit, "iva_ddjj")
    try:
        os.makedirs(carpeta, exist_ok=True)
        with open(os.path.join(carpeta, "_estado.json"), "w", encoding="utf-8") as fh:
            json.dump({"fecha": _dt.datetime.now().isoformat(timespec="seconds"), **kw}, fh, ensure_ascii=False, indent=1)
    except OSError:
        pass


def _ya_leida(cuit: str, f: dict) -> bool:
    ruta = os.path.join(DATOS, cuit, "iva_ddjj", f"{f['periodo']}.json")
    if not os.path.exists(ruta):
        return False
    try:
        with open(ruta, encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return False
    return d.get("fecha_presentacion") == f.get("fecha")


def iva_activo_registral(cuit: str):
    """True / False según el Sistema Registral (impuesto 30 IVA ACTIVO); None si no hay lectura."""
    import glob as _g
    rutas = sorted(_g.glob(os.path.join(DATOS, cuit, "sistema_registral", "*.json")))
    if not rutas:
        return None
    try:
        with open(rutas[-1], encoding="utf-8") as fh:
            imp = json.load(fh).get("impuestos") or []
    except (OSError, ValueError):
        return None
    if not imp:
        return None
    return any(str(i.get("codigo")) == "30" and re.match(r"ACTIVO", str(i.get("estado") or ""), re.I) for i in imp)


def condicion_ficha(cuit: str) -> str:
    """Condición frente al IVA cargada en la ficha del cliente (web), '' si no está."""
    try:
        from . import avisos
        return str((avisos.contactos().get(cuit) or {}).get("condicion_iva") or "").strip()
    except Exception:
        return ""


def no_inscripto(cuit: str) -> bool:
    """04/12/2026 (Gaby): exento / monotributo -> el Portal IVA no aplica; las ventas salen de Mis Comprobantes.
    Manda la ficha; si está vacía, el Sistema Registral."""
    c = condicion_ficha(cuit)
    if c:
        return c != "Responsable inscripto"
    return iva_activo_registral(cuit) is False


def sin_iva_hace_2_anios(cuit: str) -> bool:
    """La lista de DDJJ de IVA presentadas (presentadas.json) tiene filas y la última es de hace más de 2 años."""
    import datetime as _dt
    try:
        with open(os.path.join(DATOS, cuit, "iva_ddjj", "presentadas.json"), encoding="utf-8") as fh:
            pers = [x.get("periodo") or "" for x in json.load(fh)]
    except (OSError, ValueError, TypeError):
        return False
    pers = [p for p in pers if re.match(r"\d{4}-\d{2}$", p)]
    return bool(pers) and max(pers) < (_dt.date.today() - _dt.timedelta(days=730)).strftime("%Y-%m")


def es_inscripto(cuit: str) -> bool:
    """¿Tiene DDJJ de IVA? 03/12/2026: antes se usaba solo la 'categoría' que deja el robot de Libro IVA, y un cliente al
    que una vez no le apareció el botón del Portal IVA (falla de la página) quedaba como 'monotributo' para siempre."""
    if sin_iva_hace_2_anios(cuit):                     # 10/12/2026: la última DDJJ presentada tiene más de 2 años
        return False
    c = condicion_ficha(cuit)                         # 04/12/2026: la ficha manda
    if c:
        return c == "Responsable inscripto"
    reg = iva_activo_registral(cuit)
    if reg is not None:
        return reg
    if prioridad(cuit) != 3:
        return True
    from .robot_libro_iva import _es_monotributista
    return not _es_monotributista(cuit)


def _mes_antes(per: str) -> str:
    a, m = int(per[:4]), int(per[5:7])
    return f"{a - 1}-12" if m == 1 else f"{a}-{m - 1:02d}"


def falta_leer(cuit: str, hoy=None) -> bool:
    """¿Hay que entrar en la diaria? Inscriptos a los que les falta la DDJJ del mes anterior o la del anterior a ese
    (las dos que usa la Proyección de IVA: mes en curso y mes anterior)."""
    import datetime as _dt
    hoy = hoy or _dt.date.today()
    if not es_inscripto(cuit):
        return False
    ant = (hoy.replace(day=1) - _dt.timedelta(days=1)).strftime("%Y-%m")
    if bloqueado_hoy(cuit, hoy):
        return False
    return any(_necesita(cuit, p, hoy) for p in (ant, _mes_antes(ant)))


def _necesita(cuit: str, per: str, hoy) -> bool:
    """¿Falta leer la DDJJ de 'per'? 03/12/2026: si hoy el robot ya leyó la lista de presentadas y ese mes no estaba
    (por ejemplo noviembre, que vence a mediados de diciembre), no cuenta como pendiente hasta mañana. Antes contaba y
    la lectura automática volvía a entrar a todos los inscriptos."""
    if os.path.exists(os.path.join(DATOS, cuit, "iva_ddjj", f"{per}.json")):
        return False
    try:
        with open(os.path.join(DATOS, cuit, "iva_ddjj", "_estado.json"), encoding="utf-8") as fh:
            est = json.load(fh)
        with open(os.path.join(DATOS, cuit, "iva_ddjj", "presentadas.json"), encoding="utf-8") as fh:
            pres = {x.get("periodo") for x in json.load(fh)}
    except (OSError, ValueError, TypeError):
        return True
    if str(est.get("fecha", ""))[:10] == hoy.isoformat() and est.get("estado") in ("ok", "sin DDJJ") and per not in pres:
        return False
    return True


BLOQUEANTES = ("SinRepresentado", "no está entre las personas", "ClaveInvalida", "CLAVE INVÁLIDA", "clave inválida")


def bloqueado_hoy(cuit: str, hoy=None) -> bool:
    """Gaby 16/12/2026: si hoy ARCA dijo que el usuario no puede representar al cliente (falta la delegación) o que la
    clave es inválida, reintentar cada hora y media no sirve: no cuenta como pendiente hasta mañana y la corrida no queda
    en rojo por eso. Lo arregla una persona (delegación o clave nueva)."""
    import datetime as _dt
    hoy = hoy or _dt.date.today()
    try:
        with open(os.path.join(DATOS, cuit, "iva_ddjj", "_estado.json"), encoding="utf-8") as fh:
            est = json.load(fh)
    except (OSError, ValueError):
        return False
    return (str(est.get("fecha", ""))[:10] == hoy.isoformat() and est.get("estado") == "error"
            and any(b in str(est.get("error") or "") for b in BLOQUEANTES))


def _es_fila_dj(f: dict) -> bool:
    """Fila de DDJJ de IVA (F.2051 / F.2002), no del Libro IVA (F2083) que tiene botones parecidos."""
    return bool(f.get("periodo")) and not re.search(r"\bF?2083\b", f.get("texto") or "")


def _hay_filas(page) -> bool:
    try:
        return any(_es_fila_dj(f) for f in page.evaluate(JS_FILAS))
    except Exception:
        return False


def _lista_vacia(page) -> bool:
    return arca._hay_texto(page, r"no (hay|se encontraron|existen|registra|ten[eé]s)") and \
        arca._hay_texto(page, r"Declaraci[oó]n(es)? [Jj]urada")


def _esperar_lista(page, seg: int) -> bool:
    limite, inicio = time.time() + seg, time.time()
    while time.time() < limite:
        if _hay_filas(page) or _lista_vacia(page):
            return True
        if time.time() - inicio > 20 and arca._hay_texto(page, r"Declaraci[oó]n Jurada de IVA") \
                and not page.locator("[data-robot-dj]").count() and not arca._hay_texto(page, r"cargando|aguard"):
            return True                                # título de la lista y ninguna fila: no hay DDJJ presentadas
        page.wait_for_timeout(1000)
    return False


JS_UI = r"""() => ({
  hash: (location.hash || '').split('?')[0],
  titulos: [...document.querySelectorAll('h1,h2,h3,h4,.card-title,.panel-title')].map(e => (e.innerText || '').trim()).filter(t => t && t.length < 60).slice(0, 30),
  botones: [...document.querySelectorAll('button,a,[role=button]')].map(e => ((e.innerText || '').trim() || e.title || e.getAttribute('aria-label') || '').trim())
              .filter(t => t && t.length < 40).slice(0, 60)
})"""


def ui(page) -> dict:
    """Títulos y botones de la pantalla (sin datos del cliente: la web solo publica los que se repiten en varios)."""
    try:
        return page.evaluate(JS_UI)
    except Exception:
        return {}


TARJETAS_DJ = (r"Declaraci[oó]n(es)?\s+[Jj]urada(s)?(\s+(de\s+)?IVA)?", r"DD\.?JJ\.?(\s+(de\s+)?IVA)?",
               r"(F\.?\s*)?2051.*|IVA\s+Simple.*|Declaraci[oó]n(es)?\s+[Jj]urada(s)?\s+(mensual(es)?|del?\s+IVA).*")


def _click_tarjeta_dj(page) -> bool:
    """En "Declaraciones juradas presentadas" (#/anteriores): CONSULTAR de la tarjeta de la DDJJ de IVA. Si el título no
    es ninguno de los conocidos, la tarjeta con CONSULTAR que NO es la del Libro IVA."""
    from .robot_libro_iva import _boton_en_tarjeta, _xp_texto
    limite = time.time() + 40                          # las tarjetas tardan en dibujarse
    while time.time() < limite and not any(page.get_by_text(re.compile(rf"^\s*{t}\s*$", re.I)).count() for t in TARJETAS_DJ):
        if page.locator(f"xpath=//{_xp_texto('consultar')}").count() >= 2:
            break
        page.wait_for_timeout(1000)
    for t in TARJETAS_DJ:
        loc = page.get_by_text(re.compile(rf"^\s*{t}\s*$", re.I))
        if loc.count():
            try:
                _boton_en_tarjeta(page, t).click()
                return True
            except Exception:
                pass
    cons = page.locator(f"xpath=//{_xp_texto('consultar')}")
    for k in range(cons.count()):
        b = cons.nth(k)
        try:
            tarjeta = b.locator("xpath=ancestor::*[contains(@class,'card') or contains(@class,'panel') or self::li][1]")
            txt = tarjeta.inner_text(timeout=2000) if tarjeta.count() else ""
        except Exception:
            txt = ""
        if txt and not re.search(r"Libro\s+IVA|presentadas", txt, re.I):
            b.click()
            return True
    return False


def _ir_a_lista(page, base: str) -> None:
    """Lista "Declaración Jurada de IVA". Como el Libro IVA, que anda en producción: inicio -> "Declaraciones juradas
    presentadas" -> CONSULTAR de la tarjeta de la DDJJ. Si no, la dirección directa (#/declaraciones.anteriores, la
    que se vio con Gaby). Lista con el título y sin filas durante 20 s = sin DDJJ presentadas (como en el Libro IVA)."""
    if _hay_filas(page):
        return
    from .robot_libro_iva import _boton_en_tarjeta
    try:
        if not re.search(r"#/anteriores", page.url):
            if "#/" not in page.url or re.search(r"#/(changeRelation|declaraciones|livas)", page.url):
                page.goto(base + "#/", wait_until="domcontentloaded")
                arca.pausa(1.0, 2.0)
            _boton_en_tarjeta(page, "Declaraciones juradas presentadas").click()
            arca.pausa(1.0, 2.0)
        if _click_tarjeta_dj(page) and _esperar_lista(page, 45):
            return
    except Exception:
        pass
    _si_volvio_al_login(page)
    page.goto(base + "#/declaraciones.anteriores", wait_until="domcontentloaded")
    if _esperar_lista(page, 30):
        return
    _si_volvio_al_login(page)
    raise arca.ErrorRobot("Portal IVA: no apareció la lista de declaraciones juradas de IVA presentadas")


def _si_volvio_al_login(page) -> None:
    """04/12/2026 (captura de los 81 'no apareció la lista'): ARCA había cerrado la sesión y la página era la de
    'Ingresar con Clave Fiscal'. Eso no es un error de la pantalla: es sesión perdida y el robot vuelve a entrar."""
    try:
        txt = page.inner_text("body", timeout=3000)
    except Exception:
        txt = ""
    if re.search(r"auth\.afip|/contribuyente_/login|login\.xhtml", page.url or "", re.I) or \
            re.search(r"Ingresar con Clave Fiscal", txt, re.I):
        raise arca.SesionPerdida("Portal IVA: ARCA cerró la sesión (volvió a 'Ingresar con Clave Fiscal')")


def _filas(page) -> list[dict]:
    filas, vistos = [], set()
    for f in page.evaluate(JS_FILAS):              # la primera de cada período es la última presentación
        if _es_fila_dj(f) and f["periodo"] not in vistos:
            vistos.add(f["periodo"])
            filas.append(f)
    filas.sort(key=lambda f: f["periodo"], reverse=True)
    return filas


def _abrir_y_leer(ctx, page, f: dict) -> tuple[dict, object]:
    """Toca "Descargar formulario" (o el ojo) de la fila y lee la DDJJ, sea en la misma pestaña o en una nueva."""
    b = page.locator(f"[data-robot-form='{f['boton']}']").first
    etiqueta = " ".join(x for x in f.get("botones") or [] if x)
    lab = b.evaluate("e => [e.innerText, e.title, e.getAttribute('aria-label')].join(' ')") or ""
    if PROHIBIDO.search(lab) and not re.search(r"formulario|ver declaraci", lab, re.I):
        raise arca.ErrorRobot(f"DDJJ IVA: el botón '{lab}' no es de consulta; no se tocó")
    antes = set(ctx.pages)
    b.click()
    limite = time.time() + 90
    tp = None
    while time.time() < limite:
        nuevas = [p for p in ctx.pages if p not in antes]
        for cand in nuevas + [page]:
            try:
                t = _texto(cand)
            except Exception:
                continue
            if re.search(r"Determinaci[oó]n del impuesto|Comprobante Declaraci[oó]n Jurada\s*\|", t, re.I):
                tp = cand
                break
        if tp:
            break
        page.wait_for_timeout(1000)
    if tp is None:
        raise arca.ErrorRobot(f"DDJJ IVA {f['periodo']}: tocando '{etiqueta[:80]}' no apareció la declaración")
    tp.wait_for_timeout(1500)
    return leer_comprobante(_texto(tp)), tp


def _volver(ctx, page, tp, base: str, cuit: str) -> None:
    """Vuelve a la lista: cierra la pestaña de la DDJJ (si abrió aparte) y, como en el Libro IVA, vuelve a elegir la
    empresa (el Portal IVA puede volver representando al propio usuario)."""
    for extra in [x for x in ctx.pages if x is not page and (tp is None or x is tp)]:
        if extra.url.startswith(("https://portalcf", "https://auth")):
            continue                                   # el portal de ARCA (Mis servicios) no se cierra
        try:
            extra.close()
        except Exception:
            pass
    if tp is page or tp is None or "siapweb.cloud" not in page.url:
        page.goto(base + "#/", wait_until="domcontentloaded")
    arca.pausa(1.0, 2.0)
    if "changeRelation" in page.url:
        page.goto(base + "#/", wait_until="domcontentloaded")
    elegir_representado(page, cuit)
    _controlar_cuit(page, cuit, "Portal IVA")
    _ir_a_lista(page, base)


def paso(cuit: str, estado: dict, meses: int = 2):
    """Lee las últimas `meses` DDJJ de IVA presentadas que todavía no estén leídas. Cada mes que falla queda anotado
    (con la pantalla) y no frena los demás."""
    def fn(ctx, portal):
        try:
            page = arca.abrir_servicio(ctx, portal, "portal_iva")
        except arca.RequiereIntervencion:
            if iva_activo_registral(cuit):
                _estado(cuit, estado="error", error="El Portal IVA no aparece en Mis servicios y el Sistema Registral dice IVA activo")
                raise arca.ErrorRobot("Portal IVA no aparece en Mis servicios aunque tiene IVA activo (falta delegar PORTAL IVA "
                                      "o falla de la página)")
            estado["_servicio"] = "sin servicio (sin Portal IVA: monotributo o exento)"
            _estado(cuit, estado="sin servicio", error="sin Portal IVA (monotributo o exento)")
            return dict(estado)
        page.wait_for_load_state("domcontentloaded")
        base = page.url.split("#")[0]
        elegir_representado(page, cuit)
        _controlar_cuit(page, cuit, "Portal IVA")
        try:
            _ir_a_lista(page, base)
        except arca.ErrorRobot as e:
            _estado(cuit, estado="error", error=str(e), url=page.url, texto=_texto(page)[:3000], ui=ui(page))
            raise
        filas = _filas(page)
        try:                                           # lista completa: la web la cruza con el Libro IVA (02/12/2026)
            carpeta = os.path.join(DATOS, cuit, "iva_ddjj")
            os.makedirs(carpeta, exist_ok=True)
            with open(os.path.join(carpeta, "presentadas.json"), "w", encoding="utf-8") as fh:
                json.dump([{"periodo": f["periodo"], "fecha": f.get("fecha"), "formulario": f.get("formulario")} for f in filas],
                          fh, ensure_ascii=False)
        except OSError:
            pass
        if not filas:
            estado["_servicio"] = "sin DDJJ de IVA presentadas"
            _estado(cuit, estado="sin DDJJ", error="la lista de DDJJ de IVA presentadas está vacía", texto=_texto(page)[:2000])
        errores = []
        # 10/12/2026 (Gaby: "pide abrir DDJJ de IVA con fecha viejísima y ahora es monotributo hace tiempo"): solo las
        # DDJJ de los últimos 2 años. Si la última presentada es más vieja, hoy no presenta IVA: no es un error.
        import datetime as _dt
        limite = (_dt.date.today() - _dt.timedelta(days=730)).strftime("%Y-%m")
        if filas and filas[0]["periodo"] < limite:
            estado["_servicio"] = f"no presenta IVA desde {filas[0]['periodo']} (¿monotributo / exento?)"
            _estado(cuit, estado="sin DDJJ", error=f"la última DDJJ de IVA presentada es de {filas[0]['periodo']}: "
                                                   "no presenta IVA hace más de 2 años")
            page.close()
            return dict(estado)
        filas = [f for f in filas if f["periodo"] >= limite]
        for f in filas[:meses]:
            per = f["periodo"]
            if _ya_leida(cuit, f):
                estado[per] = "ya leída"
                continue
            if f.get("formulario") == "2002":
                estado[per] = "formulario 2002: no se lee (solo F.2051 IVA Simple)"
                continue
            try:
                f = next((x for x in _filas(page) if x["periodo"] == per), f)     # la lista se regenera
                if not f.get("boton"):
                    raise arca.ErrorRobot(f"DDJJ IVA {per}: la fila no tiene botón 'Descargar formulario' ni 'Ver' "
                                          f"(botones: {f.get('botones')})")
                d, tp = _abrir_y_leer(ctx, page, f)
                c = re.sub(r"\D", "", d.get("cuit", ""))
                if c and c != re.sub(r"\D", "", cuit):
                    raise arca.CuitEquivocado(f"DDJJ IVA {per}: el comprobante es de {d.get('cuit')} y no de {arca.cuit_fmt(cuit)}")
                if not c:
                    _controlar_cuit(tp, cuit, "DDJJ IVA")
                if d.get("periodo") and d["periodo"] != per:
                    raise arca.ErrorRobot(f"DDJJ IVA {per}: la pantalla es de {d['periodo']}")
                if not completo(d):
                    raise arca.ErrorRobot(f"DDJJ IVA {per}: se abrió la declaración pero no se reconocieron los renglones")
                import datetime as _dt
                d.update({"periodo": per, "formulario": f.get("formulario") or "2051", "fecha": _dt.date.today().isoformat(),
                          "fecha_presentacion": f.get("fecha") or d.get("fecha_presentacion", ""), "via": f.get("via")})
                _guardar(cuit, d)
                estado[per] = f"OK (saldo técnico {d.get('saldo_tecnico', 0):,.2f}, libre disp. {d.get('sld', 0):,.2f})"
                _volver(ctx, page, tp, base, cuit)
            except (arca.SesionPerdida, arca.ClaveInvalida):
                raise
            except Exception as e:
                msg = f"{type(e).__name__}: {str(e).splitlines()[0][:200]}"
                estado[per] = "ERROR " + msg
                errores.append(msg)
                try:
                    arca.capturar(ctx, os.path.join(DATOS, cuit, "capturas"), f"iva_ddjj_{per}")
                    _estado(cuit, estado="error", error=msg, periodo=per, url=page.url, texto=_texto(page)[:3000],
                            botones=f.get("botones"), ui=ui(page))
                    _volver(ctx, page, None, base, cuit)
                except Exception:
                    break
        if not errores and filas:
            _estado(cuit, estado="ok", leidas=[p for p, v in estado.items() if str(v).startswith(("OK", "ya"))])
        page.close()
        if errores and not any(str(v).startswith("OK") or v == "ya leída" for v in estado.values()):
            raise arca.ErrorRobot(errores[0])
        return dict(estado)
    return fn


def pendientes(cuits: list[str], hoy=None) -> list[str]:
    """Inscriptos a los que les falta alguna de las dos DDJJ que usa la Proyección de IVA (mes anterior y el anterior a
    ese; p. ej. en diciembre, noviembre y octubre). 03/12/2026: con es_inscripto, no con la 'categoría'."""
    return [c for c in cuits if falta_leer(c, hoy)]


def correr(cuit, periodo, usuario, clave, metodo="Directo", visible=False, **_):
    estado: dict = {}
    try:
        r = arca.ejecutar(usuario, clave, [("iva_ddjj", paso(cuit, estado))], os.path.join(DATOS, cuit, "capturas"), visible)
    except Exception as e:
        # 03/12/2026: si falla el ingreso a ARCA (clave, sesión cortada, página) también queda anotado por qué; antes
        # esos clientes figuraban como "el robot todavía no intentó"
        _estado(cuit, estado="error", error=f"ingreso a ARCA: {type(e).__name__}: {str(e).splitlines()[0][:200] if str(e) else ''}")
        raise
    errores = (r or {}).get("_errores") if isinstance(r, dict) else {}
    if errores:
        _estado(cuit, estado="error", error=str(list(errores.values())[0])[:300])
    return {"cuit": cuit, "iva_ddjj": estado, "archivos": {"iva_ddjj": {"alertas": []}}, "errores": errores or {}}


def leer_todos(trabajadores: int = 4, por: str = "") -> str:
    """Lee ya las DDJJ que faltan de todos los inscriptos (pedido de la web o automático). Dos pasadas: la segunda
    reintenta los que fallaron. Deja un resumen para la web (DATOS/_iva_ddjj_lectura.json) y lo devuelve."""
    import datetime as _dt
    from .correr import clientes_arca, main as _main
    inicio = _dt.datetime.now().isoformat(timespec="seconds")
    antes = pendientes(clientes_arca())
    for _ in range(2):
        if not pendientes(clientes_arca()):
            break
        _main(["iva_ddjj", "--todos", "--trabajadores", str(trabajadores)])
    quedan = pendientes(clientes_arca())
    motivos: dict = {}
    for c in quedan:
        try:
            with open(os.path.join(DATOS, c, "iva_ddjj", "_estado.json"), encoding="utf-8") as fh:
                e = json.load(fh)
            m = re.sub(r"\d{2}-?\d{8}-?\d|\d{4}-\d{2}|\d{2}/\d{4}", "…", str(e.get("error") or e.get("estado") or "sin dato"))[:120]
        except (OSError, ValueError):
            m = "no se llegó a entrar (sin clave de ARCA utilizable o no corrió)"
        motivos[m] = motivos.get(m, 0) + 1
    res = {"inicio": inicio, "fin": _dt.datetime.now().isoformat(timespec="seconds"), "por": por,
           "pendientes_antes": len(antes), "leidas": len(antes) - len(quedan), "sin_leer": len(quedan),
           "motivos": dict(sorted(motivos.items(), key=lambda x: -x[1]))}
    try:
        with open(os.path.join(DATOS, "_iva_ddjj_lectura.json"), "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
    except OSError:
        pass
    bloq = [c for c in antes if c not in quedan and bloqueado_hoy(c)]
    res["leidas"] -= len(bloq)
    res["sin_representacion_o_clave"] = bloq
    try:
        with open(os.path.join(DATOS, "_iva_ddjj_lectura.json"), "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
    except OSError:
        pass
    txt = f"DDJJ de IVA: se leyeron {res['leidas']} de {res['pendientes_antes']} clientes que faltaban"
    if bloq:
        txt += (f"; {len(bloq)} sin representación o con clave inválida, no se reintentan hoy (pedir delegación o clave: "
                + ", ".join(f"{c[:2]}-{c[2:10]}-{c[10:]}" for c in bloq) + ")")
    if quedan:
        txt += f"; sin leer {len(quedan)} (" + "; ".join(f"{n}: {m}" for m, n in list(res["motivos"].items())[:4]) + ")"
    return ("OK " if not quedan else "") + txt


def toca_automatica(hoy=None) -> bool:
    """03/12/2026 (Gaby): que no dependa de un botón. Entre las 6 y las 17, si hay inscriptos sin las DDJJ y la última
    lectura terminó hace más de 3 horas, se lee sola (como mucho 3 veces por día)."""
    import datetime as _dt
    ahora = hoy or _dt.datetime.now()
    if not 6 <= ahora.hour < 17:
        return False
    try:
        with open(os.path.join(DATOS, "_iva_ddjj_lectura.json"), encoding="utf-8") as fh:
            ult = json.load(fh)
        fin = _dt.datetime.fromisoformat(ult.get("fin") or ult.get("inicio"))
        if (ahora - fin).total_seconds() < 1.5 * 3600:
            return False
    except (OSError, ValueError, TypeError):
        pass
    ruta = os.path.join(DATOS, "_iva_ddjj_automaticas.json")
    try:
        with open(ruta, encoding="utf-8") as fh:
            hechas = json.load(fh)
    except (OSError, ValueError):
        hechas = {}
    if hechas.get(ahora.date().isoformat(), 0) >= 6:
        return False
    from .correr import clientes_arca
    if not pendientes(clientes_arca(), ahora.date()):
        return False
    hechas = {ahora.date().isoformat(): hechas.get(ahora.date().isoformat(), 0) + 1}
    try:
        with open(ruta, "w", encoding="utf-8") as fh:
            json.dump(hechas, fh)
    except OSError:
        pass
    return True
