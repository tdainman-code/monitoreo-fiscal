"""Pantallas de Puesto (v0.1): puesteros, ficha, estadística y plan del mes. Pocos botones; mismo usuario que el
Monitoreo. Ver puesto.py."""
from __future__ import annotations

import datetime as dt

from flask import abort, flash, redirect, render_template, request, session, url_for

from . import puesto as pu


def registrar(app, A):
    def _info(cuit):
        if not A.datos.CUIT_RE.match(cuit or "") or not A._puede(cuit) or cuit not in pu.puesteros():
            abort(404)
        info = dict(A._cliente_info(cuit))
        if not info.get("razon_social"):
            info["razon_social"] = pu.puestero(cuit).get("razon_social", "")
        return info

    def _form_claves(cuit, razon, nuevo, volver):
        return A._sin_cache(app.make_response(render_template(
            "claves.html", nuevo=nuevo, c={**A._cliente_info(cuit), "razon_social": razon} if not nuevo else {"cuit": cuit, "razon_social": razon},
            orgs=A.claves.ORGANISMOS, pend=[p for p in A.claves.pendientes() if not cuit or p["cuit"] == cuit],
            res=[r for r in A.claves.resultados() if not cuit or r.get("cuit") == cuit], listo=A.claves.listo(),
            volver_url=volver, titulo_nuevo="Nuevo puestero")))

    @app.route("/puesto/nuevo", methods=["GET", "POST"])
    @A.requiere_login
    def puesto_nuevo():
        """Alta de un puestero con su CUIT y sus claves: van a la MISMA bóveda del Monitoreo (sobre cifrado al robot;
        la web nunca las ve) y queda dado de alta como cliente del Monitoreo y como puestero."""
        if request.method == "POST":
            A._controlar_csrf()
            cuit = "".join(ch for ch in request.form.get("cuit", "") if ch.isdigit())
            razon = request.form.get("razon", "").strip()
            ya = any(c["cuit"] == cuit for c in A.datos.lista_clientes())
            if not A.claves.cuit_valido(cuit):
                flash("El CUIT no es válido: revisá los números", "error")
            elif not razon:
                flash("Falta el nombre o razón social", "error")
            elif not ya and not request.form.get("k_ARCA"):
                flash("Para dar de alta un puestero nuevo hace falta al menos la clave fiscal de ARCA", "error")
            else:
                env, err = A._procesar_claves(cuit, razon, True) if any(request.form.get(k) for k in request.form if k.startswith("k_")) else ([], "")
                if (env or ya) and not err:
                    if not A._ve_todos() and not (A.usuarios.datos_cliente(cuit) or {}).get("encargado"):
                        A.usuarios.guardar_datos_cliente(cuit, {**(A.usuarios.datos_cliente(cuit) or {}), "encargado": session["usuario"]},
                                                         session["usuario"])
                    if cuit not in pu.puesteros():
                        pu.alta(cuit, session["usuario"], razon)
                    flash("Puestero agregado." + (f" Claves enviadas al robot ({', '.join(env)}): las comprueba en unos minutos "
                                                  "y la clave ya no se muestra." if env else ""), "ok")
                    return redirect(url_for("puesto_ficha", cuit=cuit))
                if err:
                    flash(err, "error")
            return _form_claves(cuit, razon, True, url_for("puesto_inicio"))
        return _form_claves("", "", True, url_for("puesto_inicio"))

    @app.route("/puesto/<cuit>/claves", methods=["GET", "POST"])
    @A.requiere_login
    def puesto_claves(cuit):
        info = _info(cuit)
        if request.method == "POST":
            A._controlar_csrf()
            env, err = A._procesar_claves(cuit, "", False)
            if env:
                flash(f"Clave nueva enviada al robot ({', '.join(env)}). La comprueba en unos minutos. La clave ya no se muestra.", "ok")
            elif not err:
                flash("No escribiste ninguna clave nueva", "error")
            if err:
                flash(err, "error")
            return redirect(url_for("puesto_claves", cuit=cuit))
        return _form_claves(cuit, info.get("razon_social", ""), False, url_for("puesto_ficha", cuit=cuit))

    @app.route("/puesto", methods=["GET", "POST"])
    @A.requiere_login
    def puesto_inicio():
        if request.method == "POST":
            A._controlar_csrf()
            c = request.form.get("cuit", "")
            try:
                if not A._puede(c):
                    raise pu.ErrorPuesto("Ese cliente no está en tu cartera")
                if request.form.get("accion") == "alta":
                    pu.alta(c, session["usuario"])
                    A.usuarios.registrar(session["usuario"], "puesto: alta de puestero", c, A._ip())
                    return redirect(url_for("puesto_ficha", cuit=c))
                if request.form.get("accion") == "baja" and session.get("rol") == "admin":
                    pu.baja(c)
                    flash("Puestero sacado de la lista (los datos del Monitoreo no se tocan)", "ok")
            except pu.ErrorPuesto as e:
                flash(str(e), "error")
            return redirect(url_for("puesto_inicio"))
        rs = {c["cuit"]: c.get("razon_social", "") for c in A.datos.lista_clientes()}
        lista = [{**pu.puestero(c), "cuit": c, "nombre": rs.get(c) or pu.puestero(c).get("razon_social") or c,
                  "esperando": c not in rs} for c in pu.puesteros() if A._puede(c)]
        otros = sorted(({"cuit": c, "nombre": n} for c, n in rs.items() if c not in pu.puesteros() and A._puede(c)),
                       key=lambda x: x["nombre"])
        return render_template("puesto_inicio.html", lista=lista, otros=otros)

    @app.route("/puesto/<cuit>", methods=["GET", "POST"])
    @A.requiere_login
    def puesto_ficha(cuit):
        info = _info(cuit)
        if request.method == "POST":
            A._controlar_csrf()
            if request.form.get("accion") == "bajar_dtv":          # 12/12/2026: SIGDTV (SENASA) con la clave fiscal
                try:
                    A.pedidos.encolar(cuit, "dtv", session["usuario"])
                    flash("Pedidos los DTV del último mes: los baja el robot en la próxima tanda de pedidos", "ok")
                except A.pedidos.ErrorPedido as e:
                    flash(str(e), "error")
                return redirect(url_for("puesto_ficha", cuit=cuit) + "#dtv")
            try:
                pu.guardar_ficha(cuit, request.form.to_dict())
                flash("Ficha guardada", "ok")
            except pu.ErrorPuesto as e:
                flash(str(e), "error")
            return redirect(url_for("puesto_ficha", cuit=cuit))
        mon = None
        try:                                     # lo del Monitoreo de este CUIT (solo lectura)
            f = A.datos.ficha(cuit)
            mon = {"semaforo": f.get("semaforo"), "alertas": [a for a in f.get("alertas") or []
                                                              if a.get("prioridad") in ("URGENTE", "ALTA", "Media")][:12],
                   "accesos": info.get("accesos") or []}
        except Exception:
            mon = None
        return render_template("puesto_ficha.html", c=info, p=pu.puestero(cuit), productos=pu.productos(cuit),
                               fuentes=pu.fuentes(), mon=mon,
                               dtv=pu.dtv_resumen(cuit, info.get("razon_social") or ""))

    @app.route("/puesto/<cuit>/estadistica", methods=["GET", "POST"])
    @A.requiere_login
    def puesto_estadistica(cuit):
        info = _info(cuit)
        if request.method == "POST":
            A._controlar_csrf()
            try:
                A.pedidos.encolar(cuit, "libro_iva", session["usuario"], meses=12)
                flash("Pedido el Libro IVA de los últimos 12 meses: lo baja el robot en la próxima tanda de pedidos", "ok")
            except A.pedidos.ErrorPedido as e:
                flash(str(e), "error")
            return redirect(url_for("puesto_estadistica", cuit=cuit))
        return render_template("puesto_estadistica.html", c=info, e=pu.estadistica(cuit), est=pu.estacionalidad(cuit),
                               dias=pu.DIAS, meses=pu.MESES)

    @app.route("/puesto/<cuit>/plan")
    @A.requiere_login
    def puesto_plan(cuit):
        info = _info(cuit)
        hoy = dt.date.today()
        try:
            anio, mes = (int(x) for x in (request.args.get("mes") or f"{hoy:%Y-%m}").split("-"))
            dt.date(anio, mes, 1)
        except ValueError:
            anio, mes = hoy.year, hoy.month
        return render_template("puesto_plan.html", c=info, plan=pu.plan_mes(cuit, anio, mes, hoy), anio=anio, mes=mes,
                               nombre_mes=pu.MESES[mes - 1])

    @app.route("/puesto/mercado", methods=["GET", "POST"])
    @A.requiere_login
    def puesto_mercado():
        if request.method == "POST":
            A._controlar_csrf()
            try:
                pu.guardar_mercado([request.form.get(f"m{i}") for i in range(12)])
                flash("Referencia del mercado guardada", "ok")
            except (pu.ErrorPuesto, ValueError):
                flash("Revisá los coeficientes: van como 0,95 o 1,10", "error")
            return redirect(url_for("puesto_mercado"))
        return render_template("puesto_mercado.html", coef=pu.mercado_coeficientes(), meses=pu.MESES)
