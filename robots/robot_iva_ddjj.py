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

JS_FILAS = r"""() => {
  const out = [];
  const tit = b => ((b.getAttribute('title') || '') + ' ' + (b.getAttribute('aria-label') || '') + ' ' + (b.innerText || '')).trim();
  const reP = /(?<![\d\/])(\d{2})\/(\d{4})(?![\d\/])/;
  [...document.querySelectorAll('button, a')].filter(b => /descargar formulario/i.test(tit(b))).forEach((b, i) => {
    let e = b.parentElement;
    while (e && !reP.test(e.innerText || '')) e = e.parentElement;
    if (!e) return;
    b.setAttribute('data-robot-form', String(i));
    const t = (e.innerText || '').replace(/\s+/g, ' ');
    const m = t.match(reP), f = t.match(/(\d{2}\/\d{2}\/\d{4})/), fo = t.match(/\b(2051|2002)\b/);
    out.push({boton: String(i), periodo: m ? m[2] + '-' + m[1] : null, fecha: f ? f[1] : null,
              formulario: fo ? fo[1] : '', secuencia: (t.match(/DJ\s+[^\d\/]*?(Original|\d+\s*°?\s*rectificativa)/i) || ['', ''])[1],
              texto: t.slice(0, 160)});
  });
  return out;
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
    texto = texto[m.start():] if m else texto           # el encabezado tiene el CUIT del usuario que ingresó
    lineas = [x.strip() for x in texto.splitlines() if x.strip()]
    out: dict = {}
    out["periodo"] = f"{m[2]}-{m[1]}" if m else ""
    m = re.search(r"Fecha de Presentaci[oó]n\s*(\d{2}/\d{2}/\d{4})", texto)
    out["fecha_presentacion"] = m[1] if m else ""
    m = re.search(r"Secuencia\s*\n?\s*([^\n]+)", texto)
    out["secuencia"] = m[1].strip() if m else ""
    m = re.search(r"CUIT\s*\n?\s*(\d{2}-\d{8}-\d)", texto)
    out["cuit"] = m[1] if m else ""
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


def _guardar(cuit: str, d: dict) -> None:
    carpeta = os.path.join(DATOS, cuit, "iva_ddjj")
    os.makedirs(carpeta, exist_ok=True)
    with open(os.path.join(carpeta, f"{d['periodo']}.json"), "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=1)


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


def falta_leer(cuit: str, hoy=None) -> bool:
    """¿Hay que entrar? Solo inscriptos, y solo si todavía no está leída la DDJJ del mes anterior (la que arrastra el
    saldo al mes en curso). Una vez leída, no se vuelve a entrar en la diaria."""
    import datetime as _dt
    hoy = hoy or _dt.date.today()
    if prioridad(cuit) == 3:
        return False
    ant = (hoy.replace(day=1) - _dt.timedelta(days=1)).strftime("%Y-%m")
    return not os.path.exists(os.path.join(DATOS, cuit, "iva_ddjj", f"{ant}.json"))


def _ir_a_lista(page, base: str) -> None:
    page.goto(base + "#/declaraciones.anteriores", wait_until="domcontentloaded")
    limite = time.time() + 60
    while time.time() < limite:
        if page.locator("[title='Descargar formulario'], [aria-label='Descargar formulario']").count():
            return
        if time.time() > limite - 40 and arca._hay_texto(page, r"Declaraci[oó]n Jurada de IVA") \
                and arca._hay_texto(page, r"no (hay|se encontraron|existen|registra)"):
            return
        page.wait_for_timeout(1000)
    raise arca.ErrorRobot("Portal IVA: no apareció la lista de declaraciones juradas de IVA presentadas")


def paso(cuit: str, estado: dict, meses: int = 2):
    """Lee las últimas `meses` DDJJ de IVA presentadas que todavía no estén leídas."""
    def fn(ctx, portal):
        try:
            page = arca.abrir_servicio(ctx, portal, "portal_iva")
        except arca.RequiereIntervencion:
            estado["_servicio"] = "sin servicio (sin Portal IVA: monotributo o exento)"
            return dict(estado)
        page.wait_for_load_state("domcontentloaded")
        base = page.url.split("#")[0]
        elegir_representado(page, cuit)
        _controlar_cuit(page, cuit, "Portal IVA")
        _ir_a_lista(page, base)
        filas, vistos = [], set()
        for f in page.evaluate(JS_FILAS):              # la primera de cada período es la última presentación
            if f.get("periodo") and f["periodo"] not in vistos:
                vistos.add(f["periodo"])
                filas.append(f)
        filas.sort(key=lambda f: f["periodo"], reverse=True)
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
        for f in filas[:meses]:
            per = f["periodo"]
            if _ya_leida(cuit, f):
                estado[per] = "ya leída"
                continue
            if f.get("formulario") and f["formulario"] != "2051":
                estado[per] = f"formulario {f['formulario']}: no se lee (solo F.2051 IVA Simple)"
                continue
            b = page.locator(f"[data-robot-form='{f['boton']}']").first
            etiqueta = " ".join(filter(None, [b.get_attribute("title") or "", b.get_attribute("aria-label") or ""]))
            if PROHIBIDO.search(etiqueta) and not re.search(r"descargar formulario", etiqueta, re.I):
                raise arca.ErrorRobot(f"DDJJ IVA: el botón '{etiqueta}' no es 'Descargar formulario'")
            b.click()
            limite = time.time() + 60
            while time.time() < limite and not arca._hay_texto(page, r"Comprobante Declaraci[oó]n Jurada\s*\|"):
                page.wait_for_timeout(1000)
            page.wait_for_timeout(1500)
            d = leer_comprobante(_texto(page))
            if re.sub(r"\D", "", d.get("cuit", "")) != re.sub(r"\D", "", cuit):
                raise arca.CuitEquivocado(f"DDJJ IVA {per}: el comprobante es de {d.get('cuit') or '¿?'} y no de {arca.cuit_fmt(cuit)}")
            if d.get("periodo") != per or "saldo_tecnico" not in d:
                raise arca.ErrorRobot(f"DDJJ IVA {per}: no se pudo leer el comprobante (salió {d.get('periodo') or 'otra pantalla'})")
            import datetime as _dt
            d.update({"formulario": "2051", "fecha": _dt.date.today().isoformat(), "fecha_presentacion": f.get("fecha") or d["fecha_presentacion"]})
            _guardar(cuit, d)
            estado[per] = f"OK (saldo técnico {d.get('saldo_tecnico', 0):,.2f}, libre disp. {d.get('sld', 0):,.2f})"
            _ir_a_lista(page, base)
            elegir_representado(page, cuit)
            _controlar_cuit(page, cuit, "Portal IVA")
            _ir_a_lista(page, base)
        page.close()
        return dict(estado)
    return fn


def pendientes(cuits: list[str], hoy=None) -> list[str]:
    """Inscriptos a los que les falta leer la DDJJ del mes ANTERIOR al anterior (la que arma el saldo del mes anterior
    en la Proyección de IVA; p. ej. en diciembre, la de octubre para proyectar noviembre). Gaby 02/12/2026."""
    import datetime as _dt
    hoy = hoy or _dt.date.today()
    ant = hoy.replace(day=1) - _dt.timedelta(days=1)
    ant2 = (ant.replace(day=1) - _dt.timedelta(days=1)).strftime("%Y-%m")
    return [c for c in cuits if prioridad(c) != 3 and not os.path.exists(os.path.join(DATOS, c, "iva_ddjj", f"{ant2}.json"))]


def correr(cuit, periodo, usuario, clave, metodo="Directo", visible=False, **_):
    estado: dict = {}
    r = arca.ejecutar(usuario, clave, [("iva_ddjj", paso(cuit, estado))], os.path.join(DATOS, cuit, "capturas"), visible)
    return {"cuit": cuit, "iva_ddjj": estado, "archivos": {"iva_ddjj": {"alertas": []}},
            "errores": (r or {}).get("_errores") if isinstance(r, dict) else {}}
