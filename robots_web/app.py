"""Aplicación web del estudio: panel de clientes, alertas, agenda y descarga de informes.
Solo LEE lo que dejan los robots. No tiene acceso a las claves fiscales.
"""
from __future__ import annotations

import re
from io import BytesIO
import json
import os
import glob
import secrets
import time
from datetime import date, datetime, timedelta
from functools import wraps

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template, request, send_file, session, url_for)

from . import analisis, asientos, claves, datos, pedidos, usuarios
from . import saldo_iibb_org as _saldo_iibb_org  # noqa: E402  (15/12/2026: saldo IIBB organismo vs DDJJ)

app = Flask(__name__)


def _clave_secreta():
    ruta = os.path.join(usuarios.BASE, "secreto.key")
    os.makedirs(usuarios.BASE, exist_ok=True)
    if not os.path.exists(ruta):
        with open(ruta, "w") as f:
            f.write(secrets.token_hex(32))
        os.chmod(ruta, 0o600)
    return open(ruta).read().strip()


app.config.update(SECRET_KEY=_clave_secreta(), SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=os.environ.get("ROBOTS_WEB_HTTP") != "1",
                  PERMANENT_SESSION_LIFETIME=timedelta(hours=10))


# ---------------------------------------------------------------- utilidades
@app.template_filter("duracion")
def _duracion(m):
    """minutos -> '3 h 25 min' (28/11/2026)."""
    try:
        m = int(m)
    except (TypeError, ValueError):
        return "—"
    return f"{m // 60} h {m % 60:02d} min" if m >= 60 else f"{m} min"


@app.template_filter("pesos")
def pesos(v):
    if v is None or v == "":
        return "—"
    try:
        v = float(v)
    except (TypeError, ValueError):
        return v
    t = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{'-' if v < 0 else ''}$ {t}"


@app.template_filter("fecha")
def fecha(v):
    if isinstance(v, date):
        return v.strftime("%d/%m/%Y")
    d = datos._fecha(v)
    return d.strftime("%d/%m/%Y") if d else (v or "—")


app.jinja_env.globals["cuit_fmt"] = datos.cuit_fmt


@app.template_filter("utilidad")
def utilidad(ratio):
    """Relación D/C como utilidad: 1,50 -> "50,00%"; 0,87 -> "−13,00%" (2 decimales, pedido de Gaby 17/11/2026)."""
    try:
        u = (float(ratio) - 1) * 100
    except (TypeError, ValueError):
        return "—"
    return ("−" if u < 0 else "") + f"{abs(u):,.2f}%".replace(",", "X").replace(".", ",").replace("X", ".")


@app.template_filter("dec")
def dec(v, n=2):
    try:
        return f"{float(v):.{n}f}".replace(".", ",")
    except (TypeError, ValueError):
        return "—"


def _ip():
    return request.headers.get("X-Forwarded-For", request.remote_addr or "")


def _csrf():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


app.jinja_env.globals["csrf"] = _csrf


def _controlar_csrf():
    if request.form.get("csrf") != session.get("csrf"):
        abort(400)


def requiere_login(f):
    @wraps(f)
    def env(*a, **k):
        if "usuario" not in session:
            return redirect(url_for("ingresar", siguiente=request.path))
        try:                                    # 09/12/2026: el rol vigente (Daniela pasó a supervisora con la sesión abierta)
            r = usuarios.rol_actual(session["usuario"])
            if r is not None:
                if not r[1]:
                    session.clear()
                    return redirect(url_for("ingresar"))
                if r[0] != session.get("rol"):
                    session["rol"] = r[0]
        except Exception:
            pass
        return f(*a, **k)
    return env


def requiere_admin(f):
    @wraps(f)
    def env(*a, **k):
        if session.get("rol") != "admin":
            abort(403)
        return f(*a, **k)
    return requiere_login(env)


# 17/12/2026 (Gaby: "quiero que vuele"): cuánto tarda cada pantalla, para saber cuáles optimizar (Más -> Sistema)
_TIEMPOS = os.path.join(os.environ.get("ROBOTS_WEB_DATOS", "/var/lib/robots-web"), "tiempos.jsonl")


@app.before_request
def _t0():
    from flask import g
    g._t0 = time.perf_counter()


# 17/12/2026 (Gaby: "que funcione rápido para consultar, no estar esperando"): las listas pesadas se guardan ya armadas
# unos minutos y se sirven al instante. Se vuelven a armar apenas alguien guarda algo (cualquier POST de cualquier
# usuario) o cuando pasan PAGINAS_TTL segundos (lo nuevo de los robots). Cada usuario y sesión tiene su copia (permisos,
# código anti-falsificación); con un mensaje pendiente, con descargas o con ?fresco=1 no se usa.
PAGINAS_CACHE = {"inicio": 120, "cartera": 120, "alertas": 120, "listado_clientes": 120, "proyeccion_iva": 120,
                 "revisiones_diarias": 120, "biblioteca_general": 120, "acred_ventas": 300}
_DIR_CACHE = os.path.join(os.environ.get("ROBOTS_WEB_DATOS", "/var/lib/robots-web"), "cache_paginas")
_SELLO = os.path.join(_DIR_CACHE, "_cambio")


def _clave_cache() -> str | None:
    if request.method != "GET" or request.endpoint not in PAGINAS_CACHE or "usuario" not in session:
        return None
    if not str(request.environ.get("SERVER_SOFTWARE", "")).startswith("gunicorn"):   # solo en el servidor (no en pruebas)
        return None
    if session.get("_flashes") or request.args.get("fresco") or request.args.get("excel") or request.args.get("xlsx"):
        return None
    import hashlib
    t = f"{request.endpoint}|{request.full_path}|{session.get('usuario')}|{session.get('rol')}|{_csrf()}"
    return hashlib.sha1(t.encode()).hexdigest()


@app.before_request
def _desde_cache():
    from flask import g
    k = _clave_cache()
    g._clave_cache = k
    if not k:
        return None
    ruta = os.path.join(_DIR_CACHE, k + ".html")
    try:
        st = os.stat(ruta)
        sello = os.stat(_SELLO).st_mtime if os.path.exists(_SELLO) else 0
        if time.time() - st.st_mtime < PAGINAS_CACHE[request.endpoint] and st.st_mtime > sello:
            with open(ruta, encoding="utf-8") as fh:
                g._de_cache = True
                return app.response_class(fh.read(), mimetype="text/html")
    except OSError:
        pass
    return None


def _guardar_cache(r):
    from flask import g
    try:
        if request.method != "GET":
            if request.method == "POST" and r.status_code < 500:        # algo cambió: se rearman todas las listas
                os.makedirs(_DIR_CACHE, exist_ok=True)
                with open(_SELLO, "w") as fh:
                    fh.write(datetime.now().isoformat())
                os.utime(_SELLO, None)
            return
        k = getattr(g, "_clave_cache", None)
        if not k or getattr(g, "_de_cache", False) or r.status_code != 200 or r.mimetype != "text/html" or r.direct_passthrough:
            return
        os.makedirs(_DIR_CACHE, exist_ok=True)
        tmp = os.path.join(_DIR_CACHE, f".{k}.{os.getpid()}")
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(r.get_data(as_text=True))
        os.replace(tmp, os.path.join(_DIR_CACHE, k + ".html"))
        if secrets.randbelow(200) == 0:                                  # limpieza de vez en cuando
            lim = time.time() - 6 * 3600
            for x in os.listdir(_DIR_CACHE):
                px = os.path.join(_DIR_CACHE, x)
                if x.endswith(".html") and os.stat(px).st_mtime < lim:
                    os.remove(px)
    except Exception:
        pass


def _anotar_tiempo(r):
    from flask import g
    t0 = getattr(g, "_t0", None)
    if t0 is None or request.path.startswith("/static"):
        return
    seg = time.perf_counter() - t0
    if seg < 0.3:                                  # solo lo que se nota
        return
    try:
        linea = json.dumps({"f": datetime.now().isoformat(timespec="seconds"), "p": request.url_rule.rule if request.url_rule else request.path,
                            "m": request.method, "s": round(seg, 2), "u": session.get("usuario", "")}, ensure_ascii=False)
        with open(_TIEMPOS, "a", encoding="utf-8") as fh:
            fh.write(linea + "\n")
        if os.path.getsize(_TIEMPOS) > 2_000_000:     # se queda con lo último
            with open(_TIEMPOS, encoding="utf-8") as fh:
                resto = fh.readlines()[-5000:]
            with open(_TIEMPOS, "w", encoding="utf-8") as fh:
                fh.writelines(resto)
    except Exception:
        pass


def tiempos_lentos(horas: int = 24) -> list[dict]:
    """Pantallas más lentas de las últimas horas: veces, promedio, la peor y la mediana (solo pedidos de más de 0,3 s)."""
    desde = (datetime.now() - timedelta(hours=horas)).isoformat(timespec="seconds")
    por: dict = {}
    try:
        with open(_TIEMPOS, encoding="utf-8") as fh:
            for x in fh:
                try:
                    d = json.loads(x)
                except ValueError:
                    continue
                if d.get("f", "") >= desde:
                    por.setdefault((d.get("m"), d.get("p")), []).append(d.get("s", 0))
    except OSError:
        return []
    out = []
    for (m, p), ss in por.items():
        ss.sort()
        out.append({"pagina": p, "metodo": m, "veces": len(ss), "promedio": round(sum(ss) / len(ss), 2),
                    "mediana": ss[len(ss) // 2], "peor": ss[-1], "total": round(sum(ss), 1)})
    return sorted(out, key=lambda x: -x["total"])[:20]


@app.after_request
def cabeceras(r):
    _anotar_tiempo(r)
    _guardar_cache(r)
    r.headers["X-Frame-Options"] = "DENY"
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "same-origin"
    r.headers["Cache-Control"] = "no-store"
    return r


# ---------------------------------------------------------------- ingreso
@app.route("/ingresar", methods=["GET", "POST"])
def ingresar():
    if request.method == "POST":
        _controlar_csrf()
        u, msg = usuarios.verificar(request.form.get("usuario", ""), request.form.get("clave", ""))
        if u:
            session.clear()
            session.permanent = True
            session.update(usuario=u["usuario"], nombre=u["nombre"], rol=u["rol"])
            usuarios.registrar(u["usuario"], "ingreso", "", _ip())
            sig = request.args.get("siguiente", "")
            return redirect(sig if sig.startswith("/") and not sig.startswith("//") else url_for("inicio"))
        usuarios.registrar(request.form.get("usuario", "")[:30], "ingreso fallido", "", _ip())
        flash(msg, "error")
    return render_template("ingresar.html")


@app.route("/olvide-clave", methods=["GET", "POST"])
def olvide_clave():
    """1/12/2026: solo para administradores. Manda al mail del usuario un link que vale 30 minutos y una sola vez."""
    if request.method == "POST":
        _controlar_csrf()
        u = request.form.get("usuario", "")[:30]
        r = usuarios.pedir_reset(u)
        if r:
            mail, token = r
            link = "https://" + request.host + url_for("clave_nueva", token=token)   # la web siempre va por https (Caddy)
            try:
                pedidos.encolar_reset_clave(mail, link)
                usuarios.registrar(u.strip().lower(), "pidió link para cambiar la clave", "", _ip())
            except Exception:
                pass
        else:
            usuarios.registrar(u.strip().lower(), "pedido de clave rechazado", "", _ip())
        flash("Si el usuario es administrador y tiene mail cargado, en unos minutos le llega un link para poner una clave "
              "nueva (vale 30 minutos). Si no llega, pedile a otro administrador que te la cambie.", "ok")
        return redirect(url_for("ingresar"))
    return render_template("olvide_clave.html")


@app.route("/clave-nueva/<token>", methods=["GET", "POST"])
def clave_nueva(token):
    if not usuarios.usuario_de_reset(token):
        flash("El link venció o ya se usó. Pedí uno nuevo.", "error")
        return redirect(url_for("olvide_clave"))
    if request.method == "POST":
        _controlar_csrf()
        if request.form.get("nueva") != request.form.get("repetir"):
            flash("Las contraseñas no coinciden", "error")
        else:
            u, err = usuarios.usar_reset(token, request.form.get("nueva", ""))
            if err:
                flash(err, "error")
            else:
                usuarios.registrar(u, "cambió la clave con el link del mail", "", _ip())
                flash("Clave cambiada. Ya podés ingresar.", "ok")
                return redirect(url_for("ingresar"))
    return render_template("clave_nueva.html", minimo=usuarios.MIN_LARGO)


@app.route("/salir")
def salir():
    if "usuario" in session:
        usuarios.registrar(session["usuario"], "salida", "", _ip())
    session.clear()
    return redirect(url_for("ingresar"))


@app.route("/mi-clave", methods=["GET", "POST"])
@requiere_login
def mi_clave():
    if request.method == "POST":
        _controlar_csrf()
        u, _ = usuarios.verificar(session["usuario"], request.form.get("actual", ""))
        if not u:
            flash("La contraseña actual no es correcta", "error")
        elif request.form.get("nueva") != request.form.get("repetir"):
            flash("Las contraseñas nuevas no coinciden", "error")
        else:
            err = usuarios.cambiar_clave(session["usuario"], request.form.get("nueva", ""))
            if err:
                flash(err, "error")
            else:
                usuarios.registrar(session["usuario"], "cambio de contraseña", "", _ip())
                flash("Contraseña cambiada", "ok")
                return redirect(url_for("inicio"))
    return render_template("mi_clave.html")


# ---------------------------------------------------------------- pantallas
ORDEN = {"rojo": 0, "amarillo": 1, "verde": 2, "gris": 3}


@app.route("/")
@requiere_login
def inicio():
    """Tablero de clientes (rediseñado el 20/11/2026: filtros por tema y por encargado, búsqueda al tipear, orden por
    columna y un resumen corto de 'qué pasa' por cliente). Los filtros corren en el navegador; ?q= y ?f= siguen andando."""
    try:                                                # fichas: completar lo vacío con lo que bajaron los robots
        import threading
        threading.Thread(target=datos.completar_todos, daemon=True).start()
        threading.Thread(target=_mensajes_del_dia, daemon=True).start()
        from . import acred_ventas as _av            # 18/12/2026: acreditaciones vs facturación, en segundo plano
        threading.Thread(target=_av.calcular_todos, args=([c["cuit"] for c in datos.lista_clientes(_solo())],),
                         daemon=True).start()
        if session.get("rol") == "admin":           # 10/12/2026: el APOC del tablero se calcula en segundo plano
            threading.Thread(target=datos.calcular_apoc_todos, args=([c["cuit"] for c in datos.lista_clientes(None)],),
                             daemon=True).start()
    except Exception:
        pass
    q = request.args.get("q", "").strip()
    filtro = request.args.get("f", "")
    es_admin = _solo() is None
    enc = usuarios.encargados()
    nombres = {u[0]: (u[1] or u[0]) for u in usuarios.listar()}
    hoy = date.today()
    filas = []
    for c in datos.lista_clientes(_solo()):
        x = {**c, **datos.situacion(c["cuit"])}
        x["clave_mal"] = any(a.get("estado") == "Clave inválida" for a in (c.get("accesos") or []))
        try:
            x["dias"] = (hoy - date.fromisoformat(str(x.get("fecha") or "")[:10])).days
        except ValueError:
            x["dias"] = None
        x["encargado"] = enc.get(c["cuit"], "")
        x["encargado_nombre"] = nombres.get(x["encargado"], x["encargado"])
        x["tags"] = _que_pasa(x)
        try:
            x["apoc"] = datos.apoc_resumen(c["cuit"]) if session.get("rol") == "admin" else {"n": 0, "iva": 0.0}
            if x["apoc"]["n"]:
                x["tags"].insert(0, ("rojo", f"APOC: {x['apoc']['n']} comprobante(s), IVA " + _p(x["apoc"]["iva"])))
        except Exception:
            x["apoc"] = {"n": 0, "iva": 0.0}
        x["acred"] = None
        try:
            from . import acred_ventas as _av
            ar = _av.resumen_guardado(c["cuit"])
            if ar and ar["r12"]["semaforo"] in ("rojo", "amarillo"):
                x["acred"] = {"color": ar["r12"]["semaforo"], "exc": max(0.0, ar["r12"]["excedente_neto"])}
                ind = ar["r12"]["indice_neto"]
                x["tags"].insert(0, (ar["r12"]["semaforo"], "Acreditaciones vs facturación: índice 12 m "
                                     + (f"{ind:.2f}".replace(".", ",") if ind is not None else "sin ventas")
                                     + ", excedente " + _p(ar["r12"]["excedente_neto"])))
        except Exception:
            pass
        filas.append(x)
    filas.sort(key=lambda x: (ORDEN[x["semaforo"]], (x.get("razon_social") or x["cuit"]).upper()))
    cuenta = {k: sum(1 for f in filas if f["semaforo"] == k) for k in ORDEN}
    temas = [  # (id, título, cuántos clientes, total en pesos o None)
        ("deuda", "Deuda vencida", sum(1 for x in filas if x.get("deuda_vencida")), sum(x.get("deuda_vencida") or 0 for x in filas)),
        ("ddjj", "DDJJ sin presentar", sum(1 for x in filas if x.get("ddjj")), None),
        ("cuotas", "Cuotas impagas", sum(1 for x in filas if x.get("cuotas_impagas")), None),
        ("dfe", "Notificaciones sin abrir", sum(1 for x in filas if x.get("dfe_sin_abrir")), None),
        ("clave", "Clave inválida", sum(1 for x in filas if x["clave_mal"]), None),
        ("viejos", "Sin actualizar (+10 días)", sum(1 for x in filas if x["dias"] is not None and x["dias"] > 10), None),
    ]
    temas.append(("acred", "Acreditaciones vs facturación", sum(1 for x in filas if x["acred"]),   # 18/12/2026 (Gaby)
                  sum(x["acred"]["exc"] for x in filas if x["acred"]) or None))
    if session.get("rol") == "admin":                   # 10/12/2026 (Gaby): APOC de los últimos 12 meses, solo admin
        temas.append(("apoc", "APOC (12 meses)", sum(1 for x in filas if x["apoc"]["n"]),
                      sum(x["apoc"]["iva"] for x in filas) or None))
    encargados_lista = sorted({x["encargado"] for x in filas if x["encargado"]}, key=lambda u: nombres.get(u, u).upper())
    return render_template("inicio.html", filas=filas, q=q, f=filtro, cuenta=cuenta, temas=temas, total=len(filas),
                           solo_mios=not es_admin, es_admin=es_admin, nombres=nombres, encargados_lista=encargados_lista,
                           sin_encargado=sum(1 for x in filas if not x["encargado"]),
                           aviso_oficina=datos.aviso_oficina() if session.get("rol") == "admin" else None,
                           en_curso=datos.corrida_en_curso() if session.get("rol") == "admin" else None)


def _p(v: float) -> str:
    return "$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _que_pasa(r: dict) -> list[tuple]:
    """Etiquetas cortas de lo que NO está en las columnas del tablero (deuda, DDJJ, cuotas y notificaciones ya tienen la suya)."""
    t = []
    if r.get("agente_impago"):
        t.append(("rojo", "🚨 retenciones/percepciones no depositadas"))
    if r.get("ddjj_determinativas"):
        t.append(("rojo", f"🚨 {len(r['ddjj_determinativas'])} DDJJ determinativa(s) sin presentar"))
    if r.get("caducos"):
        t.append(("rojo", f"{r['caducos']} plan caduco" if r["caducos"] == 1 else f"{r['caducos']} planes caducos"))
    if r.get("revisar"):
        t.append(("rojo", "deuda histórica a revisar"))
    if r.get("fiscalizaciones"):
        t.append(("rojo", "fiscalización abierta"))
    if r.get("ccma_impagos"):
        t.append(("rojo", "autónomos/monotributo impago"))
    if r.get("arba_altas"):
        t.append(("rojo", "aviso de ARBA"))
    if r.get("agip_altas"):
        t.append(("rojo", "aviso de AGIP"))
    rt = r.get("ratio") or {}
    if rt and (rt.get("meses") or 0) >= 6 and rt.get("nivel") in ("Crítico", "Advertencia"):
        t.append(("rojo" if rt["nivel"] == "Crítico" else "ambar", f"D/C {rt['ratio']:.2f}".replace(".", ",")))
    if (r.get("agip_deuda") or 0) > 0:
        t.append(("ambar", "deuda AGIP"))
    if r.get("deuda_cm"):
        t.append(("ambar", "deuda Convenio"))
    if r.get("cuotas_15"):
        t.append(("ambar", "cuota vence en 15 días"))
    if r.get("errores"):
        t.append(("gris", "corrida con errores"))
    return t


SECCIONES = {"deuda": "Deuda ARCA (vencida)", "por_vencer": "Por vencer", "planes": "Planes de pago", "vencimientos": "Vencimientos",
             "ddjj": "DDJJ / faltas de presentación", "notificaciones": "Notificaciones", "iibb": "Ingresos Brutos",
             "relacion": "Relación débito crédito", "compras": "Compras y APOC", "informes": "Informes Excel",
             "notas": "Notas del equipo", "iva": "Débito / crédito y proyección de IVA",
             "resultado": "Resultado mensual", "fiscalizaciones": "Fiscalizaciones y verificaciones", "agip": "AGIP (Ciudad)",
             "ccma": "Autónomos y Monotributo (CCMA)", "historica": "Deuda histórica (Cuentas Tributarias)",
             "ventas_bancos": "Reporte de ventas para bancos"}

# 03/12/2026 (Gaby): "que todos los servicios puedan tener una corrida si se lo pido, sin la corrida general": cada
# pantalla del cliente tiene su botón, que corre SOLO el robot que la alimenta (por el carril rápido de pedidos)
SECCION_ROBOTS = {"deuda": ["situacion_fiscal"], "por_vencer": ["situacion_fiscal"], "planes": ["situacion_fiscal"],
                  "vencimientos": ["situacion_fiscal"], "ddjj": ["situacion_fiscal"], "historica": ["sct_historico"],
                  "notificaciones": ["dfe", "arba_dfe"], "iibb": ["sifere", "arba"], "relacion": ["libro_iva", "f931"],
                  "resultado": ["libro_iva", "f931"], "iva": ["libro_iva"], "ventas_bancos": ["libro_iva"],
                  "compras": ["observados", "mis_retenciones"], "fiscalizaciones": ["fiscalizaciones"], "agip": ["agip"],
                  "ccma": ["ccma"]}


def _ve_todos() -> bool:
    """Administrador o supervisor (27/11/2026): ve y atiende a todos los clientes."""
    return session.get("rol") in ("admin", "supervisor")


def _solo():
    """None = ve todos (administrador o supervisor). Si no, el conjunto de CUITs que lleva (encargado o equipo). 18/11/2026."""
    if _ve_todos():
        return None
    if "_asignados" not in g:
        g._asignados = usuarios.asignados(session.get("usuario", ""))
    return g._asignados


def _puede(cuit) -> bool:
    s = _solo()
    return s is None or cuit in s


def _ve_modulo(modulo: str) -> bool:
    """13/12/2026: el usuario tiene el área que abre este módulo para todos los clientes (o ve todo)."""
    if _ve_todos():
        return True
    if "_areas" not in g:
        g._areas = usuarios.areas_de(session.get("usuario", ""))
    return usuarios.MODULO_AREA.get(modulo) in g._areas


def _puede_modulo(modulo: str, cuit: str) -> bool:
    return _puede(cuit) or _ve_modulo(modulo)


def _solo_modulo(modulo: str):
    """Como _solo(), pero para un módulo: None si su área le deja ver todos los clientes."""
    return None if _ve_modulo(modulo) else _solo()


def _cliente_datos(cuit):
    """Datos del cliente sin controlar la cartera (lo controla el módulo que lo llama, p. ej. Sueldos por área)."""
    if not datos.CUIT_RE.match(cuit):
        abort(404)
    return next((c for c in datos.lista_clientes() if c["cuit"] == cuit), {"cuit": cuit, "razon_social": ""})


def _cliente_info(cuit):
    if not datos.CUIT_RE.match(cuit):
        abort(404)
    if not _puede(cuit):
        abort(403)
    return next((c for c in datos.lista_clientes() if c["cuit"] == cuit), {"cuit": cuit, "razon_social": ""})


@app.route("/cliente/<cuit>")
@requiere_login
def cliente(cuit):
    info = _cliente_info(cuit)
    try:
        datos.completar_desde_registral(cuit)       # Sistema Registral de ARCA: completa lo vacío (25/11/2026, Gabriel)
    except Exception:
        pass
    try:
        datos.completar_regimen(cuit)               # régimen de IIBB deducido (SIFERE / ARBA) si estaba vacío (25/11/2026)
    except Exception:
        pass
    s = datos.ficha(cuit)
    usuarios.registrar(session["usuario"], "consulta cliente", cuit, _ip())
    al_dia = datos.claves_al_dia(cuit)
    mal = any(v["estado"] in ("invalida", "rechazada") for v in al_dia.values())
    pend = [p for p in pedidos.pendientes() if p.get("cuit") == cuit]
    ult = [p for p in pedidos.estado() if p.get("cuit") == cuit][:3]
    # 04/12/2026 (Gaby): si se abrió la ficha desde otra pantalla (Proyección de IVA, Alertas...), el "←" vuelve ahí y no
    # al tablero; se recuerda mientras se navega por las pantallas de ese cliente
    v = str(request.args.get("volver") or "")
    if v.startswith("/") and not v.startswith("//") and not v.startswith(f"/cliente/{cuit}"):
        session["volver_ficha"] = {"cuit": cuit, "url": v[:300]}
    vf = session.get("volver_ficha") or {}
    volver_url = vf.get("url") if vf.get("cuit") == cuit else None
    volver_txt = ("Proyección de IVA" if str(volver_url or "").startswith("/proyeccion_iva") else
                  "Alertas del día" if str(volver_url or "").startswith("/alertas") else "Volver") if volver_url else ""
    try:                                            # 18/12/2026: recuadro «Acreditaciones vs ventas»
        from . import acred_ventas as _av
        av_res = _av.resumen(cuit)
    except Exception:
        av_res = None
    return render_template("cliente.html", av_res=av_res, volver_url=volver_url, volver_txt=volver_txt, c=info, s=s, n_notas=len(usuarios.notas(cuit)), claves_mal=mal, claves_al_dia=al_dia,
                           robots_pedir=pedidos.ROBOTS, rango_robots=[k for k in pedidos.ROBOTS if k in pedidos.RANGO_ROBOTS], pedidos_pend=pend, pedidos_ult=ult, pedir_listo=pedidos.listo(),
                           persona_fisica=cuit[:2] in ("20", "23", "24", "27"), periodos_vep_aut=_periodos_vep_autonomos(),
                           medios_vep_todos=MEDIOS_VEP_DEUDA,
                           vep_aut_pend=any(p.get("robot") == "vep_ccma" for p in pend),
                           dc=usuarios.datos_cliente(cuit), dia_corrida=analisis.dia_de_corrida(
                               cuit, monotributo=bool(s.get("categoria")) and not str(s.get("categoria")).startswith("Responsable")))


def _ultimo_mes_cerrado() -> str:
    h = date.today().replace(day=1) - timedelta(days=1)
    return f"{h.year}-{h.month:02d}"


def _rango_pedido() -> tuple[str, str]:
    """desde / hasta (AAAA-MM) de la URL, o ("", "") si no vinieron o no sirven."""
    d, h = request.args.get("desde", ""), request.args.get("hasta", "")
    return (d, h) if analisis.meses_rango(d, h, tope=10**4) else ("", "")


def _ventas_bancos(cuit):
    """Reporte de ventas para bancos desde el Libro IVA (Portal IVA), 20/11/2026; exentos / monotributistas: desde
    Mis Comprobantes emitidos (04/12/2026). 05/12/2026 (Gaby): cualquier rango de meses (p. ej. todo 2025, para
    papeles de trabajo de inspecciones), aunque todavía no esté bajado: los meses que faltan se ven y se piden con
    la corrida especial."""
    from . import reportes
    libro, fuente = analisis.libro_o_mis_comprobantes(cuit)
    pers = sorted(libro)
    fin = pers[-1] if pers else _ultimo_mes_cerrado()
    defecto = analisis.meses_rango(analisis._mas_meses(fin, -11), fin)
    desde, hasta = _rango_pedido()
    if not desde:
        if not pers:
            return None, libro
        desde, hasta = defecto[0], defecto[-1]
    meses = analisis.meses_rango(desde, hasta, tope=analisis.MAX_MESES_RANGO)
    desde = meses[0]                                   # más de 36 meses: quedan los últimos 36
    r = reportes.ventas_bancos(libro, desde, hasta)
    r["fuente"] = fuente
    return r, libro


@app.route("/cliente/<cuit>/percepciones/<formato>")
@requiere_login
def percepciones_bajar(cuit, formato):
    """Percepciones sin factura en el Libro IVA: Excel o versión para imprimir, para que el encargado busque los
    comprobantes (pedido de Gaby, 22/11/2026)."""
    info = _cliente_info(cuit)
    pc = datos._leer(os.path.join(datos.DATOS, cuit, "conciliacion", "percepciones.json"))
    if not pc or formato not in ("excel", "imprimir"):
        abort(404)
    from . import reportes
    nombre = info.get("razon_social") or datos.cuit_fmt(cuit)
    nombres = reportes.nombres_proveedores(cuit)
    usuarios.registrar(session["usuario"], f"percepciones sin factura ({formato})", cuit, _ip())
    if formato == "imprimir":
        fac, ncs = reportes.percepciones_filas(pc, nombres)
        return render_template("percepciones_imprimir.html", pc=pc, fac=fac, ncs=ncs, nombre=nombre, cuit=cuit, hoy=date.today())
    from io import BytesIO
    try:
        contenido = reportes.percepciones_excel(pc, nombre, cuit, nombres)
    except Exception as e:                            # 22/11/2026: que no quede un error 500 sin explicación
        app.logger.exception("Excel de percepciones %s", cuit)
        flash(f"No se pudo armar el Excel ({type(e).__name__}: {str(e)[:150]}). Avisar para revisarlo; "
              "mientras tanto se puede usar 'Imprimir / PDF'.", "error")
        return redirect(url_for("cliente_seccion", cuit=cuit, seccion="relacion"))
    return send_file(BytesIO(contenido), as_attachment=True,
                     download_name=f"percepciones_sin_factura_{cuit}_{date.today().isoformat()}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.route("/cliente/<cuit>/ventas_bancos/<formato>")
@requiere_login
def ventas_bancos_bajar(cuit, formato):
    info = _cliente_info(cuit)
    r, _ = _ventas_bancos(cuit)
    if not r or formato not in ("excel", "imprimir"):
        abort(404)
    nombre = info.get("razon_social") or datos.cuit_fmt(cuit)
    cond = (usuarios.datos_cliente(cuit) or {}).get("condicion_iva", "")
    usuarios.registrar(session["usuario"], f"reporte de ventas para bancos ({formato})", f"{cuit} {r['desde']} a {r['hasta']}", _ip())
    if formato == "imprimir":
        from . import reportes
        return render_template("ventas_bancos_imprimir.html", r=r, nombre=nombre, cuit=cuit, condicion=cond, hoy=date.today(),
                               meses_txt=reportes.MESES_TXT)
    from io import BytesIO
    from . import reportes
    return send_file(BytesIO(reportes.ventas_bancos_excel(r, nombre, cuit, cond)), as_attachment=True,
                     download_name=f"ventas_{cuit}_{r['desde']}_a_{r['hasta']}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.route("/cliente/<cuit>/relacion/excel")
@requiere_login
def relacion_excel(cuit):
    """06/12/2026 (Gaby): la relación débito crédito que se ve en pantalla, en Excel (mismo rango / balance)."""
    info = _cliente_info(cuit)
    desde, hasta = _rango_pedido()
    ej = request.args.get("ej", "")
    if desde:
        desde = analisis.meses_rango(desde, hasta, tope=analisis.MAX_MESES_RANGO)[0]
        a = analisis.analizar_resultado(analisis.resultado_mensual(cuit, desde=desde, hasta=hasta))
    elif ej.isdigit():
        a = analisis.analizar_resultado(analisis.resultado_mensual(cuit, int(ej)))
    else:
        a = analisis.analizar_resultado(analisis.resultado_mensual(cuit))
    if not a or not a.get("meses"):
        abort(404)
    p0, p1 = a["meses"][0]["periodo"], a["meses"][-1]["periodo"]
    from io import BytesIO
    from . import reportes
    nombre = info.get("razon_social") or datos.cuit_fmt(cuit)
    usuarios.registrar(session["usuario"], "relación débito crédito (excel)", f"{cuit} {p0} a {p1}", _ip())
    return send_file(BytesIO(reportes.relacion_excel(a, nombre, cuit, f"De {analisis.periodo_txt(p0)} a {analisis.periodo_txt(p1)}")),
                     as_attachment=True, download_name=f"relacion_dc_{cuit}_{p0}_a_{p1}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.route("/cliente/<cuit>/verificar_reclamo", methods=["GET", "POST"])
@requiere_login
def verificar_reclamo(cuit):
    """13/12/2026 (Gaby): cuando cae una inspección, pegar los comprobantes que reclama ARCA y ver en segundos si se
    computaron, si ya se sacaron con una rectificativa y cuándo."""
    info = _cliente_info(cuit)
    r, texto = None, ""
    if request.method == "POST":
        _controlar_csrf()
        if request.form.get("accion") == "bajar":
            pers = sorted(set(request.form.getlist("periodo")))[:24]
            if pers and pedidos.listo():
                meses = len({p for p in pers})
                ult = max(pers)
                a_, m_ = int(ult[:4]), int(ult[5:])
                desde = min(pers)
                n = (a_ - int(desde[:4])) * 12 + m_ - int(desde[5:]) + 1
                pedidos.encolar(cuit, "libro_iva", session["usuario"], periodo=ult, meses=min(max(n, meses), 60))
                flash(f"Pedido el Libro IVA de {desde} a {ult} con sus presentaciones anteriores: el robot lo baja en la próxima vuelta.", "ok")
            return redirect(url_for("verificar_reclamo", cuit=cuit))
        texto = request.form.get("texto", "")[:20000]
        r = datos.verificar_reclamo(cuit, texto)
        usuarios.registrar(session["usuario"], "verificar reclamo", f"{cuit} {len(r['filas'])} comprobante(s)", _ip())
    return render_template("verificar_reclamo.html", c=info, cuit=cuit, r=r, texto=texto)


@app.route("/cliente/<cuit>/<seccion>")
@requiere_login
def cliente_seccion(cuit, seccion):
    if seccion not in SECCIONES:
        abort(404)
    info = _cliente_info(cuit)
    s = datos.ficha(cuit)
    usuarios.registrar(session["usuario"], f"consulta {seccion}", cuit, _ip())
    org = request.args.get("org", "")
    graf = analisis.grafico_iva(s.get("iva") or [], s.get("proyeccion")) if seccion == "iva" else ""
    if seccion == "deuda":
        s = {**s, "dc": usuarios.datos_cliente(cuit)}
    if seccion in ("resultado", "relacion"):
        # Gaby 02/12/2026: elegir el balance (ejercicio según el mes de cierre de la ficha) o los últimos 12 meses seguidos
        ej = request.args.get("ej", "")
        r_desde, r_hasta = _rango_pedido()               # 05/12/2026: rango especial (inspecciones)
        if r_desde:
            r_desde = analisis.meses_rango(r_desde, r_hasta, tope=analisis.MAX_MESES_RANGO)[0]
            ej = "esp"
        s = {**s, "ejercicios": analisis.ejercicios_resultado(cuit), "ej": ej, "r_desde": r_desde, "r_hasta": r_hasta,
             "fuente_mc": datos._no_inscripto_iva(cuit, os.path.join(datos.DATOS, cuit))}
        if r_desde:
            s["resultado"] = analisis.analizar_resultado(analisis.resultado_mensual(cuit, desde=r_desde, hasta=r_hasta))
        elif ej.isdigit():
            s["resultado"] = analisis.analizar_resultado(analisis.resultado_mensual(cuit, int(ej)))
    if seccion == "compras":                       # 13/12/2026: el detalle de lo que dice el cuadro («Base APOC»)
        try:
            s = {**s, "apoc12": datos.apoc_12_meses(cuit)}
        except Exception:
            pass
    if seccion == "ventas_bancos":
        _vb, _vl = _ventas_bancos(cuit)
        s = {**s, "vb": _vb, "vb_periodos": sorted(_vl)}
    rob_sec = [r for r in SECCION_ROBOTS.get(seccion, []) if r in pedidos.ROBOTS]
    if "libro_iva" in rob_sec and datos._no_inscripto_iva(cuit, os.path.join(datos.DATOS, cuit)):
        rob_sec = ["mis_comprobantes" if r == "libro_iva" else r for r in rob_sec]   # exento / monotributo (04/12/2026)
    pend_sec = {p.get("robot") for p in pedidos.pendientes() if p.get("cuit") == cuit}
    # 08/12/2026 (Gaby: "no debería funcionar con F5"): también los que están corriendo; la página se actualiza sola
    pend_sec |= {p.get("robot") for p in pedidos.estado()[:40] if p.get("cuit") == cuit and p.get("estado") == "corriendo"}
    ult_sec = [p for p in pedidos.estado() if p.get("cuit") == cuit and p.get("robot") in rob_sec][:2]
    return render_template("seccion.html", c=info, s=s, sec=seccion, hoy_iso=date.today().isoformat(), titulo=SECCIONES[seccion], org=org,
                           rob_sec=rob_sec, pend_sec=pend_sec, ult_sec=ult_sec, robots_pedir=pedidos.ROBOTS,
                           pedir_listo=pedidos.listo(),
                           notas=usuarios.notas(cuit) if seccion == "notas" else [], grafico=graf,
                           informadas=usuarios.informadas() if seccion == "notificaciones" else {}, pct=analisis.pct,
                           medios_vep_todos=MEDIOS_VEP_DEUDA, vep_deuda_listo=VEP_DEUDA_LISTO,
                           periodo_txt=analisis.periodo_txt)


# ---------------------------------------------------------------- traído de Radar fiscal (17/11/2026)
VISTAS = {"dfe": "Domicilio fiscal electrónico", "deudas": "Deudas vencidas", "por_vencer": "Por vencer", "planes": "Planes de pago",
          "faltas": "Falta de presentación", "iva": "Débito / crédito", "iva_mes": "IVA del mes en curso",
          "proyeccion": "Proyección de IVA (tendencia)",
          "resultado": "Relación débito crédito", "fiscalizaciones": "Fiscalizaciones y verificaciones"}


@app.route("/cartera/<vista>")
@requiere_login
def cartera(vista):
    if vista not in VISTAS:
        abort(404)
    todos = datos.cartera(_solo())
    usuarios.registrar(session["usuario"], f"cartera {vista}", "", _ip())
    filas, extra = [], {}
    minima = analisis.REGLAS["deuda_minima"]
    if vista == "dfe":
        inf = usuarios.informadas()
        ver = request.args.get("ver", "pendientes")
        org = request.args.get("org", "")
        mios = request.args.get("mios") == "1"
        enc = {cu: (usuarios.datos_cliente(cu) or {}).get("encargado", "") for cu in {c["cuit"] for c in todos}} if mios else {}
        todas = []
        for c in todos:
            for n in c["f"]["notificaciones"]:
                todas.append({**n, "cuit": c["cuit"], "nombre": c["nombre"], "informada": inf.get(n["id"])})
        extra["kpi"] = {"oficio": sum(1 for n in todas if n.get("notificada_sin_leer") and not n["informada"]),
                        "altas": sum(1 for n in todas if n["prioridad"] == 2 and not n["informada"]),
                        "pend": sum(1 for n in todas if not n["informada"] and n["importancia"] != "Baja"),
                        "total": len(todas)}
        for n in todas:
            if ver == "pendientes" and (n["informada"] or n["importancia"] == "Baja"):
                continue
            if org and n["origen"] != org:
                continue
            if mios and enc.get(n["cuit"]) not in (session["usuario"], ""):
                continue
            filas.append(n)
        filas.sort(key=lambda n: (n["prioridad"], bool(n["informada"]), n["nombre"]))
        extra.update(ver=ver, org=org, mios=mios)
    elif vista == "deudas":
        for c in todos:
            f = c["f"]
            arca_ = f["deuda_vencida"] or 0.0
            total = arca_ + (f["deuda_cm"] or 0.0) + (f["agip_deuda"] or 0.0)
            if total >= minima:
                filas.append({**c, "arca": arca_, "cm": f["deuda_cm"] or 0.0, "agip": f["agip_deuda"] or 0.0, "total": total})
        filas.sort(key=lambda x: -x["total"])
        extra["total"] = sum(x["total"] for x in filas)
    elif vista == "por_vencer":
        for c in todos:
            for d in c["f"].get("deudas_por_vencer") or []:
                filas.append({**c, "d": d})
        filas.sort(key=lambda x: (str(x["d"].get("vencimiento") or "9999"), x["nombre"]))
        extra["total"] = sum(x["d"].get("total") or 0 for x in filas)
    elif vista == "planes":
        for c in todos:
            for p in ((c["f"]["mf"] or {}).get("vigentes") or []):
                filas.append({**c, "p": p})
            for a in ((c["f"]["mf"] or {}).get("alertas") or []):
                if a.get("tipo") == "Plan caduco":
                    filas.append({**c, "caduco": a.get("texto", "")})
        filas.sort(key=lambda x: (not x.get("caduco"), -((x.get("p") or {}).get("vencidas_impagas") or 0), x["nombre"]))
    elif vista == "faltas":
        # reporte de falta de presentación de todos los clientes (20/11/2026): filtros por impuesto y encargado + Excel
        imp_f, enc_f = request.args.get("impuesto", ""), request.args.get("encargado", "")
        encs = {c["cuit"]: (usuarios.datos_cliente(c["cuit"]) or {}).get("encargado") or "" for c in todos}
        impuestos = set()
        for c in todos:
            for d in ((c["f"]["sct"] or {}).get("ddjj_pendientes") or []):
                impuestos.add(d.get("impuesto") or "")
                if imp_f and d.get("impuesto") != imp_f:
                    continue
                if enc_f and encs.get(c["cuit"]) != (enc_f if enc_f != "-" else ""):
                    continue
                filas.append({**c, "d": d, "encargado": encs.get(c["cuit"]), "fecha": c["f"].get("fecha")})
        filas.sort(key=lambda x: (x["nombre"], str(x["d"].get("vencimiento") or "")))
        extra.update(impuestos=sorted(i for i in impuestos if i), imp_f=imp_f, enc_f=enc_f,
                     encargados=[(u[0], u[1]) for u in usuarios.listar() if u[3]], n_clientes=len({f["cuit"] for f in filas}))
        if request.args.get("excel"):
            from io import BytesIO
            from . import reportes
            filtro = " · ".join(x for x in [f"impuesto {imp_f}" if imp_f else "",
                                            f"encargado {enc_f if enc_f != '-' else '(sin encargado)'}" if enc_f else "",
                                            "solo mis clientes" if _solo() is not None else "todos los clientes"] if x)
            usuarios.registrar(session["usuario"], "reporte de faltas de presentación (Excel)", filtro, _ip())
            return send_file(BytesIO(reportes.faltas_excel(filas, filtro)), as_attachment=True,
                             download_name=f"faltas_de_presentacion_{date.today().isoformat()}.xlsx",
                             mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    elif vista in ("iva", "proyeccion"):
        for c in todos:
            iva = c["f"].get("iva") or []
            if not iva:
                continue
            filas.append({**c, "ratio": c["f"].get("ratio"), "proy": c["f"].get("proyeccion"), "ultimo": iva[-1]})
        if vista == "iva":
            o = {"Crítico": 0, "Advertencia": 1, "Adecuado": 2}
            filas.sort(key=lambda x: (o.get((x["ratio"] or {}).get("nivel"), 3), (x["ratio"] or {}).get("ratio", 9)))
        else:
            filas = [x for x in filas if x["proy"]]
            filas.sort(key=lambda x: -x["proy"]["saldo"])
            elegido = next((x for x in filas if x["cuit"] == request.args.get("c")), filas[0] if filas else None)
            extra["elegido"] = elegido
            extra["grafico"] = analisis.grafico_iva(elegido["f"]["iva"], elegido["proy"]) if elegido else ""
    elif vista == "iva_mes":
        # 25/11/2026 (especificación de Gaby, parte 2): todos los clientes, ordenados por lo estimado a pagar del mes
        enc = request.args.get("enc", "")
        nombres = {u[0]: (u[1] or u[0]) for u in usuarios.listar()}
        quienes = set()
        for c in todos:
            ec = [m for m in c["f"].get("iva_en_curso") or [] if m.get("en_curso")]
            if not ec:
                continue
            d_ = usuarios.datos_cliente(c["cuit"]) or {}
            lleva = ({d_.get("encargado") or ""} | {x.strip() for x in str(d_.get("equipo") or "").split(",")}) - {""}
            quienes |= lleva
            if enc and (enc not in lleva if enc != "-" else lleva):
                continue
            filas.append({**c, "m": ec[0], "encargado": nombres.get(d_.get("encargado") or "", d_.get("encargado") or "")})
        filas.sort(key=lambda x: -x["m"]["estimado"])
        extra.update(enc=enc, quienes=sorted(quienes, key=lambda u: nombres.get(u, u).upper()), nombres=nombres,
                     total=round(sum(x["m"]["estimado"] for x in filas if x["m"]["estimado"] > 0), 2))
    elif vista == "resultado":
        for c in todos:
            r = c["f"].get("resultado")
            if r:
                filas.append({**c, "r": r})
        filas.sort(key=lambda x: x["r"]["total"]["resultado"])
    elif vista == "fiscalizaciones":
        for c in todos:
            f = c["f"]
            fi, ag = f.get("fisc") or {}, f.get("agip") or {}
            for k, titulo in (("en_curso", "ARCA · Orden de intervención"), ("fiscalizacion_electronica", "ARCA · Fiscalización electrónica"),
                              ("siace", "ARCA · Control electrónico (SIACE)")):
                for d in fi.get(k) or []:
                    filas.append({**c, "tipo": titulo, "d": d, "fecha": fi.get("fecha")})
            for d in ag.get("fiscalizacion") or []:
                filas.append({**c, "tipo": "AGIP · Fiscalización electrónica", "d": {"Detalle": " · ".join(d)}, "fecha": ag.get("fecha")})
        extra["sin_datos"] = sum(1 for c in todos if not c["f"].get("fisc") and not c["f"].get("agip"))
    return render_template("cartera.html", vista=vista, titulo=VISTAS[vista], filas=filas, x=extra, n=len(todos),
                           pct=analisis.pct, periodo_txt=analisis.periodo_txt, reglas=analisis.REGLAS)


def _motivo_publico(m: str) -> str:
    """Motivo sin nombres ni CUIT (para el estado público): tipo de error + frase conocida."""
    for rx, txt in ((r"todav[ií]a no intent", "el robot todavía no intentó"), (r"no estaba presentada", "DDJJ no presentada todavía"),
                    (r"sin clave", "sin clave de ARCA cargada"), (r"Clave inv", "clave de ARCA inválida"),
                    (r"Requiere intervenci", "clave de ARCA: requiere intervención"),
                    (r"Portal IVA no aparece", "Portal IVA no aparece en Mis servicios (delegación o página)"),
                    (r"no apareci[oó] la lista|no se lleg[oó] a la lista", "no apareció la lista de DDJJ presentadas"),
                    (r"no apareci[oó] la declaraci", "tocó el botón y no apareció la DDJJ"),
                    (r"no se reconocieron", "se abrió la DDJJ pero no se reconocieron los renglones"),
                    (r"no tiene bot[oó]n", "fila sin botón 'Descargar formulario' ni 'Ver'"),
                    (r"lista .* vac[ií]a|sin DDJJ", "lista de DDJJ presentadas vacía"),
                    (r"SinRepresentado|no (est[aá]|figura) entre", "la clave no representa a la empresa"),
                    (r"CuitEquivocado|es de .* y no de", "la pantalla es de otro CUIT"),
                    (r"ClaveInvalida", "clave de ARCA inválida"), (r"Timeout", "Timeout de ARCA"),
                    (r"SesionPerdida", "se perdió la sesión de ARCA")):
        if re.search(rx, m, re.I):
            return txt
    t = re.match(r"[^:]*?(\b[A-Z][A-Za-z]+(Error|Exception|Robot|Perdida|Invalida))", m)
    return f"otro error ({t[1]})" if t else "otro motivo"


def _resumen_iva_ddjj(per: str | None = None) -> dict:
    """Cuántos inscriptos tienen leída la DDJJ que arma el saldo anterior de la Proyección de IVA (solo cantidades)."""
    import glob as _g
    per = per or _meses_proy_iva()[1]
    a, m_ = int(per[:4]), int(per[5:7])
    ant = f"{a - (m_ == 1)}-{(m_ - 2) % 12 + 1:02d}"
    ri = con = 0
    faltan: dict = {}
    for c in datos.lista_clientes(None):
        if ((usuarios.datos_cliente(c["cuit"]) or {}).get("condicion_iva") or "") != "Responsable inscripto":
            continue
        ri += 1
        if os.path.exists(os.path.join(datos.DATOS, c["cuit"], "iva_ddjj", f"{ant}.json")):
            con += 1
            continue
        # 03/12/2026: por qué falta cada una (solo se publican cantidades por motivo)
        arca = next((a for a in c.get("accesos") or [] if a.get("organismo") == "ARCA"), {})
        if not arca:
            m = "sin clave de ARCA cargada"
        elif arca.get("estado") in ("Clave inválida", "Requiere intervención"):
            m = f"clave de ARCA: {arca.get('estado')} (no entra a ninguna corrida)"
        else:
            m = "robot: " + analisis.motivo_iva_ddjj(c["cuit"])
        m = _motivo_publico(m)
        faltan[m] = faltan.get(m, 0) + 1
    try:
        with open(os.path.join(datos.DATOS, "_iva_ddjj_lectura.json"), encoding="utf-8") as f:
            lec = json.load(f)
    except (OSError, ValueError):
        lec = {}
    # 03/12/2026: qué pantalla vio el robot cuando falló (títulos y botones que se repiten en 3 o más clientes: así no
    # sale ningún nombre ni CUIT), para corregir sin tener que entrar a mirar
    vistos: dict = {}
    nfall = 0
    for ruta in glob.glob(os.path.join(datos.DATOS, "*", "iva_ddjj", "_estado.json")):
        try:
            with open(ruta, encoding="utf-8") as f:
                e = json.load(f)
        except (OSError, ValueError):
            continue
        if e.get("estado") != "error" or not isinstance(e.get("ui"), dict):
            continue
        nfall += 1
        u = e["ui"]
        cosas = {"pantalla " + str(u.get("hash") or "")} | {"título: " + re.sub(r"\d", "#", t) for t in u.get("titulos") or []} \
            | {"botón: " + re.sub(r"\d", "#", t) for t in u.get("botones") or []}
        for k in cosas:
            vistos[k] = vistos.get(k, 0) + 1
    diag = {k: v for k, v in sorted(vistos.items(), key=lambda x: -x[1]) if v >= 3}
    cur = datos.corrida_en_curso() or {}
    return {"proyeccion": per, "ddjj": ant, "inscriptos": ri, "con_ddjj_leida": con, "sin_ddjj_leida": ri - con,
            "por_que_faltan": dict(sorted(faltan.items(), key=lambda x: -x[1])),
            "pantalla_al_fallar": {"clientes_con_error": nfall, "se_repite": dict(list(diag.items())[:40])},
            "corrida_en_curso": {k: cur.get(k) for k in ("nombre", "inicio", "i", "total")} if cur else None,
            "ultima_lectura": {k: lec.get(k) for k in ("inicio", "fin", "pendientes_antes", "leidas", "sin_leer")},
            "motivos": lec.get("motivos") or {}}


@app.route("/estado/iva_ddjj")
def estado_iva_ddjj_publico():
    """03/12/2026: solo cantidades (sin nombres ni CUIT), para controlar de afuera que se leyeron las DDJJ de IVA."""
    from flask import jsonify
    r = _resumen_iva_ddjj()
    mot: dict = {}
    for k, v in r["motivos"].items():
        mot[_motivo_publico(k)] = mot.get(_motivo_publico(k), 0) + v
    r["motivos"] = mot
    return jsonify(r)


def _backup_token() -> str:
    try:
        with open(os.path.join(usuarios.BASE, "backup_token"), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


@app.route("/backup/datos-semanal")
def backup_datos_semanal():
    """10/12/2026 (Gaby): la máquina de la oficina se trae la copia semanal de los datos (SIN claves) con el código
    que se ve en Más -> Sistema. Sin el código correcto: 404."""
    import hmac
    tok = _backup_token()
    dado = request.headers.get("X-Backup-Token", "") or request.args.get("codigo", "")
    if not tok or not hmac.compare_digest(tok, dado):
        abort(404)
    arch = sorted(glob.glob("/var/backups/monitoreo-oficina/monitoreo_datos_*.tar.gz"))
    if not arch:
        abort(404)
    usuarios.registrar("oficina", "bajó la copia semanal de datos", os.path.basename(arch[-1]), _ip())
    return send_file(arch[-1], as_attachment=True, download_name=os.path.basename(arch[-1]))


@app.route("/version")
def version_publica():
    """29/11/2026 (Gaby): versión instalada (solo número y fechas, sin datos de nadie) para que la máquina de la
    oficina se compare con la nube."""
    try:
        with open(os.path.join(datos.PUBLICO, "version.json"), encoding="utf-8") as f:
            v = json.load(f)
    except (OSError, ValueError):
        v = {}
    from flask import jsonify
    return jsonify({k: v.get(k, "") for k in ("commit", "fecha", "fecha_version")})


NUBE_VERSION = os.environ.get("ROBOTS_NUBE_VERSION", "https://216-238-98-114.sslip.io/version")


def _version_nube(local: dict) -> dict | None:
    """En la máquina de la oficina (version.json con "oficina"): consulta la versión de la nube y compara."""
    if not local.get("oficina"):
        return None
    try:
        import urllib.request
        with urllib.request.urlopen(NUBE_VERSION, timeout=5) as r:
            n = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        return {"error": f"no se pudo consultar la nube ({type(e).__name__})"}
    n["al_dia"] = bool(n.get("commit")) and n.get("commit") == local.get("commit")
    return n


@app.route("/sistema/destrabar", methods=["POST"])
@requiere_admin
def sistema_destrabar():
    """06/12/2026 (Gaby): si quedan robots colgados (no se instala nada, la web lenta), cortarlos desde acá sin
    entrar a la consola del servidor. Lo hace el robot (mismo usuario) en menos de un minuto."""
    _controlar_csrf()
    try:
        pedidos.encolar("00000000000", "destrabar", session["usuario"])
        usuarios.registrar(session["usuario"], "pidió destrabar el servidor (cortar robots colgados)", "", _ip())
        flash("Pedido: en menos de un minuto se cortan los robots colgados. Si había una corrida en curso, también se "
              "corta (se puede volver a pedir). El resultado queda en Robots.", "ok")
    except pedidos.ErrorPedido as e:
        flash(str(e), "error")
    return redirect(url_for("sistema"))


def _estado_backup() -> dict:
    """Copias semanales de los datos (en la nube y la que se trae la oficina) y el código para la oficina."""
    arch = sorted(glob.glob("/var/backups/monitoreo-oficina/monitoreo_datos_*.tar.gz"))
    ult = ""
    if arch:
        try:
            ult = f"{os.path.basename(arch[-1])[16:26]} ({os.path.getsize(arch[-1]) // 1048576} MB)"
        except OSError:
            pass
    return {"codigo": _backup_token(), "ultima": ult}


@app.route("/sistema")
@requiere_admin
def sistema():
    def leer(n, defecto):
        try:
            with open(os.path.join(datos.PUBLICO, n), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return defecto
    v_local = leer("version.json", {})
    return render_template("sistema.html", version=v_local, nube=_version_nube(v_local), cambios=leer("actualizaciones.json", []),
                           pedidos_listo=pedidos.listo(), claves_listo=claves.listo(),
                           paquete=datos.paquete_oficina(), oficina=datos.oficina_instalada(),
                           pend_inst=datos.pendientes_instalar(), backup=_estado_backup(),
                           inst_paso=leer("actualizacion_paso.json", None), inst_log=_log_actualizacion(),
                           errores_web=_errores_web(), diagnostico=_diagnostico(), caidas=_caidas(),
                           lentas=tiempos_lentos() if _ve_todos() else [],
                           chequeo=_chequeo_servidor() if _ve_todos() else [])


def _chequeo_servidor() -> list:
    """14/12/2026: qué partes de la vigilancia quedaron instaladas (se ve sin consola). La web puede leer /etc."""
    def est(ruta):
        try:
            st = os.stat(ruta)
        except FileNotFoundError:
            return "no está"
        except OSError as e:
            return f"no se puede ver ({e.strerror})"
        try:
            with open(ruta, "rb"):
                pass
            leer = "se lee"
        except OSError as e:
            leer = f"no se lee ({e.strerror})"
        import datetime as _d
        return f"está · {leer} · {_d.datetime.fromtimestamp(st.st_mtime):%d/%m %H:%M} · permisos {oct(st.st_mode)[-3:]}"
    def repo():
        try:
            with open("/opt/monitoreo/repo/.git/HEAD") as f:
                head = f.read().strip()
            if head.startswith("ref:"):
                with open(os.path.join("/opt/monitoreo/repo/.git", head[5:].strip())) as f:
                    head = f.read().strip()
            with open("/opt/monitoreo/instalado") as f:
                inst = f.read().strip()
            with open("/opt/monitoreo/repo/nube/actualizar_desde_github.sh", encoding="utf-8", errors="replace") as f:
                nuevo = "vigilar_web" in f.read()
            return (f"repo en {head[:7]} · instalada {inst[:7]} · " + ("coinciden" if head == inst else "NO COINCIDEN: el instalador "
                    "corre una copia vieja de sí mismo") + (" · el script del instalador es el nuevo" if nuevo else " · el script del instalador es VIEJO"))
        except OSError as e:
            return f"no se puede ver ({e.strerror})"
    return [("Instalador: versión de su propio script", repo())] + [(n, est(r)) for n, r in (
        ("Vigilancia cada minuto (cron)", "/etc/cron.d/monitoreo-vigilar"),
        ("Script de vigilancia", "/usr/local/sbin/monitoreo_vigilar_web.sh"),
        ("Web se levanta sola (robots-web)", "/etc/systemd/system/robots-web.service.d/monitoreo.conf"),
        ("Caddy se levanta solo", "/etc/systemd/system/caddy.service.d/monitoreo.conf"),
        ("Diagnóstico del servidor", os.path.join(datos.PUBLICO, "diagnostico.txt")),
        ("Registro del instalador", os.path.join(datos.PUBLICO, "actualizacion_log.txt")),
        ("Paso del instalador", os.path.join(datos.PUBLICO, "actualizacion_paso.json")))]


def _diagnostico() -> str:
    """14/12/2026 (cortes de acceso): memoria, reinicios, falta de memoria y arranques de la web y de Caddy. Lo escribe
    cada 30 minutos nube/diagnostico_servidor.sh como root, porque la consola del servidor la tiene solo Tommy."""
    if not _ve_todos():
        return ""
    try:
        with open(os.path.join(datos.PUBLICO, "diagnostico.txt"), encoding="utf-8", errors="replace") as f:
            return f.read()[-12000:]
    except OSError:
        return ""


def _caidas(n: int = 40) -> list:
    """14/12/2026: cada vez que la vigilancia (nube/vigilar_web.sh, cada minuto) encontró la web o Caddy sin responder y
    los levantó, con la memoria libre, la carga y la corrida que había en ese momento."""
    if not _ve_todos():
        return []
    try:
        with open(os.path.join(datos.PUBLICO, "caidas.jsonl"), encoding="utf-8") as f:
            filas = f.readlines()[-n:]
    except OSError:
        return []
    out = []
    for x in reversed(filas):
        try:
            out.append(json.loads(x))
        except ValueError:
            continue
    return out


def _errores_web(n: int = 25) -> list:
    """14/12/2026: últimos errores de la web (dónde falló, sin datos del cliente), para pasárselos a Claude."""
    if not _ve_todos():
        return []
    try:
        with open(os.path.join(usuarios.BASE, "errores_web.jsonl"), encoding="utf-8") as f:
            filas = f.readlines()[-n:]
    except OSError:
        return []
    out = []
    for x in reversed(filas):
        try:
            out.append(json.loads(x))
        except ValueError:
            continue
    return out


def _log_actualizacion() -> str:
    """13/12/2026: final del registro del instalador (lo publica actualizar_desde_github.sh), para ver sin consola por
    qué no se instala una versión. Solo los administradores (la ruta ya lo exige para lo demás de esta pantalla)."""
    if not _ve_todos():
        return ""
    try:
        with open(os.path.join(datos.PUBLICO, "actualizacion_log.txt"), encoding="utf-8", errors="replace") as f:
            return f.read()[-6000:]
    except OSError:
        return ""


@app.route("/sistema/oficina/<archivo>")
@requiere_admin
def paquete_oficina(archivo):
    """Paquete para la máquina "robots" de la oficina (Gaby 28/11/2026). Solo administradores."""
    p = datos.paquete_oficina()
    if not p or archivo not in (p["archivo"], "actualizar_oficina.sh"):
        abort(404)
    usuarios.registrar(session["usuario"], "bajó el paquete de la oficina", archivo, _ip())
    return send_file(os.path.join(datos.PUBLICO, "paquete_oficina", archivo), as_attachment=True, download_name=archivo)


@app.route("/sistema/oficina_instalada", methods=["POST"])
@requiere_admin
def oficina_instalada():
    _controlar_csrf()
    p = datos.paquete_oficina()
    if p:
        datos.marcar_oficina(p["version"], session["usuario"])
        usuarios.registrar(session["usuario"], "instaló el paquete en la oficina", p["version"], _ip())
        flash(f"Anotado: la oficina tiene la versión {p['version']}.", "ok")
    return redirect(request.form.get("volver") if (request.form.get("volver") or "").startswith("/") else url_for("sistema"))


@app.route("/dfe/informada", methods=["POST"])
@requiere_login
def dfe_informada():
    _controlar_csrf()
    id_, cuit = request.form.get("id", ""), request.form.get("cuit", "")
    if not id_.isalnum() or not datos.CUIT_RE.match(cuit):
        abort(400)
    _cliente_info(cuit)
    marcar = request.form.get("marcar") == "1"
    usuarios.marcar_informada(id_, cuit, session["usuario"], session.get("nombre", ""), marcar)
    usuarios.registrar(session["usuario"], "DFE informada" if marcar else "DFE desmarcada", cuit, _ip())
    destino = request.form.get("volver", "")
    return redirect(destino if destino.startswith("/") and not destino.startswith("//") else url_for("cartera", vista="dfe"))


@app.route("/revision/visto", methods=["POST"])
@requiere_login
def revision_visto():
    """Deuda histórica (Convenio / Cuentas Tributarias): el encargado la marca "visto, me ocupo"."""
    _controlar_csrf()
    clave, cuit = request.form.get("clave", ""), request.form.get("cuit", "")
    if not datos.CUIT_RE.match(cuit) or not re.fullmatch(r"(cm|sct|sld|agip|arba|perc|mono):\d{11}:[\w.:-]{1,60}", clave) or f":{cuit}:" not in clave:
        abort(400)
    _cliente_info(cuit)
    enc = (usuarios.datos_cliente(cuit) or {}).get("encargado")
    if not _ve_todos() and enc and enc != session["usuario"]:
        flash("Ese cliente tiene otro encargado", "error")
    else:
        marcar = request.form.get("marcar") == "1"
        usuarios.marcar_visto(clave, cuit, session["usuario"], session.get("nombre", ""), request.form.get("nota", ""), marcar)
        usuarios.registrar(session["usuario"], "Deuda histórica vista" if marcar else "Deuda histórica desmarcada", clave, _ip())
        flash("Marcada como vista" if marcar else "Vuelve a quedar para revisar", "ok")
    destino = request.form.get("volver", "")
    return redirect(destino if destino.startswith("/") and not destino.startswith("//") else url_for("cliente", cuit=cuit))


@app.route("/dfe/mail", methods=["POST"])
@requiere_login
def dfe_mail():
    """Tablero DFE: 'Reenviar al cliente' / 'Alertar al admin' (el mail lo manda el robot desde la casilla del estudio)."""
    _controlar_csrf()
    id_, cuit, a = request.form.get("id", ""), request.form.get("cuit", ""), request.form.get("a", "")
    if not id_.isalnum() or not datos.CUIT_RE.match(cuit) or a not in ("cliente", "admin"):
        abort(400)
    _cliente_info(cuit)
    n = next((x for x in datos.ficha(cuit)["notificaciones"] if x["id"] == id_), None)
    enc = (usuarios.datos_cliente(cuit) or {}).get("encargado")
    if a == "cliente" and not _ve_todos() and enc and enc != session["usuario"]:
        flash("Solo el encargado del cliente aprueba el envío al cliente", "error")   # acuerdo Gaby/Tomás 19/11/2026
    elif not n:
        flash("La comunicación ya no figura", "error")
    else:
        try:
            pedidos.encolar_mail_dfe(cuit, a, {k: str(n.get(k) or "")[:300] for k in
                                               ("origen", "organismo", "fecha", "asunto", "estado", "motivo")},
                                     session["usuario"], session.get("nombre", ""))
            usuarios.registrar(session["usuario"], f"DFE: {'reenvío al cliente' if a == 'cliente' else 'alerta al admin'}", cuit, _ip())
            flash("Mail pedido: sale en un minuto (o queda en cola hasta que se configure la casilla del estudio)", "ok")
        except pedidos.ErrorPedido as e:
            flash(str(e), "error")
    destino = request.form.get("volver", "")
    return redirect(destino if destino.startswith("/") and not destino.startswith("//") else url_for("cartera", vista="dfe"))


@app.route("/cliente/<cuit>/rango_especial", methods=["POST"])
@requiere_login
def pedir_rango_especial(cuit):
    """Gaby 05/12/2026: «corrida especial» de un tramo elegido (p. ej. todo 2025) para Ventas para bancos o la
    Relación débito crédito: baja SOLO ese rango (Libro IVA del Portal IVA si es responsable inscripto; Mis
    Comprobantes si es exento / monotributista; F.931 para la relación), no la corrida completa."""
    _controlar_csrf()
    _cliente_info(cuit)
    sec = request.form.get("seccion", "")
    if sec not in ("ventas_bancos", "relacion", "resultado"):
        abort(400)
    desde, hasta = request.form.get("desde", ""), request.form.get("hasta", "")
    volver = url_for("cliente_seccion", cuit=cuit, seccion=sec, desde=desde, hasta=hasta)
    tope = _ultimo_mes_cerrado()
    meses = analisis.meses_rango(desde, min(hasta, tope) if hasta else "", tope=10**4)
    if not meses:
        flash("Elegí un rango válido (desde ≤ hasta; el último mes cerrado es "
              f"{analisis.periodo_txt(tope)}).", "error")
        return redirect(volver)
    if len(meses) > analisis.MAX_MESES_RANGO:
        flash(f"El rango especial puede tener hasta {analisis.MAX_MESES_RANGO} meses (elegiste {len(meses)}).", "error")
        return redirect(volver)
    no_ri = datos._no_inscripto_iva(cuit, os.path.join(datos.DATOS, cuit))
    robots = ["mis_comprobantes" if no_ri else "libro_iva"] + (["f931"] if sec != "ventas_bancos" else [])
    ok, mal = [], []
    for rb in robots:
        try:
            pedidos.encolar(cuit, rb, session["usuario"], periodo=meses[-1], meses=len(meses))
            ok.append(pedidos.ROBOTS[rb].split(" (")[0])
        except pedidos.ErrorPedido as e:
            mal.append(f"{pedidos.ROBOTS[rb].split(' (')[0]}: {e}")
    rango_txt = f"{analisis.periodo_txt(meses[0])} a {analisis.periodo_txt(meses[-1])}"
    if ok:
        usuarios.registrar(session["usuario"], f"pidió corrida especial {'+'.join(robots)} {meses[0]} a {meses[-1]}", cuit, _ip())
        flash(f"Corrida especial pedida ({rango_txt}, {len(meses)} meses): {', '.join(ok)}. Arranca en un minuto "
              "(si hay una corrida larga, por el carril rápido); tarda unos minutos según la cantidad de meses. "
              "Después recargá la página.", "ok")
    for m in mal:
        flash(m, "error")
    return redirect(volver)


@app.route("/cliente/<cuit>/pedir", methods=["POST"])
@requiere_login
def pedir_corrida(cuit):
    _controlar_csrf()
    _cliente_info(cuit)
    robot = request.form.get("robot", "")
    vuelta = request.form.get("volver", "")
    fc = ""
    if robot == "sircreb36":                   # 18/12/2026 (Gaby): especial de inspecciones, 3 años de acreditaciones
        robot = "rango"
        tope = _ultimo_mes_cerrado()
        form = {"robot_rango": "sircreb", "desde": analisis._mas_meses(tope, -35), "hasta": tope}
    else:
        form = request.form
    if robot == "rango":                       # 18/12/2026 (Gaby): por rango, primera opción del desplegable de la ficha
        rb = form.get("robot_rango", "")
        tope = _ultimo_mes_cerrado()
        hasta = form.get("hasta", "")
        meses = analisis.meses_rango(form.get("desde", ""), min(hasta, tope) if hasta else "", tope=10**4)
        if rb not in pedidos.RANGO_ROBOTS or not meses or len(meses) > pedidos.MAX_MESES_RANGO:
            flash(f"Elegí qué bajar y un rango válido: desde ≤ hasta, hasta {pedidos.MAX_MESES_RANGO} meses "
                  f"(el último mes cerrado es {analisis.periodo_txt(tope)}).", "error")
        else:
            try:
                pedidos.encolar(cuit, rb, session["usuario"], periodo=meses[-1], meses=len(meses))
                usuarios.registrar(session["usuario"], f"pidió {rb} de {meses[0]} a {meses[-1]}", cuit, _ip())
                flash(f"Pedido: {pedidos.ROBOTS[rb]} de {analisis.periodo_txt(meses[0])} a {analisis.periodo_txt(meses[-1])} "
                      f"({len(meses)} meses). Arranca en un minuto; según los meses tarda de minutos a una hora.", "ok")
            except pedidos.ErrorPedido as e:
                flash(str(e), "error")
        return redirect(vuelta if vuelta.startswith(f"/cliente/{cuit}") else url_for("cliente", cuit=cuit))
    if robot == "planes_todos" and request.form.get("fecha_cierre"):
        try:
            fc = date.fromisoformat(request.form["fecha_cierre"]).isoformat()
        except ValueError:
            flash("Fecha de cierre inválida", "error")
            return redirect(vuelta if vuelta.startswith(f"/cliente/{cuit}") else url_for("cliente", cuit=cuit))
    try:
        pedidos.encolar(cuit, robot, session["usuario"], fc)
        usuarios.registrar(session["usuario"], f"pidió corrida {robot}", cuit, _ip())
        flash(f"Pedido enviado: {pedidos.ROBOTS[robot]}" + (f" al {fc[8:]}/{fc[5:7]}/{fc[:4]}" if fc else "") + ". Arranca en un minuto (si hay una corrida larga, por el carril rápido) y tarda unos minutos; después recargá la página.", "ok")
    except pedidos.ErrorPedido as e:
        flash(str(e), "error")
    return redirect(vuelta if vuelta.startswith(f"/cliente/{cuit}") else url_for("cliente", cuit=cuit))


@app.route("/cliente/<cuit>/sircreb", methods=["GET", "POST"])
@requiere_login
def cliente_sircreb(cuit):
    """17/12/2026 (Gaby): SIRCREB / SIRCUPA mensual detallado: cuánta plata mueve en bancos (CBU) y billeteras (CVU),
    desagiada de lo retenido. Botón para bajarlo (pedido de robot) y Excel. Es un piso: no todo lo acreditado sufre retención."""
    from . import puesto_pileta as pl
    info = _cliente_info(cuit)
    if request.method == "POST":
        _controlar_csrf()
        meses = int(request.form.get("meses", "12") or 12)
        meses = meses if meses in (3, 6, 12, 18, 24, 36) else 12
        try:
            pedidos.encolar(cuit, "sircreb", session["usuario"], periodo=_ultimo_mes_cerrado(), meses=meses)
            usuarios.registrar(session["usuario"], f"pidió SIRCREB / SIRCUPA de {meses} meses", cuit, _ip())
            flash(f"Pedido: SIRCREB / SIRCUPA de los últimos {meses} meses. Arranca en un minuto y tarda unos minutos; "
                  "después recargá la página.", "ok")
        except pedidos.ErrorPedido as e:
            flash(str(e), "error")
        destino = request.form.get("volver", "")
        return redirect(destino if destino.startswith("/") and not destino.startswith("//") else url_for("cliente_sircreb", cuit=cuit))
    n = int(request.args.get("meses", "12") or 12)
    n = n if n in (3, 6, 12, 24, 36) else 12
    hasta = _ultimo_mes_cerrado()
    pers = analisis.meses_rango(analisis._mas_meses(hasta, -(n - 1)), hasta, tope=36)
    filas = [{"periodo": p, **pl.acreditaciones_mes(cuit, p)} for p in pers]
    tot = {k: round(sum((f[k]["acreditado"] or 0) for f in filas), 2) for k in ("bancos", "billeteras")}
    ret = {k: round(sum(f[k]["retenido"] for f in filas), 2) for k in ("bancos", "billeteras")}
    if request.args.get("excel"):
        from io import BytesIO
        from openpyxl import Workbook
        from openpyxl.styles import Font
        wb = Workbook()
        ws = wb.active
        ws.title = "SIRCREB y SIRCUPA"
        ws.append([f"{info.get('razon_social') or ''} ({datos.cuit_fmt(cuit)}): SIRCREB / SIRCUPA mensual. Acreditado = retenido / alícuota. Es un piso."])
        ws.append(["Mes", "Alícuota SIRCREB %", "Bancos (CBU) retenido", "Bancos acreditado estimado", "Billeteras (CVU, SIRCUPA) retenido",
                   "Billeteras acreditado estimado", "Total acreditado estimado"])
        for c in ws[2]:
            c.font = Font(bold=True, name="Arial")
        for i, f in enumerate(filas, start=3):
            ws.append([f["periodo"], f["alicuota"], f["bancos"]["retenido"], f["bancos"]["acreditado"], f["billeteras"]["retenido"],
                       f["billeteras"]["acreditado"], f"=SUM(D{i},F{i})"])
        u = 2 + len(filas)
        ws.append(["Total", None] + [f"=SUM({col}3:{col}{u})" for col in "CDEFG"])
        for fila in ws.iter_rows(min_row=3):
            for c in fila[2:]:
                c.number_format = '#,##0.00;-#,##0.00;"-"'
        for col, w in zip("ABCDEFG", (10, 12, 18, 20, 22, 22, 20)):
            ws.column_dimensions[col].width = w
        b = BytesIO()
        wb.save(b)
        return send_file(BytesIO(b.getvalue()), as_attachment=True, download_name=f"sircreb_sircupa_{cuit}.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    return render_template("cliente_sircreb.html", c=info, filas=filas, n=n, tot=tot, ret=ret,
                           periodo_txt=analisis.periodo_txt, volver=request.args.get("volver", ""))


MEDIOS_VEP = ["Pago Mis Cuentas (Banelco)", "Pagar (Red Link)", "Interbanking", "XN Group"]
# VEP de deuda (tildar conceptos + medio de pago, 20/11/2026): la web está lista; se habilita cuando el robot tenga
# relevada la pantalla de ARCA donde se genera (Cuentas Tributarias -> Deudas -> Generar VEP).
VEP_DEUDA_LISTO = True                       # relevado con Tomás el 20/11/2026 (robots/robot_vep_deuda.py)
MEDIOS_VEP_DEUDA = MEDIOS_VEP + ["Pago con QR"]


def _lineas(txt: str) -> list[dict]:
    """'Alquiler; 350000' o 'Comisiones; 0,5%' por renglón."""
    out = []
    for l in (txt or "").splitlines()[:60]:
        if ";" not in l:
            continue
        c, v = [x.strip() for x in l.split(";", 1)]
        num = re.sub(r"[^\d,.\-]", "", v)
        num = float(num.replace(".", "").replace(",", ".")) if re.search(r",\d{1,2}$", num) or num.count(".") > 1 else float(num or 0)
        out.append({"concepto": c[:80], **({"pct_ventas": num, "importe": 0.0} if "%" in v else {"importe": num, "pct_ventas": 0.0})})
    return out


@app.route("/cliente/<cuit>/cashflow", methods=["GET", "POST"])
@requiere_login
def cashflow(cuit):
    """Cash flow proyectado para bancos / aseguradoras (Gaby 26/11/2026)."""
    from . import cashflow as cf
    info = _cliente_info(cuit)
    nombre = info.get("razon_social") or datos.cuit_fmt(cuit)
    if request.method == "POST":
        _controlar_csrf()
        s = cf.supuestos(cuit)
        num = lambda k, d=0.0: float((request.form.get(k) or str(d)).replace(".", "").replace(",", ".")) if re.search(r",", request.form.get(k) or "") else float(request.form.get(k) or d)
        try:
            for k in ("saldo_inicial", "inflacion", "inflacion_costos", "aumento_nomina", "crecimiento", "impuesto_dc",
                      "gastos_bancarios"):
                s[k] = num(k, s.get(k) or 0)
            for k in ("meses", "dias_cobro", "dias_pago", "meses_base"):
                s[k] = int(num(k, s.get(k) or 0))
            s["prestamo"] = {"monto": num("p_monto"), "tasa_anual": num("p_tasa"), "cuotas": int(num("p_cuotas", 12)),
                             "mes": int(num("p_mes", 1)), "destino": (request.form.get("p_destino") or "")[:500],
                             "entidad": (request.form.get("p_entidad") or "")[:120]}
        except ValueError:
            flash("Algún número no se entendió: usá solo dígitos, coma decimal", "error")
            return redirect(url_for("cashflow", cuit=cuit))
        for k in ("motivos_crecimiento", "explicacion_inflacion", "notas"):
            s[k] = (request.form.get(k) or "")[:3000]
        try:
            s["fijos"], s["ingresos"] = _lineas(request.form.get("fijos")), _lineas(request.form.get("ingresos"))
        except ValueError:
            flash("Revisá los gastos u otros ingresos: un renglón por concepto, 'Alquiler; 350000' o 'Comisiones; 0,5%'", "error")
            return redirect(url_for("cashflow", cuit=cuit))
        cf.guardar(cuit, s)
        usuarios.registrar(session["usuario"], "cash flow: supuestos", cuit, _ip())
        flash("Supuestos guardados", "ok")
        return redirect(url_for("cashflow", cuit=cuit))
    r = cf.calcular(cuit)
    if request.args.get("excel"):
        usuarios.registrar(session["usuario"], "bajó el cash flow proyectado", cuit, _ip())
        return send_file(BytesIO(cf.excel(cuit, nombre, r)), as_attachment=True,
                         download_name=f"cashflow_{cuit}_{date.today().isoformat()}.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    return render_template("cashflow.html", c=info, nombre=nombre, r=r, renglones=cf.RENGLONES, egresos=cf.EGRESOS)


@app.route("/cliente/<cuit>/vep_ccma", methods=["POST"])
@requiere_login
def vep_ccma(cuit):
    """VEP de autónomos / monotributo (CCMA → Volante de pago), relevado con Gaby el 26/11/2026."""
    _controlar_csrf()
    _cliente_info(cuit)
    medio = request.form.get("medio", "")
    secciones = request.form.getlist("seccion")
    periodo = request.form.get("periodo", "")           # 04/12/2026: botón "VEP autónomos del mes" (personas físicas)
    if periodo and periodo not in [x[0] for x in _periodos_vep_autonomos()]:
        periodo = "x"
    if medio not in MEDIOS_VEP_DEUDA:
        flash("Elegí el medio de pago", "error")
    elif periodo == "x":
        flash("Período no válido", "error")
    else:
        try:
            pedidos.encolar_vep_ccma(cuit, medio, secciones, session["usuario"], periodo=periodo)
            usuarios.registrar(session["usuario"], f"pidió VEP de autónomos/monotributo ({medio}) {periodo}".strip(), cuit, _ip())
            flash(f"Pedido: el robot genera el VEP de autónomos{' del período ' + periodo if periodo else ' / monotributo'} "
                  f"por {medio} en unos minutos. Queda en esta pantalla y en Más → Robots.", "ok")
        except pedidos.ErrorPedido as e:
            flash(str(e), "error")
    return redirect(request.form.get("volver") if str(request.form.get("volver") or "").startswith(f"/cliente/{cuit}")
                    else url_for("cliente_seccion", cuit=cuit, seccion="ccma"))


def _periodos_vep_autonomos(hoy: date | None = None) -> list[tuple[str, str]]:
    """El período que vence este mes (el anterior) y el del mes en curso, como MM/AAAA."""
    hoy = hoy or date.today()
    ant = (hoy.replace(day=1) - timedelta(days=1))
    return [(ant.strftime("%m/%Y"), f"{_MESES_TXT[ant.month - 1]} {ant.year} (vence este mes)"),
            (hoy.strftime("%m/%Y"), f"{_MESES_TXT[hoy.month - 1]} {hoy.year}")]


@app.route("/cliente/<cuit>/vep_deuda", methods=["POST"])
@requiere_login
def vep_deuda(cuit):
    _controlar_csrf()
    _cliente_info(cuit)
    s = datos.ficha(cuit)
    vencidas = sorted(s.get("deudas_vencidas") or [], key=lambda d: -(d.get("total") or 0))
    elegidas = []
    for v in request.form.getlist("deuda"):
        partes = v.split("|")
        try:
            d = vencidas[int(partes[0])]
        except (ValueError, IndexError):
            continue
        if [str(d.get("impuesto")), str(d.get("concepto")), str(d.get("periodo"))] == partes[1:4]:
            elegidas.append({k: d.get(k) for k in ("impuesto", "concepto", "subconcepto", "periodo", "cuota",
                                                    "establecimiento", "total")})
    medio = request.form.get("medio", "")
    if not elegidas:
        flash("Tildá al menos un concepto (o la deuda cambió: recargá la página)", "error")
    elif medio not in MEDIOS_VEP_DEUDA:
        flash("Elegí el medio de pago", "error")
    elif not VEP_DEUDA_LISTO:
        flash("La generación del VEP de deuda todavía no está habilitada: falta relevar la pantalla de ARCA", "error")
    else:
        try:
            pedidos.encolar_vep_deuda(cuit, elegidas, medio, request.form.get("enviar") == "1", session["usuario"])
            usuarios.registrar(session["usuario"], f"pidió VEP de deuda ({len(elegidas)} conceptos, {medio})", cuit, _ip())
            flash(f"Pedido: el robot genera el VEP de {len(elegidas)} concepto(s) por {medio} en un minuto.", "ok")
        except pedidos.ErrorPedido as e:
            flash(str(e), "error")
    return redirect(url_for("cliente_seccion", cuit=cuit, seccion="deuda"))
@app.route("/cliente/<cuit>/vep_captura/<archivo>")
@requiere_login
def vep_captura(cuit, archivo):
    """Captura de la pantalla final de ARCA con el VEP generado (20/11/2026)."""
    _cliente_info(cuit)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}_deuda_\d{1,20}", archivo):
        abort(404)
    ruta = os.path.join(datos.DATOS, cuit, "vep", archivo + ".png")
    if not os.path.isfile(ruta):
        abort(404)
    return send_file(ruta, mimetype="image/png", download_name=f"VEP_{cuit}_{archivo}.png")


ORGANISMOS_OPCIONALES = ("ARBA", "AGIP")


@app.route("/cliente/<cuit>/no_corresponde", methods=["POST"])
@requiere_login
def marcar_no_corresponde(cuit):
    datos._FALLAS_CACHE.clear()                       # que Robots muestre la marca al instante
    """22/11/2026 (Gaby, Acuña Ana María: local de ARBA, nunca va a tener AGIP): marcar que un organismo no le
    corresponde al cliente, desde 'Para corregir'. Se puede desmarcar en Datos del cliente."""
    _controlar_csrf()
    _cliente_info(cuit)
    org = request.form.get("organismo", "")
    if org not in ORGANISMOS_OPCIONALES:
        abort(400)
    d = {k: v for k, v in (usuarios.datos_cliente(cuit) or {}).items() if not k.startswith("_")}
    actual = [x for x in (d.get("no_corresponde") or "").split(", ") if x]
    if org not in actual:
        actual.append(org)
    d["no_corresponde"] = ", ".join(sorted(actual))
    usuarios.guardar_datos_cliente(cuit, d, session["usuario"])
    usuarios.registrar(session["usuario"], f"{org} no corresponde", cuit, _ip())
    flash(f"{org} marcado como 'no corresponde' para este cliente", "ok")
    return redirect(request.form.get("volver") if (request.form.get("volver") or "").startswith("/") else url_for("robots"))


@app.route("/cliente/<cuit>/captura/<archivo>")
@requiere_login
def captura_robot(cuit, archivo):
    """Pantalla que guardó el robot al fallar (22/11/2026: para ver qué mostró el organismo)."""
    _cliente_info(cuit)
    if not re.fullmatch(r"[\w.-]{1,120}\.png", archivo):
        abort(404)
    ruta = os.path.join(datos.DATOS, cuit, "capturas", archivo)
    if not os.path.isfile(ruta):
        abort(404)
    return send_file(ruta, mimetype="image/png")


CAMPOS_CLIENTE = {
    "condicion_iva": "Condición frente al IVA", "condicion_ganancias": "Ganancias", "bienes_personales": "Bienes Personales",
    "regimen_iibb": "Régimen de Ingresos Brutos", "jurisdicciones_iibb": "Jurisdicciones de IIBB",
    "agente": "Agente de retención / percepción", "mes_cierre": "Mes de cierre", "empleador": "Empleador",
    "convenios": "Convenios colectivos", "encargado": "Encargado del estudio (recibe los avisos)",
    "equipo": "También lo llevan (ven este cliente)",
    "familia": "Familia de clientes (grupo que se atiende y se cobra junto, ej. Bianchi)",
    "contadores": "Contador/es a cargo", "emails": "Mails del cliente",
    "nombre_pila": "Nombre de pila del contacto (para los mails al cliente: \"¡Hola Juan!\")",
    "medios_vep": "Medios de pago del VEP (según sus bancos)",
    "no_corresponde": "Organismos que no le corresponden (no se reclaman claves ni se marcan fallas)",
    "iva_90_dias": "IVA a 90 días (beneficio PyME de pago diferido)",
    "actividad": "Actividad principal (según la inscripción: servicios / bienes)",
    "telefonos": "Teléfonos", "whatsapp": "WhatsApp", "importador": "Importador / exportador (Registro Aduanero)",
    "observaciones": "Observaciones",
}
OPCIONES_CLIENTE = {
    "condicion_iva": ["", "Responsable inscripto", "Monotributo", "Exento", "No alcanzado"],
    "condicion_ganancias": ["", "Inscripto", "No inscripto", "Exento", "Monotributo"],
    "bienes_personales": ["", "Inscripto", "No inscripto", "Responsable sustituto"],
    "regimen_iibb": ["", "Local", "Convenio Multilateral", "Régimen simplificado", "Exento"],
    "mes_cierre": [""] + ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre",
                          "Octubre", "Noviembre", "Diciembre"],
    "empleador": ["", "Sí", "No", "Casas particulares"],
    "iva_90_dias": ["", "Sí", "No"],
}


@app.route("/cliente/<cuit>/datos", methods=["GET", "POST"])
@requiere_login
def datos_del_cliente(cuit):
    info = _cliente_info(cuit)
    if request.method == "POST":
        _controlar_csrf()
        nuevos = {k: request.form.get(k, "").strip()[:500] for k in CAMPOS_CLIENTE}
        for k, ops in OPCIONES_CLIENTE.items():
            if nuevos[k] not in ops:
                nuevos[k] = ""
        activos = {u[0] for u in usuarios.listar() if u[3]}
        if nuevos["encargado"] not in activos:
            nuevos["encargado"] = ""
        nuevos["equipo"] = ", ".join(u for u in sorted(activos) if u in request.form.getlist("equipo") and u != nuevos["encargado"])
        if not _ve_todos():           # quién lleva el cliente: administrador o supervisora (09/12/2026, Gaby: Daniela)
            antes = usuarios.datos_cliente(cuit) or {}
            nuevos["encargado"], nuevos["equipo"] = antes.get("encargado", ""), antes.get("equipo", "")
        nuevos["medios_vep"] = ", ".join(m for m in MEDIOS_VEP if m in request.form.getlist("medios_vep"))
        nuevos["no_corresponde"] = ", ".join(o for o in ORGANISMOS_OPCIONALES if o in request.form.getlist("no_corresponde"))
        antes_d = usuarios.datos_cliente(cuit) or {}
        nuevos["razon_social_corregida"] = antes_d.get("razon_social_corregida", "")
        rz = re.sub(r"[\x00-\x1f<>]", "", request.form.get("razon_social", "")).strip()[:120]
        if _ve_todos() and rz and rz != (info.get("razon_social") or ""):
            # corrección de datos mal cargados (20/11/2026: solo admin; 09/12/2026, Gaby: también la supervisora, Daniela)
            nuevos["razon_social_corregida"] = rz
            try:
                claves.encolar_razon_social(cuit, rz, session["usuario"])
            except Exception:
                pass
            usuarios.registrar(session["usuario"], "razón social corregida", f"{cuit}: {rz}", _ip())
        usuarios.guardar_datos_cliente(cuit, nuevos, session["usuario"])
        usuarios.registrar(session["usuario"], "datos del cliente", cuit, _ip())
        flash("Datos del cliente guardados", "ok")
        return redirect(url_for("cliente", cuit=cuit))
    return render_template("datos_cliente.html", c=info, d=usuarios.datos_cliente(cuit), campos=CAMPOS_CLIENTE,
                           opciones=OPCIONES_CLIENTE, medios_vep=MEDIOS_VEP, organismos=ORGANISMOS_OPCIONALES, encargados=[(u[0], u[1]) for u in usuarios.listar() if u[3]],
                           es_admin=_ve_todos(), corrige_rz=_ve_todos())


@app.route("/asignar", methods=["GET", "POST"])
@requiere_login
def asignar_clientes():
    """Pedido de Gaby (19/11/2026): que cada uno marque sus clientes (y los de un compañero, p. ej. Daniela carga los
    de Mariela) sin depender del admin. Un colaborador solo puede poner encargado a un cliente que NO lo tiene,
    o sumar gente al equipo; cambiar un encargado ya puesto sigue siendo del admin."""
    activos = [(u[0], u[1] or u[0]) for u in usuarios.listar() if u[3]]
    ids = {u for u, _ in activos}
    es_admin = _ve_todos()          # 09/12/2026: la supervisora (Daniela) también cambia encargados
    if request.method == "POST":
        _controlar_csrf()
        cuits = [c for c in request.form.getlist("cuit") if datos.CUIT_RE.match(c)]
        quien = request.form.get("encargado", "")
        modo = request.form.get("modo", "encargado")
        if quien not in ids or modo not in ("encargado", "equipo") or not cuits:
            flash("Elegí al menos un cliente y una persona", "error")
            return redirect(url_for("asignar_clientes", q=request.args.get("q", ""), ver=request.args.get("ver", "")))
        validos = {c["cuit"] for c in datos.lista_clientes()}
        hechos = saltados = 0
        for cuit in cuits:
            if cuit not in validos:
                continue
            d = dict(usuarios.datos_cliente(cuit) or {})
            if modo == "encargado":
                if d.get("encargado") and d["encargado"] != quien and not es_admin:
                    saltados += 1                       # ya tiene encargado: lo cambia el admin
                    continue
                d["encargado"] = quien
                eq = [x.strip() for x in str(d.get("equipo") or "").split(",") if x.strip() and x.strip() != quien]
                d["equipo"] = ", ".join(eq)
            else:
                eq = [x.strip() for x in str(d.get("equipo") or "").split(",") if x.strip()]
                if quien != d.get("encargado") and quien not in eq:
                    eq.append(quien)
                d["equipo"] = ", ".join(sorted(eq))
            usuarios.guardar_datos_cliente(cuit, d, session["usuario"])
            usuarios.registrar(session["usuario"], f"asignar {modo}: {quien}", cuit, _ip())
            hechos += 1
        nombre = dict(activos).get(quien, quien)
        flash(f"{hechos} cliente(s): {nombre} quedó como {'encargado/a' if modo == 'encargado' else 'parte del equipo'}"
              + (f". {saltados} ya tenían otro encargado (eso lo cambia un administrador)." if saltados else "."), "ok")
        return redirect(url_for("asignar_clientes", q=request.args.get("q", ""), ver=request.args.get("ver", "")))
    ver = request.args.get("ver", "sin")
    q = request.args.get("q", "").strip().lower()
    filas = []
    for c in datos.lista_clientes():
        d = usuarios.datos_cliente(c["cuit"]) or {}
        enc = d.get("encargado") or ""
        if ver == "sin" and enc:
            continue
        if ver == "mios" and enc != session["usuario"] and session["usuario"] not in str(d.get("equipo") or ""):
            continue
        if q and q not in (c.get("razon_social") or "").lower() and q.replace("-", "") not in c["cuit"]:
            continue
        filas.append({"cuit": c["cuit"], "nombre": c.get("razon_social") or "", "encargado": dict(activos).get(enc, enc),
                      "equipo": ", ".join(dict(activos).get(x.strip(), x.strip())
                                          for x in str(d.get("equipo") or "").split(",") if x.strip())})
    filas.sort(key=lambda f: f["nombre"] or f["cuit"])
    sin = sum(1 for c in datos.lista_clientes() if not (usuarios.datos_cliente(c["cuit"]) or {}).get("encargado"))
    return render_template("asignar.html", filas=filas[:500], total=len(filas), ver=ver, q=request.args.get("q", ""),
                           activos=activos, es_admin=es_admin, sin=sin)


@app.route("/alertas", methods=["GET", "POST"])
@requiere_login
def alertas():
    """Alertas del día. Cada alerta se puede descartar por un motivo; si a los 30 días sigue igual, vuelve (18/11/2026)."""
    if request.method == "POST":
        _controlar_csrf()
        cuit = request.form.get("cuit", "")
        _cliente_info(cuit)
        accion = request.form.get("accion", "")
        if accion in ("descartar_cliente", "restaurar_cliente"):
            # todas las alertas del cliente de una vez (pedido del 20/11/2026)
            if accion == "restaurar_cliente":
                n = 0
                claves = {k for k, d in usuarios.descartes_vigentes().items() if d["cuit"] == cuit}
                claves |= {d["clave"] for (c_, _t, _i), d in usuarios.items_descartados().items() if c_ == cuit}
                for clave in claves:
                    usuarios.restaurar_descarte(clave)
                    n += 1
                usuarios.registrar(session["usuario"], "alertas del cliente restauradas", cuit, _ip())
                flash(f"{n} alerta(s) del cliente volvieron a la lista", "ok")
            else:
                motivo, nota = request.form.get("motivo", ""), request.form.get("nota", "").strip()
                actuales = next((g["alertas"] for g in datos.alertas_del_dia({cuit}) if g["cuit"] == cuit), [])
                if motivo not in usuarios.MOTIVOS_DESCARTE:
                    flash("Elegí el motivo para descartar las alertas del cliente", "error")
                elif motivo == "Otro" and not nota:
                    flash("Con el motivo 'Otro' escribí una nota", "error")
                else:
                    siempre = request.form.get("siempre") == "1"
                    for a in actuales:
                        usuarios.descartar(cuit, a["tipo"], a["texto"], motivo, nota, session["usuario"], session.get("nombre", ""),
                                           a.get("items"), siempre=siempre)
                    usuarios.registrar(session["usuario"], f"cliente descartado en alertas ({motivo}"
                                       + (", para siempre)" if siempre else ")"), cuit, _ip())
                    flash(f"{len(actuales)} alerta(s) del cliente descartadas: {motivo}. "
                          + ("No vuelven nunca más; si aparece una nueva, se muestra enseguida." if siempre else
                             f"Las que sigan igual vuelven en {usuarios.DIAS_DESCARTE} días; si aparece una nueva, se muestra enseguida."), "ok")
            return redirect(url_for("alertas", ver=request.args.get("ver", ""), enc=request.args.get("enc", "")))
        if accion == "restaurar":
            clave = request.form.get("clave", "")
            d = usuarios.descartes_vigentes().get(clave) or next(
                ({"cuit": c_} for (c_, _t, _i), x in usuarios.items_descartados().items() if x["clave"] == clave), None)
            if d and d["cuit"] == cuit:
                usuarios.restaurar_descarte(clave)
                usuarios.registrar(session["usuario"], "alerta restaurada", cuit, _ip())
                flash("La alerta volvió a la lista", "ok")
        else:
            motivo = request.form.get("motivo", "")
            tipo, texto = request.form.get("tipo", ""), request.form.get("texto", "")
            actuales = next((g["alertas"] for g in datos.alertas_del_dia({cuit}) if g["cuit"] == cuit), [])
            if motivo not in usuarios.MOTIVOS_DESCARTE:
                flash("Elegí el motivo para descartar la alerta", "error")
            elif not (a_ := next((a for a in actuales if a["tipo"] == tipo and a["texto"] == texto), None)):
                flash("Esa alerta ya cambió o no está más", "error")
            elif motivo == "Otro" and not request.form.get("nota", "").strip():
                flash("Con el motivo 'Otro' escribí una nota", "error")
            else:
                siempre = request.form.get("siempre") == "1"
                usuarios.descartar(cuit, tipo, texto, motivo, request.form.get("nota", "").strip(), session["usuario"],
                                   session.get("nombre", ""), a_.get("items"), siempre=siempre)
                usuarios.registrar(session["usuario"], f"alerta descartada ({motivo}" + (", para siempre)" if siempre else ")"),
                                   f"{cuit} {tipo}"[:120], _ip())
                flash(f"Alerta descartada para siempre: {motivo}. No vuelve a aparecer." if siempre else
                      f"Alerta descartada: {motivo}. Si en {usuarios.DIAS_DESCARTE} días sigue igual, vuelve a aparecer.", "ok")
        return redirect(url_for("alertas", ver=request.args.get("ver", ""), enc=request.args.get("enc", "")))
    desc = usuarios.descartes_vigentes()
    items_d = usuarios.items_descartados()
    grupos, descartadas = [], []
    for g in datos.alertas_del_dia(_solo()):
        quedan = []
        for a in g["alertas"]:
            clave = usuarios.clave_alerta(g["cuit"], a["tipo"], a["texto"])
            d = desc.get(clave)
            its = [items_d.get((g["cuit"], a["tipo"][:200], str(i)[:300])) for i, _ in a.get("items") or []]
            viejas = sum(1 for x in its if x and x["permanente"])
            if not d and its and all(its):
                # todos sus períodos descartados: los de antes de 2020 para siempre, el resto por 30 días (20/11/2026)
                ult = max(its, key=lambda x: x["fecha"])
                d = {**ult, "nota": "", "tipo": a["tipo"], "texto": a["texto"]}
                clave = ult["clave"]
            if d:
                nuevas = [x for x in its if x and not x["permanente"]] if its else None
                vuelve = (None if d.get("siempre") or (its and not nuevas) else
                          date.fromisoformat(max(x["fecha"] for x in nuevas)[:10] if nuevas else d["fecha"][:10])
                          + timedelta(days=usuarios.DIAS_DESCARTE))
                descartadas.append({**a, **d, "cuit": g["cuit"], "nombre_cliente": g["nombre"], "vuelve": vuelve,
                                    "clave": clave})
            else:
                if viejas:
                    a = {**a, "nota_viejas": f"{viejas} de antes de {usuarios.ANIO_DESCARTE_PERMANENTE} ya descartada(s): "
                                            "no vuelven; la alerta sigue por lo demás"}
                quedan.append(a)
        if quedan:
            grupos.append({**g, "alertas": quedan})
    por_cliente = {}
    for d in descartadas:
        por_cliente.setdefault(d["cuit"], {"cuit": d["cuit"], "nombre": d["nombre_cliente"], "alertas": []})["alertas"].append(d)
    # 25/11/2026: filtro por encargado / equipo (quién lleva el cliente)
    enc = request.args.get("enc", "")
    lleva = {}
    for cuit_ in {g["cuit"] for g in grupos} | {d["cuit"] for d in descartadas}:
        d_ = usuarios.datos_cliente(cuit_) or {}
        lleva[cuit_] = ({d_.get("encargado") or ""} | {x.strip() for x in str(d_.get("equipo") or "").split(",")}) - {""}
    nombres = {u[0]: (u[1] or u[0]) for u in usuarios.listar()}
    quienes = sorted({u for v in lleva.values() for u in v}, key=lambda u: nombres.get(u, u).upper())
    sin_nadie = sum(1 for g in grupos if not lleva.get(g["cuit"]))
    if enc:
        pasa = (lambda c: not lleva.get(c)) if enc == "-" else (lambda c: enc in lleva.get(c, set()))
        grupos = [g for g in grupos if pasa(g["cuit"])]
        descartadas = [d for d in descartadas if pasa(d["cuit"])]
        por_cliente = {k: v for k, v in por_cliente.items() if pasa(k)}
    return render_template("alertas.html", grupos=grupos, descartadas=descartadas, desc_grupos=list(por_cliente.values()),
                           motivos=usuarios.MOTIVOS_DESCARTE, anio_perm=usuarios.ANIO_DESCARTE_PERMANENTE,
                           dias=usuarios.DIAS_DESCARTE, ver=request.args.get("ver", ""), enc=enc, quienes=quienes,
                           nombres=nombres, sin_nadie=sin_nadie)


# ---------------------------------------------------------------- Clientes: listado completo y bajas (25/11/2026)
@app.route("/clientes")
@requiere_login
def listado_clientes():
    nombres = {u[0]: (u[1] or u[0]) for u in usuarios.listar()}
    filas = []
    for c in sorted(datos.lista_clientes(_solo()), key=lambda x: (x.get("razon_social") or x["cuit"]).upper()):
        try:
            datos.completar_regimen(c["cuit"])
        except Exception:
            pass
        dc = usuarios.datos_cliente(c["cuit"]) or {}
        arca = next((a for a in c.get("accesos") or [] if a.get("organismo") == "ARCA"), {})
        filas.append({**c, "condicion": dc.get("condicion_iva") or "", "iibb": " · ".join(x for x in (dc.get("regimen_iibb"), dc.get("jurisdicciones_iibb")) if x), "encargado": nombres.get(dc.get("encargado") or "", dc.get("encargado") or ""),
                      "equipo": ", ".join(nombres.get(x.strip(), x.strip()) for x in str(dc.get("equipo") or "").split(",") if x.strip()),
                      "clave": arca.get("estado") or ("sin clave" if not arca else ""), "_dc": dc,
                      "familia": (dc.get("familia") or "").strip()})
    familias = sorted({f["familia"] for f in filas if f["familia"]}, key=str.upper)
    fam = request.args.get("familia", "")
    if fam:                                          # Gaby 02/12/2026: agrupar clientes por familia
        filas = [f for f in filas if f["familia"].upper() == fam.upper()]
    if request.args.get("excel"):
        return _excel_clientes(filas, nombres)
    return render_template("clientes.html", filas=filas, es_admin=session.get("rol") == "admin", familias=familias, fam=fam)


def _faltas_por_cliente(enc_filtro: str = "", solo_graves: bool = False) -> list[dict]:
    """Faltas de presentación de todos los clientes, cliente por cliente y declaración por declaración (30/11/2026)."""
    enc = usuarios.encargados()
    nombres = {u[0]: (u[1] or u[0]) for u in usuarios.listar()}
    hoy = date.today()
    out = []
    for cl in sorted(datos.lista_clientes(None), key=lambda c: (c.get("razon_social") or c["cuit"]).upper()):
        if enc_filtro and enc.get(cl["cuit"], "") != enc_filtro:
            continue
        s_ = datos.situacion(cl["cuit"])
        lista = (s_.get("sct") or {}).get("ddjj_pendientes") or []
        det = {id(d) for d in datos.ddjj_determinativas(lista)}
        filas = []
        for d in lista:
            if solo_graves and id(d) not in det:
                continue
            v = d.get("vencimiento")
            try:
                fv = date.fromisoformat(str(v)[:10]) if v else None
            except ValueError:
                fv = None
            filas.append({"item": datos.item_ddjj(d), "impuesto": d.get("impuesto") or "", "concepto": d.get("concepto") or "", "subconcepto": d.get("subconcepto") or "",
                          "periodo": d.get("periodo_txt") or d.get("periodo") or "", "vto": fv, "dias": (hoy - fv).days if fv else None,
                          "grave": id(d) in det})
        if filas:
            filas.sort(key=lambda f: (f["vto"] or date.max, f["impuesto"]))
            out.append({"cuit": cl["cuit"], "razon_social": cl.get("razon_social") or "", "encargado": nombres.get(enc.get(cl["cuit"], ""), enc.get(cl["cuit"], "")),
                        "leido": s_.get("fecha") or "", "filas": filas, "graves": sum(1 for f in filas if f["grave"])})
    return out


# ---------------------------------------------------------------- Proyección de IVA (Gaby 02/12/2026)
TIPOS_AJUSTE_IVA = {"ticket_debito": ("Tickets (ventas)", "debito"), "ticket_credito": ("Tickets (compras)", "credito"),
                    "despacho": ("Despacho de importación", "credito"), "otro_debito": ("Otro débito", "debito"),
                    "otro_credito": ("Otro crédito", "credito")}


def _meses_proy_iva(n: int = 2) -> list[str]:
    """Gaby 02/12/2026: solo el mes en curso y el anterior (los demás ya están liquidados)."""
    hoy = date.today()
    a, m = hoy.year, hoy.month
    out = []
    for _ in range(n):
        out.append(f"{a}-{m:02d}")
        a, m = (a - 1, 12) if m == 1 else (a, m - 1)
    return out


def _per_proy_iva() -> str:
    per = request.values.get("per", "")
    return per if per in _meses_proy_iva() else _meses_proy_iva()[0]


def _importe(txt) -> float | None:
    t = str(txt or "").strip().replace("$", "").replace(" ", "")
    if not t:
        return None
    if "," in t or re.fullmatch(r"-?\d{1,3}(\.\d{3})+", t):     # 1.500.000 = punto de miles
        t = t.replace(".", "").replace(",", ".")
    elif "," in t:
        t = t.replace(".", "").replace(",", ".")
    try:
        return round(float(t), 2)
    except ValueError:
        return None


def _txt_resultado_proy(r: float) -> str:
    return f"IVA A PAGAR {pesos(r)}" if r > 0 else f"SALDO A FAVOR {pesos(-r)}" if r < 0 else "IVA EN CERO"


def _mensaje_proy_iva(nombre: str, per: str, p: dict) -> str:
    """Mensaje listo para mandarle al cliente (Gaby 03/12/2026; 04/12/2026: sin el nombre, la posición en negrita y
    "¿cómo llegamos a esta posición mensual?"). Negrita con *asteriscos*: es lo que usa WhatsApp."""
    meses = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
             "noviembre", "diciembre"]
    mes = f"{meses[int(per[5:7]) - 1]} {per[:4]}"
    al = (p.get("corrida") or "")[:10]
    al_txt = f" al {al[8:10]}/{al[5:7]}/{al[:4]}" if len(al) == 10 else ""
    saldo = round((p.get("saldo_tecnico_ant") or 0) + (p.get("sld_ant") or 0), 2)
    pa = p.get("saldo_ant_periodo") or ""
    de = f" ({meses[int(pa[5:7]) - 1]} {pa[:4]}{', estimado' if p.get('saldo_ant_estimado') else ''})" if len(pa) == 7 else ""
    arrastre = (f"• Saldo a favor que arrastrábamos de períodos anteriores{de}: {pesos(saldo)}" if saldo > 0
                else "• No arrastrábamos saldo a favor de períodos anteriores.")
    return (f"Buenos días! Te compartimos la proyección de IVA de {mes}{al_txt}.\n\n"
            f"Posición mensual: *{_txt_resultado_proy(p['resultado'])}*\n\n"
            "¿Cómo llegamos a esta posición mensual?\n"
            f"• Débito fiscal (IVA de las ventas, comprobantes emitidos): {pesos(p['debito'])}\n"
            f"• Crédito fiscal (IVA de las compras, comprobantes recibidos): {pesos(p['credito'])}\n"
            f"{arrastre}\n\n"
            "Es una estimación: puede cambiar con las facturas que todavía no estén cargadas. "
            "Si tenés compras pendientes de facturar este mes, avisanos así las tenemos en cuenta. Saludos!")


def _corridas_proy() -> list[dict]:
    """04/12/2026 (Gaby): corridas de proyección pedidas (hoy y en cola), con su estado: corriendo / en espera / terminada."""
    nombres = {c["cuit"]: c.get("razon_social") or datos.cuit_fmt(c["cuit"]) for c in datos.lista_clientes(_solo())}
    hoy = date.today().isoformat()
    out, vistos = [], set()
    for p in pedidos.pendientes():
        if p.get("robot") in ("proyeccion_iva", "proyeccion_iva_todos") and (p.get("cuit") in nombres or p.get("robot") == "proyeccion_iva_todos"):
            out.append({"id": p.get("id"), "cuit": p.get("cuit"), "estado": "espera", "por": p.get("por"),
                        "fecha": p.get("fecha") or "", "nombre": "Todos los inscriptos" if p["robot"] == "proyeccion_iva_todos"
                        else nombres.get(p.get("cuit"), p.get("cuit")), "detalle": "programada " + str(p.get("no_antes_de") or "")})
            vistos.add(p.get("id"))
    for p in pedidos.estado():
        if p.get("robot") not in ("proyeccion_iva", "proyeccion_iva_todos") or p.get("id") in vistos:
            continue
        if not str(p.get("actualizado") or p.get("fecha") or "").startswith(hoy) and p.get("estado") not in ("corriendo", "en espera"):
            continue
        if p.get("robot") == "proyeccion_iva" and p.get("cuit") not in nombres:
            continue
        est = {"corriendo": "corriendo", "en espera": "espera", "terminado": "ok"}.get(p.get("estado"), "problema")
        out.append({"id": p.get("id"), "cuit": p.get("cuit"), "estado": est, "por": p.get("por"), "fecha": p.get("fecha") or "",
                    "actualizado": p.get("actualizado") or "", "detalle": (p.get("detalle") or "")[:160],
                    "nombre": "Todos los inscriptos" if p["robot"] == "proyeccion_iva_todos" else nombres.get(p.get("cuit"), p.get("cuit"))})
        vistos.add(p.get("id"))
    orden = {"corriendo": 0, "espera": 1, "problema": 2, "ok": 3}
    return sorted(out, key=lambda x: (orden[x["estado"]], x["fecha"]), reverse=False)[:60]


@app.route("/proyeccion_iva/corridas")
@requiere_login
def proyeccion_iva_corridas():
    """Estado de las corridas de proyección, para refrescar la lista anclada y avisar arriba a la derecha (JSON)."""
    return jsonify(_corridas_proy())


@app.route("/proyeccion_iva/<cuit>/seguimiento", methods=["POST"])
@requiere_login
def proyeccion_iva_seguimiento(cuit):
    """Tilde de 'enviado' y comentario de cada cliente en la Proyección de IVA (Gaby 03/12/2026)."""
    _controlar_csrf()
    _cliente_info(cuit)
    per = _per_proy_iva()
    acc = request.form.get("accion", "")
    if acc == "enviado":
        env = request.form.get("enviado") == "1"
        usuarios.guardar_iva_seguimiento(cuit, per, session["usuario"], enviado=env)
        usuarios.registrar(session["usuario"], f"proyección IVA {per}: {'marcó enviado' if env else 'desmarcó enviado'}", cuit, _ip())
    elif acc == "similar":                       # 04/12/2026: no se mandó porque es parecida a la anterior
        sim = request.form.get("similar") == "1"
        usuarios.guardar_iva_seguimiento(cuit, per, session["usuario"], similar=sim)
        usuarios.registrar(session["usuario"], f"proyección IVA {per}: {'no enviada (similar a la anterior)' if sim else 'desmarcó similar'}", cuit, _ip())
    elif acc == "comentario":
        usuarios.guardar_iva_seguimiento(cuit, per, session["usuario"], comentario=request.form.get("comentario", "").strip())
        usuarios.registrar(session["usuario"], f"proyección IVA {per}: comentario", cuit, _ip())
    return redirect(url_for("proyeccion_iva", per=per, orden=request.form.get("orden", "pagar")) + f"#c{cuit}")


@app.route("/proyeccion_iva/parametros", methods=["GET", "POST"])
@requiere_admin
def proyeccion_iva_parametros():
    """17/12/2026 (Gaby): cargar desde un Excel los objetivos por cliente (monto fijo, % de la venta, costos)."""
    from . import proy_parametros as pp
    if request.method == "POST":
        _controlar_csrf()
        if request.form.get("accion") == "guardar":
            n_ok = 0
            for i in range(int(request.form.get("n", "0") or 0)):
                cuit = re.sub(r"\D", "", request.form.get(f"cuitm_{i}", "") or request.form.get(f"cuit_{i}", ""))
                tipo = request.form.get(f"tipo_{i}", "")
                if len(cuit) != 11 or tipo not in ("fijo", "pct_venta", "costos"):
                    continue
                v = request.form.get(f"valor_{i}", "")
                usuarios.poner_iva_regla(cuit, tipo, float(v) if v not in ("", "None") else None, session["usuario"])
                n_ok += 1
            usuarios.registrar(session["usuario"], f"proyección IVA: cargó objetivos de {n_ok} clientes (Excel)", "", _ip())
            flash(f"Objetivos guardados: {n_ok} clientes", "ok")
            return redirect(url_for("proyeccion_iva"))
        f = request.files.get("archivo")
        if not f or not f.filename:
            flash("Elegí el Excel", "error")
            return redirect(url_for("proyeccion_iva_parametros"))
        try:
            filas = pp.leer(f.read(), datos.lista_clientes())
        except Exception as e:
            flash(f"No se pudo leer el Excel ({type(e).__name__})", "error")
            return redirect(url_for("proyeccion_iva_parametros"))
        return render_template("proyeccion_iva_parametros.html", filas=filas)
    return render_template("proyeccion_iva_parametros.html", filas=None)


@app.route("/proyeccion_iva")
@requiere_login
def proyeccion_iva():
    per = _per_proy_iva()
    reglas = usuarios.iva_reglas()
    ajustes = usuarios.iva_ajustes(per)
    seg = usuarios.iva_seguimiento(per)
    filas, sin_datos, sin_saldo = [], [], 0
    for c in datos.lista_clientes(_solo()):
        dc = usuarios.datos_cliente(c["cuit"]) or {}
        if (dc.get("condicion_iva") or "") != "Responsable inscripto":
            continue
        nombre = c.get("razon_social") or datos.cuit_fmt(c["cuit"])
        try:
            p = analisis.proyeccion_iva_mes(c["cuit"], per, ajustes.get(c["cuit"]))
        except Exception:
            p = None
        if not p:
            sin_datos.append({"cuit": c["cuit"], "nombre": nombre})
            continue
        if not p["saldo_ant_cargado"]:
            sin_saldo += 1
            p["motivo"] = analisis.motivo_iva_ddjj(c["cuit"])
        try:                                    # 17/12/2026: objetivo por regla (fijo / % de la venta / costos)
            obj = analisis.objetivo_iva(c["cuit"], per, p, reglas.get(c["cuit"]))
        except Exception:
            obj = None
        t = obj["iva_objetivo"] if obj else None
        filas.append({"cuit": c["cuit"], "nombre": nombre, "p": p, "target": t, "obj": obj, "seg": seg.get(c["cuit"]) or {},
                      "mensaje": _mensaje_proy_iva(nombre, per, p),
                      "dif": obj["dif_iva"] if obj else None})
    try:                                        # 04/12/2026: proyección de la corrida anterior, para comparar
        ant = usuarios.iva_proy_anterior(per, {x["cuit"]: (x["p"].get("corrida"), x["p"]["resultado"], x["p"]["debito"],
                                                          x["p"]["credito"]) for x in filas})
    except Exception:
        ant = {}
    try:
        hdb = usuarios.iva_proy_hist(per)
    except Exception:
        hdb = {}
    for x in filas:
        x["anterior"] = ant.get(x["cuit"])
        x["resultado_txt"] = _txt_resultado_proy(x["p"]["resultado"])
        try:                                    # Gaby 04/12/2026: T-3, T y última corrida
            x["evolucion"] = analisis.evolucion_proy_iva(x["cuit"], per, ajustes.get(x["cuit"]), hdb.get(x["cuit"]))
        except Exception:
            x["evolucion"] = []
    orden = request.args.get("orden", "pagar")
    if orden == "nombre":
        filas.sort(key=lambda x: x["nombre"].upper())
    else:
        filas.sort(key=lambda x: -x["p"]["resultado"])
    usuarios.registrar(session["usuario"], "proyección de IVA", per, _ip())
    try:
        with open(os.path.join(datos.DATOS, "_iva_ddjj_lectura.json"), encoding="utf-8") as f:
            lectura = json.load(f)
    except (OSError, ValueError):
        lectura = None
    programada = pedidos.proyeccion_programada() if _es_guido2() else None
    return render_template("proyeccion_iva.html", corridas=_corridas_proy(), txt_res=_txt_resultado_proy, per=per, meses=_meses_proy_iva(), filas=filas, sin_datos=sin_datos, lectura=lectura,
                           es_guido2=_es_guido2(), programada=programada,
                           en_cola={x.get("cuit") for x in pedidos.pendientes() if x.get("robot") == "proyeccion_iva"},
                           sin_saldo=sin_saldo, orden=orden, periodo_txt=analisis.periodo_txt,
                           total_pagar=round(sum(x["p"]["resultado"] for x in filas if x["p"]["resultado"] > 0), 2),
                           total_favor=round(sum(x["p"]["resultado"] for x in filas if x["p"]["resultado"] < 0), 2))


@app.route("/iibb_alicuotas")
@requiere_login
def iibb_alicuotas():
    """Gaby 02/12/2026: revisión de alícuotas de IIBB por actividad (ver si es posible bajarlas)."""
    clientes = [(c["cuit"], c.get("razon_social") or datos.cuit_fmt(c["cuit"])) for c in datos.lista_clientes(_solo())]
    filas = analisis.alicuotas_iibb(clientes)
    jur = request.args.get("jur", "")
    solo = request.args.get("solo") == "1"
    ver = request.args.get("ver", "")
    jurs = sorted({f["jur"] for f in filas})
    n_sin_mov = sum(1 for f in filas if f["sin_movimiento"])
    n_ind = sum(1 for f in filas if f["industria"])
    if jur:
        filas = [f for f in filas if f["jur"] == jur]
    if solo:
        filas = [f for f in filas if f["diferencia"] > 0]
    if ver == "sin_mov":
        filas = [f for f in filas if f["sin_movimiento"]]
    elif ver == "industria":
        filas = [f for f in filas if f["industria"]]
    usuarios.registrar(session["usuario"], "revisión de alícuotas IIBB", jur, _ip())
    return render_template("iibb_alicuotas.html", filas=filas, jurs=jurs, jur=jur, solo=solo, nombres_jur=datos.JUR_CM,
                           ver=ver, n_sin_mov=n_sin_mov, n_ind=n_ind,
                           periodo_txt=analisis.periodo_txt, n_clientes=len({f["cuit"] for f in filas}),
                           ahorro=round(sum(f["ahorro_mes"] for f in filas), 2),
                           ahorro_ind=round(sum((f["industria"] or {}).get("ahorro_mes", 0) for f in filas), 2))


@app.route("/iibb_saldos")
@requiere_login
def iibb_saldos():
    """13/12/2026: ranking de saldos a favor de Ingresos Brutos (Convenio y ARBA local)."""
    from . import saldos_iibb
    filas = saldos_iibb.ranking(datos.lista_clientes(_solo()))
    jur = request.args.get("jur", "")
    jurs = sorted({f["jurisdiccion"] for f in filas})
    if jur:
        filas = [f for f in filas if f["jurisdiccion"] == jur]
    if request.args.get("estructural") == "1":
        filas = [f for f in filas if f["estructural"]]
    usuarios.registrar(session["usuario"], "ranking saldos a favor IIBB", jur, _ip())
    vista = "cliente" if request.args.get("vista") == "cliente" else "saldo"     # Gaby 14/12/2026: acumulado por cliente
    return render_template("iibb_saldos.html", filas=filas, jurs=jurs, jur=jur, estructural=request.args.get("estructural") == "1",
                           vista=vista, clientes=saldos_iibb.por_cliente(filas) if vista == "cliente" else [],
                           total=round(sum(f["saldo"] for f in filas), 2), n_clientes=len({f["cuit"] for f in filas}))


@app.route("/proyeccion_iva/leer_ddjj", methods=["POST"])
@requiere_login
def proyeccion_iva_leer_ddjj():
    """Gaby 02/12/2026: que el robot lea YA las DDJJ de IVA que faltan (no esperar a la corrida diaria)."""
    _controlar_csrf()
    if not _ve_todos():
        abort(403)
    try:
        pedidos.encolar_iva_ddjj_todos(session["usuario"])
        usuarios.registrar(session["usuario"], "pidió leer las DDJJ de IVA de todos", "", _ip())
        flash("Pedido enviado: el robot lee las DDJJ de IVA que faltan de todos los inscriptos (4 a la vez). Arranca en un "
              "minuto o cuando termine la corrida en curso; se ve avanzar en Más → Robots.", "ok")
    except pedidos.ErrorPedido as e:
        flash(str(e), "error")
    return redirect(url_for("proyeccion_iva", per=request.form.get("per", "")))


_MESES_TXT = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
              "noviembre", "diciembre"]


def _es_guido2() -> bool:
    """Botón de programar la Proyección de IVA a las 6:00: Guido2 y todos los administradores (03/12/2026)."""
    return str(session.get("usuario") or "").strip().lower() == "guido2" or session.get("rol") == "admin"


@app.route("/proyeccion_iva/programar", methods=["POST"])
@requiere_login
def proyeccion_iva_programar():
    """Guido2 03/12/2026: botón que deja cargada la corrida de la Proyección de IVA para las 6:00 del día siguiente."""
    _controlar_csrf()
    if not _es_guido2():
        abort(403)
    try:
        if request.form.get("accion") == "cancelar":
            if pedidos.cancelar_proyeccion_programada():
                usuarios.registrar(session["usuario"], "canceló la corrida programada de la Proyección de IVA", "", _ip())
                flash("Corrida programada cancelada.", "ok")
        else:
            mes = request.form.get("mes", "")                # 03/12/2026: elige el mes ("" = los dos, como siempre)
            if mes and mes not in _meses_proy_iva():
                raise pedidos.ErrorPedido("Mes no válido: solo el mes en curso o el anterior")
            cuando = pedidos.encolar_proyeccion_6am(session["usuario"], periodo=mes)
            usuarios.registrar(session["usuario"], "programó la corrida de la Proyección de IVA", f"{cuando} {mes}", _ip())
            que = f"de {_MESES_TXT[int(mes[5:]) - 1]} {mes[:4]}" if mes else "del mes en curso y el anterior"
            flash(f"Listo: la corrida de la Proyección de IVA {que} queda programada para el {cuando[8:10]}/{cuando[5:7]} a las "
                  "6:00 (Mis Comprobantes y DDJJ anterior de todos los inscriptos). Si a esa hora hay otra corrida, arranca "
                  "apenas termine.", "ok")
    except pedidos.ErrorPedido as e:
        flash(str(e), "error")
    return redirect(url_for("proyeccion_iva", per=request.form.get("per", "")))


@app.route("/proyeccion_iva/<cuit>/correr", methods=["POST"])
@requiere_login
def proyeccion_iva_correr(cuit):
    """03/12/2026: botón en cada fila de la Proyección de IVA: corre ya la proyección de ese contribuyente
    (Mis Comprobantes del mes elegido + DDJJ anterior si falta)."""
    _controlar_csrf()
    info = _cliente_info(cuit)
    per = request.form.get("per", "")
    if per not in _meses_proy_iva():
        per = ""
    try:
        pedidos.encolar(cuit, "proyeccion_iva", session["usuario"], periodo=per)
        usuarios.registrar(session["usuario"], "pidió la proyección de IVA de un cliente", f"{cuit} {per}", _ip())
        flash(f"Pedido enviado: proyección de IVA de {info.get('razon_social') or datos.cuit_fmt(cuit)}"
              + (f" ({_MESES_TXT[int(per[5:]) - 1]} {per[:4]})" if per else "")
              + ". Arranca en un minuto (o cuando termine la corrida en curso) y tarda unos minutos; después recargá la página.", "ok")
    except pedidos.ErrorPedido as e:
        flash(str(e), "error")
    return redirect(url_for("proyeccion_iva", per=per) + f"#c{cuit}")


@app.route("/proyeccion_iva/<cuit>", methods=["GET", "POST"])
@requiere_login
def proyeccion_iva_cliente(cuit):
    info = _cliente_info(cuit)
    per = _per_proy_iva()
    if request.method == "POST":
        _controlar_csrf()
        acc = request.form.get("accion", "")
        if acc == "agregar":
            tipo = request.form.get("tipo", "")
            imp = _importe(request.form.get("importe"))
            if tipo not in TIPOS_AJUSTE_IVA or imp is None or imp == 0:
                flash("Elegí el tipo y poné el importe de IVA (por ejemplo 125430,50)", "error")
            else:
                nombre_t, lado = TIPOS_AJUSTE_IVA[tipo]
                usuarios.agregar_iva_ajuste(cuit, per, nombre_t, lado, imp, request.form.get("detalle", "").strip(), session["usuario"])
                usuarios.registrar(session["usuario"], f"proyección IVA {per}: agregó {nombre_t} {imp}", cuit, _ip())
                flash(f"Agregado: {nombre_t} por $ {imp:,.2f}. Resultado recalculado.".replace(",", "X").replace(".", ",").replace("X", "."), "ok")
        elif acc == "borrar":
            usuarios.borrar_iva_ajuste(cuit, request.form.get("id", "0"))
            usuarios.registrar(session["usuario"], f"proyección IVA {per}: borró un ajuste", cuit, _ip())
            flash("Renglón borrado. Resultado recalculado.", "ok")
        elif acc == "regla":                     # 17/12/2026 (Gaby): objetivo fijo, % de la venta o costos
            tipo = request.form.get("tipo", "")
            val = _importe(request.form.get("valor", "")) if tipo in ("fijo", "pct_venta") else None
            if tipo in ("fijo", "pct_venta") and val is None:
                flash("Poné el monto (fijo) o el porcentaje", "error")
            else:
                usuarios.poner_iva_regla(cuit, tipo or None, val, session["usuario"])
                usuarios.registrar(session["usuario"], f"proyección IVA: objetivo {tipo or 'sin objetivo'} {val if val is not None else ''}", cuit, _ip())
                flash("Objetivo guardado" if tipo else "Objetivo borrado", "ok")
        elif acc == "target":
            txt = request.form.get("target", "").strip()
            imp = _importe(txt)
            if txt and imp is None:
                flash("Target inválido", "error")
            else:
                usuarios.poner_iva_target(cuit, imp, session["usuario"])
                usuarios.registrar(session["usuario"], f"proyección IVA: target {imp}", cuit, _ip())
                flash("Target guardado" if imp is not None else "Target borrado", "ok")
        return redirect(url_for("proyeccion_iva_cliente", cuit=cuit, per=per))
    p = analisis.proyeccion_iva_mes(cuit, per, usuarios.iva_ajustes(per, cuit).get(cuit))
    if p and not p["saldo_ant_cargado"]:
        p["motivo"] = analisis.motivo_iva_ddjj(cuit)
    regla = usuarios.iva_reglas().get(cuit)
    obj = analisis.objetivo_iva(cuit, per, p, regla) if p else None
    t = obj["iva_objetivo"] if obj else None
    return render_template("proyeccion_iva_cliente.html", c=info, per=per, meses=_meses_proy_iva(), p=p, target=t,
                           tipos=TIPOS_AJUSTE_IVA, periodo_txt=analisis.periodo_txt, regla=regla, obj=obj,
                           dif=obj["dif_iva"] if obj else None)


@app.route("/ddjj_prescriptas", methods=["POST"])
@requiere_login
def ddjj_prescriptas():
    """Gaby 02/12/2026: marcar DDJJ pendientes como prescriptas (no se muestran más) o volver a mostrarlas.
    Administradores y supervisores. Cada valor de 'sel' es 'cuit|impuesto|concepto|período'."""
    _controlar_csrf()
    if not _ve_todos():
        abort(403)
    accion = request.form.get("accion", "")
    por_cuit: dict = {}
    for v in request.form.getlist("sel"):
        cuit, _, item = v.partition("|")
        if cuit.isdigit() and len(cuit) == 11 and item:
            por_cuit.setdefault(cuit, []).append(item)
    n = 0
    for cuit, items in por_cuit.items():
        _cliente_info(cuit)
        if accion == "marcar":
            pend = {datos.item_ddjj(d): d for d in ((datos.situacion(cuit).get("sct") or {}).get("ddjj_pendientes") or [])}
            ok_ = [(i, " ".join(str(x) for x in (pend[i].get("impuesto"), pend[i].get("concepto"), pend[i].get("periodo_txt") or pend[i].get("periodo")) if x))
                   for i in items if i in pend]
            n += usuarios.marcar_prescriptas(cuit, ok_, session["usuario"], session.get("nombre", ""))
            usuarios.registrar(session["usuario"], f"marcó {len(ok_)} DDJJ prescripta(s)", cuit, _ip())
        elif accion == "desmarcar":
            for i in items:
                usuarios.desmarcar_prescripta(cuit, i)
                n += 1
            usuarios.registrar(session["usuario"], f"volvió a mostrar {len(items)} DDJJ (ya no prescriptas)", cuit, _ip())
    if accion == "marcar":
        flash(f"{n} DDJJ marcada(s) como prescriptas: no se muestran más como falta de presentación" if n else
              "Marcá al menos una declaración", "ok" if n else "error")
    else:
        flash(f"{n} DDJJ vuelven a mostrarse como falta de presentación", "ok")
    volver = request.form.get("volver", "")
    return redirect(volver if volver.startswith("/") and not volver.startswith("//") else url_for("informe_faltas_presentacion"))


@app.route("/informes/faltas_presentacion")
@requiere_login
def informe_faltas_presentacion():
    """Gaby 30/11/2026: reporte imprimible de faltas de presentación, cliente por cliente y declaración por declaración."""
    if not _ve_todos():
        abort(403)
    enc_f = request.args.get("enc", "")
    graves = request.args.get("graves") == "1"
    clientes = _faltas_por_cliente(enc_f, graves)
    usuarios.registrar(session["usuario"], "vio el reporte de faltas de presentación", f"{len(clientes)} clientes", _ip())
    nombres = {u[0]: (u[1] or u[0]) for u in usuarios.listar()}
    return render_template("faltas_imprimir.html", clientes=clientes, enc=enc_f, graves=graves, hoy=date.today(),
                           quienes=sorted(set(usuarios.encargados().values()) - {""}), nombres=nombres,
                           total=sum(len(c["filas"]) for c in clientes), total_graves=sum(c["graves"] for c in clientes))


@app.route("/informes/ddjj_pendientes")
@requiere_login
def excel_ddjj_pendientes():
    """Gaby 28/11/2026: todas las DDJJ / faltas de presentación de todos los clientes, para limpiarlas rápido.
    Administradores y supervisores de atención al cliente."""
    if not _ve_todos():
        abort(403)
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    enc = usuarios.encargados()
    nombres = {u[0]: (u[1] or u[0]) for u in usuarios.listar()}
    hoy = date.today()
    wb = Workbook()
    ws = wb.active
    ws.title = "Faltas de presentación"
    ws.append(["Cliente", "CUIT", "Encargado", "Impuesto", "Concepto", "Subconcepto", "Período", "Vencimiento",
               "Días vencida", "Determinativa (grave)", "Leído el"])
    rojo = PatternFill("solid", fgColor="FDECEA")
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E78")
    n = 0
    for cl in datos.lista_clientes(None):
        s_ = datos.situacion(cl["cuit"])
        lista = (s_.get("sct") or {}).get("ddjj_pendientes") or []
        det = {id(d) for d in datos.ddjj_determinativas(lista)}
        for d in lista:
            v = d.get("vencimiento")
            try:
                fv = date.fromisoformat(str(v)[:10]) if v else None
            except ValueError:
                fv = None
            ws.append([cl.get("razon_social") or "", datos.cuit_fmt(cl["cuit"]), nombres.get(enc.get(cl["cuit"], ""), enc.get(cl["cuit"], "")),
                       d.get("impuesto") or "", d.get("concepto") or "", d.get("subconcepto") or "", d.get("periodo_txt") or d.get("periodo") or "",
                       fv.strftime("%d/%m/%Y") if fv else "", (hoy - fv).days if fv else "",
                       "Sí" if id(d) in det else "No", s_.get("fecha") or ""])
            if id(d) in det:
                for c in ws[ws.max_row]:
                    c.fill = rojo
            n += 1
    for i, w in enumerate((34, 15, 18, 34, 28, 28, 10, 12, 10, 12, 12), 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    usuarios.registrar(session["usuario"], "bajó el Excel de faltas de presentación", f"{n} renglones", _ip())
    b = BytesIO()
    wb.save(b)
    b.seek(0)
    return send_file(b, as_attachment=True, download_name=f"faltas_de_presentacion_{hoy.isoformat()}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def _excel_clientes(filas: list, nombres: dict):
    """Excel de la solapa Clientes (Gaby 26/11/2026): los que ve el usuario, con los datos de la ficha. Sin claves."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    campos = [k for k in CAMPOS_CLIENTE if k not in ("no_corresponde",)]
    wb = Workbook()
    ws = wb.active
    ws.title = "Clientes"
    ws.append(["Cliente", "CUIT", *[CAMPOS_CLIENTE[k] for k in campos], "Clave ARCA (estado)"])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E78")
    for f in filas:
        dc = f["_dc"]
        vals = []
        for k in campos:
            v = dc.get(k) or ""
            if k == "encargado":
                v = nombres.get(v, v)
            elif k == "equipo":
                v = ", ".join(nombres.get(x.strip(), x.strip()) for x in str(v).split(",") if x.strip())
            vals.append(", ".join(map(str, v)) if isinstance(v, (list, tuple)) else str(v))
        ws.append([f.get("razon_social") or "", datos.cuit_fmt(f["cuit"]), *vals, f.get("clave") or ""])
    for i in range(1, ws.max_column + 1):
        ws.column_dimensions[get_column_letter(i)].width = 34 if i == 1 else 16 if i == 2 else 22
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = ws.dimensions
    b = BytesIO()
    wb.save(b)
    b.seek(0)
    usuarios.registrar(session["usuario"], "bajó el Excel de clientes", f"{len(filas)} clientes", _ip())
    return send_file(b, as_attachment=True, download_name=f"clientes_{date.today().isoformat()}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.route("/clientes/baja/<cuit>", methods=["GET", "POST"])
@requiere_login
def baja_cliente(cuit):
    if session.get("rol") != "admin":
        abort(403)
    info = _cliente_info(cuit)
    nombre = info.get("razon_social") or datos.cuit_fmt(cuit)
    if request.method == "POST":
        _controlar_csrf()
        if request.form.get("confirmo") != cuit:
            flash("Para dar de baja tenés que escribir el CUIT del cliente (sin guiones)", "error")
            return redirect(url_for("baja_cliente", cuit=cuit))
        try:
            claves.encolar_baja(cuit, nombre, session["usuario"])
        except claves.ErrorClaves as e:
            flash(str(e), "error")
            return redirect(url_for("listado_clientes"))
        usuarios.borrar_cliente(cuit, session["usuario"])
        flash(f"{nombre} dado de baja. El robot borra sus claves en unos minutos; lo que ya había bajado queda guardado aparte.", "ok")
        return redirect(url_for("listado_clientes"))
    return render_template("baja_cliente.html", c=info, nombre=nombre)


# ---------------------------------------------------------------- Revisiones diarias (Tomás, 25/11/2026)
@app.route("/revisiones", methods=["GET", "POST"])
@requiere_login
def revisiones_diarias():
    from . import revisiones as rv
    es_admin = session.get("rol") == "admin"
    con_rev = rv.usuarios_con_revisiones()
    quien = request.args.get("u") if _ve_todos() and request.args.get("u") else session["usuario"]
    if _ve_todos() and quien == session["usuario"] and session["usuario"] not in con_rev and con_rev:
        quien = con_rev[0]
    hoy = date.today()
    mes = _periodo_ok(request.args.get("mes")) or hoy.strftime("%Y-%m")
    if request.method == "POST":
        _controlar_csrf()
        if request.form.get("accion") == "usuarios" and es_admin:
            rv.fijar_usuarios([u for u in request.form.getlist("usuarios") if u in {x[0] for x in usuarios.listar()}])
            usuarios.registrar(session["usuario"], "usuarios con revisiones diarias", ", ".join(request.form.getlist("usuarios")), _ip())
            flash("Usuarios con revisiones diarias guardados", "ok")
        else:
            cuit, hecho = request.form.get("cuit", ""), request.form.get("hecho") == "1"
            if quien != session["usuario"] and not es_admin:
                abort(403)
            if rv.marcar(quien, mes, cuit, hecho, session["usuario"], request.form.get("nota", "").strip()):
                usuarios.registrar(session["usuario"], "revisión " + ("hecha" if hecho else "desmarcada"), f"{cuit} ({quien})", _ip())
        return redirect(url_for("revisiones_diarias", u=request.args.get("u", ""), mes=request.args.get("mes", "")))
    nombres = {c["cuit"]: c.get("razon_social") or "" for c in datos.lista_clientes()}
    filas = rv.plan(quien, mes) if quien in con_rev or not es_admin else []
    for f in filas:
        f["nombre"] = nombres.get(f["cuit"], "")
    hoy_iso = hoy.isoformat()
    atras = [f for f in filas if not f["hecho"] and f["dia"] < hoy_iso]
    de_hoy = [f for f in filas if f["dia"] == hoy_iso]
    proximos = [f for f in filas if f["dia"] > hoy_iso]
    hechos = [f for f in filas if f["hecho"] and f["dia"] < hoy_iso]
    us = usuarios.listar()
    resumen = []
    if es_admin:                                   # Tomás ve cómo viene cada uno (25/11/2026: sin mail, en pantalla)
        for u in con_rev:
            pl = rv.plan(u, hoy.strftime("%Y-%m"))
            resumen.append({"usuario": u, "nombre": next((x[1] or x[0] for x in us if x[0] == u), u), "total": len(pl),
                            "hechos": sum(1 for f in pl if f["hecho"]), "atrasados": len(rv.atrasados(u, hoy))})
    return render_template("revisiones.html", resumen=resumen, quien=quien, mes=mes, hoy=hoy, atras=atras, de_hoy=de_hoy, proximos=proximos,
                           hechos=hechos, total=len(filas), n_hechos=sum(1 for f in filas if f["hecho"]),
                           habiles=len(rv.dias_habiles(mes)), es_admin=es_admin, con_rev=con_rev,
                           usuarios_todos=[(u[0], u[1] or u[0]) for u in us if u[3]],
                           nombre_quien=next((u[1] or u[0] for u in us if u[0] == quien), quien))


# ---------------------------------------------------------------- Biblioteca de importables (Gaby, 25/11/2026)
def _periodo_ok(p):
    return p if re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", p or "") else None


def _periodo_flex(t):
    """17/12/2026 (Gaby): acepta AAAA-MM, MM/AAAA, DD/MM/AAAA o AAAA-MM-DD y devuelve AAAA-MM (None si no se entiende)."""
    t = (t or "").strip()
    m = (re.fullmatch(r"(20\d\d)-(\d{1,2})(?:-\d{1,2})?", t) or re.fullmatch(r"(?:\d{1,2}[/.-])?(\d{1,2})[/.-](20\d\d)", t))
    if not m:
        return None
    a, b = m.groups()
    anio, mes = (a, b) if len(a) == 4 else (b, a)
    return _periodo_ok(f"{anio}-{int(mes):02d}")


@app.route("/biblioteca")
@requiere_login
def biblioteca_general():
    from . import biblioteca as bib
    periodo = _periodo_ok(request.args.get("periodo")) or bib.periodo_anterior()
    enc, est, cond = request.args.get("enc", ""), request.args.get("estado", ""), request.args.get("cond", "")
    filas = bib.grilla(datos.lista_clientes(_solo()), periodo)
    nombres = {u[0]: (u[1] or u[0]) for u in usuarios.listar()}
    quienes = set()
    for f in filas:
        f["lleva"] = ({f["dc"].get("encargado") or ""} | {x.strip() for x in str(f["dc"].get("equipo") or "").split(",")}) - {""}
        quienes |= f["lleva"]
        c_ = (f["dc"].get("condicion_iva") or "").lower()
        f["cond"] = "monotributo" if "monotrib" in c_ else "inscripto" if "inscripto" in c_ else ""
    if enc:
        filas = [f for f in filas if not f["lleva"]] if enc == "-" else [f for f in filas if enc in f["lleva"]]
    if cond:
        filas = [f for f in filas if f["cond"] == cond]
    if est:
        filas = [f for f in filas if est in f["estados"].values()]
    cuenta = {k: sum(1 for f in filas for v in f["estados"].values() if v == k) for k in bib.ESTADOS}
    hoy = date.today()
    periodos = [(hoy.replace(day=1) - timedelta(days=1 + 28 * i)).strftime("%Y-%m") for i in range(13)]
    periodos = list(dict.fromkeys(periodos))
    return render_template("biblioteca.html", filas=filas, periodo=periodo, periodos=periodos, fuentes=bib.FUENTES,
                           estados=bib.ESTADOS, cuenta=cuenta, enc=enc, est=est, cond=cond, nombres=nombres,
                           quienes=sorted(quienes, key=lambda u: nombres.get(u, u).upper()))


@app.route("/cliente/<cuit>/cm05", methods=["GET", "POST"])
@requiere_login
def cm05_cliente(cuit):
    """Gaby 30/11/2026: papeles de trabajo del CM05 (distribución de ingresos y gastos por jurisdicción)."""
    from . import cm05
    info = _cliente_info(cuit)
    pcm = datos._leer(datos._ultimo(os.path.join(datos.DATOS, cuit, "padron_cm", "*.json"))) or {}
    sede = request.values.get("sede") or str(pcm.get("sede") or "")
    if request.args.get("plantilla"):
        return send_file(BytesIO(cm05.plantilla_balance(request.args.get("anio", ""))), as_attachment=True,
                         download_name=f"cm05_balance_{cuit}.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    if request.method == "POST":
        _controlar_csrf()
        fr, fb = request.files.get("resumen"), request.files.get("balance")
        try:
            if not fr or not fr.filename:
                raise ValueError("Falta el Resumen anual del período fiscal que genera SIFERE WEB")
            try:
                res = cm05.leer_resumen(fr.read())
            except ValueError:
                raise
            except Exception:
                raise ValueError("No pude abrir el resumen. Si es un .xls viejo, abrilo en Excel y guardalo como .xlsx")
            if res.get("cuit") and res["cuit"] != cuit:
                raise ValueError(f"El resumen es del CUIT {res['cuit']}, no de este cliente")
            res["cuit"] = res.get("cuit") or cuit
            bal = cm05.leer_balance(fb.read()) if fb and fb.filename else []
            if not bal:
                raise ValueError("Falta la planilla del balance con los importes (bajala con el botón de abajo y completala)")
            if sede not in cm05.JUR:
                raise ValueError("Elegí la jurisdicción sede (adonde van los gastos de estructura)")
            xl = cm05.generar(res, bal, sede, info.get("razon_social") or "")
            usuarios.registrar(session["usuario"], "CM05 papeles de trabajo", f"{cuit} {res.get('anio', '')}", _ip())
            return send_file(BytesIO(xl), as_attachment=True, download_name=f"CM05_{cuit}_{res.get('anio') or 'papeles'}.xlsx",
                             mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        except ValueError as e:
            flash(str(e), "error")
            return redirect(url_for("cm05_cliente", cuit=cuit, sede=sede))
    return render_template("cm05.html", c=info, sede=sede, jur=[(j, cm05.NOMBRE[j]) for j in cm05.JUR])


@app.route("/cliente/<cuit>/biblioteca", methods=["GET", "POST"])
@requiere_login
def biblioteca_cliente(cuit):
    from . import biblioteca as bib
    info = _cliente_info(cuit)
    dc = usuarios.datos_cliente(cuit) or {}
    if request.method == "POST":
        _controlar_csrf()
        nuevas = [f[0] for f in bib.FUENTES if request.form.get(f"f_{f[0]}") == "1"]
        antes = bib.elegidas(cuit, dc)
        d = {k: v for k, v in dc.items() if not k.startswith("_")}
        d["importables"] = nuevas
        usuarios.guardar_datos_cliente(cuit, d, session["usuario"])
        cambios = [("+" if f in nuevas else "−") + f for f in bib.NOMBRE if (f in nuevas) != (f in antes)]
        usuarios.registrar(session["usuario"], "importables del cliente", f"{cuit} {' '.join(cambios)}"[:300], _ip())
        flash("Fuentes de la biblioteca guardadas", "ok")
        return redirect(url_for("biblioteca_cliente", cuit=cuit))
    periodos = bib.periodos()                        # Gabriel (25/11/2026): siempre los 2 últimos meses, nunca más
    err = bib.errores_corrida(cuit)
    meses = []
    for p in periodos:
        fu = []
        for f in bib.FUENTES:
            e = bib.estado(cuit, p, f[0], dc, err)
            if e == "no":
                continue
            det = bib.detalle(cuit, p, f[0])
            fu.append({"id": f[0], "nombre": bib.NOMBRE[f[0]], "estado": e, "n": len(det), "archivos": bib.archivos(cuit, p, f[0]),
                       "importe": round(sum(x["Importe"] for x in det), 2), "totales": bib.totales(det)})
        meses.append({"periodo": p, "fuentes": fu, "saldos": bib.saldos_anteriores(cuit, p)})
    elegidas = bib.elegidas(cuit, dc)
    diag = [{"id": f, "nombre": bib.NOMBRE[f], "robot": bib.ROBOT_PEDIDO.get(f), **bib.diagnostico(cuit, f)}
            for f in ("arca_mr", "arba", "agip") if f in elegidas or bib.versiones_alguna(cuit, f)
            or os.path.exists(os.path.join(datos.DATOS, cuit, "biblioteca", "_diagnostico", f + ".json"))]
    capturas = sorted(glob.glob(os.path.join(datos.DATOS, cuit, "capturas", "*.png")), key=os.path.getmtime, reverse=True)[:12]
    capturas = [{"nombre": os.path.basename(x), "fecha": datetime.fromtimestamp(os.path.getmtime(x)).strftime("%d/%m %H:%M")}
                for x in capturas]
    return render_template("biblioteca_cliente.html", saldo_iibb=_saldo_iibb_org.comparar(cuit), c=info, meses=meses, fuentes=bib.FUENTES, elegidas=elegidas, diag=diag,
                           capturas=capturas, conciliaciones=bib.conciliaciones(cuit), guardados=bib.meses_guardados(cuit),
                           convenio=bib.convenio_meses(cuit), constancias=bib.constancias(cuit), texto_robot=bib.TEXTO_ROBOT,
                           por_defecto=not isinstance(dc.get("importables"), list), estados=bib.ESTADOS)


@app.route("/cliente/<cuit>/constancia/<archivo>")
@requiere_login
def constancia_inscripcion(cuit, archivo):
    """La constancia de inscripción que bajó el robot (Biblioteca), para verla o bajarla."""
    _cliente_info(cuit)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}\.(pdf|png|txt)", archivo):
        abort(404)
    ruta = os.path.join(datos.DATOS, cuit, "biblioteca", "constancia_arca", archivo)
    if not os.path.isfile(ruta):
        abort(404)
    usuarios.registrar(session["usuario"], "vio constancia de inscripción", f"{cuit} {archivo}", _ip())
    return send_file(ruta, download_name=f"constancia_{cuit}_{archivo}")


@app.route("/cliente/<cuit>/biblioteca/convenio_3_anios.xlsx")
@requiere_login
def biblioteca_convenio(cuit):
    from . import biblioteca as bib
    _cliente_info(cuit)
    usuarios.registrar(session["usuario"], "bajó Convenio 3 años", cuit, _ip())
    return send_file(BytesIO(bib.excel_convenio(cuit)), as_attachment=True, download_name=f"convenio_3_anios_{cuit}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.route("/cliente/<cuit>/biblioteca/<periodo>/<fuente>.xlsx")
@requiere_login
def biblioteca_excel(cuit, periodo, fuente):
    from . import biblioteca as bib
    info = _cliente_info(cuit)
    if not _periodo_ok(periodo) or fuente not in bib.NOMBRE:
        abort(404)
    usuarios.registrar(session["usuario"], "bajó importable", f"{cuit} {periodo} {fuente}", _ip())
    return send_file(BytesIO(bib.excel(cuit, info.get("razon_social") or cuit, periodo, [fuente])), as_attachment=True,
                     download_name=f"{periodo}_{fuente}_{cuit}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.route("/cliente/<cuit>/conciliacion/<tipo>/<nombre>")
@requiere_login
def biblioteca_conciliacion(cuit, tipo, nombre):
    """Excel de una conciliación guardada en el repositorio permanente (26/11/2026)."""
    from . import biblioteca as bib
    _cliente_info(cuit)
    if tipo not in bib.CONCILIACIONES or not re.fullmatch(r"\d{4}-\d{2}-\d{2}\.xlsx", nombre):
        abort(404)
    r = os.path.join(datos.DATOS, cuit, "biblioteca", "_conciliaciones", tipo, nombre)
    if not os.path.isfile(r):
        abort(404)
    usuarios.registrar(session["usuario"], "bajó conciliación", f"{cuit} {tipo} {nombre}", _ip())
    return send_file(r, as_attachment=True, download_name=f"conciliacion_{tipo}_{cuit}_{nombre}")


@app.route("/cliente/<cuit>/biblioteca/<periodo>/<fuente>/archivo/<nombre>")
@requiere_login
def biblioteca_archivo(cuit, periodo, fuente, nombre):
    """Archivo tal como lo bajó el organismo (TXT para importar, constancia en PDF), 25/11/2026."""
    from . import biblioteca as bib
    _cliente_info(cuit)
    if not _periodo_ok(periodo) or fuente not in bib.NOMBRE or nombre not in bib.archivos(cuit, periodo, fuente):
        abort(404)
    usuarios.registrar(session["usuario"], "bajó archivo de la biblioteca", f"{cuit} {periodo} {fuente} {nombre}", _ip())
    return send_file(os.path.join(datos.DATOS, cuit, "biblioteca", periodo, fuente, "archivos", nombre), as_attachment=True,
                     download_name=nombre)


@app.route("/cliente/<cuit>/biblioteca/<periodo>.zip")
@requiere_login
def biblioteca_zip(cuit, periodo):
    from . import biblioteca as bib
    info = _cliente_info(cuit)
    if not _periodo_ok(periodo):
        abort(404)
    dc = usuarios.datos_cliente(cuit) or {}
    usuarios.registrar(session["usuario"], "bajó importables del mes (zip)", f"{cuit} {periodo}", _ip())
    return send_file(BytesIO(bib.zip_mes(cuit, info.get("razon_social") or cuit, periodo, bib.elegidas(cuit, dc))),
                     as_attachment=True, download_name=f"importables_{cuit}_{periodo}.zip", mimetype="application/zip")


@app.route("/intercliente", methods=["GET", "POST"])
@requiere_admin
def intercliente():
    """Facturación entre clientes del estudio y comisión por gestión de negocios (solo administradores, 26/11/2026)."""
    from . import intercliente as ic
    desde = _periodo_flex(request.values.get("desde")) or ""
    hasta = _periodo_flex(request.values.get("hasta")) or ""
    malas = [t for t, v in ((request.values.get("desde"), desde), (request.values.get("hasta"), hasta)) if (t or "").strip() and not v]
    if malas:
        flash(f"No entendí la fecha {', '.join(malas)}: escribila como 01/2025 o 01/01/2025. No se filtró por esa fecha.", "error")
        if request.args.get("excel"):
            return redirect(url_for("intercliente", desde=desde or None, hasta=hasta or None,
                                    cliente=re.sub(r"\D", "", request.values.get("cliente") or "")[:11] or None))
    if desde and hasta and desde > hasta:
        desde, hasta = hasta, desde
    cliente = re.sub(r"\D", "", request.values.get("cliente") or "")[:11]
    if request.method == "POST":
        _controlar_csrf()
        c = ic.conf()
        visibles = set(request.form.getlist("par"))
        # 05/12/2026 (Gaby): porcentaje por renglón (cliente / negocio), y "a consultar" con nota para los dudosos
        malos = []
        for k in visibles:
            if f"pct:{k}" in request.form:
                t = (request.form.get(f"pct:{k}") or "").strip().replace("%", "").replace(",", ".")
                if not t:
                    c["porcentajes"].pop(k, None)
                else:
                    try:
                        c["porcentajes"][k] = max(0.0, min(100.0, float(t)))
                    except ValueError:
                        malos.append(request.form.get(f"pct:{k}"))
            if f"nota:{k}" in request.form:
                if k in request.form.getlist("consultar"):
                    c["consultar"][k] = (request.form.get(f"nota:{k}") or "").strip()[:300]
                else:
                    c["consultar"].pop(k, None)
        for k in [k for k in request.form if k.startswith("pctc:")]:     # porcentaje del cliente comprador
            cu = k[5:]
            if not re.fullmatch(r"\d{11}", cu):
                continue
            t = (request.form.get(k) or "").strip().replace("%", "").replace(",", ".")
            if not t:
                c["por_comprador"].pop(cu, None)
            else:
                try:
                    c["por_comprador"][cu] = max(0.0, min(100.0, float(t)))
                except ValueError:
                    malos.append(request.form.get(k))
        if malos:
            flash(f"Porcentaje que no es un número (no se guardó): {', '.join(malos[:5])}", "error")
        marcados = set(request.form.getlist("conocidos"))
        c["conocidos"] = sorted((set(c["conocidos"]) - visibles) | (marcados & visibles))
        # Exclusiones: del estudio (nosotros le facturamos) y mismo dueño (26/11/2026)
        for v in request.form.getlist("excluir"):
            k, _, que = v.partition(":")
            vend, _, comp = k.partition(">")
            if not (re.fullmatch(r"\d{11}", vend) and re.fullmatch(r"\d{11}", comp)):
                continue
            if que == "vendedor":
                c["propios"] = sorted(set(c["propios"]) | {vend})
            elif que == "comprador":
                c["propios"] = sorted(set(c["propios"]) | {comp})
            elif que == "grupo":
                c["grupos"] = ic.unir_grupo(c["grupos"], vend, comp)
        nuevo = re.sub(r"\D", "", request.form.get("agregar_propio") or "")
        if nuevo:
            if len(nuevo) == 11:
                c["propios"] = sorted(set(c["propios"]) | {nuevo})
            else:
                flash("El CUIT del estudio tiene que tener 11 números", "error")
        quitar = set(request.form.getlist("quitar_propio"))
        c["propios"] = [x for x in c["propios"] if x not in quitar]
        sacar = set(request.form.getlist("quitar_grupo"))
        c["grupos"] = [g for g in ([x for x in g if x not in sacar] for g in c["grupos"]) if len(g) > 1]
        ic.guardar_conf(c)
        usuarios.registrar(session["usuario"], "facturación entre clientes: marcas y porcentajes",
                           f"{len(c['porcentajes'])} con % · {len(c['consultar'])} a consultar · "
                           f"{len(c['conocidos'])} pares conocidos", _ip())
        flash("Guardado", "ok")
        return redirect(url_for("intercliente", desde=desde, hasta=hasta, cliente=cliente or None))
    if request.args.get("excel") == "comisiones":     # 18/12/2026 (Gaby, A3): por defecto, el mes anterior completo
        d_, h_ = (desde, hasta) if (desde or hasta) else (_ultimo_mes_cerrado(), _ultimo_mes_cerrado())
        usuarios.registrar(session["usuario"], "bajó el Excel de comisiones entre clientes", f"{d_}-{h_}", _ip())
        return send_file(BytesIO(ic.excel_comisiones(d_, h_, cliente)), as_attachment=True,
                         download_name=f"comisiones_entre_clientes_{d_}_{h_}.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    if request.args.get("excel"):
        usuarios.registrar(session["usuario"], "bajó facturación entre clientes", f"{desde}-{hasta}", _ip())
        return send_file(BytesIO(ic.excel(desde, hasta, cliente)), as_attachment=True,
                         download_name=f"facturacion_entre_clientes_{cliente + '_' if cliente else ''}{date.today().isoformat()}.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    nom = next((x.get("razon_social") or x["cuit"] for x in datos.lista_clientes() if x["cuit"] == cliente), "") if cliente else ""
    return render_template("intercliente.html", r=ic.resumen(desde, hasta, cliente), desde=desde, hasta=hasta,
                           cliente=cliente, nombre_cliente=nom)


@app.route("/mas")
@requiere_login
def mas():
    return render_template("mas.html", encargado_de_alguno=not _ve_todos() and any(_puede_mono(c) for c in (_solo() or ())))


# ---------------------------------------------------------------- asientos contables (pedido de Gaby 18-19/11/2026)
@app.route("/asientos")
@requiere_login
def asientos_inicio():
    return redirect(url_for("pantalla_asientos", tipo="sueldos", **({"cuit": request.args["cuit"]} if request.args.get("cuit") else {})))


def _cliente_asientos():
    clientes = datos.lista_clientes(_solo())
    cuit = request.values.get("cuit", "")
    if cuit and (not datos.CUIT_RE.match(cuit) or not _puede(cuit)):
        abort(403)
    return clientes, cuit, next((c for c in clientes if c["cuit"] == cuit), {"cuit": cuit, "razon_social": ""})


@app.route("/asientos/<tipo>", methods=["GET", "POST"])
@requiere_login
def pantalla_asientos(tipo):
    if tipo not in asientos.TIPOS:
        abort(404)
    clientes, cuit, info = _cliente_asientos()
    puede = bool(cuit) and asientos.puede_revisar(cuit, session["usuario"], "admin" if _ve_todos() else session.get("rol", ""))
    if request.method == "POST":
        _controlar_csrf()
        if not cuit:
            abort(400)
        if not puede:
            abort(403)
        if tipo == "sueldos" and request.form.get("accion") == "f931_manual":
            per = request.form.get("periodo", "")
            if not re.fullmatch(r"\d{4}-\d{2}", per):
                abort(400)
            def _imp(k):
                v = (request.form.get(k) or "").strip().replace("$", "").replace(" ", "")
                if not v:
                    return None
                v = v.replace(".", "").replace(",", ".") if "," in v else v
                try:
                    return round(max(0.0, float(v)), 2)
                except ValueError:
                    return None
            rem = _imp("remuneracion")
            if request.form.get("borrar") == "1":
                rem = None
            elif rem is None:
                flash("Cargá la remuneración (número, ej. 800.000,00)", "error")
                return redirect(url_for("pantalla_asientos", tipo=tipo, cuit=cuit))
            asientos.guardar_f931_manual(cuit, per, rem, _imp("cargas"), _imp("aportes"), request.form.get("nota", ""),
                                         session["usuario"])
            usuarios.registrar(session["usuario"], "F.931 completado a mano" if rem is not None else "F.931 manual borrado",
                               f"{cuit} {per}", _ip())
            flash(f"F.931 {per[5:]}/{per[:4]}: " + ("guardado" if rem is not None else "carga manual borrada"), "ok")
        elif tipo == "cuentas":
            vals = {k[7:]: v for k, v in request.form.items() if k.startswith("cuenta_")}
            n = asientos.guardar_cuentas(cuit, vals, session["usuario"])
            usuarios.registrar(session["usuario"], "asientos: cuentas", cuit, _ip())
            flash(f"Equivalencias guardadas ({n} cuentas asignadas).", "ok")
        else:
            clave = request.form.get("clave", "")
            if not re.fullmatch(r"(sueldos|iibb|pagos):[\w\-: .,/()áéíóúñÁÉÍÓÚÑ]{1,120}", clave):
                abort(400)
            asientos.marcar_revisado(clave, cuit, request.form.get("marcar") == "1", request.form.get("nota", ""),
                                     session["usuario"], session.get("nombre", ""))
            usuarios.registrar(session["usuario"], "asientos: revisión", f"{cuit} {clave}", _ip())
        return redirect(url_for("pantalla_asientos", tipo=tipo, cuit=cuit, ver=request.args.get("ver", "")))
    lista, conceptos, ver = [], [], request.args.get("ver", "")
    if cuit:
        usuarios.registrar(session["usuario"], f"asientos {tipo}", cuit, _ip())
        if tipo == "cuentas":
            conceptos = asientos.conceptos_usados(cuit)
        else:
            lista = asientos.armar(cuit, tipo)
            if ver == "pendientes":
                lista = [a for a in lista if a["estado"] == "desbalanceado"]
            lista = list(reversed(lista))[:60]
    pend = asientos.f931_pendientes(cuit) if cuit and tipo == "sueldos" else []
    manual = asientos.f931_manual(cuit) if cuit and tipo == "sueldos" else {}
    return render_template("asientos.html", tipo=tipo, tipos=asientos.TIPOS, clientes=clientes, cuit=cuit, c=info,
                           lista=lista, conceptos=conceptos, puede=puede, ver=ver, pend=pend, manual=manual)


@app.route("/asientos/<tipo>/excel")
@requiere_login
def asientos_excel(tipo):
    if tipo not in asientos.ARMADORES:
        abort(404)
    _, cuit, info = _cliente_asientos()
    if not cuit:
        abort(400)
    lista = asientos.armar(cuit, tipo)
    usuarios.registrar(session["usuario"], f"asientos {tipo} excel", cuit, _ip())
    return send_file(asientos.excel(cuit, info.get("razon_social", ""), tipo, lista), as_attachment=True,
                     download_name=f"asientos_{tipo}_{cuit}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.route("/cliente/<cuit>/nota", methods=["POST"])
@requiere_login
def nueva_nota(cuit):
    _controlar_csrf()
    _cliente_info(cuit)
    texto = request.form.get("texto", "").strip()
    if texto:
        usuarios.agregar_nota(cuit, session["usuario"], session["nombre"], texto)
        usuarios.registrar(session["usuario"], "nota", cuit, _ip())
    return redirect(url_for("cliente_seccion", cuit=cuit, seccion="notas"))


@app.route("/nota/<int:id_>/borrar", methods=["POST"])
@requiere_login
def borrar_nota(id_):
    _controlar_csrf()
    usuarios.borrar_nota(id_, session["usuario"], session.get("rol") == "admin")
    return redirect(request.form.get("volver") or url_for("inicio"))


@app.route("/notas")
@requiere_login
def todas_las_notas():
    nombres = {c["cuit"]: c.get("razon_social") or "" for c in datos.lista_clientes()}
    return render_template("notas.html", notas=[n for n in usuarios.notas(n=300) if _puede(n.get("cuit") if isinstance(n, dict) else n[1])],
                           nombres=nombres)


@app.route("/sugerencias", methods=["GET", "POST"])
@requiere_login
def sugerencias():
    if request.method == "POST":
        _controlar_csrf()
        if request.form.get("accion") == "responder" and session.get("rol") == "admin":
            usuarios.responder_sugerencia(int(request.form["id"]), request.form.get("estado", "Nueva"),
                                          request.form.get("respuesta", ""))
        elif request.form.get("accion") == "pendiente_sistema" and session.get("rol") == "admin":
            usuarios.marcar_pendiente(request.form.get("id", ""), request.form.get("hecho") == "1", session["usuario"])
            return redirect(url_for("sugerencias") + "#pendientes")
        elif request.form.get("accion") == "pendientes" and session.get("rol") == "admin":
            # 13/12/2026 (Gaby): pendientes internos del sistema, uno por renglón; solo los ven los administradores
            n = 0
            for linea in request.form.get("texto", "").splitlines():
                linea = linea.strip(" -•\t")
                if len(linea) > 3:
                    usuarios.agregar_sugerencia(session["usuario"], session["nombre"], PENDIENTE_INTERNO, linea)
                    n += 1
            usuarios.registrar(session["usuario"], "pendientes internos", str(n), _ip())
            flash(f"{n} pendiente(s) cargado(s).", "ok")
        else:
            texto = request.form.get("texto", "").strip()
            tipo = request.form.get("tipo", "Idea")
            if tipo == PENDIENTE_INTERNO and session.get("rol") != "admin":
                tipo = "Idea"
            if texto:
                usuarios.agregar_sugerencia(session["usuario"], session["nombre"], tipo, texto)
                usuarios.registrar(session["usuario"], "sugerencia", texto[:60], _ip())
                flash("¡Gracias! Quedó registrada.", "ok")
        return redirect(url_for("sugerencias"))
    filas = usuarios.sugerencias()
    es_admin = session.get("rol") == "admin"
    internos = [x for x in filas if x["tipo"] == PENDIENTE_INTERNO] if es_admin else []
    return render_template("sugerencias.html", filas=[x for x in filas if x["tipo"] != PENDIENTE_INTERNO], internos=internos,
                           PENDIENTE_INTERNO=PENDIENTE_INTERNO, sistema=usuarios.pendientes_sistema() if es_admin else [])


PENDIENTE_INTERNO = "Pendiente interno"      # 13/12/2026: solo administradores


@app.route("/informe/<path:ruta>")
@requiere_login
def bajar_informe(ruta):
    archivo = datos.ruta_informe_segura(ruta)
    if not archivo:
        abort(404)
    m = re.search(r"(?<!\d)(\d{11})(?!\d)", os.path.basename(archivo))
    if _solo() is not None and not (m and _puede(m[1])):
        abort(403)
    usuarios.registrar(session["usuario"], "descarga informe", ruta, _ip())
    return send_file(archivo, as_attachment=True, download_name=os.path.basename(archivo))


@app.route("/agenda")
@requiere_login
def agenda():
    dias = min(max(int(request.args.get("dias", 15) or 15), 1), 60)
    return render_template("agenda.html", filas=datos.agenda(dias, _solo()), dias=dias)


@app.route("/robots/completar_jurisdicciones", methods=["POST"])
@requiere_login
def completar_jurisdicciones():
    """Gaby 09/12/2026: a los que piden clave de AGIP o ARBA y no tienen jurisdicciones en la ficha, bajarles ahora el
    Padrón Web de COMARB (constancia: jurisdicciones) y el Sistema Registral (constancia de ARCA: domicilio, régimen)."""
    _controlar_csrf()
    if not _ve_todos():
        abort(403)
    cuits = sorted({f["cuit"] for f in datos.fallas_todos(_solo()) if datos.grupo_falla(f) == "sin_clave"
                    and not ((usuarios.datos_cliente(f["cuit"]) or {}).get("jurisdicciones_iibb") or "").strip()})
    pares = [(c, "padron_cm") for c in cuits]           # primero el Padrón Web de todos (tope de 300 pedidos)
    # 11/12/2026 (Gaby): a los de Convenio sin jurisdicciones, también la última DDJJ de SIFERE (el detalle por
    # jurisdicción 901, 902… dice dónde liquida); a los que no son de Convenio no, porque no tienen SIFERE
    pares += [(c, "sifere") for c in cuits
              if "convenio" in str((usuarios.datos_cliente(c) or {}).get("regimen_iibb") or "").lower()]
    pares += [(c, "sistema_registral") for c in cuits]
    try:
        n, s = pedidos.reintentar(pares, session["usuario"])
        usuarios.registrar(session["usuario"], f"completar jurisdicciones: {n} pedidos", "", _ip())
        flash(f"Se bajan el Padrón Web y la constancia de {len(cuits)} cliente(s) sin jurisdicciones ({n} pedidos). "
              "A medida que terminan, los que no tributan en CABA o en Buenos Aires salen solos de la lista.", "ok")
    except pedidos.ErrorPedido as e:
        flash(str(e), "error")
    return redirect(url_for("robots") + "#corregir")


@app.route("/robots/faltan_claves.xlsx")
@requiere_login
def excel_faltan_claves():
    """Gaby 08/12/2026: los que piden clave de AGIP o ARBA, con domicilio, provincia, condición impositiva, si es
    Convenio y qué jurisdicciones, y una observación (para decidir cargar la clave o marcar «No corresponde»)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    enc = usuarios.encargados()
    nombres = {u[0]: (u[1] or u[0]) for u in usuarios.listar()}
    por = {}
    for f in datos.fallas_todos(_solo()):
        if datos.grupo_falla(f) != "sin_clave":
            continue
        x = por.setdefault(f["cuit"], {"razon": f["razon_social"], "agip": False, "arba": False})
        x["agip" if re.search(r"agip|ciudad", f["nombre"] + f["texto"], re.I) else "arba"] = True
    wb = Workbook()
    ws = wb.active
    ws.title = "Faltan claves AGIP-ARBA"
    cab = ["Cliente", "CUIT", "Encargado", "Domicilio fiscal", "Localidad", "Provincia", "Condición IVA", "Régimen IIBB",
           "Convenio Multilateral", "Jurisdicciones IIBB", "Falta Clave Ciudad (AGIP)", "Falta CIT (ARBA)", "Observación"]
    ws.append(cab)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E78")
        c.alignment = Alignment(wrap_text=True, vertical="top")
    for cuit, x in sorted(por.items(), key=lambda kv: (kv[1]["razon"] or "").lower()):
        d = usuarios.datos_cliente(cuit) or {}
        reg = datos.registral(cuit)
        doms = reg.get("domicilios") or []
        dom = next((o for o in doms if re.search(r"fiscal", o.get("tipo") or "", re.I)), doms[0] if doms else {}) or {}
        prov = dom.get("provincia") or ""
        cond = d.get("condicion_iva") or (reg.get("ficha") or {}).get("condicion_iva") or ""
        rimp = d.get("regimen_iibb") or ""
        jur = d.get("jurisdicciones_iibb") or ""
        cm = "Sí" if re.search(r"convenio", rimp, re.I) else ("No" if rimp else "")
        obs = []
        if not rimp and not jur:
            obs.append("sin régimen ni jurisdicciones de IIBB en la ficha (falta leer el Sistema Registral / Padrón Web)")
        elif not jur:
            obs.append("régimen cargado pero sin jurisdicciones")
        if x["agip"] and jur and not re.search(r"CABA|Capital|Ciudad", jur, re.I):
            obs.append("no tributa en CABA según la ficha: AGIP no correspondería (marcar «No corresponde»)")
        if x["arba"] and jur and not re.search(r"Buenos Aires|PBA|902", jur.replace("CABA", ""), re.I):
            obs.append("no tributa en Buenos Aires según la ficha: ARBA no correspondería")
        if re.search(r"monotrib", cond, re.I):
            obs.append("monotributista: revisar si está en el régimen simplificado de IIBB")
        if re.search(r"exent", cond, re.I):
            obs.append("exento en IVA: revisar si está exento también en IIBB")
        if not dom:
            obs.append("sin domicilio leído")
        elif rimp and not cm == "Sí" and prov and x["agip"] and not re.search(r"capital|ciudad|caba", prov, re.I):
            obs.append(f"local con domicilio en {prov.title()}: revisar si corresponde AGIP")
        ws.append([x["razon"], datos.cuit_fmt(cuit), nombres.get(enc.get(cuit, ""), enc.get(cuit, "")), dom.get("direccion", ""),
                   dom.get("localidad", ""), prov.title(), cond, rimp, cm, jur, "Sí" if x["agip"] else "", "Sí" if x["arba"] else "",
                   "; ".join(obs)])
    for i, w in enumerate((32, 15, 16, 36, 18, 16, 20, 20, 11, 34, 12, 12, 70), 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    # 09/12/2026 (Gaby: "hay más que CABA y Provincia"): todas las jurisdicciones de IIBB de todos los clientes, para
    # decidir qué provincia enseñarle primero al robot (cuántos clientes tributan en cada una)
    porj = {}
    for cuit in {c["cuit"] for c in datos.lista_clientes(_solo())}:
        d = usuarios.datos_cliente(cuit) or {}
        for j in [x.strip() for x in str(d.get("jurisdicciones_iibb") or "").split(",") if x.strip()]:
            porj.setdefault(j, []).append(cuit)
    wj = wb.create_sheet("Jurisdicciones IIBB")
    wj.append(["Jurisdicción", "Clientes", "Clave que maneja el sistema", "Clientes (CUIT)"])
    for c in wj[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E78")
    for j, cs in sorted(porj.items(), key=lambda kv: -len(kv[1])):
        wj.append([j, len(cs), "Sí (AGIP)" if j == "CABA" else "Sí (ARBA)" if j == "Buenos Aires" else "No (a enseñar)",
                   ", ".join(datos.cuit_fmt(c) for c in sorted(cs))])
    for i, w in enumerate((26, 10, 22, 120), 1):
        wj.column_dimensions[get_column_letter(i)].width = w
    wj.freeze_panes = "A2"
    b = BytesIO()
    wb.save(b)
    b.seek(0)
    return send_file(b, as_attachment=True, download_name=f"faltan_claves_agip_arba_{date.today().isoformat()}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.route("/robots/para_corregir.xlsx")
@requiere_login
def excel_para_corregir():
    """Gaby 29/11/2026: la lista "Para corregir" en Excel (los clientes que ve el usuario)."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    enc = usuarios.encargados()
    nombres = {u[0]: (u[1] or u[0]) for u in usuarios.listar()}
    grupos = dict(datos.GRUPOS_FALLA)
    wb = Workbook()
    ws = wb.active
    ws.title = "Para corregir"
    ws.append(["Cliente", "CUIT", "Encargado", "Régimen IIBB", "Jurisdicciones IIBB", "Grupo", "Qué", "Fecha", "Problema",
               "Qué hacer"])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E78")
    todas = datos.fallas_todos(_solo())
    for f in todas:
        d = usuarios.datos_cliente(f["cuit"]) or {}
        ws.append([f["razon_social"], datos.cuit_fmt(f["cuit"]), nombres.get(enc.get(f["cuit"], ""), enc.get(f["cuit"], "")),
                   d.get("regimen_iibb") or "", d.get("jurisdicciones_iibb") or "", grupos.get(f["grupo"], f["grupo"]),
                   f["nombre"], (f.get("fecha") or "")[:10], f["texto"], f["que_hacer"]])
    for i, w in enumerate((32, 15, 16, 20, 24, 30, 20, 11, 70, 50), 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    wc = wb.create_sheet("Por causa", 0)                # 30/11/2026: primero el resumen por causa
    wc.append(["Clientes", "Grupo", "Qué", "Causa", "Quién lo resuelve", "Qué hacer", "Clientes con esta causa"])
    for c in wc[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E78")
    for c in datos.causas_fallas(todas):
        wc.append([c["n"], grupos.get(c["grupo"], c["grupo"]), c["nombre"], c["causa"], c["quien"], c["que_hacer"],
                   ", ".join(x["razon_social"] or datos.cuit_fmt(x["cuit"]) for x in c["clientes"])])
    for i, w in enumerate((9, 30, 20, 70, 45, 45, 90), 1):
        wc.column_dimensions[get_column_letter(i)].width = w
    wc.freeze_panes = "A2"
    wc.auto_filter.ref = wc.dimensions
    b = BytesIO()
    wb.save(b)
    b.seek(0)
    return send_file(b, as_attachment=True, download_name=f"para_corregir_{date.today().isoformat()}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.route("/robots/no_corresponde_varios", methods=["POST"])
@requiere_login
def no_corresponde_varios():
    datos._FALLAS_CACHE.clear()                       # que Robots muestre la marca al instante
    """Gaby 29/11/2026: marcar 'no corresponde' (AGIP / ARBA) de a muchos clientes desde 'Para corregir'."""
    _controlar_csrf()
    n = 0
    for v in request.form.getlist("marca")[:500]:
        cuit, _, org = v.partition(":")
        if not datos.CUIT_RE.match(cuit) or org not in ORGANISMOS_OPCIONALES or not _puede(cuit):
            continue
        d = {k: x for k, x in (usuarios.datos_cliente(cuit) or {}).items() if not k.startswith("_")}
        actual = [x for x in (d.get("no_corresponde") or "").split(", ") if x]
        if org not in actual:
            actual.append(org)
            d["no_corresponde"] = ", ".join(sorted(actual))
            usuarios.guardar_datos_cliente(cuit, d, session["usuario"])
            usuarios.registrar(session["usuario"], f"{org} no corresponde", cuit, _ip())
            n += 1
    flash(f"Marcados {n} como 'no corresponde'", "ok")
    return redirect(url_for("robots") + "#corregir")


@app.route("/robots/cruce-apoc.xlsx")
@requiere_login
def excel_cruce_apoc():
    """Excel general del cruce APOC de 5 años (lo arma el robot en cada tanda nocturna). Solo administradores."""
    if not _ve_todos():
        abort(403)
    ruta = os.path.join(datos.PUBLICO, "cruce_apoc", "cruce_apoc_5_anios.xlsx")
    if not os.path.exists(ruta):
        abort(404)
    usuarios.registrar(session["usuario"], "bajó el cruce APOC de 5 años", "", _ip())
    return send_file(ruta, as_attachment=True, download_name=f"cruce_apoc_5_anios_{datetime.now():%Y-%m-%d}.xlsx")


@app.route("/robots/en-curso.json")
@requiere_login
def robots_en_curso_json():
    """Gaby 08/12/2026: la barra de arriba (corridas y pedidos en curso, hora estimada de fin); se consulta cada minuto."""
    e = pedidos.estimacion()
    if not _ve_todos():
        e["corriendo"] = [x for x in e["corriendo"] if _puede(x["cuit"])]
    for x in e["corriendo"]:
        x.pop("cuit", None)
    return e


@app.route("/robots/bandeja", methods=["POST"])
@requiere_login
def robots_bandeja():
    """Pausar / reanudar los pedidos de corrida en espera (08/12/2026). Solo administradores y supervisores."""
    _controlar_csrf()
    if not _ve_todos():
        abort(403)
    if request.form.get("accion") == "pausar":
        n = pedidos.pausar_bandeja()
        flash(f"Pausados {n} pedido(s): quedan apartados (no se pierden). El que está corriendo termina y después se libera el servidor.", "ok")
    elif request.form.get("accion") == "reanudar":
        n = pedidos.reanudar_bandeja()
        flash(f"Reanudados {n} pedido(s): vuelven a la bandeja en el mismo orden.", "ok")
    usuarios.registrar(session["usuario"], f"bandeja: {request.form.get('accion')}", "", _ip())
    return redirect(url_for("robots") + "#pedidos")


@app.route("/robots/reintentar", methods=["POST"])
@requiere_login
def reintentar_causa():
    """Gaby 08/12/2026: vuelve a correr ahora (por pedidos) la parte que falló, para todos los clientes de una causa."""
    _controlar_csrf()
    if not _ve_todos():
        abort(403)
    pares = []
    for v in request.form.getlist("par")[:pedidos.MAX_REINTENTO]:
        cuit, _, parte = v.partition(":")
        if datos.CUIT_RE.match(cuit) and _puede(cuit):
            pares.append((cuit, parte))
    try:
        n, s = pedidos.reintentar(pares, session["usuario"])
        usuarios.registrar(session["usuario"], f"reintentar {n} desde Para corregir", "", _ip())
        flash(f"Se reintentan {n} cliente(s): van por la bandeja de pedidos, de a uno (mirá «Pedidos desde la web»)."
              + (f" {s} ya estaban en la bandeja o no se pueden reintentar solos." if s else ""), "ok")
    except pedidos.ErrorPedido as e:
        flash(str(e), "error")
    return redirect(url_for("robots") + "#corregir")


@app.route("/robots")
@requiere_login
def robots():
    ok_ = lambda x: _puede(str(x.get("cuit") or ""))
    fallas = datos.fallas_todos(_solo())
    return render_template("robots.html", grupos_falla=datos.GRUPOS_FALLA,
                           cuenta_grupos={g: sum(1 for f in fallas if f["grupo"] == g) for g, _ in datos.GRUPOS_FALLA},
                           filas=[x for x in datos.ultimas_corridas() if ok_(x)],
                           pend=[x for x in pedidos.pendientes() if ok_(x)],
                           estado=[x for x in pedidos.estado() if ok_(x)], nombres=pedidos.ROBOTS,
                           en_curso=_en_curso_visible(), fallas=fallas, causas=datos.causas_fallas(fallas),
                           robot_de_parte=pedidos.ROBOT_DE_PARTE, ve_todos=_ve_todos(), pausados=pedidos.pausados(),
                           cruce_apoc=datos._leer(os.path.join(datos.PUBLICO, "cruce_apoc", "estado.json")),
                           sin_jur=len(_sj := {f["cuit"]: f.get("razon_social") or f["cuit"] for f in fallas if f["grupo"] == "sin_clave"
                                        and not str((usuarios.datos_cliente(f["cuit"]) or {}).get("jurisdicciones_iibb") or "").strip()}),
                           sin_jur_motivos=_motivos_sin_jur(_sj),
                           programadas=datos.corridas_programadas() if session.get("rol") == "admin" else None)


def _motivos_sin_jur(sj: dict) -> list:
    """11/12/2026: los clientes sin jurisdicciones de IIBB agrupados por el motivo, para saber qué falta."""
    g: dict = {}
    for c, n in sj.items():
        try:
            m = datos.motivo_sin_jurisdicciones(c)
        except Exception:
            m = "no se pudo revisar"
        g.setdefault(m, []).append({"cuit": c, "razon_social": n})
    return sorted(g.items(), key=lambda x: -len(x[1]))


def _en_curso_visible():
    d = datos.corrida_en_curso()
    if d and d.get("cuit") and not _puede(str(d["cuit"])):
        d["cuit"] = ""                               # el CUIT de un cliente ajeno no se muestra
    return d


# ---------------------------------------------------------------- monotributistas de los clientes (29/11/2026)
def _periodo_mes(v: str | None) -> str:
    return v if v and re.fullmatch(r"\d{4}-\d{2}", v) else (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")


def _puede_mono(cuit: str) -> bool:
    """Monotributistas de clientes (29/11/2026): admin, supervisor (Daniela) y el encargado de ese cliente (Marina)."""
    return _ve_todos() or (usuarios.datos_cliente(cuit) or {}).get("encargado") == session.get("usuario")


@app.route("/monotributistas")
@requiere_login
def lista_monotributistas():
    from . import monotributistas as mt
    per = _periodo_mes(request.args.get("mes"))
    nombres_cli = {c["cuit"]: c.get("razon_social") or "" for c in datos.lista_clientes(_solo())}
    filas = []
    for e in mt.empresas():
        if e not in nombres_cli or not _puede_mono(e):
            continue
        ctl = mt.control(e, per)
        filas.append({"cuit": e, "razon_social": nombres_cli[e], "cantidad": len(ctl),
                      "avisos": sum(1 for x in ctl if x["aviso"]), "cargados": sum(1 for x in ctl if x["total"])})
    return render_template("monotributistas_lista.html", filas=filas, per=per, cat=mt.categorias(),
                           clientes=sorted(((k, v) for k, v in nombres_cli.items() if _puede_mono(k)), key=lambda x: (x[1] or x[0]).upper()))


@app.route("/monotributistas/categorias", methods=["GET", "POST"])
@requiere_login
def categorias_monotributo():
    from . import monotributistas as mt
    if request.method == "POST":
        _controlar_csrf()
        if session.get("rol") != "admin":
            abort(403)
        try:
            mt.guardar_categorias(request.form.get("vigencia", ""), {k: mt._num(request.form.get(f"tope_{k}")) for k in mt.ORDEN})
            usuarios.registrar(session["usuario"], "tabla de categorías del monotributo", request.form.get("vigencia", ""), _ip())
            flash("Tabla de categorías guardada", "ok")
        except ValueError as e:
            flash(str(e), "error")
        return redirect(url_for("categorias_monotributo"))
    return render_template("monotributo_categorias.html", cat=mt.categorias(), orden=mt.ORDEN, es_admin=session.get("rol") == "admin")


@app.route("/cliente/<cuit>/monotributistas", methods=["GET", "POST"])
@requiere_login
def monotributistas_cliente(cuit):
    from . import monotributistas as mt
    info = _cliente_info(cuit)
    if not _puede_mono(cuit):
        abort(403)
    per = _periodo_mes(request.values.get("mes"))
    if request.method == "POST":
        _controlar_csrf()
        acc = request.form.get("accion", "")
        if acc == "alta":
            err = mt.alta(cuit, request.form.get("nombre", ""), request.form.get("cuit_m", ""), request.form.get("puesto", ""),
                          request.form.get("categoria", ""), request.form.get("actividad", ""))
            flash(err or "Monotributista guardado", "error" if err else "ok")
        elif acc == "baja":
            mt.baja(cuit, request.form.get("cuit_m", ""))
            flash("Monotributista quitado", "ok")
        elif acc == "mes":
            mt.guardar_mes(cuit, per, request.form.get("cuit_m", ""), request.form.get("jefe"), request.form.get("terceros", ""),
                           request.form.get("cf"), request.form.get("concepto_jefe", ""))
            flash("Guardado", "ok")
        elif acc == "importar":
            f = request.files.get("archivo")
            try:
                r = mt.importar_excel(cuit, f.read() if f else b"", int(request.form.get("anio") or 0) or None)
                flash(f"Importado: {r['altas']} monotributista(s) nuevo(s)"
                      + (f", {r['meses']} con lo de {r['periodo']}" if r["meses"] else "")
                      + (f", {r['receptores']} empresa(s) para facturas por la diferencia" if r["receptores"] else ""), "ok")
                if r["periodo"]:
                    per = r["periodo"]
            except Exception as e:  # noqa: BLE001
                flash(f"No pude leer la planilla: {e}", "error")
        elif acc == "completar_cf":
            n = mt.completar_cf(cuit, per, request.form.get("cuit_m", ""))
            flash(f"Agregado a consumidor final: $ {n:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") if n
                  else "No falta nada para llegar al tope del mes", "ok")
        elif acc == "recategorizar":
            d = mt.datos(cuit)
            nueva = request.form.get("categoria", "")
            for m in d["monotributistas"]:
                if m["cuit"] == request.form.get("cuit_m") and nueva in mt.ORDEN:
                    m["categoria"] = nueva
            mt.guardar(cuit, d)
            flash(f"Categoría cambiada a {nueva} (recordá hacer la recategorización en ARCA)", "ok")
        elif acc == "pegar":
            n = mt.pegar_pagos(cuit, per, request.form.get("texto", ""))
            flash(f"Cargado lo pagado por la empresa a {n} monotributista(s)", "ok" if n else "error")
        usuarios.registrar(session["usuario"], f"monotributistas: {acc}", cuit, _ip())
        return redirect(url_for("monotributistas_cliente", cuit=cuit, mes=per))
    if request.args.get("excel"):
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        wb = Workbook()
        ws = wb.active
        ws.title = f"Facturas {per}"
        ws.append(["Monotributista", "CUIT monotributista", "Receptor", "CUIT receptor", "Concepto", "Importe"])
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1F4E78")
        for f in mt.facturas(cuit, per, info.get("razon_social") or ""):
            ws.append([f["monotributista"], f["cuit_monotributista"], f["receptor"], f["cuit_receptor"], f["concepto"], f["importe"]])
        ws2 = wb.create_sheet("Control de topes")
        ws2.append(["Monotributista", "CUIT", "Categoría", "Total del mes", "Tope mensual", "Margen", "Acumulado registrado",
                    "Meses registrados", "Tope anual", "Categoría que corresponde", "Aviso"])
        for c in ws2[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1F4E78")
        for x in mt.control(cuit, per):
            ws2.append([x["nombre"], x["cuit"], x["categoria"], x["total"], x["tope_mensual"], x["margen"], x["acumulado"],
                        x["meses_registrados"], x["tope_anual"], x["corresponde"] or "fuera del monotributo", x["aviso"]])
        for w in (ws, ws2):
            for col in "ABCDEFGHIJK":
                w.column_dimensions[col].width = 22
        b = BytesIO()
        wb.save(b)
        b.seek(0)
        return send_file(b, as_attachment=True, download_name=f"monotributistas_{cuit}_{per}.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    en_boveda = {x["cuit"] for x in datos.lista_clientes(None)}
    return render_template("monotributistas_cliente.html", c=info, per=per, filas=mt.control(cuit, per), cat=mt.categorias(),
                           en_boveda=en_boveda, receptores=mt.datos(cuit).get("receptores") or [],
                           orden=mt.ORDEN, total_facturas=sum(f["importe"] for f in mt.facturas(cuit, per)))


# ---------------------------------------------------------------- mails personalizados a clientes (28/11/2026)
@app.route("/mensajes", methods=["GET", "POST"])
@requiere_login
def bandeja_mensajes():
    from . import mensajes as ms
    rol = session.get("rol", "")
    if request.method == "POST":
        _controlar_csrf()
        acc, id_ = request.form.get("accion", ""), request.form.get("id", "")
        x = next((b for b in ms.borradores() if b["id"] == id_), None)
        if acc in ("enviar", "no_enviar", "guardar") and (not x or not _puede(x["cuit"])):
            abort(403)
        if acc == "guardar":
            ms.editar(id_, request.form.get("asunto", ""), request.form.get("texto", ""), session["usuario"])
            flash("Borrador guardado", "ok")
        elif acc in ("enviar", "no_enviar"):
            if acc == "enviar" and (request.form.get("texto") or "").strip():
                ms.editar(id_, request.form.get("asunto", ""), request.form.get("texto", ""), session["usuario"])
            try:
                r = ms.decidir(id_, acc == "enviar", session["usuario"], es_admin=rol == "admin", rol=rol)
            except Exception as e:
                r = f"No se pudo: {e}"
            usuarios.registrar(session["usuario"], f"mail al cliente: {acc}", f"{(x or {}).get('cuit')} {(x or {}).get('tipo')}", _ip())
            flash("Aprobado: sale en horario de oficina" if r == "OK" and acc == "enviar" else "Descartado" if r == "OK" else r,
                  "ok" if r == "OK" else "error")
        elif acc == "generar" and _ve_todos():
            tipo = request.form.get("tipo", "")
            n = ms.generar(tipo, [c["cuit"] for c in datos.lista_clientes(None)]) if tipo in ms.TIPOS else 0
            flash(f"{n} borrador(es) nuevo(s) de '{ms.TIPOS.get(tipo, tipo)}'", "ok")
        return redirect(url_for("bandeja_mensajes", estado=request.args.get("estado", "pendiente")))
    estado = request.args.get("estado", "pendiente")
    lista = [b for b in reversed(ms.borradores()) if _puede(b["cuit"]) and (estado == "todos" or b["estado"] == estado)][:300]
    atr = {b["id"]: b["dias_habiles"] for b in ms.atrasados()}
    for b in lista:
        b["atrasado"] = atr.get(b["id"])
        b["puede"] = rol == "admin" or ms.puede_decidir(b, session["usuario"], rol)
    nombres = {u[0]: (u[1] or u[0]) for u in usuarios.listar()}
    return render_template("mensajes.html", lista=lista, estado=estado, tipos=ms.TIPOS, cfg=ms.config(), nombres=nombres,
                           ve_todos=_ve_todos(), es_admin=rol == "admin")


@app.route("/mensajes/plantillas", methods=["GET", "POST"])
@requiere_login
def plantillas_mensajes():
    from . import mensajes as ms
    if not _ve_todos():
        abort(403)
    if request.method == "POST":
        _controlar_csrf()
        if request.form.get("accion") == "config" and session.get("rol") == "admin":
            ms.guardar_config(request.form.get("firma", ""), {t: request.form.get(f"modo_{t}", "borrador") for t in ms.TIPOS})
            flash("Configuración guardada", "ok")
        elif request.form.get("bloque") in ms.DEFECTO:
            ms.guardar_plantillas(request.form["bloque"], request.form.get("texto", ""))
            flash("Variantes guardadas", "ok")
        return redirect(url_for("plantillas_mensajes"))
    ejemplo, _ = ms.armar("00000000000", "(acá van los datos del cliente: ventas, compras, IVA, vencimientos...)")
    return render_template("mensajes_plantillas.html", p=ms.plantillas(), bloques=ms.BLOQUES, cfg=ms.config(), tipos=ms.TIPOS,
                           ejemplo=ejemplo, es_admin=session.get("rol") == "admin")


def _mensajes_del_dia():
    """Una vez por día (al abrir el tablero): borradores nuevos y aviso de los que nadie decidió. Nada se manda sin
    aprobación salvo los tipos que un administrador pase a 'automático'."""
    from . import mensajes as ms
    marca = ms._ruta("generados_" + date.today().isoformat())
    if os.path.exists(marca):
        return
    open(marca, "w").close()
    hoy = date.today()
    cuits = [c["cuit"] for c in datos.lista_clientes(None)]
    for tipo in ("vencimientos", "vep") + (("relacion_dc",) if hoy.day <= 7 else ()) + (("proyeccion_iva",) if hoy.day <= 12 else ()):
        try:
            ms.generar(tipo, cuits, hoy)
        except Exception:
            pass
    try:                                               # vencimientos anuales (30/11/2026): avisos de hoy
        from . import venc_anuales as va
        av = va.para_avisar(cuits, hoy)
        if av["encargado"] or av["urgentes"]:
            enc = usuarios.encargados()
            rs = {c["cuit"]: c.get("razon_social") or "" for c in datos.lista_clientes(None)}
            for x in av["encargado"] + av["urgentes"]:
                x["encargado"], x["razon_social"] = enc.get(x["cuit"], ""), rs.get(x["cuit"], "")
            pedidos.encolar_aviso_venc_anuales(av["encargado"], av["urgentes"])
    except Exception:
        pass
    atr = ms.atrasados(hoy)
    if atr and hoy.weekday() < 5:
        try:
            pedidos.encolar_escalamiento(atr)
        except Exception:
            pass


# ---------------------------------------------------------------- vencimientos anuales (30/11/2026)
@app.route("/vencimientos_anuales", methods=["GET", "POST"])
@requiere_login
def vencimientos_anuales():
    from . import venc_anuales as va
    if request.method == "POST":
        _controlar_csrf()
        clave = request.form.get("clave", "")
        if re.fullmatch(r"\d{11}:[a-z_]+:\d{4}", clave) and _puede(clave[:11]):
            va.marcar(clave, session["usuario"], request.form.get("accion") != "desmarcar")
            usuarios.registrar(session["usuario"], "vencimiento anual " + request.form.get("accion", "marcar"), clave, _ip())
        return redirect(url_for("vencimientos_anuales", enc=request.form.get("enc", "")))
    enc_f = request.args.get("enc", "")
    enc = usuarios.encargados()
    nombres = {u[0]: (u[1] or u[0]) for u in usuarios.listar()}
    filas = []
    for c in datos.lista_clientes(_solo()):
        if enc_f and enc.get(c["cuit"], "") != enc_f:
            continue
        for x in va.proximos(c["cuit"], horizonte=45):
            filas.append({**x, "razon_social": c.get("razon_social") or "", "encargado": nombres.get(enc.get(c["cuit"], ""), "")})
    filas.sort(key=lambda x: (x["fecha"], x["razon_social"]))
    return render_template("vencimientos_anuales.html", filas=filas, enc=enc_f, nombres=nombres,
                           quienes=sorted(set(enc.values()) - {""}), urgente=va.URGENTE)


# ---------------------------------------------------------------- avisos de cuotas impagas (17/11/2026)
@app.route("/avisos", methods=["GET", "POST"])
@requiere_login
def pantalla_avisos():
    lista = [a for a in pedidos.avisos() if _puede(str(a.get("cuit") or ""))]
    if request.method == "POST":
        _controlar_csrf()
        a = next((x for x in lista if x.get("id") == request.form.get("aviso", "")), None)
        accion = request.form.get("accion", "")
        if not a:
            flash("Ese aviso ya no existe", "error")
        elif a.get("estado") != "para el encargado":
            flash(f"Ese aviso ya está '{a.get('estado')}'", "error")
        elif not _ve_todos() and a.get("encargado") and a["encargado"] != session["usuario"]:
            flash("Ese cliente tiene otro encargado", "error")
        else:
            try:
                pedidos.encolar_aviso(a, accion, session["usuario"])
                usuarios.registrar(session["usuario"], f"{pedidos.AVISOS.get(accion, accion)}", a["cuit"], _ip())
                flash("Pedido: el aviso sale en un minuto" + (" (el VEP lo genera el robot)" if accion == "aviso_vep" else ""), "ok")
            except pedidos.ErrorPedido as e:
                flash(str(e), "error")
        return redirect(url_for("pantalla_avisos", ver=request.args.get("ver", "")))
    ver = request.args.get("ver", "mios")
    if ver == "mios":
        lista = [a for a in lista if a.get("encargado") in (session["usuario"], "", None)]
    abiertos = [a for a in lista if a.get("estado") != "resuelto"]
    resueltos = [a for a in lista if a.get("estado") == "resuelto"][:50]
    pend = {p.get("aviso") for p in pedidos.pendientes() if p.get("aviso")}
    revisar = []                                  # deuda histórica (Convenio / Cuentas Tributarias) sin revisar
    for c in datos.lista_clientes(_solo()):
        enc = (usuarios.datos_cliente(c["cuit"]) or {}).get("encargado") or ""
        if ver == "mios" and enc not in (session["usuario"], ""):
            continue
        for x in datos.situacion(c["cuit"])["revisar"]:
            revisar.append({**x, "cuit": c["cuit"], "nombre": c.get("razon_social") or "", "encargado": enc})
    return render_template("avisos.html", abiertos=abiertos, resueltos=resueltos, ver=ver, pend=pend, revisar=revisar)


@app.route("/actividad")
@requiere_admin
def actividad():
    return render_template("actividad.html", filas=usuarios.actividad(), usuarios=usuarios.listar())


@app.route("/asignaciones", methods=["GET", "POST"])
@requiere_admin
def asignaciones():
    """Planilla de clientes (18/11/2026): quién lleva cada cliente, sus datos, claves y altas nuevas."""
    from . import asignaciones as asg
    activos = [u for u in usuarios.listar() if u[3]]
    clientes = datos.lista_clientes()
    if request.method == "POST":
        _controlar_csrf()
        f = request.files.get("planilla")
        if not f or not f.filename.lower().endswith(".xlsx"):
            flash("Subí la planilla en formato Excel (.xlsx)", "error")
            return redirect(url_for("asignaciones"))
        contenido = f.read(10_000_001)
        if len(contenido) > 10_000_000:
            flash("La planilla es demasiado grande", "error")
            return redirect(url_for("asignaciones"))
        try:
            filas, errores = asg.leer(contenido, {u[0] for u in activos}, CAMPOS_CLIENTE, OPCIONES_CLIENTE, MEDIOS_VEP)
        except ImportError as e:
            flash(f"Falta instalar openpyxl en la web ({e}). Avisá al administrador: se instala con ARREGLAR_OPENPYXL.bat", "error")
            return redirect(url_for("asignaciones"))
        finally:
            contenido = None                                   # el archivo no se guarda en ningún lado
        conocidos = {c["cuit"]: c.get("razon_social") or "" for c in clientes}
        cambiados = altas = n_claves = 0
        for cuit, x in filas.items():
            nuevo_cli = cuit not in conocidos
            if nuevo_cli:
                if not claves.cuit_valido(cuit):
                    errores.append(f"Fila {x['fila']}: el CUIT {cuit} no es válido")
                    continue
                if "ARCA" not in x["claves"] or not x["razon_social"]:
                    errores.append(f"Fila {x['fila']} ({cuit}): cliente nuevo sin Razón social o sin Clave fiscal ARCA (no se dio de alta)")
                    continue
            # claves: un sobre cifrado por clave (la de ARCA primero: da de alta al cliente nuevo)
            enviados = []
            for org in sorted(x["claves"], key=lambda o: o != "ARCA"):
                u, k = x["claves"][org]
                try:
                    claves.encolar(cuit, x["razon_social"] or conocidos.get(cuit, ""), org, u or cuit, k, session["usuario"])
                    enviados.append(org)
                except claves.ErrorClaves as e:
                    errores.append(f"Fila {x['fila']} ({cuit}) {org}: {e}")
            x["claves"] = None
            if enviados:
                n_claves += len(enviados)
                usuarios.registrar(session["usuario"], "clave enviada por planilla", f"{cuit} {', '.join(enviados)}", _ip())
            if nuevo_cli and "ARCA" not in enviados:
                continue
            altas += nuevo_cli
            d = usuarios.datos_cliente(cuit) or {}
            nuevos = {**d, **x["datos"]}
            if nuevos != d:
                usuarios.guardar_datos_cliente(cuit, nuevos, session["usuario"])
                cambiados += 1
        filas = None
        usuarios.registrar(session["usuario"], "planilla de clientes",
                           f"{cambiados} con datos cambiados, {altas} altas, {n_claves} claves", _ip())
        flash(f"Planilla importada: {cambiados} cliente(s) con datos cambiados, {altas} alta(s) nueva(s), "
              f"{n_claves} clave(s) enviada(s) al robot (las comprueba en unos minutos). "
              "Si la planilla tenía claves, borrá el archivo de tu computadora.", "ok")
        for e in errores[:40]:
            flash(e, "error")
        if len(errores) > 40:
            flash(f"… y {len(errores) - 40} observaciones más", "error")
        return redirect(url_for("asignaciones"))
    if request.args.get("bajar"):
        try:
            cont = asg.generar(clientes, {c["cuit"]: usuarios.datos_cliente(c["cuit"]) or {} for c in clientes},
                               [(u[0], u[1], u[2]) for u in activos], CAMPOS_CLIENTE, OPCIONES_CLIENTE, MEDIOS_VEP)
        except ImportError as e:
            flash(f"Falta instalar openpyxl en la web ({e}). Avisá al administrador: se instala con ARREGLAR_OPENPYXL.bat", "error")
            return redirect(url_for("asignaciones"))
        usuarios.registrar(session["usuario"], "bajó la planilla de clientes", "", _ip())
        from io import BytesIO
        return send_file(BytesIO(cont), as_attachment=True, download_name="planilla_clientes.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resumen = {}
    sin = 0
    for c in clientes:
        d = usuarios.datos_cliente(c["cuit"]) or {}
        sin += not d.get("encargado")
        for u in {d.get("encargado")} | {x.strip() for x in str(d.get("equipo") or "").split(",")}:
            if u:
                resumen[u] = resumen.get(u, 0) + 1
    return render_template("asignaciones.html", activos=activos, resumen=resumen, sin=sin, total=len(clientes),
                           claves_listo=claves.listo())


@app.route("/usuarios", methods=["GET", "POST"])
@requiere_admin
def pantalla_usuarios():
    if request.method == "POST":
        _controlar_csrf()
        accion = request.form.get("accion", "")
        u = request.form.get("usuario", "").strip().lower()
        err = ""
        if accion == "crear":
            rol = request.form.get("rol", "colaborador")
            err = usuarios.crear(u, request.form.get("nombre", ""), request.form.get("clave", ""),
                                 rol if rol in usuarios.ROLES else "colaborador")
            if not err:
                usuarios.registrar(session["usuario"], "alta de usuario", u, _ip())
                flash(f"Usuario '{u}' creado. Pasale la contraseña en persona.", "ok")
        elif not usuarios.existe(u):
            err = "No existe ese usuario"
        elif accion == "rol":
            if u == session["usuario"]:
                err = "No podés cambiarte el rol a vos mismo"
            else:
                err = usuarios.cambiar_rol(u, request.form.get("rol", ""))
                if not err:
                    usuarios.registrar(session["usuario"], "cambio de rol", f"{u}: {request.form.get('rol')}", _ip())
                    flash(f"Rol de '{u}': {usuarios.NOMBRE_ROL.get(request.form.get('rol'), '')}. Lo toma en su próximo ingreso.", "ok")
        elif accion == "clave":
            err = usuarios.cambiar_clave(u, request.form.get("clave", ""))
            if not err:
                usuarios.registrar(session["usuario"], "cambio de contraseña de usuario", u, _ip())
                flash(f"Contraseña de '{u}' cambiada.", "ok")
        elif accion == "areas":                  # 13/12/2026: áreas del estudio
            usuarios.poner_areas(u, request.form.getlist("area"))
            usuarios.registrar(session["usuario"], "áreas de usuario", f"{u}: {','.join(request.form.getlist('area'))}", _ip())
            flash(f"Áreas de '{u}' guardadas.", "ok")
            err = ""
        elif accion == "email":
            err = usuarios.poner_email(u, request.form.get("email", ""))
            if not err:
                usuarios.registrar(session["usuario"], "mail de usuario", u, _ip())
                flash(f"Mail de '{u}' guardado.", "ok")
        elif accion in ("baja", "alta"):
            if accion == "baja" and u == session["usuario"]:
                err = "No podés darte de baja a vos mismo"
            else:
                err = usuarios.poner_activo(u, accion == "alta")
                if not err:
                    usuarios.registrar(session["usuario"], f"{accion} de usuario", u, _ip())
                    flash(f"Usuario '{u}': {accion}.", "ok")
        else:
            err = "Acción desconocida"
        if err:
            flash(err, "error")
        return redirect(url_for("pantalla_usuarios"))
    return render_template("usuarios.html", lista=usuarios.listar(), areas=usuarios.areas_todos(), AREAS=usuarios.AREAS)


def _sin_cache(resp):
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _procesar_claves(cuit, razon, hay_razon):
    """Lee los campos del formulario y encola un sobre por cada clave escrita. No devuelve ni guarda claves."""
    enviados, err = [], ""
    for org in claves.ORGANISMOS:
        k = request.form.get("k_" + org, "")
        if not k:
            continue
        u = request.form.get("u_" + org, "") if org in ("ARCA", "AGIP") else ""
        if u and not claves.cuit_valido("".join(ch for ch in u if ch.isdigit())):
            err = f"El usuario de {org}, si lo completás, tiene que ser un CUIT válido"
            break
        u = "".join(ch for ch in u if ch.isdigit())
        if org == "AGIP" and not u and cuit[:2] not in ("30", "33", "34"):
            u = cuit                                      # 27/11/2026 (Garbuglia): una persona entra con su propio CUIT
        elif org == "AGIP" and not u:
            # AGIP (Gaby, 25/11/2026): una persona jurídica entra con el CUIT del REPRESENTANTE (persona física)
            acc = _cliente_info(cuit).get("accesos") or []
            ant = next((a.get("usuario") for a in acc if a.get("organismo") == "AGIP" and not a.get("detalle")), "")
            u_arca = next((a.get("usuario") for a in acc if a.get("organismo") == "ARCA"), "")
            if ant and ant != cuit:
                u = ant                                   # se mantiene el representante ya cargado
            elif u_arca and u_arca != cuit:
                u = u_arca                                # Gaby: es el mismo CUIT con el que se entra a ARCA
            elif cuit[:2] in ("30", "33", "34"):
                err = ("AGIP: para una sociedad hay que completar el CUIT del representante (persona física) con el que "
                       "se entra con Clave Ciudad")
                break
        try:
            claves.encolar(cuit, razon, org, u or cuit, k, session["usuario"])
        except claves.ErrorClaves as e:
            err = str(e)
            break
        usuarios.registrar(session["usuario"], "clave enviada" if not hay_razon else "alta de cliente / clave enviada",
                           f"{cuit} {org}", _ip())
        enviados.append(org)
    km, um = request.form.get("k_AGIP_MIBA", ""), request.form.get("u_AGIP_MIBA", "").strip()
    if km and not err:                                     # cuenta miBA de AGIP: usuario CUIL o mail (25/11/2026)
        if not um or len(um) > 60 or not (claves.cuit_valido("".join(ch for ch in um if ch.isdigit()))
                                          or re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", um)):
            return enviados, "AGIP miBA: completá el usuario (CUIL o mail) de la cuenta miBA"
        if um.replace("-", "").isdigit():
            um = um.replace("-", "")
        try:
            claves.encolar(cuit, razon, "AGIP", um, km, session["usuario"], detalle="miba")
        except claves.ErrorClaves as e:
            return enviados, str(e)
        usuarios.registrar(session["usuario"], "clave enviada", f"{cuit} AGIP miBA", _ip())
        enviados.append("AGIP miBA")
    return enviados, err


@app.route("/clientes/nuevo", methods=["GET", "POST"])
@requiere_login
def cliente_nuevo():
    if request.method == "POST":
        _controlar_csrf()
        cuit = "".join(ch for ch in request.form.get("cuit", "") if ch.isdigit())
        razon = request.form.get("razon", "").strip()
        if not claves.cuit_valido(cuit):
            flash("El CUIT no es válido: revisá los números", "error")
        elif not razon:
            flash("Falta el nombre o razón social", "error")
        elif not request.form.get("k_ARCA"):
            flash("Para dar de alta un cliente hace falta al menos la clave fiscal de ARCA", "error")
        else:
            env, err = _procesar_claves(cuit, razon, True)
            if env and not _ve_todos() and not (usuarios.datos_cliente(cuit) or {}).get("encargado"):
                usuarios.guardar_datos_cliente(cuit, {**(usuarios.datos_cliente(cuit) or {}), "encargado": session["usuario"]},
                                               session["usuario"])
            if env:
                flash(f"Cliente enviado al robot ({', '.join(env)}). Lo da de alta y comprueba que la clave funcione "
                      "en unos minutos. La clave ya no se muestra.", "ok")
            if err:
                flash(err, "error")
            if env:
                return redirect(url_for("cliente_nuevo"))
        return _sin_cache(app.make_response(render_template(
            "claves.html", nuevo=True, c={"cuit": cuit, "razon_social": razon}, orgs=claves.ORGANISMOS,
            pend=claves.pendientes(), res=claves.resultados(), listo=claves.listo())))
    return _sin_cache(app.make_response(render_template(
        "claves.html", nuevo=True, c={"cuit": re.sub(r"\D", "", request.args.get("cuit", ""))[:11],
                                      "razon_social": request.args.get("razon", "")[:120]}, orgs=claves.ORGANISMOS,
        pend=claves.pendientes(), res=claves.resultados(), listo=claves.listo())))


@app.route("/clientes/altas", methods=["GET", "POST"])
@requiere_login
def altas_pendientes():
    """19/12/2026 (Gaby): clientes que faltan en el Monitoreo; cada uno abre «Nuevo cliente» con nombre y CUIT puestos."""
    from . import altas_pendientes as ap
    if request.method == "POST":
        _controlar_csrf()
        acc = request.form.get("accion", "")
        try:
            if acc == "pegar":
                n, r = ap.agregar(request.form.get("texto", ""), session["usuario"])
                flash(f"Agregados {n} a altas pendientes" + (f" ({r} ya estaban: se actualizaron)" if r else ""), "ok")
            elif acc == "cuit":
                ap.poner_cuit(int(request.form.get("id", "0") or 0), request.form.get("cuit", ""))
                flash("CUIT cargado", "ok")
            elif acc == "borrar":
                ap.borrar(int(request.form.get("id", "0") or 0))
                flash("Sacado de altas pendientes", "ok")
            usuarios.registrar(session["usuario"], f"altas pendientes: {acc}", "", _ip())
        except ValueError as e:
            flash(str(e), "error")
        return redirect(url_for("altas_pendientes"))
    filas = ap.estado({c["cuit"] for c in datos.lista_clientes(None)})
    return render_template("altas_pendientes.html", filas=filas)


@app.route("/cliente/<cuit>/claves", methods=["GET", "POST"])
@requiere_login
def cliente_claves(cuit):
    info = _cliente_info(cuit)
    if request.method == "POST":
        _controlar_csrf()
        env, err = _procesar_claves(cuit, "", False)
        if env:
            flash(f"Clave nueva enviada al robot ({', '.join(env)}). La comprueba en unos minutos. "
                  "La clave ya no se muestra.", "ok")
        elif not err:
            flash("No escribiste ninguna clave nueva", "error")
        if err:
            flash(err, "error")
        return redirect(url_for("cliente_claves", cuit=cuit))
    return _sin_cache(app.make_response(render_template(
        "claves.html", nuevo=False, c=info, orgs=claves.ORGANISMOS,
        pend=[p for p in claves.pendientes() if p["cuit"] == cuit], res=[r for r in claves.resultados() if r.get("cuit") == cuit],
        listo=claves.listo())))


@app.route("/manifest.webmanifest")
def manifest():
    r = app.send_static_file("manifest.webmanifest")
    r.mimetype = "application/manifest+json"
    return r


@app.errorhandler(403)
def _403(e):
    return render_template("error.html", msg="No tenés permiso para ver esta página."), 403


# 14/12/2026: la hoja de estilos lleva su fecha en la dirección, para que el celular no siga con la vieja guardada
try:
    app.jinja_env.globals["estilo_v"] = str(int(os.path.getmtime(os.path.join(app.static_folder, "estilo.css"))))
except OSError:
    app.jinja_env.globals["estilo_v"] = "1"


@app.errorhandler(404)
def _404(e):
    return render_template("error.html", msg="No se encontró lo pedido."), 404


@app.errorhandler(500)
def _500(e):
    """03/12/2026 (Peuya, 'Internal Server Error' sin pista): queda anotado dónde falló el programa (archivo, línea y
    tipo de error, SIN datos del cliente) y a los administradores se les muestra para que lo pasen a Claude."""
    import traceback
    orig = getattr(e, "original_exception", None) or e
    tb = traceback.extract_tb(orig.__traceback__) if getattr(orig, "__traceback__", None) else []
    nuestros = [f for f in tb if "robots_web" in f.filename or f.filename.endswith(".html")] or tb[-1:]
    donde = " ← ".join(f"{os.path.basename(f.filename)}:{f.lineno} ({f.name})" for f in reversed(nuestros[-4:]))
    tipo = type(orig).__name__
    detalle = f"{tipo} en {donde}" if donde else tipo
    try:
        with open(os.path.join(usuarios.BASE, "errores_web.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"fecha": datetime.now().isoformat(timespec="seconds"), "ruta": request.path,
                                "error": detalle, "mensaje": str(orig)[:300]}, ensure_ascii=False) + "\n")
    except Exception:
        pass
    msg = "Falló la página. Quedó anotado para revisarlo."
    try:
        if session.get("rol") == "admin":
            msg += f" Para Claude: {detalle} · {str(orig)[:200]}"
    except Exception:
        pass
    try:
        return render_template("error.html", msg=msg), 500
    except Exception:
        return msg, 500


# ---------------------------------------------------------------- facturador del estudio (07/12/2026)
from . import facturador_web as _facturador_web  # noqa: E402
import sys as _sys  # noqa: E402
_facturador_web.registrar(app, _sys.modules[__name__])
from . import actas_web as _actas_web  # noqa: E402  (12/12/2026: repositorio de actas)
_actas_web.registrar(app, _sys.modules[__name__])
from . import puesto_web as _puesto_web  # noqa: E402  (12/12/2026: Puesto, facturación de puesteros, v0.1)
_puesto_web.registrar(app, _sys.modules[__name__])
from . import sueldos_web as _sueldos_web  # noqa: E402  (13/12/2026: Sueldos, control de cargas sociales)
from . import portal_iva_web as _portal_iva_web  # noqa: E402  (13/12/2026: control del TXT del Portal IVA)
_portal_iva_web.registrar(app, _sys.modules[__name__])
from . import f399_web as _f399_web  # noqa: E402  (13/12/2026: armado del F.399 de reimputación)
_f399_web.registrar(app, _sys.modules[__name__])
_sueldos_web.registrar(app, _sys.modules[__name__])
from . import acred_ventas_web as _acred_ventas_web  # noqa: E402  (18/12/2026: acreditaciones vs ventas)
_acred_ventas_web.registrar(app, _sys.modules[__name__])
_sueldos_web.registrar_lsd(app, _sys.modules[__name__])
_sueldos_web.registrar_lsd_descarga(app, _sys.modules[__name__])
