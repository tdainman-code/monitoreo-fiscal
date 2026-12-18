"""IVA a 90 días (F.1272), 18/12/2026: la fila del formulario se buscaba con \\b2027\\b sobre el texto de la fila, que
ARCA trae pegado sin espacios entre celdas: no la encontraba y cada cliente esperaba 45 s hasta dar error. Página
simulada con la tabla del F.1272 (CUIT inventado)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
os.environ.setdefault("ROBOTS_DATOS", tempfile.mkdtemp())
from playwright.sync_api import sync_playwright  # noqa: E402
from robots import arca, robot_pyme_iva as rp  # noqa: E402

fallas = 0


def ok(c, t):
    global fallas
    print(("✔ " if c else "✘ ") + t)
    fallas += 0 if c else 1


C = "30000000017"
HTML = f"""<html><body><table><tr><td><table>
<tr><th>ACCIONES</th><th>CUIT</th><th>EST.</th><th>FORMULARIO</th><th>PERÍODO FISCAL</th><th>ESTADO</th><th>FECHA</th><th>USUARIO</th></tr>
<tr ondblclick="ver()"><td></td><td>{C}</td><td>1</td><td>1272</td><td>2026</td><td>Presentado</td><td>10-05-2026</td><td>USR</td></tr>
<tr ondblclick="ver()"><td></td><td>{C}</td><td>1</td><td>1272</td><td>2027</td><td>Presentado</td><td>02-12-2026</td><td>USR</td></tr>
</table></td></tr></table>
<div id="form"></div>
<script>function ver(){{document.getElementById('form').innerText='¿Solicita el beneficio del Pago del I.V.A. en forma diferida? SI';}}</script>
</body></html>"""
with sync_playwright() as p:
    b = p.chromium.launch()
    pag = b.new_page()
    pag.set_content(HTML)
    filas = rp.filas_presentadas(pag.evaluate(rp.JS_FILAS), C)
    ok(filas[0]["periodo"] == "2027", "lee los formularios y toma el período más nuevo")
    viejo = pag.locator("tr").filter(has_text=C).filter(has_text=__import__("re").compile(r"\b2027\b"))
    ok(viejo.count() == 0, "(la búsqueda vieja con \\b no encontraba la fila: por eso el error)")
    n = pag.evaluate(rp.JS_MARCAR, [C, "2027"])
    fila = pag.locator('tr[data-robot="f1272"]')
    ok(n == 1 and fila.count() == 1, "marca la fila exacta (sin tomar la tabla de afuera)")
    fila.first.dblclick()
    ok(rp.leer_beneficio(pag.inner_text("body")) is True, "abre el formulario y lee «pago diferido: SÍ»")
    ok(pag.evaluate(rp.JS_MARCAR, [C, "2030"]) == 0, "período que no está: no marca nada (y no espera 45 s)")
    b.close()
print("fin", "OK" if not fallas else f"CON {fallas} FALLAS")
sys.exit(1 if fallas else 0)
