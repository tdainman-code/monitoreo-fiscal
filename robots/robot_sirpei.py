"""COMARB · SIFERE Web Consultas · SIRPEI: exención de la percepción de IIBB en las importaciones (importadores).

Pedido de Gaby el 10/12/2026: "hay que entrar todos los meses cuando empieza el mes y tocar el botón de la derecha de cada
jurisdicción (solo para los importadores); eso hace que en casi todas no le hagan percepción en la importación. Hay 3 o
4 jurisdicciones que sale algún cartel que dice que NO (Santa Fe, por ejemplo): esas hay que aprender cuáles son y no
solicitarlo".

Recorrido (capturas de Gaby, 10/12/2026):
  menú DEDUCCIONES -> SIRPEI -> "Alícuotas y coeficientes" (srpEnvio.do?method=detalle)
  "Alícuota y coeficientes del Sistema SIRPEI": Estado del envío de información hacia Aduana/AFIP (Enviado / Pendiente)
  · Condición IIBB (S (Activo) / E (Exento))
  tabla "Alícuotas y coeficientes por Jurisdicción": Jurisdicción | Coeficientes | Alícuota | Factor determinación
  impuesto | botón. El botón dice "Exento / Excluido" donde se le percibe (alícuota > 0) y "Restablecer Alicuota" donde
  ya está exento. Al tocar "Exento / Excluido" el navegador pregunta "Se solicitará la Exención de la Alícuota para la
  Jurisdicción 901 - ... Está seguro?" -> Aceptar -> Estado del envío "Pendiente". Con una sola jurisdicción la tabla
  desaparece y la Condición IIBB pasa a "E (Exento)"; con varias, la jurisdicción queda en 0,00 con "Restablecer
  Alicuota" y aparece en "Novedades en alícuotas" ("Exención por el Contribuyente. Alícuota anterior: ...").

El robot SOLO toca "Exento / Excluido" (nunca "Restablecer Alicuota"), una vez por mes por cliente, y no vuelve a pedir
en las jurisdicciones que alguna vez contestaron que no (quedan en DATOS/_sirpei_rechazos.json). Todo lo que hace queda
anotado en DATOS/<cuit>/sirpei/<AAAA-MM>.json.
"""
from __future__ import annotations

import datetime as dt
import glob
import json
import os
import re

from . import arca, robot_sifere as sf

DATOS = sf.DATOS
RECHAZOS = os.path.join(DATOS, "_sirpei_rechazos.json")
DIAS_DEL_MES = 10          # se pide en los primeros 10 días del mes (si una noche no pudo, sigue la siguiente)
JS_FILAS = """() => [...document.querySelectorAll('tr')].map(r => ({
    celdas: [...r.cells].map(c => c.textContent.replace(/\\s+/g, ' ').trim()),
    boton: (() => { const b = r.querySelector('input[type=button], input[type=submit], button');
                    return b ? (b.value || b.textContent || '').trim() : ''; })() }))"""


def _leer(ruta, defecto):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


def rechazos() -> dict:
    return _leer(RECHAZOS, {})


def es_importador(cuit: str) -> bool:
    """Según los Datos registrales (Registro Aduanero) que leyó el robot de Sistema Registral."""
    for r in sorted(glob.glob(os.path.join(DATOS, cuit, "sistema_registral", "????-??-??.json")), reverse=True):
        ad = (_leer(r, {}) or {}).get("aduana") or {}
        if ad.get("operador"):
            return "IMPORT" in str(ad["operador"]).upper() and "BAJA" not in str(ad.get("estado") or "").upper()
        if ad.get("no_operador"):
            return False
    return False


def hecho(cuit: str, hoy: dt.date | None = None) -> bool:
    hoy = hoy or dt.date.today()
    return os.path.exists(os.path.join(DATOS, cuit, "sirpei", f"{hoy:%Y-%m}.json"))


def pendientes(cuits: list[str], hoy: dt.date | None = None) -> list[str]:
    hoy = hoy or dt.date.today()
    if hoy.day > DIAS_DEL_MES:
        return []
    return [c for c in cuits if es_importador(c) and not hecho(c, hoy)]


def leer_filas(filas: list[dict]) -> list[dict]:
    out = []
    for f in filas:
        c = f.get("celdas") or []
        m = re.match(r"(9\d\d)\s*-", c[0]) if c else None
        if not m or len(c) < 4 or not f.get("boton"):     # sin botón = tabla de "Novedades en alícuotas"
            continue
        try:
            ali = float(c[2].replace(".", "").replace(",", ".")) if c[2] else 0.0
        except ValueError:
            ali = 0.0
        out.append({"jur": m[1], "nombre": c[0], "alicuota": ali, "boton": f.get("boton") or ""})
    return out


def _cartel(texto: str) -> str:
    """El renglón del aviso que muestra COMARB en la página después de apretar el botón (si lo hay)."""
    for r in texto.splitlines():
        r = r.strip()
        if re.search(r"\bno\b|rechaz|no corresponde|no puede|no es posible|error|exclu", r, re.I) and len(r) > 15 \
                and not re.search(r"Exento\s*/\s*Excluido|Restablecer", r, re.I):
            return r
    return ""


def paso(cuit: str, estado: dict, hoy: dt.date | None = None):
    hoy = hoy or dt.date.today()

    def fn(ctx, portal):
        http_comarb: list[str] = []
        ctx.on("request", lambda req: http_comarb.append(req.url) if re.match(r"^http://[^/]*comarb\.gob\.ar", req.url) else None)
        try:
            page = arca.abrir_servicio(ctx, portal, "sifere_consultas")
        except arca.RequiereIntervencion:
            estado["resultado"] = "sin servicio (no está en Convenio Multilateral / SIFERE)"
            return dict(estado)
        page.wait_for_load_state("domcontentloaded")
        sf._pasar_a_https(page, http_comarb)
        sf.elegir_contribuyente(page, cuit, http_comarb)
        base = re.match(r"(https?://[^/]+/siferewebconsultas/)", page.url)
        url = (base[1] if base else "https://app1.comarb.gob.ar/siferewebconsultas/") + "srpEnvio.do?method=detalle"
        dialogos: list[str] = []

        def al_dialogo(d):
            dialogos.append(d.message)
            if re.search(r"Se solicitar[aá] la Exenci[oó]n", d.message, re.I):
                d.accept()
            else:
                d.dismiss()
        page.on("dialog", al_dialogo)
        rech = rechazos()
        hechos, ya, nuevos_rech, errores = [], [], {}, []
        probando = None            # (fila, mensajes del navegador) de la jurisdicción recién pedida, a confirmar
        for _ in range(30):
            sf._navegar(page, lambda: page.goto(url), http_comarb)
            sf._controlar_cuit(page, cuit)
            txt = sf._texto(page)
            filas = leer_filas(page.evaluate(JS_FILAS))
            por_jur = {f["jur"]: f for f in filas}
            if probando:
                f, msgs = probando
                ahora = por_jur.get(f["jur"])
                pidio = any(re.search(r"Se solicitar[aá] la Exenci[oó]n", m, re.I) for m in msgs)
                otro = [m for m in msgs if not re.search(r"Se solicitar[aá] la Exenci[oó]n", m, re.I)]
                quedo = (ahora is None and re.search(r"E\s*\(Exento\)", txt)) or (
                    ahora and (ahora["alicuota"] == 0 or re.search(r"Restablecer", ahora["boton"], re.I)))
                if quedo:
                    hechos.append({"jur": f["jur"], "nombre": f["nombre"], "alicuota_antes": f["alicuota"]})
                elif apreto:
                    # Gaby 10/12/2026: "el cartel que aparece siempre es un NO". Se apretó el botón y no quedó exenta:
                    # esa jurisdicción no se vuelve a pedir (venga el cartel como ventana del navegador o en la página).
                    nuevos_rech[f["jur"]] = (otro[0] if otro else _cartel(txt_click) or "no quedó exenta")[:300]
                else:              # no se pudo apretar el botón (página que no cargó, etc.): se reintenta otra noche
                    errores.append(f["jur"] + " (no se pudo apretar el botón)")
                probando = None
            ya = [f["jur"] for f in filas if re.search(r"Restablecer", f["boton"], re.I)]
            listos = {h["jur"] for h in hechos} | set(nuevos_rech) | {e[:3] for e in errores}
            cand = [f for f in filas if re.search(r"Exento\s*/\s*Excluido", f["boton"], re.I) and f["alicuota"] > 0
                    and f["jur"] not in rech and f["jur"] not in listos]
            if not cand:
                break
            f = cand[0]
            dialogos.clear()
            fila = page.locator("tr").filter(has_text=re.compile(rf"^\s*{f['jur']}\s*-")).filter(
                has=page.locator("input[type=button], input[type=submit], button"))
            boton = fila.first.locator("input[type=button], input[type=submit], button").first
            apreto = False
            try:
                with page.expect_navigation(wait_until="domcontentloaded", timeout=30_000):
                    boton.click(timeout=20_000)
                    apreto = True
            except Exception:
                pass
            arca.pausa(1.5, 2.5)
            txt_click = sf._texto(page)
            probando = (f, list(dialogos))
        if nuevos_rech:
            rech.update({j: {"mensaje": m, "fecha": hoy.isoformat(), "cuit": cuit} for j, m in nuevos_rech.items()})
            with open(RECHAZOS, "w", encoding="utf-8") as fh:
                json.dump(rech, fh, ensure_ascii=False, indent=1)
        carpeta = os.path.join(DATOS, cuit, "sirpei")
        os.makedirs(carpeta, exist_ok=True)
        with open(os.path.join(carpeta, f"{hoy:%Y-%m}{'_con_errores' if errores else ''}.json"), "w", encoding="utf-8") as fh:
            json.dump({"fecha": hoy.isoformat(), "pedidas": hechos, "ya_exentas": ya, "rechazadas": nuevos_rech,
                       "errores": errores,
                       "no_se_piden": sorted(rech)}, fh, ensure_ascii=False, indent=1)
        estado["resultado"] = (f"OK SIRPEI: exención pedida en {len(hechos)} jurisdicción(es)"
                               + (f" ({', '.join(h['jur'] for h in hechos)})" if hechos else "")
                               + (f"; {len(ya)} ya exentas" if ya else "")
                               + (f"; contestaron que no: {', '.join(nuevos_rech)}" if nuevos_rech else "")
                               + (f"; NO QUEDARON (se reintenta): {', '.join(errores)}" if errores else ""))
        page.close()
        return dict(estado)
    return fn


def correr(cuit, periodo, usuario, clave, metodo="Directo", visible=False, **_):
    estado: dict = {}
    arca.ejecutar(usuario, clave, [("sirpei", paso(cuit, estado))], os.path.join(DATOS, cuit, "capturas"), visible)
    return {"cuit": cuit, "sirpei": estado.get("resultado")}
