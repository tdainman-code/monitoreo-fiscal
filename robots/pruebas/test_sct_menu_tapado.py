"""Cuentas Tributarias nuevo (19/12/2026, Marenoni): ☰ → CONSULTAS → PAGOS. El ítem PAGOS está visible pero tapado por
una capa transparente: el clic normal esperaba 45 s y cortaba (pagos_sct 12 clientes, saldos_compensables 4)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
os.environ.setdefault("ROBOTS_DATOS", tempfile.mkdtemp())
from playwright.sync_api import sync_playwright  # noqa: E402
from robots import robot_sct_historico as h  # noqa: E402

fallas = 0


def ok(c, t):
    global fallas
    print(("✔ " if c else "✘ ") + t)
    fallas += 0 if c else 1


HTML = """<html><body>
<div id="menu"><div>FILTRAR <input></div><div>▾ CONSULTAS</div>
<a href="#" onclick="document.getElementById('form').innerText='Fecha Operación Desde';return false">PAGOS</a></div>
<div id="capa" style="position:fixed;inset:0;background:transparent;z-index:99"></div>
<div id="form"></div></body></html>"""
with sync_playwright() as p:
    b = p.chromium.launch()
    pag = b.new_page()
    pag.set_content(HTML)
    t0 = pag.evaluate("Date.now()")
    h._clic_texto(pag, r"^\s*PAGOS\s*$", espera_s=20)
    seg = (pag.evaluate("Date.now()") - t0) / 1000
    ok("Fecha Operación Desde" in pag.inner_text("#form"), "entra a «Consultar Pagos» aunque el ítem esté tapado")
    ok(seg < 15, f"sin esperar 45 s ({seg:.0f} s)")
    b.close()
print("fin", "OK" if not fallas else f"CON {fallas} FALLAS")
sys.exit(1 if fallas else 0)
