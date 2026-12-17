"""Corridas pedidas desde la web (17/11/2026).

La web NO corre robots ni ve claves: deja un pedido (JSON) en la bandeja  /var/lib/robots-bandeja/pedidos/.
Esta tarea (cada minuto, usuario robot) toma los pedidos de a uno, del más viejo al más nuevo, y los corre con el
mismo lanzador de siempre (robots.correr). Usa el MISMO candado que las corridas automáticas: si hay una corrida
nocturna en curso, el pedido queda "en espera" y se toma apenas termine.

Pedido: {"id", "fecha", "por", "cuit", "robot"}   robot ∈ ROBOTS_PERMITIDOS
Estado para la web: /var/lib/robots/publico/pedidos_estado.json  (últimos 50: en espera / corriendo / resultado)

Cron (lo instala el instalador):
  * * * * * cd /home/robot/app && xvfb-run -a flock -n /tmp/robots_pedidos.lock ~/venv/bin/python -m robots.pedidos
"""
from __future__ import annotations

import datetime as dt
import fcntl
import json
import os
import re

BANDEJA = os.environ.get("ROBOTS_BANDEJA", "/var/lib/robots-bandeja")
PEDIDOS = os.path.join(BANDEJA, "pedidos")
PUBLICO = os.environ.get("ROBOTS_PUBLICO", "/var/lib/robots/publico")
CANDADO = os.environ.get("ROBOTS_CANDADO", "/tmp/robots_todo.lock")
ROBOTS_PERMITIDOS = {
    "todo": "Todo (ARCA + ARBA + AGIP + informes)",
    "todo_rapida": "Corrida rápida (deuda, notificaciones, Mis Comprobantes y DDJJ de IVA)",
    "situacion_fiscal": "Deuda y planes (Cuentas Tributarias + Mis Facilidades)",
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
    # botones de la pantalla Avisos (cuotas impagas): no entran a ARCA salvo para el VEP
    "aviso_enviar": "Aviso de cuota impaga al cliente",
    "aviso_vep": "Aviso de cuota impaga al cliente + VEP",
}
AVISOS = {"aviso_enviar", "aviso_vep"}
ROBOTS_PERMITIDOS["mail_dfe"] = "Mail de una comunicación del domicilio fiscal electrónico"
ROBOTS_PERMITIDOS["reporte_revisiones"] = "Reporte de revisiones diarias sin hacer"
# 25/11/2026 (Tomás): el reporte de revisiones va SIEMPRE a esta casilla (la web solo manda asunto y texto)
REPORTE_REVISIONES_PARA = ["tdainman@gmail.com"]
ROBOTS_PERMITIDOS["vep_deuda"] = "VEP de deuda (conceptos tildados en la web)"
ROBOTS_PERMITIDOS["vep_ccma"] = "VEP de autónomos / monotributo (CCMA)"
ROBOTS_PERMITIDOS["mail_cliente"] = "Mail personalizado al cliente (aprobado en la web)"
ROBOTS_PERMITIDOS["escalar_borradores"] = "Aviso de mails a clientes sin decidir"
ROBOTS_PERMITIDOS["aviso_venc_anuales"] = "Aviso de vencimientos anuales"
ROBOTS_PERMITIDOS["iva_ddjj_todos"] = "DDJJ de IVA de todos los inscriptos (saldos para la Proyección de IVA)"
ROBOTS_PERMITIDOS["reset_clave"] = "Link para cambiar la clave (administradores)"
ROBOTS_PERMITIDOS["vep_iva90"] = "VEP del IVA a 90 días (automático, 10 días antes del vencimiento)"
# 07/12/2026 (Gaby): facturador del estudio. No entran al portal de ARCA (la emisión es por web service), no esperan el candado
ROBOTS_PERMITIDOS["facturador_aviso"] = "Facturador: aviso de facturas para confirmar"
ROBOTS_PERMITIDOS["facturador_emitir"] = "Facturador: emisión por web service (WSFE)"
ROBOTS_PERMITIDOS["facturador_mail"] = "Facturador: factura por mail al cliente (PDF adjunto)"
ROBOTS_PERMITIDOS["facturador_cert"] = "Facturador: certificado de ARCA (pedido .csr, guardar .crt, probar)"
MAX_ESTADO = 50
ROBOTS_PERMITIDOS["mis_comprobantes"] = "Mis Comprobantes (emitidos y recibidos, 12 meses)"
ROBOTS_PERMITIDOS["sifere"] = "Ingresos Brutos Convenio Multilateral (SIFERE)"
ROBOTS_PERMITIDOS["arba"] = "Ingresos Brutos ARBA (DDJJ régimen local)"
ROBOTS_PERMITIDOS["observados"] = "Compras: proveedores observados (APOC)"
ROBOTS_PERMITIDOS["proyeccion_iva"] = "Proyección de IVA de un cliente (Mis Comprobantes del mes + DDJJ anterior)"
ROBOTS_PERMITIDOS["f931"] = "Cargas sociales (F.931)"
ROBOTS_PERMITIDOS["destrabar"] = "Destrabar el servidor: cortar robots colgados"
# 05/12/2026 (Gaby): "rango especial" (papeles de trabajo de inspecciones): estos robots aceptan periodo (último mes,
# AAAA-MM) + meses (cuántos hacia atrás, hasta 36) y bajan ese tramo en vez de los últimos 12 meses.
RANGO_ROBOTS = {"libro_iva", "mis_comprobantes", "f931", "sifere", "dtv", "sircreb"}
MAX_MESES_RANGO = 36
ROBOTS_PERMITIDOS["proyeccion_iva_todos"] = "Proyección de IVA: Mis Comprobantes y DDJJ anterior de todos los inscriptos"
# Corridas programadas desde el repo (una sola vez cada una): arrancan a su hora, o apenas se libere el candado si a
# esa hora hay otra corrida (el cruce histórico les deja el lugar). Se dan por hechas con una marca en PUBLICO.
PROGRAMADAS = [
    # Gaby 03/12/2026: "agendá una corrida mañana a las 5 de las proyecciones de IVA"
    {"id": "proy-iva-20261204-0500", "desde": "2026-12-04T05:00", "hasta": "2026-12-04T14:00",
     "robot": "proyeccion_iva_todos", "por": "programada (Gaby)"},
]


def _marca_programadas() -> dict:
    try:
        with open(os.path.join(PUBLICO, "programadas_hechas.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _no_es_hora(p: dict, ahora=None) -> bool:
    """Pedido programado (botón de Guido2: Proyección de IVA a las 6:00) que todavía no llegó a su hora."""
    return p.get("robot") == "proyeccion_iva_todos" and \
        str(p.get("no_antes_de") or "") > (ahora or dt.datetime.now()).isoformat(timespec="minutes")


def programada_vencida(ahora=None) -> dict | None:
    if any(p["robot"] == "proyeccion_iva_todos" and not _no_es_hora(p, ahora) for _, p in pendientes()):
        return {"id": "bandeja"}                             # pedido programado desde la web que ya llegó a su hora
    ahora = (ahora or dt.datetime.now()).isoformat(timespec="minutes")
    hechas = _marca_programadas()
    for x in PROGRAMADAS:
        if x["id"] not in hechas and x["desde"] <= ahora <= x["hasta"]:
            return x
    return None


def _correr_programada(x: dict) -> None:
    hechas = _marca_programadas()
    hechas[x["id"]] = dt.datetime.now().isoformat(timespec="seconds")
    os.makedirs(PUBLICO, exist_ok=True)
    with open(os.path.join(PUBLICO, "programadas_hechas.json"), "w", encoding="utf-8") as f:
        json.dump(hechas, f, ensure_ascii=False, indent=1)
    p = {"id": dt.datetime.now().strftime("%Y%m%d%H%M%S") + "0b",
         "fecha": dt.datetime.now().isoformat(timespec="seconds"), "por": x.get("por") or "programada",
         "cuit": "00000000000", "robot": x["robot"]}
    _anotar(p, "corriendo")
    try:
        res = _proyeccion_iva_todos() if x["robot"] == "proyeccion_iva_todos" else "robot programado desconocido"
        _anotar(p, "terminado" if res.startswith("OK") else "con problemas", res)
    except Exception as e:
        _anotar(p, "error", f"{type(e).__name__}: {e}")


def _proyeccion_iva_todos(periodo: str = "") -> str:
    """Mis Comprobantes del mes en curso (y del anterior si hace falta) + DDJJ de IVA anterior de todos los inscriptos;
    después una pasada de lectura de DDJJ para los que quedaron sin leer."""
    from . import robot_iva_ddjj
    from .correr import main as _main
    _main(["todo", "--todos", "--modo", "proyeccion", "--trabajadores", "4", "--horas", "6"]
          + (["--periodo", periodo] if periodo else []))
    res = robot_iva_ddjj.leer_todos(4, "programada")
    mes = f" de {periodo[5:]}/{periodo[:4]}" if periodo else ""
    return ("OK " if res.startswith("OK") else "") + f"Proyección de IVA{mes}: comprobantes actualizados de los inscriptos; " \
        + res.removeprefix("OK ")


def _estado_leer() -> list[dict]:
    try:
        with open(os.path.join(PUBLICO, "pedidos_estado.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def _estado_guardar(lista: list[dict]) -> None:
    os.makedirs(PUBLICO, exist_ok=True)
    ruta = os.path.join(PUBLICO, "pedidos_estado.json")
    tmp = ruta + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(lista[:MAX_ESTADO], f, ensure_ascii=False, indent=1)
    os.chmod(tmp, 0o640)
    os.replace(tmp, ruta)


def _anotar(p: dict, estado: str, detalle: str = "") -> None:
    viejo = next((x for x in _estado_leer() if x.get("id") == p["id"]), {})
    ahora = dt.datetime.now().isoformat(timespec="seconds")
    inicio = ahora if estado == "corriendo" else viejo.get("inicio")     # 08/12/2026: para estimar duraciones
    lista = [x for x in _estado_leer() if x.get("id") != p["id"]]
    lista.insert(0, {"inicio": inicio,"id": p["id"], "fecha": p.get("fecha"), "por": p.get("por"), "cuit": p["cuit"],
                     "robot": p["robot"], "estado": estado, "detalle": detalle[:400],
                     "medio": p.get("medio"), "n_conceptos": len(p.get("conceptos") or []) or None,
                     "actualizado": dt.datetime.now().isoformat(timespec="seconds")})
    _estado_guardar(lista)


def _valido(p: dict) -> bool:
    ok = (isinstance(p, dict) and re.fullmatch(r"\d{11}", str(p.get("cuit", ""))) is not None
          and p.get("robot") in ROBOTS_PERMITIDOS and re.fullmatch(r"[0-9a-f]{8,32}", str(p.get("id", ""))) is not None)
    if ok and p["robot"] == "reporte_revisiones":
        ok = isinstance(p.get("asunto"), str) and isinstance(p.get("cuerpo"), str) and len(p["asunto"]) <= 200 \
            and len(p["cuerpo"]) <= 100_000
    if ok and p["robot"] == "mail_dfe":
        ok = p.get("a") in ("cliente", "admin") and isinstance(p.get("notif"), dict)
    if ok and p["robot"] == "vep_deuda":
        from .robot_vep_deuda import MEDIOS
        c = p.get("conceptos")
        ok = (isinstance(c, list) and 0 < len(c) <= 60 and all(isinstance(x, dict) and x.get("impuesto") for x in c)
              and p.get("medio") in MEDIOS)
    if ok and p["robot"] == "vep_ccma":
        from .robot_vep_deuda import MEDIOS
        from .robot_vep_ccma import SECCIONES
        s = p.get("secciones")
        ok = (p.get("medio") in MEDIOS and isinstance(s, list) and 0 < len(s) <= 3 and all(x in SECCIONES for x in s)
              and re.fullmatch(r"((0[1-9]|1[0-2])/\d{4})?", str(p.get("periodo") or "")) is not None)
    if ok and p["robot"] == "mail_cliente":
        ok = (isinstance(p.get("para"), list) and 0 < len(p["para"]) <= 10 and all(isinstance(x, str) and "@" in x for x in p["para"])
              and isinstance(p.get("asunto"), str) and isinstance(p.get("cuerpo"), str) and len(p["cuerpo"]) <= 20000
              and re.fullmatch(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2})?", str(p.get("no_antes_de") or "")) is not None)
    if ok and p["robot"] == "proyeccion_iva_todos":
        ok = (re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", str(p.get("no_antes_de") or "")) is not None
              and re.fullmatch(r"(\d{4}-(0[1-9]|1[0-2]))?", str(p.get("periodo") or "")) is not None)
    if ok and p["robot"] == "proyeccion_iva":
        ok = re.fullmatch(r"(\d{4}-(0[1-9]|1[0-2]))?", str(p.get("periodo") or "")) is not None
    if ok and p["robot"] == "escalar_borradores":
        ok = isinstance(p.get("borradores"), list)
    if ok and p["robot"] == "reset_clave":
        ok = (isinstance(p.get("para"), str) and "@" in p["para"]
              and re.fullmatch(r"https://[\w.-]+(:\d+)?/clave-nueva/[\w-]{20,80}", str(p.get("link", ""))) is not None)
    if ok and p["robot"] == "aviso_venc_anuales":
        ok = isinstance(p.get("encargado"), list) and isinstance(p.get("urgentes"), list)
    if ok and p["robot"] == "facturador_aviso":
        ok = (isinstance(p.get("para"), list) and isinstance(p.get("cc"), list) and len(p["para"]) <= 10
              and all(isinstance(x, str) and "@" in x for x in p["para"] + p["cc"])
              and isinstance(p.get("asunto"), str) and isinstance(p.get("cuerpo"), str) and len(p["cuerpo"]) <= 20000)
    if ok and p["robot"] == "facturador_mail":
        ok = (isinstance(p.get("para"), list) and 0 < len(p["para"]) <= 10
              and all(isinstance(x, str) and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", x) for x in p["para"])
              and isinstance(p.get("html"), str) and len(p["html"]) <= 1_500_000
              and isinstance(p.get("asunto"), str) and isinstance(p.get("cuerpo"), str)
              and re.fullmatch(r"[\w.-]{1,80}", str(p.get("nombre", ""))) is not None)
        ex = p.get("extra", [])                  # 08/12/2026: más facturas al mismo receptor, en el mismo mail
        ok = ok and isinstance(ex, list) and len(ex) <= 10 and all(
            isinstance(x, dict) and isinstance(x.get("html"), str) and len(x["html"]) <= 1_500_000
            and re.fullmatch(r"[\w.-]{1,80}", str(x.get("nombre", ""))) is not None for x in ex)
    if ok and p["robot"] == "facturador_cert":
        ok = (p.get("accion") in ("csr", "certificado", "probar", "estado")
              and p.get("ambiente", "produccion") in ("produccion", "homologacion")
              and isinstance(p.get("razon_social", ""), str) and len(p.get("razon_social", "")) <= 120
              and str(p.get("pv", 0)).isdigit() and str(p.get("pv_e", 0)).isdigit()
              and (p["accion"] != "certificado" or (isinstance(p.get("crt"), str) and len(p["crt"]) <= 20000
                                                    and "BEGIN CERTIFICATE" in p["crt"])))
    if ok and p["robot"] == "facturador_emitir":
        its = p.get("items")
        ok = (re.fullmatch(r"[\w-]{6,80}", str(p.get("lote", ""))) is not None and isinstance(its, list) and 0 < len(its) <= 500
              and all(isinstance(x, dict) and re.fullmatch(r"\d{11}", str(x.get("emisor", ""))) and x.get("letra") in ("A", "B", "C", "E")
                      and x.get("moneda") in ("PES", "DOL") and isinstance(x.get("importe"), (int, float)) and x["importe"] > 0
                      and x.get("ambiente") in ("produccion", "homologacion") and int(x.get("pv") or 0) > 0
                      and re.fullmatch(r"[\w-]{6,90}", str(x.get("id", ""))) for x in its))
    if ok and p["robot"] == "vep_iva90":
        ok = (re.fullmatch(r"\d{6}", str(p.get("periodo", ""))) is not None
              and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(p.get("vencimiento", ""))) is not None
              and (p.get("importe") is None or isinstance(p.get("importe"), (int, float))))
    if ok and p.get("meses") is not None:                # rango especial (05/12/2026)
        ok = (p["robot"] in RANGO_ROBOTS and isinstance(p["meses"], int) and not isinstance(p["meses"], bool)
              and 1 <= p["meses"] <= MAX_MESES_RANGO
              and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", str(p.get("periodo") or "")) is not None)
    if ok and p["robot"] in AVISOS:
        ok = re.fullmatch(rf"{p['cuit']}:[A-Za-z0-9-]{{1,20}}:\d{{1,3}}", str(p.get("aviso", ""))) is not None
    return ok


def pendientes() -> list[tuple[str, dict]]:
    out = []
    try:
        nombres = sorted(n for n in os.listdir(PEDIDOS) if n.endswith(".json"))
    except OSError:
        return []
    for n in nombres:
        ruta = os.path.join(PEDIDOS, n)
        try:
            with open(ruta, encoding="utf-8") as f:
                p = json.load(f)
        except (OSError, ValueError):
            os.replace(ruta, ruta + ".mal")
            continue
        if not _valido(p):
            os.replace(ruta, ruta + ".mal")
            continue
        out.append((ruta, p))
    return out


def _procesos_robot() -> list[tuple[int, int, str]]:
    """(pid, ppid, comando) de los procesos de este mismo usuario (Linux /proc)."""
    out, uid = [], os.getuid()
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            if os.stat(f"/proc/{d}").st_uid != uid:
                continue
            with open(f"/proc/{d}/cmdline", "rb") as f:
                cmd = f.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
            with open(f"/proc/{d}/stat", encoding="utf-8") as f:
                ppid = int(f.read().rsplit(")", 1)[1].split()[1])
            out.append((int(d), ppid, cmd))
        except (OSError, ValueError, IndexError):
            continue
    return out


def destrabar() -> str:
    """06/12/2026 (Gaby): pruebas cortadas dejaron robots sueltos que tenían tomados los candados y trababan el
    servidor (no se instalaba nada y la web andaba lenta), y sin acceso a la consola no había cómo cortarlos.
    Corta las corridas de robots (robots.correr y sus navegadores) del usuario robot, menos este proceso y los suyos."""
    import signal
    yo = os.getpid()
    mios, p = {yo}, os.getppid()
    while p > 1 and p not in mios:
        mios.add(p)
        try:
            with open(f"/proc/{p}/stat", encoding="utf-8") as f:
                p = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    procs = _procesos_robot()
    hijos: dict[int, list[int]] = {}
    for pid, pp, _ in procs:
        hijos.setdefault(pp, []).append(pid)
    # 15/12/2026 (Gaby: destrabó y el DTV de 9 horas siguió «corriendo» con 8 pedidos atrás): los pedidos corren dentro
    # de «robots.pedidos», no de «robots.correr», y ese proceso tenía tomado el candado de la fila. También se corta.
    raices = [pid for pid, _, cmd in procs if pid not in mios
              and re.search(r"robots[./]correr|robots[./]pedidos|test_web_radar|leer_todos", cmd) and "rapidos" not in cmd]
    matar = set()
    pend = list(raices)
    while pend:
        x = pend.pop()
        if x in matar or x in mios:
            continue
        matar.add(x)
        pend.extend(hijos.get(x, []))
    for pid in matar:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    return f"OK destrabado: {len(raices)} corrida(s) de robots cortada(s), {len(matar)} proceso(s) en total"


def _procesar_avisos(lista) -> list:
    """Los avisos SIN VEP se mandan al instante (no entran a ARCA, no esperan el candado de las corridas)."""
    from . import avisos
    resto = []
    for ruta, p in lista:
        if p["robot"] == "destrabar":                     # 06/12/2026: botón de Sistema (solo administradores)
            os.remove(ruta)
            try:
                _anotar(p, "terminado", destrabar())
            except Exception as e:
                _anotar(p, "error", f"{type(e).__name__}: {e}")
            continue
        if p["robot"] == "reporte_revisiones":
            os.remove(ruta)
            try:
                avisos.encolar_mail(REPORTE_REVISIONES_PARA, p["asunto"], p["cuerpo"], motivo="reporte de revisiones")
                avisos.enviar_cola()
                _anotar(p, "terminado", "OK reporte encolado")
            except Exception as e:
                _anotar(p, "error", f"{type(e).__name__}: {e}")
            continue
        if p["robot"] in ("mail_cliente", "escalar_borradores", "aviso_venc_anuales", "reset_clave"):      # 28/11/2026: no entran a ARCA
            os.remove(ruta)
            try:
                r = (avisos.mail_cliente(p) if p["robot"] == "mail_cliente" else avisos.aviso_vencimientos_anuales(p)
                     if p["robot"] == "aviso_venc_anuales" else avisos.reset_clave(p) if p["robot"] == "reset_clave"
                     else avisos.escalar_borradores(p))
                _anotar(p, "terminado" if r.startswith("OK") else "con problemas", r)
            except Exception as e:
                _anotar(p, "error", f"{type(e).__name__}: {e}")
            continue
        if p["robot"] == "facturador_mail":                              # 08/12/2026
            os.remove(ruta)
            try:
                from . import facturador_emitir
                r = facturador_emitir.mandar_por_mail(p)
                _anotar(p, "terminado" if r.startswith("OK") else "con problemas", r)
            except Exception as e:
                _anotar(p, "error", f"{type(e).__name__}: {e}")
            continue
        if p["robot"] == "facturador_cert":                              # 07/12/2026
            os.remove(ruta)
            try:
                from . import facturador_emitir
                r = facturador_emitir.tramite(p)
                _anotar(p, "terminado" if r.startswith("OK") else "con problemas", r)
            except Exception as e:
                _anotar(p, "error", f"{type(e).__name__}: {e}")
            continue
        if p["robot"] in ("facturador_aviso", "facturador_emitir"):      # 07/12/2026
            os.remove(ruta)
            try:
                if p["robot"] == "facturador_aviso":
                    if p["para"]:
                        avisos.encolar_mail(p["para"], p["asunto"], p["cuerpo"], cc=p["cc"], motivo=f"facturador {p['cuit']}")
                        avisos.enviar_cola()
                    r = "OK aviso encolado" if p["para"] else "sin destinatario"
                else:
                    from . import facturador_emitir
                    r = facturador_emitir.procesar(p)
                _anotar(p, "terminado" if r.startswith("OK") and "error" not in r else "con problemas", r)
            except Exception as e:
                _anotar(p, "error", f"{type(e).__name__}: {e}")
            continue
        if p["robot"] == "mail_dfe":
            os.remove(ruta)
            try:
                r = avisos.mail_dfe(p)
                _anotar(p, "terminado" if r.startswith("OK") else "con problemas", r)
            except Exception as e:
                _anotar(p, "error", f"{type(e).__name__}: {e}")
            continue
        if p["robot"] == "aviso_enviar" or (p["robot"] == "aviso_vep" and not avisos.vep_programado()):
            os.remove(ruta)
            try:
                r = avisos.accion_web(p["aviso"], con_vep=p["robot"] == "aviso_vep", por=p.get("por") or "?")
                _anotar(p, "terminado" if r.startswith("OK") else "con problemas", r)
            except Exception as e:
                _anotar(p, "error", f"{type(e).__name__}: {e}")
        else:
            resto.append((ruta, p))
    return resto


def _limpiar_cortados() -> None:
    """Un pedido quedó 'corriendo' pero ningún proceso lo está corriendo (se cortó: actualización, reinicio, falta de
    memoria). Solo se llama con el candado tomado, o sea, cuando seguro no hay otro pedido en curso (25/11/2026)."""
    lista = _estado_leer()
    cambio = False
    for x in lista:
        if x.get("estado") == "corriendo":
            x.update(estado="se cortó", detalle="la corrida se interrumpió sin terminar (reinicio o actualización del "
                     "servidor): volver a pedirla", actualizado=dt.datetime.now().isoformat(timespec="seconds"))
            cambio = True
    if cambio:
        _estado_guardar(lista)


def _iva_ddjj_automatica() -> None:
    """03/12/2026: lectura automática de las DDJJ de IVA que faltan (Proyección de IVA), sin esperar un botón.
    Corre con el candado tomado (no se pisa con las corridas) y queda anotada como un pedido más."""
    from . import robot_iva_ddjj
    try:
        if not robot_iva_ddjj.toca_automatica():
            return
    except Exception:
        return
    import datetime as _dt
    import uuid as _uuid
    p = {"id": _uuid.uuid4().hex, "fecha": _dt.datetime.now().isoformat(timespec="seconds"), "por": "automático",
         "cuit": "00000000000", "robot": "iva_ddjj_todos"}
    _anotar(p, "corriendo")
    try:
        res = robot_iva_ddjj.leer_todos(4, "automático")
        _anotar(p, "terminado" if res.startswith("OK") else "con problemas", res)
    except Exception as e:
        _anotar(p, "error", f"{type(e).__name__}: {e}")
    try:
        from .correr import _publicar
        _publicar()
    except Exception:
        pass


# 08/12/2026 (Gaby: "ya pedí el csr pero no hay novedad"): lo que no usa el navegador ni entra a ARCA por la web tiene
# su propio proceso (cron cada minuto, candado propio): antes esperaba a que terminara la corrida que tuviera tomado el
# proceso de pedidos (p. ej. la lectura automática de DDJJ de IVA, ~15 min).
RAPIDOS = {"destrabar", "reporte_revisiones", "mail_cliente", "escalar_borradores", "aviso_venc_anuales", "reset_clave",
           "facturador_cert", "facturador_aviso", "facturador_emitir", "facturador_mail", "mail_dfe"}


COLGADO_MIN = 150          # 15/12/2026 (Gaby: un DTV de 9 horas frenó 8 pedidos): más que esto, el pedido se corta solo
COLGADO_LARGOS_MIN = 420   # las corridas de todos los clientes (LARGOS) tienen su propio tope de 6 horas


def _cortar_colgado(ahora: dt.datetime | None = None, matar=None) -> str:
    """Un pedido «corriendo» hace más de COLGADO_MIN: se corta el proceso de pedidos (no los rápidos ni este) para que la
    fila siga sola, sin tocar «Destrabar». Queda anotado «se cortó» con cuánto llevaba. Devuelve qué hizo."""
    ahora = ahora or dt.datetime.now()
    lista = _estado_leer()
    largos = []
    for x in lista:
        if x.get("estado") != "corriendo":
            continue
        try:
            ya = (ahora - dt.datetime.fromisoformat(x.get("inicio") or x["actualizado"])).total_seconds() / 60
        except (KeyError, ValueError, TypeError):
            continue
        if ya > (COLGADO_LARGOS_MIN if x.get("robot") in LARGOS else COLGADO_MIN):
            largos.append((x, ya))
    if not largos:
        return ""
    if matar:
        matar()
    elif os.path.realpath(PUBLICO).startswith("/var/lib/robots"):   # solo en el servidor de verdad, nunca en una prueba
        _matar_pedidos()
    for x, ya in largos:
        x.update(estado="se cortó", detalle=f"llevaba {round(ya)} min sin terminar: se cortó solo para que sigan los demás "
                 "pedidos (lo que alcanzó a leer quedó guardado); volver a pedirlo",
                 actualizado=ahora.isoformat(timespec="seconds"))
    _estado_guardar(lista)
    return f"cortados {len(largos)}"


def _matar_pedidos() -> None:
    """Corta los procesos «robots.pedidos» de la fila normal (no los «rapidos», ni este) con sus navegadores."""
    import signal
    yo = os.getpid()
    procs = _procesos_robot()
    hijos: dict[int, list[int]] = {}
    for pid, pp, _ in procs:
        hijos.setdefault(pp, []).append(pid)
    pend = [pid for pid, _, cmd in procs if pid != yo and re.search(r"robots[./]pedidos", cmd)
            and "rapidos" not in cmd and "vigilar" not in cmd]
    matar = set()
    while pend:
        x = pend.pop()
        if x in matar or x == yo:
            continue
        matar.add(x)
        pend.extend(hijos.get(x, []))
    for pid in matar:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def procesar_rapidos() -> int:
    try:
        _cortar_colgado()
    except Exception:
        pass
    lista = [(r, p) for r, p in pendientes() if p["robot"] in RAPIDOS and not _no_es_hora(p)]
    _procesar_avisos(lista)
    return len(lista)


def antes_de_la_diaria(ahora: dt.datetime | None = None) -> bool:
    """15/12/2026: la diaria de las 20:00 (lun-vie) no corrió el 12 ni el 14 porque un pedido largo tenía el candado
    toda la noche. De 19:50 a 20:05 la fila de pedidos no arranca nada nuevo: la diaria toma el candado primero."""
    ahora = ahora or dt.datetime.now()
    return ahora.weekday() < 5 and (19 * 60 + 50) <= ahora.hour * 60 + ahora.minute < (20 * 60 + 5)


def procesar() -> int:
    if antes_de_la_diaria():
        return 0
    lista = _procesar_avisos([(r, p) for r, p in pendientes() if not _no_es_hora(p) and p["robot"] not in RAPIDOS])
    if en_descanso():                                       # 10/12/2026: pausa entre tandas: solo lo pedido a mano
        lista = [(r, p) for r, p in lista if not p.get("reintento")]
        if not lista:
            return 0
    try:                                                     # mails a clientes que ya llegaron a su hora (28/11/2026)
        from . import avisos
        avisos.enviar_cola(solo_programados=True)
    except Exception:
        pass
    if not lista:
        try:                                                 # sin pedidos: igual se limpian los que quedaron colgados
            with open(CANDADO, "a") as candado:
                fcntl.flock(candado, fcntl.LOCK_EX | fcntl.LOCK_NB)
                _limpiar_cortados()
                prog = programada_vencida()
                if prog:
                    _correr_programada(prog)
                    try:
                        from .correr import _publicar
                        _publicar()
                    except Exception:
                        pass
                else:
                    _iva_ddjj_automatica()
        except (BlockingIOError, OSError):
            pass
        return 0
    with open(CANDADO, "a") as candado:
        try:
            fcntl.flock(candado, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return _carril_rapido(lista)
        _limpiar_cortados()
        return _correr_lista(lista)
    return 0


# 03/12/2026 (Gaby): "que una corrida de una proyección no tarde dos horas". Mientras hay una corrida larga, los pedidos
# de UN cliente van por el carril rápido: un navegador reservado (correr.RESERVA_PEDIDOS), sin esperar el candado
# general. Para que ARCA no corte sesiones, cada ingreso toma el candado de su clave (correr.candado_arca): si la
# corrida larga está justo con un cliente de ese mismo apoderado, el pedido espera a que termine ese cliente.
LARGOS = {"iva_ddjj_todos", "proyeccion_iva_todos", "cruce_historico"}


def _carril_rapido(lista) -> int:
    rapidos = [(r, p) for r, p in lista if p["robot"] not in LARGOS]
    for _, p in lista:
        if p["robot"] in LARGOS and not any(x.get("id") == p["id"] and x.get("estado") == "en espera" for x in _estado_leer()):
            _anotar(p, "en espera", "hay otra corrida en curso; se toma apenas termine")
    return _correr_lista(rapidos, rapido=True) if rapidos else 0


TANDA_MIN = 40      # 08/12/2026: 500 reintentos tuvieron tomado el servidor toda la tarde (no se instalaban versiones
                    # y la diaria de las 20:00 no arrancaba): la corrida de pedidos suelta el candado cada tanto;
                    # lo que queda sigue en la bandeja y lo toma la próxima pasada (cada minuto)
# 10/12/2026 (Gaby): "en tandas de 30 a 45 minutos y una pausa de 5 intermedia para lo que piden los chicos": después
# de cada tanda, 5 minutos en los que solo entra lo pedido a mano (no los reintentos masivos)
DESCANSO_MIN = 5
DESCANSO = os.environ.get("ROBOTS_DESCANSO", "/tmp/robots_pedidos_descanso")


def en_descanso(ahora: dt.datetime | None = None) -> bool:
    try:
        with open(DESCANSO, encoding="utf-8") as f:
            hasta = dt.datetime.fromisoformat(f.read().strip())
    except (OSError, ValueError):
        return False
    return (ahora or dt.datetime.now()) < hasta


def _empezar_descanso() -> None:
    try:
        with open(DESCANSO, "w", encoding="utf-8") as f:
            f.write((dt.datetime.now() + dt.timedelta(minutes=DESCANSO_MIN)).isoformat(timespec="seconds"))
    except OSError:
        pass


def _correr_lista(lista, rapido: bool = False) -> int:
    from .correr import _publicar, candado_cliente, correr_uno
    hechos = 0
    t0 = dt.datetime.now()
    mias = {os.path.basename(r) for r, _ in lista}
    for ruta, p in lista:
        if not rapido and (dt.datetime.now() - t0).total_seconds() > TANDA_MIN * 60:
            if any(x.get("reintento") for _, x in lista):
                _empezar_descanso()
            break
        # 08/12/2026: un pedido hecho a mano (0prio_) que llegó después corta la tanda para entrar enseguida
        if not rapido and not os.path.basename(ruta).startswith("0prio_") and hechos:
            try:
                if any(n.startswith("0prio_") and n.endswith(".json") and n not in mias for n in os.listdir(os.path.dirname(ruta))):
                    break
            except OSError:
                pass
        try:
            os.remove(ruta)                                  # se saca de la bandeja ANTES de correr (no repetir)
        except FileNotFoundError:
            continue
        _anotar(p, "corriendo", "carril rápido (hay una corrida larga en curso)" if rapido else "")
        try:
            if p["robot"] in AVISOS:                         # aviso + VEP: entra a ARCA a generar el VEP
                from . import avisos
                with candado_cliente(p["cuit"]):
                    res = avisos.accion_web(p["aviso"], con_vep=True, por=p.get("por") or "?")
            elif p["robot"] == "iva_ddjj_todos":              # Gaby 02/12/2026: Proyección de IVA, ahora
                from . import robot_iva_ddjj                   # 03/12/2026: resultado real (antes decía OK siempre)
                res = robot_iva_ddjj.leer_todos(4, p.get("por") or "")
            elif p["robot"] == "vep_ccma":                   # VEP de autónomos / monotributo (26/11/2026)
                from . import robot_vep_ccma
                with candado_cliente(p["cuit"]):
                    v = robot_vep_ccma.correr(p["cuit"], p["medio"], p["secciones"], por=p.get("por") or "",
                                              periodo=p.get("periodo") or "")
                res = (f"OK VEP {v['vep']} por $ {v.get('importe') or 0:,.2f} ({p['medio']}), autónomos / monotributo"
                       + (f" período {p['periodo']}" if p.get("periodo") else "")
                       .replace(",", "X").replace(".", ",").replace("X", "."))
            elif p["robot"] == "vep_iva90":                  # VEP del IVA a 90 días (26/11/2026)
                from . import avisos
                with candado_cliente(p["cuit"]):
                    res = avisos.vep_iva90(p)
            elif p["robot"] == "vep_deuda":                  # VEP de deuda pedido desde la web (20/11/2026)
                from . import avisos, robot_vep_deuda
                with candado_cliente(p["cuit"]):
                    v = robot_vep_deuda.correr(p["cuit"], p["conceptos"], p["medio"], por=p.get("por") or "")
                res = (f"OK VEP {v['vep']} por $ {v.get('importe') or 0:,.2f} ({p['medio']}), vence hoy a la medianoche"
                       .replace(",", "X").replace(".", ",").replace("X", "."))
                if p.get("enviar"):
                    res += " · " + avisos.mail_vep_deuda(p["cuit"], v, p.get("por") or "?")
            elif p["robot"] == "proyeccion_iva_todos":        # botón de Guido2 (03/12/2026), a las 6:00
                res = _proyeccion_iva_todos(p.get("periodo") or "")
            elif p["robot"] == "proyeccion_iva":              # botón de cada fila de la Proyección de IVA (03/12/2026)
                res = correr_uno("todo", p["cuit"], p.get("periodo") or None, visible=False, modo="proyeccion")
            elif p["robot"] == "todo_rapida":                 # Gaby 02/12/2026: botón al lado de "datos al"
                res = correr_uno("todo", p["cuit"], None, visible=False, modo="diaria")
            elif p.get("meses"):                              # rango especial (Gaby 05/12/2026, inspecciones)
                res = correr_uno(p["robot"], p["cuit"], p["periodo"], visible=False, modo="completo", meses=p["meses"])
                res = f"{res} · rango especial: {p['meses']} meses hasta {p['periodo'][5:]}/{p['periodo'][:4]}"
            else:
                res = correr_uno(p["robot"], p["cuit"], None, visible=False, modo="completo",
                                 fecha_cierre=p.get("fecha_cierre") or "",
                                 meses=12 if p["robot"] in ("mis_comprobantes", "f931") else None)   # 12 meses (F.931: 06/12/2026)
            _anotar(p, "terminado" if res.startswith("OK") else "con problemas",
                    res + (" · por el carril rápido (había una corrida larga en curso)" if rapido else ""))
        except Exception as e:                               # nunca dejar la tarea trabada
            _anotar(p, "error", f"{type(e).__name__}: {e}")
        hechos += 1
    try:
        _publicar()
    except Exception:
        pass
    return hechos


if __name__ == "__main__":
    import sys as _sys
    if len(_sys.argv) > 1 and _sys.argv[1] == "vigilar":         # 15/12/2026: aparte, por si se cuelga un rápido
        print(_cortar_colgado() or "sin pedidos colgados")
    elif len(_sys.argv) > 1 and _sys.argv[1] == "rapidos":
        print(f"{procesar_rapidos()} pedido(s) rápido(s) procesado(s)")
    else:
        print(f"{procesar()} pedido(s) procesado(s)")
