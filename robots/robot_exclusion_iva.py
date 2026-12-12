"""ARCA · Certificados de Exclusión de Retenciones y/o Percepciones del IVA (RG 2226) — Gaby 12/12/2026.

Recorrido (capturas de Gaby, 12/12/2026):
  Mis servicios -> "Certificados de Exclusión de Retenciones y/o Percepciones del Impuesto al Valor Agregado"
  (serviciosjava2.afip.gob.ar/setifw/jsp/cnrlva/index.jsp) -> "Seleccione la Empresa" (lista de nombres) ->
  menu_ppal.jsp: CNR IVA · CNR_IMPO (Aduana) · CNR TECNO · CNR PYME -> cada uno: "Imprimir Constancias" ->
  buscarNotificacionesInternetRG17.do?cuit=…&tipoMov=… -> "Certificados Emitidos":
    Cuit | Nombre o razón social | Nº de Solicitud | Nro Certificado | Tipo de Notificación | Fecha de Emisión |
    Fecha Vigencia Desde | Fecha Vigencia Hasta | Fecha de Caducidad | Reimprimir ("Imprimir" abre el PDF)
Solo lee y baja el PDF del certificado vigente (a la Biblioteca). Nunca toca "Ingreso de Solicitud" ni "Desistir".

Guarda DATOS/<cuit>/exclusion_iva/<aaaa-mm-dd>.json y el PDF en DATOS/<cuit>/biblioteca/exclusion_iva/.
Avisos (datos.py): el día 1 del mes en que vence, recordatorio a mitad de mes, y marca a los importadores sin certificado.
"""
from __future__ import annotations

import datetime as dt
import glob
import json
import os
import re

from . import arca

DATOS = os.environ.get("ROBOTS_DATOS", "/var/lib/robots/datos")
arca.SERVICIOS.setdefault("exclusion_iva", r"texto:CERTIFICADOS\s+DE\s+EXCLUSI[OÓ]N\s+DE\s+RETENCIONES")
TIPOS = [("CNR_IVA", r"\(CNR IVA\)"), ("CNR_IMPO", r"\(CNR_IMPO\)|ADUANA"), ("CNR_TECNO", r"\(CNR TECNO\)"),
         ("CNR_PYME", r"\(CNR PYME\)")]
JS_FILAS = """() => [...document.querySelectorAll('tr')].map(r => [...r.cells].map(c => c.innerText.replace(/\\s+/g, ' ').trim()))"""


def _f(t: str) -> str:
    m = re.fullmatch(r"\s*(\d{2})/(\d{2})/(\d{4})\s*", t or "")
    return f"{m[3]}-{m[2]}-{m[1]}" if m else ""


def leer_certificados(filas: list[list[str]], tipo: str) -> list[dict]:
    """Filas de la tabla "Certificados Emitidos"."""
    out = []
    for f in filas or []:
        if len(f) < 8 or not re.fullmatch(r"\d{11}", (f[0] or "").replace("-", "")):
            continue
        if not re.search(r"\d+/\d{4}/\d+", f[3] or ""):
            continue
        out.append({"tipo": tipo, "cuit": f[0].replace("-", ""), "solicitud": f[2], "certificado": f[3], "notificacion": f[4],
                    "emision": _f(f[5]), "desde": _f(f[6]), "hasta": _f(f[7]), "caducidad": _f(f[8]) if len(f) > 8 else ""})
    return out


def vigente(certs: list[dict], hoy: dt.date) -> dict | None:
    """El certificado que cubre hoy (sin caducidad anterior); si hay varios, el que vence último."""
    h = hoy.isoformat()
    ok = [c for c in certs if c["desde"] and c["hasta"] and c["desde"] <= h <= c["hasta"]
          and not (c.get("caducidad") and c["caducidad"] <= h)]
    return max(ok, key=lambda c: c["hasta"]) if ok else None


def ultimo(cuit: str) -> dict | None:
    r = sorted(glob.glob(os.path.join(DATOS, cuit, "exclusion_iva", "????-??-??.json")))
    if not r:
        return None
    try:
        with open(r[-1], encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def pendientes(cuits: list[str], hoy: dt.date | None = None) -> list[str]:
    """Una vez por mes (desde el día 1) a los importadores y a los que tienen o tuvieron certificado; y otra vez desde el
    día 15 a los que se les vence este mes (para ver si ya salió el nuevo)."""
    from . import robot_sirpei
    hoy = hoy or dt.date.today()
    mes = f"{hoy:%Y-%m}"
    out = []
    for c in cuits:
        u = ultimo(c)
        if not u and not robot_sirpei.es_importador(c):
            continue
        if not u or u["fecha"][:7] != mes:
            out.append(c)
        elif hoy.day >= 15 and u["fecha"][8:] < "15" and (u.get("vigente") or {}).get("hasta", "")[:7] == mes:
            out.append(c)
    return out


def paso(cuit: str, estado: dict, hoy: dt.date | None = None):
    hoy = hoy or dt.date.today()

    def fn(ctx, portal):
        page = arca.abrir_servicio(ctx, portal, "exclusion_iva")
        page.wait_for_load_state("domcontentloaded")
        arca.pausa(1.0, 2.0)
        txt = page.inner_text("body")
        if re.search(r"Seleccione la Empresa", txt, re.I):
            # la empresa se elige por el nombre: se busca el renglón que lleve al CUIT del cliente
            nombres = page.locator("a").filter(has_text=re.compile(r"\w")).all()
            elegido = False
            for n in nombres[:60]:
                try:
                    with page.expect_navigation(wait_until="domcontentloaded", timeout=20_000):
                        n.click()
                except Exception:
                    continue
                if cuit in re.sub(r"\D", "", page.inner_text("body")[:2500]):
                    elegido = True
                    break
                page.go_back(wait_until="domcontentloaded")
            if not elegido:
                raise arca.SinRepresentado(f"Exclusión IVA: {arca.cuit_fmt(cuit)} no está entre las empresas de la clave")
        if cuit not in re.sub(r"\D", "", page.inner_text("body")[:2500]):
            raise arca.CuitEquivocado(f"Exclusión IVA: la pantalla no muestra el CUIT {arca.cuit_fmt(cuit)}")
        base = re.match(r"(https?://[^?#]+/cnrlva/)", page.url)
        base = base[1] if base else "https://serviciosjava2.afip.gob.ar/setifw/jsp/cnrlva/"
        certs = []
        for tipo, _ in TIPOS:
            page.goto(f"{base}buscarNotificacionesInternetRG17.do?cuit={cuit}&tipoMov={tipo}", wait_until="domcontentloaded")
            arca.pausa(0.8, 1.5)
            if cuit not in re.sub(r"\D", "", page.inner_text("body")[:3000]):
                continue
            certs += leer_certificados(page.evaluate(JS_FILAS), tipo)
        certs = [c for c in certs if c["cuit"] == cuit]
        v = vigente(certs, hoy)
        archivo = ""
        if v:                                         # el PDF del vigente a la Biblioteca (una vez)
            carpeta = os.path.join(DATOS, cuit, "biblioteca", "exclusion_iva")
            archivo = f"exclusion_iva_{v['certificado'].replace('/', '-')}.pdf"
            if not os.path.exists(os.path.join(carpeta, archivo)):
                try:
                    page.goto(f"{base}buscarNotificacionesInternetRG17.do?cuit={cuit}&tipoMov={v['tipo']}", wait_until="domcontentloaded")
                    fila = page.locator("tr").filter(has_text=v["certificado"]).first
                    with page.expect_popup(timeout=30_000) as pop:
                        fila.locator("input[type=button], input[type=submit], button, a").filter(
                            has_text=re.compile("Imprimir", re.I)).or_(fila.locator("input[value*='Imprimir']")).first.click()
                    pdf = pop.value
                    pdf.wait_for_load_state("domcontentloaded")
                    r = pdf.request.get(pdf.url)
                    if r.ok and r.body()[:4] == b"%PDF":
                        os.makedirs(carpeta, exist_ok=True)
                        with open(os.path.join(carpeta, archivo), "wb") as fh:
                            fh.write(r.body())
                    else:
                        archivo = ""
                    pdf.close()
                except Exception:
                    archivo = ""
        carpeta = os.path.join(DATOS, cuit, "exclusion_iva")
        os.makedirs(carpeta, exist_ok=True)
        res = {"fecha": hoy.isoformat(), "certificados": certs, "vigente": v, "pdf": archivo}
        with open(os.path.join(carpeta, f"{hoy.isoformat()}.json"), "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
        estado["resultado"] = (f"OK exclusión IVA: {v['tipo']} {v['certificado']} vigente hasta {v['hasta']}" if v
                               else f"OK exclusión IVA: sin certificado vigente ({len(certs)} vencido(s))")
        page.close()
        return dict(estado)
    return fn


def correr(cuit, periodo, usuario, clave, metodo="Directo", visible=False, **_):
    estado: dict = {}
    arca.ejecutar(usuario, clave, [("exclusion_iva", paso(cuit, estado))], os.path.join(DATOS, cuit, "capturas"), visible)
    return {"cuit": cuit, "exclusion_iva": estado.get("resultado")}
