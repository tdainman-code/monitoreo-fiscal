"""Robot de DDJJ de IVA contra un Portal IVA simulado (03/12/2026, después de que quedaron 174 DDJJ sin leer).
Cubre las variantes que pueden aparecer en ARCA y que la primera versión no aguantaba:
  - el nombre del botón en title, en aria-label o solo en un texto oculto;
  - la dirección directa #/declaraciones.anteriores vacía (hay que entrar por las tarjetas);
  - la DDJJ que se abre en la misma pestaña o en una pestaña nueva;
  - una DDJJ con saldo a pagar (sin el renglón 'saldo técnico a favor del contribuyente');
  - el Portal IVA que al volver representa de nuevo al propio usuario (apoderado);
  - la lista del Libro IVA (F2083) no se confunde con la de DDJJ.
Datos inventados."""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
os.environ["ROBOTS_DATOS"] = tempfile.mkdtemp()
from playwright.sync_api import sync_playwright  # noqa: E402
import robots._pruebas_rapidas  # noqa: E402,F401  (esperas cortas: 05/12/2026)
from robots import arca, robot_iva_ddjj as r  # noqa: E402

arca.pausa = lambda *a, **k: None
arca.verificar_sesion = lambda *a, **k: None
arca.capturar = lambda *a, **k: []
BI = "https://siapweb.cloud.afip.gob.ar/iva/"
BF = "https://siapweb-f2051.afip.gob.ar/f2051/"
YO = ("20111111112", "USUARIO PRUEBA")
EMP = ("30999999997", "EMPRESA PRUEBA SRL")
OTRA = ("30888888885", "OTRA SA")
M = {"etiqueta": "title", "directa": True, "pestania_nueva": False, "resetea": False, "a_pagar": False}


def comprobante(per, cuit):
    a, m = per[:4], per[5:]
    pagar = M["a_pagar"] and per == "2026-10"
    renglones = ([("Total del débito fiscal del período", "2.000.000,00"), ("Total del crédito fiscal del período", "1.500.000,00"),
                  ("Saldo técnico a favor de ARCA", "500.000,00"), ("Saldo técnico a favor de ARCA", "500.000,00"),
                  ("Total de retenciones, percepciones y pagos a cuenta neto de restituciones", "100.000,00"),
                  ("Saldo de impuesto a favor de ARCA", "400.000,00")] if pagar else
                 [("Total del débito fiscal del período", "1.000.000,50"), ("Total del crédito fiscal del período", "1.500.000,00"),
                  ("Saldo técnico a favor del contribuyente del período anterior", "200.000,00"),
                  ("Saldo técnico a favor del contribuyente", "699.999,50"), ("Saldo técnico a favor de ARCA", "0,00"),
                  ("Saldo técnico a favor del contribuyente", "699.999,50"),
                  ("Saldo a favor de libre disponibilidad del período anterior neto de usos", "10.000,00"),
                  ("Saldo de libre disponibilidad a favor del contribuyente del período", f"15.000,{m}")])
    filas = "".join(f"<div><span>{x}</span></div><div><span>$ {v}</span></div>" for x, v in renglones)
    return (f"<html><body><div>{YO[1]} [CUIT {fm(YO[0])}]</div><div>REPRESENTANDO A: {EMP[1]} [CUIT {fm(cuit)}]</div>"
            f"<h2>Comprobante Declaración Jurada | {m}/{a}</h2><div>Original - Presentada</div><div>CUIT</div><div>{fm(cuit)}</div>"
            f"<div>Período</div><div>{a}{m}</div><div>Fecha de Presentación</div><div>19/11/2026</div>"
            f"<h3>Determinación del impuesto</h3>{filas}<button onclick=\"location.href='{BI}#/'\">VOLVER</button></body></html>")


def fm(c):
    return f"{c[:2]}-{c[2:10]}-{c[10]}"


def portal_iva(route):
    estilo = M["etiqueta"]
    route.fulfill(content_type="text/html; charset=utf-8", body=f"""<html><body><div id="cab"></div><div id="app"></div><script>
      const yo = {list(YO)}; const emp = {[list(EMP), list(OTRA)]};
      function fm(c) {{ return c.slice(0,2)+'-'+c.slice(2,10)+'-'+c.slice(10); }}
      function boton(n, accion) {{
        if ('{estilo}' === 'title') return `<button title="${{n}}" onclick="${{accion}}"><i></i></button>`;
        if ('{estilo}' === 'aria') return `<button aria-label="${{n}}" onclick="${{accion}}"><i></i></button>`;
        return `<a role="button" onclick="${{accion}}"><i></i><span class="sr-only">${{n}}</span></a>`;
      }}
      function fila(form, per, sec, fecha, cuit) {{
        const ab = {str(M['pestania_nueva']).lower()} ? `window.open('{BF}comp?per=${{per}}&c=${{cuit}}')`
                                                     : `location.href='{BF}comp?per=${{per}}&c=${{cuit}}'`;
        return `<div class="row"><div>Período Fiscal</div><div class="c"><span>${{form}}</span> <span>${{per.slice(5)}}/${{per.slice(0,4)}}</span>
          <span>${{sec}}</span> <span>${{fecha}}</span>` + boton('Descargar acuse de recibo', '') + boton('Ver declaración jurada', '')
          + (form === 'F2083' ? '' : boton('Descargar formulario', ab) + boton('Generar VEP', "document.title='VEP!'"))
          + `<button>RECTIFICAR</button></div></div>`;
      }}
      function pintar() {{
        const r = JSON.parse(sessionStorage.getItem('rep') || JSON.stringify(yo));
        document.getElementById('cab').innerText = yo[1]+' [CUIT '+fm(yo[0])+']\\nREPRESENTANDO A: '+r[1]+' [CUIT '+fm(r[0])+']';
        const h = location.hash, app = document.getElementById('app');
        if ({str(M.get('login', False)).lower()} && h !== '#/changeRelation' && sessionStorage.getItem('rep')) {{
          app.innerHTML = '<h1>Ingresar con Clave Fiscal</h1><label>CUIT/CUIL</label><input><button>Siguiente</button>'; return; }}
        if (h === '#/changeRelation') {{
          app.innerHTML = '<h1>Elegí una persona para ingresar</h1>' + emp.map(e =>
            `<div class="t" data-c="${{e[0]}}"><span>${{e[1]}}</span> <span>[CUIT ${{fm(e[0])}}]</span></div>`).join('');
          document.querySelectorAll('.t').forEach(t => t.onclick = () => {{
            sessionStorage.setItem('rep', JSON.stringify(emp.find(e => e[0] === t.dataset.c))); location.hash = '#/'; }});
        }} else if (h.startsWith('#/declaraciones.anteriores') && ({str(M['directa']).lower()} || sessionStorage.getItem('viaTarjeta'))) {{
          const c = r[0];
          app.innerHTML = c === yo[0] ? '<h1>Declaración Jurada de IVA</h1><p>No tenés declaraciones juradas presentadas</p>' :
            '<h1>Declaración Jurada de IVA</h1>' + fila('2051', '2026-10', 'DJ Original', '19/11/2026', c)
            + fila('2051', '2026-09', 'DJ 1° rectificativa', '28/10/2026', c) + fila('2051', '2026-09', 'DJ Original', '20/10/2026', c)
            + fila('2002', '2025-06', 'DJ Original', '21/07/2025', c);
        }} else if (h === '#/livas.anteriores') {{
          app.innerHTML = '<h1>Libro IVA</h1>' + fila('F2083', '2026-10', 'DJ Original', '19/11/2026', r[0]);
        }} else if (h === '#/anteriores') {{
          app.innerHTML = '<h1>Declaraciones juradas presentadas</h1><div class="card"><h3>Libro IVA</h3><a onclick="location.hash=\\'#/livas.anteriores\\'">CONSULTAR</a></div>'
            + '<div class="card"><h3>Declaración Jurada de IVA</h3><a onclick="sessionStorage.setItem(\\'viaTarjeta\\',1);location.hash=\\'#/declaraciones.anteriores\\'">CONSULTAR</a></div>';
        }} else {{
          app.innerHTML = '<h2>Portal IVA</h2><div class="card"><h3>Declaraciones juradas presentadas</h3><a onclick="location.hash=\\'#/anteriores\\'">CONSULTAR</a></div>';
        }}
      }}
      window.onhashchange = pintar; pintar();</script></body></html>""")


def f2051(route):
    from urllib.parse import parse_qs, urlparse
    q = parse_qs(urlparse(route.request.url).query)
    if M["resetea"]:
        route.fulfill(content_type="text/html; charset=utf-8", body=comprobante(q["per"][0], q["c"][0]).replace(
            "<h2>", "<script>sessionStorage.removeItem('rep')</script><h2>"))
    else:
        route.fulfill(content_type="text/html; charset=utf-8", body=comprobante(q["per"][0], q["c"][0]))


fallas = 0


def ok(c, t):
    global fallas
    print(("✔ " if c else "✘ ") + t)
    fallas += 0 if c else 1


def correr(pw, cuit=EMP[0]):
    b = pw.chromium.launch()
    ctx = b.new_context()
    ctx.route(BI + "**", portal_iva)
    ctx.route(BF + "**", f2051)
    portal = ctx.new_page()
    portal.set_content("<html><body>Mis servicios</body></html>")

    def abrir(ctx_, portal_, servicio):
        p = ctx_.new_page()
        p.goto(BI + "#/")
        return p
    arca.abrir_servicio = abrir
    est: dict = {}
    try:
        r.paso(cuit, est)(ctx, portal)
        return est, None
    except Exception as e:
        return est, e
    finally:
        b.close()


def leida(per):
    ruta = os.path.join(r.DATOS, EMP[0], "iva_ddjj", f"{per}.json")
    return json.load(open(ruta)) if os.path.exists(ruta) else None


def limpiar():
    import shutil
    shutil.rmtree(os.path.join(r.DATOS, EMP[0], "iva_ddjj"), ignore_errors=True)


with sync_playwright() as pw:
    est, e = correr(pw)
    d = leida("2026-10")
    ok(e is None and d and d["saldo_tecnico"] == 699999.5 and d["sld"] == 15000.10 and leida("2026-09")
       and leida("2026-09")["sld"] == 15000.09 and leida("2026-09")["fecha_presentacion"] == "28/10/2026",
       f"apoderado, botón con title, misma pestaña: lee oct y sep (la rectificativa) ({est}, {e})")
    est, e = correr(pw)
    ok(e is None and est.get("2026-10") == "ya leída", f"la segunda vez no vuelve a abrir lo ya leído ({est})")
    for estilo in ("aria", "oculto"):
        limpiar()
        M.update(etiqueta=estilo, directa=False, pestania_nueva=estilo == "oculto", resetea=True)
        est, e = correr(pw)
        ok(e is None and leida("2026-10") and leida("2026-09"),
           f"botón por {estilo}, dirección directa vacía (tarjetas), {'pestaña nueva' if estilo == 'oculto' else 'misma pestaña'}, "
           f"vuelve representando al usuario ({est}, {e})")
    limpiar()
    M.update(etiqueta="title", directa=True, pestania_nueva=False, resetea=False, a_pagar=True)
    est, e = correr(pw)
    d = leida("2026-10")
    ok(e is None and d and d["saldo_tecnico"] == 0.0 and d["sld"] == 0.0 and d["saldo_tecnico_arca"] == 500000.0,
       f"DDJJ con saldo a pagar: saldos a favor en cero ({d})")
    M["a_pagar"] = False
    pres = json.load(open(os.path.join(r.DATOS, EMP[0], "iva_ddjj", "presentadas.json")))
    ok([x["periodo"] for x in pres] == ["2026-10", "2026-09", "2025-06"], f"lista de presentadas sin la del Libro IVA ({pres})")
    limpiar()
    M["login"] = True
    est, e = correr(pw)
    M["login"] = False
    ok(isinstance(e, arca.SesionPerdida), f"ARCA cerró la sesión (volvió al login): sesión perdida, se reingresa ({type(e).__name__}: {e})")
    est, e = correr(pw, OTRA[0] if False else "30777777776")
    ok(e is not None and not os.path.exists(os.path.join(r.DATOS, "30777777776", "iva_ddjj", "2026-10.json")),
       f"empresa que el usuario no representa: no lee nada ({type(e).__name__})")

# inscripto: Sistema Registral manda; una 'categoría' vieja de monotributo no frena si no hay registral
import datetime as dt  # noqa: E402
C = "30666666664"
os.makedirs(os.path.join(r.DATOS, C, "sistema_registral"))
json.dump({"impuestos": [{"codigo": "30", "estado": "ACTIVO"}]}, open(os.path.join(r.DATOS, C, "sistema_registral", "2026-11-28.json"), "w"))
json.dump({"categoria": "sin Portal IVA (monotributo/exento)"}, open(os.path.join(r.DATOS, C, "categoria.json"), "w"))
ok(r.es_inscripto(C) and r.falta_leer(C, dt.date(2026, 12, 3)) and r.pendientes([C], dt.date(2026, 12, 3)) == [C],
   "IVA activo en el Sistema Registral: se lee aunque la categoría vieja diga monotributo")
json.dump({"impuestos": [{"codigo": "20", "estado": "ACTIVO"}]}, open(os.path.join(r.DATOS, C, "sistema_registral", "2026-11-29.json"), "w"))
ok(not r.es_inscripto(C), "sin IVA en el Sistema Registral: no se entra")
print("FALLAS:", fallas)
sys.exit(1 if fallas else 0)
