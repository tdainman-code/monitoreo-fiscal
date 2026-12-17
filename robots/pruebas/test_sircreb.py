"""SIRCREB / SIRCUPA (recorrido de Gaby, 30/11/2026): lectura de la tabla de inclusiones y del detalle mensual."""
import os
import sys
import tempfile
from datetime import date

os.environ.setdefault("ROBOTS_DATOS", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from playwright.sync_api import sync_playwright  # noqa: E402

import robots._pruebas_rapidas  # noqa: E402,F401  (esperas cortas: 05/12/2026)
from robots import robot_sircreb as rs, biblioteca_archivos as bib  # noqa: E402

ok = True


def chk(c, m):
    global ok
    ok = ok and bool(c)
    print(("✔ " if c else "✘ ") + m)


CUIT = "30000000007"
LISTA = """<div>CONTRIBUYENTE (20-00000000-1) representando a EMPRESA DE PRUEBA SRL (30-00000000-7)</div>
<table><tr><th></th><th>Sircreb</th><th>Sircupa</th><th>Mes/Año</th><th>Tipo Contribuyente</th><th>Alícuota</th><th>Act de referencia</th><th>Art Régimen</th><th>Filtrado</th></tr>
<tr><td><a href="srbPadron.do?method=detalleMensual&anio=2026&mes=9"><img src="dolar.gif"></a></td><td><img src="images/tick.gif"></td><td><img src="images/cross.gif"></td><td>10/2026</td><td>Convenio Multilateral</td><td>1,80</td><td>477420</td><td>2</td><td></td></tr>
<tr><td><a href="srbPadron.do?method=detalleMensual&anio=2026&mes=8"><img src="dolar.gif"></a></td><td>✔</td><td>✘</td><td>09/2026</td><td>Convenio Multilateral</td><td>1,10</td><td>477420</td><td>2</td><td></td></tr></table>"""
DET = """<div>CONTRIBUYENTE (20-00000000-1) representando a EMPRESA DE PRUEBA SRL (30-00000000-7)</div>
<h3>Retenciones y Coeficientes SIRCREB/SIRCUPA</h3>
<table><tr><td>Mes/Año</td><td>10/2026</td><td>Anticipo</td><td>08/2026</td><td>F Presentación</td><td>15/09/2026</td></tr>
<tr><td>Alícuota</td><td>1,80</td><td>Art Régimen</td><td>2 - Regimen general</td><td>Act de referencia</td><td>477420 - Venta al por menor de artículos de relojería y joyería</td></tr></table>
<a href="#" onclick="return false">Exportar archivo con Retenciones para su uso en SIFERE WEB (ítem Recaudaciones Bancarias)</a>
<table><tr><th></th><th>Agente</th><th>Razón Social</th><th>CBU / CVU</th><th>Importe</th></tr>
<tr><td></td><td>30-50000173-5</td><td>BANCO DE GALICIA Y BUENOS AIRES S. A.</td><td>0070056620000009128695</td><td>$78.828,93</td></tr>
<tr><td></td><td>Total</td><td></td><td></td><td>$78.828,93</td></tr></table>
<table><tr><th>Jurisdicción</th><th>Coef Original</th><th>Alícuota</th><th>Ponderación</th><th>Distribución</th><th>Importe</th></tr>
<tr><td>901 Ciudad Autónoma de Buenos Aires</td><td>0,5125</td><td>1,80</td><td>0,9225</td><td>53,55%</td><td>$42.212,88</td></tr>
<tr><td>902 Buenos Aires</td><td>0,1601</td><td>4,00</td><td>0,6404</td><td>37,18%</td><td>$29.308,58</td></tr>
<tr><td>Total</td><td></td><td></td><td>1,7226</td><td>100,00%</td><td>$78.828,93</td></tr></table>"""

with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page()
    pg.set_content(LISTA)
    inc = rs.leer_inclusiones(pg.evaluate(rs.JS_TABLAS))
    chk(len(inc) == 2 and inc[0]["periodo"] == "2026-10" and inc[0]["sircreb"] and not inc[0]["sircupa"]
        and inc[0]["alicuota"] == 1.8 and "mes=9" in inc[0]["href"], f"inclusiones: mes, tildes, alícuota y enlace ({inc[0]})")
    chk(inc[1]["sircreb"] and not inc[1]["sircupa"], "tildes como texto ✔ / ✘")
    # 17/12/2026 (Gaby, Santorufo): la tabla real puede no reconocerse como tabla: se lee del texto y nunca se anota
    # «no incluido» si la pantalla muestra meses
    txt = """Inclusiones en Padrón Sircreb / Sircupa
	Sircreb	Sircupa	Mes/Año	Tipo Contribuyente	Alícuota	Act de referencia	Art Régimen	Filtrado
			12/2026	Convenio Multilateral	2,00	461013	2	
			11/2026	Convenio Multilateral	0,20	463140	2	
			10/2026	Convenio Multilateral	0,30	463140	2	"""
    it = rs.inclusiones_de_texto(txt)
    chk([x["periodo"] for x in it] == ["2026-12", "2026-11", "2026-10"] and it[1]["alicuota"] == 0.2 and it[1]["actividad"] == "463140",
        f"inclusiones leídas del texto de la pantalla ({it[1] if len(it) > 1 else it})")
    pg.set_content(LISTA.replace("<th>Mes/Año</th>", "<th> Mes/Año ▼ </th>"))
    chk(len(rs.leer_inclusiones(pg.evaluate(rs.JS_TABLAS))) == 2, "encabezado «Mes/Año» con espacios o flecha de orden")
    pg.set_content(DET)
    d = rs.leer_detalle(pg.inner_text("body"), pg.evaluate(rs.JS_TABLAS))
    chk(d["mes"] == "10/2026" and d["anticipo"] == "08/2026" and d["alicuota"] == 1.8, f"encabezado del detalle ({d['mes']}, {d['anticipo']})")
    chk(len(d["agentes"]) == 1 and d["agentes"][0]["agente"] == "30500001735" and d["agentes"][0]["importe"] == 78828.93
        and d["total"] == 78828.93, "agentes por CBU con importe (sin la fila Total)")
    chk([j["codigo"] for j in d["jurisdicciones"]] == ["901", "902"] and d["jurisdicciones"][0]["distribucion"] == 53.55
        and d["jurisdicciones"][1]["importe"] == 29308.58, "distribución por jurisdicción")
    # recorrido completo con navegación simulada
    paginas = {}

    ERROR_COMARB = ("<div>CONTRIBUYENTE (20-00000000-1) representando a EMPRESA DE PRUEBA SRL (30-00000000-7)</div>"
                    "<div>El proceso no se ha completado. Evalúe los siguiente detalles: null</div>")
    MENU = ("<div>CONTRIBUYENTE (20-00000000-1) representando a EMPRESA DE PRUEBA SRL (30-00000000-7)</div>"
            "<a href='srbPadron.do?method=inicio'>Sircreb / Sircupa</a>")

    def ir(url):
        import re as _re
        paginas.setdefault("urls", []).append(url)
        if "method=inicio" in url:                   # 17/12/2026: el menú del padrón abre la sesión
            paginas["menu"] = True
            pg.set_content(MENU)
            return
        if "method=buscar" in url and not paginas.get("menu"):
            pg.set_content(ERROR_COMARB)              # como COMARB: sin pasar por el menú, «no se ha completado»
            return
        m = _re.search(r"mes=(\d+)", url)
        pg.set_content(DET.replace("10/2026", f"{int(m[1]) + 1:02d}/2026") if "detalleMensual" in url else LISTA)
    pg.goto("about:blank")
    r = rs.leer(pg, CUIT, ir, hoy=date(2026, 11, 30))
    chk("2026-10: 1 agente" in r and "2026-09: 1 agente" in r, f"recorrido (el mes del enlace va de 0 a 11): {r}")
    chk("method=inicio" in paginas["urls"][0] and any("mesDesdeStr=09&anioDesdeStr=2026&mesHastaStr=10&anioHastaStr=2026" in u
                                                       for u in paginas["urls"]),
        "entra por el menú del padrón (sin eso COMARB dice «no se ha completado») y busca los 2 últimos meses")
    paginas.clear()
    pg.set_content(ERROR_COMARB)
    try:
        def ir_mal(url):
            pg.set_content(ERROR_COMARB)
        rs.leer(pg, CUIT, ir_mal, hoy=date(2026, 11, 30))
        chk(False, "si COMARB sigue diciendo «no se ha completado», error claro")
    except Exception as e:
        chk("no se ha completado" in str(e), f"si COMARB sigue diciendo «no se ha completado», error claro ({e})")
    v = os.listdir(bib.carpeta(CUIT, "2026-10", "sircreb"))
    chk(any(x.endswith(".json") for x in v), "queda en la Biblioteca del mes")
print("OK" if ok else "FALLA")
sys.exit(0 if ok else 1)
