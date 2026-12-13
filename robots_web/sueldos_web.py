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


def registrar_lsd(app, A):
    from . import lsd

    @app.route("/sueldos/lsd", methods=["GET", "POST"])
    @A.requiere_login
    def sueldos_lsd():
        """Revisar el Libro de Sueldos Digital antes de subirlo: el reporte de control que baja Onvio al emitir."""
        r = None
        if request.method == "POST" and request.form.get("accion") == "socio":
            A._controlar_csrf()
            cuit = request.form.get("cuit", "")
            if not A._puede(cuit):
                abort(404)
            try:
                su.marcar_socio(cuit, request.form.get("cuil", ""), request.form.get("es") == "1", session["usuario"])
                flash("Marcado. Volvé a subir el reporte para revisarlo con este dato.", "ok")
            except ValueError as e:
                flash(str(e), "error")
            return redirect(url_for("sueldos_lsd"))
        if request.method == "POST":
            A._controlar_csrf()
            a = request.files.get("archivo")
            try:
                if not a or not a.filename:
                    raise lsd.ErrorLSD("Elegí el reporte de control (ReporteEXP_LSD_….xls)")
                crudo = a.read()[:20_000_000]
                try:
                    d = lsd.leer(crudo)
                except lsd.ErrorLSD:
                    try:                                 # ¿es la configuración exportada de Onvio?
                        cfg = lsd.controlar_config(lsd.leer_config(crudo))
                    except lsd.ErrorLSD:
                        raise lsd.ErrorLSD("No es ni el reporte de control ni la configuración del Libro de Sueldos "
                                           "Digital de Onvio")
                    cfg["archivo"] = a.filename
                    return render_template("sueldos_lsd.html", r=None, cfg=cfg)
                cuit = d["envio"]["cuit"]
                if cuit and not A._puede(cuit):
                    raise lsd.ErrorLSD("Ese CUIT no está en tu cartera")
                per = d["envio"]["periodo"]
                f9 = su.f931(cuit).get(f"{per[:4]}-{per[4:6]}") if cuit and len(per) == 6 else None
                r = lsd.controlar(d, f9, su.socios(cuit) if cuit else [])
                r["archivo"] = a.filename
                r["cliente"] = (A._cliente_info(cuit) or {}).get("razon_social", "") if cuit else ""
                A.usuarios.registrar(session["usuario"], "sueldos: revisar LSD", cuit, A._ip())
            except lsd.ErrorLSD as e:
                flash(str(e), "error")
        return render_template("sueldos_lsd.html", r=r, cfg=None)
