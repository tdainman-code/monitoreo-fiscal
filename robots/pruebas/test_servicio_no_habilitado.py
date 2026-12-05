"""30/11/2026: un servicio que ya se abrió en la sesión y después 'no aparece' es falla de la página, no de delegación."""
import sys; sys.path.insert(0,'.')
from playwright.sync_api import sync_playwright
import robots._pruebas_rapidas  # noqa: E402,F401  (esperas cortas: 05/12/2026)
from robots import arca
ok=True
with sync_playwright() as p:
    b=p.chromium.launch(); ctx=b.new_context(); pg=ctx.new_page()
    html="<html><body><a role=button title='otro'><h3>OTRO</h3></a></body></html>"
    ctx.route("**/*", lambda r: r.fulfill(body=html, content_type="text/html"))
    arca.verificar_sesion=lambda *a,**k: None
    arca.pausa=lambda *a,**k: None
    pg.goto(arca.URL_MIS_SERVICIOS)
    try: arca.abrir_servicio(ctx,pg,"cuentas_tributarias"); ok=False
    except arca.RequiereIntervencion: print("✔ sin botón y nunca abierto: no habilitado")
    ctx._robot_servicios_ok={"cuentas_tributarias"}
    try: arca.abrir_servicio(ctx,pg,"cuentas_tributarias"); ok=False
    except arca.RequiereIntervencion: ok=False; print("✘ ya abierto -> no debería decir no habilitado")
    except arca.ErrorRobot as e: print("✔ ya abierto en la sesión: falla de la página ->", e)
print("OK" if ok else "FALLA"); sys.exit(0 if ok else 1)
