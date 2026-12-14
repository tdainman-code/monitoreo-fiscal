"""ARCA · Sistema Registral: datos registrales del cliente para autocompletar su ficha.

Recorrido mostrado por Gabriel el 25/11/2026 con NABAJUMA S.A. (30-71222757-1):
  Portal ARCA -> buscador "Sistema registral" (seti.afip.gob.ar/padron-puc-consulta-internet)
  -> "Elegí una persona para ingresar": YO / Mis representados (tarjetas NOMBRE + CUIT xx-xxxxxxxx-x)
  -> Inicio (Estado de la CUIT: Activa · Mi dependencia) -> menú izquierdo "Consulta" -> Datos registrales:
     encabezado (CUIT, DENOMINACIÓN, FECHA CONTRATO SOCIAL, FORMA JURÍDICA)
     Datos fiscales (DEPENDENCIA, REGIÓN, SISTEMA DE CONTROL, MES DE CIERRE, FECHA DE INSCRIPCIÓN, TIPO DE INSCRIPCIÓN,
       PASIVO DECRETO 1299, ÚLTIMA ACTUALIZACIÓN, REGISTRA IMPUESTOS ACTIVOS?)
     Domicilio fiscal electrónico · Domicilios (Tipo, Estado, Dirección, Localidad, Provincia) · E-Mails · Teléfonos
     Ganancia Simplificada · Caracterizaciones (Código, Descripción, Período, Motivo)
     Impuestos y/o Aportes (Código, Descripción, Estado, Período)  <- 30 IVA, 10 Ganancias, 5900 IIBB CM, 301 Empleador...
     Datos de actividad económica (Nomenclador, Código, Descripción, Orden) · Traslados · Otros datos
  -> "Registros Especiales" -> Registro Aduanero "DESPLEGAR" -> "Consulta de datos Aduaneros":
     Situación en el Sistema Registral (Tipo de Operador IMPORTADOR/EXPORTADOR, fechas) · Estados del operador (HABILITADO)
Solo consulta. Resultado: DATOS/<cuit>/sistema_registral/<fecha>.json (la web completa la ficha con lo que falte).
"""
from __future__ import annotations

import json
import os
import re
from datetime import date

from . import arca

DATOS = os.environ.get("ROBOTS_DATOS", "/var/lib/robots/datos")
arca.SERVICIOS.setdefault("sistema_registral", "texto:SISTEMA\\s+REGISTRAL")

JS_SECCIONES = r"""() => {
  // cada tabla con el título de su tarjeta (el encabezado más cercano hacia arriba)
  const titulo = t => { let e = t;
    for (let i = 0; i < 8 && e; i++, e = e.parentElement) {
      const h = e.querySelector('h1,h2,h3,h4,h5,.card-title,.panel-title,[class*=titulo],[class*=title]');
      if (h && !t.contains(h) && h.innerText.trim()) return h.innerText.trim(); }
    return ''; };
  return [...document.querySelectorAll('table')].map(t => ({titulo: titulo(t),
    filas: [...t.querySelectorAll('tr')].map(r => [...r.cells].map(c => c.innerText.replace(/\s+/g, ' ').trim()))}));
}"""

ETIQUETAS = {
    "denominacion": r"DENOMINACI[OÓ]N", "fecha_contrato": r"FECHA CONTRATO SOCIAL", "forma_juridica": r"FORMA JUR[IÍ]DICA",
    "dependencia": r"DEPENDENCIA", "region": r"REGI[OÓ]N", "sistema_control": r"SISTEMA DE CONTROL",
    "mes_cierre": r"MES DE CIERRE", "fecha_inscripcion": r"FECHA DE INSCRIPCI[OÓ]N", "tipo_inscripcion": r"TIPO DE INSCRIPCI[OÓ]N",
    "pasivo_1299": r"PASIVO DECRETO 1299", "ultima_actualizacion": r"[UÚ]LTIMA ACTUALIZACI[OÓ]N",
    "impuestos_activos": r"REGISTRA IMPUESTOS ACTIVOS\??",
}


def leer_datos(texto: str) -> dict:
    """Pares 'ETIQUETA: valor' de los bloques de arriba (el valor puede venir en la línea siguiente)."""
    lineas = [l.strip() for l in texto.replace("\xa0", " ").splitlines() if l.strip()]
    out = {}
    for k, pat in ETIQUETAS.items():
        for i, l in enumerate(lineas):
            m = re.match(rf"^{pat}\s*:\s*(.*)$", l, re.I)
            if m:
                v = m[1].strip() or (lineas[i + 1] if i + 1 < len(lineas) and not re.search(r":\s*$", lineas[i + 1]) else "")
                out[k] = v
                break
    m = re.search(r"adherido al domicilio fiscal electr[oó]nico:\s*(S[IÍ]|NO)", texto, re.I)
    if m:
        out["dfe_adherido"] = m[1].upper().startswith("S")
    m = re.search(r"Estado de la CUIT\s*\n?\s*(\w+)", texto, re.I)
    if m:
        out["estado_cuit"] = m[1]
    return out


def _tabla(secciones: list[dict], patron: str) -> list[dict]:
    for s in secciones:
        if re.search(patron, s.get("titulo") or "", re.I) and s.get("filas"):
            cab = s["filas"][0]
            return [dict(zip(cab, f)) for f in s["filas"][1:] if any(x for x in f)]
    return []


def leer_secciones(secciones: list[dict]) -> dict:
    imp = [{"codigo": f.get("Código", ""), "descripcion": f.get("Descripción", ""), "estado": f.get("Estado", ""),
            "periodo": f.get("Período", "")} for f in _tabla(secciones, r"Impuestos")]
    return {
        "impuestos": imp,
        "actividades": [{"nomenclador": f.get("Nomenclador", ""), "codigo": f.get("Código", ""),
                         "descripcion": f.get("Descripción", ""), "orden": f.get("Orden", "")}
                        for f in _tabla(secciones, r"actividad")],
        "caracterizaciones": [{"codigo": f.get("Código", ""), "descripcion": f.get("Descripción", ""),
                               "periodo": f.get("Período", ""), "motivo": f.get("Motivo", "")}
                              for f in _tabla(secciones, r"Caracterizaci")],
        "domicilios": [{"tipo": f.get("Tipo", ""), "estado": f.get("Estado", ""), "direccion": f.get("Dirección", ""),
                        "localidad": f.get("Localidad", ""), "provincia": f.get("Provincia", "")}
                       for f in _tabla(secciones, r"Domicilios")],
        "emails": [{"mail": f.get("Mail", ""), "tipo": f.get("Tipo", "")} for f in _tabla(secciones, r"E-?Mails")],
        "telefonos": [{"numero": f.get("Número de teléfono", ""), "tipo": f.get("Tipo", "")}
                      for f in _tabla(secciones, r"Tel[eé]fonos")],
    }


def leer_aduana(texto: str) -> dict:
    """Consulta de datos Aduaneros: tipo de operador y su estado."""
    t = re.sub(r"[ \t]+", " ", texto)
    m = re.search(r"Tipo de Operador.*?\n\s*([A-ZÁÉÍÓÚ/ ]{4,})\s+(\d{2}-\d{2}-\d{4})", t, re.S)
    e = re.search(r"Estados del operador.*?Fecha vigencia desde\s*\n?\s*([A-ZÁÉÍÓÚ/ ]{4,}?)\s+(HABILITADO|INHABILITADO|SUSPENDIDO|[A-Z]+)\s",
                  t, re.S)
    # Gaby 26/11/2026 (su CUIT): quien NO es operador ve solo Domicilio aduanero electrónico / Solvencia económica /
    # Datos digitales, sin "Tipo de Operador": no es importador.
    no_operador = not m and bool(re.search(r"Solvencia econ[oó]mica|Domicilio aduanero electr[oó]nico", t, re.I))
    return {"operador": (m[1].strip() if m else ""), "desde": (m[2] if m else ""), "no_operador": no_operador,
            "estado": (e[2] if e else ""), "sicnea": bool(re.search(r"adherido al SICNEA\s*\n?\s*SI", t, re.I))}


# ------------------------------------------------------------------ Registro Único Tributario (camino alternativo)
# Gaby 08/12/2026 (Hernán Rodríguez): "Datos registrales" contesta "Error inesperado" también a mano; desde el Inicio del
# Sistema Registral, la tarjeta "Registro Único Tributario" -> INGRESAR abre serviciosf.afip.gob.ar/ClaveFiscal/rut/
# inicio.aspx con Domicilios (Tipo domicilio nacional: FISCAL / dirección, LOCALIDAD, PROVINCIA), Jurisdicción (IIBB:
# BUENOS AIRES - Jurisdicción Sede / CIUDAD AUTONOMA BUENOS AIRES, con "Inicio de jurisdicción"), Actividades
# ("Actividad nacional:" CÓDIGO - DESCRIPCIÓN (PRINCIPAL)), Impuestos (nombre + "Período: mm/aaaa", sin código) y
# Puntos de venta.
IMPUESTO_RUT = [(r"^IVA$", "30"), (r"^IVA EXENTO", "32"), (r"GANANCIAS PERSONAS F", "11"), (r"GANANCIAS SOCIEDADES", "10"),
                (r"GANANCIAS", "10"), (r"BIENES PERSONALES.*ACCIONES|ACCIONES O PARTICIPACIONES", "211"),
                (r"BIENES PERSONALES", "180"), (r"AUTONOMOS", "308"), (r"EMPLEADOR", "301"),
                (r"MONOTRIBUTO|R[EÉ]GIMEN SIMPLIFICADO", "20"), (r"CONVENIO MULTILATERAL", "5900"),
                (r"GANANCIA M[IÍ]NIMA", "103"), (r"DEBITOS Y CREDITOS|D[EÉ]BITOS Y CR[EÉ]DITOS", "103")]


def _jur_corta(n: str) -> str:
    n = re.sub(r"\s+", " ", n.strip().upper())
    if re.search(r"CIUDAD AUT|CAPITAL FEDERAL|C\.?A\.?B\.?A", n):
        return "CABA"
    if n == "BUENOS AIRES" or n.startswith("PROVINCIA DE BUENOS AIRES"):
        return "Buenos Aires"
    return n.title()


def leer_rut(texto: str) -> dict:
    lineas = [re.sub(r"\s+", " ", l).strip() for l in texto.replace("\xa0", " ").splitlines()]
    lineas = [l for l in lineas if l]
    secc, cur = {}, None
    for l in lineas:
        if re.fullmatch(r"(Domicilios|Jurisdicci[oó]n|Actividades|Impuestos|Puntos de venta)", l, re.I):
            cur = l.lower()[:5]
            secc[cur] = []
        elif cur and not re.fullmatch(r"(MODIFICAR DATOS|CONSTANCIAS)", l, re.I):
            secc[cur].append(l)
    out = {"domicilios": [], "jurisdicciones": [], "actividades": [], "impuestos": [], "origen": "Registro Único Tributario"}
    L = secc.get("domic", [])
    for i, l in enumerate(L):
        m = re.match(r"Tipo domicilio nacional:\s*(\w+)", l, re.I)
        if m and i + 1 < len(L):
            dirc = L[i + 1]
            partes = [x.strip() for x in dirc.split(",")]
            out["domicilios"].append({"tipo": m[1].upper(), "estado": "", "direccion": dirc,
                                      "localidad": partes[-2] if len(partes) >= 3 else "",
                                      "provincia": partes[-1] if len(partes) >= 2 else ""})
    L = secc.get("juris", [])
    for i, l in enumerate(L):
        m = re.match(r"Inicio de jurisdicci[oó]n:\s*(\d{2}/\d{4})", l, re.I)
        if m and i:
            out["jurisdicciones"].append({"nombre": _jur_corta(L[i - 1]), "desde": m[1],
                                          "sede": i + 1 < len(L) and bool(re.match(r"Jurisdicci[oó]n Sede", L[i + 1], re.I))})
    L = secc.get("activ", [])
    for i, l in enumerate(L):
        if re.match(r"Actividad nacional:?$", l, re.I) and i + 1 < len(L):
            m = re.match(r"(\d{3,6})\s*-\s*(.+)", L[i + 1])
            if m:
                princ = "(PRINCIPAL)" in m[2].upper()
                desde = next((re.sub(r".*:\s*", "", x) for x in L[i + 2:i + 4] if re.match(r"Inicio de actividad", x, re.I)), "")
                out["actividades"].append({"nomenclador": "883", "codigo": m[1], "orden": "1" if princ else str(len(out["actividades"]) + 2),
                                           "descripcion": re.sub(r"\s*\(PRINCIPAL\)\s*", "", m[2]).strip(), "desde": desde})
    L = secc.get("impue", [])
    for i, l in enumerate(L):
        m = re.match(r"Per[ií]odo:\s*(\d{2}/\d{4})", l, re.I)
        if m and i:
            nom = L[i - 1].upper()
            cod = next((c for pat, c in IMPUESTO_RUT if re.search(pat, nom)), "")
            out["impuestos"].append({"codigo": cod, "descripcion": nom, "estado": "ACTIVO", "periodo": m[1]})
    return out


# ------------------------------------------------------------------ Constancia de inscripción (camino principal)
# Gaby 09/12/2026: "bajá la constancia de inscripción, guardala en la biblioteca de cada cliente y leé de ahí lo que
# necesitás; si un mes no sale, es una alerta para revisar a mano". Sistema Registral -> Constancias -> Constancia de
# inscripción: página "CONSTANCIA DE INSCRIPCION" con IMPUESTOS/REGIMENES NACIONALES (nombre + mm-aaaa),
# ACTIVIDADES NACIONALES (código (F-883) descripción, Mes de inicio), DOMICILIO FISCAL - ARCA (calle / localidad /
# CP-PROVINCIA), IMPUESTOS PROVINCIALES (IIBB CONVENIO MULTILATERAL - ACTIVO), JURISDICCIONES ADHERIDAS (901 CIUDAD
# AUTONOMA BUENOS AIRES desde: 06/2012) y la vigencia.
_SECC_CONST = [("nac", r"IMPUESTOS\s*/\s*REG[IÍ]MENES NACIONALES"), ("act", r"ACTIVIDADES NACIONALES"),
               ("dom", r"DOMICILIO FISCAL\s*-\s*(ARCA|AFIP)"), ("prov", r"IMPUESTOS PROVINCIALES"),
               ("jur", r"JURISDICCIONES ADHERIDAS"), ("actp", r"ACTIVIDADES PROVINCIALES"),
               ("domj", r"DOMICILIO FISCAL\s*-\s*JURISDICCIONAL"), ("fin", r"Vigencia de la presente constancia")]


def leer_constancia(texto: str) -> dict:
    lineas = [re.sub(r"\s+", " ", l).strip() for l in texto.replace("\xa0", " ").splitlines()]
    secc, cur = {}, None
    for l in lineas:
        if not l:
            continue
        k = next((k for k, pat in _SECC_CONST if re.search(pat, l, re.I)), None)
        if k:
            cur = k
            secc.setdefault(k, [])
            continue
        if cur:
            secc[cur].append(l)
    out = {"domicilios": [], "jurisdicciones": [], "actividades": [], "impuestos": [], "origen": "Constancia de inscripción"}
    for l in secc.get("nac", []):
        if "*" in l or re.match(r"Contribuyente (no )?amparado", l, re.I):
            continue
        m = re.match(r"(.+?)\s+(\d{2})[-/](\d{4})$", l)
        if not m:
            continue
        nom = re.sub(r"\s*-\s*ACTIVO\s*$", "", m[1]).strip().upper()
        cod = next((c for pat, c in IMPUESTO_CONST + IMPUESTO_RUT if re.search(pat, nom)), "")
        out["impuestos"].append({"codigo": cod, "descripcion": nom, "estado": "ACTIVO", "periodo": f"{m[2]}/{m[3]}"})
    texto_act = " ".join(secc.get("act", []))
    for m in re.finditer(r"(Actividad principal:|Secundaria\(s\):)?\s*(\d{3,6})\s*\(F-\d+\)\s*(.+?)\s+Mes de inicio:\s*(\d{2}/\d{4})",
                         texto_act, re.I):
        out["actividades"].append({"nomenclador": "883", "codigo": m[2],
                                   "orden": "1" if (m[1] or "").lower().startswith("actividad principal") else str(len(out["actividades"]) + 2),
                                   "descripcion": m[3].strip(), "desde": m[4]})
    dom = [l for l in secc.get("dom", []) if l]
    if dom:
        cp = re.match(r"(\d{4})\s*-\s*(.+)", dom[-1])
        out["domicilios"].append({"tipo": "FISCAL", "estado": "", "direccion": dom[0],
                                  "localidad": dom[-2] if len(dom) >= 3 else "", "cp": cp[1] if cp else "",
                                  "provincia": (cp[2] if cp else dom[-1]).strip()})
    prov = " ".join(secc.get("prov", []))
    if re.search(r"CONVENIO MULTILATERAL", prov, re.I):
        out["regimen_iibb"] = "Convenio Multilateral"
        out["impuestos"].append({"codigo": "5900", "descripcion": "IIBB CONVENIO MULTILATERAL", "estado": "ACTIVO", "periodo": ""})
    elif re.search(r"IIBB|INGRESOS BRUTOS", prov, re.I):
        out["regimen_iibb"] = "Local"
    for m in re.finditer(r"(9\d{2})\s+(.+?)\s+desde:\s*(\d{2}/\d{4})", " ".join(secc.get("jur", [])), re.I):
        try:                                  # mismo nombre que el Padrón Web (por código: "Río Negro", no "Rio Negro")
            from .robot_padron_cm import NOMBRES
            nom = NOMBRES.get(m[1]) or _jur_corta(m[2])
        except Exception:
            nom = _jur_corta(m[2])
        out["jurisdicciones"].append({"nombre": nom, "codigo": m[1], "desde": m[3], "sede": False})
    m = re.search(r"Vigencia de la presente constancia:?\s*(\d{2}-\d{2}-\d{4})", texto, re.I)
    if m:
        out["vigencia_desde"] = m[1]
    return out


IMPUESTO_CONST = [(r"REG\. ?TRAB\. ?AUT[OÓ]NOMO|AUT[OÓ]NOMO", "308"), (r"^(\d{2,4})-", "")]


def resumen_ficha(r: dict) -> dict:
    """Lo que se puede completar en Datos del cliente (la web solo llena lo vacío)."""
    activos = {i["codigo"]: i for i in r.get("impuestos") or [] if re.match(r"ACTIVO", i.get("estado") or "", re.I)}
    desc = " ".join(i["descripcion"].upper() for i in activos.values())
    out = {}
    if "30" in activos:
        out["condicion_iva"] = "Responsable inscripto"
    elif re.search(r"MONOTRIBUTO|R[EÉ]GIMEN SIMPLIFICADO", desc) or {"20", "21"} & set(activos):
        out["condicion_iva"] = "Monotributo"
    elif "32" in activos or "IVA EXENTO" in desc:
        out["condicion_iva"] = "Exento"
    if {"10", "11"} & set(activos):
        out["condicion_ganancias"] = "Inscripto"
    elif out.get("condicion_iva") == "Monotributo":
        out["condicion_ganancias"] = "Monotributo"
    if "211" in activos:
        out["bienes_personales"] = "Responsable sustituto"
    elif "180" in activos:
        out["bienes_personales"] = "Inscripto"
    if "5900" in activos or "CONVENIO MULTILATERAL" in desc:
        out["regimen_iibb"] = "Convenio Multilateral"
    if "301" in activos:
        out["empleador"] = "Sí"
    jur = [j["nombre"] for j in r.get("jurisdicciones") or []]       # Registro Único Tributario (08/12/2026)
    if jur:
        out["jurisdicciones_iibb"] = ", ".join(jur)
        out.setdefault("regimen_iibb", r.get("regimen_iibb") or ("Convenio Multilateral" if len(jur) > 1 else "Local"))
    meses = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre",
             "Noviembre", "Diciembre"]
    mc = re.sub(r"\D", "", str(r.get("mes_cierre") or ""))
    if mc and 1 <= int(mc) <= 12:
        out["mes_cierre"] = meses[int(mc) - 1]
    mails = [m["mail"] for m in r.get("emails") or [] if m.get("mail")]
    if mails:
        out["emails"] = ", ".join(mails)
    tels = [t["numero"] for t in r.get("telefonos") or [] if t.get("numero")]
    if tels:
        out["telefonos"] = ", ".join(tels)
    ad = r.get("aduana") or {}
    if ad.get("operador"):
        out["importador"] = f"{ad['operador']} ({ad.get('estado') or 'sin estado'})"
    elif ad.get("no_operador"):
        out["importador"] = "No"
    return out


# ------------------------------------------------------------------ navegación
URL_INDEX = "https://seti.afip.gob.ar/padron-puc-consulta-internet/ResponsiveIndexInternetAction.do?idPersona={}"


def _elegir_persona(pag, cuit: str) -> None:
    for _ in range(20):                                  # la página tarda: o pide persona o ya muestra el inicio
        t = pag.inner_text("body")
        if re.search(r"Eleg[ií] una persona|Estado de la CUIT|Sistema registral", t, re.I):
            break
        pag.wait_for_timeout(1000)
    if not re.search(r"Eleg[ií] una persona", pag.inner_text("body"), re.I):
        # 14/12/2026 (Gaby: Belimax entra con la clave de Gaspar Quesada; Systrader con la de Gabriel): ARCA abre
        # directo en el último contribuyente usado o en la persona de la clave, y la constancia salía de ella. Si la
        # pantalla no es la del cliente, se cambia de contribuyente (arriba a la derecha).
        if not _muestra_cuit(pag, cuit):
            _cambiar_contribuyente(pag, cuit)
        return
    tarjeta = pag.get_by_text(arca.cuit_fmt(cuit), exact=False).locator("visible=true")
    if not tarjeta.count():
        raise arca.SinRepresentado(f"Sistema Registral: {arca.cuit_fmt(cuit)} no está entre las personas para ingresar")
    tarjeta.first.click()
    pag.wait_for_load_state("domcontentloaded")
    pag.wait_for_timeout(3000)


def _muestra_cuit(pag, cuit: str) -> bool:
    """True si la pantalla del Sistema Registral es la del cliente (su CUIT aparece en la cabecera o en la página)."""
    for fr in _en_marcos(pag):
        try:
            # sin las listas desplegables (el selector de contribuyente tiene los CUIT de todos los representados)
            t = re.sub(r"\D", "", fr.evaluate("""() => { let t = document.body.innerText;
                for (const s of document.querySelectorAll('select')) t = t.split(s.innerText).join(' ');
                return t; }"""))
        except Exception:
            continue
        if cuit in t:
            return True
    return False


def _cambiar_contribuyente(pag, cuit: str) -> None:
    """Arriba a la derecha del Sistema Registral se elige o se cambia el contribuyente representado. Primero el
    selector de la cabecera (lista o botón «Cambiar»); si no aparece, el inicio con idPersona del cliente."""
    cf = arca.cuit_fmt(cuit)
    for fr in _en_marcos(pag):
        try:
            sel = fr.locator("select").filter(has=fr.locator(f"option:has-text('{cf}'), option[value*='{cuit}']"))
            if sel.count():
                op = sel.first.locator(f"option:has-text('{cf}'), option[value*='{cuit}']").first
                sel.first.select_option(value=op.get_attribute("value"))
                pag.wait_for_timeout(4000)
                if _muestra_cuit(pag, cuit):
                    return
        except Exception:
            pass
    patron = re.compile(r"cambiar( de)? contribuyente|cambiar|eleg[ií]r contribuyente|contribuyente|representad", re.I)
    for fr in _en_marcos(pag):
        try:
            b = fr.locator("a, button, [role=button], .dropdown-toggle").filter(has_text=patron).locator("visible=true")
            if not b.count():
                continue
            b.first.click()
            pag.wait_for_timeout(2000)
            for fr2 in _en_marcos(pag):
                op = fr2.get_by_text(cf, exact=False).locator("visible=true")
                if op.count():
                    op.first.click()
                    pag.wait_for_load_state("domcontentloaded")
                    pag.wait_for_timeout(4000)
                    if _muestra_cuit(pag, cuit):
                        return
        except Exception:
            continue
    try:
        pag.goto(URL_INDEX.format(cuit), wait_until="domcontentloaded")
        pag.wait_for_timeout(4000)
        if re.search(r"Eleg[ií] una persona", pag.inner_text("body"), re.I):
            t = pag.get_by_text(cf, exact=False).locator("visible=true")
            if t.count():
                t.first.click()
                pag.wait_for_timeout(4000)
    except Exception:
        pass
    if not _muestra_cuit(pag, cuit):
        raise arca.SinRepresentado(f"Sistema Registral: no se pudo cambiar al contribuyente {cf} (arriba a la derecha "
                                   "no aparece entre los representados de esta clave)")


def _en_marcos(pag):
    """La página principal y sus marcos (iframes): el Sistema Registral puede dibujar el menú dentro de uno."""
    return [pag] + [f for f in pag.frames if f is not pag.main_frame]


def _menu(pag, nombre: str, cuit: str):
    """Menú izquierdo del Sistema Registral (Inicio / Consulta / Constancias / ... / Registros Especiales).
    Se busca en la página y en sus marcos; si no aparece, se entra directo al inicio del representado y se reintenta.
    Devuelve el marco donde quedó el contenido."""
    patron = re.compile(rf"^\s*{nombre}\s*$", re.I)
    for intento in range(3):
        for _ in range(12):
            for fr in _en_marcos(pag):
                try:
                    m = fr.locator("a, li, button, span, div").filter(has_text=patron).locator("visible=true")
                    if m.count():
                        m.last.click()
                        pag.wait_for_timeout(3000)
                        return fr
                except Exception:
                    continue
            pag.wait_for_timeout(1000)
        menu = pag.locator("button.navbar-toggler, [aria-label*='men' i], .menu-toggle, .hamburger").filter(visible=True)
        if menu.count():                                 # menú plegado en un botón (☰)
            menu.first.click()
            pag.wait_for_timeout(1000)
            continue
        if intento == 0:
            pag.goto(URL_INDEX.format(cuit), wait_until="domcontentloaded")
            pag.wait_for_timeout(3000)
    _si_vencio(pag)
    raise arca.ErrorRobot(f"Sistema Registral: no aparece '{nombre}' en el menú (página: {pag.url[:90]}; "
                          f"marcos: {len(pag.frames) - 1})")


def _ingresar_datos_registrales(pag, fr) -> None:
    """Gaby 26/11/2026 (su propio CUIT): "Consulta" muestra tarjetas — Datos registrales / Datos registrales
    jurisdiccionales / Datos aduaneros — cada una con INGRESAR. Se entra a "Datos registrales" (la primera, no la
    jurisdiccional) y se baja por la página desplegando las secciones."""
    for _ in range(20):
        for f in [fr] + _en_marcos(pag):
            try:
                if re.search(r"Impuestos y/o Aportes", f.inner_text("body", timeout=2000), re.I):
                    return
                tarjeta = f.locator("div, section, article").filter(
                    has=f.get_by_text(re.compile(r"^\s*Datos registrales\s*$", re.I))).filter(
                    has=f.get_by_text(re.compile(r"^\s*INGRESAR\s*$", re.I)))
                if tarjeta.count():
                    tarjeta.last.get_by_text(re.compile(r"^\s*INGRESAR\s*$", re.I)).first.click()
                    pag.wait_for_timeout(3000)
                    _desplegar_todo(pag)
                    return
            except Exception:
                continue
        pag.wait_for_timeout(1000)


def _desplegar_todo(pag) -> None:
    """Baja hasta el final (algunas secciones se cargan al verlas) y abre las que estén plegadas."""
    for f in _en_marcos(pag):
        try:
            f.evaluate("""() => { document.querySelectorAll('[aria-expanded="false"]').forEach(b => { try { b.click(); } catch (e) {} });
                                  window.scrollTo(0, document.body.scrollHeight); }""")
        except Exception:
            continue
    pag.wait_for_timeout(1500)


def _hay(pag, patron: str) -> bool:
    for f in [pag.main_frame] + _en_marcos(pag):
        try:
            if re.search(patron, f.inner_text("body", timeout=2000), re.I):
                return True
        except Exception:
            continue
    return False


def _error_inesperado(pag) -> bool:
    pag.wait_for_timeout(1500)
    return _hay(pag, r"Error inesperado\.?\s*Por favor intent")


class _ErrorInesperado(Exception):
    pass


VENCIDA = r"demasiado tiempo sin actividad|ingresar nuevamente su usuario y clave|sesi[oó]n (ha )?expir"


def _si_vencio(pag) -> None:
    """09/12/2026 (captura de Gaby, 04:15): "Ha permanecido demasiado tiempo sin actividad. Para volver a operar necesita
    ingresar nuevamente su usuario y clave." -> SesionPerdida: el robot vuelve a ingresar desde cero y reintenta."""
    for fr in _en_marcos(pag):
        try:
            if re.search(VENCIDA, fr.inner_text("body", timeout=2000), re.I):
                raise arca.SesionPerdida("Sistema Registral: la sesión venció por inactividad (vuelve a ingresar)")
        except arca.SesionPerdida:
            raise
        except Exception:
            continue


def _marco_con(pag, patron: str, espera_s: int = 45, cortar_si_error: bool = False):
    for i in range(espera_s):
        for fr in _en_marcos(pag):
            try:
                t = fr.inner_text("body", timeout=3000)
                if re.search(patron, t, re.I):
                    return fr
                # 08/12/2026 (captura, 218 clientes): el "Error inesperado" de ARCA aparece DESPUÉS del primer control,
                # mientras se espera la sección: se corta la espera para reintentar en vez de agotar los 45 s
                if cortar_si_error and re.search(r"Error inesperado\.?\s*Por favor intent", t, re.I):
                    raise _ErrorInesperado()
            except _ErrorInesperado:
                raise
            except Exception:
                continue
        if cortar_si_error and i % 5 == 4 and _hay(pag, r"Error inesperado\.?\s*Por favor intent"):
            raise _ErrorInesperado()
        pag.wait_for_timeout(1000)
    _si_vencio(pag)
    raise arca.ErrorRobot(f"Sistema Registral: no apareció '{patron}'")


def _guardar_constancia(dest, cuit: str, texto: str) -> str:
    carpeta = os.path.join(DATOS, cuit, "biblioteca", "constancia_arca")
    os.makedirs(carpeta, exist_ok=True)
    base = os.path.join(carpeta, date.today().isoformat())
    with open(base + ".txt", "w", encoding="utf-8") as fh:
        fh.write(texto)
    try:
        dest.pdf(path=base + ".pdf", format="A4", print_background=True)
    except Exception:                     # con navegador visible no hay PDF: queda la imagen
        try:
            dest.screenshot(path=base + ".png", full_page=True)
        except Exception:
            pass
    return base


def _leer_por_constancia(ctx, pag, cuit: str) -> dict:
    """Sistema Registral -> Constancias -> Constancia de inscripción (puede abrir otra pestaña)."""
    _menu(pag, "Constancias", cuit)
    antes = set(ctx.pages)
    hecho = False
    for _ in range(12):
        for fr in _en_marcos(pag):
            try:
                tarjeta = fr.locator("div, section, article, li, tr").filter(
                    has=fr.get_by_text(re.compile(r"Constancia de inscripci[oó]n", re.I)))
                if tarjeta.count():
                    t = tarjeta.last
                    btn = t.get_by_text(re.compile(r"^\s*(INGRESAR|VER|GENERAR|IMPRIMIR|CONSULTAR|DESCARGAR)\s*$", re.I))
                    (btn.first if btn.count() else t.get_by_text(re.compile(r"Constancia de inscripci[oó]n", re.I)).first).click()
                    hecho = True
                    break
            except Exception:
                continue
        if hecho:
            break
        pag.wait_for_timeout(1000)
    if not hecho:
        raise arca.ErrorRobot("Sistema Registral: no aparece 'Constancia de inscripción' en Constancias")
    pag.wait_for_timeout(4000)
    nuevas = [p for p in ctx.pages if p not in antes]
    dest = nuevas[-1] if nuevas else pag
    try:
        dest.wait_for_load_state("domcontentloaded")
        fr = _marco_con(dest, r"CONSTANCIA DE INSCRIPCI[OÓ]N", 30)
        texto = fr.inner_text("body")
        if cuit not in re.sub(r"\D", "", texto):
            # 09/12/2026 (20-95234509-6): con clave de un representante la constancia puede salir del representante;
            # no es un CUIT mal elegido en el portal: se sigue por Datos registrales / RUT, que eligen al representado
            raise arca.ErrorRobot(f"Constancia de inscripción: no muestra el CUIT {arca.cuit_fmt(cuit)}")
        r = leer_constancia(texto)
        if not r["impuestos"] and not r["actividades"]:
            raise arca.ErrorRobot("Constancia de inscripción: no se pudieron leer impuestos ni actividades")
        r["constancia"] = _guardar_constancia(dest, cuit, texto)
        return r
    finally:
        if dest is not pag:
            try:
                dest.close()
            except Exception:
                pass


def _leer_por_rut(ctx, pag, cuit: str) -> dict:
    """Desde el Inicio del Sistema Registral: tarjeta "Registro Único Tributario" -> INGRESAR (puede abrir otra pestaña)."""
    try:
        _menu(pag, "Inicio", cuit)
    except arca.ErrorRobot:
        pag.goto(URL_INDEX.format(cuit), wait_until="domcontentloaded")
        pag.wait_for_timeout(3000)
    antes = set(ctx.pages)
    hecho = False
    for _ in range(15):
        for f in _en_marcos(pag):
            try:
                tarjeta = f.locator("div, section, article").filter(
                    has=f.get_by_text(re.compile(r"Registro [UÚ]nico Tributario", re.I))).filter(
                    has=f.get_by_text(re.compile(r"^\s*INGRESAR\s*$", re.I)))
                if tarjeta.count():
                    tarjeta.last.get_by_text(re.compile(r"^\s*INGRESAR\s*$", re.I)).first.click()
                    hecho = True
                    break
            except Exception:
                continue
        if hecho:
            break
        pag.wait_for_timeout(1000)
    if not hecho:
        raise arca.ErrorRobot("Sistema Registral: tampoco aparece 'Registro Único Tributario' para leer los datos")
    pag.wait_for_timeout(4000)
    nuevas = [p for p in ctx.pages if p not in antes]
    dest = nuevas[-1] if nuevas else pag
    try:
        dest.wait_for_load_state("domcontentloaded")
        fr = _marco_con(dest, r"Impuestos", 45)
        for _ in range(3):                                # baja para que carguen todas las tarjetas
            fr.evaluate("() => window.scrollTo(0, document.body.scrollHeight)")
            dest.wait_for_timeout(800)
        texto = fr.inner_text("body")
        if cuit not in re.sub(r"\D", "", texto[:3000]):
            raise arca.CuitEquivocado(f"Registro Único Tributario: no muestra el CUIT {arca.cuit_fmt(cuit)}")
        r = leer_rut(texto)
        if not r["impuestos"] and not r["actividades"]:
            raise arca.ErrorRobot("Registro Único Tributario: no se pudieron leer impuestos ni actividades")
        return r
    finally:
        if dest is not pag:
            try:
                dest.close()
            except Exception:
                pass


def leer(ctx, portal, cuit: str) -> dict:
    """Datos registrales; si ARCA contesta "Error inesperado" (o no aparece la sección), por el Registro Único Tributario."""
    pag = arca.abrir_servicio(ctx, portal, "sistema_registral")
    try:
        try:
            pag.set_viewport_size({"width": 1440, "height": 900})
        except Exception:
            pass
        _elegir_persona(pag, cuit)
        # 09/12/2026 (Gaby): primero la constancia de inscripción (queda guardada en la Biblioteca del cliente); si no
        # sale, Datos registrales; si no, el Registro Único Tributario; si nada, alerta para revisar a mano
        try:
            return _leer_por_constancia(ctx, pag, cuit)
        except (arca.SesionPerdida, arca.SinRepresentado, arca.ClaveInvalida, arca.RequiereIntervencion):
            raise
        except Exception:
            try:
                _menu(pag, "Inicio", cuit)
            except Exception:
                pass
        try:
            return _leer_consulta(ctx, pag, cuit)
        except (arca.SesionPerdida, arca.SinRepresentado, arca.ClaveInvalida, arca.RequiereIntervencion):
            raise
        except Exception as e:
            try:
                r = _leer_por_rut(ctx, pag, cuit)
                r["aviso"] = f"Datos registrales no anduvo ({str(e)[:120]}): leído del Registro Único Tributario"
                return r
            except (arca.CuitEquivocado, arca.SesionPerdida):
                raise
            except Exception as e2:
                _si_vencio(pag)
                raise arca.ErrorRobot(f"{e} — y el Registro Único Tributario tampoco: {str(e2).splitlines()[0][:150]} "
                                      "(ni la constancia de inscripción): revisar a mano")
    finally:
        pag.close()


def _leer_consulta(ctx, pag, cuit: str) -> dict:
    if True:
        inicio = pag.inner_text("body")
        frc = _menu(pag, "Consulta", cuit)
        _ingresar_datos_registrales(pag, frc)
        # 06/12/2026 (captura de 5 ESES, 193 clientes): en Datos registrales ARCA a veces contesta "Error inesperado.
        # Por favor intentar en otro momento" (no es del robot): se espera y se vuelve a entrar hasta 3 veces; si
        # sigue, queda como falla de la página (se reintenta en la corrida siguiente), no como error del robot.
        for intento in range(3):
            if not _error_inesperado(pag):
                break
            pag.wait_for_timeout(8000 + 7000 * intento)
            try:
                pag.reload(wait_until="domcontentloaded")
                pag.wait_for_timeout(3000)
                if _error_inesperado(pag) or not _hay(pag, r"Impuestos y/o Aportes"):
                    frc = _menu(pag, "Consulta", cuit)
                    _ingresar_datos_registrales(pag, frc)
            except arca.ErrorRobot:
                raise
            except Exception:
                continue
        if _error_inesperado(pag):
            raise arca.ErrorRobot("Sistema Registral: ARCA no respondió los datos registrales ('Error inesperado. "
                                  "Por favor intentar en otro momento'), tampoco al reintentar")
        for intento in range(3):
            try:
                fr = _marco_con(pag, r"Impuestos y/o Aportes", cortar_si_error=True)
                break
            except _ErrorInesperado:
                if intento == 2:
                    raise arca.ErrorRobot("Sistema Registral: ARCA no respondió los datos registrales ('Error inesperado. "
                                          "Por favor intentar en otro momento'), tampoco al reintentar")
                pag.wait_for_timeout(10000 + 10000 * intento)
                try:
                    pag.reload(wait_until="domcontentloaded")
                    pag.wait_for_timeout(3000)
                    frc = _menu(pag, "Consulta", cuit)
                    _ingresar_datos_registrales(pag, frc)
                except arca.ErrorRobot:
                    raise
                except Exception:
                    pass
        texto = fr.inner_text("body")
        if cuit not in re.sub(r"\D", "", texto[:4000]) and cuit not in re.sub(r"\D", "", pag.inner_text("body")[:4000]):
            raise arca.CuitEquivocado(f"Sistema Registral: no muestra el CUIT {arca.cuit_fmt(cuit)}")
        r = {**leer_datos(inicio + "\n" + texto), **leer_secciones(fr.evaluate(JS_SECCIONES))}
        try:                                             # importador / exportador (Registro Aduanero)
            vol = pag.get_by_text(re.compile(r"^\s*VOLVER\s*$", re.I)).locator("visible=true")
            if vol.count():
                vol.first.click()
                pag.wait_for_timeout(1500)
            fr2 = _menu(pag, "Registros Especiales", cuit)
            d = fr2.locator("button, a").filter(has_text=re.compile(r"DESPLEGAR", re.I)).locator("visible=true")
            if d.count():
                d.first.click()
                pag.wait_for_timeout(1000)
            antes = set(ctx.pages)
            fr2.get_by_text(re.compile(r"Consulta de datos Aduaneros", re.I)).first.click()
            pag.wait_for_timeout(3500)
            nuevas = [p for p in ctx.pages if p not in antes]
            dest = nuevas[-1] if nuevas else pag
            dest.wait_for_load_state("domcontentloaded")
            r["aduana"] = leer_aduana(_marco_con(dest, r"Tipo de Operador|Situaci[oó]n en el Sistema Registral|Solvencia econ[oó]mica|Domicilio aduanero electr[oó]nico", 30).inner_text("body"))
            if dest is not pag:
                dest.close()
        except Exception as e:
            r["aduana"] = {"error": str(e).splitlines()[0][:160] if str(e) else type(e).__name__}
        return r


# 09/12/2026 (Gaby): la constancia de inscripción queda en la Biblioteca y se renueva una vez por mes; si un día el
# Sistema Registral no anda, se lee la última constancia guardada (de hasta 40 días) en vez de dejar el error.
DIAS_RENOVAR = 30
DIAS_VALE = 40


def constancia_guardada(cuit: str, dias: int = DIAS_VALE) -> tuple[str, str] | None:
    """(fecha, texto) de la última constancia guardada en la Biblioteca, si tiene a lo sumo `dias` días."""
    import glob
    rutas = sorted(glob.glob(os.path.join(DATOS, cuit, "biblioteca", "constancia_arca", "????-??-??.txt")))
    if not rutas:
        return None
    f = os.path.basename(rutas[-1])[:10]
    try:
        if (date.today() - date.fromisoformat(f)).days > dias:
            return None
        with open(rutas[-1], encoding="utf-8") as fh:
            return f, fh.read()
    except (OSError, ValueError):
        return None


def constancia_pendiente(cuit: str) -> bool:
    """True si no hay constancia guardada del último mes (la corrida especial la va a buscar)."""
    return constancia_guardada(cuit, DIAS_RENOVAR) is None


def pendientes_constancia(cuits: list[str]) -> list[str]:
    """Los que no tienen constancia del último mes; primero aquellos a los que no les anda el Sistema Registral
    (sin datos registrales leídos en el último mes)."""
    import glob

    def sin_datos(c):
        ult = sorted(glob.glob(os.path.join(DATOS, c, "sistema_registral", "????-??-??.json")))
        try:
            return not ult or (date.today() - date.fromisoformat(os.path.basename(ult[-1])[:10])).days > DIAS_RENOVAR
        except ValueError:
            return True
    pend = [c for c in cuits if constancia_pendiente(c)]
    return sorted(pend, key=lambda c: not sin_datos(c))


def _desde_constancia_guardada(cuit: str, error: Exception) -> dict | None:
    g = constancia_guardada(cuit)
    if not g:
        return None
    r = leer_constancia(g[1])
    if not r["impuestos"] and not r["actividades"]:
        return None
    r["constancia"] = os.path.join(DATOS, cuit, "biblioteca", "constancia_arca", g[0])
    r["aviso"] = (f"El Sistema Registral no anduvo hoy ({str(error).splitlines()[0][:120]}): "
                  f"leído de la constancia de inscripción guardada el {g[0]}")
    return r


def paso(cuit: str, estado: dict):
    def fn(ctx, portal):
        hoy = date.today()
        try:
            r = leer(ctx, portal, cuit)
        except (arca.ClaveInvalida, arca.SinRepresentado, arca.SesionPerdida, arca.RequiereIntervencion):
            raise
        except Exception as e:
            r = _desde_constancia_guardada(cuit, e)
            if r is None:
                raise
        r.update(cuit=cuit, fecha=hoy.isoformat())
        r["ficha"] = resumen_ficha(r)
        d = os.path.join(DATOS, cuit, "sistema_registral")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, f"{hoy.isoformat()}.json"), "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=1)
        estado.update(resultado=f"OK ({len(r.get('impuestos') or [])} impuestos, {len(r['ficha'])} datos para la ficha)")
        return "OK"
    return fn


def correr(cuit, periodo, usuario, clave, metodo="Directo", visible=False, **_):
    estado: dict = {}
    arca.ejecutar(usuario, clave, [("sistema_registral", paso(cuit, estado))], os.path.join(DATOS, cuit, "capturas"), visible)
    return {"cuit": cuit, "sistema_registral": estado.get("resultado"), "archivos": {"sistema_registral": {"alertas": []}}}
