"""Robot TODO: un cliente, un solo ingreso a ARCA, todas las fuentes de los informes.

Orden: Cuentas Tributarias -> Mis Facilidades -> Domicilio Fiscal Electrónico -> SIFERE ->
       Declaración en línea (F931) -> Portal IVA (Libro IVA de los meses presentados) -> Mis Comprobantes.
- Si la sesión vence, vuelve a entrar y sigue donde quedó (hasta 3 reingresos).
- Si una fuente falla (o el cliente no tiene ese servicio), se anota y se sigue con la siguiente.
- Lo ya bajado de meses anteriores no se vuelve a bajar (salvo --forzar).
Después genera los informes (relación débito/crédito y situación fiscal).

Modos (pedido del 16/11/2026):
  diaria    lunes a viernes: Cuentas Tributarias (deuda / VEP impagos) + e-ventanilla de ARCA
  planes    días 20 y 30:    Mis Facilidades (cuotas vencidas y a vencer)
  semanal   sábado:          todo lo demás + fiscalizaciones + ventanillas de ARBA y AGIP -> relación D/C
  completo  todo junto (a pedido o primera corrida)
Lo que un modo no lee se toma de la última corrida que sí lo leyó (queda anotado de qué fecha es).
"""
from __future__ import annotations

import json
import re
import os
import glob
from datetime import date, timedelta

from . import arca, robot_agip, robot_ccma, robot_mis_retenciones, robot_sct_historico, robot_arba, robot_ddjj_presentadas, robot_fiscalizaciones, robot_dfe, robot_f931, robot_libro_iva, robot_mis_comprobantes, robot_observados, robot_sifere, robot_sistema_registral, robot_padron_cm, robot_pyme_iva, robot_planes_todos, robot_saldos_compensables, robot_iva_ddjj
from . import robot_situacion_fiscal as rsf

DATOS = os.environ.get("ROBOTS_DATOS", "/var/lib/robots/datos")


def _de_noche() -> bool:
    from datetime import datetime
    h = datetime.now().hour
    return h >= 19 or h < 7


def mc_faltantes(cuit: str, hoy) -> list[str]:
    """Meses de los últimos 12 (sin el en curso) sin Mis Comprobantes bajado."""
    out, d = [], hoy.replace(day=1)
    for _ in range(12):
        d = (d - timedelta(days=1)).replace(day=1)
        p = d.strftime("%Y-%m")
        if not os.path.exists(os.path.join(DATOS, cuit, p, "resultado.json")):
            out.append(p)
    return sorted(out)


def libros_iva_faltantes(cuit: str, hoy) -> list[str]:
    """Meses de los últimos 12 con DDJJ de IVA presentada (según el Portal IVA) y sin Libro IVA bajado."""
    if robot_iva_ddjj.no_inscripto(cuit):                       # exento / monotributo: no tiene Libro IVA
        return []
    try:
        with open(os.path.join(DATOS, cuit, "iva_ddjj", "presentadas.json"), encoding="utf-8") as fh:
            pres = {str(x.get("periodo") or "") for x in json.load(fh)}
    except (OSError, ValueError, TypeError, AttributeError):
        return []
    desde = f"{hoy.year - 1}-{hoy.month:02d}"
    return sorted(p for p in pres if re.fullmatch(r"\d{4}-\d{2}", p) and desde <= p < hoy.strftime("%Y-%m")
                  and not os.path.exists(os.path.join(DATOS, cuit, "libro_iva", f"{p}.json")))


def es_empleador(cuit: str) -> bool:
    """False solo si el último Sistema Registral leído trae impuestos y ninguno es el 301 activo (si no se sabe: True)."""
    import glob
    import json
    try:
        ult = sorted(glob.glob(os.path.join(DATOS, cuit, "sistema_registral", "*.json")))
        imp = (json.load(open(ult[-1], encoding="utf-8")).get("impuestos") or []) if ult else []
    except Exception:
        return True
    if not imp:
        return True
    return any(str(i.get("codigo")) == "301" and re.match(r"ACTIVO", str(i.get("estado") or ""), re.I) for i in imp)


def correr(cuit, periodo, usuario, clave, metodo="Directo", visible=False, meses: int = 12,
           forzar: bool = False, informes: bool = True, arba: tuple | None = None, agip: tuple | None = None,
           modo: str = "completo", historico: bool = False, **_):
    """arba = (usuario, CIT) y agip = (usuario, Clave Ciudad) si el cliente tiene esas claves en el almacén."""
    hoy = date.today()
    periodos = arca.periodos_ultimos(meses, periodo)
    # 26/11/2026 (Gaby): cliente nuevo -> el cruce de percepciones arranca con 5 años (una sola vez); después, 2 meses
    from . import percepciones_hist as hist
    m_hist = hist.HISTORICO_MESES if (modo == "completo" and (historico or hist.es_cliente_nuevo(cuit))) else None
    periodos_cruce = arca.periodos_ultimos(m_hist, periodo) if m_hist else periodos
    destino = os.path.join(DATOS, cuit, "situacion", hoy.isoformat())
    os.makedirs(destino, exist_ok=True)
    delegacion = metodo == "Delegación" or usuario != cuit
    rsf.USUARIO_ACTUAL["cuit"], rsf.USUARIO_ACTUAL["cliente"] = usuario, cuit
    sit = {"cuit": cuit, "fecha": hoy.isoformat(), "alertas": [], "archivos": {}, "reingresos": 0}
    avance_mf: dict = {}
    est = {"mc": {}, "f931": {}, "sifere": {}, "dfe": {}, "arba": {}, "presentadas": {}, "liva": {}, "obs": {}, "arba_dfe": {}, "agip": {}, "fisc": {}, "ccma": {}, "scth": {}, "mret": {}, "sreg": {}, "pcm": {}, "pyme": {}, "ptodos": {}, "ivadj": {}}

    def p_sct(ctx, portal):
        sit["sct"] = rsf.leer_cuentas_tributarias(ctx, portal, cuit, destino, hoy, delegacion)
        return "OK"

    def p_mf(ctx, portal):
        sit["mis_facilidades"] = rsf.leer_mis_facilidades(ctx, portal, cuit, destino, hoy, delegacion, avance_mf)
        return "OK"

    pasos = [("cuentas_tributarias", p_sct), ("mis_facilidades", p_mf),
             ("ccma", robot_ccma.paso(cuit, usuario, est["ccma"])),
             ("sct_historico", robot_sct_historico.paso(cuit, est["scth"])),
             ("ddjj_presentadas", robot_ddjj_presentadas.paso(cuit, est["presentadas"])),
             ("dfe", robot_dfe.paso(cuit, usuario, est["dfe"])),
             ("sifere", robot_sifere.paso(cuit, periodos, est["sifere"], forzar)),
             ("f931", robot_f931.paso(cuit, periodos, est["f931"], forzar)),
             ("libro_iva", robot_libro_iva.paso(cuit, periodos_cruce, est["liva"], forzar)),
             ("iva_ddjj", robot_iva_ddjj.paso(cuit, est["ivadj"])),           # saldos de la DDJJ de IVA (02/12/2026)
             ("mis_retenciones", robot_mis_retenciones.paso(cuit, est["mret"], meses=m_hist)),
             ("sistema_registral", robot_sistema_registral.paso(cuit, est["sreg"])),   # ficha del cliente (25/11/2026)
             ("padron_cm", robot_padron_cm.paso(cuit, est["pcm"])),                    # constancia CM y jurisdicciones
             ("pyme_iva", robot_pyme_iva.paso(cuit, est["pyme"])),                     # IVA a 90 días (F.1272)
             ("observados", robot_observados.paso(cuit, est["obs"])),
             ("fiscalizaciones", robot_fiscalizaciones.paso(cuit, est["fisc"])),
             ("mis_comprobantes", robot_mis_comprobantes.paso_periodos(cuit, periodos_cruce, est["mc"], forzar))]
    # 08/12/2026 (Gaby): "si no está inscripto como empleador, el F.931 no corresponde" (la inscripción sale del
    # Sistema Registral o del Registro Único Tributario): con el último leído sin 301 activo, no se baja el F.931.
    if not es_empleador(cuit):
        pasos = [x for x in pasos if x[0] != "f931"]
        est["f931"]["resultado"] = "no corresponde: no está inscripto como empleador (Sistema Registral, sin 301)"
    if modo == "completo":
        # saldos a favor por impuesto y período, sin lo prescripto (Gaby 28/11/2026): corrida completa del fin de semana
        pasos.append(("saldos_compensables", robot_saldos_compensables.paso(cuit, est.setdefault("scomp", {}))))
    # Deuda fiscal al cierre (Gaby 28/11/2026): una vez por año por cliente, a los 45 días de su cierre, en la corrida
    # de la NOCHE (de día Cuentas Tributarias falla seguido): pagos posteriores al cierre + todos los planes + Excel.
    from . import deuda_cierre, robot_pagos_sct
    cierre_auto = deuda_cierre.toca_anual(cuit, hoy) if _de_noche() else None
    if cierre_auto and not deuda_cierre.tomar_cupo(hoy):
        cierre_auto = None                             # ya se hicieron los de esta noche: sigue otra noche
    if cierre_auto:
        pasos.append(("pagos_sct", robot_pagos_sct.paso(cuit, cierre_auto + timedelta(days=1), est.setdefault("psct", {}))))
        pasos.append(("planes_todos", robot_planes_todos.paso(cuit, est["ptodos"], cierre_auto.isoformat())))
    elif historico:
        # Deuda fiscal al cierre (Gaby, 26/11/2026): todos los planes de pago, también caducos y cancelados (tanda nocturna).
        pasos.append(("planes_todos", robot_planes_todos.paso(cuit, est["ptodos"])))
    if modo in ("diaria", "proyeccion"):
        # 25/11/2026 (Tomás): la diaria también mira Mis Comprobantes del mes en curso (y del anterior mientras su DJ de
        # IVA no está presentada, hasta el día 20) para ver cómo viene el IVA. Se vuelve a bajar todos los días.
        en_curso = [hoy.strftime("%Y-%m")]
        ant = (hoy.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
        if hoy.day <= 20 and not os.path.exists(os.path.join(DATOS, cuit, "libro_iva", f"{ant}.json")):
            en_curso.append(ant)
        if modo == "proyeccion" and periodo:                 # 03/12/2026: el que programa la corrida elige el mes
            en_curso = [periodo]
        elif robot_iva_ddjj.no_inscripto(cuit):
            # 04/12/2026 (Gaby, Asociación Civil exenta): sin Libro IVA, las ventas salen de Mis Comprobantes: la diaria
            # completa los meses de los últimos 12 que no estén bajados (los ya bajados no se repiten)
            en_curso += [p for p in mc_faltantes(cuit, hoy) if p not in en_curso]
        pasos = [p for p in pasos if p[0] != "mis_comprobantes"] + [
            ("mis_comprobantes", robot_mis_comprobantes.paso_periodos(cuit, en_curso, est["mc"], forzar=True))]
    # 03/12/2026 (Gaby): modo "proyeccion" = solo lo que arma la Proyección de IVA (Mis Comprobantes + DDJJ anterior)
    elegir = {"diaria": {"cuentas_tributarias", "dfe", "mis_comprobantes"}, "planes": {"mis_facilidades", "ccma"},
              "proyeccion": {"mis_comprobantes"}}.get(modo)
    if modo in ("diaria", "proyeccion") and robot_iva_ddjj.falta_leer(cuit, hoy):
        # Gaby 02/12/2026 (Proyección de IVA): la diaria entra al Portal IVA solo hasta leer la DDJJ del mes anterior
        elegir = elegir | {"iva_ddjj"}
    if modo in ("diaria", "proyeccion"):
        # 03/12/2026 (Gaby, Peuya): lo primero es el Libro IVA declarado. Si hay DDJJ de IVA presentada (últimos 12
        # meses) y su Libro IVA no está bajado, la diaria lo baja del Portal IVA; no espera a la corrida semanal.
        falta_liva = libros_iva_faltantes(cuit, hoy)
        if falta_liva:
            pasos = [p for p in pasos if p[0] != "libro_iva"] + [
                ("libro_iva", robot_libro_iva.paso(cuit, falta_liva, est["liva"], forzar))]
            elegir = elegir | {"libro_iva"}
    if modo not in ("diaria", "proyeccion") and not robot_iva_ddjj.es_inscripto(cuit):
        pasos = [p for p in pasos if p[0] != "iva_ddjj"]            # monotributo / exento: no tiene DDJJ de IVA
    if elegir:
        pasos = [p for p in pasos if p[0] in elegir]
        if modo in ("diaria", "planes", "proyeccion"):
            arba = None                              # ventanillas y DJ de ARBA: solo en la semanal
            agip = None                              # AGIP: solo en la semanal
    r = arca.ejecutar(usuario, clave, pasos, os.path.join(DATOS, cuit, "capturas"), visible,
                      seguir_si_falla=True)

    # ARBA (IIBB local): ingreso propio, después de ARCA. Reintenta una vez ante un corte.
    # Gaby 26/11/2026: si es Convenio Multilateral, las DJ de IIBB local de ARBA no corresponden (Nabajuma).
    arba_local = bool(arba) and not robot_agip._es_convenio(cuit)
    if arba and not arba_local:
        r["_errores"].pop("arba", None)
    if arba_local:
        for intento in range(2):
            try:
                robot_arba.paso(arba[0], arba[1], periodos, est["arba"], forzar)()
                r["_errores"].pop("arba", None)
                break
            except arca.ClaveInvalida as e:
                r["_errores"]["arba"] = f"CIT de ARBA rechazada: {e}"
                break
            except Exception as e:
                r["_errores"]["arba"] = f"{type(e).__name__}: {str(e).splitlines()[0][:200]}"
                if not arca.es_corte(e):
                    break
                arca.pausa(30, 60)

    # ARBA: ventanilla del Domicilio Fiscal Electrónico (lee y resume; no abre las SIN NOTIFICAR)
    if arba and "CIT de ARBA rechazada" not in str(r["_errores"].get("arba", "")):
        from . import robot_arba_dfe
        try:
            robot_arba_dfe.paso(arba[0], arba[1], est["arba_dfe"], meses=m_hist)()
        except Exception as e:
            r["_errores"]["arba_dfe"] = f"{type(e).__name__}: {str(e).splitlines()[0][:200]}"

    # AGIP (Ciudad): ingreso propio con Clave Ciudad, ventana visible (en el servidor: xvfb-run)
    if agip:
        try:
            robot_agip.paso(agip[0], agip[1], cuit, est["agip"], miba=agip[2] if len(agip) > 2 else None, meses=m_hist)()
        except arca.ClaveInvalida as e:
            r["_errores"]["agip"] = f"Clave Ciudad rechazada: {e}"
        except Exception as e:
            r["_errores"]["agip"] = f"{type(e).__name__}: {str(e).splitlines()[0][:200]}"

    # cruce de percepciones con todo lo acumulado (ARBA y AGIP se bajan después de Mis Retenciones)
    try:
        from . import percepciones
        percepciones.cruzar(cuit)
    except Exception:
        pass
    if m_hist and "mis_retenciones" not in r["_errores"] and "libro_iva" not in r["_errores"]:
        hist.marcar_historico(cuit, m_hist, hoy, {"arba": "arba_dfe" not in r["_errores"] if arba else None,
                                                   "agip": "agip" not in r["_errores"] if agip else None})

    # situación fiscal (mismo formato que el robot situacion_fiscal)
    sit["reingresos"] = r["_reingresos"]
    sit["modo"] = modo
    # lo que este modo no leyó: se toma de la última situación que sí lo tenga (con su fecha)
    previas = sorted(glob.glob(os.path.join(DATOS, cuit, "situacion", "*", "resultado.json")), reverse=True)
    for parte in ("sct", "mis_facilidades"):
        if parte in sit:
            continue
        for ruta in previas:
            try:
                with open(ruta, encoding="utf-8") as f:
                    prev = json.load(f)
            except Exception:
                continue
            if parte in prev:
                sit[parte] = prev[parte]
                sit.setdefault("tomado_de", {})[parte] = prev.get("fecha") if prev.get("fecha") != hoy.isoformat() \
                    else prev.get("tomado_de", {}).get(parte, prev.get("fecha"))
                break
    for parte in ("sct", "mis_facilidades"):
        if parte in sit:
            sit["alertas"] += sit[parte]["alertas"]
    if est["presentadas"].get("presentadas"):
        robot_ddjj_presentadas.depurar_alertas(sit, est["presentadas"]["presentadas"])
    if "sct" in sit or "mis_facilidades" in sit:
        with open(os.path.join(destino, "resultado.json"), "w", encoding="utf-8") as f:
            json.dump(sit, f, ensure_ascii=False, indent=1, default=str)
        rsf.guardar_excel(sit, os.path.join(destino, "situacion_fiscal.xlsx"))

    resumen = {"cuit": cuit, "fecha": hoy.isoformat(), "modo": modo, "periodos": periodos, "reingresos": r["_reingresos"],
               "errores": r["_errores"], "mis_comprobantes": est["mc"], "f931": est["f931"],
               "sifere": est["sifere"], "libro_iva": est["liva"], "observados": est["obs"].get("resultado", ""), "arba": (est["arba"] if arba_local else "no corresponde (Convenio Multilateral: las DJ van por SIFERE)" if arba else "sin CIT cargada"),
               "arba_dfe": est["arba_dfe"] if arba else "sin CIT cargada",
               "agip": est["agip"].get("servicios", est["agip"]) if agip else "sin Clave Ciudad cargada",
               "fiscalizaciones": est["fisc"].get("servicios", {}),
               "ccma": est["ccma"].get("resultado", ""), "sct_historico": est["scth"].get("resultado", ""),
               "mis_retenciones": est["mret"].get("resultado", ""), "sistema_registral": est["sreg"].get("resultado", ""),
               "padron_cm": est["pcm"].get("resultado", ""), "pyme_iva": est["pyme"].get("resultado", ""), "planes_todos": est["ptodos"].get("resultado", ""), "saldos_compensables": est.get("scomp", {}).get("resultado", ""),
               # 04/12/2026: también estas partes, para que un error viejo se borre cuando vuelven a salir bien
               "iva_ddjj": ("OK" if est["ivadj"] else ""), "pagos_sct": ("OK" if est.get("psct") else ""), "dfe": {k: est["dfe"].get(k) for k in ("total", "sin_abrir", "altas_sin_abrir")}}
    with open(os.path.join(DATOS, cuit, f"corrida_todo_{hoy.isoformat()}_{modo}.json"), "w", encoding="utf-8") as f:
        json.dump(resumen, f, ensure_ascii=False, indent=1, default=str)

    if informes:
        from . import informe
        try:
            resumen["informes"] = informe.generar_cliente(cuit, periodos)
        except Exception as e:
            resumen["errores"]["informes"] = f"{type(e).__name__}: {e}"
    if r["_errores"] and not ("sct" in sit or "mis_facilidades" in sit or est["mc"] or est["liva"]):
        raise arca.ErrorRobot(f"Ninguna fuente se pudo leer: {r['_errores']}")
    resumen["archivos"] = {"todo": {"alertas": sit["alertas"] + est["dfe"].get("alertas", []) + est["agip"].get("alertas", [])
                                    + est["fisc"].get("alertas", [])
                                    + est["ccma"].get("alertas", []) + est["scth"].get("alertas", [])
                                    + est["mret"].get("alertas", [])}}
    return resumen
