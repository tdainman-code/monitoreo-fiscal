"""Cruce APOC de 5 años (Gaby, 08/12/2026): "para todos los responsables inscriptos, un cruce entre Portal IVA y APOC de
los últimos 5 años; en un par ya me encontré sorpresas y quiero prevenir una inspección".

Por cliente (responsable inscripto), de a tandas en las noches (después de la diaria), una sola vez:
  1. Libro IVA del Portal IVA de los últimos 60 meses (los períodos ya bajados no se vuelven a bajar).
  2. Comprobantes observados de Nuestra Parte (el robot de APOC de siempre).
  3. Sin ARCA: cada compra del Libro IVA contra la BASE APOC de ARCA ("Descargar listado completo" de
     servicioscf.afip.gob.ar/Facturacion/facturasApocrifas, pública, se baja una vez por semana) y contra los observados.
Riesgo de cada compra a un proveedor de la base APOC:
  ALTO  = la factura es de la fecha en que el proveedor ya figuraba como apócrifo, o después;
  MEDIO = la factura es anterior a su inclusión (se puede defender: fallos por "inoponibilidad temporal");
  y aparte, los observados de Nuestra Parte que quedaron computados (riesgo del cruce de APOC de siempre).
Resultado: DATOS/<cuit>/cruce_apoc/resultado.json y un Excel general en PUBLICO/cruce_apoc/ (se rearma en cada tanda).
No es un pedido de la bandeja: lo corre el cron de la noche (python -m robots.correr cruce_apoc --todos --apoc-pendientes).
"""
from __future__ import annotations

import glob
import io
import json
import os
import re
import urllib.request
import zipfile
from datetime import date, datetime

from . import arca

DATOS = os.environ.get("ROBOTS_DATOS", "/var/lib/robots/datos")
PUBLICO = os.environ.get("ROBOTS_PUBLICO", "/var/lib/robots/publico")
URL_BASE = "https://servicioscf.afip.gob.ar/Facturacion/facturasApocrifas/DownloadFile.aspx"
MESES = 60
_FECHA = re.compile(r"(\d{2})/(\d{2})/(\d{4})")


# ------------------------------------------------------------------ base APOC
def _carpeta_base() -> str:
    d = os.path.join(DATOS, "apoc")
    os.makedirs(d, exist_ok=True)
    return d


def leer_base_texto(texto: str) -> dict:
    """{cuit: {"desde": "AAAA-MM-DD" (la fecha más vieja del renglón = desde cuándo figura), "fechas": [...], "detalle"}}.
    No depende del orden de las columnas: el CUIT son 11 dígitos y las fechas dd/mm/aaaa."""
    out = {}
    for linea in texto.splitlines():
        m = re.search(r"(?<!\d)(\d{2})-?(\d{8})-?(\d)(?!\d)", linea)
        if not m:
            continue
        cuit = "".join(m.groups())
        fechas = sorted(f"{a}-{me}-{d}" for d, me, a in _FECHA.findall(linea))
        det = re.sub(r"\s+", " ", _FECHA.sub("", linea.replace(m.group(0), ""))).strip(" ;,|\t")
        ant = out.get(cuit)
        if ant and ant["desde"] and fechas and ant["desde"] <= fechas[0]:
            continue
        out[cuit] = {"desde": fechas[0] if fechas else "", "fechas": fechas, "detalle": det[:160]}
    return out


def asegurar_base(dias: int = 7) -> dict:
    """Baja el listado completo si el guardado tiene más de `dias` días. Devuelve la base leída."""
    d = _carpeta_base()
    rj = os.path.join(d, "apoc.json")
    try:
        if (datetime.now() - datetime.fromtimestamp(os.path.getmtime(rj))).days < dias:
            with open(rj, encoding="utf-8") as fh:
                return json.load(fh)
    except OSError:
        pass
    req = urllib.request.Request(URL_BASE, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=180) as r:
        crudo = r.read()
    if crudo[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(crudo)) as z:
            texto = "\n".join(z.read(n).decode("latin-1", "replace") for n in z.namelist() if not n.endswith("/"))
    else:
        texto = crudo.decode("latin-1", "replace")
    base = leer_base_texto(texto)
    if len(base) < 100:
        raise arca.ErrorRobot(f"Base APOC: la descarga trajo solo {len(base)} CUIT (¿cambió la página de ARCA?)")
    with open(os.path.join(d, "apoc.csv"), "w", encoding="utf-8") as fh:      # la usa también conciliacion.base_apoc()
        fh.write(texto)
    with open(rj + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(base, fh, ensure_ascii=False)
    os.replace(rj + ".tmp", rj)
    return base


# ------------------------------------------------------------------ cruce (sin ARCA)
def _fecha_iso(f: str) -> str:
    m = _FECHA.search(str(f or ""))
    if m:
        return f"{m[3]}-{m[2]}-{m[1]}"
    m = re.match(r"(\d{4})-?(\d{2})-?(\d{2})", str(f or ""))
    return f"{m[1]}-{m[2]}-{m[3]}" if m else ""


def cruzar(cuit: str, base: dict, hoy: date | None = None) -> dict:
    hoy = hoy or date.today()
    desde_per = f"{hoy.year - 5}-{hoy.month:02d}"
    pers, filas = [], []
    for r in sorted(glob.glob(os.path.join(DATOS, cuit, "libro_iva", "[0-9][0-9][0-9][0-9]-[0-9][0-9].json"))):
        per = os.path.basename(r)[:7]
        if per < desde_per:
            continue
        try:
            with open(r, encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            continue
        pers.append(per)
        for c in d.get("comprobantes_compras") or []:
            b = base.get(str(c.get("cuit") or "").zfill(11))
            if not b:
                continue
            f = _fecha_iso(c.get("fecha")) or f"{per}-01"
            alto = not b["desde"] or f >= b["desde"]
            filas.append({"periodo": per, "fecha": f, "proveedor": c.get("nombre", ""), "cuit_proveedor": c.get("cuit"),
                          "tipo": c.get("tipo"), "punto_venta": c.get("punto_venta"), "numero": c.get("numero"),
                          "neto": round(float(c.get("neto") or 0), 2), "iva": round(float(c.get("iva") or 0), 2),
                          "total": round(float(c.get("total") or 0), 2),
                          "credito_computable": round(float(c.get("credito_computable") or 0), 2),
                          "apoc_desde": b["desde"], "detalle_apoc": b.get("detalle", ""),
                          "riesgo": "ALTO" if alto else "MEDIO",
                          "motivo": ("la factura es posterior a la inclusión del proveedor en la base APOC" if alto and b["desde"] else
                                     "proveedor en la base APOC (sin fecha de inclusión)" if alto else
                                     "factura anterior a la inclusión del proveedor en la base APOC (defendible)")})
    obs = []
    try:                                              # observados de Nuestra Parte, ya cruzados con el Libro IVA
        with open(os.path.join(DATOS, cuit, "conciliacion", "observados_cruce.json"), encoding="utf-8") as fh:
            obs = [o for o in (json.load(fh).get("filas") or []) if o.get("Riesgo")]
    except (OSError, ValueError):
        pass
    alto = [x for x in filas if x["riesgo"] == "ALTO"]
    return {"cuit": cuit, "fecha": hoy.isoformat(), "periodos": pers,
            "cubre": f"{min(pers)} a {max(pers)} ({len(pers)} meses)" if pers else "sin Libro IVA bajado",
            "compras_apoc": filas, "observados": obs,
            "resumen": {"comprobantes": len(filas), "proveedores": len({x["cuit_proveedor"] for x in filas}),
                        "iva_alto": round(sum(x["iva"] for x in alto), 2), "comprobantes_alto": len(alto),
                        "iva_medio": round(sum(x["iva"] for x in filas if x["riesgo"] == "MEDIO"), 2),
                        "observados": len(obs),
                        "observados_alto": sum(1 for o in obs if str(o.get("Riesgo", "")).upper().startswith("ALTO"))}}


def hecho(cuit: str) -> bool:
    return os.path.exists(os.path.join(DATOS, cuit, "cruce_apoc", "resultado.json"))


def pendientes(cuits: list[str]) -> list[str]:
    """Responsables inscriptos sin el cruce; primero los que ya tienen más Libro IVA bajado (salen más rápido)."""
    from .robot_iva_ddjj import es_inscripto
    out = [c for c in cuits if not hecho(c) and es_inscripto(c)]

    def n_liva(c):
        return len(glob.glob(os.path.join(DATOS, c, "libro_iva", "[0-9][0-9][0-9][0-9]-[0-9][0-9].json")))
    return sorted(out, key=lambda c: -n_liva(c))


# ------------------------------------------------------------------ robot (lo llama robots.correr)
def correr(cuit, periodo, usuario, clave, metodo="Directo", visible=False, **_):
    from . import robot_libro_iva, robot_observados
    est_l, est_o, errores = {}, {}, {}
    pers = arca.periodos_ultimos(MESES, periodo)
    r = arca.ejecutar(usuario, clave, [("libro_iva", robot_libro_iva.paso(cuit, pers, est_l)),
                                       ("observados", robot_observados.paso(cuit, est_o))],
                      os.path.join(DATOS, cuit, "capturas"), visible)
    errores.update(r.get("_errores") or {})
    try:                                              # rearma el cruce de observados con el Libro IVA nuevo
        from . import informe
        informe.generar_cliente(cuit, arca.periodos_ultimos(12, periodo))
    except Exception:
        pass
    base = asegurar_base()
    res = cruzar(cuit, base)
    res["errores"] = {k: str(v)[:300] for k, v in errores.items()}
    carpeta = os.path.join(DATOS, cuit, "cruce_apoc")
    os.makedirs(carpeta, exist_ok=True)
    # Si el Libro IVA no se pudo bajar casi nada, no se da por hecho: se reintenta otra noche
    if len(res["periodos"]) >= 6 or "libro_iva" not in errores:
        with open(os.path.join(carpeta, "resultado.json"), "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
    try:
        armar_excel()
    except Exception:
        pass
    s = res["resumen"]
    alertas = ([f"{s['comprobantes_alto']} compra(s) a proveedores de la base APOC posteriores a su inclusión "
                f"(IVA $ {s['iva_alto']:,.2f})"] if s["comprobantes_alto"] else [])
    return {"cuit": cuit, "periodos": {"cruce_apoc": f"{res['cubre']}: {s['comprobantes']} compra(s) a proveedores APOC, "
                                                     f"{s['comprobantes_alto']} de riesgo alto; {s['observados']} observado(s)"},
            "reingresos": r.get("_reingresos", 0), "errores": res["errores"],
            "archivos": {"cruce_apoc": {"alertas": alertas}}}


# ------------------------------------------------------------------ Excel general
def armar_excel() -> str:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    nombres = {}
    try:
        from . import avisos
        nombres = {c: (v or {}).get("razon_social", "") for c, v in avisos.contactos().items()}
    except Exception:
        pass
    res = []
    for r in sorted(glob.glob(os.path.join(DATOS, "*", "cruce_apoc", "resultado.json"))):
        try:
            with open(r, encoding="utf-8") as fh:
                res.append(json.load(fh))
        except (OSError, ValueError):
            continue
    wb = Workbook()
    ws = wb.active
    ws.title = "Resumen"
    cab = ["Cliente", "CUIT", "Libro IVA revisado", "Compras a proveedores APOC", "Proveedores", "Riesgo ALTO (cant.)",
           "IVA riesgo ALTO", "IVA riesgo MEDIO", "Observados ARCA", "Observados riesgo ALTO", "Fecha", "Errores"]
    ws.append(cab)
    res.sort(key=lambda x: (-x["resumen"]["iva_alto"], -x["resumen"]["observados_alto"], -x["resumen"]["comprobantes"]))
    for x in res:
        s = x["resumen"]
        ws.append([nombres.get(x["cuit"], ""), x["cuit"], x["cubre"], s["comprobantes"], s["proveedores"],
                   s["comprobantes_alto"], s["iva_alto"], s["iva_medio"], s["observados"], s["observados_alto"], x["fecha"],
                   "; ".join(f"{k}: {v[:80]}" for k, v in (x.get("errores") or {}).items())])
        if s["comprobantes_alto"] or s["observados_alto"]:
            for c in ws[ws.max_row]:
                c.fill = PatternFill("solid", fgColor="FDE2E2")
    d = wb.create_sheet("Compras a proveedores APOC")
    d.append(["Cliente", "CUIT cliente", "Período", "Fecha", "Proveedor", "CUIT proveedor", "Tipo", "Pto. venta", "Número",
              "Neto", "IVA", "Total", "En base APOC desde", "Riesgo", "Motivo"])
    for x in res:
        for f in sorted(x["compras_apoc"], key=lambda f: (f["riesgo"] != "ALTO", f["fecha"])):
            d.append([nombres.get(x["cuit"], ""), x["cuit"], f["periodo"], f["fecha"], f["proveedor"], f["cuit_proveedor"],
                      f["tipo"], f["punto_venta"], f["numero"], f["neto"], f["iva"], f["total"], f["apoc_desde"],
                      f["riesgo"], f["motivo"]])
    o = wb.create_sheet("Observados por ARCA")
    o.append(["Cliente", "CUIT cliente", "Fecha", "Emisor", "CUIT emisor", "Comprobante", "IVA", "Total", "Riesgo",
              "En Libro IVA"])
    for x in res:
        for f in x["observados"]:
            o.append([nombres.get(x["cuit"], ""), x["cuit"], str(f.get("Fecha") or ""), f.get("Emisor"), f.get("CUIT emisor"),
                      f"{f.get('Comprobante') or ''} {f.get('Pto. venta') or ''}-{f.get('Número') or ''}", f.get("IVA"),
                      f.get("Total"), f.get("Riesgo"), f.get("En Libro IVA")])
    for h in (ws, d, o):
        for c in h[1]:
            c.font = Font(bold=True)
        h.freeze_panes = "A2"
        for col in h.columns:
            h.column_dimensions[col[0].column_letter].width = min(48, max(10, max(len(str(c.value or "")) for c in col) + 2))
    pub = os.path.join(PUBLICO, "cruce_apoc")
    os.makedirs(pub, exist_ok=True)
    try:                                  # la web (grupo robotsweb) tiene que poder entrar
        os.chmod(pub, 0o2750)
    except OSError:
        pass
    ruta = os.path.join(pub, "cruce_apoc_5_anios.xlsx")
    wb.save(ruta + ".tmp.xlsx")
    os.replace(ruta + ".tmp.xlsx", ruta)
    with open(os.path.join(pub, "estado.json"), "w", encoding="utf-8") as fh:
        json.dump({"actualizado": datetime.now().isoformat(timespec="seconds"), "clientes": len(res),
                   "con_riesgo_alto": sum(1 for x in res if x["resumen"]["comprobantes_alto"] or x["resumen"]["observados_alto"]),
                   "iva_alto": round(sum(x["resumen"]["iva_alto"] for x in res), 2)}, fh, ensure_ascii=False)
    return ruta
