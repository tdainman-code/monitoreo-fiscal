"""La factura para ver, imprimir o guardar en PDF (Gaby 08/12/2026: "mejorar la estética de las facturas: otra letra,
colores, el nombre / logo"). Se arma con lo que emitió el robot (número, CAE, vencimiento, total) y la ficha del
contribuyente (diseño: logo, color, letra, nombre de fantasía, domicilio, IIBB, inicio de actividades).
Incluye el QR de ARCA (RG 4892/2020)."""
from __future__ import annotations

import base64
import datetime as dt
import json
import os
import re

from . import qr

TIPO = {"A": 1, "B": 6, "C": 11, "E": 19}
ALIC = {"exento": -1, "0": 0, "10.5": 10.5, "21": 21}
COND_TXT = {"RI": "IVA Responsable Inscripto", "monotributo": "Responsable Monotributo", "exento": "IVA Exento"}
FUENTES = {  # nombre en pantalla: (familia CSS, nombre en Google Fonts o "" si es del sistema)
    "Inter (moderna)": ("'Inter', Arial, sans-serif", "Inter:wght@400;600;700"),
    "Montserrat (geométrica)": ("'Montserrat', Arial, sans-serif", "Montserrat:wght@400;600;700"),
    "Lato (amable)": ("'Lato', Arial, sans-serif", "Lato:wght@400;700"),
    "Source Serif (clásica)": ("'Source Serif 4', Georgia, serif", "Source+Serif+4:wght@400;600;700"),
    "Playfair (elegante)": ("'Playfair Display', Georgia, serif", "Playfair+Display:wght@400;600;700"),
    "Arial (sistema)": ("Arial, Helvetica, sans-serif", ""),
}
MARCA_DEFECTO = {"color": "#1f3a5f", "fuente": "Inter (moderna)", "logo": "", "nombre_fantasia": "", "domicilio": "",
                 "iibb": "", "inicio_actividades": "", "pie": "", "cond_venta": ["Efectivo"]}
# 08/12/2026 (Gaby): «yo siempre le pongo más de una (cuenta corriente, efectivo, transferencia); depende de cada uno»
# Gaby 08/12/2026: «Contado» y «Efectivo» son lo mismo: queda Efectivo.
COND_VENTA = ("Efectivo", "Cuenta corriente", "Transferencia bancaria", "Tarjeta de débito",
              "Tarjeta de crédito", "Cheque", "Otra")


SIGLAS = {"buenos aires": "PBA", "caba": "CABA", "ciudad autónoma de buenos aires": "CABA", "capital federal": "CABA",
          "ciudad de buenos aires": "CABA", "catamarca": "CAT", "córdoba": "CBA", "cordoba": "CBA", "corrientes": "CTES",
          "chaco": "CHA", "chubut": "CHU", "entre ríos": "ER", "entre rios": "ER", "formosa": "FOR", "jujuy": "JUJ",
          "la pampa": "LP", "la rioja": "LR", "mendoza": "MZA", "misiones": "MIS", "neuquén": "NQN", "neuquen": "NQN",
          "río negro": "RN", "rio negro": "RN", "salta": "SAL", "san juan": "SJ", "san luis": "SL", "santa cruz": "SC",
          "santa fe": "SFE", "santiago del estero": "SDE", "tierra del fuego": "TDF", "tucumán": "TUC", "tucuman": "TUC"}


def datos_arca(cuit: str) -> dict:
    """08/12/2026 (Gaby): IIBB, domicilio e inicio de actividades salen solos de lo que bajó el robot.
    IIBB = el CUIT, con «CM» si la ficha dice Convenio Multilateral o la sigla de la jurisdicción si es local."""
    out = {"iibb": "", "domicilio": "", "inicio_actividades": ""}
    try:
        from . import datos as D, usuarios
        ficha = usuarios.datos_cliente(cuit) or {}
        reg = (ficha.get("regimen_iibb") or "").strip()
        jur = (ficha.get("jurisdicciones_iibb") or "").strip()
        if not reg:
            det = D.regimen_detectado(cuit) or D.jurisdicciones_padron(cuit) or {}
            reg, jur = det.get("regimen_iibb", ""), det.get("jurisdicciones_iibb", "")
        if reg.lower().startswith("convenio"):
            out["iibb"] = f"CM {_fmt_cuit(cuit)}"
        elif reg.lower().startswith("local"):
            sig = SIGLAS.get(jur.split(",")[0].strip().lower(), jur.split(",")[0].strip())
            out["iibb"] = f"{sig} {_fmt_cuit(cuit)}".strip()
        elif reg.lower().startswith("exento"):
            out["iibb"] = "Exento"
        r = D.registral(cuit)
        dom = next((d for d in r.get("domicilios") or [] if "FISCAL" in (d.get("tipo") or "").upper()), None) \
            or next(iter(r.get("domicilios") or []), None)
        if dom:
            out["domicilio"] = ", ".join(x for x in (dom.get("direccion"), dom.get("localidad"), dom.get("provincia"))
                                         if x and x.strip()).title().replace(" De ", " de ")
        # inicio de actividades: el primer período de alta de un impuesto en el Sistema Registral, o el alta más vieja
        # del Padrón Web de COMARB
        pers = []
        for i in r.get("impuestos") or []:
            m = re.search(r"(\d{2})/(\d{4})|(\d{4})(\d{2})", str(i.get("periodo") or ""))
            if m:
                pers.append((m[2] or m[3], m[1] or m[4]))
        if pers:
            a, mm = min(pers)
            out["inicio_actividades"] = f"{mm}/{a}"
        else:
            cm = D._leer(D._ultimo(os.path.join(D.DATOS, cuit, "padron_cm", "*.json"))) or {}
            fechas = [x.get("alta") for x in cm.get("actividades") or [] if x.get("alta")]
            if fechas:
                out["inicio_actividades"] = min(fechas, key=lambda f: f[6:] + f[3:5] + f[:2])
    except Exception:
        pass
    return out


def marca(c: dict) -> dict:
    m = {**MARCA_DEFECTO, **(c.get("marca") or {})}
    m["cond_venta"] = list(dict.fromkeys("Efectivo" if x == "Contado" else x for x in (m.get("cond_venta") or ["Efectivo"])))
    if m["fuente"] not in FUENTES:
        m["fuente"] = MARCA_DEFECTO["fuente"]
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", m["color"] or ""):
        m["color"] = MARCA_DEFECTO["color"]
    return m


def guardar_marca(c: dict, form: dict, logo: bytes | None, logo_tipo: str = "") -> str:
    """Actualiza el diseño en la config `c` (no guarda). Devuelve '' o el error."""
    m = marca(c)
    for k in ("nombre_fantasia", "domicilio", "iibb", "inicio_actividades", "pie"):
        if k in form:
            m[k] = str(form.get(k) or "").strip()[:200]
    if re.fullmatch(r"#[0-9a-fA-F]{6}", form.get("color") or ""):
        m["color"] = form["color"]
    if form.get("fuente") in FUENTES:
        m["fuente"] = form["fuente"]
    if "cond_venta_enviada" in form:
        cv = [x for x in (form.get("cond_venta") if isinstance(form.get("cond_venta"), list) else
                          ([form["cond_venta"]] if form.get("cond_venta") else [])) if x in COND_VENTA]
        m["cond_venta"] = cv or ["Efectivo"]
    if form.get("quitar_logo"):
        m["logo"] = ""
    if logo:
        if len(logo) > 400_000:
            return "El logo pesa más de 400 KB: achicalo y volvé a subirlo"
        tipo = {"image/png": "png", "image/jpeg": "jpeg", "image/svg+xml": "svg+xml", "image/webp": "webp"}.get(logo_tipo)
        if not tipo:
            if logo[:8] == b"\x89PNG\r\n\x1a\n":
                tipo = "png"
            elif logo[:3] == b"\xff\xd8\xff":
                tipo = "jpeg"
            else:
                return "El logo tiene que ser PNG o JPG"
        if tipo == "svg+xml" and re.search(rb"<script|on\w+\s*=", logo, re.I):
            return "Ese SVG tiene código: subilo como PNG o JPG"
        m["logo"] = f"data:image/{tipo};base64," + base64.b64encode(logo).decode()
    c["marca"] = m
    return ""


def _fmt_cuit(d: str) -> str:
    d = re.sub(r"\D", "", str(d or ""))
    return f"{d[:2]}-{d[2:10]}-{d[10:]}" if len(d) == 11 else d


def _fecha(iso: str) -> str:
    try:
        return dt.date.fromisoformat(str(iso)[:10]).strftime("%d/%m/%Y")
    except ValueError:
        s = re.sub(r"\D", "", str(iso or ""))
        return f"{s[6:8]}/{s[4:6]}/{s[:4]}" if len(s) == 8 else str(iso or "")


def importes(it: dict, total: float | None = None) -> dict:
    """Neto, IVA y total como los arma el robot (en la B el valor de la ficha es el precio final)."""
    alic = ALIC.get(str(it.get("iva")), 0)
    letra = it["letra"]
    imp = float(it["importe"])
    if letra == "E":                       # 09/12/2026: exportación, sin IVA
        tot = round(imp, 2)
        return {"neto": tot, "iva": 0.0, "total": total or tot, "alic": -1, "exento": 0.0}
    if letra == "C" or alic == -1:
        tot = round(imp, 2)
        return {"neto": tot if letra != "C" else tot, "iva": 0.0, "total": total or tot, "alic": alic,
                "exento": tot if alic == -1 and letra != "C" else 0.0}
    neto = round(imp / (1 + alic / 100), 2) if letra == "B" else round(imp, 2)
    iva = round(neto * alic / 100, 2)
    tot = round(neto + iva, 2) if total is None else float(total)
    return {"neto": neto, "iva": round(tot - neto, 2), "total": tot, "alic": alic, "exento": 0.0}


def url_qr(c: dict, it: dict, r: dict) -> str:
    """https://www.afip.gob.ar/fe/qr/?p=<base64 del JSON> (RG 4892)."""
    d = re.sub(r"\D", "", str(it.get("doc_nro") or ""))
    tdoc = 80 if len(d) == 11 else 96 if d else 99
    nro = int(r.get("nro") or re.sub(r"\D", "", str(r.get("numero", "")))[-8:] or 0)
    j = {"ver": 1, "fecha": str(r.get("fecha") or "")[:10], "cuit": int(c["cuit"]), "ptoVta": int(it["pv"]),
         "tipoCmp": TIPO[it["letra"]], "nroCmp": nro, "importe": float(r.get("total") or 0),
         "moneda": it.get("moneda") or "PES", "ctz": float(r.get("cotiz") or 1), "tipoDocRec": tdoc,
         "nroDocRec": int(d or 0), "tipoCodAut": "E", "codAut": int(re.sub(r"\D", "", str(r.get("cae") or "0")) or 0)}
    return "https://www.afip.gob.ar/fe/qr/?p=" + base64.b64encode(json.dumps(j, separators=(",", ":")).encode()).decode()


def datos(c: dict, lo: dict, it: dict, vista_previa: bool = False) -> dict:
    """Todo lo que necesita la plantilla de la factura."""
    r = it.get("resultado") or {}
    if vista_previa:
        r = {"ok": True, "nro": 1, "numero": f"{it['letra']} {int(it['pv'] or 1):05d}-00000001",
             "cae": "00000000000000", "vto": (dt.date.today() + dt.timedelta(days=10)).strftime("%Y%m%d"),
             "fecha": dt.date.today().isoformat(), "total": None, "cotiz": 1}
    m = marca(c)
    auto = datos_arca(c["cuit"])
    razon = c.get("razon_social") or ""
    if not razon:                    # 08/12/2026 (Tallpir): dado de alta sin razón social → la de la lista de clientes
        try:
            from . import datos as D
            razon = next((x.get("razon_social", "") for x in D.lista_clientes() if x["cuit"] == c["cuit"]), "")
        except Exception:
            razon = ""
    for k in ("iibb", "domicilio", "inicio_actividades"):
        if not m.get(k):
            m[k] = auto.get(k, "")
    imp = importes(it, r.get("total"))
    nro = int(r.get("nro") or 0)
    hasta = it.get("serv_hasta") or lo.get("serv_hasta") or it.get("fecha_serv") or ""
    return {
        "m": m, "fuente_css": FUENTES[m["fuente"]][0], "fuente_google": FUENTES[m["fuente"]][1],
        "letra": it["letra"], "codigo": f"{TIPO[it['letra']]:02d}", "pv": f"{int(it['pv'] or 0):05d}",
        "nro": f"{nro:08d}", "fecha": _fecha(r.get("fecha")), "emisor": razon or c["cuit"],
        "faltan": [x for x, v in (("la razón social", razon), ("el domicilio del punto de venta", m.get("domicilio"))) if not v],
        "cuit": _fmt_cuit(c["cuit"]), "condicion": COND_TXT.get(c.get("condicion"), "IVA Responsable Inscripto"),
        "receptor": it.get("receptor") or "Consumidor final", "doc": _fmt_cuit(it.get("doc_nro")) or "—",
        "tipo_doc": "CUIT" if len(re.sub(r"\D", "", str(it.get("doc_nro") or ""))) == 11 else "DNI" if it.get("doc_nro") else "",
        "cond_receptor": it.get("cond_iva") or "Consumidor Final", "desc": it.get("desc") or "",
        "pais": it.get("pais") or "", "domicilio_ext": it.get("domicilio_ext") or "", "id_fiscal_ext": it.get("id_fiscal_ext") or "",
        "cond_venta": ", ".join(x if x != "Contado" else "Efectivo" for x in (it.get("cond_venta") or m.get("cond_venta") or ["Efectivo"])),
        "serv_desde": _fecha(it.get("fecha_serv")), "serv_hasta": _fecha(hasta), "vto_pago": _fecha(r.get("fecha")),
        "moneda": "USD" if it.get("moneda") == "DOL" else "$", "cotiz": r.get("cotiz") or 1,
        "imp": imp, "cae": r.get("cae") or "", "vto_cae": _fecha(r.get("vto")),
        "qr": qr.svg(url_qr(c, it, {**r, "total": imp["total"]}), modulo=3, margen=2) if r.get("cae") else "",
        "vista_previa": vista_previa,
    }
