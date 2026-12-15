"""Lectura (solo lectura) de lo que dejan los robots. No accede al almacén de claves."""
from __future__ import annotations

import glob
import json
import os
import re
from datetime import date, datetime, timedelta

RAIZ = os.environ.get("ROBOTS_RAIZ", "/var/lib/robots")
DATOS = os.path.join(RAIZ, "datos")
INFORMES = os.path.join(RAIZ, "informes")
PUBLICO = os.path.join(RAIZ, "publico")
REGISTRO = os.path.join(RAIZ, "ejecuciones.jsonl")
CUIT_RE = re.compile(r"^\d{11}$")


def _leer(ruta):
    if not ruta:
        return None
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _ultimo(patron):
    # 21/11/2026: los archivos de trabajo del robot empiezan con "_" (_parcial.json, _lista.json) y NO son una lectura:
    # "_" ordena después de los dígitos y se tomaba _parcial.json como la última deuda histórica (error 500 en la ficha)
    r = sorted(x for x in glob.glob(patron) if not os.path.basename(x).startswith("_"))
    return r[-1] if r else None


def _fecha(v):
    if isinstance(v, str):
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            return date.fromisoformat(v)
        m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", v)
        if m:
            return date(int(m[3]), int(m[2]), int(m[1]))
    return None


def cuit_fmt(c):
    return f"{c[:2]}-{c[2:10]}-{c[10]}" if c and len(c) == 11 else c


def lista_clientes(solo: set | None = None) -> list[dict]:
    """Todos los clientes; con `solo` (CUITs que puede ver un colaborador), únicamente esos."""
    pub = _lista_clientes()
    return pub if solo is None else [c for c in pub if c["cuit"] in solo]


def _lista_clientes() -> list[dict]:
    pub = _leer(os.path.join(PUBLICO, "clientes.json")) or []
    try:                                               # razón social corregida por un admin (20/11/2026)
        from . import usuarios as _u
        corr = _u.razones_corregidas()
        pub = [{**c, "razon_social": corr[c["cuit"]]} if c.get("cuit") in corr else c for c in pub]
    except Exception:
        pass
    vistos = {c["cuit"] for c in pub}
    for d in sorted(glob.glob(os.path.join(DATOS, "*"))):
        c = os.path.basename(d)
        if CUIT_RE.match(c) and c not in vistos:
            pub.append({"cuit": c, "razon_social": ""})
    try:
        from . import claves
        for p in claves.pendientes():
            if p["cuit"] not in {c["cuit"] for c in pub}:
                pub.append({"cuit": p["cuit"], "razon_social": p.get("razon_social") or ""})
        bajas = claves.bajas_pendientes()                  # dados de baja desde la web: desaparecen ya (25/11/2026)
        if bajas:
            pub = [c for c in pub if c["cuit"] not in bajas]
    except Exception:
        pass
    return pub


_FINALIZADA = re.compile(r"finaliz|cerrad|conclu|archiv|cumplid|respondid|resuelt|anulad|sin efecto|baja", re.I)


def _abiertas(filas) -> list:
    """Fiscalizaciones/controles ABIERTOS: filas con columna de estado/situación no finalizada."""
    out = []
    for f in filas or []:
        if not isinstance(f, dict):
            continue
        est = next((str(v) for k, v in f.items() if re.search(r"estado|situaci", str(k), re.I)), "")
        if est.strip() and not _FINALIZADA.search(est):
            out.append(f)
    return out


def rectificativas_iva(cuit: str) -> list[dict]:
    """Última presentación del Libro IVA de cada período (Gaby 26/11/2026): "Libro IVA rectificativa X y la fecha:
    cuándo se rectificó por última vez, para pescar lo viejo si hay una fiscalización y reclaman APOC"."""
    out = []
    for ruta in sorted(glob.glob(os.path.join(DATOS, cuit, "libro_iva", "[0-9][0-9][0-9][0-9]-[0-9][0-9].json")), reverse=True):
        d = _leer(ruta) or {}
        if d.get("secuencia_portal") is None:
            continue
        out.append({"periodo": os.path.basename(ruta)[:7], "secuencia": int(d.get("secuencia_portal") or 0),
                    "secuencia_txt": d.get("secuencia_txt") or "", "fecha": d.get("fecha_presentacion") or ""})
    return out


def _fecha_txt(v) -> str:
    d = _fecha(v)
    return d.strftime("%d/%m/%Y") if d else str(v or "")


def _pesos_txt(x) -> str:
    return f"$ {x or 0:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _cod(t) -> str:
    m = re.match(r"\s*0*(\d+)", str(t or ""))
    return m[1] if m else ""


def _cuota(t) -> str:
    return str(int(re.sub(r"\D", "", str(t)) or 0)) if re.sub(r"\D", "", str(t or "")) else ""


def solo_vencido(scth: dict | None, sct: dict | None) -> dict | None:
    """Deuda histórica (estado de cumplimiento) SOLO con lo vencido (Gaby 26/11/2026: "me pone deuda histórica en
    urgente y son anticipos que aún no vencen"). El estado de cumplimiento no trae el vencimiento ni siempre el número
    de anticipo; la lectura diaria de Cuentas Tributarias sí. Cada renglón se cruza con su ítem de Cuentas Tributarias
    (mismo impuesto y período; por número de anticipo/cuota, o si no lo hay, por importe) y toma su número, su
    vencimiento y si está vencido. Lo que todavía no vence sale de la deuda y se muestra aparte."""
    if not scth or not scth.get("deudas"):
        return scth
    cands: dict[tuple, list] = {}
    for d in (sct or {}).get("deudas") or []:
        cands.setdefault((_cod(d.get("impuesto")), str(d.get("periodo") or "")), []).append(d)
    for v in cands.values():
        v.sort(key=lambda d: str(d.get("vencimiento") or "9"))
    usados = set()
    filas, nv = [], []
    for f in scth["deudas"]:
        lista = cands.get((_cod(f.get("impuesto")), str(f.get("periodo") or ""))) or []
        cu = _cuota(f.get("cuota"))
        libres = [d for d in lista if id(d) not in usados]
        m = None
        if cu:
            m = next((d for d in libres if _cuota(d.get("cuota")) == cu), None)
        if m is None:
            m = next((d for d in libres if abs((d.get("capital") or 0) - (f.get("deuda") or 0)) < 1), None)
        if m is None and not cu and len({_cuota(d.get("cuota")) for d in lista}) == 1 and libres:
            m = libres[0]
        g = dict(f)
        if m is not None:
            usados.add(id(m))
            g["cuota"] = g.get("cuota") or _cuota(m.get("cuota"))
            g["vencimiento"] = str(m.get("vencimiento") or "")[:10]
            if not m.get("vencida"):
                nv.append(g)
                continue
        filas.append(g)
    filas.sort(key=lambda f: (str(f.get("impuesto")), str(f.get("periodo")), f.get("vencimiento") or ""))
    nv.sort(key=lambda f: f.get("vencimiento") or "9")
    por_imp = {}
    for f in filas:
        k = f"{f['impuesto']} - {f['nombre']}"
        por_imp[k] = round(por_imp.get(k, 0.0) + f["deuda"], 2)
    tot = round(sum(f["deuda"] for f in filas), 2)
    ter = round(sum(f["deuda"] for f in filas if f.get("color") == "verde"), 2)
    return {**scth, "deudas": filas, "por_impuesto": por_imp, "deuda_total": tot, "deuda_terceros": ter,
            "deuda_arca": round(tot - ter, 2),
            "deuda_f931_otros": round(sum(f["deuda"] for f in filas if f.get("f931") and f.get("impuesto") not in ("301", "351")), 2),
            "no_vencido": nv, "no_vencido_total": round(sum(f["deuda"] for f in nv), 2)}


def revisiones(cuit: str, cm: dict | None, scth: dict | None, agip: dict | None = None, arba: dict | None = None,
               perc: dict | None = None, ccma: dict | None = None) -> list[dict]:
    """Deuda histórica que el ENCARGADO tiene que revisar y marcar "visto, me ocupo" (Gaby, 17/11/2026):
    Convenio Multilateral (anticipo con saldo a favor del fisco y sin el pago; capital sin actualizar) y la deuda
    del estado de cumplimiento de Cuentas Tributarias. La clave cambia si aparece deuda nueva: vuelve a pedir revisión."""
    try:
        from . import usuarios
        vis = usuarios.vistos(cuit)
    except Exception:
        vis = {}
    out = []
    for j, v in ((cm or {}).get("jurisdicciones") or {}).items():
        imp = [a for a in v.get("anticipos") or [] if a.get("impago") and "reciente" not in a.get("estado", "")]
        if not imp:
            continue
        clave = f"cm:{cuit}:{j}:{imp[-1]['anticipo']}:{len(imp)}"
        out.append({"clave": clave, "tema": "Convenio Multilateral", "id_sec": "iibb",
                    "texto": f"{j} {v.get('nombre', '')}: {len(imp)} anticipo(s) con saldo a favor del fisco sin el pago "
                             f"({imp[0]['anticipo']} a {imp[-1]['anticipo']})",
                    "importe": v.get("deuda") or 0.0, "a_favor": v.get("saldo_contribuyente") or 0.0,
                    "visto": vis.get(clave)})
    if scth and scth.get("deudas"):
        n = len(scth["deudas"])
        clave = f"sct:{cuit}:{round(scth.get('deuda_total') or 0)}:{n}"
        out.append({"clave": clave, "tema": "Cuentas Tributarias", "id_sec": "historica",
                    "texto": f"Estado de cumplimiento: {n} período(s)/concepto(s) con deuda en "
                             f"{len(scth.get('por_impuesto') or {})} impuesto(s)",
                    "importe": scth.get("deuda_total") or 0.0, "a_favor": None, "visto": vis.get(clave)})
    for org, res in (("agip", agip), ("arba", arba)):  # deuda / saldo a favor en AGIP y ARBA (Gaby 20/11/2026)
        for a in (res or {}).get("alertas") or []:
            if not re.match(r"(AGIP|ARBA): (compensar|saldo a favor para recuperar|deuda en juicio)", a.get("tipo", "")):
                continue
            clave = f"{org}:{cuit}:" + re.sub(r"[^\w.:-]", "", (a["tipo"].split(":")[1] + ":" + "".join(re.findall(r"\d", a["texto"]))[:24]))[:58]
            out.append({"clave": clave, "tema": a["tipo"], "id_sec": "historica",
                        "texto": a["texto"], "importe": None, "a_favor": None, "visto": vis.get(clave)})
    try:                                               # IIBB: saldo a favor DDJJ contra organismo (Gaby 15/12/2026)
        from . import saldo_iibb_org
        for a in saldo_iibb_org.avisos(cuit):
            out.append({"clave": a["clave"], "tema": a["tema"], "id_sec": "iibb", "texto": a["texto"],
                        "importe": None, "a_favor": None, "visto": vis.get(a["clave"])})
    except Exception:
        pass
    if scth and scth.get("saldos_recuperar"):          # pagos mal hechos: reimputar con el F.399 (Gaby 19/11/2026)
        sr = scth["saldos_recuperar"]
        clave = f"sld:{cuit}:{round(scth.get('saldos_recuperar_total') or 0)}:{len(sr)}"
        out.append({"clave": clave, "tema": "Saldos a recuperar (F.399)", "id_sec": "historica",
                    "texto": "Pago en demasía, reimputable por F.399: "
                             + "; ".join(f"{x['impuesto']} {x.get('nombre', '')[:22]} {x['periodo'][4:6]}/{x['periodo'][:4]} "
                                         f"{_pesos_txt(x['sld'])}" for x in sr[:6]) + ("…" if len(sr) > 6 else "")
                             + (". Deuda en otros impuestos: " + "; ".join(f"{k} {_pesos_txt(v)}" for k, v in
                                sorted((scth.get("por_impuesto") or {}).items(), key=lambda x: -x[1])[:4] if v)
                                if any((scth.get("por_impuesto") or {}).values()) else ""),
                    "importe": None, "a_favor": scth.get("saldos_recuperar_total") or 0.0, "visto": vis.get(clave)})
    mono = (ccma or {}).get("monotributo") or {}
    al_m = [a for a in (ccma or {}).get("alertas") or [] if a.get("tipo", "").startswith("Monotributo:")]
    if al_m:                                         # monotributo: superó / cerca del tope (Gaby 22/11/2026)
        clave = f"mono:{cuit}:{mono.get('categoria') or 'x'}:{round(mono.get('facturado') or 0)}"
        out.append({"clave": clave, "tema": al_m[0]["tipo"], "id_sec": "ccma", "texto": al_m[0]["texto"],
                    "importe": None, "a_favor": None, "visto": vis.get(clave)})
    if perc and perc.get("sin_comprobante"):         # percepciones sin factura en el Libro IVA (Gaby 21/11/2026)
        sc = perc["sin_comprobante"]
        clave = f"perc:{cuit}:{round(perc.get('total_sin_comprobante') or 0)}:{len(sc)}"
        out.append({"clave": clave, "tema": "Percepciones sin factura en el Libro IVA", "id_sec": "relacion",
                    "texto": f"{len(sc)} percepción(es) por {_pesos_txt(perc.get('total_sin_comprobante') or 0)} de "
                             f"{len({x['agente'] for x in sc})} agente(s): ni el gasto ni el crédito fiscal se computaron; buscar las facturas",
                    "importe": None, "a_favor": None, "visto": vis.get(clave)})
    return out


def sld_iva(scth: dict | None) -> float | None:
    """Saldo de libre disponibilidad de IVA (28/11/2026, columna del tablero): el del último período de IVA del estado
    de cumplimiento de Cuentas Tributarias (lo lee la deuda histórica)."""
    movs = [m for m in (scth or {}).get("movimientos") or [] if str(m.get("impuesto")) == "30"
            and re.fullmatch(r"\d{8}", str(m.get("periodo") or ""))]
    if not movs:
        return None
    ult = max(str(m["periodo"]) for m in movs)
    return round(sum(float(m.get("sld") or 0) for m in movs if str(m["periodo"]) == ult), 2)


F931_COD = {"28", "301", "302", "312", "351", "352", "360"}
ANIOS_PRESCRIPCION = 4


def _prescripto(per: str, hoy: date) -> bool:
    if not re.fullmatch(r"\d{8}", per or ""):
        return False
    a, m = int(per[:4]), int(per[4:6]) or 12
    if not 1 <= m <= 12:
        return False
    fin = date(a + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
    try:
        return fin.replace(year=fin.year + ANIOS_PRESCRIPCION) < hoy
    except ValueError:
        return date(fin.year + ANIOS_PRESCRIPCION, 2, 28) < hoy


def a_favor_detalle(cuit: str, scth: dict | None, hoy: date | None = None) -> dict:
    """Columna "A favor" del tablero (Gaby 28/11/2026): saldo de libre disponibilidad + F.399, sin lo prescripto
    (más de 4 años). Si está la lectura de Compensaciones de Cuentas Tributarias (todos los impuestos, período por
    período), se usa esa y del F.399 solo la seguridad social (que no figura ahí). Si no, SLD de IVA + F.399."""
    hoy = hoy or date.today()
    comp = _leer(_ultimo(os.path.join(DATOS, cuit, "saldos_compensables", "[0-9]*.json")))
    f399 = [f for f in (scth or {}).get("saldos_recuperar") or [] if not _prescripto(str(f.get("periodo")), hoy)]
    if isinstance(comp, dict) and comp.get("impuestos") is not None:
        ss = round(sum(float(f.get("sld") or 0) for f in f399 if str(f.get("impuesto")) in F931_COD), 2)
        return {"sld_iva": None, "sld_comp": comp.get("vigente") or 0.0, "f399": ss,
                "a_favor": round((comp.get("vigente") or 0.0) + ss, 2), "a_favor_prescripto": comp.get("prescripto") or 0.0,
                "a_favor_no_libre": comp.get("vigente_no_libre") or 0.0, "a_favor_al": comp.get("fecha", "")}
    if not scth:
        return {"sld_iva": None, "sld_comp": None, "f399": 0.0, "a_favor": None, "a_favor_prescripto": 0.0, "a_favor_al": ""}
    iva = sld_iva(scth)
    tot = round(sum(float(f.get("sld") or 0) for f in f399), 2)
    return {"sld_iva": iva, "sld_comp": None, "f399": tot, "a_favor": round((iva or 0.0) + tot, 2),
            "a_favor_prescripto": 0.0, "a_favor_al": scth.get("fecha", "")}


def situacion(cuit: str) -> dict:
    """Todo lo último de un cliente + semáforo."""
    base = os.path.join(DATOS, cuit)
    sit = _leer(_ultimo(os.path.join(base, "situacion", "*", "resultado.json"))) or {}
    dfe = _leer(_ultimo(os.path.join(base, "dfe", "*", "resultado.json")))
    corrida = _leer(_ultimo(os.path.join(base, "corrida_todo_*.json")))
    cm = _leer(_ultimo(os.path.join(base, "sifere_deuda", "*.json")))
    arba = _leer(_ultimo(os.path.join(base, "arba_dfe", "[0-9]*", "resultado.json")))
    sct, mf = sit.get("sct"), sit.get("mis_facilidades")
    alertas_sit = list(sit.get("alertas") or [])
    # Gaby 02/12/2026: las DDJJ marcadas "prescripta" no se muestran más como falta de presentación (en ningún lado)
    presc_fuera = []
    try:
        from . import usuarios as _u
        presc = _u.prescriptas(cuit) if sct and sct.get("ddjj_pendientes") else {}
    except Exception:
        presc = {}
    if presc:
        quedan = [d for d in sct["ddjj_pendientes"] if item_ddjj(d) not in presc]
        presc_fuera = [{**d, "item": item_ddjj(d), **presc[item_ddjj(d)]} for d in sct["ddjj_pendientes"] if item_ddjj(d) in presc]
        sct = {**sct, "ddjj_pendientes": quedan}
        nuevas = []
        for a in alertas_sit:
            if str(a.get("tipo", "")).startswith("Falta de presentaci"):
                if not quedan:
                    continue
                a = {**a, "texto": f"{len(quedan)} DDJJ pendientes: " + "; ".join(f"{d.get('impuesto')} {d.get('periodo_txt') or ''}".strip()
                                                                                  for d in quedan[:10])}
            nuevas.append(a)
        alertas_sit = nuevas
    r = {"cuit": cuit, "fecha": sit.get("fecha"), "sct": sct, "mf": mf, "dfe": dfe, "corrida": corrida,
         "alertas": alertas_sit + ((dfe or {}).get("alertas") or []), "ddjj_prescriptas": presc_fuera}
    r["deuda_vencida"] = (sct or {}).get("totales_leidos", {}).get("vencido") if sct else None
    r["ddjj"] = len(sct["ddjj_pendientes"]) if sct else None
    r["ddjj_determinativas"] = ddjj_determinativas((sct or {}).get("ddjj_pendientes"))
    vig = (mf or {}).get("vigentes") or []
    r["planes"] = len(vig) if mf else None
    r["cuotas_impagas"] = sum(sum(1 for c in (p.get("detalle_cuotas") or []) if c.get("situacion") == "Vencida impaga")
                              if p.get("detalle_cuotas") is not None else p["vencidas_impagas"] for p in vig) if mf else None
    r["cuotas_15"] = sum(p["a_vencer_15_dias"] for p in vig) if mf else None
    r["caducos"] = sum(1 for a in (mf or {}).get("alertas", []) if a.get("tipo") == "Plan caduco")
    r["dfe_sin_abrir"] = dfe.get("sin_abrir") if dfe else None
    r["dfe_altas"] = dfe.get("altas_sin_abrir") if dfe else None
    r["errores"] = (corrida or {}).get("errores") or {}
    r["deuda_cm"] = (cm or {}).get("deuda_total") or 0.0
    r["arba_altas"] = len((arba or {}).get("alertas") or [])
    # traído de Radar fiscal (17/11/2026): AGIP, fiscalizaciones y relación débito/crédito
    from . import analisis
    agip = _leer(_ultimo(os.path.join(base, "agip", "[0-9]*", "resultado.json")))
    fisc = _leer(_ultimo(os.path.join(base, "fiscalizaciones", "*.json")))
    r["agip"], r["fisc"] = agip, fisc
    ccma = _leer(_ultimo(os.path.join(base, "ccma", "*.json")))   # autónomos / monotributo (17/11/2026)
    if cuit.startswith("3"):
        ccma = None                                  # sociedad: autónomos / monotributo no corresponde (02/12/2026)
    scth = _leer(_ultimo(os.path.join(base, "sct_historico", "*.json")))   # deuda histórica SCT (17/11/2026)
    perc = _leer(os.path.join(base, "conciliacion", "percepciones.json"))   # percepciones vs Libro IVA (21/11/2026)
    r.update(a_favor_detalle(cuit, scth))
    scth = solo_vencido(scth, sct)
    r["cm"], r["scth"], r["percepciones"] = cm, scth, perc
    r["revisiones"] = revisiones(cuit, cm, scth, agip, arba, perc, ccma)
    r["revisar"] = [x for x in r["revisiones"] if not x["visto"]]
    r["ccma"] = ccma
    r["ccma_impagos"] = len((ccma or {}).get("impagos") or [])
    r["ccma_deuda"] = (ccma or {}).get("deuda_impaga") or 0.0
    r["agip_altas"] = (agip or {}).get("altas_sin_abrir") or 0
    r["agip_deuda"] = ((agip or {}).get("deuda") or {}).get("total") or 0.0
    _cct = (agip or {}).get("cct") or {}                # Nueva Cuenta Corriente Tributaria (20/11/2026)
    if _cct.get("saldo_deudor") is not None:
        r["agip_deuda"] = (_cct.get("saldo_deudor") or 0.0) + (_cct.get("intereses") or 0.0 if _cct.get("nominal") is not None else 0.0)
    # Solo filas con estado abierto (mismo criterio que el robot desde el 17/11; corrige datos ya bajados)
    if fisc:
        fisc = {**fisc, **{k: _abiertas(fisc.get(k) or []) for k in ("en_curso", "siace", "fiscalizacion_electronica")}}
        fisc["alertas"] = [a for a in (fisc.get("alertas") or []) if not (
            (a.get("tipo") == "Fiscalización en curso" and not fisc["en_curso"]) or
            (a.get("tipo") == "Control electrónico (SIACE)" and not fisc["siace"]) or
            (a.get("tipo") == "Fiscalización electrónica" and not fisc["fiscalizacion_electronica"]))]
        r["fisc"] = fisc
    agip_f = _abiertas((agip or {}).get("fiscalizacion") or [])
    r["fiscalizaciones"] = (len((fisc or {}).get("en_curso") or []) + len((fisc or {}).get("siace") or [])
                            + len((fisc or {}).get("fiscalizacion_electronica") or []) + len(agip_f))
    r["ratio"] = analisis.ratio_dc(analisis.iva_mensual(cuit))
    r["alertas"] += ((agip or {}).get("alertas") or []) + ((fisc or {}).get("alertas") or []) + ((ccma or {}).get("alertas") or [])
    _vistos_av = set()                                 # IVA diferido y anticipos: aviso 10 días antes (20/11/2026)
    for d in ((sct or {}).get("deudas") or []) + ((sct or {}).get("vencimientos") or []):
        es_iva = re.match(r"\s*0*30\b|.*\bIVA\b", str(d.get("impuesto") or ""), re.I) and "capital" in d
        es_ant = re.search(r"anticip|\b191\b", f"{d.get('concepto') or ''} {d.get('subconcepto') or ''}", re.I)
        if d.get("vencida") or not (es_iva or es_ant):
            continue
        v = _fecha(str(d.get("vencimiento") or "")[:10])
        k = (str(d.get("impuesto"))[:3], str(d.get("periodo")), str(d.get("cuota")), v)
        if not v or not 0 <= (v - date.today()).days <= 10 or k in _vistos_av:
            continue
        if "capital" in d and not (d.get("total") or d.get("capital")):
            continue
        _vistos_av.add(k)
        imp = d.get("total") or d.get("capital")
        r["alertas"].append({"prioridad": "ALTA", "tipo": "IVA diferido por vencer" if es_iva else "Anticipo por vencer",
                             "texto": (f"IVA {d.get('periodo_txt') or d.get('periodo')}" if es_iva else
                                       f"Anticipo {d.get('cuota') or ''} {d.get('impuesto') or ''} {d.get('periodo_txt') or ''}")
                                      + f" vence el {v:%d/%m/%Y}" + (f" ({_pesos_txt(imp)})" if imp else "")
                                      + ": avisarle al cliente"})
    _fu = _leer(os.path.join(base, "conciliacion", "fuentes.json")) or {}
    r["alertas"] += _fu.get("alertas") or []          # Libro IVA vs Mis Comprobantes (20/11/2026)
    try:                                              # F.931 con personal y sin remuneración leída (19/11/2026)
        from . import asientos
        pend = asientos.f931_pendientes(cuit)
    except Exception:
        pend = []
    r["f931_pendientes"] = pend
    if pend:
        r["alertas"].append({"prioridad": "ALTA", "tipo": "F.931 para completar",
                             "texto": f"{len(pend)} mes(es) con personal sin remuneración leída ("
                                      + ", ".join(f"{x['periodo'][5:]}/{x['periodo'][:4]}" for x in pend[-6:])
                                      + "): el encargado los completa en Asientos contables → Sueldos"})
    r["alertas"] += [{"prioridad": "ALTA", "tipo": f"Deuda histórica para revisar ({x['tema']})",
                      "texto": x["texto"] + f" — {_pesos_txt(x['importe'])} sin actualizar. El encargado tiene que marcarla vista."}
                     if x["importe"] is not None else
                     {"prioridad": "ALTA", "tipo": x["tema"],
                      "texto": x["texto"] + (f" — {_pesos_txt(x['a_favor'])} a recuperar." if x["a_favor"] else "")
                               + " El encargado tiene que marcarla vista."}
                     for x in r["revisar"]]
    r["agente_impago"] = agente_impago(sct, agip, arba)
    if r["agente_impago"]:
        r["alertas"].insert(0, {"prioridad": "URGENTE", "tipo": "Retenciones / percepciones NO depositadas",
                                "texto": "; ".join(f"{x['organismo']} {x['concepto']} {x['periodo']} {_pesos_txt(x['importe'])}".replace("  ", " ")
                                                   for x in r["agente_impago"])
                                         + ". Es plata retenida a terceros: depositar YA (riesgo de apropiación indebida)."})
    if r["ddjj_determinativas"]:
        # misma alerta "Falta de presentación" (así sigue funcionando el descarte), pero URGENTE y marcada
        for a_ in r["alertas"]:
            if str(a_.get("tipo", "")).startswith("Falta de presentaci"):
                a_["prioridad"] = "URGENTE"
                a_["grave"] = ("DDJJ que determina impuesto sin presentar (más grave que los informativos): "
                               + "; ".join(f"{d.get('impuesto')} {d.get('periodo_txt') or ''}".strip() for d in r["ddjj_determinativas"][:6]))
    ratio_mal = r["ratio"]["nivel"] if r["ratio"] and r["ratio"]["meses"] >= 6 else ""
    minima = analisis.REGLAS["deuda_minima"]
    if not sit and not dfe and not agip and not fisc and not ccma:
        r["semaforo"], r["motivo"] = "gris", "Sin datos todavía"
    elif (r["agente_impago"] or r["cuotas_impagas"] or r["ddjj"] or r["dfe_altas"] or r["caducos"] or r["revisar"] or r["arba_altas"]
          or r["agip_altas"] or r["fiscalizaciones"] or r["ccma_impagos"] or ratio_mal == "Crítico"):
        r["semaforo"] = "rojo"
        r["motivo"] = ", ".join(x for x in [
            "RETENCIONES/PERCEPCIONES NO DEPOSITADAS" if r["agente_impago"] else "",
            f"{len(r['ddjj_determinativas'])} DDJJ DETERMINATIVA(S) SIN PRESENTAR" if r["ddjj_determinativas"] else "",
            f"{r['cuotas_impagas']} cuota(s) impaga(s)" if r["cuotas_impagas"] else "",
            (f"{r['ddjj'] - len(r['ddjj_determinativas'])} DDJJ informativa(s) pendiente(s)"
             if r["ddjj"] and r["ddjj"] > len(r["ddjj_determinativas"]) else ""),
            f"{r['dfe_altas']} notificación(es) importante(s) sin abrir" if r["dfe_altas"] else "",
            f"{r['caducos']} plan(es) caduco(s)" if r["caducos"] else "",
            f"{len(r['revisar'])} deuda(s) histórica(s) para que revise el encargado" if r["revisar"] else "",
            f"{r['arba_altas']} aviso(s) de ARBA" if r["arba_altas"] else "",
            f"{r['agip_altas']} aviso(s) de AGIP" if r["agip_altas"] else "",
            f"{r['fiscalizaciones']} fiscalización(es)/control(es) abiertos" if r["fiscalizaciones"] else "",
            f"{r['ccma_impagos']} período(s) de autónomos/monotributo impago(s)" if r["ccma_impagos"] else "",
            f"relación D/C crítica ({r['ratio']['ratio']:.2f})".replace(".", ",") if ratio_mal == "Crítico" else ""] if x)
    elif ((r["deuda_vencida"] or 0) >= minima or r["agip_deuda"] >= minima or r["deuda_cm"] or r["cuotas_15"] or r["errores"]
          or ratio_mal == "Advertencia"):
        r["semaforo"] = "amarillo"
        r["motivo"] = ", ".join(x for x in [
            "deuda vencida" if (r["deuda_vencida"] or 0) >= minima else "",
            "deuda en AGIP" if r["agip_deuda"] >= minima else "",
            "deuda de Convenio (vista por el encargado)" if r["deuda_cm"] and not r["revisar"] else "",
            f"relación D/C baja ({r['ratio']['ratio']:.2f})".replace(".", ",") if ratio_mal == "Advertencia" else "",
            f"{r['cuotas_15']} cuota(s) vencen en 15 días" if r["cuotas_15"] else "",
            "la última corrida tuvo errores" if r["errores"] else ""] if x)
    else:
        r["semaforo"], r["motivo"] = "verde", "Sin novedades"
    return r


def informes(cuit: str) -> list[dict]:
    """Solo el último de cada informe (20/11/2026): si quedó una copia vieja de otra fecha, no se lista."""
    out, vistos = [], set()
    for ruta in sorted(glob.glob(os.path.join(INFORMES, "*", f"*{cuit}*.xlsx")), reverse=True):
        nombre = os.path.basename(ruta)
        if nombre in vistos:
            continue
        vistos.add(nombre)
        carpeta = os.path.basename(os.path.dirname(ruta))
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", carpeta):
            continue
        tipo = ("Relación débito/crédito" if nombre.startswith("relacion_dc") else
                "Situación fiscal" if nombre.startswith("situacion_fiscal") else
                "Conciliación de compras" if nombre.startswith("conciliacion_compras") else
                "Consolidado del grupo" if nombre.startswith("consolidado") else "Informe")
        out.append({"fecha": carpeta, "archivo": nombre, "tipo": tipo, "ruta": f"{carpeta}/{nombre}"})
    return out


def ruta_informe_segura(ruta_rel: str) -> str | None:
    """Solo archivos .xlsx dentro de informes/<AAAA-MM-DD>/ (evita salir de la carpeta)."""
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})/([\w\-\.]+\.xlsx)", ruta_rel or "")
    if not m:
        return None
    ruta = os.path.realpath(os.path.join(INFORMES, m[1], m[2]))
    if not ruta.startswith(os.path.realpath(INFORMES) + os.sep) or not os.path.isfile(ruta):
        return None
    return ruta


def agenda(dias: int = 15, solo: set | None = None) -> list[dict]:
    hoy = date.today()
    lim = hoy + timedelta(days=dias)
    nombres = {c["cuit"]: c.get("razon_social") or "" for c in lista_clientes(solo)}
    out = []
    for cuit, nom in nombres.items():
        s = situacion(cuit)
        for v in (s["sct"] or {}).get("vencimientos", []):
            f = _fecha(v.get("vencimiento"))
            if f and hoy <= f <= lim:
                out.append({"fecha": f, "cuit": cuit, "nombre": nom, "que": f"{v['impuesto']} {v['periodo_txt']}",
                            "detalle": v.get("detalle", ""), "importe": None, "tipo": "vencimiento"})
        for p in (s["mf"] or {}).get("vigentes", []):
            for c in p["detalle_cuotas"]:
                f = _fecha(c.get("venc_1"))
                if c["situacion"] == "Vencida impaga":
                    out.append({"fecha": f, "cuit": cuit, "nombre": nom, "que": f"Plan {p['numero']} cuota {c['cuota']}",
                                "detalle": "Impaga (ARCA)", "importe": c.get("total_2") or c.get("total_1"), "tipo": "impaga"})
                elif c["situacion"] in ("Pendiente de pago", "Vencida sin pago informado"):
                    f2 = _fecha(c.get("venc_2")) or f
                    out.append({"fecha": f2, "cuit": cuit, "nombre": nom, "que": f"Plan {p['numero']} cuota {c['cuota']}",
                                "detalle": "Pendiente de pago (2° vencimiento)" if c.get("venc_2") else "Pendiente de pago",
                                "importe": c.get("total_2") or c.get("total_1"), "tipo": "cuota"})
                elif c["situacion"] == "A vencer" and f and f <= lim:
                    out.append({"fecha": f, "cuit": cuit, "nombre": nom, "que": f"Plan {p['numero']} cuota {c['cuota']}",
                                "detalle": "Débito de cuota", "importe": c.get("total_1"), "tipo": "cuota"})
    out.sort(key=lambda x: (x["tipo"] != "impaga", x["fecha"] or date.min))
    return out


def ultimas_corridas(n: int = 60) -> list[dict]:
    try:
        with open(REGISTRO, encoding="utf-8") as f:
            lineas = f.readlines()[-n:]
    except OSError:
        return []
    out = []
    for l in reversed(lineas):
        try:
            e = json.loads(l)
        except ValueError:
            continue
        e.pop("traza", None)
        e["detalle"] = str(e.get("detalle") or e.get("errores") or "")[:200]
        out.append(e)
    return out


# ---------------------------------------------------------------- ficha por botones (16/11/2026)
def _notificaciones(base: str, dfe: dict | None) -> list[dict]:
    """ARCA (e-ventanilla) + ARBA (Domicilio Fiscal Electrónico) en un solo formato, importantes primero."""
    out = []
    for c in (dfe or {}).get("comunicaciones", []):
        out.append({"origen": "ARCA", "fecha": c.get("fecha"), "organismo": c.get("organismo"), "asunto": c.get("asunto"),
                    "importancia": c.get("importancia"), "para": c.get("para", ""), "motivo": c.get("motivo", ""),
                    "responsable": c.get("responsable", ""),
                    "estado": (f"NOTIFICADA{' DE OFICIO' if c.get('de_oficio') else ''} el {c.get('notificado')} — SIN LEER"
                               if c.get("notificada_sin_leer") else "abierta por el robot (sin importancia)"
                               if c.get("abierta_por_robot") else c.get("notificado") or "SIN ABRIR"),
                    "notificada_sin_leer": bool(c.get("notificada_sin_leer")),
                    "pendiente": not c.get("leida"), "plazo": "", "resumen": ""})
    arba = _leer(_ultimo(os.path.join(base, "arba_dfe", "[0-9]*", "resultado.json")))
    for c in (arba or {}).get("comunicaciones", []):
        out.append({"origen": "ARBA", "fecha": c.get("fecha"), "organismo": "ARBA", "asunto": c.get("asunto"),
                    "importancia": c.get("importancia"), "para": c.get("para", ""), "motivo": c.get("motivo", ""),
                    "responsable": c.get("responsable", ""), "estado": c.get("estado_robot") or f"notificada {c.get('notificado') or ''}",
                    "pendiente": False, "plazo": c.get("plazo") or "", "resumen": c.get("resumen") or ""})
    agip = _leer(_ultimo(os.path.join(base, "agip", "[0-9]*", "resultado.json")))
    for c in (agip or {}).get("comunicaciones", []):
        out.append({"origen": "AGIP", "fecha": c.get("fecha"), "organismo": "AGIP", "asunto": c.get("asunto"),
                    "importancia": c.get("importancia"), "para": "", "motivo": c.get("clasificacion", ""),
                    "responsable": "", "estado": c.get("estado") or ("SIN ABRIR" if not c.get("leida") else ""),
                    "pendiente": not c.get("leida"), "plazo": "", "resumen": c.get("impuesto") or ""})
    orden = {"URGENTE": -1, "ALTA": 0, "Media": 1, "Baja": 2}

    def clave(n):
        f = _fecha((n["fecha"] or "").replace("-", "/")) or date.min
        return (not n.get("notificada_sin_leer"), orden.get(n["importancia"], 1), -f.toordinal())
    for n in out:                                     # prioridad para el tablero (17/11/2026)
        n["prioridad"] = (1 if n.get("notificada_sin_leer") else 2 if n["importancia"] == "ALTA" and n["pendiente"]
                          else 3 if n["importancia"] == "ALTA" else 4 if n["importancia"] == "Media" else 5)
    import hashlib
    for n in out:
        n["id"] = hashlib.sha1(f"{base}|{n['origen']}|{n['fecha']}|{n['asunto']}".encode()).hexdigest()[:16]
    return sorted(out, key=clave), arba


def veps_deuda(cuit: str) -> dict:
    """VEPs de deuda generados desde el sistema (20/11/2026): los ya generados (con su captura) y los pedidos en curso o fallidos."""
    gen = []
    for r in sorted(glob.glob(os.path.join(DATOS, cuit, "vep", "*_deuda_*.json")), reverse=True):
        v = _leer(r)
        if isinstance(v, dict) and v.get("vep"):
            v["archivo"] = os.path.basename(r)[:-5]
            v["captura"] = os.path.exists(r[:-5] + ".png")
            gen.append(v)
    hechos = {str(v["vep"]) for v in gen}
    ped = []
    for p in _leer(os.path.join(PUBLICO, "pedidos_estado.json")) or []:
        if not isinstance(p, dict) or p.get("cuit") != cuit or p.get("robot") != "vep_deuda":
            continue
        m = re.search(r"VEP (\d+)", p.get("detalle") or "")
        if p.get("estado") == "terminado" and m and m[1] in hechos:
            continue                                   # ya figura con todo su detalle
        ped.append(p)
    return {"generados": gen, "pedidos": ped[:10]}


JUR_CM = {"901": "CABA", "902": "Buenos Aires", "903": "Catamarca", "904": "Córdoba", "905": "Corrientes", "906": "Chaco",
          "907": "Chubut", "908": "Entre Ríos", "909": "Formosa", "910": "Jujuy", "911": "La Pampa", "912": "La Rioja",
          "913": "Mendoza", "914": "Misiones", "915": "Neuquén", "916": "Río Negro", "917": "Salta", "918": "San Juan",
          "919": "San Luis", "920": "Santa Cruz", "921": "Santa Fe", "922": "Santiago del Estero", "923": "Tierra del Fuego",
          "924": "Tucumán"}


def regimen_detectado(cuit: str) -> dict | None:
    """Régimen de IIBB que se deduce de lo bajado (25/11/2026): DDJJ en SIFERE = Convenio Multilateral (con las
    jurisdicciones de la última CM03); solo DJ de ARBA = local Buenos Aires. None si no se puede saber."""
    sif = sorted(glob.glob(os.path.join(DATOS, cuit, "sifere", "[0-9][0-9][0-9][0-9]-[0-9][0-9].json")))
    if sif:
        # 08/12/2026 (Excel de Para corregir: 129 "Convenio Multilateral" sin jurisdicciones pidiendo Clave Ciudad): la
        # última DDJJ bajada puede venir sin la tabla de jurisdicciones (mes sin presentar, error): se usa la última
        # que la tenga, y si ninguna, el Padrón Web
        jur = {}
        for r_ in reversed(sif):
            jur = (_leer(r_) or {}).get("jurisdicciones") or {}
            if jur:
                break
        if not jur:
            pad = jurisdicciones_padron(cuit) or {}
            return {"regimen_iibb": "Convenio Multilateral", "jurisdicciones_iibb": pad.get("jurisdicciones_iibb", "")}
        return {"regimen_iibb": "Convenio Multilateral", "jurisdicciones_iibb": ", ".join(JUR_CM.get(j, j) for j in sorted(jur))}
    # 10/12/2026 (Gaby: "¿no deberías leer de la constancia de inscripción y descartar cosas?"): la constancia de ARCA
    # dice el régimen de IIBB (Impuestos provinciales) y las jurisdicciones adheridas; es lo inscripto hoy.
    rc = registral_constancia(cuit)
    if rc:
        return rc
    if glob.glob(os.path.join(DATOS, cuit, "arba", "[0-9][0-9][0-9][0-9]-[0-9][0-9].json")):
        return {"regimen_iibb": "Local", "jurisdicciones_iibb": "Buenos Aires"}
    # 30/11/2026 (Gaby, Vieceli German: inscripto en ARBA, sin CIT cargada no se bajaba la constancia y no se sabía):
    # si el Padrón Web dice que NO está en Convenio Multilateral, es local de la provincia de su domicilio fiscal
    # (Sistema Registral de ARCA). Solo CABA o Buenos Aires, que son las que mira el sistema.
    pcm = _leer(_ultimo(os.path.join(DATOS, cuit, "padron_cm", "*.json"))) or {}
    if pcm.get("en_padron") is False:
        prov = jurisdiccion_domicilio(cuit)
        if prov:
            return {"regimen_iibb": "Local", "jurisdicciones_iibb": prov}
    # 09/12/2026 (Gaby): "cualquier régimen simplificado de IIBB solo puede estar unido al monotributo: le corresponde IIBB
    # solo en la jurisdicción de su domicilio" (Buenos Aires -> ARBA, CABA -> AGIP; nunca la clave de otra)
    mu = monotributo_datos(cuit)                    # 10/12/2026: Monotributo Unificado (credencial / Inicio)
    if mu.get("unificado") and mu.get("unificado_jurisdiccion"):
        return {"regimen_iibb": "Simplificado (monotributo unificado)", "jurisdicciones_iibb": mu["unificado_jurisdiccion"]}
    if es_monotributista(cuit):
        doms = registral(cuit).get("domicilios") or []
        d = next((x for x in doms if re.search(r"fiscal", x.get("tipo") or "", re.I)), doms[0] if doms else None)
        prov = jurisdiccion_domicilio(cuit) or ((d or {}).get("provincia") or "").title()
        if prov:
            return {"regimen_iibb": "Simplificado (monotributo)", "jurisdicciones_iibb": prov}
    return None


def registral_constancia(cuit: str) -> dict | None:
    """Régimen y jurisdicciones de IIBB según la constancia de inscripción leída por el robot de Sistema Registral."""
    r = registral(cuit)
    reg = str(r.get("regimen_iibb") or "")
    if not reg and any(str(i.get("codigo")) == "5900" for i in r.get("impuestos") or []):
        reg = "Convenio Multilateral"
    if not reg:
        return None
    jur = [JUR_CM.get(str(j.get("codigo")), j.get("nombre") or "") for j in r.get("jurisdicciones") or []]
    jur = [j for j in jur if j]
    if not jur and "local" in reg.lower():
        jur = [jurisdiccion_domicilio(cuit)] if jurisdiccion_domicilio(cuit) else []
    if not jur:
        return None
    return {"regimen_iibb": reg, "jurisdicciones_iibb": ", ".join(sorted(set(jur), key=jur.index))}


def motivo_sin_jurisdicciones(cuit: str) -> str:
    """Por qué no se pudieron completar las jurisdicciones de IIBB de la ficha (11/12/2026, para Para corregir)."""
    r = registral(cuit)
    if not r:
        return "sin datos registrales ni constancia bajada todavía"
    if es_monotributista(cuit):
        return "monotributista: falta que el robot lea la credencial de Monotributo"
    if not r.get("regimen_iibb") and not any(str(i.get("codigo")) == "5900" for i in r.get("impuestos") or []):
        return "la constancia / Sistema Registral no dice el régimen de IIBB"
    if not r.get("jurisdicciones"):
        return "la constancia dice el régimen pero no las jurisdicciones"
    return "hay datos pero no se completó la ficha (se completa al abrir el Tablero)"


def monotributo_datos(cuit: str) -> dict:
    """Lo que leyó el robot en el Inicio de Monotributo y en la credencial de pago (F.1520)."""
    return (_leer(_ultimo(os.path.join(DATOS, cuit, "ccma", "*.json"))) or {}).get("monotributo") or {}


def monotributo_unificado(cuit: str) -> bool:
    """Monotributo Unificado (Gaby 10/12/2026): el IIBB simplificado va dentro de la cuota de ARCA."""
    return bool(monotributo_datos(cuit).get("unificado"))


def es_monotributista(cuit: str) -> bool:
    try:
        from . import usuarios as _u
        if re.search(r"monotrib", str((_u.datos_cliente(cuit) or {}).get("condicion_iva") or ""), re.I):
            return True
    except Exception:
        pass
    imp = registral(cuit).get("impuestos") or []
    return any(str(i.get("codigo")) == "20" and re.match(r"ACTIVO", str(i.get("estado") or ""), re.I) for i in imp)


def jurisdicciones_padron(cuit: str) -> dict | None:
    """Jurisdicciones activas del último Padrón Web de Convenio Multilateral leído (o None)."""
    pcm = _leer(_ultimo(os.path.join(DATOS, cuit, "padron_cm", "*.json"))) or {}
    f = pcm.get("ficha") or {}
    return f if f.get("jurisdicciones_iibb") else None


def jurisdiccion_domicilio(cuit: str) -> str:
    """CABA / Buenos Aires según el domicilio fiscal del Sistema Registral ('' si es otra o no se sabe)."""
    doms = registral(cuit).get("domicilios") or []
    d = next((x for x in doms if re.search(r"fiscal", x.get("tipo") or "", re.I)), doms[0] if doms else None)
    p = (d or {}).get("provincia") or ""
    if re.search(r"capital federal|ciudad aut|caba|c\.a\.b\.a", p, re.I):
        return "CABA"
    if re.search(r"buenos aires", p, re.I):
        return "Buenos Aires"
    return ""


def registral(cuit: str) -> dict:
    """Último Sistema Registral leído por el robot (o {})."""
    return _leer(_ultimo(os.path.join(DATOS, cuit, "sistema_registral", "*.json"))) or {}


def apoc_salieron(cuit: str) -> dict:
    """APOC que dejaron de figurar en Nuestra Parte (Gaby 26/11/2026: "si sale en cero, ¿es porque se rectificó o
    porque no tiene? Si es por rectificado, la lista de APOC y la fecha de la rectificativa que devuelve al fisco el
    crédito fiscal indebido"). Se cruza cada uno con el Libro IVA de su período: si ya no está en la DJ vigente, la
    rectificativa (secuencia y fecha de presentación) es la que lo sacó."""
    h = _leer(os.path.join(DATOS, cuit, "observados", "observados_historial.json")) or {}
    out = []
    for c in (h.get("comprobantes") or {}).values():
        if not c.get("dejo_de_figurar") or c.get("nc") or not int(c.get("numero") or 0):
            continue                                    # número 0 = lectura mala de la grilla (08/12/2026)
        per = str(c.get("fecha") or "")[:7]
        liva = _leer(os.path.join(DATOS, cuit, "libro_iva", f"{per}.json")) if per else None
        en_dj = None
        if liva:
            en_dj = any(re.sub(r"\D", "", str(x.get("cuit") or "")) == str(c.get("cuit")) and int(x.get("punto_venta") or 0) == int(c.get("punto_venta") or 0)
                        and int(x.get("numero") or 0) == int(c.get("numero") or 0) for x in liva.get("comprobantes_compras") or [])
        sec = (liva or {}).get("secuencia_portal")
        out.append({**c, "periodo": per, "en_dj_vigente": en_dj,
                    "dj_secuencia": (liva or {}).get("secuencia_txt") or (f"Rectificativa {sec}" if sec else ""),
                    "dj_fecha": (liva or {}).get("fecha_presentacion") or "",
                    "rectificado": en_dj is False and bool(sec)})
    out.sort(key=lambda x: (x["periodo"], x.get("nombre") or ""))
    return {"lista": out, "desde": h.get("desde") or "", "iva": round(sum(x.get("iva") or 0 for x in out), 2)}


def _fecha_txt(v) -> str:
    d = _fecha(str(v or "")[:10])
    return d.strftime("%d/%m/%Y") if d else str(v or "")


# Gaby y Tomás 26/11/2026: lo GRAVE va aparte.
# 1) DDJJ que determinan impuesto sin presentar (IVA, Ganancias, Bienes Personales, F.931, SICORE…) es mucho más grave
#    que un régimen informativo (103 y similares).
# 2) Retenciones / percepciones practicadas y no depositadas, y aportes retenidos al personal: puede ser apropiación
#    indebida (ley penal tributaria), no una deuda común.
INFORMATIVOS = re.compile(r"^\s*0*103\b|INFORMACI[OÓ]N|INFORMATIV", re.I)
AGENTE_ARCA = {"217": "SICORE Ganancias (retenciones)", "767": "SICORE IVA (retenciones / percepciones)",
               "301": "aportes personales retenidos al personal (F.931)", "302": "aportes de obra social retenidos (F.931)"}


def ddjj_determinativas(lista: list[dict]) -> list[dict]:
    return [d for d in lista or [] if not INFORMATIVOS.search(f"{d.get('impuesto') or ''} {d.get('concepto') or ''}")]


def agente_impago(sct: dict | None, agip: dict | None, arba: dict | None) -> list[dict]:
    """Lo que se retuvo o percibió y no se depositó, en ARCA, AGIP y ARBA."""
    out = []
    for d in (sct or {}).get("deudas") or []:
        cod = re.match(r"\s*0*(\d+)", str(d.get("impuesto") or ""))
        cod = cod[1] if cod else ""
        if cod in AGENTE_ARCA and d.get("vencida") and (d.get("total") or 0) > 0 \
                and not re.search(r"INTER", str(d.get("concepto") or ""), re.I):
            out.append({"organismo": "ARCA", "concepto": f"{d.get('impuesto')} — {AGENTE_ARCA[cod]}",
                        "periodo": d.get("periodo_txt") or d.get("periodo"), "importe": d.get("total") or 0.0})
    for i in ((agip or {}).get("cct") or {}).get("impuestos") or []:
        if re.search(r"recaudaci", i.get("impuesto") or "", re.I) and (i.get("adeudado") or 0) > 0:
            out.append({"organismo": "AGIP", "concepto": i["impuesto"], "periodo": "", "importe": i["adeudado"]})
    for i in ((arba or {}).get("cuenta") or {}).get("impuestos") or []:
        if re.search(r"agentes? de recaudaci", i.get("impuesto") or "", re.I) and (i.get("deuda") or 0) > 0:
            out.append({"organismo": "ARBA", "concepto": "Agentes de Recaudación", "periodo": "", "importe": i["deuda"]})
    return out


def tipo_actividad(codigo: str) -> str:
    """Código de actividad (CLAE/NAES de 6 dígitos): servicios desde la división 49 (transporte, gastronomía,
    profesionales, etc.); bienes la producción (01-33) y el comercio (45-47); mixta energía, agua y construcción."""
    c = re.sub(r"\D", "", str(codigo or ""))[:2]
    if not c:
        return ""
    n = int(c)
    return "Servicios" if n >= 49 else "Bienes (comercio)" if 45 <= n <= 47 else "Bienes (producción)" if n <= 33 else "Mixta"


def actividad_principal(cuit: str) -> dict:
    """Actividad principal según la inscripción (Gaby 26/11/2026): Sistema Registral (orden 1) o Padrón Web de COMARB."""
    r = registral(cuit)
    acts = sorted(r.get("actividades") or [], key=lambda a: int(re.sub(r"\D", "", str(a.get("orden") or "")) or 99))
    if not acts:
        cm = _leer(_ultimo(os.path.join(DATOS, cuit, "padron_cm", "*.json"))) or {}
        acts = [a for a in cm.get("actividades") or [] if a.get("tipo") == "Principal" and not a.get("baja")]
    if not acts:
        return {}
    a = acts[0]
    return {"codigo": a.get("codigo", ""), "descripcion": a.get("descripcion", ""), "tipo": tipo_actividad(a.get("codigo"))}


def completar_desde_registral(cuit: str) -> list[str]:
    """Completa en Datos del cliente lo que esté VACÍO con lo del Sistema Registral (nunca pisa lo cargado a mano).
    Devuelve los campos completados."""
    from . import usuarios as _u
    r = registral(cuit)
    nuevos = dict(r.get("ficha") or {})
    cm = _leer(_ultimo(os.path.join(DATOS, cuit, "padron_cm", "*.json"))) or {}
    nuevos.update(cm.get("ficha") or {})                # Padrón Web de COMARB: régimen y jurisdicciones de IIBB
    py = _leer(_ultimo(os.path.join(DATOS, cuit, "pyme", "*.json"))) or {}
    if py.get("iva_diferido") is not None:               # F.1272 PyME: pago diferido del IVA = IVA a 90 días
        nuevos["iva_90_dias"] = "Sí" if py["iva_diferido"] else "No"
    elif py and py.get("tiene_f1272") is False:
        nuevos["iva_90_dias"] = "No"
    ap = actividad_principal(cuit)
    if ap.get("tipo"):
        nuevos["actividad"] = f"{ap['tipo']}: {ap['codigo']} {ap['descripcion']}".strip()
    if not (cm.get("ficha") or {}):                     # constancias de ARBA / AGIP: local si no está en Convenio
        for org in ("arba_constancia", "agip_constancia"):
            ab = _leer(_ultimo(os.path.join(DATOS, cuit, org, "*.json"))) or {}
            for k, v in (ab.get("ficha") or {}).items():
                nuevos.setdefault(k, v)
    if not nuevos:
        return []
    d = _u.datos_cliente(cuit) or {}
    hechos = [k for k, v in nuevos.items() if v and not str(d.get(k) or "").strip()]
    if not hechos:
        return []
    nuevo = {k: v for k, v in d.items() if not k.startswith("_")}
    for k in hechos:
        nuevo[k] = nuevos[k]
    _u.guardar_datos_cliente(cuit, nuevo, f"robot (Sistema Registral {r.get('fecha', '')})")
    return hechos


_ULT_COMPLETAR = [0.0]


def completar_todos(cada_seg: int = 1800) -> int:
    """Completa lo vacío de las fichas de TODOS con lo que bajaron los robots (Sistema Registral, Padrón Web,
    constancias, F.1272). Gaby, 25/11/2026. Se hace como mucho cada media hora."""
    import time
    if time.time() - _ULT_COMPLETAR[0] < cada_seg:
        return 0
    _ULT_COMPLETAR[0] = time.time()
    n = 0
    for c in _lista_clientes():
        try:
            if completar_desde_registral(c["cuit"]):
                n += 1
            completar_regimen(c["cuit"])
        except Exception:
            pass
    return n


def completar_regimen(cuit: str) -> bool:
    """Si en Datos del cliente el régimen de IIBB está vacío y se puede deducir, lo registra (no pisa lo cargado)."""
    from . import usuarios as _u
    d = _u.datos_cliente(cuit) or {}
    reg = (d.get("regimen_iibb") or "").strip()
    if reg:
        # 30/11/2026 (Para corregir: 128 clientes "Convenio Multilateral" sin jurisdicciones, y entonces se les pedía la
        # Clave Ciudad a todos): si el régimen cargado coincide con el detectado y faltan las jurisdicciones, se completan.
        if (d.get("jurisdicciones_iibb") or "").strip():
            return False
        det = regimen_detectado(cuit)
        if not (det or {}).get("jurisdicciones_iibb"):          # 08/12/2026: el detectado podía venir sin jurisdicciones
            det = jurisdicciones_padron(cuit) or det
        if not det or not det.get("jurisdicciones_iibb") or ("convenio" in reg.lower()) != ("convenio" in det["regimen_iibb"].lower()):
            return False
        nuevo = {k: v for k, v in d.items() if not k.startswith("_")}
        nuevo["jurisdicciones_iibb"] = det["jurisdicciones_iibb"]
        _u.guardar_datos_cliente(cuit, nuevo, "robot (detectado)")
        return True
    det = regimen_detectado(cuit)
    if not det:
        return False
    nuevo = {k: v for k, v in d.items() if not k.startswith("_")}
    nuevo["regimen_iibb"] = det["regimen_iibb"]
    if not (nuevo.get("jurisdicciones_iibb") or "").strip():
        nuevo["jurisdicciones_iibb"] = det["jurisdicciones_iibb"]
    _u.guardar_datos_cliente(cuit, nuevo, "robot (detectado)")
    return True


def _periodo_corto(p: str) -> str:
    m = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
    return f"{m[int(p[5:7]) - 1]}-{p[2:4]}" if p and len(p) >= 7 else p


def ficha(cuit: str) -> dict:
    """Situación + todo lo nuevo, y los botones de la ficha (cada uno con un número y un color)."""
    s = situacion(cuit)
    base = os.path.join(DATOS, cuit)
    notif, arba = _notificaciones(base, s["dfe"])
    cm = _leer(_ultimo(os.path.join(base, "sifere_deuda", "*.json")))
    obs = _leer(os.path.join(base, "observados", "observados.json"))
    cat = (_leer(os.path.join(base, "categoria.json")) or {}).get("categoria", "")
    meses_liva = len(glob.glob(os.path.join(base, "libro_iva", "[0-9][0-9][0-9][0-9]-[0-9][0-9].json")))
    hoy = date.today()
    proximos = []
    for v in (s["sct"] or {}).get("vencimientos", []):
        f = _fecha(v.get("vencimiento"))
        if f and hoy <= f <= hoy + timedelta(days=15):
            proximos.append({"fecha": f, "que": f"{v['impuesto']} {v['periodo_txt']}", "detalle": v.get("detalle")})
    inf = informes(cuit)
    organismos = []
    for org, titulo in (("ARCA", "ARCA (e-ventanilla)"), ("ARBA", "ARBA"), ("AGIP", "AGIP")):
        lista = [n for n in notif if n["origen"] == org]
        if not lista:
            continue
        nuevas = [n for n in lista if n["importancia"] == "ALTA" and (n["pendiente"] or "HOY" in n["estado"])]
        altas = [n for n in lista if n["importancia"] == "ALTA"]
        organismos.append({"id": org, "titulo": titulo, "nuevas": len(nuevas), "altas": len(altas), "total": len(lista),
                           "color": "rojo" if nuevas else "amarillo" if altas else "verde"})
    cruce = (_leer(os.path.join(base, "conciliacion", "observados_cruce.json")) or {}).get("filas") or []
    if obs and cruce:                                     # 07/12/2026: cada observado con su cruce y su historia en las DDJJ
        idx = {(str(f.get("CUIT emisor")), int(f.get("Pto. venta") or 0), int(f.get("Número") or 0)): f for f in cruce}
        for o in obs.get("comprobantes") or []:
            f = idx.get((str(o.get("cuit")), int(o.get("punto_venta") or 0), int(o.get("numero") or 0)))
            if f:
                o.update(en_libro=f.get("En Libro IVA"), riesgo=f.get("Riesgo"), historia=f.get("Historia en las DDJJ"),
                         cf=f.get("Crédito fiscal"), cf_fuente=f.get("Fuente del crédito") or "")
                if not o.get("iva") and f.get("IVA"):           # 08/12/2026: la grilla de ARCA puede no traer importes
                    o["iva"] = abs(float(f["IVA"]))
                if not o.get("total") and f.get("Total"):
                    o["total"] = abs(float(f["Total"]))
    s.update(notificaciones=notif, arba_dfe=arba, organismos=organismos, cm=cm, observados=obs, categoria=cat, meses_liva=meses_liva,
             proximos=sorted(proximos, key=lambda x: x["fecha"]), informes_lista=inf)

    def color(rojo, amarillo=False, hay=True):
        return "gris" if not hay else "rojo" if rojo else "amarillo" if amarillo else "verde"
    b = []
    sct, mf = s["sct"], s["mf"]
    # 20/11/2026: "Deuda" muestra solo lo VENCIDO; lo que está por vencer va a su propia pantalla
    deudas_ = (sct or {}).get("deudas") or []
    s["deudas_vencidas"] = [d for d in deudas_ if d.get("vencida") and (d.get("total") or 0) > 0]
    s["deudas_por_vencer"] = [d for d in deudas_ if not d.get("vencida") and (d.get("total") or 0) > 0]
    n_obl = len(s["deudas_vencidas"])
    s["veps_deuda"] = veps_deuda(cuit)
    try:                                    # mail modelo que arma el informe de relación D/C (24/11/2026)
        with open(os.path.join(base, "mail_relacion_dc.txt"), encoding="utf-8") as f_:
            s["mail_cliente"] = f_.read()
    except OSError:
        s["mail_cliente"] = ""
    # 20/11/2026 (Benavidez): si Cuentas Tributarias no se pudo leer, no decir "sin datos" cuando hay deuda conocida
    # por otras consultas (autónomos/monotributo de CCMA, estado de cumplimiento).
    otras = []
    if not sct:
        if s.get("ccma_deuda"):
            otras.append(("autónomos / monotributo impagos", s["ccma_deuda"]))
        if (s.get("scth") or {}).get("deuda_total"):
            otras.append(("estado de cumplimiento", s["scth"]["deuda_total"]))
    valor_deuda = s["deuda_vencida"] if sct else (max(v for _, v in otras) if otras else None)
    b.append({"id": "deuda", "titulo": "Deuda ARCA", "valor": valor_deuda, "pesos": True,
              "sub": (f"{n_obl} obligación(es) vencida(s)" if sct else
                      "Cuentas Tributarias sin leer (la corrida falló) · " + " · ".join(f"{t} {_pesos_txt(v)}" for t, v in otras)
                      if otras else "sin datos (Cuentas Tributarias sin leer)"),
              "color": color((valor_deuda or 0) > 0, hay=bool(sct) or bool(otras)),
              # crédito a recuperar con el F.399 (S.L.D. fuera del IVA), pedido de Gaby 20/11/2026
              "sub2": (f"crédito a recuperar (F.399): {_pesos_txt((s.get('scth') or {}).get('saldos_recuperar_total') or 0)}"
                       if "saldos_recuperar" in (s.get("scth") or {}) else
                       "crédito a recuperar (F.399): se calcula en la próxima corrida de Deuda histórica" if s.get("scth") else
                       "crédito a recuperar (F.399): falta leer el estado de cumplimiento (pedir 'Deuda histórica')")})
    if sct:
        pv = s["deudas_por_vencer"]
        prox = min((d.get("vencimiento") or "" for d in pv if d.get("vencimiento")), default="")
        b.append({"id": "por_vencer", "titulo": "Por vencer", "valor": round(sum(d.get("total") or 0 for d in pv), 2) if pv else 0,
                  "pesos": bool(pv),
                  "sub": (f"{len(pv)} obligación(es) · próxima {_fecha_txt(prox)}" if pv else "nada por vencer en Cuentas Tributarias"),
                  "color": "amarillo" if pv else "verde"})
    b.append({"id": "planes", "titulo": "Planes de pago", "valor": s["planes"],
              "sub": (f"{s['cuotas_impagas'] or 0} cuotas impagas · {s['caducos']} caducos · {s['cuotas_15'] or 0} vencen en 15 días"
                      if mf else "sin datos"),
              "color": color(bool(s["cuotas_impagas"] or s["caducos"]), bool(s["cuotas_15"]), hay=bool(mf))})
    b.append({"id": "vencimientos", "titulo": "Vencimientos", "valor": len(proximos), "sub": "en los próximos 15 días",
              "color": color(False, bool(proximos), hay=bool(sct))})
    b.append({"id": "ddjj", "titulo": "DDJJ / faltas de presentación", "valor": s["ddjj"], "sub": "pendientes",
              "color": color(bool(s["ddjj"]), hay=bool(sct))})
    imp = [n for n in notif if n["importancia"] == "ALTA" and (n["pendiente"] or "HOY" in n["estado"])]
    altas = [n for n in notif if n["importancia"] == "ALTA"]
    b.append({"id": "notificaciones", "titulo": "Notificaciones", "valor": len(imp),
              "sub": f"importantes nuevas · {len(altas)} importantes en total · ARCA, ARBA y AGIP",
              "color": color(bool(imp), bool(altas), hay=bool(notif))})
    if cm or arba:
        jur = (cm or {}).get("jurisdicciones") or {}
        b.append({"id": "iibb", "titulo": "Ingresos Brutos", "valor": (cm or {}).get("deuda_total"), "pesos": True,
                  "sub": (f"Convenio: {sum(1 for v in jur.values() if v['deuda'])} jurisdicción(es) con deuda"
                          if cm else "ARBA"),
                  "color": "rojo" if any(x["tema"] == "Convenio Multilateral" for x in s["revisar"])
                           else "amarillo" if (cm or {}).get("deuda_total") else color(False, hay=bool(cm))})
    s["apoc_salieron"] = apoc_salieron(cuit)
    s["rectificativas_iva"] = rectificativas_iva(cuit)
    if meses_liva or obs:
        n_obs = len((obs or {}).get("comprobantes") or [])
        _sal = s["apoc_salieron"]["lista"]
        b.append({"id": "compras", "titulo": "Compras y APOC", "valor": n_obs if obs else None,
                  "sub": ("comprobantes observados por ARCA" if obs else "conciliación con el Libro IVA")
                         + (f" · {len(_sal)} dejaron de figurar ({sum(1 for x in _sal if x['rectificado'])} rectificados)" if _sal
                            else " · nunca tuvo observados desde " + _fecha_txt(s["apoc_salieron"]["desde"]) if obs and not n_obs and s["apoc_salieron"]["desde"] else ""),
                  "color": color(False, bool(n_obs), hay=True) if obs else "gris",
                  "sub2": resumen_riesgo_apoc((obs or {}).get("comprobantes") or []) + _linea_base_apoc(cuit)})
    from . import analisis
    iva = analisis.iva_mensual(cuit)
    s["iva"], s["proyeccion"] = iva, analisis.proyectar_iva(iva)
    s["iva_en_curso"] = analisis.iva_en_curso(cuit)
    _ec = s["iva_en_curso"][-1] if s["iva_en_curso"] else None
    _ec_txt = (f"{_periodo_corto(_ec['periodo'])} al {_fecha_txt(_ec['al'])}: " + (f"a pagar estimado {_pesos_txt(_ec['estimado'])}"
               if _ec["estimado"] > 0 else f"a favor estimado {_pesos_txt(-_ec['estimado'])}") + " (provisorio)") if _ec else ""
    if iva or _ec:
        rt = s["ratio"]
        # 20/11/2026: es débito fiscal ÷ crédito fiscal de IVA, NO la utilidad (la utilidad está en "Relación débito
        # crédito": ventas sin IVA − erogaciones). Mostrarla acá como "utilidad" contradecía a la otra tarjeta.
        b.append({"id": "iva", "titulo": "IVA: débito / crédito fiscal", "valor": f"{rt['ratio']:.2f}".replace(".", ",") if rt and rt["credito"] else None,
                  "sub": (f"débito fiscal ÷ crédito fiscal, {rt['meses']} meses · {rt['nivel']}"
                          + (f" · {rt['parte_sin_iva'] * 100:.0f}% de las ventas sin IVA".replace(".", ",")
                             if rt.get("parte_sin_iva", 0) >= 0.05 else "") + " · proyección") if rt else "",
                  "sub2": _ec_txt,
                  "color": {"Crítico": "rojo", "Advertencia": "amarillo", "No representativo": "gris"}.get((rt or {}).get("nivel"), "verde")})
    res = analisis.resultado_mensual(cuit)
    s["resultado"] = analisis.analizar_resultado(res)
    if res or meses_liva or any(i["tipo"] == "Relación débito/crédito" for i in inf):
        tot = (s["resultado"] or {}).get("total") or {"resultado": None}
        inc = (s["resultado"] or {}).get("incompletos") or []
        fu = _leer(os.path.join(DATOS, cuit, "conciliacion", "fuentes.json")) or {}
        s["fuentes"] = fu
        dif = [f for f in fu.get("meses") or [] if f.get("estado") == "DIFERENCIA"]
        r_pct = lambda x: f"{x * 100:.2f}%".replace(".", ",") if x is not None else "—"
        pc_ = s.get("percepciones") or {}
        sub2_perc = (f"{len(pc_['sin_comprobante'])} percepción(es) sin factura en el Libro IVA: "
                     f"{_pesos_txt(pc_.get('total_sin_comprobante') or 0)}") if pc_.get("sin_comprobante") else ""
        if inc:                                            # 20/11/2026: sin números engañosos si faltan datos
            b.append({"id": "relacion", "titulo": "Relación débito crédito", "valor": "datos incompletos",
                      "sub": f"{len(inc)} de {len(res)} meses sin alguna fuente (" + ", ".join(sorted({x for m in inc for x in m.get('faltantes', [])}))
                             + ") · ver detalle", "color": "amarillo", "sub2": sub2_perc})
        else:
            b.append({"id": "relacion", "titulo": "Relación débito crédito", "valor": tot["resultado"], "pesos": True,
                      "sub": f"{len(res)} meses · índice erogaciones/ventas {r_pct(tot.get('indice'))} · margen {r_pct(tot.get('margen'))}"
                             + (" (presta servicios: pocas compras, margen alto es normal)"
                                if (actividad_principal(cuit).get("tipo") == "Servicios") else "")
                             + (f" · {len(dif)} mes(es) no coinciden con Mis Comprobantes" if dif else ""),
                      "color": "gris" if tot["resultado"] is None else "rojo" if tot["resultado"] < 0 or dif or sub2_perc else "verde",
                      "sub2": "En rojo por: " + "; ".join(x for x in (
                                  "resultado negativo" if tot["resultado"] is not None and tot["resultado"] < 0 else "",
                                  f"{len(dif)} mes(es) en que el Libro IVA no coincide con Mis Comprobantes" if dif else "",
                                  (f"{len(pc_['sin_comprobante'])} percepción(es) sin su factura en el Libro IVA "
                                   f"({_pesos_txt(pc_.get('total_sin_comprobante') or 0)})") if pc_.get("sin_comprobante") else "") if x)
                              if tot["resultado"] is not None and (tot["resultado"] < 0 or dif or sub2_perc) else ""})
    if s["fisc"] or (s["agip"] or {}).get("fiscalizacion") is not None:
        b.append({"id": "fiscalizaciones", "titulo": "Fiscalizaciones", "valor": s["fiscalizaciones"],
                  "sub": "ARCA (OI, SIACE) y AGIP", "color": "rojo" if s["fiscalizaciones"] else "verde"})
    if s["scth"] or s["revisiones"]:
        h_ = s["scth"] or {}
        b.append({"id": "historica", "titulo": "Deuda histórica", "valor": h_.get("deuda_total") if h_ else None, "pesos": bool(h_),
                  "sub": (f"{len(s['revisar'])} para revisar (encargado)" if s["revisar"] else "revisada por el encargado"
                          if s["revisiones"] else "sin deuda") + " · estado de cumplimiento",
                  "color": "rojo" if s["revisar"] else "amarillo" if s["revisiones"] else "verde"})
    if s["ccma"] and not cuit.startswith("3"):            # sociedades: no corresponde (Gaby 02/12/2026)
        cm_ = s["ccma"]
        b.append({"id": "ccma", "titulo": "Autónomos / Monotributo", "valor": s["ccma_deuda"] or (0 if not cm_.get("sin_ccma") else None),
                  "pesos": bool(s["ccma_deuda"]),
                  "sub": (f"{s['ccma_impagos']} período(s) impago(s)" if s["ccma_impagos"] else
                          "sin deuda" if cm_.get("sin_ccma") else "pagos al día") + f" · CCMA {cm_.get('fecha', '')[8:10]}/{cm_.get('fecha', '')[5:7]}",
                  "sub2": (lambda m: (f"Monotributo cat. {m.get('categoria')}: facturado {_pesos_txt(m['facturado'])} · tope "
                                      f"{_pesos_txt(m['tope'])}" + (" — SUPERÓ EL TOPE" if m.get("supero_cartel") or (m.get("proporcion") or 0) > 1
                                                                    else f" ({m['proporcion'] * 100:.0f}%)" if m.get("proporcion") else ""))
                           if m.get("tope") and m.get("facturado") is not None else "")(cm_.get("monotributo") or {}),
                  "color": "rojo" if s["ccma_impagos"] or (cm_.get("monotributo") or {}).get("supero_cartel")
                           else "amarillo" if (cm_.get("totales") or {}).get("deudor_accesorios") else "verde"})
    if s["agip"]:
        b.append({"id": "agip", "titulo": "AGIP (Ciudad)", "valor": s["agip_deuda"] or None, "pesos": True,
                  "sub": f"{(s['agip'] or {}).get('sin_abrir') or 0} comunicaciones sin abrir · deuda",
                  "color": "rojo" if s["agip_altas"] else "amarillo" if s["agip_deuda"] >= analisis.REGLAS["deuda_minima"] else "verde"})
    if meses_liva:
        b.append({"id": "ventas_bancos", "titulo": "Ventas para bancos", "valor": None,
                  "sub": "reporte mensual desde el Portal IVA (Excel / PDF)", "color": "gris"})
    elif _no_inscripto_iva(cuit, base) and glob.glob(os.path.join(base, "[0-9][0-9][0-9][0-9]-[0-9][0-9]", "resultado.json")):
        b.append({"id": "ventas_bancos", "titulo": "Ventas para bancos", "valor": None,      # exento (04/12/2026)
                  "sub": "reporte mensual desde lo facturado (Mis Comprobantes)", "color": "gris"})
    b.append({"id": "informes", "titulo": "Informes Excel", "valor": len(inf), "sub": "para bajar", "color": "gris"})
    # 20/11/2026: todos los clientes muestran las MISMAS tarjetas en el MISMO orden; si todavía no hay datos de algo,
    # la tarjeta aparece en gris diciendo por qué (antes desaparecía y cada ficha se veía distinta).
    falta = {"por_vencer": ("Por vencer", "falta leer Cuentas Tributarias"),
             "iibb": ("Ingresos Brutos", "falta la clave o los datos de Convenio Multilateral / ARBA"),
             "compras": ("Compras y APOC", "se lee en la corrida completa (Libro IVA / Nuestra Parte)"),
             "iva": ("IVA: débito / crédito fiscal", "falta el Libro IVA (monotributo o sin presentar)"),
             "relacion": ("Relación débito crédito", "falta el Libro IVA o el F.931"),
             "fiscalizaciones": ("Fiscalizaciones", "se lee en la corrida completa"),
             "historica": ("Deuda histórica", "se lee en la corrida completa (estado de cumplimiento)"),
             "ccma": ("Autónomos / Monotributo", "se lee en la corrida completa (CCMA)"),
             "agip": ("AGIP (Ciudad)", "falta cargar la Clave Ciudad de AGIP"),
             "ventas_bancos": ("Ventas para bancos", "falta el Libro IVA del Portal IVA")}
    hay = {x["id"] for x in b}
    try:
        from . import usuarios as _u
        if "AGIP" in ((_u.datos_cliente(cuit) or {}).get("no_corresponde") or "").upper():
            falta.pop("agip", None)                    # local de ARBA: no se muestra AGIP "pendiente de configurar"
    except Exception:
        pass
    mono = (s.get("categoria") or "").startswith("sin Portal IVA")
    for id_, (tit, sub) in falta.items():
        if id_ not in hay and mono and id_ in ("iva", "relacion", "ventas_bancos"):
            # 22/11/2026 (Gándara, monotributista): sin Libro IVA no es "pendiente de configurar"
            b.append({"id": id_, "titulo": tit, "valor": "No corresponde", "sub": "monotributo / exento: no tiene Libro IVA",
                      "color": "gris", "vacia": True})
            continue
        if id_ not in hay:
            # pedido 20/11/2026: lo que no está configurado va en ROJO y dice "Pendiente de configurar"
            b.append({"id": id_, "titulo": tit, "valor": "Pendiente de configurar", "sub": sub, "color": "rojo", "vacia": True})
    if cuit.startswith("3"):
        b = [x for x in b if x["id"] != "ccma"]        # Gaby 02/12/2026: sociedad -> no se muestra Autónomos / Monotributo
    orden = ["deuda", "por_vencer", "planes", "vencimientos", "ddjj", "notificaciones", "iibb", "compras", "iva", "relacion",
             "fiscalizaciones", "historica", "ccma", "agip", "ventas_bancos", "informes"]
    b.sort(key=lambda x: orden.index(x["id"]) if x["id"] in orden else len(orden))
    fl = fallas(cuit)                                  # lo que falló en la última corrida, en el botón que corresponde
    for x in b:
        x["fallas"] = [f for f in fl if f["boton"] == x["id"]]
    s["fallas_claves"] = [f for f in fl if f["boton"] == "claves"]
    s["fallas"] = fl
    s["botones"] = b
    return s


def _anio(periodo) -> int | None:
    m = re.search(r"(?<!\d)(19\d{2}|20\d{2})", str(periodo or ""))
    return int(m[1]) if m else None


def item_ddjj(d: dict) -> str:
    """Identifica una DDJJ pendiente (igual que los períodos de la alerta 'Falta de presentación')."""
    return f"{d.get('impuesto')}|{d.get('concepto') or ''}|{d.get('periodo')}"


def items_alerta(f: dict, tipo: str) -> list[tuple]:
    """Obligaciones (impuesto|concepto|período, año) que forman una alerta de deuda o de falta de presentación."""
    if tipo == "Deuda vencida":
        lista = f.get("deudas_vencidas") or []
    elif tipo == "Falta de presentación":
        lista = (f.get("sct") or {}).get("ddjj_pendientes") or []
    elif tipo.startswith("Deuda en Cuentas Tributarias"):
        lista = (f.get("scth") or {}).get("deudas") or []
    else:
        return []
    return [(f"{d.get('impuesto')}|{d.get('concepto') or ''}|{d.get('periodo')}", d.get("anio") and int(d["anio"]) or _anio(d.get("periodo")))
            for d in lista]


def presentaciones_libro(cuit: str) -> dict:
    """13/12/2026 (Gaby: «a veces ARCA te reclama algo que ya sacamos»): de cada período, las presentaciones del Libro
    IVA con sus compras: {per: {"pres": [{secuencia, fecha}], "vigente": sec, "versiones": {sec: [compras]}}}.
    La vigente es libro_iva/<per>.json; las anteriores, libro_iva/versiones/<per>_s<sec>.json."""
    carpeta = os.path.join(DATOS, cuit, "libro_iva")
    pres = _leer(os.path.join(carpeta, "_presentaciones.json")) or {}
    out: dict = {}
    for r in glob.glob(os.path.join(carpeta, "[0-9][0-9][0-9][0-9]-[0-9][0-9].json")):
        d = _leer(r) or {}
        per = os.path.basename(r)[:7]
        x = out.setdefault(per, {"pres": pres.get(per) or [], "versiones": {}})
        x["vigente"] = int(d.get("secuencia_portal") or 0)
        x["versiones"][x["vigente"]] = d.get("comprobantes_compras") or []
    for r in glob.glob(os.path.join(carpeta, "versiones", "*_s*.json")):
        m = re.match(r"(\d{4}-\d{2})_s(\d+)\.json$", os.path.basename(r))
        if not m:
            continue
        x = out.setdefault(m[1], {"pres": pres.get(m[1]) or [], "versiones": {}, "vigente": None})
        x["versiones"].setdefault(int(m[2]), (_leer(r) or {}).get("comprobantes_compras") or [])
    return out


def _nombre_pres(x: dict, sec) -> str:
    fecha = next((p.get("fecha") for p in x.get("pres") or [] if int(p.get("secuencia") or 0) == int(sec or 0)), "")
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(fecha or ""))
    f = f"{m[3]}/{m[2]}/{m[1]}" if m else str(fecha or "")
    return ("original" if not sec else f"rectificativa {sec}") + (f" del {f}" if f else "")


def _situacion(x: dict, en: list, secs: list) -> tuple[bool, str]:
    """(¿está en la vigente?, texto) de un comprobante que está en las presentaciones `en` de un período."""
    vig, n_pres = x.get("vigente"), len(x.get("pres") or [])
    faltan = n_pres > 1 and len(secs) < n_pres
    if vig is not None and vig in en:
        t = (f"computado desde la {_nombre_pres(x, en[0])}; sigue en la vigente ({_nombre_pres(x, vig)})"
             if en[0] != vig else f"computado en la vigente ({_nombre_pres(x, vig)})")
        return True, t + (f"; faltan bajar presentaciones anteriores ({n_pres} en total)" if faltan else "")
    despues = [s_ for s_ in secs if s_ > max(en)]
    return False, (f"computado en la {_nombre_pres(x, en[0])} y SACADO en la {_nombre_pres(x, despues[0])}" if despues
                   else f"estaba en la {_nombre_pres(x, en[0])}")


def verificar_reclamo(cuit: str, texto: str) -> dict:
    """13/12/2026 (Gaby, inspecciones: «ARCA te reclama algo que ya reclamó y ya sacamos»). Comprobantes pegados del
    requerimiento (un renglón por comprobante: CUIT del emisor y punto de venta-número, en cualquier orden) contra
    todas las presentaciones bajadas del Libro IVA: en qué período se computó, si se sacó y con qué rectificativa."""
    libro = presentaciones_libro(cuit)
    indice: dict = {}
    for per, x in libro.items():
        for sec, comps in x["versiones"].items():
            for c in comps:
                k = (str(c.get("cuit") or "").zfill(11), int(c.get("punto_venta") or 0), int(c.get("numero") or 0))
                indice.setdefault(k, {}).setdefault(per, {"c": c, "secs": []})["secs"].append(sec)
    filas, sin_versiones = [], set()
    for linea in (texto or "").splitlines():
        t = linea.strip()
        if not t:
            continue
        mc = re.search(r"(?<!\d)(\d{2})-?(\d{8})-?(\d)(?!\d)", t)
        resto = t.replace(mc.group(0), " ") if mc else t
        mn = re.search(r"(\d{1,5})\s*-\s*(\d{1,8})", resto)
        if not (mc and mn):
            filas.append({"linea": t, "situacion": "no entendí el renglón: hace falta el CUIT del emisor y punto de venta-número"})
            continue
        k = ("".join(mc.groups()), int(mn[1]), int(mn[2]))
        hall = indice.get(k)
        if not hall:
            filas.append({"linea": t, "situacion": "no está en ningún Libro IVA bajado (nunca se computó, o el período no se bajó)"})
            continue
        for per, v in sorted(hall.items()):
            x = libro[per]
            vig, sit = _situacion(x, sorted(v["secs"]), sorted(x["versiones"]))
            if len(x.get("pres") or []) > len(x["versiones"]):
                sin_versiones.add(per)
            filas.append({"linea": t, "periodo": per, "proveedor": v["c"].get("nombre", ""), "iva": float(v["c"].get("iva") or 0),
                          "vigente": vig, "situacion": sit})
    return {"filas": filas, "sin_versiones": sorted(sin_versiones),
            "iva_vigente": round(sum(f.get("iva") or 0 for f in filas if f.get("vigente")), 2),
            "iva_sacado": round(sum(f.get("iva") or 0 for f in filas if f.get("periodo") and not f.get("vigente")), 2)}


def apoc_12_meses(cuit: str, hoy: date | None = None) -> dict:
    """Gaby 08/12/2026 ("como con Hernán, Portal IVA contra APOC, y que avise como una invitación a ajustar antes de que
    aparezca una fiscalización"): compras de los últimos 12 meses del Libro IVA a proveedores de la base APOC de ARCA
    (la baja el robot una vez por semana) + observados de Nuestra Parte computados (riesgo ALTO del cruce).
    13/12/2026: también las que se SACARON con una rectificativa (y cuándo), mirando las presentaciones anteriores."""
    hoy = hoy or date.today()
    base = _base_apoc()
    desde = f"{hoy.year - 1}-{hoy.month:02d}"
    filas = []
    if base:
        for per, x in sorted(presentaciones_libro(cuit).items()):
            if per < desde:
                continue
            secs = sorted(x["versiones"])
            vig = x.get("vigente")
            por_clave: dict = {}
            for sec in secs:
                for c in x["versiones"][sec]:
                    b = base.get(str(c.get("cuit") or "").zfill(11))
                    if not b:
                        continue
                    k = (str(c.get("cuit") or "").zfill(11), int(c.get("tipo") or 0), int(c.get("punto_venta") or 0), int(c.get("numero") or 0))
                    por_clave.setdefault(k, {"c": c, "b": b, "secs": []})["secs"].append(sec)
            n_pres = len(x.get("pres") or [])
            faltan = n_pres > 1 and len(secs) < n_pres
            for k, v in por_clave.items():
                c, b, en = v["c"], v["b"], v["secs"]
                m = re.search(r"(\d{2})/(\d{2})/(\d{4})", str(c.get("fecha") or ""))
                f = f"{m[3]}-{m[2]}-{m[1]}" if m else str(c.get("fecha") or "")[:10] or f"{per}-01"
                vigente = vig is not None and vig in en
                if vigente:
                    sit = (f"computado desde la {_nombre_pres(x, en[0])}; sigue en la vigente ({_nombre_pres(x, vig)})"
                           if en[0] != vig else f"computado en la vigente ({_nombre_pres(x, vig)})")
                    if faltan:
                        sit += f"; faltan bajar presentaciones anteriores ({n_pres} en total)"
                else:
                    despues = [s for s in secs if s > max(en)]
                    sit = (f"computado en la {_nombre_pres(x, en[0])} y SACADO en la {_nombre_pres(x, despues[0])}"
                           if despues else f"estaba en la {_nombre_pres(x, en[0])}")
                filas.append({"periodo": per, "proveedor": c.get("nombre", ""), "cuit": c.get("cuit"), "iva": float(c.get("iva") or 0),
                              "alto": (not b.get("desde") or f >= b["desde"]) and vigente, "fecha": f, "tipo": c.get("tipo"),
                              "punto_venta": c.get("punto_venta"), "numero": c.get("numero"),
                              "total": float(c.get("total") or 0), "apoc_desde": b.get("desde") or "",
                              "vigente": vigente, "situacion": sit,
                              "riesgo_fecha": not b.get("desde") or f >= b["desde"]})
    obs = [o for o in ((_leer(os.path.join(DATOS, cuit, "conciliacion", "observados_cruce.json")) or {}).get("filas") or [])
           if str(o.get("Riesgo", "")).upper().startswith("ALTO")]
    alto = [x for x in filas if x["alto"]]
    return {"base": bool(base), "compras": filas, "alto": alto, "iva_alto": round(sum(x["iva"] for x in alto), 2),
            "observados_alto": obs, "sacadas": [x for x in filas if not x["vigente"]]}


_APOC_CACHE: dict = {}
_APOC_BASE: dict = {}


def _base_apoc() -> dict:
    """La base APOC (miles de CUIT) se lee una vez y se vuelve a leer solo si el archivo cambió."""
    ruta = os.path.join(DATOS, "apoc", "apoc.json")
    try:
        mt = os.path.getmtime(ruta)
    except OSError:
        return {}
    if _APOC_BASE.get("mt") != mt:
        _APOC_BASE.update(mt=mt, base=_leer(ruta) or {})
    return _APOC_BASE["base"]


def apoc_resumen(cuit: str) -> dict:
    """10/12/2026 (Gaby: botón de APOC en el tablero, para los admin): cantidad de compras a proveedores APOC y
    observados (riesgo alto) de los últimos 12 meses, con el IVA. El tablero NO lo calcula mientras se abre (eran 400
    clientes × 12 meses de Libro IVA: la página tardaba demasiado): devuelve lo ya calculado y calcular_apoc_todos
    lo completa en segundo plano."""
    k = _APOC_CACHE.get(cuit)
    return k[1] if k else {"n": 0, "iva": 0.0}


def calcular_apoc_todos(cuits: list[str]) -> None:
    import time as _t
    if _APOC_CACHE.get("_corriendo"):
        return
    _APOC_CACHE["_corriendo"] = True
    try:
        for c in cuits:
            k = _APOC_CACHE.get(c)
            if k and _t.time() - k[0] < 3600:
                continue
            try:
                ap = apoc_12_meses(c)
                r = {"n": len(ap["alto"]) + len(ap["observados_alto"]), "iva": ap["iva_alto"]}
            except Exception:
                r = {"n": 0, "iva": 0.0}
            _APOC_CACHE[c] = (_t.time(), r)
    finally:
        _APOC_CACHE.pop("_corriendo", None)


def alertas_exclusion_iva(cuit: str, hoy: date | None = None) -> list[dict]:
    """12/12/2026 (Gaby): certificado de exclusión de retenciones / percepciones de IVA (RG 2226). El día 1 del mes en
    que vence, aviso; desde el 15, recordatorio; importador sin certificado vigente: marca. Si ya salió el siguiente
    (empieza cuando termina el vigente), no se avisa."""
    hoy = hoy or date.today()
    d = _leer(_ultimo(os.path.join(DATOS, cuit, "exclusion_iva", "????-??-??.json"))) or {}
    certs = d.get("certificados") or []
    h = hoy.isoformat()
    vig = [c for c in certs if (c.get("desde") or "") <= h <= (c.get("hasta") or "") and not (c.get("caducidad") and c["caducidad"] <= h)]
    out = []
    if vig:
        v = max(vig, key=lambda c: c["hasta"])
        siguiente = [c for c in certs if (c.get("desde") or "") > v["hasta"]]
        if v["hasta"][:7] == h[:7] and not siguiente:
            fh = f"{v['hasta'][8:]}/{v['hasta'][5:7]}/{v['hasta'][:4]}"
            out.append({"prioridad": "ALTA" if hoy.day >= 15 else "Media", "tipo": "Exclusión de IVA: vence el certificado",
                        "texto": (f"{'Recordatorio: ' if hoy.day >= 15 else ''}el certificado {v['certificado']} "
                                  f"({v.get('tipo', '').replace('_', ' ')}) vence el {fh}: pedir el nuevo")})
    elif d:
        try:
            imp = "IMPORT" in str(((registral(cuit).get("aduana") or {}).get("operador") or "")).upper()
        except Exception:
            imp = False
        if imp:
            out.append({"prioridad": "Media", "tipo": "Exclusión de IVA: importador sin certificado",
                        "texto": "importador sin certificado de exclusión de percepción de IVA vigente (se le percibe IVA en la Aduana)"})
    return out


def alertas_del_dia(solo: set | None = None) -> list[dict]:
    """Lo urgente (ALTA) de todos los clientes, para la pantalla 'Alertas del día'."""
    out = []
    for c in lista_clientes(solo):
        f = ficha(c["cuit"])
        al = [a for a in f["alertas"] if a.get("prioridad") in ("URGENTE", "ALTA")]
        al += [a for a in ((f["arba_dfe"] or {}).get("alertas") or []) if a.get("prioridad") in ("URGENTE", "ALTA")]
        # Convenio: ya va como "Deuda histórica para revisar" mientras el encargado no la marque vista
        if f.get("ratio") and f["ratio"]["nivel"] == "Crítico" and f["ratio"]["meses"] >= 6:
            al.append({"prioridad": "ALTA", "tipo": "Relación débito/crédito crítica",
                       "texto": f"D/C {f['ratio']['ratio']:.2f} en {f['ratio']['meses']} meses (menos de 0,8)".replace(".", ",", 1)})
        try:                                           # 08/12/2026: APOC de los últimos 12 meses (invitación a ajustar)
            ap = apoc_12_meses(c["cuit"])
            if ap["alto"] or ap["observados_alto"]:
                partes = []
                if ap["alto"]:
                    provs = sorted({x["proveedor"] or x["cuit"] for x in ap["alto"]})
                    iva = f"{ap['iva_alto']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
                    partes.append(f"{len(ap['alto'])} compra(s) computada(s) a proveedores de la base APOC "
                                  f"({', '.join(provs[:3])}{'…' if len(provs) > 3 else ''}), IVA $ {iva}")
                if ap["observados_alto"]:
                    partes.append(f"{len(ap['observados_alto'])} comprobante(s) observado(s) por ARCA computado(s)")
                al.append({"prioridad": "ALTA", "tipo": "APOC: crédito fiscal a rectificar",
                           "texto": "; ".join(partes) + " — conviene rectificar antes de que llegue una fiscalización"})
        except Exception:
            pass
        try:                                           # 12/12/2026: certificado de exclusión de IVA
            al += [a for a in alertas_exclusion_iva(c["cuit"]) if a["prioridad"] == "ALTA" or date.today().day < 15]
        except Exception:
            pass
        al = [{**a, "tipo": a.get("tipo") or a.get("Tipo de alerta", ""), "texto": a.get("texto") or a.get("Acción", "")}
              for a in al]
        for a in al:                                   # 20/11/2026: qué períodos forman la alerta (descartes por período)
            it = items_alerta(f, a["tipo"])
            if it:
                a["items"] = it
        if al:
            out.append({"cuit": c["cuit"], "nombre": c.get("razon_social") or "", "semaforo": f["semaforo"], "alertas": al})
    out.sort(key=lambda x: ({"rojo": 0, "amarillo": 1, "verde": 2, "gris": 3}[x["semaforo"]], -len(x["alertas"])))
    return out


# ---------------------------------------------------------------- vistas de toda la cartera (Radar fiscal, 17/11/2026)
def cartera(solo: set | None = None) -> list[dict]:
    """Ficha completa de cada cliente (para las pantallas que listan a todos)."""
    out = []
    for c in lista_clientes(solo):
        try:
            f = ficha(c["cuit"])
        except Exception:                                    # un cliente con datos rotos no tira abajo la pantalla
            continue
        out.append({"cuit": c["cuit"], "nombre": c.get("razon_social") or cuit_fmt(c["cuit"]), "f": f})
    return out


def corrida_en_curso() -> dict | None:
    """Corrida programada de todos los clientes que está corriendo ahora (la publica robots/correr.py). 21/11/2026."""
    d = _leer(os.path.join(PUBLICO, "corrida_en_curso.json"))
    if not isinstance(d, dict):
        return None
    try:
        os.kill(int(d.get("pid") or 0), 0)
    except ProcessLookupError:
        return None                                 # el proceso ya no existe: quedó el archivo de una corrida cortada
    except (PermissionError, ValueError, OSError):
        pass                                        # existe pero es de otro usuario (robot): está corriendo
    if d.get("robot") == "iva_ddjj":
        d["nombre"] = "Lectura de DDJJ de IVA (Proyección de IVA)"
    elif d.get("solo_fallidos"):
        d["nombre"] = "Repechaje (clientes con error en la semana)"
    elif d.get("fin_de_semana") or d.get("modo") == "completo":
        d["nombre"] = "Corrida completa de fin de semana"
    elif d.get("modo") == "diaria":
        d["nombre"] = "Corrida diaria liviana"
    else:
        d["nombre"] = f"Corrida de todos los clientes ({d.get('modo') or d.get('robot')})"
    try:
        ini = datetime.fromisoformat(d["inicio"])
        if d.get("horas"):
            d["termina_a_mas_tardar"] = (ini + timedelta(hours=float(d["horas"]))).isoformat(timespec="minutes")
        # 28/11/2026 (Gaby): cuántos clientes terminó (sirve también con varios navegadores en paralelo) y cuándo
        # terminaría a este ritmo
        hechos = _clientes_hechos_desde(d["inicio"], d.get("robot") or "todo")
        d["hechos"] = max(hechos, int(d.get("i") or 0) - 1)
        ahora = datetime.now()
        d["transcurrido_min"] = int((ahora - ini).total_seconds() // 60)
        if d["hechos"] and d.get("total"):
            seg = (ahora - ini).total_seconds() / d["hechos"] * max(int(d["total"]) - d["hechos"], 0)
            fin = ahora + timedelta(seconds=seg)
            if d.get("termina_a_mas_tardar"):
                fin = min(fin, datetime.fromisoformat(d["termina_a_mas_tardar"]))
            d["termina_aprox"] = fin.isoformat(timespec="minutes")
    except Exception:
        pass
    d["tipo"] = tipo_corrida(d)
    return d


def _clientes_hechos_desde(inicio: str, robot: str) -> int:
    """Clientes distintos que terminaron (bien o mal) desde el inicio de la corrida, según el registro de ejecuciones."""
    try:
        with open(REGISTRO, "rb") as f:
            f.seek(0, 2)
            tam = f.tell()
            f.seek(max(0, tam - 3_000_000))
            lineas = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return 0
    vistos = set()
    for l in lineas:
        try:
            e = json.loads(l)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("cuit") and e.get("robot") == robot and str(e.get("fecha") or "") >= inicio:
            vistos.add(e["cuit"])
    return len(vistos)


def tipo_corrida(d: dict) -> str:
    if d.get("robot") == "cruce_historico":
        return "historico"
    if d.get("robot") == "cruce_apoc":
        return "apoc"
    if d.get("solo_fallidos"):
        return "repechaje"
    if d.get("fin_de_semana") or d.get("modo") == "completo":
        return "completa"
    return "diaria"


# Lo que programa nube/programar_nube.sh (si se cambia allá, cambiar acá)
PROGRAMADAS = [
    {"tipo": "diaria", "nombre": "Corrida diaria liviana", "cuando": "lunes a viernes 20:00 (no arranca clientes nuevos después de las 6:00)",
     "dias": (0, 1, 2, 3, 4), "hora": 20},
    {"tipo": "historico", "nombre": "Cruce histórico de percepciones (5 años, de a tandas)",
     "cuando": "después de la diaria si sobra noche (hasta 5:30) y sábado 21:00 a 5:00", "dias": (5,), "hora": 21},
    {"tipo": "apoc", "nombre": "Cruce APOC de 5 años (responsables inscriptos, de a tandas, una vez)",
     "cuando": "después de la diaria (hasta 6:00) y sábado 21:00 a 1:00; Excel general en Robots",
     "dias": (5,), "hora": 21},
    {"tipo": "completa", "nombre": "Corrida completa de fin de semana", "cuando": "sábado y domingo 6:00 (cada cliente tiene su día)",
     "dias": (5, 6), "hora": 6},
    {"tipo": "repechaje", "nombre": "Repechaje (los que dieron error en la semana)", "cuando": "domingo 20:00, hasta las 5:00",
     "dias": (6,), "hora": 20},
]


def corridas_programadas(ahora: datetime | None = None) -> list[dict]:
    """Corridas automáticas con la próxima vez que arrancan y cuánto duraron las últimas (Gaby 28/11/2026)."""
    ahora = ahora or datetime.now()
    hist = _leer(os.path.join(PUBLICO, "corridas_historial.json")) or []
    out = []
    for p in PROGRAMADAS:
        prox = None
        for k in range(8):
            d = (ahora + timedelta(days=k)).replace(hour=p["hora"], minute=0, second=0, microsecond=0)
            if d.weekday() in p["dias"] and d > ahora:
                prox = d
                break
        durs, ultima = [], None
        for h in hist:
            if not isinstance(h, dict) or tipo_corrida(h) != p["tipo"]:
                continue
            try:
                m = (datetime.fromisoformat(h["fin"]) - datetime.fromisoformat(h["inicio"])).total_seconds() / 60
            except Exception:
                continue
            durs.append(m)
            ultima = {"inicio": h["inicio"], "minutos": int(m), "clientes": h.get("total")}
        prom = int(sum(durs[-5:]) / len(durs[-5:])) if durs else None
        out.append({**p, "proxima": prox.isoformat(timespec="minutes") if prox else "", "promedio_min": prom,
                    "termina_aprox": (prox + timedelta(minutes=prom)).isoformat(timespec="minutes") if prox and prom else "",
                    "ultima": ultima, "veces": len(durs)})
    return out


# ---------------------------------------------------------------- fallas de las corridas, para corregir (22/11/2026)
# Pedido de Gaby: en cada botón de la ficha, en letra chica (como el renglón del F.399), lo que falló en la última
# corrida y qué hay que hacer; y la lista de todos en Más -> Robots.
PARTE_BOTON = {"cuentas_tributarias": "deuda", "sct": "deuda", "mis_facilidades": "planes", "ccma": "ccma",
               "sct_historico": "historica", "ddjj_presentadas": "ddjj", "dfe": "notificaciones", "arba_dfe": "notificaciones",
               "sifere": "iibb", "arba": "iibb", "f931": "relacion", "libro_iva": "iva", "observados": "compras",
               "fiscalizaciones": "fiscalizaciones", "mis_comprobantes": "relacion", "mis_retenciones": "relacion",
               "agip": "agip", "informes": "informes", "clave": "claves", "todo": "claves",
               # 08/12/2026 (Gaby: el error del Sistema Registral salía en "Informes Excel"): cada parte en su cuadro
               "sistema_registral": "iibb", "padron_cm": "iibb", "saldos_compensables": "deuda", "pagos_sct": "deuda",
               "iva_ddjj": "iva", "pyme_iva": "iva", "planes_todos": "planes"}
NOMBRE_PARTE = {"cuentas_tributarias": "Cuentas Tributarias", "mis_facilidades": "Mis Facilidades", "ccma": "CCMA",
                "sct_historico": "Deuda histórica", "ddjj_presentadas": "DDJJ presentadas", "dfe": "Ventanilla ARCA",
                "arba_dfe": "ARBA DFE", "sifere": "SIFERE", "arba": "ARBA", "f931": "F.931", "libro_iva": "Libro IVA",
                "observados": "Compras observadas", "fiscalizaciones": "Fiscalizaciones", "mis_comprobantes": "Mis Comprobantes",
                "mis_retenciones": "Mis Retenciones", "agip": "AGIP", "informes": "Informes", "clave": "Ingreso a ARCA",
                "todo": "Ingreso a ARCA"}


def que_hacer(msg: str) -> str:
    m = msg or ""
    if re.search(r"sin CIT", m, re.I):
        return "cargar la CIT de ARBA en 🔐 Claves"
    if re.search(r"sin Clave Ciudad", m, re.I):
        return "cargar la Clave Ciudad de AGIP en 🔐 Claves"
    if re.search(r"rechaz|clave inv[aá]lida|ClaveInvalida|contrase|no acept[oó] la CIT", m, re.I):
        return "la clave no anda: cargar la nueva en 🔐 Claves"
    if re.search(r"ya se hab[ií]a abierto en esta sesi[oó]n", m, re.I):
        return "falla de la página del organismo: se reintenta en la corrida siguiente; si se repite, avisar"
    m_otro = re.search(r"(?:la clave entra como|la sesi[oó]n qued[oó] en) (\d{2}-?\d{8}-?\d)", m)
    if m_otro or re.search(r"no est[aá] entre los CUIT del apoderado", m, re.I):
        # 01/12/2026 (Gaby, Accesorios Buenos Aires): la ficha tiene el CUIT de la persona (20-…) y el servicio entra a la
        # empresa que esa persona maneja (30-…), que SÍ tiene el servicio delegado. No es falta de delegación: es la ficha.
        otro = f" ({m_otro[1]})" if m_otro else ""
        return (f"revisar el CUIT de la ficha: el servicio muestra otra empresa{otro} y no este CUIT. Si el cliente es la "
                "empresa, corregir el CUIT; si es la persona y no tiene empleados ni ese trámite, no corresponde")
    if re.search(r"SinRepresentado|no (est[aá]|figura) entre|representad|delegad|apoderad", m, re.I):
        return "revisar en ARCA que el estudio tenga la representación / el servicio delegado de este cliente"
    if re.search(r"RequiereIntervencion|no est[aá] habilitado|habilitar", m, re.I):
        return ("habilitar el servicio en ARCA: con la clave propia del cliente, Administrador de relaciones → "
                "Adherir servicio; si entramos por representación, que el cliente se lo delegue al estudio")
    if re.search(r"captcha", m, re.I):
        return "ARCA pidió captcha: se reintenta solo en la próxima corrida"
    # 07/12/2026: "Frame was detached", navegador cerrado y sesión vencida de ARCA (401) también son de la página / sesión
    if re.search(r"Timeout|corte|SesionPerdida|net::|ERR_|no respond|Trabada|cargando|falla de la p[aá]gina|Error inesperado"
                 r"|Frame was detached|TargetClosedError|context or browser has been closed|MISSING_AUTHENTICATION_INFO"
                 r"|HTTP Status 401|no termin[oó] de cargar", m, re.I):
        return "falla de la página del organismo: se reintenta en el repechaje del domingo; si se repite, avisar"
    return "avisar para revisar el robot (copiar este texto)"


def claves_al_dia(cuit: str) -> dict:
    """Por organismo, qué pasa con la clave (sin mostrar valores):
    {"ARCA": {"estado": "cargada"|"pendiente"|"rechazada"|"invalida", "fecha", "texto"}}.
    "pendiente" = cargada en la pantalla, el robot todavía no la tomó de la bandeja."""
    out: dict[str, dict] = {}
    c = next((x for x in _lista_clientes() if x.get("cuit") == cuit), {}) or {}
    for a in c.get("accesos") or []:
        org, est, f = a.get("organismo"), a.get("estado") or "", a.get("actualizado") or ""
        if est == "Clave inválida":
            out[org] = {"estado": "invalida", "fecha": f, "texto": f"la clave de {org} no anda (probada el {f[:10]}): cargar la nueva"}
        else:
            out[org] = {"estado": "cargada", "fecha": f, "texto": f"clave de {org} cargada el {f[:10]} ({est or 'sin verificar'})"}
    try:
        from . import claves as _cl
        for r in _cl.resultados():                    # lo más nuevo primero
            if r.get("cuit") != cuit or r.get("organismo") not in ("ARCA", "ARBA", "AGIP"):
                continue
            org = r["organismo"]
            if r.get("estado") == "rechazado" and (r.get("fecha") or "") >= (out.get(org, {}).get("fecha") or ""):
                out[org] = {"estado": "rechazada", "fecha": r.get("fecha", ""),
                            "texto": f"la clave de {org} cargada el {(r.get('fecha') or '')[:10]} no se pudo guardar "
                                     f"({r.get('motivo') or 'sin detalle'}): volver a cargarla"}
        for p in _cl.pendientes():
            if p.get("cuit") == cuit and p.get("organismo") in ("ARCA", "ARBA", "AGIP"):
                out[p["organismo"]] = {"estado": "pendiente", "fecha": p.get("fecha", ""),
                                       "texto": f"clave de {p['organismo']} cargada el {(p.get('fecha') or '')[:16].replace('T', ' ')}: "
                                                "el robot la toma en unos minutos"}
    except Exception:
        pass
    return out


def _no_inscripto_iva(cuit: str, base: str) -> bool:
    """03/12/2026 (Gaby): qué es cada contribuyente lo dice la ficha (Condición frente al IVA, de la constancia de
    inscripción); si la ficha no lo tiene, el Sistema Registral. Monotributo / exento / no alcanzado = sin Libro IVA."""
    try:
        from . import usuarios as _u
        cond = str((_u.datos_cliente(cuit) or {}).get("condicion_iva") or "").strip()
    except Exception:
        cond = ""
    if cond:
        return cond != "Responsable inscripto"
    reg = _iva_activo_registral(base)
    if reg is not None:
        return reg is False
    # 04/12/2026 (Gaby, Acuña y Giustozzi): sin ficha ni Registral leído, se mira la CCMA (tipo de contribuyente
    # MONOTRIBUTISTA o datos del portal Monotributo)
    cc = _leer(_ultimo(os.path.join(base, "ccma", "*.json"))) or {}
    tipo = str((cc.get("totales") or {}).get("tipo") or "")
    return bool(re.search(r"MONOTRIBUT", tipo, re.I) and not re.search(r"INSCRIPTO", tipo, re.I)) or bool(cc.get("monotributo"))


def _iva_activo_registral(base: str):
    """True / False según el último Sistema Registral leído (impuesto 30 IVA ACTIVO); None si no hay lectura."""
    rutas = sorted(glob.glob(os.path.join(base, "sistema_registral", "*.json")))
    imp = ((_leer(rutas[-1]) or {}).get("impuestos") or []) if rutas else []
    if not imp:
        return None
    return any(str(i.get("codigo")) == "30" and re.match(r"ACTIVO", str(i.get("estado") or ""), re.I) for i in imp)


_REG_CACHE: dict = {}


def _ultimo_registro_por_cuit() -> dict:
    """07/12/2026 (Gaby: "toco y no actualiza"): cada cliente releía y desarmaba las últimas 3000 líneas del registro de
    ejecuciones (900 clientes = millones de líneas por cada carga de Robots). Ahora se lee una vez por cambio del archivo."""
    try:
        st = os.stat(REGISTRO)
    except OSError:
        return {}
    clave = (st.st_mtime, st.st_size)
    if _REG_CACHE.get("clave") == clave:
        return _REG_CACHE["datos"]
    out: dict = {}
    with open(REGISTRO, encoding="utf-8") as fh:
        for l in fh.readlines()[-3000:]:
            try:
                e = json.loads(l)
            except ValueError:
                continue
            if e.get("cuit") and e.get("robot") not in ("arba", "agip"):
                out[e["cuit"]] = e
    _REG_CACHE.update(clave=clave, datos=out)
    return out


def fallas(cuit: str) -> list[dict]:
    """Lo que falló o falta en las últimas corridas del cliente: [{parte, nombre, boton, fecha, texto, que_hacer}].
    Se recorren las corridas 'todo' de las últimas semanas: una parte que salió bien después ya no figura."""
    base = os.path.join(DATOS, cuit)
    estado: dict[str, tuple[str, str] | None] = {}
    veces: dict[str, int] = {}                          # corridas seguidas en que falló cada parte (30/11/2026)
    # 08/12/2026: + los pedidos de un robot suelto (parte_suelta_*), en orden de fecha con las corridas
    _compl = sorted(glob.glob(os.path.join(base, "corrida_todo_*.json")))[-12:]
    _desde = os.path.basename(_compl[0])[13:23] if _compl else ""
    _sueltas = [r for r in glob.glob(os.path.join(base, "parte_suelta_*.json")) if os.path.basename(r)[13:23] >= _desde]
    def _orden(r):
        try:
            return (os.path.basename(r)[13:23], os.path.getmtime(r))
        except OSError:
            return (os.path.basename(r)[13:23], 0)
    for ruta in sorted(_compl + _sueltas, key=_orden) if _sueltas else _compl:
        d = _leer(ruta) or {}
        f = d.get("fecha") or ""
        err = d.get("errores") or {}
        # 04/12/2026 (Gaby: "esto ya te lo mandé"): Sistema Registral, Padrón Web, Compensaciones, pagos, DDJJ de IVA...
        # no estaban en esta lista, así que un error viejo no se borraba nunca aunque después saliera bien
        corridas = [k for k in ("mis_comprobantes", "f931", "sifere", "libro_iva", "observados", "arba", "arba_dfe", "agip",
                                "fiscalizaciones", "ccma", "sct_historico", "mis_retenciones", "dfe", "sistema_registral",
                                "padron_cm", "pyme_iva", "planes_todos", "saldos_compensables", "iva_ddjj", "pagos_sct")
                    if d.get(k)]
        if d.get("modo") != "pedido":
            corridas += ["cuentas_tributarias"] + (["mis_facilidades"] if d.get("modo") != "diaria" else [])
        for k in corridas:
            if k not in err:
                estado[k] = None
                veces[k] = 0
        for k, v in err.items():
            if k == "ccma" and cuit.startswith("3"):
                continue                                    # Gaby 02/12/2026: sociedad -> autónomos/monotributo no corresponde
            v = str(v)
            # 01/12/2026 (Gaby: "agarro un par y el servicio SÍ está delegado"): corridas viejas dijeron "'cuentas_tributarias'
            # no está habilitado" en Compensaciones / pagos / deuda histórica aunque Cuentas Tributarias se abrió bien en la
            # MISMA corrida. Eso es la página, no falta de delegación.
            if re.search(r"'cuentas_tributarias' no est[aá] habilitado", v) and "cuentas_tributarias" not in err \
                    and k != "cuentas_tributarias":
                v = "Mis servicios no mostró el botón de 'cuentas_tributarias' (ya se había abierto en esta sesión): falla de la página"
            estado[k] = (f, v)
            veces[k] = veces.get(k, 0) + 1
        if d.get("arba") == "sin CIT cargada":
            estado["arba"] = (f, "sin CIT cargada")
        if str(d.get("agip", "")).startswith("sin Clave Ciudad"):
            estado["agip"] = (f, "sin Clave Ciudad cargada")
    # 04/12/2026: la DDJJ de IVA también se lee fuera de la corrida (lectura automática / botón de la proyección): si
    # después del error quedó leída bien, el error viejo no va más
    # 07/12/2026 (captura de Gaby, Baiz Lucas Fabricio): monotributista / exento -> no tiene DDJJ de IVA: un error viejo
    # del Portal IVA (de antes de que el robot dejara de leerle la DDJJ) no se borraba nunca porque no se vuelve a leer
    if estado.get("iva_ddjj") and _no_inscripto_iva(cuit, base):
        estado["iva_ddjj"] = None
    if estado.get("iva_ddjj"):
        ei = _leer(os.path.join(base, "iva_ddjj", "_estado.json")) or {}
        if ei.get("estado") == "ok" and str(ei.get("fecha") or "")[:10] >= str(estado["iva_ddjj"][0] or "")[:10]:
            estado["iva_ddjj"] = None
    # 02/12/2026 (Gaby, Maxifruit): la DDJJ de IVA de un mes está presentada pero el robot de Libro IVA dijo "no
    # presentado" (o "sin servicio"): no lo encontró en la lista. Era una falla silenciosa; ahora se avisa.
    pres = {x.get("periodo") for x in (_leer(os.path.join(base, "iva_ddjj", "presentadas.json")) or []) if isinstance(x, dict)}
    # 03/12/2026 (Gaby, Acuña): un monotributista no tiene Libro IVA -> no es falla. Se mira el Sistema Registral (IVA
    # activo) y solo cuentan las DDJJ de los últimos 12 meses (las de cuando era inscripto no van).
    _hace12 = f"{date.today().year - 1}-{date.today().month:02d}"
    pres = {p for p in pres if isinstance(p, str) and p >= _hace12}
    if _no_inscripto_iva(cuit, base):
        pres = set()
    if pres and estado.get("libro_iva") is None:
        ult_l = {}
        for ruta in sorted(glob.glob(os.path.join(base, "corrida_todo_*.json")))[-12:]:
            d = _leer(ruta) or {}
            if isinstance(d.get("libro_iva"), dict) and d["libro_iva"]:
                ult_l, f_l = d["libro_iva"], d.get("fecha") or ""
        sin_libro = sorted(p for p, v in ult_l.items() if p in pres and re.match(r"no presentado|fuera de la lista", str(v)))
        if not sin_libro and re.match(r"sin (servicio|Libro IVA)|Portal IVA sin ning", str(ult_l.get("_servicio") or "")) \
                and _iva_activo_registral(base) is not None:          # sin Registral leído no se acusa al robot
            sin_libro = sorted(p for p in pres if p)[-3:]
        if sin_libro:
            estado["libro_iva"] = (f_l, "ErrorRobot: Libro IVA: la DDJJ de IVA de " + ", ".join(sin_libro[-6:]) +
                                   " está presentada pero el robot no encontró el Libro IVA en la lista de Libros IVA presentados")
            veces["libro_iva"] = 2
    try:                                               # Convenio Multilateral: las DJ locales de ARBA no corresponden
        from . import usuarios as _u
        if "convenio" in str((_u.datos_cliente(cuit) or {}).get("regimen_iibb") or "").lower():
            estado.pop("arba", None)
    except Exception:
        pass
    try:                                               # ingreso a ARCA rechazado: queda en el registro de ejecuciones
        ult = _ultimo_registro_por_cuit().get(cuit)
        if ult and ult.get("estado") in ("Clave inválida", "Requiere intervención"):
            estado["clave"] = ((ult.get("fecha") or "")[:10], f"{ult['estado']}: {ult.get('detalle') or ''}")
    except OSError:
        pass
    # Clave cargada DESPUÉS del aviso (25/11/2026, Gabriel cargó AGIP/ARBA de Nabajuma y seguía diciendo "sin clave"):
    # el aviso viene de la última corrida; si la clave ya está, deja de ser una falla.
    al_dia = claves_al_dia(cuit)
    for k, org in (("arba", "ARBA"), ("arba_dfe", "ARBA"), ("agip", "AGIP"), ("clave", "ARCA")):
        v = estado.get(k)
        a = al_dia.get(org) or {}
        if v and a.get("estado") in ("cargada", "pendiente") and (a.get("fecha") or "")[:10] >= (v[0] or "")[:10] \
                and (k == "clave" or re.search(r"sin CIT|sin Clave Ciudad|clave inv|rechaz", v[1], re.I)):
            estado[k] = None
    try:                                               # organismos que no le corresponden (22/11/2026)
        from . import usuarios as _u
        nc = {x.strip().upper() for x in ((_u.datos_cliente(cuit) or {}).get("no_corresponde") or "").split(",") if x.strip()}
    except Exception:
        nc = set()
    for k in [k for k in estado if (k in ("arba", "arba_dfe") and "ARBA" in nc) or (k == "agip" and "AGIP" in nc)]:
        estado.pop(k)
    # 29/11/2026 (Gaby): si la ficha ya dice dónde tributa IIBB, no se reclama AGIP sin CABA ni ARBA sin Buenos Aires,
    # ni el padrón de Convenio a quien no es de Convenio
    for k in no_corresponde_por_ficha(cuit):
        estado.pop(k, None)
    # 07/12/2026 (Gaby, ~40 clientes en "Revisar el CUIT de la ficha" por F.931): "Declaración en línea: [CUIT] no está entre
    # los CUIT del apoderado" = el cliente no le delegó Declaración en línea al estudio. Si el Sistema Registral dice que
    # NO es empleador (impuesto 301 sin ACTIVO), el F.931 no corresponde y no es falla; si es empleador, falta delegarlo.
    v = estado.get("f931")
    if v and not re.search(r"CLAVE INV[AÁ]LIDA|ClaveInvalida", v[1], re.I):
        # 08/12/2026 (Gaby): sin inscripción de empleador el F.931 no corresponde, falle como falle
        # 08/12/2026 (Gaby): también "la clave entra como / la sesión quedó en": era la última empresa usada en
        # Declaración en línea, no el usuario. Sin 301 activo en el Sistema Registral, el F.931 no corresponde.
        imp = registral(cuit).get("impuestos") or []
        if imp:
            empleador = any(str(i.get("codigo")) == "301" and re.match(r"ACTIVO", str(i.get("estado") or ""), re.I) for i in imp)
            if not empleador:
                estado["f931"] = None
            else:
                estado["f931"] = (v[0], "SinRepresentado: es empleador (Sistema Registral, 301 activo) y no le delegó "
                                        "'Declaración en línea' al estudio: el F.931 no se puede bajar")
        # 14/12/2026 (Gaby: Belimax y los demás de esos renglones entran con la clave de una persona y no son empleadores):
        # lo mismo para las empresas, no solo personas humanas
        elif re.search(r"SinRepresentado|no figura|no est[aá] entre|otra empresa", v[1], re.I):
            # 09/12/2026 (Gaby: "estoy casi seguro que ninguno es empleador"): persona humana que no aparece como empleador
            # en Declaración en línea y sin el Sistema Registral leído todavía: no se reclama (si después el Registral
            # muestra el 301 activo, vuelve como "falta delegar")
            estado["f931"] = None
    # 06/12/2026 (Gaby, Alimentaria Sustentable: domicilio en el Mercado Central y ninguna percepción de ARBA leída):
    # con domicilio fiscal en la Provincia de Buenos Aires, ARBA corresponde SIEMPRE. Sin CIT cargada, o con ARBA marcado
    # "No corresponde" (o fuera de las jurisdicciones de la ficha), no se bajan sus percepciones: se avisa primero.
    try:
        if jurisdiccion_domicilio(cuit) == "Buenos Aires" and not monotributo_unificado(cuit):
            tiene = (al_dia.get("ARBA") or {}).get("estado") in ("cargada", "pendiente")
            fuera_ficha = "arba_dfe" in no_corresponde_por_ficha(cuit)
            if not tiene or "ARBA" in nc or fuera_ficha:
                motivo = ("ARBA está marcado «No corresponde»" if "ARBA" in nc else
                          "la ficha no tiene Buenos Aires entre las jurisdicciones de IIBB" if fuera_ficha and tiene else
                          "sin CIT de ARBA cargada")
                estado["arba_dfe"] = (date.today().isoformat(),
                                      f"⚠ sin CIT / ARBA: domicilio fiscal en la Provincia de Buenos Aires y {motivo}: no se bajan "
                                      "las percepciones de ARBA (corregir la marca o la ficha y cargar la CIT)")
                veces["arba_dfe"] = max(veces.get("arba_dfe", 0), 2)
    except Exception:
        pass
    # 30/11/2026: el F.1272 (IVA a 90 días PyME) y el Padrón Web de Convenio "no habilitados" no son una falta: el
    # cliente no tiene ese trámite (no es PyME con IVA diferido / no está en Convenio). No van a Para corregir.
    for k in ("pyme_iva", "padron_cm"):
        v = estado.get(k)
        if v and re.search(r"no est[aá] habilitado", v[1], re.I):
            estado.pop(k)
    # 12/12/2026 (Gaby: "en Cuentas Tributarias no ves la deuda de los monotributistas"): su deuda está en el CCMA, que
    # sí se lee. Que Cuentas Tributarias falle o no esté habilitado no es una falla a corregir para el monotributista
    try:
        if es_monotributista(cuit) or (monotributo_datos(cuit) or {}).get("categoria"):
            for k in ("cuentas_tributarias", "sct", "pagos_sct", "saldos_compensables", "sct_historico"):
                v = estado.get(k)
                if v and re.search(r"no mostr[oó] las solapas|Cuentas Tributarias: no aparece|cuentas_tributarias' no est[aá] habilitado",
                                   v[1], re.I):
                    estado.pop(k)
    except Exception:
        pass
    out = []
    capt = sorted(glob.glob(os.path.join(base, "capturas", "*.png")), key=os.path.getmtime, reverse=True)
    for k, v in estado.items():
        if not v:
            continue
        boton = "claves" if re.search(r"rechaz|clave inv|sin CIT|sin Clave Ciudad", v[1], re.I) else PARTE_BOTON.get(k, "informes")
        texto = re.sub(r"\s+", " ", v[1])
        # la causa entre paréntesis al final ("no aparecieron los resultados (Debe ingresar...)") va adelante
        m = re.search(r"\(([^()]{8,})\)\s*$", texto)
        corto = (m[1] + " — " + texto[:m.start()]) if m else texto
        pref = {"mis_retenciones": "mis_retenciones", "arba": "error_arba", "arba_dfe": "error_arba_dfe", "agip": "error_agip"}.get(k, f"error_{k}")
        cap = next((os.path.basename(c) for c in capt if os.path.basename(c).startswith(pref)
                    and date.fromtimestamp(os.path.getmtime(c)).isoformat() >= (v[0] or "")[:10]), None)
        if cap:
            # 30/11/2026: la captura de la etapa muestra "Mis servicios" cuando el robot ya cerró su pestaña; la de la
            # pestaña del servicio quedó como error_antes_de_cerrar_ minutos antes. Si está, es la que sirve.
            t_cap = os.path.getmtime(os.path.join(base, "capturas", cap))
            antes = [c for c in capt if os.path.basename(c).startswith("error_antes_de_cerrar_")
                     and 0 <= t_cap - os.path.getmtime(c) <= 180]
            if antes:
                cap = os.path.basename(max(antes, key=os.path.getmtime))
        qh = que_hacer(v[1])
        n = veces.get(k, 1)
        if grupo_falla({"que_hacer": qh}) == "pagina":
            if n < 2:                                   # todavía no se reintentó (o al reintentar salió): no se informa
                continue
            qh = f"falló en {n} corridas seguidas (también al reintentar): avisar para buscar otra forma de entrar"
        elif grupo_falla({"que_hacer": qh}) == "delegacion" and n < 2:
            # 01/12/2026 (Gaby): varias "faltas de delegación" eran falsas (el servicio estaba delegado). Se informa solo si
            # falló igual en dos corridas seguidas; una sola vez puede ser la página de ARCA.
            continue
        out.append({"parte": k, "nombre": NOMBRE_PARTE.get(k, k), "boton": boton, "fecha": v[0], "veces": n,
                    "texto": corto[:300], "que_hacer": qh, "captura": cap})
    return sorted(out, key=lambda x: x["nombre"])


def no_corresponde_por_ficha(cuit: str) -> set[str]:
    """Partes que no corresponden según la ficha: jurisdicciones de IIBB (de la constancia / padrón CM) y régimen."""
    try:
        from . import usuarios as _u
        d = _u.datos_cliente(cuit) or {}
    except Exception:
        return set()
    jur = str(d.get("jurisdicciones_iibb") or "").lower()
    reg = str(d.get("regimen_iibb") or "").lower()
    out = set()
    # 09/12/2026 (Gaby): el monotributista tributa IIBB (simplificado) solo donde tiene el domicilio fiscal
    if es_monotributista(cuit):
        dom = jurisdiccion_domicilio(cuit)
        if dom or registral(cuit).get("domicilios"):
            jur, reg = (dom or "otra jurisdiccion").lower(), "simplificado"
    # 09/12/2026 (Gaby): contribuyente LOCAL (no Convenio): IIBB solo en la provincia de su domicilio; si es de Buenos
    # Aires le corresponde ARBA y nunca va a sacar la Clave Ciudad de AGIP (y al revés en CABA)
    if not jur.strip():
        pcm = _leer(_ultimo(os.path.join(DATOS, cuit, "padron_cm", "*.json"))) or {}
        if "local" in reg or (not reg and pcm.get("en_padron") is False):
            dom = jurisdiccion_domicilio(cuit)
            if dom or registral(cuit).get("domicilios"):
                jur, reg = (dom or "otra jurisdiccion").lower(), reg or "local"
    if jur.strip():
        if not re.search(r"caba|capital|ciudad|901", jur):
            out.add("agip")
        if not re.search(r"buenos aires|bs\.? ?as|provincia|902|arba", jur):
            out.update({"arba", "arba_dfe"})
    # 10/12/2026 (Gaby, credencial F.1520 "Reg. Simplificado Iibb Arba"): con Monotributo Unificado el IIBB se paga con
    # la cuota de ARCA: no se reclaman la CIT de ARBA ni la Clave Ciudad de AGIP
    # 11/12/2026: la ficha dice "Régimen simplificado" (IIBB del monotributo, unificado con la cuota de ARCA)
    # 11/12/2026 (Gaby): a los exentos de IIBB les correspondería la clave, pero nunca van a hacer el trámite: no se reclama
    if monotributo_unificado(cuit) or re.search(r"simplificado|exento", str(d.get("regimen_iibb") or ""), re.I):
        out.update({"agip", "arba", "arba_dfe", "padron_cm", "sifere", "sifere_3anios", "sirpei"})
    if reg and "convenio" not in reg:
        # 10/12/2026: quien no es de Convenio Multilateral no tiene SIFERE (DDJJ, 3 años ni SIRPEI)
        out.update({"padron_cm", "sifere", "sifere_3anios", "sirpei"})
    return out


GRUPOS_FALLA = [
    ("sin_clave", "Sin clave de AGIP o ARBA cargada"),
    ("clave", "Clave que no anda"),
    ("delegacion", "Falta delegación o servicio en ARCA"),
    ("ficha", "Revisar el CUIT de la ficha"),
    ("pagina", "Falla de la página que siguió al reintentar"),
    ("robot", "Para revisar el robot"),
]


def grupo_falla(f: dict) -> str:
    q = f.get("que_hacer") or ""
    if q.startswith("cargar la"):
        return "sin_clave"
    if q.startswith("la clave no anda"):
        return "clave"
    if q.startswith("revisar el CUIT de la ficha"):
        return "ficha"
    if q.startswith(("revisar en ARCA", "habilitar el servicio")):
        return "delegacion"
    if q.startswith(("falla de la página", "ARCA pidió captcha", "falló en ")):
        return "pagina"
    return "robot"


QUIEN_GRUPO = {"sin_clave": "operadores: cargar la clave (o marcar No corresponde)",
               "clave": "operadores: pedir la clave nueva al cliente y cargarla",
               "delegacion": "operadores: delegar el servicio al estudio en ARCA (Administrador de Relaciones)",
               "ficha": "operadores: ver si el cliente es la persona o la empresa y corregir el CUIT en la ficha",
               "pagina": "Claude: falló también al reintentar; avisar para buscar otra forma de entrar",
               "robot": "Claude: mandar la pantalla (ver pantalla) para enseñarle al robot"}


def causa_falla(f: dict) -> str:
    """El problema sin lo propio de cada cliente (CUIT, fechas, números), para juntar los iguales (30/11/2026)."""
    t = re.sub(r"\b\d{2}-?\d{8}-?\d\b", "[CUIT]", f.get("texto") or "")
    t = re.sub(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b|\b\d{4}-\d{2}(-\d{2})?\b", "[fecha]", t)
    t = re.sub(r"(?<![\w])\d{3,}(?![\w])", "N", t)
    t = re.sub(r"https?://\S+", "[dirección]", t)
    return re.sub(r"\s+", " ", t).strip()[:160]


def _linea_base_apoc(cuit: str) -> list[str]:
    try:
        ap = apoc_12_meses(cuit)
    except Exception:
        return []
    if not ap["base"] or not ap["compras"]:
        return []
    t = f"{ap['iva_alto']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return [f"Base APOC (12 meses): {len(ap['compras'])} compra(s) a proveedores APOC, {len(ap['alto'])} posterior(es) a su "
            f"inclusión · crédito fiscal $ {t}"]


def resumen_riesgo_apoc(comps: list[dict]) -> list[str]:
    """Gaby 08/12/2026: en el cuadro de Compras y APOC, en letra chica: alto / medio / bajo, con el motivo y el crédito
    fiscal (el declarado en el Libro IVA; si no se computó, el que informa ARCA o Mis Comprobantes)."""
    niveles = {"Alto": [], "Medio": [], "Bajo": []}
    for o in comps:
        r = str(o.get("riesgo") or "")
        if not r:
            continue
        n = "Alto" if r.upper().startswith("ALTO") else "Medio" if r.startswith("Revisar") else "Bajo"
        niveles[n].append(o)
    out = []
    for n, lista in niveles.items():
        if not lista:
            continue
        motivos = []
        for o in lista:
            m = re.sub(r"^(ALTO|Bajo|Neutro)\s*[:(]?\s*", "", str(o["riesgo"]), flags=re.I).rstrip(")").strip()
            m = m or str(o["riesgo"])
            if m not in motivos:
                motivos.append(m)
        cf = sum(float(o["cf"]) if o.get("cf") is not None else
                 abs(float(o.get("iva") or 0)) * (-1 if o.get("nc") else 1) for o in lista)   # la NC resta
        cf_txt = f"{abs(cf):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        out.append(f"{n}: {len(lista)} · {'; '.join(motivos)} · crédito fiscal $ {cf_txt}")
    return out


def causas_fallas(fallas: list[dict]) -> list[dict]:
    """Gaby 30/11/2026: 'Para corregir' agrupado por causa (qué + problema), con cuántos clientes tiene cada una."""
    orden = [g for g, _ in GRUPOS_FALLA]
    grupos: dict = {}
    for f in fallas:
        k = (f["grupo"], f["nombre"], causa_falla(f))
        g = grupos.setdefault(k, {"grupo": f["grupo"], "nombre": f["nombre"], "causa": k[2], "que_hacer": f.get("que_hacer") or "",
                                  "quien": QUIEN_GRUPO.get(f["grupo"], ""), "clientes": [], "captura": None})
        g["clientes"].append({"cuit": f["cuit"], "razon_social": f.get("razon_social") or "", "parte": f["parte"]})
        if f.get("captura") and not g["captura"] and f["grupo"] not in ("sin_clave", "clave"):   # sin clave no hay pantalla que ver
            g["captura"] = (f["cuit"], f["captura"])
    out = list(grupos.values())
    for g in out:
        g["n"] = len(g["clientes"])
    return sorted(out, key=lambda g: (orden.index(g["grupo"]) if g["grupo"] in orden else 99, -g["n"], g["nombre"]))


_FALLAS_CACHE: dict = {}


def fallas_todos(solo: set | None = None) -> list[dict]:
    """30/11/2026 (Gaby): una falla de la página del organismo no se informa si al reintentar sale; solo si falló en dos o
    más corridas seguidas (la diaria y el repechaje, por ejemplo).
    07/12/2026: se guarda 2 minutos (los botones de Robots recalculaban todo en cada toque y la web no respondía)."""
    import time as _t
    k = tuple(sorted(solo)) if solo is not None else None
    c = _FALLAS_CACHE.get(k)
    if c and _t.time() - c[0] < 120:
        return [dict(x) for x in c[1]]
    out = _fallas_todos(solo)
    _FALLAS_CACHE[k] = (_t.time(), out)
    if len(_FALLAS_CACHE) > 50:
        _FALLAS_CACHE.clear()
    return [dict(x) for x in out]


def _fallas_todos(solo: set | None = None) -> list[dict]:
    out = []
    for c in lista_clientes(solo):
        for f in fallas(c["cuit"]):
            out.append({**f, "cuit": c["cuit"], "razon_social": c.get("razon_social") or "", "grupo": grupo_falla(f)})
    return out


# ---------------------------------------------------------------- paquete para la oficina (28/11/2026)
def paquete_oficina() -> dict | None:
    """Último paquete armado por el servidor para la máquina "robots" de la oficina (PUBLICO/paquete_oficina)."""
    d = os.path.join(PUBLICO, "paquete_oficina")
    tgz = sorted(glob.glob(os.path.join(d, "monitoreo_oficina_*.tgz")))
    if not tgz:
        return None
    tgz = sorted(tgz, key=os.path.getmtime)
    m = re.search(r"monitoreo_oficina_(\d{8})(?:-(\d{4}))?_(\w+)\.tgz$", tgz[-1])
    return {"archivo": os.path.basename(tgz[-1]), "version": m[3] if m else "",
            "fecha": (f"{m[1][6:8]}/{m[1][4:6]}/{m[1][:4]}" + (f" {m[2][:2]}:{m[2][2:]}" if m[2] else "")) if m else "",
            "script": os.path.exists(os.path.join(d, "actualizar_oficina.sh"))}


def _ruta_oficina() -> str:
    return os.path.join(os.environ.get("ROBOTS_WEB_DATOS", "/var/lib/robots-web"), "oficina.json")


def oficina_instalada() -> dict:
    return _leer(_ruta_oficina()) or {}


def marcar_oficina(version: str, por: str) -> None:
    with open(_ruta_oficina(), "w", encoding="utf-8") as f:
        json.dump({"version": version, "por": por, "fecha": datetime.now().isoformat(timespec="minutes")}, f)


def aviso_oficina(hoy: date | None = None) -> dict | None:
    """Sábados y domingos, si hay un paquete más nuevo que el instalado en la oficina."""
    hoy = hoy or date.today()
    p = paquete_oficina()
    if not p or hoy.weekday() < 5 or oficina_instalada().get("version") == p["version"]:
        return None
    return p


# ---------------------------------------------------------------- versiones esperando para instalarse (29/11/2026)
MINUTOS_PRUEBAS = 25            # el servidor revisa GitHub cada 5 minutos y las pruebas tardan unos 20


_GH_CACHE: dict = {}
REPO_GITHUB = "tdainman-code/monitoreo-fiscal"


def _pendientes_github(instalado: str) -> list[dict]:
    """Versiones de la rama main posteriores a la instalada, según GitHub (repositorio público; se guarda 5 minutos)."""
    import json as _j
    import urllib.request
    ahora_ts = datetime.now().timestamp()
    c = _GH_CACHE.get(instalado)
    if c and ahora_ts - c[0] < 300:
        return c[1]
    out: list = []
    try:
        req = urllib.request.Request(f"https://api.github.com/repos/{REPO_GITHUB}/compare/{instalado}...main",
                                     headers={"User-Agent": "monitoreo", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            d = _j.load(r)
        for x in reversed(d.get("commits") or []):
            out.append({"commit": x["sha"][:7], "fecha": (x.get("commit") or {}).get("committer", {}).get("date", ""),
                        "mensaje": ((x.get("commit") or {}).get("message") or "").splitlines()[0]})
    except Exception:
        out = []
    _GH_CACHE[instalado] = (ahora_ts, out)
    return out


def pendientes_instalar(ahora: datetime | None = None) -> dict | None:
    """Versiones subidas a GitHub que el servidor todavía no instaló, y cuándo se instalarían aproximadamente."""
    ahora = ahora or datetime.now()
    p = _leer(os.path.join(PUBLICO, "pendientes.json")) or {}
    v = _leer(os.path.join(PUBLICO, "version.json")) or {}
    nuevos = [n for n in p.get("nuevos") or [] if n.get("commit")]
    if not p and v.get("commit"):          # 14/12/2026: si la web no puede leer lo que anota el instalador, pregunta a GitHub
        nuevos = _pendientes_github(v["commit"])
    if not nuevos or nuevos[0]["commit"] == (v.get("commit") or "")[:7]:
        return None
    cambios = _leer(os.path.join(PUBLICO, "actualizaciones.json")) or []
    ult = next((c for c in cambios if c.get("commit") == nuevos[0]["commit"]), None)
    if ult and str(ult.get("estado", "")).startswith("rechazada"):
        return {"nuevos": nuevos, "estado": "rechazada", "texto": "fallaron las pruebas: no se instala hasta corregirla"}
    cur = corrida_en_curso()
    if cur:
        fin = cur.get("termina_aprox") or cur.get("termina_a_mas_tardar")
        try:
            eta = datetime.fromisoformat(fin) + timedelta(minutes=MINUTOS_PRUEBAS)
        except (TypeError, ValueError):
            eta = None
        return {"nuevos": nuevos, "estado": "esperando", "eta": eta.isoformat(timespec="minutes") if eta else "",
                "texto": f"espera que termine la {cur.get('nombre', 'corrida').lower()} (los robots no se cambian a mitad de una corrida)"}
    return {"nuevos": nuevos, "estado": "en camino", "eta": (ahora + timedelta(minutes=MINUTOS_PRUEBAS)).isoformat(timespec="minutes"),
            "texto": "no hay corrida en curso: se instala apenas pasen las pruebas"}
