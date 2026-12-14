"""F.399/PD: armado de la reimputación de pagos (Gaby, 13/12/2026).

Dos partes, como lo hace el estudio:
  1. El F.399/PD completo (el PDF de ARCA con campos, v.0399pd_26_04, el que mandó Gaby, en plantillas/f399pd.pdf) con los datos del pago
     según el comprobante F.800 (fecha, N° de transacción/tique, banco y sucursal), el RUBRO I (origen: impuesto,
     concepto, subconcepto, período, importe BAJA) y el RUBRO II (hasta 10 destinos, importe ALTA).
  2. Un Excel que explica la reimputación: pago, imputación original (lo que correspondía según la DDJJ), saldo a
     reasignar y a dónde va, más el texto del descargo para pegar en Presentaciones Digitales.
La presentación la hace una persona (Daniela) en Presentaciones Digitales → «Reimputación de pagos - Formulario 399»:
si se mandan muchas juntas, ARCA las rechaza. El sistema solo arma los archivos.

El F.800 se puede leer con el lector con IA (el PDF que da ARCA es una imagen) o cargar a mano.
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import urllib.request

PLANTILLA = os.path.join(os.path.dirname(__file__), "plantillas", "f399pd.pdf")
MAX_DESTINOS = 10
CARACTERES = ("Titular", "Presidente/a", "Gerente/a", "Otro/a responsable")
TOLERANCIA = 0.01
NOMBRES_IMP = {"301": "Aportes SIPA", "302": "Aportes obra social", "312": "ART (Ley 24.557)", "351": "Contribuciones SIPA",
               "352": "Contribuciones obra social", "028": "Seguro de vida obligatorio", "28": "Seguro de vida obligatorio",
               "360": "Contribuciones RENATEA", "270": "Vales alimentarios", "030": "IVA", "30": "IVA",
               "010": "Ganancias sociedades", "011": "Ganancias personas humanas", "217": "SICORE"}


class ErrorF399(ValueError):
    pass


def _n(v) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r"[^\d,.\-]", "", str(v or ""))
    if not s:
        return 0.0
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif s.count(".") > 1:
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return 0.0


def _per(p) -> str:
    """'2025-11', '202511', '2025/11', '11/2025', '20251100' -> '2025/11'."""
    s = str(p or "").strip()
    m = re.fullmatch(r"(\d{1,2})[/-](\d{4})", s)
    if m:
        return f"{m[2]}/{int(m[1]):02d}"
    d = re.sub(r"\D", "", s)
    if len(d) == 4 and d.startswith("20"):              # anual (anticipos de Ganancias, Bienes Personales): AAAA/00
        return f"{d}/00"
    if len(d) >= 6:
        return f"{d[:4]}/{d[4:6]}"
    raise ErrorF399(f"Período inválido: {p!r} (AAAA/MM)")


def _cuit_fmt(c: str) -> str:
    d = re.sub(r"\D", "", c or "")
    return f"{d[:2]}-{d[2:10]}-{d[10:]}" if len(d) == 11 else (c or "")


def _pesos(v: float) -> str:
    return "$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def normalizar(d: dict) -> dict:
    """Controla y deja prolijos los datos. d = {cuit, nombre, firmante, caracter, pago: {fecha, transaccion, obligacion,
    banco, sucursal, importe}, origen: {impuesto, concepto, subconcepto, periodo, anticipo, establecimiento,
    determinado, importe}, destinos: [{impuesto, concepto, subconcepto, periodo, anticipo, establecimiento, importe}]}"""
    cuit = re.sub(r"\D", "", d.get("cuit") or "")
    if len(cuit) != 11:
        raise ErrorF399("Falta el CUIT")
    pago, o = dict(d.get("pago") or {}), dict(d.get("origen") or {})
    if not (pago.get("fecha") and (pago.get("transaccion") or pago.get("obligacion"))):
        raise ErrorF399("Faltan los datos del pago según el F.800: fecha y N° de transacción (tique)")
    pago["importe"] = round(_n(pago.get("importe")), 2)
    for k in ("impuesto", "concepto", "subconcepto"):
        o[k] = re.sub(r"\D", "", str(o.get(k) or ""))
        if not o[k]:
            raise ErrorF399(f"Origen: falta el {k}")
    o["periodo"] = _per(o.get("periodo"))
    o["determinado"] = round(_n(o.get("determinado")), 2)
    o["importe"] = round(_n(o.get("importe")), 2)
    if not o["importe"] and pago["importe"]:
        o["importe"] = round(pago["importe"] - o["determinado"], 2)
    if o["importe"] <= 0:
        raise ErrorF399("El importe a reimputar (BAJA) tiene que ser mayor que cero")
    # 13/12/2026 (Gaby, DINAFER): manda el saldo de libre disponibilidad de Cuentas Tributarias. Puede haber saldo
    # aunque lo pagado sea igual a la DDJJ (pago duplicado, DDJJ rectificada en menos, pago a otro período), así que
    # «pagado − determinado» solo se controla cuando no hay saldo del robot.
    o["saldo"] = round(_n(o.get("saldo")), 2)
    if o["saldo"] > 0:
        if o["importe"] - o["saldo"] > TOLERANCIA:
            raise ErrorF399(f"La BAJA ({_pesos(o['importe'])}) es mayor que el saldo de libre disponibilidad de Cuentas "
                            f"Tributarias ({_pesos(o['saldo'])})")
    elif pago["importe"] and o["determinado"] and o["importe"] - (pago["importe"] - o["determinado"]) > TOLERANCIA:
        raise ErrorF399(f"La BAJA ({_pesos(o['importe'])}) es mayor que lo pagado de más "
                        f"({_pesos(pago['importe'])} pagado − {_pesos(o['determinado'])} de la DDJJ)")
    ds = []
    for x in d.get("destinos") or []:
        if not any(str(x.get(k) or "").strip() for k in ("impuesto", "periodo", "importe")):
            continue
        y = dict(x)
        for k in ("impuesto", "concepto", "subconcepto"):
            y[k] = re.sub(r"\D", "", str(y.get(k) or ""))
        if not (y["impuesto"] and y["concepto"] and y["subconcepto"]):
            raise ErrorF399(f"Destino {len(ds) + 1} ({x.get('impuesto') or '?'} {x.get('periodo') or ''}): concepto y "
                            "subconcepto van en números (DDJJ = 19 y 19; intereses resarcitorios = 19 y 51)")
        y["periodo"] = _per(y.get("periodo"))
        y["importe"] = round(_n(y.get("importe")), 2)
        if y["importe"] <= 0:
            raise ErrorF399(f"Destino {y['impuesto']} {y['periodo']}: falta el importe")
        ds.append(y)
    if not ds:
        raise ErrorF399("Falta al menos un destino (RUBRO II)")
    if len(ds) > MAX_DESTINOS:
        raise ErrorF399(f"El F.399 admite hasta {MAX_DESTINOS} destinos: hacé otro formulario")
    if abs(sum(y["importe"] for y in ds) - o["importe"]) > TOLERANCIA:
        raise ErrorF399(f"Los destinos suman {_pesos(sum(y['importe'] for y in ds))} y la BAJA es {_pesos(o['importe'])}: "
                        "tienen que ser iguales")
    car = d.get("caracter") or "Titular"
    if car not in CARACTERES:
        raise ErrorF399("Carácter: Titular, Presidente/a, Gerente/a u Otro/a responsable")
    nombre = (d.get("nombre") or "").strip().upper()
    return {"cuit": cuit, "nombre": nombre, "firmante": (d.get("firmante") or nombre).strip().upper(), "caracter": car,
            "pago": pago, "origen": o, "destinos": ds}


def descargo(d: dict) -> str:
    """Texto para el campo «Descargo» de la presentación, como el que usa el estudio."""
    p, o = d["pago"], d["origen"]
    a, m = o["periodo"].split("/")
    lineas = ["De nuestra consideración: Por medio de la presente, nos dirigimos a ustedes a fin de solicitar la "
              "reimputación de los saldos a favor correspondientes a los pagos realizados en exceso, detallados a "
              "continuación, de acuerdo al siguiente esquema de reasignación:",
              f"Origen: Pago efectuado el {p['fecha']} (transacción {p.get('transaccion') or p.get('obligacion')})"
              + (f" Monto total abonado: {_pesos(p['importe'])}." if p.get("importe") else "."),
              f"Imputación original: Período {m}/{a}, Ítem {o['impuesto']}-{o['concepto']}-{o['subconcepto']}"
              + (f" {_pesos(o['determinado'])}" if o.get("determinado") else "")
              + f". Saldo a reasignar: {_pesos(o['importe'])}."]
    for y in d["destinos"]:
        a2, m2 = y["periodo"].split("/")
        nom = NOMBRES_IMP.get(y["impuesto"]) or NOMBRES_IMP.get(y["impuesto"].lstrip("0")) or \
            NOMBRES_IMP.get(y["impuesto"].zfill(3)) or f"Impuesto {y['impuesto']}"
        cuando = (f"anticipo {y['anticipo']} del período {a2}" if y.get("anticipo") and m2 == "00"
                  else f"período {a2}" if m2 == "00" else f"período {m2}/{a2}"
                  + (f", cuota/anticipo {y['anticipo']}" if y.get("anticipo") else ""))
        lineas.append(f"Destino: {nom}, {cuando}, ítem {y['impuesto']}-{y['concepto']}-{y['subconcepto']}: "
                      f"{_pesos(y['importe'])}.")
    lineas.append("Se adjuntan el comprobante de pago y el formulario F.399. Saludamos a ustedes atentamente.")
    return "\n".join(lineas)


def _imp_campo(v: float) -> str:
    return f"{v:.2f}"


def campos(d: dict) -> dict:
    p, o = d["pago"], d["origen"]
    c = {"Apellido y Nombre o Denominación": d["nombre"], "orig": _cuit_fmt(d["cuit"]), "Fecha": p["fecha"],
         "Obligacion": p.get("obligacion") or "", "N°Tique": p.get("transaccion") or "",
         "Denom Banco": (p.get("banco") or "").upper(), "Sucursal": p.get("sucursal") or "",
         "Establ.0": o.get("establecimiento") or "", "Impuesto.0": o["impuesto"], "Concepto.0": o["concepto"],
         "Subconcepto.0": o["subconcepto"], "Añoymes.0": o["periodo"], "Anticipo.0": o.get("anticipo") or "",
         "ImporteBAJA.0": _imp_campo(o["importe"]), "Apellido y Nombre DJ": d["firmante"]}
    for i, y in enumerate(d["destinos"]):
        c.update({f"Establ.1.0.0.0.{i}": y.get("establecimiento") or "", f"Impuesto.1.0.0.0.{i}": y["impuesto"],
                  f"Concepto.1.0.0.0.{i}": y["concepto"], f"Subconcepto.1.0.0.0.{i}": y["subconcepto"],
                  f"Añoymes.1.0.0.{i}": y["periodo"], f"Anticipo.1.0.0.{i}": y.get("anticipo") or "",
                  f"ImporteALTA.0.0.0.{i}": _imp_campo(y["importe"])})
    return c


def pdf(d: dict) -> bytes:
    import pypdf
    from pypdf.generic import NameObject
    w = pypdf.PdfWriter(clone_from=pypdf.PdfReader(PLANTILLA))
    w.update_page_form_field_values(w.pages[0], campos(d))
    w.update_page_form_field_values(w.pages[0], {"Desplegable": d["caracter"]})
    for a in w.pages[0].get("/Annots", []):              # la casilla de la declaración jurada
        o = a.get_object()
        if (o.get("/T") or (o.get("/Parent") or {}).get("/T")) == "Check Box1":
            o[NameObject("/AS")] = NameObject("/Yes")
            (o["/Parent"].get_object() if "/Parent" in o and "/T" not in o else o)[NameObject("/V")] = NameObject("/Yes")
    w.set_need_appearances_writer(True)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def excel(d: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    wb = Workbook()
    ws = wb.active
    ws.title = "Reimputación"
    f = Font(name="Arial", size=10)
    b = Font(name="Arial", size=10, bold=True)
    t = Font(name="Arial", size=13, bold=True)
    gris = PatternFill("solid", fgColor="E0E0E0")
    linea = Border(bottom=Side(style="thin", color="999999"))
    pesos = '"$" #,##0.00;-"$" #,##0.00;"-"'
    p, o = d["pago"], d["origen"]
    r = 1

    def fila(vals, fuente=f, fill=None, fmt=None):
        nonlocal r
        for i, v in enumerate(vals, 1):
            c = ws.cell(r, i, v)
            c.font = fuente
            if fill:
                c.fill = fill
            if fmt and ((isinstance(v, (int, float)) and not isinstance(v, bool)) or (isinstance(v, str) and v.startswith("="))):
                c.number_format = pesos
        r += 1
        return r - 1

    ws.cell(r, 1, "Reimputación de pagos — F.399/PD").font = t
    r += 1
    fila([f"{d['nombre']} — CUIT {_cuit_fmt(d['cuit'])}"], b)
    r += 1
    fila(["1. Pago según comprobante (F.800)"], b, gris)
    fila(["Fecha", p["fecha"]])
    fila(["N° de transacción / tique", p.get("transaccion") or ""])
    if p.get("obligacion"):
        fila(["N° de obligación", p["obligacion"]])
    fila(["Banco / sucursal", f"{p.get('banco') or ''} / {p.get('sucursal') or ''}"])
    fila(["Impuesto / concepto / subconcepto", f"{o['impuesto']} - {o['concepto']} - {o['subconcepto']} "
                                              f"({NOMBRES_IMP.get(o['impuesto'], '')})"])
    fila(["Período", o["periodo"]])
    r_pag = fila(["Importe pagado", p["importe"] or None], fmt=True)
    r += 1
    fila(["2. Imputación original y saldo"], b, gris)
    r_det = fila(["Impuesto determinado según DDJJ (lo que correspondía pagar)", o["determinado"] or None], fmt=True)
    r_exc = fila(["Pagado de más", f"=B{r_pag}-B{r_det}" if p["importe"] and o["determinado"] else None], fmt=True)
    if o.get("saldo"):
        r_exc = fila(["Saldo de libre disponibilidad según Cuentas Tributarias", o["saldo"]], fmt=True)
    r_baja = fila(["Saldo a reasignar (BAJA, RUBRO I)", o["importe"]], b, fmt=True)
    r += 1
    fila(["3. Destinos (ALTA, RUBRO II)"], b, gris)
    fila(["Impuesto", "Concepto", "Subconcepto", "Período", "Anticipo/cuota", "Importe ALTA", "Detalle"], b)
    r0 = r
    for y in d["destinos"]:
        fila([y["impuesto"], y["concepto"], y["subconcepto"], y["periodo"], y.get("anticipo") or "", y["importe"],
              NOMBRES_IMP.get(y["impuesto"], "")], fmt=True)
    r_tot = fila(["Total destinos", "", "", "", "", f"=SUM(F{r0}:F{r - 1})"], b, fmt=True)
    fila(["Control: BAJA − destinos (tiene que dar 0)", "", "", "", "", f"=B{r_baja}-F{r_tot}"], fmt=True)
    if p["importe"] and (o["determinado"] or o.get("saldo")):
        fila(["Control: saldo disponible − BAJA (no puede ser negativo)", "", "", "", "", f"=B{r_exc}-B{r_baja}"], fmt=True)
    r += 1
    fila(["4. Texto del descargo (Presentaciones Digitales)"], b, gris)
    c = ws.cell(r, 1, descargo(d))
    c.font = f
    c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=7)
    ws.row_dimensions[r].height = 150
    r += 2
    fila(["Se presenta en Presentaciones Digitales → «Reimputación de pagos - Formulario 399», adjuntando el comprobante de pago (el PDF del VEP o el F.800) "
          "(«Otros», descripción PAGO EN EXCESO) y este F.399/PD. De a pocas por día: si van muchas juntas ARCA las rechaza."])
    for col, ancho in zip("ABCDEFG", (58, 18, 14, 12, 14, 18, 26)):
        ws.column_dimensions[col].width = ancho
    for row in ws.iter_rows(min_row=r0 - 1, max_row=r0 - 1):
        for c in row:
            c.border = linea
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def leer_vep(texto: str) -> dict | None:
    """Comprobante de pago del VEP (DDJJ y Pagos → Consulta de VEP → ⋮ → PDF), que sí trae texto. Gaby 13/12/2026: con
    este PDF alcanza para el trámite (se adjunta con el F.399). Su «Nro. de Transacción» va como N° de tique; no trae
    sucursal (el F.800 de Cuentas Tributarias tiene otro número de transacción y la sucursal)."""
    t = (texto or "").replace("\xa0", " ")
    if "Nro. VEP" not in t or "Comprobante de Pago" not in t:
        return None
    g = lambda pat: (re.search(pat, t) or [None, ""])[1].strip()
    fecha = g(r"Fecha de Pago:\s*(\d{4}-\d{2}-\d{2})")
    imp = re.search(r"\((\d{2,4})\)\s*\$?\s*([\d.,]+)", t)
    return {"cuit": g(r"CUIT:\s*([\d-]+)"), "nombre": "", "vep": g(r"Nro\. VEP:\s*(\d+)"),
            "transaccion": g(r"Nro\. de Transacci[oó]n:\s*(\d+)"),
            "fecha": f"{fecha[8:10]}/{fecha[5:7]}/{fecha[:4]}" if fecha else "",
            "banco": g(r"Debito en cuenta del Banco:\s*([^\n]+)") or g(r"Entidad de Pago:\s*([^\n]+)"), "sucursal": "",
            "impuesto": imp[1] if imp else "", "concepto": g(r"Concepto:\s*(\d+)"), "subconcepto": g(r"Subconcepto:\s*(\d+)"),
            "periodo": g(r"Per[ií]odo:\s*(\d{4}-\d{2})"), "anticipo": "",
            "importe": g(r"IMPORTE PAGADO\s*\$?\s*([\d.,]+)")}


def leer_comprobante_sct(texto: str) -> dict | None:
    """Comprobante de pago de Cuentas Tributarias (F.1931 / F.800 con texto: «Transacción», «Datos Bancarios»).
    Gaby 13/12/2026 (DINAFER): trae el N° de transacción que va como tique, el banco y la SUCURSAL (ojo: la columna
    que sigue, «Tipo de sucursal», no es la sucursal)."""
    t = (texto or "").replace("\xa0", " ")
    if "Transacci" not in t or "Datos Bancarios" not in t:
        return None
    g = lambda pat: (re.search(pat, t, re.S) or [None, ""])[1].strip()
    banco = re.search(r"Datos Bancarios.*?Banco anexo operativo\s*(\d+)\s*-\s*(.+?)\s+(\d+)\s+\d+\s+\d+", t, re.S)
    det = re.search(r"(\d{4}/\d{2})\s+(\d+)\s+(\d{2,4})\s*-.*?(\d+)\s*-\s*[A-ZÁÉÍÓÚ ]+?\s+(\d+)\s*-", t, re.S)
    imp = re.findall(r"\$\s*([\d.]+,\d{2})", t)
    return {"cuit": g(r"CUIT N[º°o]?:?\s*([\d-]+)"), "nombre": g(r"Raz[oó]n Social:\s*([^\n]+)"),
            "transaccion": g(r"Transacci[oó]n:\s*(\d+)"), "fecha": g(r"Fecha de Operaci[oó]n:\s*(\d{2}/\d{2}/\d{4})"),
            "banco": banco[2].strip() if banco else "", "sucursal": banco[3] if banco else "",
            "periodo": det[1] if det else "", "anticipo": (det[2] if det and det[2] != "0" else ""),
            "impuesto": det[3] if det else "", "concepto": det[4] if det else "", "subconcepto": det[5] if det else "",
            "importe": imp[-1] if imp else ""}


def leer_f800(contenido: bytes, clave_archivo: str) -> dict:
    """El comprobante F.800 que da ARCA es un PDF-imagen: lo lee el lector con IA. Devuelve los datos para revisar."""
    es_pdf = contenido[:4] == b"%PDF"
    if es_pdf:                                       # el comprobante del VEP trae texto: se lee sin IA
        try:
            import pypdf
            txt = "\n".join(p.extract_text() or "" for p in pypdf.PdfReader(io.BytesIO(contenido)).pages)
            v = leer_vep(txt) or leer_comprobante_sct(txt)
            if v:
                return v
        except Exception:
            pass
    try:
        clave = open(clave_archivo, encoding="utf-8").read().strip()
    except OSError:
        raise ErrorF399("El lector con IA no está habilitado en el servidor: cargá los datos del F.800 a mano")
    fuente = ({"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                               "data": base64.b64encode(contenido).decode()}} if es_pdf else
              {"type": "image", "source": {"type": "base64", "media_type": "image/png" if contenido[:4] == b"\x89PNG" else "image/jpeg",
                                            "data": base64.b64encode(contenido).decode()}})
    pedido = ("Es un comprobante de pago F.800 de AFIP/ARCA. Devolvé SOLO un JSON con: {\"cuit\": str, \"nombre\": str, "
              "\"transaccion\": str, \"fecha\": \"dd/mm/aaaa\", \"banco\": str (sin el código), \"sucursal\": str, "
              "\"impuesto\": str (código), \"concepto\": str (código), \"subconcepto\": str (código), "
              "\"periodo\": \"AAAA/MM\", \"anticipo\": str, \"importe\": número}. Si no hay un dato, null.")
    cuerpo = {"model": "claude-haiku-5-5", "max_tokens": 1000,
              "messages": [{"role": "user", "content": [fuente, {"type": "text", "text": pedido}]}]}
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(cuerpo).encode(),
                                 headers={"x-api-key": clave, "anthropic-version": "2023-06-01",
                                          "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            dd = json.load(r)
        t = "".join(x.get("text", "") for x in dd.get("content") or [] if x.get("type") == "text")
        j = json.loads(t[t.find("{"): t.rfind("}") + 1])
    except Exception as e:
        raise ErrorF399(f"El lector con IA no pudo leer el F.800 ({e}): cargá los datos a mano")
    return {k: ("" if j.get(k) is None else str(j.get(k))) for k in
            ("cuit", "nombre", "transaccion", "fecha", "banco", "sucursal", "impuesto", "concepto", "subconcepto",
             "periodo", "anticipo", "importe")}


def controlar_comprobante(d: dict, leido: dict) -> list[str]:
    """14/12/2026 (Gaby: «que tome el PDF del pago y lo cargue al ZIP, controlando que los datos sean correctos»).
    Compara lo leído del comprobante (VEP o F.1931) con lo cargado en el formulario. Devuelve las diferencias."""
    dif = []
    if leido.get("cuit") and re.sub(r"\D", "", leido["cuit"]) != d["cuit"]:
        dif.append(f"el comprobante es del CUIT {leido['cuit']}")
    if leido.get("transaccion") and d["pago"].get("transaccion") and leido["transaccion"] != str(d["pago"]["transaccion"]).strip():
        dif.append(f"N° de transacción: el comprobante dice {leido['transaccion']}")
    if leido.get("fecha") and d["pago"].get("fecha") and leido["fecha"] != d["pago"]["fecha"]:
        dif.append(f"fecha: el comprobante dice {leido['fecha']}")
    if leido.get("importe") and d["pago"].get("importe") and abs(_n(leido["importe"]) - d["pago"]["importe"]) > TOLERANCIA:
        dif.append(f"importe pagado: el comprobante dice {_pesos(_n(leido['importe']))}")
    if leido.get("impuesto") and leido["impuesto"].lstrip("0") != d["origen"]["impuesto"].lstrip("0"):
        dif.append(f"impuesto: el comprobante es del {leido['impuesto']}")
    if leido.get("periodo"):
        try:
            if _per(leido["periodo"]) != d["origen"]["periodo"]:
                dif.append(f"período: el comprobante es de {_per(leido['periodo'])}")
        except ErrorF399:
            pass
    return dif


def zip_archivos(d: dict, comprobante: tuple[str, bytes] | None = None) -> tuple[bytes, str]:
    import zipfile
    o = d["origen"]
    base = f"F399_{d['cuit']}_{o['impuesto']}_{o['periodo'].replace('/', '-')}"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        try:
            z.writestr(f"{base}.pdf", pdf(d))
        except ImportError:        # falta pypdf en el servidor: igual salen el Excel y el descargo
            z.writestr(f"{base}_FALTA_EL_PDF.txt", "El servidor todavía no tiene instalado el lector de PDF (pypdf): el "
                                                   "F.399/PD no se pudo completar. Avisar a Tommy. El Excel y el descargo "
                                                   "están en este mismo ZIP.")
        z.writestr(f"{base}_explicacion.xlsx", excel(d))
        z.writestr(f"{base}_descargo.txt", descargo(d))
        if comprobante:                           # el comprobante de pago, para adjuntarlo en la presentación
            ext = os.path.splitext(comprobante[0])[1].lower() or ".pdf"
            z.writestr(f"{base}_comprobante_pago{ext}", comprobante[1])
    return out.getvalue(), base + ".zip"
