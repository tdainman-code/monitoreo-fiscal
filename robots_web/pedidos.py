"""Pedidos de corrida desde la web (17/11/2026).

La web NO corre robots ni tiene acceso a las claves: deja un pedido en la bandeja (/var/lib/robots-bandeja/pedidos)
y la tarea robots.pedidos (usuario robot, cada minuto) lo toma y lo corre. El estado lo publica el robot en
/var/lib/robots/publico/pedidos_estado.json.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import uuid

from . import datos

BANDEJA = os.environ.get("ROBOTS_BANDEJA", "/var/lib/robots-bandeja")
PEDIDOS = os.path.join(BANDEJA, "pedidos")
ROBOTS = {
    "todo": "Todo (ARCA + ARBA + AGIP + informes)",
    "todo_rapida": "Corrida rápida (deuda, notificaciones, Mis Comprobantes y DDJJ de IVA)",
    "situacion_fiscal": "Deuda y planes",
    "dfe": "Domicilio fiscal electrónico ARCA",
    "libro_iva": "Libro IVA (débito / crédito)",
    "fiscalizaciones": "Fiscalizaciones ARCA",
    "ccma": "Autónomos y Monotributo (pagos, CCMA)",
    "saldos_compensables": "Saldos a favor (Compensaciones, Cuentas Tributarias)",
    "pagos_sct": "Pagos posteriores al cierre (Cuentas Tributarias)",
    "sifere_3anios": "Convenio Multilateral: DDJJ de los últimos 3 años (SIFERE)",
    "sirpei": "Aduana (SIRPEI): pedir la exención de la percepción de IIBB en las importaciones",
    "exclusion_iva": "Certificado de exclusión de retenciones / percepciones de IVA",
    "dtv": "SENASA: DTV recibidos del último mes (sistema Puesto)",
    "sircreb": "SIRCREB / SIRCUPA mensual detallado (cuánta plata mueve en bancos y billeteras)",
    "mis_retenciones": "Percepciones y retenciones de IVA (Mis Retenciones) vs Libro IVA",
    "sct_historico": "Deuda histórica (Cuentas Tributarias, estado de cumplimiento)",
    "agip": "AGIP (DFE, deuda, fiscalización)",
    "arba_dfe": "ARBA (domicilio fiscal electrónico)",
    "arba_retenciones": "ARBA: retenciones y percepciones (2 últimos meses)",
    "sistema_registral": "Datos registrales ARCA (impuestos inscriptos, importador) → completa la ficha",
    "padron_cm": "Constancia de Convenio Multilateral (Padrón Web COMARB) → régimen y jurisdicciones",
    "pyme_iva": "IVA a 90 días (F.1272 PyME: pago diferido del IVA)",
    "planes_todos": "Deuda fiscal al cierre: todos los planes de pago (obligaciones y pagos, también caducos y cancelados)",
    "cruce_historico": "Cruce histórico de percepciones vs Libro IVA (5 años, una sola vez; tarda)",
    "proyeccion_iva": "Proyección de IVA (Mis Comprobantes del mes + DDJJ anterior)",
    "mis_comprobantes": "Mis Comprobantes (emitidos y recibidos, 12 meses)",
    "f931": "Cargas sociales (F.931)",
    "destrabar": "Destrabar el servidor: cortar robots colgados",
    # 03/12/2026 (Gaby): cada pantalla del cliente puede actualizar solo lo suyo
    "sifere": "Ingresos Brutos Convenio Multilateral (SIFERE: DDJJ y alícuotas)",
    "arba": "Ingresos Brutos ARBA (DDJJ régimen local)",
    "observados": "Compras: proveedores observados (APOC)",
}
MAX_PENDIENTES = 30
# 05/12/2026 (Gaby): rango especial (papeles de trabajo de inspecciones), igual que en robots/pedidos.py
RANGO_ROBOTS = {"libro_iva", "mis_comprobantes", "f931", "sifere", "dtv", "sircreb"}
MAX_MESES_RANGO = 36


class ErrorPedido(Exception):
    pass


def listo() -> bool:
    return os.path.isdir(PEDIDOS) and os.access(PEDIDOS, os.W_OK)


def pendientes() -> list[dict]:
    out = []
    try:
        for n in sorted(os.listdir(PEDIDOS)):
            if n.endswith(".json"):
                try:
                    with open(os.path.join(PEDIDOS, n), encoding="utf-8") as f:
                        out.append(json.load(f))
                except (OSError, ValueError):
                    pass
    except OSError:
        pass
    return out


def estado() -> list[dict]:
    try:
        with open(os.path.join(datos.PUBLICO, "pedidos_estado.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


# 08/12/2026 (Gaby): "cuánto tardan las corridas en curso y a qué hora terminan"
MIN_DEFECTO = {"todo": 15, "todo_rapida": 6, "cruce_historico": 30, "mis_comprobantes": 4, "libro_iva": 4, "f931": 4,
               "sifere": 3, "observados": 2, "mis_retenciones": 3, "sistema_registral": 2, "agip": 1.5}
CARRIL_RAPIDO_PED = {"destrabar", "reporte_revisiones", "mail_cliente", "escalar_borradores", "aviso_venc_anuales",
                     "reset_clave", "facturador_cert", "facturador_aviso", "facturador_emitir", "facturador_mail", "mail_dfe"}


def duraciones(est: list[dict] | None = None) -> dict:
    """Minutos que tarda cada robot (mediana de los últimos pedidos): con la hora de inicio si está; si no, por el
    tiempo entre dos pedidos seguidos del mismo robot."""
    est = est if est is not None else estado()
    por: dict = {}
    ant: dict = {}
    for x in sorted(est, key=lambda x: x.get("actualizado") or ""):
        if x.get("estado") not in ("terminado", "con problemas", "error"):
            continue
        try:
            fin = dt.datetime.fromisoformat(x["actualizado"])
            if x.get("inicio"):
                m = (fin - dt.datetime.fromisoformat(x["inicio"])).total_seconds() / 60
            elif x["robot"] in ant:
                m = (fin - ant[x["robot"]]).total_seconds() / 60
                m = m if 0.2 <= m <= 30 else None
            else:
                m = None
            ant[x["robot"]] = fin
        except (KeyError, ValueError, TypeError):
            continue
        if m is not None and 0.1 <= m <= 600:
            por.setdefault(x["robot"], []).append(m)
    out = {}
    for r, v in por.items():
        v = sorted(v[-15:])
        out[r] = v[len(v) // 2]
    return out


def _leer_json(ruta: str):
    try:
        with open(ruta, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def estimacion(ahora: dt.datetime | None = None) -> dict:
    ahora = ahora or dt.datetime.now()
    pend = [p for p in pendientes() if p.get("robot") not in CARRIL_RAPIDO_PED]
    est = estado()
    dur = duraciones(est)
    corriendo = [x for x in est if x.get("estado") == "corriendo"][:1]
    resto = 0.0
    largo, detalle = False, ""
    for x in corriendo:
        d = dur.get(x["robot"], MIN_DEFECTO.get(x["robot"], 3))
        try:
            ya = (ahora - dt.datetime.fromisoformat(x.get("inicio") or x["actualizado"])).total_seconds() / 60
        except (KeyError, ValueError, TypeError):
            ya = 0
        # 15/12/2026 (Gaby: "hace 20 minutos que faltan los mismos 4 y se corre la hora"): el DTV de muchos meses avisa
        # cuántos DTV lleva; con eso se calcula lo que falta. Si no hay avance y ya pasó lo habitual, no se inventa
        pr = _leer_json(os.path.join(datos.DATOS, x.get("cuit") or "", "dtv", "_progreso.json")) if x["robot"] == "dtv" else None
        if pr and pr.get("hechos") and pr.get("total") and ya > 0:
            resto += ya / pr["hechos"] * max(pr["total"] - pr["hechos"], 0)
            detalle = f"{pr['hechos']}/{pr['total']} DTV"
        elif ya > d:
            largo = True
            detalle = f"hace {round(ya)} min, más de lo habitual"
        else:
            resto += max(d - ya, 0.5)
    for p in pend:
        resto += dur.get(p["robot"], MIN_DEFECTO.get(p["robot"], 3))
    corrida = datos.corrida_en_curso()
    fin_ped = (ahora + dt.timedelta(minutes=resto)) if (pend or corriendo) else None
    return {"pendientes": len(pend), "corriendo": [{"robot": ROBOTS.get(x["robot"], x["robot"]), "cuit": x["cuit"]} for x in corriendo],
            "minutos": round(resto), "termina": fin_ped.strftime("%H:%M") if fin_ped else "",
            "sin_estimar": largo, "detalle": detalle,
            "corrida": ({"nombre": corrida.get("nombre"), "hechos": corrida.get("hechos"), "total": corrida.get("total"),
                         "termina": str(corrida.get("termina_aprox") or corrida.get("termina_a_mas_tardar") or "")[11:16]}
                        if corrida else None)}


AVISOS = {"aviso_enviar": "Aviso al cliente", "aviso_vep": "Aviso al cliente + VEP"}


def encolar_aviso(aviso: dict, accion: str, por: str) -> str:
    """Botón del encargado en 'Avisos': el robot manda el mail (y genera el VEP si se pidió)."""
    if accion not in AVISOS:
        raise ErrorPedido("Acción desconocida")
    if not listo():
        raise ErrorPedido("Los pedidos todavía no están habilitados en el servidor")
    if any(p.get("aviso") == aviso["id"] for p in pendientes()):
        raise ErrorPedido("Ese aviso ya está pedido")
    p = {"id": uuid.uuid4().hex, "fecha": dt.datetime.now().isoformat(timespec="seconds"), "por": por,
         "cuit": aviso["cuit"], "robot": accion, "aviso": aviso["id"]}
    ruta = os.path.join(PEDIDOS, f"{p['fecha'].replace(':', '')}_{p['id'][:8]}.json")
    tmp = ruta + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o660)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(p, f)
    os.replace(tmp, ruta)
    return p["id"]


def encolar_mail_dfe(cuit: str, a: str, notif: dict, por: str, nombre: str) -> str:
    if not listo():
        raise ErrorPedido("Los pedidos todavía no están habilitados en el servidor")
    p = {"id": uuid.uuid4().hex, "fecha": dt.datetime.now().isoformat(timespec="seconds"), "por": por,
         "por_nombre": nombre, "cuit": cuit, "robot": "mail_dfe", "a": a, "notif": notif}
    ruta = os.path.join(PEDIDOS, f"{p['fecha'].replace(':', '')}_{p['id'][:8]}.json")
    tmp = ruta + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o660)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(p, f, ensure_ascii=False)
    os.replace(tmp, ruta)
    return p["id"]


def _escribir(p: dict) -> str:
    ruta = os.path.join(PEDIDOS, f"{p['fecha'].replace(':', '')}_{p['id'][:8]}.json")
    tmp = ruta + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o660)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(p, f, ensure_ascii=False)
    os.replace(tmp, ruta)
    return p["id"]


def encolar_mail_cliente(x: dict) -> str:
    """Mail personalizado aprobado (28/11/2026): el robot lo manda a la hora programada (horario de oficina)."""
    if not listo():
        raise ErrorPedido("Los pedidos todavía no están habilitados en el servidor")
    return _escribir({"id": uuid.uuid4().hex, "fecha": dt.datetime.now().isoformat(timespec="seconds"),
                      "por": x.get("decidido_por") or "?", "cuit": x["cuit"], "robot": "mail_cliente",
                      "para": x["para"], "asunto": x["asunto"][:200], "cuerpo": x["texto"][:20000],
                      "no_antes_de": x["envio_programado"], "adjunto_vep": x.get("adjunto") or "", "tipo": x["tipo"]})


def encolar_escalamiento(lista: list[dict]) -> str:
    """Borradores sin decidir (28/11/2026): a los 2 días hábiles al encargado; a los 4, a los administradores."""
    if not listo():
        raise ErrorPedido("Los pedidos todavía no están habilitados en el servidor")
    return _escribir({"id": uuid.uuid4().hex, "fecha": dt.datetime.now().isoformat(timespec="seconds"), "por": "sistema",
                      "cuit": "00000000000", "robot": "escalar_borradores",
                      "borradores": [{k: str(x.get(k) or "")[:120] for k in ("cuit", "razon_social", "tipo", "asunto", "encargado")}
                                     | {"dias": int(x.get("dias_habiles") or 0)} for x in lista[:300]]})


def encolar_aviso_venc_anuales(enc: list[dict], urg: list[dict]) -> str:
    """Vencimientos anuales (30/11/2026): avisos del día al encargado y, los urgentes, a administradores y supervisor."""
    if not listo():
        raise ErrorPedido("Los pedidos todavía no están habilitados en el servidor")
    campos = ("cuit", "razon_social", "encargado", "nombre", "fecha", "dias")
    lim = lambda xs: [{k: (x.get(k) if k == "dias" else str(x.get(k) or "")[:120]) for k in campos} for x in xs[:500]]
    return _escribir({"id": uuid.uuid4().hex, "fecha": dt.datetime.now().isoformat(timespec="seconds"), "por": "sistema",
                      "cuit": "00000000000", "robot": "aviso_venc_anuales", "encargado": lim(enc), "urgentes": lim(urg)})


def encolar_iva_ddjj_todos(por: str) -> str:
    """Proyección de IVA (Gaby 02/12/2026): leer ya las DDJJ de IVA que faltan de todos los inscriptos."""
    if not listo():
        raise ErrorPedido("Los pedidos todavía no están habilitados en el servidor")
    if any(p.get("robot") == "iva_ddjj_todos" for p in pendientes()):
        raise ErrorPedido("Ya está pedida; arranca en un minuto (o cuando termine la corrida en curso)")
    return _escribir({"id": uuid.uuid4().hex, "fecha": dt.datetime.now().isoformat(timespec="seconds"), "por": por,
                      "cuit": "00000000000", "robot": "iva_ddjj_todos"})


def proxima_6(ahora=None) -> dt.datetime:
    ahora = ahora or dt.datetime.now()
    seis = ahora.replace(hour=6, minute=0, second=0, microsecond=0)
    return seis if seis > ahora else seis + dt.timedelta(days=1)


def proyeccion_programada() -> dict | None:
    """La corrida de la Proyección de IVA ya programada (pedido en la bandeja con hora de arranque), si hay."""
    return next((p for p in pendientes() if p.get("robot") == "proyeccion_iva_todos"), None)


def encolar_proyeccion_6am(por: str, ahora=None, periodo: str = "") -> str:
    """Guido2 03/12/2026: un botón que deja programada la corrida de la Proyección de IVA para las 6:00 siguientes."""
    if not listo():
        raise ErrorPedido("Los pedidos todavía no están habilitados en el servidor")
    if proyeccion_programada():
        raise ErrorPedido("Ya está programada")
    cuando = proxima_6(ahora)
    _escribir({"id": uuid.uuid4().hex, "fecha": dt.datetime.now().isoformat(timespec="seconds"), "por": por,
               "cuit": "00000000000", "robot": "proyeccion_iva_todos",
               "no_antes_de": cuando.isoformat(timespec="minutes"), "periodo": periodo})
    return cuando.isoformat(timespec="minutes")


def cancelar_proyeccion_programada() -> bool:
    try:
        nombres = sorted(os.listdir(PEDIDOS))
    except OSError:
        return False
    for n in nombres:
        if not n.endswith(".json"):
            continue
        ruta = os.path.join(PEDIDOS, n)
        try:
            with open(ruta, encoding="utf-8") as f:
                if json.load(f).get("robot") == "proyeccion_iva_todos":
                    os.remove(ruta)
                    return True
        except (OSError, ValueError):
            pass
    return False


def encolar_reset_clave(mail: str, link: str) -> str:
    """Link para poner clave nueva (1/12/2026, solo administradores): lo manda el robot por mail."""
    if not listo():
        raise ErrorPedido("Los pedidos todavía no están habilitados en el servidor")
    return _escribir({"id": uuid.uuid4().hex, "fecha": dt.datetime.now().isoformat(timespec="seconds"), "por": "sistema",
                      "cuit": "00000000000", "robot": "reset_clave", "para": mail[:120], "link": link[:400]})


def encolar_reporte_revisiones(asunto: str, cuerpo: str) -> str:
    """Reporte de revisiones diarias (25/11/2026): el robot lo manda a la casilla fija de Tomás."""
    if not listo():
        raise ErrorPedido("Los pedidos todavía no están habilitados en el servidor")
    p = {"id": uuid.uuid4().hex, "fecha": dt.datetime.now().isoformat(timespec="seconds"), "por": "sistema",
         "cuit": "00000000000", "robot": "reporte_revisiones", "asunto": asunto[:200], "cuerpo": cuerpo[:100_000]}
    ruta = os.path.join(PEDIDOS, f"{p['fecha'].replace(':', '')}_{p['id'][:8]}.json")
    tmp = ruta + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o660)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(p, f, ensure_ascii=False)
    os.replace(tmp, ruta)
    return p["id"]


def avisos() -> list[dict]:
    try:
        with open(os.path.join(datos.PUBLICO, "avisos.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


# 08/12/2026 (Gaby): "Reintentar estos N" desde Para corregir: qué robot vuelve a correr cada parte que falló
ROBOT_DE_PARTE = {k: k for k in ("mis_comprobantes", "f931", "sifere", "libro_iva", "observados", "fiscalizaciones", "ccma",
                                  "sct_historico", "mis_retenciones", "dfe", "sistema_registral", "padron_cm", "pyme_iva",
                                  "planes_todos", "arba", "arba_dfe", "agip",
                                  "saldos_compensables", "pagos_sct")}
ROBOT_DE_PARTE["cuentas_tributarias"] = "todo_rapida"
MAX_REINTENTO = 300


def pausar_bandeja() -> int:
    """08/12/2026: 500 reintentos en la bandeja tenían el candado general toda la tarde (no se instalaban versiones y
    la diaria de las 20:00 no arrancaba). Se apartan los pedidos de corrida a bandeja/pedidos/pausados (el robot los
    saltea al no encontrarlos) y se devuelven con reanudar_bandeja(), con el mismo nombre (mismo orden)."""
    d = os.path.join(PEDIDOS, "pausados")
    os.makedirs(d, exist_ok=True)
    n = 0
    for nombre in sorted(os.listdir(PEDIDOS)):
        if not nombre.endswith(".json"):
            continue
        r = os.path.join(PEDIDOS, nombre)
        try:
            with open(r, encoding="utf-8") as f:
                p = json.load(f)
            if p.get("robot") in CARRIL_RAPIDO_PED or p.get("robot") in AVISOS:
                continue
            os.replace(r, os.path.join(d, nombre))
            n += 1
        except (OSError, ValueError):
            continue
    return n


def pausados() -> int:
    d = os.path.join(PEDIDOS, "pausados")
    try:
        return sum(1 for n in os.listdir(d) if n.endswith(".json"))
    except OSError:
        return 0


def reanudar_bandeja(primero_cuit: str = "") -> int:
    d = os.path.join(PEDIDOS, "pausados")
    n = 0
    try:
        nombres = sorted(x for x in os.listdir(d) if x.endswith(".json"))
    except OSError:
        return 0
    for nombre in nombres:
        try:
            os.replace(os.path.join(d, nombre), os.path.join(PEDIDOS, nombre))
            n += 1
        except OSError:
            continue
    return n


def reintentar(pares: list[tuple[str, str]], por: str) -> tuple[int, int]:
    """Encola un pedido por (cuit, parte). Devuelve (encolados, salteados). No usa el tope de 30 de los botones sueltos."""
    if not listo():
        raise ErrorPedido("Los pedidos de corrida todavía no están habilitados en el servidor")
    ya = {(p.get("cuit"), p.get("robot")) for p in pendientes()}
    hechos = salteados = 0
    for cuit, parte in pares[:MAX_REINTENTO]:
        robot = ROBOT_DE_PARTE.get(parte)
        if not robot or not datos.CUIT_RE.match(cuit or "") or (cuit, robot) in ya or len(ya) >= MAX_REINTENTO:
            salteados += 1
            continue
        p = {"id": uuid.uuid4().hex, "fecha": dt.datetime.now().isoformat(timespec="seconds"), "por": por, "cuit": cuit,
             "robot": robot, "reintento": True}
        _escribir(p)
        ya.add((cuit, robot))
        hechos += 1
    return hechos, salteados


def encolar(cuit: str, robot: str, por: str, fecha_cierre: str = "", periodo: str = "", meses: int = 0) -> str:
    if robot not in ROBOTS:
        raise ErrorPedido("Robot desconocido")
    if not datos.CUIT_RE.match(cuit or ""):
        raise ErrorPedido("CUIT inválido")
    if not listo():
        raise ErrorPedido("Los pedidos de corrida todavía no están habilitados en el servidor")
    ya = pendientes()
    if any(p.get("cuit") == cuit and p.get("robot") == robot for p in ya):
        raise ErrorPedido("Ya hay un pedido igual esperando")
    # 08/12/2026: el tope es para los pedidos sueltos; los reintentos masivos (marcados) no cuentan
    if sum(1 for x in ya if not x.get("reintento")) >= MAX_PENDIENTES + MAX_REINTENTO:
        raise ErrorPedido("Hay demasiados pedidos en espera; probá más tarde")
    p = {"id": uuid.uuid4().hex, "fecha": dt.datetime.now().isoformat(timespec="seconds"), "por": por,
         "cuit": cuit, "robot": robot}
    if fecha_cierre and robot == "planes_todos":            # Deuda fiscal al cierre a una fecha elegida (26/11/2026)
        p["fecha_cierre"] = fecha_cierre
    if periodo and robot == "proyeccion_iva":               # Proyección de IVA de un cliente, de un mes (03/12/2026)
        p["periodo"] = periodo
    if meses:                                               # rango especial (05/12/2026)
        if robot not in RANGO_ROBOTS or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", periodo or "") \
                or not 1 <= int(meses) <= MAX_MESES_RANGO:
            raise ErrorPedido("Rango especial inválido")
        p["periodo"], p["meses"] = periodo, int(meses)
    # 08/12/2026 (Gaby: "hay demasiados pedidos en espera"): lo pedido a mano pasa ADELANTE de los reintentos masivos
    # (el robot toma la bandeja por orden de nombre y "0prio_" va primero)
    ruta = os.path.join(PEDIDOS, f"0prio_{p['fecha'].replace(':', '')}_{p['id'][:8]}.json")
    tmp = ruta + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o660)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(p, f)
    os.replace(tmp, ruta)
    return p["id"]


def encolar_vep_ccma(cuit: str, medio: str, secciones: list[str], por: str, periodo: str = "") -> str:
    """VEP de autónomos / monotributo desde la CCMA (Gaby 26/11/2026)."""
    if not datos.CUIT_RE.match(cuit or ""):
        raise ErrorPedido("CUIT inválido")
    if not listo():
        raise ErrorPedido("Los pedidos todavía no están habilitados en el servidor")
    secciones = [x for x in secciones if x in ("autonomo", "monotributo", "intereses")]
    if not secciones:
        raise ErrorPedido("Elegí qué incluir en el VEP")
    if any(x.get("cuit") == cuit and x.get("robot") == "vep_ccma" for x in pendientes()):
        raise ErrorPedido("Ya hay un VEP de autónomos / monotributo esperando para este cliente")
    p = {"id": uuid.uuid4().hex, "fecha": dt.datetime.now().isoformat(timespec="seconds"), "por": por, "cuit": cuit,
         "robot": "vep_ccma", "medio": medio, "secciones": secciones}
    if periodo:                                          # 04/12/2026: VEP de autónomos de UN mes (MM/AAAA)
        p["periodo"] = periodo
    ruta = os.path.join(PEDIDOS, f"{p['fecha'].replace(':', '')}_{p['id'][:8]}.json")
    tmp = ruta + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o660)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(p, f)
    os.replace(tmp, ruta)
    return p["id"]


def encolar_vep_deuda(cuit: str, conceptos: list[dict], medio: str, enviar: bool, por: str) -> str:
    """VEP de conceptos de deuda tildados en la web (20/11/2026). El robot lo procesa cuando esté relevada la pantalla."""
    if not datos.CUIT_RE.match(cuit or ""):
        raise ErrorPedido("CUIT inválido")
    if not listo():
        raise ErrorPedido("Los pedidos todavía no están habilitados en el servidor")
    if not conceptos or len(conceptos) > 60:
        raise ErrorPedido("Cantidad de conceptos inválida")
    p = {"id": uuid.uuid4().hex, "fecha": dt.datetime.now().isoformat(timespec="seconds"), "por": por, "cuit": cuit,
         "robot": "vep_deuda", "conceptos": conceptos, "medio": medio, "enviar": bool(enviar)}
    ruta = os.path.join(PEDIDOS, f"{p['fecha'].replace(':', '')}_{p['id'][:8]}.json")
    tmp = ruta + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o660)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(p, f, default=str)
    os.replace(tmp, ruta)
    return p["id"]


# ---------------------------------------------------------------- facturador (07/12/2026)
def encolar_facturador_aviso(cuit: str, para: list[str], cc: list[str], asunto: str, cuerpo: str) -> str:
    """Aviso de facturación lista para confirmar: lo manda el robot por mail (la web no manda mails)."""
    if not listo():
        raise ErrorPedido("Los pedidos todavía no están habilitados en el servidor")
    return _escribir({"id": uuid.uuid4().hex, "fecha": dt.datetime.now().isoformat(timespec="seconds"), "por": "sistema",
                      "cuit": cuit, "robot": "facturador_aviso", "para": [x[:120] for x in para[:10]],
                      "cc": [x[:120] for x in cc[:10]], "asunto": asunto[:200], "cuerpo": cuerpo[:20000]})


CAMPOS_ITEM = ("id", "emisor", "emisor_cond", "pv", "ambiente", "letra", "receptor", "doc_nro", "cond_iva", "concepto",
               "desc", "importe", "moneda", "iva", "fecha_serv", "serv_hasta")


def encolar_facturador_emitir(lote: dict, items: list[dict], por: str) -> str:
    """Pedido de emisión: el robot pide el CAE de cada renglón con el certificado del emisor (bóveda)."""
    if not listo():
        raise ErrorPedido("Los pedidos todavía no están habilitados en el servidor")
    return _escribir({"id": uuid.uuid4().hex, "fecha": dt.datetime.now().isoformat(timespec="seconds"), "por": por[:60],
                      "cuit": lote["cuit"], "robot": "facturador_emitir", "lote": lote["id"],
                      "serv_hasta": lote.get("serv_hasta") or "",
                      "items": [{k: it.get(k, "") for k in CAMPOS_ITEM} for it in items[:500]]})


def encolar_facturador_cert(cuit: str, accion: str, por: str, razon_social: str = "", crt: str = "",
                            ambiente: str = "produccion", pv: int = 0, pv_e: int = 0) -> str:
    """Certificado de ARCA del facturador: el robot genera el .csr (la llave queda en la bóveda), guarda el .crt o
    prueba la conexión. La web nunca ve la llave."""
    if not listo():
        raise ErrorPedido("Los pedidos todavía no están habilitados en el servidor")
    p = {"id": uuid.uuid4().hex, "fecha": dt.datetime.now().isoformat(timespec="seconds"), "por": por[:60], "cuit": cuit,
         "robot": "facturador_cert", "accion": accion, "razon_social": razon_social[:120], "ambiente": ambiente, "pv": int(pv or 0),
         "pv_e": int(pv_e or 0)}
    if accion == "certificado":
        p["crt"] = crt[:20000]
    return _escribir(p)



def encolar_facturador_mail(cuit: str, para: list[str], asunto: str, cuerpo: str, html: str, nombre: str, por: str,
                            extra: list | None = None) -> str:
    """Factura por mail (08/12/2026): el robot imprime el PDF desde el HTML y lo manda adjunto. Lo aprueba quien toca
    Enviar en la web (nunca sale solo)."""
    if not listo():
        raise ErrorPedido("Los pedidos todavía no están habilitados en el servidor")
    if len(html) > 1_500_000 or any(len(x["html"]) > 1_500_000 for x in extra or []):
        raise ErrorPedido("La factura es demasiado grande (¿el logo pesa mucho?)")
    return _escribir({"id": uuid.uuid4().hex, "fecha": dt.datetime.now().isoformat(timespec="seconds"), "por": por[:60],
                      "cuit": cuit, "robot": "facturador_mail", "para": [x[:120] for x in para[:10]],
                      "asunto": asunto[:200], "cuerpo": cuerpo[:5000], "html": html, "nombre": nombre[:80],
                      "extra": [{"html": x["html"], "nombre": x["nombre"][:80]} for x in (extra or [])[:10]]})
