"""COMARB · SIFERE Web Consultas · SIRCREB / SIRCUPA: recaudaciones bancarias de IIBB (Biblioteca de archivos).

Recorrido mostrado por Gabriel el 30/11/2026 (20-34772976-1 representando a ACCESORIOS BUENOS AIRES COMPANY SRL,
30-71566712-2):
  Portal ARCA -> "Convenio Multilateral - SIFERE WEB - Consultas" (app1.comarb.gob.ar/siferewebconsultas/mainMenu.do)
  -> menú DEDUCCIONES -> "SIRCREB / SIRCUPA - Inclusiones y Retenciones" (srbPadron.do?method=buscarIn)
  -> Desde mes/año - Hasta mes/año -> Buscar (srbPadron.do?method=buscar&mesDesdeStr=11&anioDesdeStr=2023&...)
     tabla "Inclusiones en Padrón Sircreb / Sircupa": [$] | Sircreb ✔/✘ | Sircupa ✔/✘ | Mes/Año | Tipo Contribuyente |
     Alícuota | Act de referencia | Art Régimen | Filtrado
  -> el $ de cada mes abre srbPadron.do?method=detalleMensual&anio=2026&mes=9 (¡el mes va de 0 a 11!: 9 = 10/2026)
     "Retenciones y Coeficientes SIRCREB/SIRCUPA": Mes/Año 10/2026 · Anticipo 08/2026 · F Presentación · Alícuota ·
     Art Régimen · Act de referencia
     "Retenciones sufridas - mes 10/2026 - Distribución por CBU / CVU": Agente | Razón Social | CBU / CVU | Importe
     "Retenciones sufridas - mes 10/2026 - Distribución y coeficientes por Jurisdicción": Jurisdicción | Coef Original |
       Alícuota | Ponderación | Distribución | Importe
     enlace "Exportar archivo con Retenciones para su uso en SIFERE WEB (ítem Recaudaciones Bancarias)" -> TXT
  (el ícono de cada agente abre un popup con el detalle por tramo: popupSrbPadron.do?method=detalleMensualTramo)
COMARB avisa que la información puede tener hasta 7 días de retraso; los agentes presentan hasta el día 5 del mes
siguiente. Solo consulta. Va a la Biblioteca del mes (fuente "sircreb") con el TXT para importar en SIFERE.
"""
from __future__ import annotations

import re
from datetime import date
from urllib.parse import urljoin

from . import arca, biblioteca_archivos as bib
from .lector_situacion import importe

FUENTE = "sircreb"

JS_TABLAS = r"""() => [...document.querySelectorAll('table')].map(t => ({
  filas: [...t.querySelectorAll('tr')].map(r => [...r.cells].map(c => {
    const img = c.querySelector('img'); let x = c.innerText.replace(/\s+/g, ' ').trim();
    if (!x && img) x = (img.getAttribute('alt') || img.getAttribute('title') || img.getAttribute('src') || '').trim();
    return x; })),
  enlaces: [...t.querySelectorAll('tr')].map(r => { const a = r.querySelector('a[href*="detalleMensual"]');
    return a ? a.getAttribute('href') : ''; })}))"""


def _si(v: str) -> bool:
    """Las celdas Sircreb / Sircupa traen un tilde verde o una cruz roja (texto o imagen)."""
    v = (v or "").lower()
    if re.search(r"✘|✗|cross|cruz|\bno\b|false|rojo|red|error|_x\b|x\.(gif|png)", v):
        return False
    return bool(re.search(r"✔|✓|\bok\b|tick|check|tilde|verde|green|\bs[ií]\b|true|yes", v))


def leer_inclusiones(tablas: list[dict]) -> list[dict]:
    """Tabla de inclusiones: [{periodo 'AAAA-MM', sircreb, sircupa, tipo, alicuota, actividad, regimen, href}]."""
    out = []
    for t in tablas:
        filas, enl = t.get("filas") or [], t.get("enlaces") or []
        cab = next((i for i, f in enumerate(filas) if any(re.fullmatch(r"\s*Mes\s*/\s*A[ñn]o\s*[▲▼↑↓]?\s*", c or "", re.I)
                                                          for c in f)), None)
        if cab is None:
            continue
        h = [c.lower() for c in filas[cab]]
        ix = lambda pat: next((i for i, c in enumerate(h) if re.search(pat, c)), None)
        i_mes, i_cr, i_cu, i_al = ix(r"mes/a"), ix(r"^sircreb"), ix(r"^sircupa"), ix(r"al[ií]cuota")
        i_ti, i_ac, i_re = ix(r"tipo"), ix(r"act"), ix(r"art")
        for n, f in enumerate(filas[cab + 1:], cab + 1):
            m = re.search(r"(\d{2})/(\d{4})", f[i_mes] if i_mes is not None and i_mes < len(f) else "")
            if not m:
                continue
            g = lambda i: f[i] if i is not None and i < len(f) else ""
            out.append({"periodo": f"{m[2]}-{m[1]}", "sircreb": _si(g(i_cr)), "sircupa": _si(g(i_cu)),
                        "tipo": g(i_ti), "alicuota": importe(g(i_al)), "actividad": g(i_ac), "regimen": g(i_re),
                        "href": enl[n] if n < len(enl) else ""})
    return out


def inclusiones_de_texto(texto: str) -> list[dict]:
    """17/12/2026 (Gaby: el robot dijo «no incluido» en todos los meses y COMARB mostraba la tabla llena): si la tabla
    no se pudo leer como tabla, se lee del texto de la pantalla: «11/2026  Convenio Multilateral  0,20  463140  2»."""
    out, vistos = [], set()
    for m in re.finditer(r"(\d{2})/(\d{4})\s+(Convenio Multilateral|Contribuyente Local|Local[^\d\n]*)\s+([\d.,]+)"
                         r"(?:\s+(\d{4,6}))?(?:\s+(\d+))?", texto or ""):
        per = f"{m[2]}-{m[1]}"
        if per in vistos:
            continue
        vistos.add(per)
        out.append({"periodo": per, "sircreb": True, "sircupa": True, "tipo": m[3].strip(), "alicuota": importe(m[4]),
                    "actividad": m[5] or "", "regimen": m[6] or "", "href": ""})
    return out


def leer_detalle(texto: str, tablas: list[dict]) -> dict:
    """Detalle mensual: encabezado, agentes (por CBU/CVU) y distribución por jurisdicción."""
    g = lambda pat: (re.search(pat, texto, re.I) or [None, ""])[1].strip()
    r = {"mes": g(r"Mes/A[ñn]o\s*:?\s*(\d{2}/\d{4})"), "anticipo": g(r"Anticipo\s*:?\s*(\d{2}/\d{4})"),
         "presentacion": g(r"F\.?\s*Presentaci[oó]n\s*:?\s*(\d{2}/\d{2}/\d{4})"),
         "alicuota": importe(g(r"Al[ií]cuota\s*:?\s*([\d.,]+)")), "actividad": g(r"Act de referencia\s*:?\s*([^\n]+?)(?:\n|$)"),
         "agentes": [], "jurisdicciones": []}
    for t in tablas:
        filas = t.get("filas") or []
        if not filas:
            continue
        cab = [c.lower() for c in filas[0]]
        if any(c.startswith("agente") for c in cab) and any("cbu" in c for c in cab):
            i_ag, i_rs = next(i for i, c in enumerate(cab) if c.startswith("agente")), next((i for i, c in enumerate(cab) if "raz" in c), None)
            i_cbu, i_imp = next(i for i, c in enumerate(cab) if "cbu" in c), next((i for i, c in enumerate(cab) if "importe" in c), None)
            for f in filas[1:]:
                cu = re.sub(r"\D", "", f[i_ag] if i_ag < len(f) else "")
                if len(cu) != 11:
                    continue
                r["agentes"].append({"agente": cu, "razon_social": f[i_rs] if i_rs is not None and i_rs < len(f) else "",
                                     "cbu": re.sub(r"\D", "", f[i_cbu] if i_cbu < len(f) else ""),
                                     "importe": importe(f[i_imp]) if i_imp is not None and i_imp < len(f) else 0.0})
        elif any(c.startswith("jurisdicci") for c in cab) and any("distribuci" in c for c in cab):
            ix = {k: next((i for i, c in enumerate(cab) if c.startswith(k)), None)
                  for k in ("jurisdicci", "coef", "al", "ponder", "distrib", "importe")}
            for f in filas[1:]:
                m = re.match(r"\s*(9\d\d)\s*[-–]?\s*(.*)", f[ix["jurisdicci"]] if ix["jurisdicci"] is not None else "")
                if not m:
                    continue
                v = lambda k: f[ix[k]] if ix[k] is not None and ix[k] < len(f) else ""
                r["jurisdicciones"].append({"codigo": m[1], "nombre": m[2].strip(), "coeficiente": importe(v("coef")),
                                            "alicuota": importe(v("al")), "ponderacion": importe(v("ponder")),
                                            "distribucion": importe(v("distrib").replace("%", "")), "importe": importe(v("importe"))})
    r["total"] = round(sum(a["importe"] for a in r["agentes"]), 2)
    return r


def _base(page) -> str:
    m = re.match(r"(https?://[^/]+/siferewebconsultas/)", page.url)
    return m[1] if m else "https://app1.comarb.gob.ar/siferewebconsultas/"


JS_MENU_PADRON = r"""() => { const as = [...document.querySelectorAll('a')];
  const a = as.find(x => /srbPadron/i.test(x.getAttribute('href') || '')) ||
            as.find(x => /sircreb/i.test(x.innerText || '') && !/javascript:/i.test(x.getAttribute('href') || ''));
  return a ? a.getAttribute('href') : ''; }"""

JS_FORM_PADRON = r"""(v) => { const f = [...document.forms].find(f => f.querySelector('[name="mesDesdeStr"],[name="anioDesdeStr"]'));
  if (!f) return false;
  for (const [k, x] of Object.entries(v)) { const e = f.querySelector(`[name="${k}"]`); if (e) e.value = x; }
  const m = f.querySelector('[name="method"]'); if (m) m.value = 'buscar';
  f.submit(); return true; }"""

NO_COMPLETADO = re.compile(r"proceso no se ha completado", re.I)


def _abrir_padron(page, ir, a1, m1, a2, m2) -> None:
    """17/12/2026 (Gaby, Santorufo): ir directo a srbPadron.do?method=buscar sin pasar por el menú devuelve «El proceso
    no se ha completado… null». Se entra como una persona: menú PADRON WEB → Sircreb, y recién ahí la búsqueda; si
    COMARB igual se queja, se completa y envía el formulario de la búsqueda."""
    url = urljoin(_base(page), f"srbPadron.do?method=buscar&mesDesdeStr={m1:02d}&anioDesdeStr={a1}"
                               f"&mesHastaStr={m2:02d}&anioHastaStr={a2}")
    try:
        href = page.evaluate(JS_MENU_PADRON)
    except Exception:
        href = ""
    ir(urljoin(_base(page), href) if href else urljoin(_base(page), "srbPadron.do?method=inicio"))
    if NO_COMPLETADO.search(page.inner_text("body")) or not re.search(r"\d{2}/\d{4}", page.inner_text("body")):
        try:
            enviado = page.evaluate(JS_FORM_PADRON, {"mesDesdeStr": f"{m1:02d}", "anioDesdeStr": str(a1),
                                                     "mesHastaStr": f"{m2:02d}", "anioHastaStr": str(a2)})
        except Exception:
            enviado = False
        if enviado:
            try:
                page.wait_for_load_state("domcontentloaded", timeout=60_000)
            except Exception:
                pass
        else:
            ir(url)
    else:
        ir(url)
    if NO_COMPLETADO.search(page.inner_text("body")):
        ir(url)                                        # un segundo intento ya con la sesión del padrón abierta
    if NO_COMPLETADO.search(page.inner_text("body")):
        raise arca.ErrorRobot("SIRCREB: COMARB respondió «El proceso no se ha completado» al pedir el padrón")


def leer(page, cuit: str, ir, hoy: date | None = None, pers: list | None = None) -> str:
    """ir(url): navega dentro de SIFERE Web Consultas (con el arreglo http -> https del robot de SIFERE).
    pers: [(año, mes)]; por defecto los 2 últimos meses cerrados (10/12/2026: la corrida de 3 años pasa 36)."""
    hoy = hoy or date.today()
    pers = pers or bib.periodos(hoy)
    (a1, m1), (a2, m2) = pers[0], pers[-1]
    pasos = []
    _abrir_padron(page, ir, a1, m1, a2, m2)
    try:                                               # 17/12/2026: la tabla puede llegar después de cargar la página
        page.wait_for_function("() => /\\d{2}\\/\\d{4}\\s+(Convenio|Contribuyente|Local)/i.test(document.body.innerText)"
                               " || /no se (encontraron|registran)|sin inclusiones|no existen/i.test(document.body.innerText)",
                               timeout=20_000)
    except Exception:
        pass
    texto = page.inner_text("body")
    if cuit not in re.sub(r"\D", "", texto[:3000]):
        raise arca.CuitEquivocado(f"SIRCREB: la pantalla no muestra el CUIT {arca.cuit_fmt(cuit)}")
    inc = {i["periodo"]: i for i in leer_inclusiones(page.evaluate(JS_TABLAS))}
    for i in inclusiones_de_texto(texto):              # 17/12/2026: lo que la tabla no dio, se completa con el texto
        inc.setdefault(i["periodo"], i)
    if not inc and not re.search(r"no se (encontraron|registran)|sin inclusiones|no existen", texto, re.I):
        try:                                           # que quede la pantalla para ver qué cambió
            bib.guardar_archivo(cuit, f"{a2}-{m2:02d}", FUENTE, "pantalla_inclusiones.html", page.content().encode("utf-8"))
        except Exception:
            pass
        raise arca.ErrorRobot("SIRCREB: no se pudo leer la tabla de inclusiones de COMARB (no se anota «no incluido»; "
                              "quedó la pantalla en la Biblioteca para revisarla)")
    pasos.append({"paso": "Inclusiones en el padrón SIRCREB / SIRCUPA", "ok": True, "detalle": f"{len(inc)} mes(es)"})
    res = []
    for a, m in pers:
        per = f"{a}-{m:02d}"
        i = inc.get(per)
        if not i:
            bib.guardar_version(cuit, per, FUENTE, [], hoy, {"estado": "sin_mov", "nota": "no figura en el padrón SIRCREB ese mes"})
            res.append(f"{per}: no incluido")
            continue
        href = i["href"] or f"srbPadron.do?method=detalleMensual&anio={a}&mes={m - 1}"
        ir(urljoin(_base(page), href))
        texto = page.inner_text("body")
        d = leer_detalle(texto, page.evaluate(JS_TABLAS))
        if d["mes"] and d["mes"] != f"{m:02d}/{a}":
            raise arca.ErrorRobot(f"SIRCREB: se pidió {m:02d}/{a} y mostró {d['mes']}")
        archivo = ""
        try:                                               # TXT para SIFERE WEB (ítem Recaudaciones Bancarias)
            exp = page.locator("a").filter(has_text=re.compile(r"Exportar archivo con Retenciones", re.I))
            if exp.count() and d["agentes"]:
                with page.expect_download(timeout=45_000) as dl:
                    exp.first.click()
                with open(dl.value.path(), "rb") as fh:
                    archivo = bib.guardar_archivo(cuit, per, FUENTE, dl.value.suggested_filename or f"sircreb_{cuit}_{per}.txt", fh.read())
        except Exception as e:
            pasos.append({"paso": f"TXT {per}", "ok": False, "detalle": str(e).splitlines()[0][:120] if str(e) else type(e).__name__})
        filas = [{**ag, "periodo": per} for ag in d["agentes"]]
        bib.guardar_version(cuit, per, FUENTE, filas, hoy, {"estado": "bajado" if filas else "sin_mov", "detalle": d,
                                                             "inclusion": {k: v for k, v in i.items() if k != "href"},
                                                             "archivo": archivo.rsplit("/", 1)[-1] if archivo else ""})
        res.append(f"{per}: {len(filas)} agente(s) $ {d['total']:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."))
        pasos.append({"paso": f"Detalle {per}", "ok": True, "detalle": res[-1]})
    bib.guardar_diagnostico(cuit, FUENTE, {"estado": "ok", "pasos": pasos, "meses": [f"{a}-{m:02d}" for a, m in pers]})
    return "OK (" + "; ".join(res) + ")"
