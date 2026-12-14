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
            if cuit not in rs or not A._puede_modulo("sueldos", cuit):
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
        if not A.datos.CUIT_RE.match(cuit or "") or not A._puede_modulo("sueldos", cuit):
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
        return render_template("sueldos_cliente.html", c=A._cliente_datos(cuit), s=su.control(cuit))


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
            if not A._puede_modulo("sueldos", cuit):
                abort(404)
            try:
                su.marcar_socio(cuit, request.form.get("cuil", ""), request.form.get("es") == "1", session["usuario"])
                flash("Marcado. Volvé a subir el reporte para revisarlo con este dato.", "ok")
            except ValueError as e:
                flash(str(e), "error")
            return redirect(url_for("sueldos_lsd"))
        if request.method == "POST":
            A._controlar_csrf()
            archivos = [x for x in request.files.getlist("archivo") if x and x.filename][:10]
            try:
                if not archivos:
                    raise lsd.ErrorLSD("Elegí el TXT, el reporte de control o la configuración del Libro de Sueldos Digital")
                ds, txts = [], []
                for a in archivos:
                    crudo = a.read()[:20_000_000]
                    es_txt = lsd.es_txt(crudo)
                    try:
                        ds.append(lsd.leer_txt(crudo) if es_txt else lsd.leer(crudo))
                        if es_txt:
                            txts.append(crudo)
                    except lsd.ErrorLSD:
                        if es_txt:
                            raise
                        try:                             # ¿es la configuración exportada de Onvio?
                            cfg = lsd.controlar_config(lsd.leer_config(crudo))
                        except lsd.ErrorLSD:
                            raise lsd.ErrorLSD(f"{a.filename}: no es ni el TXT, ni el reporte de control, ni la "
                                               "configuración del Libro de Sueldos Digital de Onvio")
                        if len(archivos) == 1:
                            cfg["archivo"] = a.filename
                            return render_template("sueldos_lsd.html", r=None, cfg=cfg)
                if txts and len(txts) != len(ds):         # TXT y reportes juntos: se revisan los TXT (lo que va a ARCA)
                    ds = [lsd.leer_txt(t) for t in txts]
                d = lsd.combinar(ds) if len(ds) > 1 else ds[0]
                es_txt = bool(txts)
                cuit = d["envio"]["cuit"]
                if cuit and not A._puede_modulo("sueldos", cuit):
                    raise lsd.ErrorLSD("Ese CUIT no está en tu cartera")
                per = d["envio"]["periodo"]
                f9 = su.f931(cuit).get(f"{per[:4]}-{per[4:6]}") if cuit and len(per) == 6 else None
                r = lsd.controlar(d, f9, su.socios(cuit) if cuit else [])
                r["es_txt"] = es_txt
                socios_en = [e["cuil"] for e in r["empleados"] if e.get("socio")]
                if len(txts) == 1 and socios_en:          # guardar el TXT para bajarlo sin los socios
                    import os
                    import secrets
                    tok = secrets.token_hex(8)
                    os.makedirs(os.path.join(su.BASE, "lsd_tmp"), exist_ok=True)
                    with open(os.path.join(su.BASE, "lsd_tmp", f"{tok}.txt"), "wb") as fh:
                        fh.write(txts[0])
                    r["token"], r["socios_en"] = tok, socios_en
                r["archivo"] = ", ".join(a.filename for a in archivos)
                r["cliente"] = (A._cliente_datos(cuit) or {}).get("razon_social", "") if cuit else ""
                A.usuarios.registrar(session["usuario"], "sueldos: revisar LSD", cuit, A._ip())
            except lsd.ErrorLSD as e:
                flash(str(e), "error")
        return render_template("sueldos_lsd.html", r=r, cfg=None)


def registrar_lsd_descarga(app, A):
    from . import lsd
    import os

    @app.route("/sueldos/lsd/<tok>/sin_socios.txt")
    @A.requiere_login
    def sueldos_lsd_sin_socios(tok):
        import re
        from flask import Response
        if not re.fullmatch(r"[0-9a-f]{16}", tok or ""):
            abort(404)
        ruta = os.path.join(su.BASE, "lsd_tmp", f"{tok}.txt")
        try:
            crudo = open(ruta, "rb").read()
        except OSError:
            abort(404)
        d = lsd.leer_txt(crudo)
        cuit = d["envio"]["cuit"]
        if not A._puede_modulo("sueldos", cuit):
            abort(404)
        nuevo = lsd.sin_cuils(crudo, su.socios(cuit))
        A.usuarios.registrar(session["usuario"], "sueldos: LSD sin socios", cuit, A._ip())
        nombre = f"LibroDeSueldosDigital_{cuit}_{d['envio']['periodo']}_{d['envio']['numero']}_sin_socios.txt"
        return Response(nuevo, mimetype="text/plain",
                        headers={"Content-Disposition": f'attachment; filename="{nombre}"'})
