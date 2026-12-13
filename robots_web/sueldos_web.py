"""Pantallas de Sueldos (13/12/2026): /sueldos (todos los clientes con empleados) y /sueldos/<cuit> (mes por mes)."""
from __future__ import annotations

from flask import abort, flash, redirect, render_template, request, session, url_for

from . import sueldos as su


def registrar(app, A):
    @app.route("/sueldos")
    @A.requiere_login
    def sueldos_lista():
        rs = {c["cuit"]: c for c in A.datos.lista_clientes()}
        filas = []
        for cuit in su.clientes_con_sueldos():
            if cuit not in rs or not A._puede(cuit):
                continue
            c = su.control(cuit)
            ult = next((m for m in reversed(c["meses"]) if m.get("presentado")), {})
            filas.append({"cuit": cuit, "nombre": rs[cuit].get("razon_social") or cuit,
                          "encargado": rs[cuit].get("encargado") or "", "alertas": c["alertas"], "ultimo": c["ultimo"],
                          "empleados": ult.get("empleados"), "remuneracion": ult.get("remuneracion"),
                          "pendiente": next((a for m in reversed(c["meses"]) for a in m.get("alertas") or []), "")})
        filas.sort(key=lambda f: (-f["alertas"], f["nombre"]))
        return render_template("sueldos_lista.html", filas=filas)

    @app.route("/sueldos/<cuit>", methods=["GET", "POST"])
    @A.requiere_login
    def sueldos_cliente(cuit):
        if not A.datos.CUIT_RE.match(cuit or "") or not A._puede(cuit):
            abort(404)
        if request.method == "POST":
            A._controlar_csrf()
            import datetime as dt
            cerrado = (dt.date.today().replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")
            for robot, meses in (("f931", 12), ("pagos_sct", 0)):
                try:
                    if meses:
                        A.pedidos.encolar(cuit, robot, session["usuario"], periodo=cerrado, meses=meses)
                    else:
                        A.pedidos.encolar(cuit, robot, session["usuario"])
                except A.pedidos.ErrorPedido as e:
                    flash(f"{robot}: {e}", "error")
            flash("Pedidos el F.931 de 12 meses y los pagos de Cuentas Tributarias", "ok")
            return redirect(url_for("sueldos_cliente", cuit=cuit))
        return render_template("sueldos_cliente.html", c=A._cliente_info(cuit), s=su.control(cuit))
