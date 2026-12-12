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
        return A._cliente_info(cuit)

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
        lista = [{"cuit": c, "nombre": rs.get(c, c), **pu.puestero(c)} for c in pu.puesteros() if A._puede(c)]
        otros = sorted(({"cuit": c, "nombre": n} for c, n in rs.items() if c not in pu.puesteros() and A._puede(c)),
                       key=lambda x: x["nombre"])
        return render_template("puesto_inicio.html", lista=lista, otros=otros)

    @app.route("/puesto/<cuit>", methods=["GET", "POST"])
    @A.requiere_login
    def puesto_ficha(cuit):
        info = _info(cuit)
        if request.method == "POST":
            A._controlar_csrf()
            try:
                pu.guardar_ficha(cuit, request.form.to_dict())
                flash("Ficha guardada", "ok")
            except pu.ErrorPuesto as e:
                flash(str(e), "error")
            return redirect(url_for("puesto_ficha", cuit=cuit))
        return render_template("puesto_ficha.html", c=info, p=pu.puestero(cuit), productos=pu.productos(cuit),
                               fuentes=pu.fuentes())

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
