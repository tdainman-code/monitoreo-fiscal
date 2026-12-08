"""Prueba de la pantalla de observados de Nuestra Parte contra una simulación local (sin internet).

07/12/2026 (Gaby, Hernán Rodríguez): ARCA mostraba "Comprobantes observados: tenés 9 al 11/11/2026" y el robot
guardaba 0. Casos:
  1) la tabla aparece vacía ("no se encontraron") y los datos llegan 3 s después  -> ok
  2) recargar la página pierde al representado (muestra los datos del estudio, sin observados); hay que navegar
     sin recargar                                                                    -> ok
  3) la ruta directa no muestra nada; se llega por inicio -> mensajes importantes   -> ok
  4) de verdad sin observados                                                       -> "sin observados" + captura
Datos inventados.
"""
import glob
import os
import sys
import tempfile

os.environ["ROBOTS_DATOS"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import robots._pruebas_rapidas  # noqa: E402,F401
from playwright.sync_api import sync_playwright  # noqa: E402

from robots import robot_observados as ro  # noqa: E402

CUIT = "20900022248"
FMT = "20-90002224-8"
BASE = "https://cgpf-webv2-fe.arca.gob.ar/"

APP = """<html><body><div id="enc"></div><div id="app"></div><script>
const CFG = %s;
let rep = sessionStorage.getItem('rep') || (CFG.pierde_al_recargar ? '' : '%s');
if (CFG.pierde_al_recargar && !sessionStorage.getItem('cargo')) { sessionStorage.setItem('cargo', '1'); rep = '%s'; }
else if (CFG.pierde_al_recargar) { rep = 'ESTUDIO'; }
function pinta() {
  document.getElementById('enc').innerText = rep === 'ESTUDIO' ? 'ESTUDIO DE PRUEBA [20-90000000-1]'
      : 'REPRESENTANDO A: CLIENTE DE PRUEBA [%s]';
  const h = location.hash, a = document.getElementById('app');
  const hay = rep !== 'ESTUDIO' && CFG.n > 0;
  if (h === '#/comprobantes_observados' && !(CFG.solo_menu && !window.porMenu)) {
    a.innerHTML = '<h2>Comprobantes electrónicos observados</h2><table><thead><tr><th>Cuit del emisor</th></tr></thead>'
      + '<tbody><tr><td>No se encontraron comprobantes</td></tr></tbody></table>';
    setTimeout(() => {
      if (location.hash !== '#/comprobantes_observados') return;
      if (!hay) { a.innerHTML = '<h2>Comprobantes electrónicos observados</h2><p>Comprobantes observados: tenés 0 al 11/11/2026.</p>'; return; }
      a.innerHTML = '<h2>Comprobantes electrónicos observados</h2><p>Comprobantes observados: tenés ' + CFG.n + ' al 11/11/2026.</p>'
        + (CFG.grilla
           ? '<div role="grid"><div role="row"><div role="columnheader">Cuit del emisor</div><div role="columnheader">a</div>'
             + '<div role="columnheader">b</div><div role="columnheader">c</div></div><div role="row"><div role="cell">30900066674</div>'
             + '<div role="cell">SHOGANAI</div><div role="cell">Factura A</div><div role="cell">0001</div></div></div>'
           : '<table><thead><tr><th>Cuit del emisor</th><th>a</th><th>b</th><th>c</th></tr></thead><tbody>'
             + '<tr><td>30-90006667-4</td><td>1</td><td>2</td><td>3</td></tr></tbody></table>');
    }, 3000);
  } else if (h === '#/comprobantes_observados') {
    a.innerHTML = '<p>Cargando...</p>';
  } else if (h === '#/mensajes-cumplimiento') {
    a.innerHTML = '<h2>Mensajes de cumplimiento</h2><div><h4>Registrás deuda</h4></div>'
      + '<div><h4>Regímenes de información. Te ayudamos a estar al día</h4><button onclick="location.hash=\\'#/regimenes\\'">Ver Detalle</button></div>'
      + (hay ? '<div><h4>Comprobantes electrónicos observados</h4><p>Tenés ' + CFG.n + ' al 11/11/2026.</p>'
      + '<button onclick="window.porMenu=1; location.hash=\\'#/comprobantes_observados\\'">Ver Detalle</button></div>' : '');
  } else if (h === '#/regimenes') {
    a.innerHTML = '<h2>Regímenes de información</h2>';
  } else {
    a.innerHTML = '<div><p>Tenés 3 mensajes importantes</p><button onclick="location.hash=\\'#/mensajes-cumplimiento\\'">Ver Detalle</button></div>'
      + '<div><h3>Tu información</h3></div>';
  }
}
window.addEventListener('hashchange', pinta); pinta();
</script></body></html>"""

ok = True


def chk(c, m):
    global ok
    print(("✔ " if c else "✘ ") + m)
    ok = ok and bool(c)


def caso(nombre, cfg, esperado):
    import json
    html = APP % (json.dumps(cfg), "CLIENTE", "CLIENTE", FMT)
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.route("https://cgpf-webv2-fe.arca.gob.ar/**", lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8", body=html))
        pg.goto(BASE + "#/")
        pg.wait_for_timeout(300)
        try:
            r = ro._pantalla(pg, BASE, CUIT)
        except Exception as e:
            r = f"{type(e).__name__}: {e}"
        b.close()
    chk(r.startswith(esperado), f"{nombre}: {r[:120]}")


caso("datos que llegan tarde", {"n": 9}, "ok")
caso("recargar pierde al representado (se navega sin recargar)", {"n": 9, "pierde_al_recargar": True}, "ok")
caso("solo se llega por el menú", {"n": 9, "solo_menu": True}, "ok")
caso("la tabla es una grilla de divs (role=row), como la real (08/12/2026)", {"n": 9, "grilla": True}, "ok")
caso("grilla, solo por el menú", {"n": 9, "grilla": True, "solo_menu": True}, "ok")
caso("de verdad sin observados", {"n": 0}, "sin observados")
chk(glob.glob(os.path.join(os.environ["ROBOTS_DATOS"], CUIT, "capturas", "observados_sin_*.txt")),
    "sin observados: queda la captura y el texto de la pantalla")


# ---------- 08/12/2026: encabezado repetido y celdas con aria-colindex (grilla real de Nuestra Parte)
from playwright.sync_api import sync_playwright as _sp  # noqa: E402
H = ('<div role="grid"><div role="rowgroup"><div role="row">'
     + "".join(f'<div role="columnheader" aria-colindex="{i}">{n}</div>' for i, n in enumerate(
         ["Cuit del emisor", "Denominación del emisor", "Tipo de comprobante", "Punto de venta", "Nro. de comprobante",
          "Fecha de emisión", "Importe total comprobante", "Importe IVA"], 1))
     + "".join(f'<div role="columnheader" aria-colindex="{i}">{n}</div>' for i, n in enumerate(
         ["Cuit del emisor", "Denominación del emisor"], 1))
     + '</div></div><div role="rowgroup"><div role="row">'
     + "".join(f'<div role="cell" aria-colindex="{i}">{v}</div>' for i, v in enumerate(
         ["30719014867", "SHOGANAI S.R.L.", "Factura A", "0001", "00000057", "28/04/2026", "1.210,00", "210,00"], 1))
     + '</div></div></div>')
with _sp() as p:
    b = p.chromium.launch(); pg = b.new_page(); pg.set_content(H)
    d = pg.evaluate(ro.JS_TABLA); b.close()
chk(d["cab"][0] == "Cuit del emisor" and len(d["cab"]) == 8 and d["filas"] == [["30719014867", "SHOGANAI S.R.L.", "Factura A",
    "0001", "00000057", "28/04/2026", "1.210,00", "210,00"]], f"grilla con encabezado repetido: columnas sin duplicar ({d['cab'][:3]})")
from robots import lector_observados as lo  # noqa: E402
import openpyxl  # noqa: E402
_wb = openpyxl.Workbook(); _ws = _wb.active; _ws.title = "Data"; _ws.append(d["cab"][:7]); _ws.append(d["filas"][0][:7])
_r = os.path.join(os.environ["ROBOTS_DATOS"], "sin_iva.xlsx"); _wb.save(_r)
chk(lo.leer(_r)[0]["numero"] == 57, "sin la columna del IVA igual se lee el comprobante")

# ---------- 08/12/2026: por contenido (columnas repetidas y parte fija aparte, como la de Hernán Rodríguez)
_c = ro._filas_por_contenido([["20-30719014-8".replace("20-30719014-8", "30719014867"), "SHOGANAI S.R.L.", "30719014867", "SHOGANAI S.R.L.",
                               "Factura A", "Factura A", "0001", "0001", "00000057", "00000057", "28/04/2026", "28/04/2026",
                               "$ 13.942.830,00", "$ 13.942.830,00", "$ 2.419.830,00"]])
chk(_c == [["Factura A", "0001", "00000057", "28/04/2026", "$ 13.942.830,00", "$ 2.419.830,00", "30719014867", "SHOGANAI S.R.L."]],
    f"por contenido: columnas repetidas ({_c})")
_c = ro._filas_por_contenido([["30719014867", "SHOGANAI S.R.L."], ["30719192209", "GLOBAL ALIMENTARIA S. A. S."],
                              ["Factura A", "0001", "00000057", "28/04/2026", "$ 13.942.830,00", "$ 2.419.830,00"],
                              ["Factura A", "0001", "00000032", "31/05/2026", "$ 8.126.118,00", "$ 1.410.318,00"]])
chk(len(_c) == 2 and _c[1][2] == "00000032" and _c[1][6] == "30719192209" and _c[0][5] == "$ 2.419.830,00",
    "por contenido: parte fija (CUIT y nombre) en otra fila -> se aparean")
print("fin", "OK" if ok else "CON FALLAS")
sys.exit(0 if ok else 1)
