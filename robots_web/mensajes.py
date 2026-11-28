"""Mails personalizados a clientes (especificación de Gabriel del 28/11/2026, primera etapa).

Cada mail se arma con bloques: saludo + (toque de fecha) + apertura + cuerpo con los datos + cierre + firma. Saludo,
apertura, cierre y toques tienen variantes editables desde la pantalla (Más -> Mails a clientes -> Plantillas); al mismo
cliente no se le repite saludo ni cierre en sus últimos 3 envíos. Voseo y buena onda, firma "Daniela – Atención al
cliente" (configurable).
Todo queda en BORRADOR: alguien lo lee, lo puede editar y decide "enviar sí / no" (la proyección de IVA, solo el
encargado del cliente o un administrador). Por tipo se puede pasar a modo automático. El envío lo hace el robot, de a uno,
en horario de oficina (lunes a viernes de 9 a 18) con minutos al azar entre mail y mail.
Sin IA por ahora (punto abierto de la especificación): solo variantes.
Datos: ROBOTS_WEB_DATOS/mensajes/{plantillas,config,borradores,historial}.json
"""
from __future__ import annotations

import json
import os
import random
import re
import uuid
from datetime import date, datetime, timedelta

from . import datos

BASE = os.path.join(os.environ.get("ROBOTS_WEB_DATOS", "/var/lib/robots-web"), "mensajes")

TIPOS = {
    "relacion_dc": "Cómo te ven ARCA y los organismos (relación débito / crédito)",
    "proyeccion_iva": "Proyección del IVA del mes",
    "vep": "VEP pendiente / deuda",
    "vencimientos": "Vencimientos próximos",
}
SOLO_ENCARGADO = {"proyeccion_iva"}         # la decide el encargado del cliente (o un administrador)
NO_REPETIR = 3

DEFECTO = {
    "saludo": [
        "¡Hola {nombre}! ¿Cómo andás?", "Buen día {nombre}, ¿todo bien?", "Hola {nombre}, espero que estés bárbaro.",
        "¡Hola {nombre}! ¿Cómo va todo?", "Hola {nombre}, ¿cómo estás?", "¡Buenas {nombre}! ¿Cómo venís?",
        "Hola {nombre}, ¿qué tal?", "¡Hola {nombre}! Espero que andes muy bien.", "Buen día {nombre}, ¿cómo va la semana?",
        "Hola {nombre}, ¿cómo te trata el mes?", "¡Qué tal {nombre}! Espero que todo marche bien.",
        "Hola {nombre}, te mando un saludo grande.",
    ],
    "apertura": [
        "Te paso el resumen de cómo venís este mes.", "Como todos los meses, te cuento cómo te ven los organismos.",
        "Te escribo con las novedades del mes.", "Te dejo un resumen corto para que lo tengas a mano.",
        "Te comparto cómo viene todo por acá.", "Te acerco la información de este mes.",
        "Te cuento lo que estuvimos viendo.", "Te mando lo que tenemos de este mes, así estás al tanto.",
        "Va el resumen de siempre, para que lo tengas presente.", "Te paso un pantallazo de cómo venís.",
    ],
    "cierre": [
        "Cualquier duda me escribís.", "Si querés lo charlamos, avisame.", "Quedo atenta a lo que necesites.",
        "Si algo no te cierra, escribime y lo vemos.", "Cualquier cosa estoy por acá.",
        "Si tenés alguna consulta, contestame este mail y lo vemos.", "Lo que necesites, avisame.",
        "Si querés que lo veamos juntos, coordinamos un llamado.", "Ante cualquier duda, acá estoy.",
        "Avisame si te sirve o si querés que te explique algo.",
    ],
    "toque_fiestas": ["¡Que pases unas muy lindas fiestas!", "Te deseamos unas felices fiestas desde el estudio.",
                      "Ya casi terminamos el año: ¡felices fiestas!"],
    "toque_inicio_anio": ["¡Feliz año nuevo! Arrancamos con todo.", "Que este año venga con muchas cosas buenas."],
    "toque_inicio_mes": ["Arrancamos el mes, así que te paso lo de siempre.", "Empezamos un mes nuevo."],
    "toque_vacaciones": ["Espero que puedas descansar un poco en estas semanas.", "Ojalá estés disfrutando el verano."],
}
BLOQUES = {"saludo": "Saludo", "apertura": "Apertura", "cierre": "Cierre", "toque_fiestas": "Toque: fiestas (15 al 31/12)",
           "toque_inicio_anio": "Toque: comienzo de año (1 al 10/1)", "toque_inicio_mes": "Toque: comienzo de mes (días 1 a 5)",
           "toque_vacaciones": "Toque: vacaciones (enero y febrero)"}


# ---------------------------------------------------------------- archivos
def _ruta(n: str) -> str:
    os.makedirs(BASE, exist_ok=True)
    return os.path.join(BASE, n)


def _leer(n: str, defecto):
    try:
        with open(_ruta(n), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


def _guardar(n: str, v) -> None:
    r = _ruta(n)
    with open(r + ".tmp", "w", encoding="utf-8") as f:
        json.dump(v, f, ensure_ascii=False, indent=1, default=str)
    os.replace(r + ".tmp", r)


def plantillas() -> dict:
    p = _leer("plantillas.json", {})
    return {k: [x for x in (p.get(k) or v) if x.strip()] or v for k, v in DEFECTO.items()}


def guardar_plantillas(bloque: str, texto: str) -> None:
    if bloque not in DEFECTO:
        raise ValueError("bloque inválido")
    p = _leer("plantillas.json", {})
    p[bloque] = [l.strip() for l in texto.splitlines() if l.strip()][:40]
    _guardar("plantillas.json", p)


def config() -> dict:
    c = _leer("config.json", {})
    return {"firma": c.get("firma") or "Daniela – Atención al cliente",
            "modo": {t: (c.get("modo") or {}).get(t, "borrador") for t in TIPOS}}


def guardar_config(firma: str, modos: dict) -> None:
    _guardar("config.json", {"firma": (firma or "").strip()[:120],
                             "modo": {t: "automatico" if modos.get(t) == "automatico" else "borrador" for t in TIPOS}})


def borradores() -> list[dict]:
    return _leer("borradores.json", [])


def _guardar_borradores(b: list[dict]) -> None:
    _guardar("borradores.json", b[-3000:])


def historial(cuit: str | None = None) -> list[dict]:
    h = _leer("historial.json", [])
    return [x for x in h if not cuit or x.get("cuit") == cuit]


# ---------------------------------------------------------------- armado
def _pesos(v) -> str:
    try:
        return "$ " + f"{float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return "—"


def _per(p: str) -> str:
    """'2026-10' -> '10/2026'."""
    m = re.fullmatch(r"(\d{4})-(\d{2})", str(p or ""))
    return f"{m[2]}/{m[1]}" if m else str(p or "")


def _con_nombre(t: str, nombre: str) -> str:
    if nombre:
        return t.replace("{nombre}", nombre)
    return re.sub(r"\s*\{nombre\}", "", t).replace(" ,", ",")


def toque(hoy: date) -> str | None:
    if hoy.month == 12 and hoy.day >= 15:
        return "toque_fiestas"
    if hoy.month == 1 and hoy.day <= 10:
        return "toque_inicio_anio"
    if hoy.month in (1, 2):
        return "toque_vacaciones"
    if hoy.day <= 5:
        return "toque_inicio_mes"
    return None


def _elegir(cuit: str, bloque: str, opciones: list[str], rnd: random.Random) -> int:
    usados = [h.get("variantes", {}).get(bloque) for h in historial(cuit)][-NO_REPETIR:]
    libres = [i for i in range(len(opciones)) if i not in usados] or list(range(len(opciones)))
    return rnd.choice(libres)


def armar(cuit: str, cuerpo: str, hoy: date | None = None, rnd: random.Random | None = None) -> tuple[str, dict]:
    hoy = hoy or date.today()
    rnd = rnd or random.Random()
    p, cfg = plantillas(), config()
    nombre = ((datos_cliente(cuit).get("nombre_pila") or "").strip().split() or [""])[0]
    var = {b: _elegir(cuit, b, p[b], rnd) for b in ("saludo", "apertura", "cierre")}
    partes = [_con_nombre(p["saludo"][var["saludo"]], nombre)]
    t = toque(hoy)
    if t:
        var[t] = _elegir(cuit, t, p[t], rnd)
        partes.append(p[t][var[t]])
    partes += [p["apertura"][var["apertura"]], cuerpo.strip(), p["cierre"][var["cierre"]], f"Saludos,\n{cfg['firma']}"]
    return "\n\n".join(partes), var


def datos_cliente(cuit: str) -> dict:
    from . import usuarios
    return usuarios.datos_cliente(cuit) or {}


def destinatarios(cuit: str) -> list[str]:
    return [m.strip() for m in re.split(r"[,;\s]+", datos_cliente(cuit).get("emails") or "")
            if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", m.strip())]


# ---------------------------------------------------------------- cuerpos con los datos
def cuerpo_relacion_dc(cuit: str) -> tuple[str, str] | None:
    from . import analisis
    meses = analisis.resultado_mensual(cuit)[-12:]
    a = analisis.analizar_resultado(meses)
    if not a or not a["total"].get("ventas"):
        return None
    t = a["total"]
    desde, hasta = _per(meses[0]["periodo"]), _per(meses[-1]["periodo"])
    filas = [("Ventas", t["ventas"]), ("Compras", t["compras"]), ("Sueldos", t["sueldos"]), ("Cargas sociales (F.931)", t["cargas"]),
             ("Ingresos Brutos", t["iibb"]), ("Resultado (ventas menos erogaciones)", t["resultado"])]
    txt = f"Así te ven ARCA y los organismos de {desde} a {hasta} (12 meses):\n\n" + "\n".join(
        f"  · {k}: {_pesos(v)}" for k, v in filas if v)
    if t.get("indice") is not None:
        txt += f"\n  · Índice erogaciones / ventas: {t['indice'] * 100:.1f}%".replace(".", ",")
    return txt, f"Cómo te ven los organismos ({hasta})"


def cuerpo_proyeccion_iva(cuit: str) -> tuple[str, str] | None:
    from . import analisis
    meses = analisis.iva_en_curso(cuit)
    if not meses:
        return None
    m = meses[0]                                       # el mes anterior todavía sin DJ (o el actual)
    per = _per(m["periodo"])
    filas = [("Ventas", m.get("ventas")), ("Compras", m.get("compras")), ("IVA de las ventas (débito)", m.get("debito")),
             ("IVA de las compras (crédito)", m.get("credito"))]
    if m.get("saldo_tecnico_ant"):
        filas.append(("Saldo técnico a favor del mes anterior", m["saldo_tecnico_ant"]))
    if m.get("sld_ant"):
        filas.append(("Saldo de libre disponibilidad del mes anterior", m["sld_ant"]))
    est = m.get("estimado") or 0
    txt = (f"Con lo que vimos hasta el {m.get('al') or 'hoy'}, así viene el IVA de {per}:\n\n"
           + "\n".join(f"  · {k}: {_pesos(v)}" for k, v in filas if v is not None)
           + (f"\n\nEl IVA del mes te daría aproximadamente {_pesos(est)} a pagar." if est > 0 else
              f"\n\nPor ahora el IVA del mes te daría saldo a favor de aproximadamente {_pesos(-est)}.")
           + "\nEs una proyección: puede cambiar con las facturas que falten.")
    return txt, f"Cómo viene tu IVA de {per}"


def cuerpo_vencimientos(cuit: str, hoy: date | None = None, dias: int = 10) -> tuple[str, str] | None:
    hoy = hoy or date.today()
    sct = datos.situacion(cuit).get("sct") or {}
    prox = []
    for v in sct.get("vencimientos") or []:
        try:
            f = date.fromisoformat(str(v.get("vencimiento"))[:10])
        except ValueError:
            continue
        if hoy <= f <= hoy + timedelta(days=dias):
            prox.append((f, v))
    if not prox:
        return None
    prox.sort(key=lambda x: x[0])
    txt = "Te recuerdo lo que vence en los próximos días:\n\n" + "\n".join(
        f"  · {v.get('impuesto')} — período {v.get('periodo_txt') or v.get('periodo')}: vence el {f:%d/%m/%Y} "
        f"(en {(f - hoy).days} días)" + (f", {str(v.get('detalle')).lower()}" if v.get("detalle") else "") for f, v in prox)
    return txt, f"Vencimientos de los próximos días ({prox[0][0]:%d/%m})"


def cuerpo_vep(cuit: str, v: dict) -> tuple[str, str]:
    conceptos = "\n".join(f"  · {c.get('impuesto')} — {c.get('concepto') or ''} — período {c.get('periodo')}"
                          for c in v.get("conceptos") or [])
    vence = v.get("vence_vep") or v.get("vence") or ""
    txt = (f"Te paso el VEP para pagar en ARCA:\n\n{conceptos}\n\n  · Número de VEP: {v.get('vep')}\n"
           f"  · Importe: {_pesos(v.get('importe'))}\n  · Medio de pago: {v.get('medio')}"
           + (f"\n  · Vence: {vence}" if vence else "")
           + "\n\nLo pagás desde tu home banking, en la sección de pagos AFIP/ARCA (VEP), buscándolo por el número.")
    return txt, f"VEP para pagar en ARCA N° {v.get('vep')}"


# ---------------------------------------------------------------- borradores
def crear_borrador(cuit: str, tipo: str, cuerpo: str, asunto: str, clave: str, hoy: date | None = None,
                   adjunto: str = "") -> dict | None:
    """Un borrador por cliente, tipo y 'clave' (mes, VEP, vencimiento): no se duplica."""
    b = borradores()
    if any(x["cuit"] == cuit and x["tipo"] == tipo and x.get("clave") == clave for x in b):
        return None
    texto, var = armar(cuit, cuerpo, hoy)
    info = next((c for c in datos.lista_clientes() if c["cuit"] == cuit), {})
    x = {"id": uuid.uuid4().hex[:12], "cuit": cuit, "razon_social": info.get("razon_social") or "",
         "tipo": tipo, "clave": clave, "asunto": asunto, "texto": texto, "variantes": var, "estado": "pendiente",
         "creado": datetime.now().isoformat(timespec="minutes"), "para": destinatarios(cuit),
         "encargado": datos_cliente(cuit).get("encargado") or "", "adjunto": adjunto}
    b.append(x)
    _guardar_borradores(b)
    if config()["modo"].get(tipo) == "automatico" and x["para"]:
        decidir(x["id"], True, "automático", es_admin=True)
    return x


def generar(tipo: str, cuits: list[str], hoy: date | None = None) -> int:
    hoy = hoy or date.today()
    n = 0
    for c in cuits:
        try:
            if tipo == "relacion_dc":
                r, clave = cuerpo_relacion_dc(c), hoy.strftime("%Y-%m")
            elif tipo == "proyeccion_iva":
                r, clave = cuerpo_proyeccion_iva(c), hoy.strftime("%Y-%m")
            elif tipo == "vencimientos":
                r = cuerpo_vencimientos(c, hoy)
                clave = r[1] if r else ""
            elif tipo == "vep":
                for v in (datos.veps_deuda(c).get("generados") or [])[:3]:
                    if str(v.get("creado", ""))[:10] >= (hoy - timedelta(days=3)).isoformat():
                        cu, asu = cuerpo_vep(c, v)
                        n += bool(crear_borrador(c, tipo, cu, asu, f"vep {v.get('vep')}", hoy, v.get("archivo", "")))
                continue
            else:
                continue
            if r:
                n += bool(crear_borrador(c, tipo, r[0], r[1], clave, hoy))
        except Exception:
            continue
    return n


def puede_decidir(x: dict, usuario: str, rol: str) -> bool:
    if rol == "admin":
        return True
    if x["tipo"] in SOLO_ENCARGADO:
        return x.get("encargado") == usuario or (not x.get("encargado") and rol == "supervisor")
    return True


def editar(id_: str, asunto: str, texto: str, usuario: str) -> None:
    b = borradores()
    for x in b:
        if x["id"] == id_ and x["estado"] == "pendiente":
            x["asunto"], x["texto"] = asunto.strip()[:200] or x["asunto"], texto.strip()[:20000] or x["texto"]
            x["editado_por"] = usuario
    _guardar_borradores(b)


def decidir(id_: str, enviar: bool, usuario: str, es_admin: bool = False, rol: str = "") -> str:
    b = borradores()
    x = next((y for y in b if y["id"] == id_), None)
    if not x or x["estado"] != "pendiente":
        return "Ese borrador ya no está pendiente"
    if not es_admin and not puede_decidir(x, usuario, rol):
        return "Este mail lo decide el encargado del cliente"
    if enviar and not x.get("para"):
        return "El cliente no tiene mails cargados en 'Datos del cliente'"
    x["decidido_por"], x["decidido"] = usuario, datetime.now().isoformat(timespec="minutes")
    if not enviar:
        x["estado"] = "rechazado"
        _guardar_borradores(b)
        return "OK"
    x["estado"] = "aprobado"
    x["envio_programado"] = proximo_turno()
    from . import pedidos
    pedidos.encolar_mail_cliente(x)
    h = _leer("historial.json", [])
    h.append({"cuit": x["cuit"], "tipo": x["tipo"], "fecha": x["decidido"], "variantes": x.get("variantes", {}),
              "asunto": x["asunto"], "texto": x["texto"], "aprobo": usuario, "para": x["para"],
              "programado": x["envio_programado"]})
    _guardar("historial.json", h[-20000:])
    _guardar_borradores(b)
    return "OK"


# ---------------------------------------------------------------- envío repartido
def proximo_turno(ahora: datetime | None = None, rnd: random.Random | None = None) -> str:
    """Lunes a viernes de 9 a 18, con 4 a 18 minutos al azar después del último mail programado."""
    ahora = ahora or datetime.now()
    rnd = rnd or random.Random()
    ult = _leer("turno.json", {}).get("ultimo")
    t = max(ahora, datetime.fromisoformat(ult) if ult else ahora) + timedelta(minutes=rnd.randint(4, 18))
    for _ in range(14):
        if t.weekday() >= 5:
            t = (t + timedelta(days=7 - t.weekday())).replace(hour=9, minute=rnd.randint(0, 20))
        elif t.hour < 9:
            t = t.replace(hour=9, minute=rnd.randint(0, 20))
        elif t.hour >= 18:
            t = (t + timedelta(days=1)).replace(hour=9, minute=rnd.randint(0, 20))
        else:
            break
    t = t.replace(second=0, microsecond=0)
    _guardar("turno.json", {"ultimo": t.isoformat(timespec="minutes")})
    return t.isoformat(timespec="minutes")


# ---------------------------------------------------------------- escalamiento
def dias_habiles(desde: date, hasta: date) -> int:
    n, d = 0, desde
    while d < hasta:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


def atrasados(hoy: date | None = None) -> list[dict]:
    hoy = hoy or date.today()
    out = []
    for x in borradores():
        if x["estado"] != "pendiente":
            continue
        d = dias_habiles(date.fromisoformat(x["creado"][:10]), hoy)
        if d >= 2:
            out.append({**x, "dias_habiles": d})
    return out
