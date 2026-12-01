"""Avisos de cuotas de planes de facilidades impagas (pedido de Gaby, 17/11/2026).

Reglas (días CORRIDOS desde el 1° vencimiento de la cuota; el pago tarda en verse en ARCA, por eso se espera):
  - Día 4 sin cancelar  -> aviso al ENCARGADO del cliente (contador a cargo del estudio), por mail y en la web
                           (pantalla "Avisos"). El encargado decide con un botón: "Enviar aviso al cliente" o
                           "Enviar aviso + VEP".
  - Día 15 sin cancelar -> RECORDATORIO al encargado (mail y web). Desde el 19/11/2026 (acordado entre Gaby y Tomás)
                           NADA va al cliente sin la aprobación del encargado: ni el aviso ni el VEP. Antes, el día 15
                           se mandaba solo.
  - Si la cuota aparece cancelada en una corrida posterior, el aviso queda "resuelto" y no se manda nada más.

Datos:
  - Planes: la última situación fiscal bajada (DATOS/<cuit>/situacion/<fecha>/resultado.json, Mis Facilidades).
  - Contactos: los publica la web en la bandeja (_contactos.txt): encargado (nombre y mail) y mails del cliente.
  - Estado de los avisos para la web: PUBLICO/avisos.json.
  - Mails: cola en DATOS/../correo/salida. Se mandan solo si existe la casilla configurada en
    /etc/robots/correo.json ({"host","puerto","usuario","clave","remitente","tls":true}); mientras tanto quedan en
    la cola con estado "esperando casilla" (la configura Tomás; ver nube/GUIA.md).
  - VEP: lo genera robot_vep_facilidades (cuando esté programado con las pantallas de Gaby); hasta entonces el
    aviso sale sin VEP y lo dice.

Uso:  python3 -m robots.avisos evaluar        (cada 30 minutos por cron; también manda la cola)
      python3 -m robots.avisos enviar          (solo manda la cola)
      python3 -m robots.avisos probar-correo tu@mail.com
"""
from __future__ import annotations

import datetime as dt
import glob
import json
import os
import re
import smtplib
import ssl
import sys
import uuid
from email.message import EmailMessage

DATOS = os.environ.get("ROBOTS_DATOS", "/var/lib/robots/datos")
PUBLICO = os.environ.get("ROBOTS_PUBLICO", "/var/lib/robots/publico")
BANDEJA = os.environ.get("ROBOTS_BANDEJA", "/var/lib/robots-bandeja")
CORREO_CFG = os.environ.get("ROBOTS_CORREO", "/etc/robots/correo.json")
SALIDA = os.environ.get("ROBOTS_CORREO_SALIDA", os.path.join(os.path.dirname(DATOS.rstrip("/")), "correo", "salida"))
DIAS_ENCARGADO = 4
DIAS_CLIENTE = 15
ANTIGUEDAD_MAX = 120          # no se avisan cuotas vencidas hace más de 120 días (ya deberían estar gestionadas)


# ---------------------------------------------------------------- utilidades
def _leer(ruta, defecto=None):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


def _guardar(ruta, d):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    tmp = ruta + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1, default=str)
    os.chmod(tmp, 0o640)
    os.replace(tmp, ruta)


def _fecha(v) -> dt.date | None:
    if isinstance(v, dt.date):
        return v
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(v or ""))
    if m:
        return dt.date(int(m[1]), int(m[2]), int(m[3]))
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", str(v or ""))
    return dt.date(int(m[3]), int(m[2]), int(m[1])) if m else None


def _pesos(x) -> str:
    try:
        return "$ " + f"{float(x):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return "—"


def _cuit_fmt(c: str) -> str:
    return f"{c[:2]}-{c[2:10]}-{c[10:]}" if len(c) == 11 else c


def contactos() -> dict:
    """{cuit: {"razon_social","encargado","encargado_nombre","encargado_email","emails_cliente":[...]}}"""
    return _leer(os.path.join(BANDEJA, "pedidos", "_contactos.txt"), {}) or {}


def _situacion(cuit: str) -> dict | None:
    rutas = sorted(glob.glob(os.path.join(DATOS, cuit, "situacion", "*", "resultado.json")))
    return _leer(rutas[-1]) if rutas else None


# ---------------------------------------------------------------- mails
def casilla() -> dict | None:
    c = _leer(CORREO_CFG)
    return c if isinstance(c, dict) and c.get("host") and c.get("remitente") else None


def encolar_mail(para: list[str], asunto: str, cuerpo: str, cc: list[str] | None = None, motivo: str = "",
                 adjuntos: list[str] | None = None, no_antes_de: str = "") -> str:
    para = [p for p in (para or []) if re.fullmatch(r"[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+", p or "")]
    m = {"id": uuid.uuid4().hex, "fecha": dt.datetime.now().isoformat(timespec="seconds"), "para": para,
         "cc": [c for c in (cc or []) if c and c not in para], "asunto": asunto, "cuerpo": cuerpo, "motivo": motivo,
         "adjuntos": adjuntos or [], "estado": "en cola" if para else "sin destinatario"}
    if no_antes_de:                                     # mails a clientes repartidos en horario de oficina (28/11/2026)
        m["no_antes_de"] = no_antes_de
    _guardar(os.path.join(SALIDA, f"{m['fecha'].replace(':', '')}_{m['id'][:8]}.json"), m)
    return m["id"]


def enviar_cola(solo_programados: bool = False) -> dict:
    """Manda los mails en cola. Sin casilla configurada, quedan 'esperando casilla'. Los que tienen 'no_antes_de'
    (mails a clientes, 28/11/2026) esperan a su hora; con solo_programados=True (cada minuto, desde pedidos.py) se
    mandan solo esos, para que salgan espaciados y no todos juntos a la media hora."""
    cfg = casilla()
    res = {"enviados": 0, "esperando": 0, "errores": 0}
    ahora = dt.datetime.now().isoformat(timespec="minutes")
    for ruta in sorted(glob.glob(os.path.join(SALIDA, "*.json"))):
        m = _leer(ruta)
        if not m or m.get("estado") not in ("en cola", "esperando casilla", "error"):
            continue
        if m.get("no_antes_de") and m["no_antes_de"] > ahora:
            continue
        if solo_programados and (not m.get("no_antes_de") or m.get("estado") == "error"):
            continue
        if not cfg:
            if m["estado"] != "esperando casilla":
                m["estado"] = "esperando casilla"
                _guardar(ruta, m)
            res["esperando"] += 1
            continue
        try:
            msg = EmailMessage()
            msg["From"] = cfg["remitente"]
            msg["To"] = ", ".join(m["para"])
            if m.get("cc"):
                msg["Cc"] = ", ".join(m["cc"])
            msg["Subject"] = m["asunto"]
            msg.set_content(m["cuerpo"])
            for a in m.get("adjuntos") or []:
                if os.path.exists(a):
                    with open(a, "rb") as f:
                        ext = os.path.splitext(a)[1].lower()
                        tipo = {".png": ("image", "png"), ".jpg": ("image", "jpeg"), ".xlsx": (
                            "application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet")}.get(ext, ("application", "pdf"))
                        msg.add_attachment(f.read(), maintype=tipo[0], subtype=tipo[1], filename=os.path.basename(a))
            puerto = int(cfg.get("puerto") or 587)
            if puerto == 465:
                s = smtplib.SMTP_SSL(cfg["host"], puerto, context=ssl.create_default_context(), timeout=60)
            else:
                s = smtplib.SMTP(cfg["host"], puerto, timeout=60)
                if cfg.get("tls", True):
                    s.starttls(context=ssl.create_default_context())
            with s:
                if cfg.get("usuario"):
                    s.login(cfg["usuario"], cfg.get("clave", ""))
                s.send_message(msg)
            m["estado"], m["enviado"] = "enviado", dt.datetime.now().isoformat(timespec="seconds")
            res["enviados"] += 1
        except Exception as e:                          # se reintenta en la próxima pasada
            m["estado"], m["error"] = "error", f"{type(e).__name__}: {e}"[:300]
            res["errores"] += 1
        _guardar(ruta, m)
    return res


def estado_mail(mid: str) -> str:
    for ruta in glob.glob(os.path.join(SALIDA, f"*_{mid[:8]}.json")):
        return (_leer(ruta) or {}).get("estado", "?")
    return "?"


# ---------------------------------------------------------------- textos
def _texto_cliente(a: dict, veps: list[dict], nota_vep: str) -> str:
    if veps:
        lineas = "\n".join(f"  - {v['medio']}: VEP N° {v['vep']} por $ {v.get('importe')}" for v in veps)
        linea_vep = (f"\nPara pagarla generamos el VEP (búsquenlo por su número en el home banking):\n{lineas}\n"
                     f"IMPORTANTE: el VEP vence HOY ({dt.date.today():%d/%m/%Y}) a las 24 h; después hay que generar otro.\n")
    else:
        linea_vep = f"\n{nota_vep}\n" if nota_vep else ""
    return (f"Estimados de {a['razon_social'] or _cuit_fmt(a['cuit'])}:\n\n"
            f"Les informamos que en ARCA figura IMPAGA la cuota {a['cuota']} del plan de facilidades de pago "
            f"N° {a['plan']}, con vencimiento el {_fecha(a['venc_1']):%d/%m/%Y}, por {_pesos(a['importe'])}"
            + (f" (con el 2° vencimiento: {_pesos(a['importe_2'])})" if a.get("importe_2") else "") + ".\n"
            "Si el plan acumula cuotas impagas, ARCA puede declarar su caducidad.\n"
            f"{linea_vep}\nSi ya la pagaron, desestimen este aviso (el pago puede demorar unos días en verse en ARCA).\n\n"
            "Saludos cordiales.\nEstudio")


def _texto_encargado(a: dict, etapa: str) -> str:
    base = (f"Cliente: {a['razon_social']} ({_cuit_fmt(a['cuit'])})\nPlan {a['plan']} — cuota {a['cuota']}, "
            f"vencida el {_fecha(a['venc_1']):%d/%m/%Y} ({a['dias']} días), {_pesos(a['importe'])}.\n"
            f"Estado en ARCA: {a['situacion']}.\n\n")
    if etapa == "encargado":
        return base + ("Pasaron 4 días del vencimiento y la cuota sigue sin cancelar.\n"
                       "Entrá a la web (Avisos) para enviarle el aviso al cliente, con o sin VEP.\n"
                       "Al cliente no le llega nada si no lo aprobás vos.")
    return base + ("Pasaron 15 días y sigue impaga. Al cliente no se le mandó nada: entrá a la web (Avisos) y aprobá "
                   "el envío del aviso, con o sin VEP.")


# ---------------------------------------------------------------- evaluación
def _cuotas_abiertas(cuit: str, hoy: dt.date):
    sit = _situacion(cuit) or {}
    mf = sit.get("mis_facilidades") or {}
    for p in mf.get("vigentes") or []:
        for c in p.get("detalle_cuotas") or []:
            v1 = _fecha(c.get("venc_1"))
            if not v1:
                continue
            yield p, c, v1


def evaluar(hoy: dt.date | None = None) -> dict:
    hoy = hoy or dt.date.today()
    ruta = os.path.join(PUBLICO, "avisos.json")
    avisos = {a["id"]: a for a in (_leer(ruta, []) or [])}
    cont = contactos()
    nuevos = auto = resueltos = 0
    cuits = sorted(n for n in os.listdir(DATOS) if re.fullmatch(r"\d{11}", n)) if os.path.isdir(DATOS) else []
    vistos = set()
    for cuit in cuits:
        info = cont.get(cuit) or {}
        if not info.get("razon_social"):
            try:
                from .almacen_claves import razon_social
                info = {**info, "razon_social": razon_social(cuit)}
            except Exception:
                pass
        for p, c, v1 in _cuotas_abiertas(cuit, hoy):
            aid = f"{cuit}:{p.get('numero')}:{c.get('cuota')}"
            vistos.add(aid)
            dias = (hoy - v1).days
            pagada = c.get("situacion") == "Pagada"
            a = avisos.get(aid)
            if a and pagada and a["estado"] != "resuelto":
                a.update(estado="resuelto", resuelto=hoy.isoformat(), detalle="la cuota figura cancelada en ARCA")
                resueltos += 1
                continue
            if pagada or dias < DIAS_ENCARGADO or dias > ANTIGUEDAD_MAX:
                continue
            if not a:
                a = avisos[aid] = {
                    "id": aid, "cuit": cuit, "razon_social": info.get("razon_social", ""), "plan": p.get("numero"),
                    "cuota": c.get("cuota"), "venc_1": v1.isoformat(), "venc_2": str(c.get("venc_2") or ""),
                    "importe": c.get("total_1"), "importe_2": c.get("total_2"), "creado": hoy.isoformat(),
                    "estado": "para el encargado", "historial": []}
                nuevos += 1
            a.update(dias=dias, situacion=c.get("situacion", ""), encargado=info.get("encargado", ""),
                     encargado_nombre=info.get("encargado_nombre", ""), razon_social=a.get("razon_social") or info.get("razon_social", ""))
            if a["estado"] == "para el encargado" and not a.get("mail_encargado"):
                a["mail_encargado"] = encolar_mail(
                    [info.get("encargado_email", "")], f"Cuota impaga: {a['razon_social'] or _cuit_fmt(cuit)} — plan {a['plan']}",
                    _texto_encargado(a, "encargado"), motivo=f"aviso {aid} (día {DIAS_ENCARGADO})")
                a["historial"].append({"fecha": hoy.isoformat(), "que": "aviso al encargado",
                                       "a": info.get("encargado_email") or "(el encargado no tiene mail cargado)"})
            if dias >= DIAS_CLIENTE and a["estado"] == "para el encargado" and not a.get("recordatorio_encargado"):
                # sin envío automático al cliente: el encargado aprueba con el botón (19/11/2026)
                a["recordatorio_encargado"] = encolar_mail(
                    [info.get("encargado_email", "")], f"SIGUE IMPAGA ({dias} días): {a['razon_social'] or _cuit_fmt(cuit)} — plan {a['plan']}",
                    _texto_encargado(a, "recordatorio"), motivo=f"aviso {aid} (día {DIAS_CLIENTE}, recordatorio)")
                a["historial"].append({"fecha": hoy.isoformat(), "que": f"recordatorio al encargado ({DIAS_CLIENTE} días)",
                                       "a": info.get("encargado_email") or "(el encargado no tiene mail cargado)"})
                auto += 1
    lista = sorted(avisos.values(), key=lambda a: (a["estado"] == "resuelto", -int(a.get("dias") or 0)))
    _guardar(ruta, lista[:2000])
    rev = avisar_revisiones(cont, cuits, hoy)
    try:
        avisar_iva_diferido(cont, cuits, hoy)
    except Exception:
        pass
    env = enviar_cola()
    return {"nuevos": nuevos, "automaticos": auto, "resueltos": resueltos, "revisiones": rev, "mails": env}


def _ultimo_json(cuit: str, carpeta: str) -> dict | None:
    import glob
    rutas = sorted(x for x in glob.glob(os.path.join(DATOS, cuit, carpeta, "*.json")) if not os.path.basename(x).startswith("_"))
    return _leer(rutas[-1]) if rutas else None


def revisiones(cuit: str) -> list[dict]:
    """Deuda histórica que el encargado tiene que revisar (mismas claves que la web: robots_web/datos.revisiones)."""
    out = []
    cm = _ultimo_json(cuit, "sifere_deuda") or {}
    for j, v in (cm.get("jurisdicciones") or {}).items():
        imp = [a for a in v.get("anticipos") or [] if a.get("impago") and "reciente" not in a.get("estado", "")]
        if imp:
            out.append({"clave": f"cm:{cuit}:{j}:{imp[-1]['anticipo']}:{len(imp)}", "tema": "Convenio Multilateral",
                        "texto": f"{j} {v.get('nombre', '')}: {len(imp)} anticipo(s) con saldo a favor del fisco y sin el pago "
                                 f"({imp[0]['anticipo']} a {imp[-1]['anticipo']}), {_pesos(v.get('deuda'))} sin actualizar"
                                 + (f"; saldos a favor del contribuyente: {_pesos(v.get('saldo_contribuyente'))}"
                                    if v.get("saldo_contribuyente") else "")})
    for org, carpeta in (("agip", "agip"), ("arba", "arba_dfe")):   # deuda y saldo a favor AGIP / ARBA (20/11/2026)
        rutas = sorted(__import__("glob").glob(os.path.join(DATOS, cuit, carpeta, "[0-9]*", "resultado.json")))
        res = _leer(rutas[-1]) if rutas else None
        for a in (res or {}).get("alertas") or []:
            if re.match(r"(AGIP|ARBA): (compensar|saldo a favor para recuperar|deuda en juicio)", a.get("tipo", "")):
                clave = f"{org}:{cuit}:" + re.sub(r"[^\w.:-]", "", (a["tipo"].split(":")[1] + ":" + "".join(re.findall(r"\d", a["texto"]))[:24]))[:58]
                out.append({"clave": clave, "tema": a["tipo"], "texto": a["texto"]})
    cc = _ultimo_json(cuit, "ccma") or {}             # monotributo: superó / cerca del tope (22/11/2026)
    al_m = [a for a in cc.get("alertas") or [] if a.get("tipo", "").startswith("Monotributo:")]
    if al_m:
        mo = cc.get("monotributo") or {}
        out.append({"clave": f"mono:{cuit}:{mo.get('categoria') or 'x'}:{round(mo.get('facturado') or 0)}",
                    "tema": al_m[0]["tipo"], "texto": al_m[0]["texto"]})
    pc = _leer(os.path.join(DATOS, cuit, "conciliacion", "percepciones.json")) or {}
    if pc.get("sin_comprobante"):                       # percepciones sin factura en el Libro IVA (21/11/2026)
        sc = pc["sin_comprobante"]
        out.append({"clave": f"perc:{cuit}:{round(pc.get('total_sin_comprobante') or 0)}:{len(sc)}",
                    "tema": "Percepciones sin factura en el Libro IVA",
                    "texto": f"{len(sc)} percepción(es) por {_pesos(pc.get('total_sin_comprobante'))} sin el comprobante en el "
                             f"Libro IVA (ni el gasto ni el crédito fiscal se computaron): buscar las facturas. Detalle en "
                             f"Relación débito crédito."})
    h = _ultimo_json(cuit, "sct_historico") or {}
    if h.get("saldos_recuperar"):                       # pagos mal hechos -> F.399 (19/11/2026)
        sr = h["saldos_recuperar"]
        out.append({"clave": f"sld:{cuit}:{round(h.get('saldos_recuperar_total') or 0)}:{len(sr)}",
                    "tema": "Saldos a recuperar (F.399)",
                    "texto": f"Pago en demasía, reimputable por F.399, por {_pesos(h.get('saldos_recuperar_total'))}: "
                             + "; ".join(f"{x['impuesto']} {x['periodo'][4:6]}/{x['periodo'][:4]} {_pesos(x['sld'])}" for x in sr[:8])
                             + ". Reimputarlos con el F.399 a los períodos que se deben"
                             + ("; deuda en otros impuestos: " + "; ".join(f"{k} {_pesos(v)}" for k, v in
                                sorted((h.get("por_impuesto") or {}).items(), key=lambda x: -x[1])[:4] if v)
                                if any((h.get("por_impuesto") or {}).values()) else "") + "."})
    if h.get("deudas"):
        out.append({"clave": f"sct:{cuit}:{round(h.get('deuda_total') or 0)}:{len(h['deudas'])}", "tema": "Cuentas Tributarias",
                    "texto": f"Estado de cumplimiento: {len(h['deudas'])} período(s)/concepto(s) con deuda por "
                             f"{_pesos(h.get('deuda_total'))} en " + ", ".join(list(h.get("por_impuesto") or {})[:6])})
    return out


def avisar_revisiones(cont: dict, cuits: list[str], hoy: dt.date) -> int:
    """Un mail al encargado por cada deuda histórica NUEVA (una sola vez por clave). La marca de "visto, me ocupo"
    la pone el encargado en la web."""
    ruta = os.path.join(PUBLICO, "revisiones.json")
    hechas = _leer(ruta, {}) or {}
    n = 0
    for cuit in cuits:
        info = cont.get(cuit) or {}
        for x in revisiones(cuit):
            if x["clave"] in hechas:
                continue
            nombre = info.get("razon_social") or _cuit_fmt(cuit)
            historica = x["clave"].split(":")[0] in ("cm", "sct")
            cuerpo = (f"Hola {info.get('encargado_nombre') or ''}:\n\nEl robot encontró en {nombre} "
                      f"({_cuit_fmt(cuit)}) algo que hay que revisar:\n\n{x['tema']}: {x['texto']}\n\n"
                      + ("Es capital sin actualizar (no es la deuda de hoy). Fijate si está compensada, en un plan o si hay que "
                         "pagarla, y marcala \"Visto, me ocupo\" en la ficha del cliente.\n" if historica else
                         "Ocupate y marcalo \"Visto, me ocupo\" en la ficha del cliente (Deuda histórica).\n"))
            hechas[x["clave"]] = {"fecha": hoy.isoformat(), "cuit": cuit,
                                  "mail": encolar_mail([info.get("encargado_email", "")], f"Para revisar: {nombre} — {x['tema']}",
                                                       cuerpo, motivo=f"revisión {x['clave']}")}
            n += 1
    _guardar(ruta, hechas)
    return n


def mail_vep_deuda(cuit: str, v: dict, por: str) -> str:
    """Mail al cliente con el VEP de deuda generado desde la web (copia al encargado)."""
    info = contactos().get(cuit) or {}
    para = info.get("emails_cliente") or []
    if not para:
        return "el cliente no tiene mails cargados (no se envió)"
    nombre = info.get("razon_social") or _cuit_fmt(cuit)
    renglones = "\n".join(f"  · {c.get('impuesto')} — {c.get('concepto')} — período {c.get('periodo')}"
                          for c in v.get("conceptos") or [])
    cuerpo = (f"Estimados {nombre}:\n\nLes enviamos el VEP para pagar la siguiente deuda con ARCA:\n\n{renglones}\n\n"
              f"Número de VEP: {v['vep']}\nImporte: {_pesos(v.get('importe'))}\nMedio de pago: {v.get('medio')}\n\n"
              "IMPORTANTE: el VEP vence HOY a las 24 h. Para pagarlo, ingresen a su home banking, sección pagos AFIP/ARCA "
              "(VEP), y búsquenlo por el número.\n\nSaludos,\nEl estudio")
    mid = encolar_mail(para, f"VEP ARCA {v['vep']} — {nombre} (vence hoy)", cuerpo,
                       cc=[info.get("encargado_email", "")], motivo=f"VEP deuda {cuit} por {por}")
    return f"mail al cliente ({', '.join(para)}): {estado_mail(mid)}"


DIAS_IVA_DIFERIDO = 10


def iva_por_vencer(cuit: str, hoy: dt.date) -> list[dict]:
    """Compatibilidad: solo el IVA diferido."""
    return [d for d in por_vencer_avisables(cuit, hoy) if d["tipo_aviso"] == "IVA diferido"]


def _es_iva(d):
    return re.match(r"\s*0*30\b|.*\bIVA\b", str(d.get("impuesto") or ""), re.I)


def _es_anticipo(d):
    return re.search(r"anticip|\b191\b", f"{d.get('concepto') or ''} {d.get('subconcepto') or ''}", re.I)


def es_iva_90(d: dict) -> bool:
    """IVA con el beneficio de pago a 90 días (Gaby 26/11/2026): obligación de IVA de la DDJJ (no intereses ni
    anticipos) cuyo vencimiento cae 3 meses o más después del período (lo normal es el mes siguiente)."""
    if not _es_iva(d) or _es_anticipo(d):
        return False
    if re.search(r"\b0*51\b|inter[eé]s", f"{d.get('concepto') or ''} {d.get('subconcepto') or ''}", re.I):
        return False
    per = re.sub(r"\D", "", str(d.get("periodo") or ""))
    v = _fecha(d.get("vencimiento"))
    if len(per) < 6 or not v or not 1 <= int(per[4:6]) <= 12:
        return False
    return (v.year * 12 + v.month) - (int(per[:4]) * 12 + int(per[4:6])) >= 3


def por_vencer_avisables(cuit: str, hoy: dt.date) -> list[dict]:
    """Lo que se le avisa al responsable 10 días antes (pedido de Gaby 20/11/2026), de Cuentas Tributarias:
      - IVA diferido (pago a 90 días): obligaciones de IVA de la solapa Deudas todavía no vencidas;
      - ANTICIPOS (Ganancias, Bienes Personales...): de la solapa Deudas si figuran con importe, y si no de la
        solapa Vencimientos (concepto 191 - ANTICIPOS, detalle PAGO), que no trae importe."""
    sct = (_situacion(cuit) or {}).get("sct") or {}
    out, vistos = [], set()
    for d in sct.get("deudas") or []:
        v = _fecha(d.get("vencimiento"))
        if not v or v < hoy or not (d.get("total") or d.get("capital")):
            continue
        tipo = "IVA diferido" if es_iva_90(d) else "Anticipo" if _es_anticipo(d) and not _es_iva(d) else None
        if tipo:
            out.append({**d, "venc": v, "tipo_aviso": tipo, "importe": d.get("total") or d.get("capital")})
            vistos.add((str(d.get("impuesto"))[:3], str(d.get("periodo")), str(d.get("cuota")), v))
    for d in sct.get("vencimientos") or []:
        v = _fecha(d.get("vencimiento"))
        if not v or v < hoy or not _es_anticipo(d) or not re.search(r"pago", str(d.get("detalle") or ""), re.I):
            continue
        if (str(d.get("impuesto"))[:3], str(d.get("periodo")), str(d.get("cuota")), v) in vistos:
            continue
        out.append({**d, "venc": v, "tipo_aviso": "Anticipo", "importe": None})
    return out


def avisar_iva_diferido(cont: dict, cuits: list[str], hoy: dt.date) -> int:
    """Mail al RESPONSABLE (encargado) del cliente 10 días corridos antes del vencimiento de cada IVA diferido y de
    cada anticipo, una sola vez, para que él le avise al cliente (al cliente no se le manda nada)."""
    ruta = os.path.join(PUBLICO, "iva_diferido.json")
    hechos = _leer(ruta, {}) or {}
    n = 0
    for cuit in cuits:
        info = cont.get(cuit) or {}
        for d in por_vencer_avisables(cuit, hoy):
            faltan = (d["venc"] - hoy).days
            clave = f"{cuit}:{d['tipo_aviso']}:{str(d.get('impuesto'))[:4]}:{d.get('periodo')}:{d.get('cuota')}:{d['venc'].isoformat()}"
            viejo = f"{cuit}:{d.get('periodo')}:{d.get('cuota')}:{d['venc'].isoformat()}"     # clave de antes (solo IVA)
            if faltan > DIAS_IVA_DIFERIDO or clave in hechos or (d["tipo_aviso"] == "IVA diferido" and viejo in hechos):
                continue
            nombre = info.get("razon_social") or _cuit_fmt(cuit)
            if d["tipo_aviso"] == "IVA diferido":            # 26/11/2026: se genera el VEP y después se avisa
                pid = encolar_vep_iva90(cuit, d)
                if pid:
                    hechos[clave] = {"fecha": hoy.isoformat(), "cuit": cuit, "importe": d.get("importe"),
                                     "tipo": d["tipo_aviso"], "pedido_vep": pid}
                    n += 1
                    continue
            que = (f"IVA diferido, período {d.get('periodo_txt') or d.get('periodo')}" if d["tipo_aviso"] == "IVA diferido"
                   else f"anticipo {d.get('cuota') or ''} de {d.get('impuesto') or ''} ({d.get('periodo_txt') or d.get('periodo')})")
            imp = f", {_pesos(d['importe'])}" if d.get("importe") else " (el importe no figura en Cuentas Tributarias)"
            cuerpo = (f"Hola {info.get('encargado_nombre') or ''}:\n\n{nombre} ({_cuit_fmt(cuit)}) tiene {que} que vence el "
                      f"{d['venc']:%d/%m/%Y} (en {faltan} días){imp}.\n\nAvisale al cliente para que lo pague a término. "
                      "Al cliente el sistema no le manda nada.\n")
            hechos[clave] = {"fecha": hoy.isoformat(), "cuit": cuit, "importe": d.get("importe"), "tipo": d["tipo_aviso"],
                             "mail": encolar_mail([info.get("encargado_email", "")],
                                                  f"{d['tipo_aviso']} vence el {d['venc']:%d/%m}: {nombre}", cuerpo,
                                                  motivo=f"por vencer {clave}")}
            n += 1
    _guardar(ruta, hechos)
    return n


def encolar_vep_iva90(cuit: str, d: dict) -> str | None:
    """Deja en la bandeja de pedidos la generación del VEP del IVA a 90 días (lo toma pedidos.py con el candado de
    las corridas). None si no se pudo (entonces se manda el aviso de siempre, sin VEP)."""
    try:
        from .pedidos import PEDIDOS
        p = {"id": uuid.uuid4().hex, "fecha": dt.datetime.now().isoformat(timespec="seconds"), "por": "automático",
             "cuit": cuit, "robot": "vep_iva90", "periodo": re.sub(r"\D", "", str(d.get("periodo") or ""))[:6],
             "periodo_txt": d.get("periodo_txt") or "", "vencimiento": d["venc"].isoformat(),
             "importe": d.get("capital") or d.get("importe")}
        ruta = os.path.join(PEDIDOS, f"{p['fecha'].replace(':', '')}_{p['id'][:8]}.json")
        with open(ruta + ".tmp", "w", encoding="utf-8") as f:
            json.dump(p, f)
        os.replace(ruta + ".tmp", ruta)
        return p["id"]
    except Exception:
        return None


def vep_iva90(p: dict) -> str:
    """Genera el VEP del IVA a 90 días (uno por medio de pago del cliente) y le avisa al ENCARGADO que hay VEP
    pendientes en el sistema (Gaby 26/11/2026). Al cliente no se le manda nada. Si no se pudo, igual le avisa."""
    info = contactos().get(p["cuit"]) or {}
    veps, error = [], ""
    medios = info.get("medios_vep") or []
    if not medios:
        error = "el cliente no tiene cargado el medio de pago del VEP en 'Datos del cliente'"
    else:
        try:
            from . import robot_vep_iva90
            veps = robot_vep_iva90.correr(p["cuit"], p["periodo"], p["vencimiento"], p.get("importe"), medios)
        except Exception as e:
            error = f"{type(e).__name__}: {str(e)[:200]}"
    return mail_vep_iva90(p, veps, error)


def mail_vep_iva90(p: dict, veps: list[dict], error: str = "") -> str:
    info = contactos().get(p["cuit"]) or {}
    nombre = info.get("razon_social") or _cuit_fmt(p["cuit"])
    venc = dt.date.fromisoformat(p["vencimiento"])
    per = p.get("periodo_txt") or f"{p['periodo'][4:6]}/{p['periodo'][:4]}"
    if veps:
        renglones = "\n".join(f"  · VEP N° {v['vep']} — {v.get('medio')} — {_pesos(v.get('importe'))}"
                               + (f" (el VEP vence el {v['vence_vep']})" if v.get("vence_vep") else "") for v in veps)
        cuerpo = (f"Hola {info.get('encargado_nombre') or ''}:\n\n{nombre} ({_cuit_fmt(p['cuit'])}) tiene el IVA del período "
                  f"{per} con el beneficio de pago a 90 días, que vence el {venc:%d/%m/%Y}.\n\nYa quedó generado:\n{renglones}\n\n"
                  "Está en la ficha del cliente (VEPs generados desde el sistema), con la captura de ARCA. "
                  "Avisale al cliente para que lo pague a término. Al cliente el sistema no le manda nada.\n")
        asunto = f"VEP IVA 90 días pendiente de pago: {nombre} (vence {venc:%d/%m})"
        res = "OK " + ", ".join(f"VEP {v['vep']} ({v.get('medio')})" for v in veps)
    else:
        imp = f" por {_pesos(p.get('importe'))}" if p.get("importe") else ""
        cuerpo = (f"Hola {info.get('encargado_nombre') or ''}:\n\n{nombre} ({_cuit_fmt(p['cuit'])}) tiene el IVA del período "
                  f"{per} con el beneficio de pago a 90 días{imp}, que vence el {venc:%d/%m/%Y}.\n\n"
                  f"El sistema no pudo generar el VEP: {error}.\nHay que generarlo a mano en ARCA (Presentación de DDJJ y "
                  "Pagos -> Gestión de VEP -> Generar VEP -> Desde deuda) y avisarle al cliente.\n")
        asunto = f"IVA 90 días vence el {venc:%d/%m}: {nombre} (VEP NO generado)"
        res = f"sin VEP: {error}"
    mid = encolar_mail([info.get("encargado_email", "")], asunto, cuerpo, motivo=f"VEP IVA 90 {p['cuit']} {p['periodo']}")
    return f"{res} · mail al encargado: {estado_mail(mid)}"


def vep_programado() -> bool:
    try:
        from . import robot_vep_facilidades  # noqa: F401
        return True
    except ImportError:
        return False


def enviar_al_cliente(a: dict, info: dict, con_vep: bool, por: str) -> None:
    """Encola el aviso al cliente (copia al encargado). Con VEP: lo genera en ARCA en este momento (vence hoy a las 24 h)
    por cada medio de pago del cliente. Se llama con el candado de las corridas tomado (pedidos.py)."""
    veps, nota = [], ""
    if con_vep:
        medios = info.get("medios_vep") or []
        if not medios:
            nota = ""
            a["vep"] = "sin VEP: falta cargar el medio de pago del VEP en 'Datos del cliente'"
        elif not vep_programado():
            a["vep"] = "pendiente: falta programar la generación del VEP"
        else:
            from . import robot_vep_facilidades
            try:
                veps = robot_vep_facilidades.correr(a["cuit"], str(a["plan"]), int(a["cuota"]), medios)
                a["vep"] = ", ".join(f"{v['medio']} N° {v['vep']}" for v in veps) or "ARCA no generó el VEP"
            except Exception as e:
                a["vep"] = f"no se pudo generar ({type(e).__name__}: {str(e)[:150]})"
    else:
        a["vep"] = "sin VEP"
    mid = encolar_mail(info.get("emails_cliente") or [],
                       f"Aviso: cuota impaga del plan de facilidades {a['plan']}" + (" — VEP para pagar HOY" if veps else ""),
                       _texto_cliente(a, veps, nota), cc=[info.get("encargado_email", "")],
                       motivo=f"aviso {a['id']} al cliente ({por})")
    a["estado"] = "enviado al cliente"
    a["mail_cliente"] = mid
    a["veps"] = veps
    a.setdefault("historial", []).append({
        "fecha": dt.date.today().isoformat(), "que": f"aviso al cliente{' + VEP' if con_vep else ''} — {por}",
        "a": ", ".join(info.get("emails_cliente") or []) or "(el cliente no tiene mails cargados)"})


def _pedir_vep_automatico(a: dict) -> None:
    """Día 15: el VEP necesita entrar a ARCA (candado de corridas + pantalla virtual): se deja un pedido para
    robots.pedidos, que genera el VEP y manda el aviso al cliente."""
    carpeta = os.path.join(BANDEJA, "pedidos")
    p = {"id": uuid.uuid4().hex, "fecha": dt.datetime.now().isoformat(timespec="seconds"), "por": "automático (15 días)",
         "cuit": a["cuit"], "robot": "aviso_vep", "aviso": a["id"]}
    ruta = os.path.join(carpeta, f"{p['fecha'].replace(':', '')}_{p['id'][:8]}.json")
    with open(ruta + ".tmp", "w", encoding="utf-8") as f:
        json.dump(p, f)
    os.replace(ruta + ".tmp", ruta)
    a["estado"] = "VEP en preparación (15 días)"


def accion_web(aviso_id: str, con_vep: bool, por: str) -> str:
    """Botón del encargado en la web: 'Enviar aviso al cliente' / 'Enviar aviso + VEP'."""
    ruta = os.path.join(PUBLICO, "avisos.json")
    lista = _leer(ruta, []) or []
    a = next((x for x in lista if x["id"] == aviso_id), None)
    if not a:
        return "aviso inexistente"
    if a["estado"] not in ("para el encargado", "VEP en preparación (15 días)"):
        return f"el aviso ya está '{a['estado']}'"
    info = contactos().get(a["cuit"]) or {}
    enviar_al_cliente(a, info, con_vep, por=f"pedido por {por}")
    _guardar(ruta, lista)
    enviar_cola()
    return "OK " + a["vep"]


def mail_cliente(p: dict) -> str:
    """Mail personalizado aprobado en la web (28/11/2026). Copia al encargado; con el VEP adjunto si corresponde."""
    info = contactos().get(p["cuit"]) or {}
    adj = []
    if p.get("adjunto_vep") and re.fullmatch(r"[\w.-]{1,120}", p["adjunto_vep"]):
        png = os.path.join(DATOS, p["cuit"], "vep", p["adjunto_vep"] + ".png")
        if os.path.exists(png):
            adj.append(png)
    mid = encolar_mail(p["para"], p["asunto"], p["cuerpo"], cc=[info.get("encargado_email", "")],
                       motivo=f"mail al cliente {p.get('tipo')} {p['cuit']} (aprobó {p.get('por')})", adjuntos=adj,
                       no_antes_de=p.get("no_antes_de") or "")
    return f"OK programado para {str(p.get('no_antes_de') or 'ya').replace('T', ' ')} ({estado_mail(mid)})"


def escalar_borradores(p: dict) -> str:
    """Borradores de mails sin decidir: a los 2 días hábiles al encargado; desde los 4, también a los administradores."""
    cont = contactos()
    us = {}
    for b in p.get("borradores") or []:
        us.setdefault(b.get("encargado") or "", []).append(b)
    n = 0
    for enc, lista in us.items():
        mail = next((i.get("encargado_email") for i in cont.values() if isinstance(i, dict) and i.get("encargado") == enc
                     and i.get("encargado_email")), "")
        if enc and mail:
            cuerpo = "Hay mails a clientes esperando que los revises en el sistema (Más -> Mails a clientes):\n\n" + "\n".join(
                f"  · {b.get('razon_social') or b.get('cuit')}: {b.get('asunto')} ({b.get('dias')} días hábiles)" for b in lista)
            encolar_mail([mail], f"{len(lista)} mail(s) a clientes esperando tu revisión", cuerpo, motivo="escalamiento borradores")
            n += 1
    viejos = [b for b in p.get("borradores") or [] if int(b.get("dias") or 0) >= 4 or not b.get("encargado")]
    if viejos and cont.get("_admins"):
        cuerpo = "Mails a clientes sin decidir hace 4 días hábiles o más (o sin encargado):\n\n" + "\n".join(
            f"  · {b.get('razon_social') or b.get('cuit')}: {b.get('asunto')} — encargado {b.get('encargado') or 'sin asignar'} "
            f"({b.get('dias')} días hábiles)" for b in viejos)
        encolar_mail(cont["_admins"], f"{len(viejos)} mail(s) a clientes sin decidir", cuerpo, motivo="escalamiento borradores")
        n += 1
    enviar_cola()
    return f"OK {n} aviso(s)"


def reset_clave(p: dict) -> str:
    """Link para poner una clave nueva en la web (1/12/2026). Solo a mails de administradores (los publica la web)."""
    cont = contactos()
    if p.get("para") not in (cont.get("_admins") or []):
        return "rechazado: el mail no es de un administrador"
    encolar_mail([p["para"]], "Monitoreo fiscal: link para poner una clave nueva",
                 "Pediste cambiar la clave del Monitoreo fiscal. Entrá a este link (vale 30 minutos y una sola vez):\n\n"
                 f"{p['link']}\n\nSi no lo pediste vos, ignorá este mail y avisale a Tomás.", motivo="cambio de clave")
    enviar_cola()
    return "OK enviado"


def aviso_vencimientos_anuales(p: dict) -> str:
    """Presentaciones anuales y regímenes de información (Gaby 30/11/2026): 20, 15 y 10 días antes al encargado; con 5
    días o menos y sin marcar presentada, también a los administradores y al supervisor."""
    cont = contactos()
    porenc: dict = {}
    for x in p.get("encargado") or []:
        porenc.setdefault(x.get("encargado") or "", []).append(x)
    n = 0
    linea = lambda x: f"  · {x.get('razon_social') or x.get('cuit')}: {x.get('nombre')} vence el {x.get('fecha')} ({x.get('dias')} días)"
    for enc, lista in porenc.items():
        mail = next((i.get("encargado_email") for i in cont.values() if isinstance(i, dict) and i.get("encargado") == enc
                     and i.get("encargado_email")), "")
        if enc and mail:
            encolar_mail([mail], f"Vencimientos anuales: {len(lista)} en los próximos días",
                         "Presentaciones anuales y regímenes de información de tus clientes que vencen pronto "
                         "(cuando estén presentadas, marcalas en el sistema: Más -> Vencimientos anuales):\n\n"
                         + "\n".join(linea(x) for x in lista), motivo="vencimientos anuales")
            n += 1
    urg = p.get("urgentes") or []
    para = list(dict.fromkeys((cont.get("_admins") or []) + (cont.get("_supervisores") or [])))
    if urg and para:
        encolar_mail(para, f"URGENTE: {len(urg)} vencimiento(s) anual(es) en 5 días o menos sin presentar",
                     "Sin marcar como presentadas en el sistema (Más -> Vencimientos anuales):\n\n"
                     + "\n".join(linea(x) + f" — encargado {x.get('encargado') or 'sin asignar'}" for x in urg),
                     motivo="vencimientos anuales urgentes")
        n += 1
    enviar_cola()
    return f"OK {n} aviso(s)"


def mail_dfe(p: dict) -> str:
    """Tablero DFE: reenvío de una comunicación al cliente (copia al encargado) o alerta a los administradores."""
    cont = contactos()
    info = cont.get(p["cuit"]) or {}
    n = {k: str(v)[:300] for k, v in (p.get("notif") or {}).items()}
    try:
        from .almacen_claves import razon_social
        rs = razon_social(p["cuit"]) or _cuit_fmt(p["cuit"])
    except Exception:
        rs = _cuit_fmt(p["cuit"])
    detalle = (f"Organismo: {n.get('origen')} {('— ' + n['organismo']) if n.get('organismo') and n.get('organismo') != n.get('origen') else ''}\n"
               f"Fecha: {n.get('fecha')}\nAsunto: {n.get('asunto')}\nEstado: {n.get('estado')}\n")
    if p["a"] == "cliente":
        para, cc = info.get("emails_cliente") or [], [info.get("encargado_email", "")]
        asunto = f"Comunicación de {n.get('origen')} en su domicilio fiscal electrónico"
        cuerpo = (f"Estimados de {rs}:\n\nLes informamos que recibieron una comunicación en su domicilio fiscal "
                  f"electrónico:\n\n{detalle}\nNos ponemos en contacto para ver los pasos a seguir.\n\nSaludos cordiales.\nEstudio")
    else:
        para, cc = cont.get("_admins") or [], []
        asunto = f"Alerta DFE: {rs} — {n.get('asunto', '')[:80]}"
        cuerpo = (f"{p.get('por_nombre') or p.get('por')} marcó esta comunicación para revisar:\n\nCliente: {rs} "
                  f"({_cuit_fmt(p['cuit'])})\n{detalle}{('Motivo: ' + n['motivo']) if n.get('motivo') else ''}\n")
    mid = encolar_mail(para, asunto, cuerpo, cc=cc, motivo=f"DFE {p['a']} {p['cuit']} (pedido por {p.get('por')})")
    enviar_cola()
    est = estado_mail(mid)
    if not para:
        return "sin destinatario: " + ("el cliente no tiene mails cargados" if p["a"] == "cliente" else "ningún admin tiene mail")
    return f"OK mail {est}"


def main(argv=None):
    a = (argv if argv is not None else sys.argv[1:]) or ["evaluar"]
    if a[0] == "evaluar":
        print(evaluar())
    elif a[0] == "enviar":
        print(enviar_cola())
    elif a[0] == "probar-correo" and len(a) > 1:
        encolar_mail([a[1]], "Prueba del monitoreo fiscal", "Si llegó este mail, la casilla está bien configurada.",
                     motivo="prueba")
        print(enviar_cola())
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
