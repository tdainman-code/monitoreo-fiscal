"""Robot SIFERE Web Consultas (Convenio Multilateral): impuesto determinado por jurisdicción.

Recorrido (relevado el 15/11/2026, usuario 20-14283675-1 representando a 30-51969833-8):
  Mis servicios -> comarb_sifereweb_consultas -> app1.comarb.gob.ar/siferewebconsultas/mainMenu.do
     encabezado: "CONTRIBUYENTE (20-14283675-1) representando a OFFSET TRAMAR ... (30-51969833-8)"
  Menú SIFERE -> DDJJ -> Mensuales (sfrDdjj.do): selects mesDesdeStr/anioDesdeStr/mesHastaStr/anioHastaStr
     + Buscar -> tabla "Anticipo | Formulario | Monto Total | Forma Pago | Banco / Sucursal | Fecha"
     Anticipo = "09/2026 - 0" (el número final es la rectificativa)
  Enlace de la fila (listPorJuris) -> tabla "Jurisdicción | Imp determinado | Valores que Restan | ..."
Se toma la última rectificativa de cada anticipo. Solo consulta.

DEUDA DE CONVENIO (relevado el 16/11/2026 con GONCALVES VICENTE JUAN JOSE):
  Menú SIFERE -> "Resumen de DDJJs y Pagos" (sfrCtaCte.do?method=ctaCteIn): select juris (901..924),
  mesDesdeStr/anioDesdeStr, mesStr/anioStr (hasta) + Buscar -> tabla #rCtaCte
  "Anticipo (202609) | Saldo Favor Fisco | Saldo Favor Contribuyente | Imp Pagado DDJJ | Imp Pagado Otro".
  Se consultan los últimos 5 años de cada jurisdicción en la que el cliente tiene DDJJ (las mismas de la
  relación débito/crédito). Los VEP pagados desde "Presentación de DDJJ y Pagos" de ARCA figuran acá
  (confirmado por el estudio); el aviso "no incluye Pagos COMARB" no afecta a los clientes del estudio.
  COMARB avisa que la información puede tener hasta 7 días de retraso.
Si el contribuyente no está en Convenio Multilateral (no tiene el servicio) queda "sin servicio".

APODERADOS (relevado con Gaby el 17/11/2026, 20-38893131-1 con varias empresas):
  mainMenu.do muestra "DAINMAN TOMAS (20-38893131-1) representando a DAINMAN TOMAS (20-38893131-1)" y abajo
  "Contribuyentes disponibles": desplegable "BH ... (CUIT 30-71746863-1)" / "CONTRIBUYENTE (CUIT 30-71746863-1)"
  + botón "Seleccionar". Al elegir, el encabezado pasa a "representando a <EMPRESA> (30-...)".
  En cualquier pantalla está el enlace "Cambiar Contribuyente" (vuelve a esa lista).
"""
from __future__ import annotations

import json
import os
import re

from . import arca
from .lector_situacion import importe

DATOS = os.environ.get("ROBOTS_DATOS", "/var/lib/robots/datos")

JURISDICCIONES = {
    "901": "CABA", "902": "Buenos Aires", "903": "Catamarca", "904": "Córdoba", "905": "Corrientes",
    "906": "Chaco", "907": "Chubut", "908": "Entre Ríos", "909": "Formosa", "910": "Jujuy",
    "911": "La Pampa", "912": "La Rioja", "913": "Mendoza", "914": "Misiones", "915": "Neuquén",
    "916": "Río Negro", "917": "Salta", "918": "San Juan", "919": "San Luis", "920": "Santa Cruz",
    "921": "Santa Fe", "922": "Santiago del Estero", "923": "Tierra del Fuego", "924": "Tucumán",
}

JS_FILAS = """() => [...document.querySelectorAll('table')].filter(t => t.offsetParent).map(t =>
    [...t.rows].map(r => [...r.cells].map(c => c.textContent.replace(/\\s+/g, ' ').trim())))"""


def _contribuyente(texto: str) -> str | None:
    m = re.search(r"representando a.*?\(?(\d{2}-?\d{8}-?\d)\)?", texto, re.I | re.S) or \
        re.search(r"CONTRIBUYENTE:?\s*\(?\s*(?:CUIT:?\s*)?(\d{2}-?\d{8}-?\d)\)?", texto, re.I)
    if not m:
        return None
    d = re.sub(r"\D", "", m[1])
    return arca.cuit_fmt(d)


def _controlar_cuit(page, cuit, espera_s: int = 60):
    """COMARB pasa por pantallas intermedias al validar la sesión que viene de ARCA: se espera
    hasta 60 s a que aparezca el encabezado con el contribuyente."""
    import time
    limite = time.time() + espera_s
    texto = ""
    while time.time() < limite:
        try:
            texto = page.inner_text("body")
        except Exception:
            texto = ""
        if _contribuyente(texto):
            break
        page.wait_for_timeout(2000)
    activo = _contribuyente(texto)
    if not activo:
        with open(os.path.join(DATOS, "sifere_sin_encabezado.txt"), "w", encoding="utf-8") as f:
            f.write(page.url.split("?")[0] + "\n\n" + texto[:3000])
        raise arca.ErrorRobot("SIFERE: no se ve el contribuyente en el encabezado (texto guardado en "
                              "sifere_sin_encabezado.txt)")
    m = [None, activo]
    if m[1] != arca.cuit_fmt(cuit):
        raise arca.SinRepresentado(f"SIFERE trabaja con {m[1]} y no con {arca.cuit_fmt(cuit)} (pantalla a relevar)")


def elegir_contribuyente(page, cuit: str, http_comarb: list[str]) -> None:
    """Deja SIFERE Web en el CUIT del cliente: si el encabezado muestra otro, lo elige en
    'Contribuyentes disponibles' (y si esa lista no está en pantalla, entra por 'Cambiar Contribuyente')."""
    fmt = arca.cuit_fmt(cuit)
    try:
        _controlar_cuit(page, cuit)
        return
    except arca.SinRepresentado:
        pass

    # 09/12/2026 (Para corregir: "CONTRIBUYENTE (CUIT …); WHITE PANTHERS S.R.L. (CUIT … - Jur Sede N)"): la opción
    # puede traer el CUIT sin guiones (o el propio contribuyente como "CONTRIBUYENTE"): se compara solo por los dígitos
    patron = re.compile(r"\D*".join(cuit))

    def lista():
        return page.locator("select").filter(has=page.locator("option", has_text=patron))

    if not lista().count():
        link = page.locator("a", has_text=re.compile(r"Cambiar Contribuyente", re.I))
        if link.count():
            _navegar(page, lambda: link.first.click(), http_comarb)
        else:
            page.goto(re.sub(r"(siferewebconsultas/).*$", r"\1mainMenu.do", page.url), wait_until="domcontentloaded")
            _pasar_a_https(page, http_comarb)
    if not lista().count():
        opciones = [o.strip() for o in page.locator("select option").all_inner_texts()][:30]
        raise arca.SinRepresentado(f"SIFERE: {fmt} no está entre los contribuyentes disponibles "
                                   f"({'; '.join(opciones) or 'sin lista'})")
    sel = lista().first
    valor = sel.evaluate("(s, c) => [...s.options].find(o => (o.text + ' ' + o.value).replace(/\\D/g, '').includes(c)).value", cuit)
    sel.select_option(value=valor)
    arca.pausa(0.5, 1.0)
    boton = page.locator("input[value='Seleccionar'], button:has-text('Seleccionar')")
    _navegar(page, lambda: boton.first.click(), http_comarb)
    _controlar_cuit(page, cuit)


def _pasar_a_https(page, http_comarb: list[str], espera_s: int = 20) -> None:
    """COMARB redirige a "http://app1.comarb.gob.ar/...;jsessionid=..." y desde la red del estudio el
    puerto http no responde (relevado el 15/11/2026). Si la pestaña queda en error o colgada en esa
    dirección, se entra a la misma dirección por https (la sesión viaja en la dirección misma)."""
    import time
    limite = time.time() + espera_s
    while time.time() < limite:
        if _contribuyente(_texto(page)):
            http_comarb.clear()                     # lo anotado ya no sirve para la próxima pantalla
            return
        if page.url.startswith("chrome-error") or page.url.startswith("http://"):
            break
        page.wait_for_timeout(1000)
    destino = next((u for u in reversed(http_comarb) if "comarb" in u), None)
    if page.url.startswith("http://") and "comarb" in page.url:
        destino = page.url
    http_comarb.clear()
    if not destino:
        return
    https = re.sub(r"^http://([^/:]+)(?::80)?", r"https://\1", destino)
    page.goto(https, wait_until="domcontentloaded", timeout=60_000)
    arca.pausa(1.0, 2.0)


def _navegar(page, accion, http_comarb: list[str]) -> None:
    """Ejecuta una acción que cambia de pantalla. Si la navegación falla porque COMARB mandó a
    http:// (no responde), se corrige pasando a https."""
    try:
        with page.expect_navigation(wait_until="commit", timeout=60_000):
            accion()
    except Exception:
        if not http_comarb and not page.url.startswith(("chrome-error", "http://")):
            raise
    arca.pausa(1.0, 2.0)
    _pasar_a_https(page, http_comarb)


def _texto(page) -> str:
    try:
        return page.inner_text("body")
    except Exception:
        return ""


def _buscar(page, desde: str, hasta: str, http_comarb: list[str]):
    menu = page.locator("a", has_text=re.compile(r"^\s*Mensuales\s*$"))
    _navegar(page, lambda: menu.first.evaluate("a => a.click()"), http_comarb)   # el menú está oculto
    ad, md = desde.split("-")
    ah, mh = hasta.split("-")
    page.select_option("#mesDesdeStr", md)
    page.select_option("#anioDesdeStr", ad)
    page.select_option("#mesHastaStr", mh)
    page.select_option("#anioHastaStr", ah)
    _navegar(page, lambda: page.locator("input[value='Buscar'], button:has-text('Buscar')").first.click(),
             http_comarb)


FORMULARIO_DDJJ = {}                             # período -> texto del formulario de la fila elegida (para el clic)


def _lista(page) -> dict[str, tuple[int, int]]:
    """{'2026-09': (rectificativa, índice de fila en la tabla)}
    22/11/2026 (Humaitá): un anticipo puede tener, además de la DDJJ (F.5866 'Presentacion Y Pago'), filas de VEP
    (F.5857 'Vep Presentacion Y Pago', F.5869 'Vep Solo Pago'). Se elegía la primera fila del anticipo; si era un VEP
    el detalle no tenía la liquidación, el robot fallaba ahí y los meses siguientes quedaban 'No presentada'.
    Ahora se elige la DDJJ (no los VEP) de la última rectificativa."""
    out, mejor = {}, {}
    for tabla in page.evaluate(JS_FILAS):
        if not tabla or not any("Anticipo" in c for c in tabla[0]):
            continue
        for i, c in enumerate(tabla[1:], 1):
            m = next((re.search(r"(\d{2})/(\d{4})\s*-\s*(\d+)", x) for x in c if re.search(r"\d{2}/\d{4}\s*-\s*\d+", x)), None)
            if not m:
                continue
            per, rect = f"{m[2]}-{m[1]}", int(m[3])
            form = next((x for x in c if re.search(r"^\s*\d{4}\s*-", x)), "")
            es_vep = bool(re.search(r"\bvep\b|solo pago", form, re.I))
            rango = (rect, 0 if es_vep else 1)
            if per not in mejor or rango > mejor[per]:
                mejor[per] = rango
                out[per] = (rect, i)
                FORMULARIO_DDJJ[per] = form.strip()
    return out


def _detalle(page) -> dict:
    for tabla in page.evaluate(JS_FILAS):
        if tabla and any("Imp determinado" in c for c in tabla[0]):
            enc = tabla[0]
            j_jur = next(i for i, c in enumerate(enc) if "Jurisdic" in c)
            j_det = next(i for i, c in enumerate(enc) if "Imp determinado" in c)
            j_pag = next((i for i, c in enumerate(enc) if "A Pagar" in c), None)
            jur, total = {}, None
            for c in tabla[1:]:
                if len(c) <= j_det:
                    continue
                if re.fullmatch(r"\d{3}", c[j_jur]):
                    jur[c[j_jur]] = {"determinado": importe(c[j_det]) or 0.0,
                                     "a_pagar": importe(c[j_pag]) if j_pag is not None else None}
                elif "Total" in " ".join(c[:2]):
                    vals = [importe(x) for x in c if importe(x) is not None]
                    total = vals[0] if vals else None
            return {"jurisdicciones": jur, "total_determinado": total}
    raise arca.ErrorRobot("SIFERE: no apareció la tabla 'Valores por Jurisdicción'")


# ---------------------------------------------------------------- asientos contables (pedido de Gaby 18/11/2026)
# Liquidación mensual de cada jurisdicción (columna izquierda del detalle CM03, sfrDdjj.do?method=detalle&jurisdiccion=901):
#   Impuesto determinado 862.479,10 / Saldo a Favor DDJJ anteriores (...) 3.080.479,93 / Total Retenciones soportadas
#   390.195,00 / Total de Recaudaciones Bancarias soportadas 0,00 / Total Percepciones a deducir 699.039,22 /
#   Total Percepciones Aduaneras a deducir 0,00 / Total de deducciones / Subtotal a favor del contribuyente /
#   Subtotal a favor de la D.G.R. / Total Otros Debitos / Intereses / Monto a Ingresar
_LIQ = (("determinado", r"Impuesto determinado"),
        ("saldo_favor_anterior", r"Saldo a Favor DDJJ anteriores[^\n\d]*?(?:\([^)]*\))?"),
        ("retenciones", r"Total Retenciones soportadas"),
        ("recaudaciones_bancarias", r"Total de Recaudaciones Bancarias soportadas"),
        ("percepciones", r"Total Percepciones a deducir"),
        ("percepciones_aduaneras", r"Total Percepciones Aduaneras a deducir"),
        ("total_deducciones", r"Total de deducciones"),
        ("favor_contribuyente", r"Subtotal a favor del contribuyente"),
        ("favor_dgr", r"Subtotal a favor de la D\.G\.R\."),
        ("otros_debitos", r"Total Otros Debitos"),
        ("intereses", r"Intereses"),
        ("monto_a_ingresar", r"Monto a Ingresar"))
_NUM_LIQ = r"[ \t:$]*(-?[\d.]+,\d{2})"


def leer_liquidacion(texto: str) -> dict:
    """Texto de la pantalla de detalle de una jurisdicción -> importes de la liquidación mensual.
    Falta el determinado = no es la pantalla esperada (ErrorRobot)."""
    t = texto.replace("\xa0", " ")
    out = {}
    for clave, et in _LIQ:
        m = re.search(r"(?m)^\s*" + et + _NUM_LIQ, t) or re.search(et + _NUM_LIQ, t)
        out[clave] = importe(m[1]) if m else None
    if out["determinado"] is None:
        raise arca.ErrorRobot("SIFERE: no apareció la Liquidación Mensual de la jurisdicción")
    m = re.search(r"Coef\.?\s*Juris\s*([\d.,]+)", t)
    out["coeficiente"] = importe(m[1]) if m else None
    return {k: v for k, v in out.items()}


# Detalle de las deducciones (Gaby, 10/12/2026): en la Liquidación Mensual de cada jurisdicción, el ícono a la
# izquierda de "Total Retenciones soportadas" / "Total de Recaudaciones Bancarias soportadas" / "Total Percepciones a
# deducir" / "Total Percepciones Aduaneras a deducir" abre una ventana (popupSfrDdjj.do) con la lista:
#   Retenciones:  CUIT Agente | F Retención | Tipo | Letra | Nº Comprobante | Nº Comprobante Origen | Importe
#   Percepciones: CUIT Agente | Fecha | Tipo | Letra | Nº Comprobante | Importe          (+ fila "Total")
DEDUCCIONES = (("retenciones", r"Total Retenciones soportadas"),
               ("recaudaciones_bancarias", r"Total de Recaudaciones Bancarias soportadas"),
               ("percepciones", r"Total Percepciones a deducir"),
               ("percepciones_aduaneras", r"Total Percepciones Aduaneras a deducir"))


def leer_deducciones(tablas: list[list[list[str]]]) -> list[dict]:
    for t in tablas:
        if not t or not any("Importe" in c for c in t[0]) or not any("Agente" in c or "CUIT" in c for c in t[0]):
            continue
        enc = [c.lower() for c in t[0]]

        def col(*pal):
            return next((i for i, c in enumerate(enc) if all(p in c for p in pal)), None)
        i_cuit, i_imp = col("cuit"), col("importe")
        i_fec = col("fecha") if col("fecha") is not None else col("f ")
        i_tipo, i_letra = col("tipo"), col("letra")
        i_orig = col("origen")
        i_comp = next((i for i, c in enumerate(enc) if "comprobante" in c and "origen" not in c), None)
        out = []
        for r in t[1:]:
            if len(r) <= max(i_cuit or 0, i_imp or 0) or not re.search(r"\d{2}-?\d{8}-?\d", r[i_cuit] or ""):
                continue
            x = {"cuit_agente": re.sub(r"\D", "", r[i_cuit]), "fecha": r[i_fec] if i_fec is not None else "",
                 "tipo": r[i_tipo] if i_tipo is not None else "", "letra": r[i_letra] if i_letra is not None else "",
                 "comprobante": r[i_comp] if i_comp is not None else "", "importe": importe(r[i_imp]) or 0.0}
            if i_orig is not None:
                x["comprobante_origen"] = r[i_orig]
            out.append(x)
        return out
    return []


def _deducciones(page, liq: dict) -> dict:
    """Abre la ventana de cada deducción con importe y devuelve {concepto: [comprobantes]}."""
    out = {}
    for clave, et in DEDUCCIONES:
        if not (liq.get(clave) or 0):
            continue
        try:
            fila = page.locator("tr").filter(has_text=re.compile(et)).filter(has=page.locator("a, img, input"))
            if not fila.count():
                out[clave + "_error"] = "no está el ícono del detalle"
                continue
            with page.expect_popup(timeout=20_000) as pop:
                fila.last.locator("a, img, input").first.click()
            v = pop.value
            v.wait_for_load_state("domcontentloaded", timeout=30_000)
            v.wait_for_timeout(1200)
            filas = leer_deducciones(v.evaluate(JS_FILAS))
            v.close()
            out[clave] = filas
            tot = round(sum(x["importe"] for x in filas), 2)
            if abs(tot - (liq.get(clave) or 0)) > 0.05:
                out[clave + "_aviso"] = f"la lista suma {tot:.2f} y el total de la DDJJ es {liq.get(clave):.2f}"
        except Exception as e:
            out[clave + "_error"] = f"{type(e).__name__}: {str(e).splitlines()[0][:120]}"
        arca.pausa(0.5, 1.0)
    return out


def leer_actividades(tablas: list[list[list[str]]]) -> list[dict]:
    """Tabla de actividades del detalle de la jurisdicción (CM03): la que tiene una columna de alícuota.
    Se ubican las columnas por el encabezado (código, descripción, base imponible, alícuota, impuesto) y se guarda
    también la fila cruda, por si SIFERE cambia las columnas."""
    out = []
    for t in tablas:
        if not t or len(t) < 2:
            continue
        hi = next((i for i, f in enumerate(t[:3]) if any(re.search(r"al[ií]cuota", c, re.I) for c in f)), None)
        if hi is None:
            continue
        enc = [c.lower() for c in t[hi]]
        col = lambda *rx: next((i for i, c in enumerate(enc) if any(re.search(r, c) for r in rx)), None)
        i_al = col(r"al[ií]cuota")
        i_cod = col(r"c[oó]d", r"actividad$", r"^actividad")
        i_desc = col(r"descrip")
        i_base = col(r"base")
        i_imp = col(r"impuesto", r"determinado")
        for f in t[hi + 1:]:
            if len(f) <= i_al or not re.search(r"\d", f[i_al] or ""):
                continue
            cod_txt = f[i_cod] if i_cod is not None and i_cod < len(f) else ""
            m = re.search(r"\d{5,6}", cod_txt) or re.search(r"\d{5,6}", " ".join(f))
            if not m and re.search(r"total", " ".join(f), re.I):
                continue
            out.append({"codigo": m[0] if m else cod_txt.strip(),
                        "descripcion": (f[i_desc] if i_desc is not None and i_desc < len(f) else
                                        re.sub(r"^\s*\d{5,6}\s*-?\s*", "", cod_txt)).strip()[:150],
                        "alicuota": importe(f[i_al]),
                        "base_imponible": importe(f[i_base]) if i_base is not None and i_base < len(f) else None,
                        "impuesto": importe(f[i_imp]) if i_imp is not None and i_imp < len(f) else None,
                        "fila": f[:12]})
        if out:
            break
    return out


def _liquidaciones(page, d: dict, cuit: str, http_comarb: list[str]) -> None:
    """Abre el detalle de cada jurisdicción de la DDJJ (ícono de la fila) y guarda la liquidación en
    d['jurisdicciones'][j]['liquidacion']. Un error en una jurisdicción no frena las demás ni lo ya leído."""
    url_lista = page.url
    for j in list((d.get("jurisdicciones") or {}).keys()):
        try:
            if j != list(d["jurisdicciones"].keys())[0] and page.url != url_lista:
                _navegar(page, lambda: page.goto(url_lista), http_comarb)
            celda = page.locator("td", has_text=re.compile(rf"^\s*{j}\s*$"))
            fila = page.locator("tr").filter(has=celda).filter(has=page.locator("a"))
            if not fila.count():
                raise arca.ErrorRobot(f"no está el enlace de la jurisdicción {j}")
            _navegar(page, lambda: fila.first.locator("a").first.click(), http_comarb)
            _controlar_cuit(page, cuit)
            texto = _texto(page)
            tit = re.search(r"Jurisdicci[oó]n\s+(\d{3})", texto)
            if tit and tit.group(1) != j:
                raise arca.ErrorRobot(f"se pidió la jurisdicción {j} y la pantalla muestra {tit.group(1)}")
            d["jurisdicciones"][j]["liquidacion"] = leer_liquidacion(texto)
            try:                                    # detalle de retenciones/bancarias/percepciones/aduaneras (10/12/2026)
                d["jurisdicciones"][j]["deducciones"] = _deducciones(page, d["jurisdicciones"][j]["liquidacion"])
            except Exception as e:
                d["jurisdicciones"][j]["deducciones"] = {"error": f"{type(e).__name__}: {str(e)[:120]}"}
            try:                                    # actividades, códigos y alícuotas (Gaby 02/12/2026)
                d["jurisdicciones"][j]["actividades"] = leer_actividades(page.evaluate(JS_FILAS))
            except Exception as e:
                d["jurisdicciones"][j]["actividades_error"] = f"{type(e).__name__}: {str(e)[:120]}"
        except Exception as e:
            d["jurisdicciones"][j]["liquidacion_error"] = f"{type(e).__name__}: {str(e).splitlines()[0][:150]}"
        arca.pausa(0.8, 1.6)
    if page.url != url_lista:
        try:
            _navegar(page, lambda: page.goto(url_lista), http_comarb)
        except Exception:
            pass


# Pagos (menú SIFERE -> Pagos, sfrPago.do?method=buscarPagos), relevado con Gaby el 18/11/2026 (RAPTOR.MAX SRL):
#   filtros Período Desde / Hasta y Jurisdicción; tabla "Anticipo | Formulario | Forma Pago | Banco / Sucursal |
#   Fecha Pago | Impuesto | Int/Recargo/Multa | Total". Se consulta de a una jurisdicción.
def leer_tabla_pagos(tabla: list[list[str]]) -> list[dict]:
    if not tabla:
        return []
    enc = [c.lower() for c in tabla[0]]
    col = lambda *ns: next((i for i, c in enumerate(enc) if any(n in c for n in ns)), None)
    i_a, i_f, i_fp, i_b = col("anticipo"), col("formulario"), col("forma"), col("banco")
    i_fe, i_imp, i_int, i_tot = col("fecha"), col("impuesto"), col("int", "recargo"), col("total")
    if None in (i_a, i_b, i_fe, i_tot):
        return []
    out = []
    for c in tabla[1:]:
        if len(c) <= max(i_a, i_b, i_fe, i_tot):
            continue
        m = re.search(r"(\d{2})/(\d{4})\s*-\s*(\d+)", c[i_a])
        f = re.search(r"(\d{2})/(\d{2})/(\d{4})", c[i_fe])
        if not m or not f:
            continue                                          # fila de total u otra
        banco = re.sub(r"^\s*\d+\s*-\s*", "", c[i_b].split("/")[0]).strip()
        out.append({"anticipo": f"{m[2]}-{m[1]}", "rectificativa": int(m[3]),
                    "formulario": c[i_f] if i_f is not None else "", "forma_pago": c[i_fp] if i_fp is not None else "",
                    "banco": banco, "banco_sucursal": c[i_b].strip(), "fecha": f"{f[3]}-{f[2]}-{f[1]}",
                    "impuesto": importe(c[i_imp]) or 0.0 if i_imp is not None else 0.0,
                    "intereses": importe(c[i_int]) or 0.0 if i_int is not None else 0.0,
                    "total": importe(c[i_tot]) or 0.0})
    return out


def leer_pagos(page, cuit: str, jurs: list[str], http_comarb: list[str], meses: int = 13) -> str:
    """Pagos de los últimos `meses` por jurisdicción -> DATOS/<cuit>/sifere_pagos/<fecha>.json (para los asientos)."""
    from datetime import date
    if not jurs:
        return "sin jurisdicciones"
    per = arca.periodos_ultimos(meses)
    desde, hasta = per[0], per[-1]
    menu = page.locator("a", has_text=re.compile(r"^\s*Pagos\s*$"))
    res = {"cuit": cuit, "fecha": date.today().isoformat(), "desde": desde, "hasta": hasta, "jurisdicciones": {}}
    if not menu.count():
        return "sin el menú Pagos"
    for j in jurs:
        _navegar(page, lambda: menu.first.evaluate("a => a.click()"), http_comarb)       # menú oculto
        _controlar_cuit(page, cuit)
        sel_j = page.locator("select").filter(has=page.locator("option", has_text=re.compile(rf"^\s*{j}\s*-")))
        if not sel_j.count():
            raise arca.ErrorRobot("SIFERE pagos: no está el selector de jurisdicción")
        sel_j.first.select_option(value=j) if sel_j.first.locator(f"option[value='{j}']").count() else \
            sel_j.first.select_option(label=next(o for o in sel_j.first.locator("option").all_inner_texts()
                                                 if o.strip().startswith(j)))
        for nombre, valor in (("mesDesdeStr", desde[5:]), ("anioDesdeStr", desde[:4]),
                              ("mesHastaStr", hasta[5:]), ("anioHastaStr", hasta[:4])):
            if page.locator(f"select[name='{nombre}']").count():
                page.select_option(f"select[name='{nombre}']", valor)
        _navegar(page, lambda: page.locator("input[value='Buscar'], button:has-text('Buscar')").first.click(), http_comarb)
        tit = re.search(r"Jurisdicci[oó]n\s+(\d{3})", _texto(page))
        if tit and tit.group(1) != j:
            raise arca.ErrorRobot(f"SIFERE pagos: se pidió la jurisdicción {j} y la pantalla muestra {tit.group(1)}")
        pagos = []
        for tabla in page.evaluate(JS_FILAS):
            if tabla and any("Banco" in c for c in tabla[0]) and any("Fecha" in c for c in tabla[0]):
                pagos = leer_tabla_pagos(tabla)
                break
        res["jurisdicciones"][j] = {"nombre": JURISDICCIONES.get(j, j), "pagos": pagos}
        arca.pausa(1.0, 2.0)
    carpeta = os.path.join(DATOS, cuit, "sifere_pagos")
    os.makedirs(carpeta, exist_ok=True)
    with open(os.path.join(carpeta, f"{res['fecha']}.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    return f"{sum(len(v['pagos']) for v in res['jurisdicciones'].values())} pagos en {len(jurs)} jurisdicciones"


def paso(cuit: str, periodos: list[str], estado: dict, forzar: bool = False, tres_anios: bool = False):
    carpeta = os.path.join(DATOS, cuit, "sifere")

    def fn(ctx, portal):
        http_comarb: list[str] = []
        anotar = lambda req: http_comarb.append(req.url) if re.match(r"^http://[^/]*comarb\.gob\.ar", req.url) else None
        ctx.on("request", anotar)
        try:
            try:
                page = arca.abrir_servicio(ctx, portal, "sifere_consultas")
            except arca.RequiereIntervencion:
                estado["_servicio"] = "sin servicio (no está en Convenio Multilateral)"
                return dict(estado)
            page.wait_for_load_state("domcontentloaded")
            _pasar_a_https(page, http_comarb)
            elegir_contribuyente(page, cuit, http_comarb)
            return _leer_periodos(page, http_comarb)
        finally:
            ctx.remove_listener("request", anotar)

    def _leer_periodos(page, http_comarb):
        os.makedirs(carpeta, exist_ok=True)
        for per in periodos:
            if per in estado:
                continue
            ruta = os.path.join(carpeta, f"{per}.json")
            # 22/11/2026 (Humaitá: meses presentados y pagos figuraban "No presentada"): la búsqueda de los 12 meses
            # juntos trae una lista larga (con rectificativas) que SIFERE pagina, y solo se leía la primera página.
            # Ahora se busca MES POR MES: la lista es corta y la fila queda en la misma pantalla para abrirla.
            _buscar(page, per, per, http_comarb)
            lista = _lista(page)
            if per not in lista:
                txt = _texto(page)
                if not re.search(r"Anticipo", txt, re.I) and not re.search(r"no (se encontraron|existen|hay)|sin resultados", txt, re.I):
                    estado[per] = "sin dato (SIFERE no mostró la lista)"
                else:
                    estado[per] = "no presentada"
                continue
            rect, _ = lista[per]
            previo = {}
            if os.path.exists(ruta) and not forzar:
                with open(ruta, encoding="utf-8") as f:
                    previo = json.load(f)
                # se vuelve a leer una vez si le falta la liquidación por jurisdicción (asientos, 19/11/2026)
                # (hasta 3 intentos si la pantalla de detalle falla, para no repetirlo en cada corrida)
                # 02/12/2026: los dos últimos meses se vuelven a leer una vez si les faltan las actividades y alícuotas
                sin_act = per in sorted(periodos)[-2:] and not previo.get("actividades_intento") and any(
                    "actividades" not in (v or {}) for v in (previo.get("jurisdicciones") or {}).values())
                # 10/12/2026: se vuelve a leer (hasta 2 veces) si le falta el detalle de las deducciones con importe
                sin_ded = previo.get("deducciones_intentos", 0) < 2 and any(
                    "deducciones" not in (v or {}) and any(((v or {}).get("liquidacion") or {}).get(k) for k, _ in DEDUCCIONES)
                    for v in (previo.get("jurisdicciones") or {}).values())
                if previo.get("rectificativa") == rect and not sin_act and not sin_ded and (all(
                        "liquidacion" in (v or {}) for v in (previo.get("jurisdicciones") or {}).values())
                        or previo.get("liquidacion_intentos", 0) >= 3):
                    estado[per] = "ya bajado"
                    continue
            # buscar de nuevo la fila (después de volver la tabla se regenera)
            texto_ant = f"{per[5:]}/{per[:4]} - {rect}"
            form = FORMULARIO_DDJJ.get(per, "")

            def _fila():
                f = page.locator("tr", has_text=texto_ant).filter(has=page.locator("a"))
                if form:                              # la fila de la DDJJ, no la de un VEP del mismo anticipo
                    f2 = f.filter(has_text=form)
                    if f2.count():
                        return f2
                return f.filter(has_not_text=re.compile(r"\bVep\b|Solo Pago", re.I))
            fila = _fila()
            if not fila.count():
                _buscar(page, per, per, http_comarb)
                fila = _fila()
            _navegar(page, lambda: fila.first.locator("a").first.click(), http_comarb)
            _controlar_cuit(page, cuit)
            d = _detalle(page)
            d.update({"cuit": cuit, "periodo": per, "rectificativa": rect, "actividades_intento": True})
            _liquidaciones(page, d, cuit, http_comarb)
            if any("liquidacion_error" in (v or {}) for v in d["jurisdicciones"].values()):
                prev_int = previo.get("liquidacion_intentos", 0) if os.path.exists(ruta) and previo.get("rectificativa") == rect else 0
                d["liquidacion_intentos"] = prev_int + 1
            d["deducciones_intentos"] = (previo.get("deducciones_intentos", 0) if previo.get("rectificativa") == rect else 0) + 1
            with open(ruta, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
            estado[per] = "OK"
            # no se usa "atrás" (la lista es resultado de un formulario): el próximo período vuelve a buscar
        try:
            estado["_deuda"] = leer_deuda(page, cuit, http_comarb)
        except Exception as e:                     # la deuda no frena lo ya leído
            estado["_deuda"] = f"ERROR {type(e).__name__}: {str(e).splitlines()[0][:150]}"
        try:                                       # pagos con banco y fecha, para los asientos (19/11/2026)
            estado["_pagos"] = leer_pagos(page, cuit, _jurisdicciones_cliente(cuit), http_comarb)
        except Exception as e:
            estado["_pagos"] = f"ERROR {type(e).__name__}: {str(e).splitlines()[0][:150]}"
        try:                                       # SIRCREB / SIRCUPA para la Biblioteca (Gaby 30/11/2026)
            from . import robot_sircreb

            def ir(url):
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=60_000)
                except Exception:
                    if not page.url.startswith(("chrome-error", "http://")) and not http_comarb:
                        raise
                arca.pausa(1.0, 2.0)
                _pasar_a_https(page, http_comarb)
            pers_sb = None
            if tres_anios:                         # 10/12/2026: corrida de 3 años: SIRCREB de los 36 meses
                pers_sb = [(int(p[:4]), int(p[5:])) for p in arca.periodos_ultimos(36)]
            estado["_sircreb"] = robot_sircreb.leer(page, cuit, ir, pers=pers_sb)
        except Exception as e:
            estado["_sircreb"] = f"ERROR {type(e).__name__}: {str(e).splitlines()[0][:150]}"
            try:
                from . import biblioteca_archivos as _bib
                caps = arca.capturar(page.context, os.path.join(DATOS, cuit, "capturas"), "sircreb")
                _bib.guardar_diagnostico(cuit, "sircreb", {"estado": "error", "pasos": [], "error": estado["_sircreb"][:300],
                                                          "captura": os.path.basename(caps[-1]) if caps else ""})
            except Exception:
                pass
        if tres_anios:                             # SIRCAR: retenciones y percepciones informadas por los agentes
            from . import robot_sircar

            def ir2(url):
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=60_000)
                except Exception:
                    if not page.url.startswith(("chrome-error", "http://")) and not http_comarb:
                        raise
                arca.pausa(1.0, 2.0)
                _pasar_a_https(page, http_comarb)
            try:
                estado["_sircar"] = robot_sircar.leer(page, cuit, ir2, _jurisdicciones_cliente(cuit), 36)
            except Exception as e2:
                estado["_sircar"] = f"ERROR {type(e2).__name__}: {str(e2).splitlines()[0][:150]}"
        page.close()
        return dict(estado)
    return fn


def _jurisdicciones_cliente(cuit: str) -> list[str]:
    import glob
    jur = set()
    for r in glob.glob(os.path.join(DATOS, cuit, "sifere", "[0-9][0-9][0-9][0-9]-[0-9][0-9].json")):
        try:
            with open(r, encoding="utf-8") as f:
                jur |= set((json.load(f).get("jurisdicciones") or {}).keys())
        except Exception:
            continue
    return sorted(j for j in jur if j in JURISDICCIONES)


def _anticipos_tabla(page) -> list[dict]:
    filas = page.evaluate("""() => { const t = document.getElementById('rCtaCte'); if (!t) return null;
        return [...t.rows].map(r => [...r.cells].map(c => c.innerText.trim())); }""")
    if filas is None:
        return []
    out = []
    for c in filas:
        if len(c) >= 5 and re.fullmatch(r"\d{6}", c[0]):
            v = [importe(x) or 0.0 for x in c[1:5]]
            out.append({"anticipo": f"{c[0][:4]}-{c[0][4:]}", "saldo_fisco": v[0], "saldo_contribuyente": v[1],
                        "pagado_ddjj": v[2], "pagado_otro": v[3]})
    return out


def analizar_deuda(anticipos: list[dict], hoy=None) -> dict:
    """Impago = saldo a favor del fisco - lo pagado (DDJJ + otro). Los anticipos que vencieron hace menos de
    10 días se marcan 'reciente': COMARB puede tardar hasta 7 días en mostrar el pago."""
    from datetime import date, timedelta
    hoy = hoy or date.today()
    filas, deuda, impagos = [], 0.0, 0
    for a in sorted(anticipos, key=lambda x: x["anticipo"]):
        imp = round(max(0.0, a["saldo_fisco"] - a["pagado_ddjj"] - a["pagado_otro"]), 2)
        y, m = map(int, a["anticipo"].split("-"))
        venc = date(y + (m == 12), m % 12 + 1, 15)                 # vencimiento aproximado: mediados del mes siguiente
        reciente = imp > 0 and hoy - venc < timedelta(days=10)
        estado = ("pagado" if a["saldo_fisco"] and not imp else "sin saldo" if not a["saldo_fisco"]
                  else "pago parcial" if (a["pagado_ddjj"] + a["pagado_otro"]) else "IMPAGO")
        if reciente:
            estado += " (reciente: el pago puede no figurar aún)"
        filas.append({**a, "impago": imp, "estado": estado})
        if imp and not reciente:
            deuda += imp
            impagos += 1
    return {"anticipos": filas, "deuda": round(deuda, 2), "impagos": impagos}


def leer_deuda(page, cuit: str, http_comarb: list[str], anios: int = 15) -> str:
    """Resumen de DDJJs y Pagos por jurisdicción, HISTÓRICO (pedido de Gaby 17/11/2026: "buscar la deuda de convenio
    histórica para saber si está compensada con algo"). Desde el año más viejo que ofrece COMARB (tope: `anios`).
    Si un anticipo tiene saldo a favor del fisco y no tiene el pago, lo debe. La diferencia es capital SIN actualizar
    (no es la deuda de hoy). Se avisa al encargado, que la marca "vista" en la web."""
    from datetime import date
    jurs = _jurisdicciones_cliente(cuit)
    if not jurs:
        return "sin jurisdicciones (sin DDJJ de Convenio bajadas)"
    hoy = date.today()
    hasta = arca.periodos_ultimos(1)[-1]                           # último mes completo
    y, m = map(int, hasta.split("-"))
    desde = f"{y - anios}-{m + 1:02d}" if m < 12 else f"{y - anios + 1}-01"
    menu = page.locator("a", has_text=re.compile(r"Resumen de DDJJs y Pagos", re.I))
    res = {"cuit": cuit, "fecha": hoy.isoformat(), "desde": desde, "hasta": hasta, "jurisdicciones": {}}
    for j in jurs:
        if not page.locator("select[name='juris']").count():
            _navegar(page, lambda: menu.first.evaluate("a => a.click()"), http_comarb)   # menú oculto
            _controlar_cuit(page, cuit)
        page.select_option("select[name='juris']", j)
        anios_disp = [int(x) for x in page.locator("select[name='anioDesdeStr'] option").all_inner_texts() if x.strip().isdigit()]
        if anios_disp and min(anios_disp) > int(desde[:4]):
            desde = f"{min(anios_disp)}-01"                  # no hay datos más viejos que el primer año que ofrece
        res["desde"] = desde
        page.select_option("select[name='mesDesdeStr']", desde[5:])
        page.select_option("select[name='anioDesdeStr']", desde[:4])
        page.select_option("select[name='mesStr']", hasta[5:])
        page.select_option("select[name='anioStr']", hasta[:4])
        _navegar(page, lambda: page.locator("input[value='Buscar'], button:has-text('Buscar')").first.click(), http_comarb)
        titulo = re.search(r"Jurisdicci[oó]n\s+(\d{3})\s*-\s*Per[ií]odo", _texto(page))
        if not titulo or titulo.group(1) != j:
            raise arca.ErrorRobot(f"SIFERE deuda: se pidió la jurisdicción {j} y la pantalla muestra otra")
        an = analizar_deuda(_anticipos_tabla(page), hoy)
        an["saldo_contribuyente"] = round(sum(a["saldo_contribuyente"] for a in an["anticipos"]), 2)
        res["jurisdicciones"][j] = {"nombre": JURISDICCIONES[j], **an}
        arca.pausa(1.0, 2.0)
    res["deuda_total"] = round(sum(v["deuda"] for v in res["jurisdicciones"].values()), 2)
    res["alertas"] = [{"prioridad": "ALTA", "tipo": "Convenio Multilateral",
                       "texto": f"IIBB Convenio {v['nombre']} ({j}): {v['impagos']} anticipos impagos por "
                                f"${v['deuda']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
                                + f" sin actualizar (último {max(a['anticipo'] for a in v['anticipos'] if a['impago'])})"
                                + " — el encargado tiene que revisarlo y marcarlo visto"}
                      for j, v in res["jurisdicciones"].items() if v["deuda"]]
    carpeta = os.path.join(DATOS, cuit, "sifere_deuda")
    os.makedirs(carpeta, exist_ok=True)
    with open(os.path.join(carpeta, f"{hoy.isoformat()}.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    return f"{len(jurs)} jurisdicciones, deuda ${res['deuda_total']:,.2f}"


def correr(cuit, periodo, usuario, clave, metodo="Directo", visible=False, periodos=None, tres_anios=False, **_):
    periodos = periodos or ([periodo] if periodo else arca.periodos_ultimos(12))
    estado: dict = {}
    r = arca.ejecutar(usuario, clave, [("sifere", paso(cuit, periodos, estado, tres_anios=tres_anios))],
                      os.path.join(DATOS, cuit, "capturas"), visible)
    return {"cuit": cuit, "periodos": estado, "reingresos": r["_reingresos"], "archivos": {"sifere": {"alertas": []}}}
