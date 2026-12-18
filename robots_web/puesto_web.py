"""Pantallas de Puesto (v0.1): puesteros, ficha, estadística y plan del mes. Pocos botones; mismo usuario que el
Monitoreo. Ver puesto.py."""
from __future__ import annotations

import datetime as dt
import os

from flask import abort, flash, redirect, render_template, request, send_file, session, url_for

from . import puesto as pu


def registrar(app, A):
    def _info(cuit):
        if not A.datos.CUIT_RE.match(cuit or "") or not A._puede_modulo("puesto", cuit) or cuit not in pu.puesteros():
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
                        _pedir_anio(cuit)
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


    def _pedir_anio(cuit: str) -> list[str]:
        """13/12/2026 (Gaby): de cada puestero, siempre el año completo de las dos fuentes de ventas y compras (Libro
        IVA del Portal IVA y Mis Comprobantes) y de DTV, así los controles cruzan una contra otra."""
        hoy = dt.date.today()
        cerrado = (hoy.replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")
        ok, mal = [], []
        for robot, periodo, meses in (("libro_iva", cerrado, 12), ("mis_comprobantes", hoy.strftime("%Y-%m"), 13),
                                      ("dtv", hoy.strftime("%Y-%m"), 13)):
            try:
                A.pedidos.encolar(cuit, robot, session["usuario"], periodo=periodo, meses=meses)
                ok.append(robot)
            except A.pedidos.ErrorPedido as e:
                mal.append(f"{robot}: {e}")
        return mal

    @app.context_processor
    def _semaforo_rojo():
        def semaforo_rojo(cuit):
            from . import puesto_semaforos as ps
            return ps.en_rojo(cuit)
        return {"semaforo_rojo": semaforo_rojo}

    @app.route("/puesto", methods=["GET", "POST"])
    @A.requiere_login
    def puesto_inicio():
        if request.method == "POST":
            A._controlar_csrf()
            c = request.form.get("cuit", "")
            try:
                if not A._puede_modulo("puesto", c):
                    raise pu.ErrorPuesto("Ese cliente no está en tu cartera")
                if request.form.get("accion") == "alta":
                    pu.alta(c, session["usuario"])
                    A.usuarios.registrar(session["usuario"], "puesto: alta de puestero", c, A._ip())
                    mal = _pedir_anio(c)
                    flash("Pedido el año de Libro IVA, Mis Comprobantes y DTV" + (f" (no se pudo: {'; '.join(mal)})" if mal else ""),
                          "error" if mal else "ok")
                    return redirect(url_for("puesto_ficha", cuit=c))
                if request.form.get("accion") == "anio_todos":
                    n, mal = 0, []
                    for x in pu.puesteros():
                        if A._puede_modulo("puesto", x):
                            m = _pedir_anio(x)
                            n += 1
                            mal += m
                    flash(f"Pedido el año (Libro IVA, Mis Comprobantes y DTV) de {n} puesteros"
                          + (f" · {len(mal)} pedidos no entraron (p. ej. {mal[0]})" if mal else ""), "error" if mal else "ok")
                    return redirect(url_for("puesto_inicio"))
                if request.form.get("accion") == "baja" and session.get("rol") == "admin":
                    pu.baja(c)
                    A.usuarios.registrar(session["usuario"], "puesto: sacado de Puesto (no es puestero)", c, A._ip())
                    flash("Sacado de Puesto. Sigue como cliente del Monitoreo, con sus datos y claves; si fue un error, "
                          "se vuelve a agregar abajo, en «O, si ya es cliente del Monitoreo»", "ok")
            except pu.ErrorPuesto as e:
                flash(str(e), "error")
            return redirect(url_for("puesto_inicio"))
        rs = {c["cuit"]: c.get("razon_social", "") for c in A.datos.lista_clientes()}
        lista = [{**pu.puestero(c), "cuit": c, "nombre": rs.get(c) or pu.puestero(c).get("razon_social") or c,
                  "esperando": c not in rs} for c in pu.puesteros() if A._puede_modulo("puesto", c)]
        otros = sorted(({"cuit": c, "nombre": n} for c, n in rs.items() if c not in pu.puesteros() and A._puede(c)),
                       key=lambda x: x["nombre"])
        from . import puesto_semaforos as ps                 # 18/12/2026 (B2): aviso de puestos en rojo
        try:
            import threading
            threading.Thread(target=ps.calcular_todos_fondo, daemon=True).start()
        except Exception:
            pass
        for x in lista:
            x["en_rojo"] = ps.en_rojo(x["cuit"])
        return render_template("puesto_inicio.html", lista=lista, otros=otros)

    @app.route("/puesto/<cuit>", methods=["GET", "POST"])
    @A.requiere_login
    def puesto_ficha(cuit):
        info = _info(cuit)
        if request.method == "POST":
            A._controlar_csrf()
            if request.form.get("accion") == "bajar_anio":
                mal = _pedir_anio(cuit)
                flash("Pedido el año de Libro IVA, Mis Comprobantes y DTV" + (f" (no se pudo: {'; '.join(mal)})" if mal else ""),
                      "error" if mal else "ok")
                return redirect(url_for("puesto_ficha", cuit=cuit))
            if request.form.get("accion") == "bajar_dtv":          # 12/12/2026: SIGDTV (SENASA) con la clave fiscal
                try:                                       # 15/12/2026 (Gaby): elegir de cuántos meses
                    meses = int(request.form.get("meses") or 1)
                    meses = meses if meses in (1, 3, 6, 12) else 1
                    if meses == 1:
                        A.pedidos.encolar(cuit, "dtv", session["usuario"])
                    else:
                        A.pedidos.encolar(cuit, "dtv", session["usuario"], periodo=dt.date.today().strftime("%Y-%m"), meses=meses)
                    flash(f"Pedidos los DTV de {'el último mes' if meses == 1 else f'los últimos {meses} meses'}: los baja el "
                          "robot en la próxima tanda de pedidos (cada pedido corta a los 90 min; si falta, pedirlo otra vez y "
                          "sigue desde donde quedó)", "ok")
                except A.pedidos.ErrorPedido as e:
                    flash(str(e), "error")
                volver = request.form.get("volver") or ""        # 15/12/2026: también desde la lista y la estadística
                if volver == "inicio":
                    return redirect(url_for("puesto_inicio"))
                if volver == "estadistica":
                    return redirect(url_for("puesto_estadistica", cuit=cuit) + "#dtv")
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
                               dtv=pu.dtv_resumen(cuit, info.get("razon_social") or ""),
                               com_libro=pu.comision_libro_iva(cuit), controles=pu.controles(cuit),
                               inscripcion=pu.inscripcion_otras_actividades(cuit))

    @app.route("/puesto/normalizacion")
    @A.requiere_login
    def puesto_normalizacion_total():
        """Gaby 15/12/2026: solo el estudio (administradores y supervisores). Solo mide."""
        if not A._ve_todos():
            abort(403)
        from . import puesto_normalizacion as pn
        return render_template("puesto_normalizacion.html", c=None, r=pn.total(), banda=pn.BANDA_ACREDITACIONES)

    @app.route("/puesto/normalizacion.xlsx")
    @app.route("/puesto/<cuit>/normalizacion.xlsx")
    @A.requiere_login
    def puesto_normalizacion_excel(cuit=None):
        from io import BytesIO

        from flask import send_file
        from . import puesto_normalizacion as pn
        if cuit:
            _info(cuit)
        if not A._ve_todos():
            abort(403)
        if cuit:
            r = pn.puestero(cuit)
            r["nombres"] = {x["cuit"]: x.get("razon_social") or x["cuit"] for x in A.datos.lista_clientes()}
        else:
            r = pn.total()
        return send_file(BytesIO(pn.excel(r, cuit)), as_attachment=True,
                         download_name=f"normalizacion_{cuit or 'puesteros'}_{dt.date.today().isoformat()}.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    @app.route("/puesto/productores.xlsx")
    @A.requiere_login
    def puesto_productores_excel():
        """Gaby 15/12/2026: Excel de productores y cobertura de compras, todos los puesteros. Solo el estudio. Solo mide."""
        from io import BytesIO

        from flask import send_file
        from . import puesto_productores as pp
        if not A._ve_todos():
            abort(403)
        return send_file(BytesIO(pp.excel(pp.informe())), as_attachment=True,
                         download_name=f"productores_y_cobertura_{dt.date.today().isoformat()}.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    @app.route("/puesto/<cuit>/normalizacion")
    @A.requiere_login
    def puesto_normalizacion(cuit):
        info = _info(cuit)
        if not A._ve_todos():
            abort(403)
        from . import puesto_normalizacion as pn
        return render_template("puesto_normalizacion.html", c=info, r=pn.puestero(cuit), banda=pn.BANDA_ACREDITACIONES,
                               nombres={x["cuit"]: x.get("razon_social") or x["cuit"] for x in A.datos.lista_clientes()})

    # ------------------------------------------------------------ 16/12/2026 (Gaby): bordes de la pileta
    def _ve_pileta(cuit=None):
        if A._ve_todos():
            return True
        return A._puede_modulo("puesto", cuit) if cuit else any(A._puede_modulo("puesto", c) for c in pu.puesteros())

    @app.route("/puesto/<cuit>/pileta", methods=["GET", "POST"])
    @A.requiere_login
    def puesto_pileta(cuit):
        info = _info(cuit)
        if not _ve_pileta(cuit):
            abort(403)
        from . import puesto_pileta as pl
        if request.method == "POST":
            A._controlar_csrf()
            per = request.form.get("periodo", "")
            try:
                if request.form.get("accion") == "confirmar":
                    try:
                        monto = pu.monto(request.form.get("monto"))
                    except ValueError:
                        raise pu.ErrorPuesto("Monto inválido")
                    if monto is None:
                        raise pu.ErrorPuesto("Monto inválido")
                    prop = pl.puestero(cuit)["propuesta"]          # 18/12/2026: freno a errores de coma / punto
                    ref = max(prop.get("base") or 0, prop.get("meta_cf") or 0)
                    if ref and monto > 2 * ref and request.form.get("seguro") != "1":
                        raise pu.ErrorPuesto(f"La meta ($ {monto:,.2f}) es más del doble de la base calculada ($ {ref:,.2f}). "
                                             "Revisá comas y puntos; si es correcta, tildá «Sí, es correcta» y confirmá de nuevo.")
                    pl.confirmar(cuit, per, monto, session["usuario"])
                    A.usuarios.registrar(session["usuario"], f"puesto: meta a consumidor final {per} confirmada ($ {monto:,.2f})", cuit, A._ip())
                    flash("Meta confirmada: el plan del mes y la facturación nocturna la usan desde ahora", "ok")
                elif request.form.get("accion") == "anular":
                    pl.anular(cuit, per)
                    A.usuarios.registrar(session["usuario"], f"puesto: meta a consumidor final {per} anulada", cuit, A._ip())
                    flash("Meta anulada: el plan vuelve a su estimación", "ok")
            except pu.ErrorPuesto as e:
                flash(str(e), "error")
            return redirect(url_for("puesto_pileta", cuit=cuit))
        return render_template("puesto_pileta.html", c=info, r=pl.puestero(cuit), total=None)

    @app.route("/puesto/pileta", methods=["GET", "POST"])
    @A.requiere_login
    def puesto_pileta_total():
        if not A._ve_todos():
            abort(403)
        from . import puesto_pileta as pl
        if request.method == "POST":               # 17/12/2026 (Gaby): SIRCREB / SIRCUPA de todos los puesteros
            A._controlar_csrf()
            meses = int(request.form.get("meses", "12") or 12)
            meses = meses if meses in (3, 6, 12, 24, 36) else 12
            ok, mal = 0, []
            for c in sorted(pu.puesteros()):
                try:
                    A.pedidos.encolar(c, "sircreb", session["usuario"], periodo=A._ultimo_mes_cerrado(), meses=meses)
                    ok += 1
                except Exception as e:
                    mal.append(f"{c}: {e}")
            A.usuarios.registrar(session["usuario"], f"puesto: pidió SIRCREB / SIRCUPA de {meses} meses de {ok} puesteros", "", A._ip())
            flash(f"Pedidos {ok} SIRCREB / SIRCUPA ({meses} meses). Van de a uno; cada uno tarda unos minutos.", "ok")
            for m in mal[:5]:
                flash(m, "error")
            return redirect(url_for("puesto_pileta_total"))
        return render_template("puesto_pileta.html", c=None, r=None, total=pl.total())

    # ------------------------------------------------------------ 18/12/2026 (Gaby, B2): semáforos de compras y ventas
    @app.route("/puesto/<cuit>/semaforos")
    @A.requiere_login
    def puesto_semaforos(cuit):
        info = _info(cuit)
        if not _ve_pileta(cuit):
            abort(403)
        from . import puesto_semaforos as ps
        s = ps.puesto(cuit)
        per = request.args.get("per", "12m")
        per = per if per in s["por_mes"] else "12m"
        if request.args.get("excel"):
            return _excel_semaforos(info, s, per)
        return render_template("puesto_semaforos.html", c=info, s=s, per=per, txt=ps.TEXTO,
                               mes=s["por_mes"].get(per), es_admin=session.get("rol") == "admin")

    @app.route("/puesto/semaforos", methods=["GET", "POST"])
    @A.requiere_login
    def puesto_semaforos_todos():
        if not A._ve_todos():
            abort(403)
        from . import puesto_semaforos as ps
        if request.method == "POST":
            if session.get("rol") != "admin":
                abort(403)
            A._controlar_csrf()
            try:
                f = request.form
                pct = lambda k: float(str(f.get(k) or "").replace("%", "").replace(",", ".")) / 100   # noqa: E731
                ps.guardar_parametros({"verde_kg": pct("verde_kg"), "amarillo_kg": pct("amarillo_kg"),
                                       "verde_valor": pct("verde_valor"), "amarillo_valor": pct("amarillo_valor"),
                                       "tope_dif": pu.monto(f.get("tope_dif"))}, session["usuario"])
                A.usuarios.registrar(session["usuario"], "puesto: parámetros de los semáforos", "", A._ip())
                flash("Parámetros guardados", "ok")
            except (pu.ErrorPuesto, ValueError) as e:
                flash(str(e) if isinstance(e, pu.ErrorPuesto) else "Revisá los porcentajes", "error")
            return redirect(url_for("puesto_semaforos_todos"))
        filas = ps.todos()
        rojos = request.args.get("rojos") == "1"
        if rojos:
            filas = [x for x in filas if "rojo" in (x["compras"], x["ventas"])]
        return render_template("puesto_semaforos_todos.html", filas=filas, txt=ps.TEXTO, rojos=rojos, p=ps.parametros(),
                               es_admin=session.get("rol") == "admin")

    def _excel_semaforos(info, s, per):
        from io import BytesIO
        from openpyxl import Workbook
        from openpyxl.styles import Font
        wb = Workbook()
        ws = wb.active
        ws.title = "Por productor"
        meses = s["meses"][-12:] if per == "12m" else [per]
        ws.append([f"{info.get('razon_social') or info['cuit']}: DTV contra LP, " + ("12 meses" if per == "12m" else per)])
        ws.append(["Valor del DTV = kilos × precio de referencia del Mercado Central de la semana. Kilos LP: avisos de proveedores."])
        ws.append([])
        cab = ["Mes", "Productor", "Kilos DTV", "Kilos LP (avisos)", "Dif. kilos", "Valor DTV (ref.)", "Importe LP",
               "Dif. $", "Dif. % valor", "Color", "Lectura"]
        ws.append(cab)
        for c in ws[4]:
            c.font = Font(bold=True)
        prods = []
        for m in meses:
            for r in s["por_mes"][m]["productores"]:
                i = ws.max_row + 1
                ws.append([m, r["productor"], r["kg_dtv"], r["kg_lp"] or None, f"=IF(ISNUMBER(D{i}),C{i}-D{i},\"\")",
                           r["valor_dtv"] if r["dif_valor"] is not None else None, r["lp"] or None,
                           f"=IF(AND(ISNUMBER(F{i}),ISNUMBER(G{i})),F{i}-G{i},\"\")",
                           f"=IF(AND(ISNUMBER(H{i}),G{i}>0),H{i}/G{i},\"\")", r["color"], r["lectura"]])
                for x in r["productos"]:
                    prods.append([m, r["productor"], x["producto"], x["kg_dtv"], x["kg_lp"] or None])
        for fila in ws.iter_rows(min_row=5):
            for c in fila[2:8]:
                c.number_format = '#,##0.00;-#,##0.00;"-"'
            fila[8].number_format = "0.0%"
        w2 = wb.create_sheet("Por producto")
        w2.append(["Mes", "Productor", "Producto", "Kilos DTV", "Kilos LP (avisos)", "Dif. kilos"])
        for c in w2[1]:
            c.font = Font(bold=True)
        for x in prods:
            i = w2.max_row + 1
            w2.append(x + [f"=IF(ISNUMBER(E{i}),D{i}-E{i},\"\")"])
        for ws_ in wb.worksheets:
            for fila in ws_.iter_rows():
                for c in fila:
                    c.font = c.font.copy(name="Arial")
        for col, w in zip("ABCDEFGHIJK", (10, 34, 12, 14, 12, 16, 16, 16, 10, 10, 40)):
            ws.column_dimensions[col].width = w
        b = BytesIO()
        wb.save(b)
        return send_file(BytesIO(b.getvalue()), as_attachment=True, download_name=f"dtv_vs_lp_{info['cuit']}_{per}.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    @app.route("/puesto/precios", methods=["GET", "POST"])
    @A.requiere_login
    def puesto_precios():
        if not _ve_pileta():
            abort(403)
        from . import puesto_pileta as pl
        if request.method == "POST":
            A._controlar_csrf()
            if request.form.get("accion") == "mcba":     # 18/12/2026: bajar ya del Mercado Central (en segundo plano)
                from . import precios_mcba as mc
                meses = 3 if request.form.get("meses") == "3" else 2
                if mc.correr_en_segundo_plano(meses):
                    A.usuarios.registrar(session["usuario"], "puesto: bajar precios del Mercado Central", "", A._ip())
                    flash("Bajando los precios del Mercado Central: tarda uno o dos minutos. Refrescá la página.", "ok")
                else:
                    flash("Ya se están bajando los precios del Mercado Central", "error")
                return redirect(url_for("puesto_precios"))
            f = request.files.get("archivo")
            try:
                if not f or not f.filename:
                    raise pu.ErrorPuesto("Elegí el archivo")
                n = pl.cargar_precios(f.read(), f.filename, session["usuario"])
                A.usuarios.registrar(session["usuario"], f"puesto: precios de referencia ({n})", "", A._ip())
                flash(f"Cargados {n} precios de referencia", "ok")
            except pu.ErrorPuesto as e:
                flash(str(e), "error")
            except Exception as e:
                flash(f"No se pudo leer el archivo ({type(e).__name__})", "error")
            return redirect(url_for("puesto_precios"))
        from . import precios_mcba as mc
        return render_template("puesto_precios.html", d=pl.precios(), mcba=mc.estado())

    @app.route("/puesto/<cuit>/estadistica", methods=["GET", "POST"])
    @A.requiere_login
    def puesto_estadistica(cuit):
        info = _info(cuit)
        if request.method == "POST":
            A._controlar_csrf()
            try:
                _pedir_anio(cuit)
                flash("Pedido el año de Libro IVA, Mis Comprobantes y DTV: lo baja el robot en la próxima tanda de pedidos", "ok")
            except A.pedidos.ErrorPedido as e:
                flash(str(e), "error")
            return redirect(url_for("puesto_estadistica", cuit=cuit))
        return render_template("puesto_estadistica.html", c=info, e=pu.estadistica(cuit), est=pu.estacionalidad(cuit),
                               dias=pu.DIAS, meses=pu.MESES, ap=pu.apertura(cuit), rk=pu.ranking(cuit),
                               dtv_ult=pu._leer(os.path.join(pu.datos.DATOS, cuit, "dtv", "_ultima.json"), {}),
                               dtv_sin_carga=sum(1 for d in pu.dtv_lista(cuit) if not d.get("carga_detalle")),
                               dtv_total=len(pu.dtv_lista(cuit)))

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

    # ------------------------------------------------------------------ avisos de proveedores -> líquido producto
    from . import puesto_avisos as pav

    def _puesteros_mios():
        rs = {c["cuit"]: c.get("razon_social", "") for c in A.datos.lista_clientes()}
        return {c: (rs.get(c) or pu.puestero(c).get("razon_social") or c) for c in pu.puesteros() if A._puede_modulo("puesto", c)}

    @app.route("/puesto/avisos", methods=["GET", "POST"])
    @A.requiere_login
    def puesto_avisos():
        mios = _puesteros_mios()
        if request.method == "POST":
            A._controlar_csrf()
            accion = request.form.get("accion")
            if accion == "leer":
                try:
                    archivos = [a for a in request.files.getlist("archivo") if a and a.filename]
                    texto = (request.form.get("texto") or "").strip()
                    if not archivos and not texto:
                        raise pav.ErrorAviso("Subí un archivo o pegá el texto")
                    toks = []
                    for a in archivos[:10]:
                        r = pav.leer(a.filename, a.read()[:15_000_000], a.mimetype or "", list(mios.values()))
                        toks.append(pav.borrador_guardar(r))
                    if texto:
                        toks.append(pav.borrador_guardar(pav.leer("texto.txt", texto.encode(), "text/plain", list(mios.values()))))
                    return redirect(url_for("puesto_avisos", ver=",".join(toks)))
                except pav.ErrorAviso as e:
                    flash(str(e), "error")
                return redirect(url_for("puesto_avisos"))
            if accion == "guardar":
                tok = request.form.get("tok", "")
                r = pav.borrador(tok)
                if not r:
                    flash("La vista previa venció: volvé a subir el archivo", "error")
                    return redirect(url_for("puesto_avisos"))
                prov = (request.form.get("proveedor") or r.get("proveedor") or "").strip()[:80]
                total = 0
                try:
                    for i, nombre in enumerate(r["puesteros"] or [""]):
                        cuit = request.form.get(f"cuit{i}", "")
                        if cuit not in mios:
                            continue
                        rs = [x for x in r["renglones"] if (x.get("puestero") or "") == nombre or not r["puesteros"]]
                        total += pav.guardar(cuit, prov, rs, r.get("archivo", ""), session["usuario"])
                    flash(f"Guardados {total} renglones nuevos (los repetidos no se duplican)", "ok")
                except pav.ErrorAviso as e:
                    flash(str(e), "error")
                return redirect(url_for("puesto_avisos"))
        previas = []
        for tok in (request.args.get("ver") or "").split(",")[:10]:
            r = pav.borrador(tok)
            if r:
                r["tok"] = tok
                r["sugeridos"] = [pav.asignar(n, mios) for n in (r["puesteros"] or [""])]
                previas.append(r)
        resumen = {c: pav.resumen(c) for c in mios}
        return render_template("puesto_avisos.html", previas=previas, mios=mios,
                               resumen={c: r for c, r in resumen.items() if r})

    @app.route("/puesto/<cuit>/lp")
    @A.requiere_login
    def puesto_lp(cuit):
        info = _info(cuit)
        provs = list(pav.resumen(cuit))
        prov = request.args.get("proveedor") or (provs[0] if provs else "")
        try:
            horas = max(0.0, min(500.0, float((request.args.get("horas") or "12").replace(",", "."))))
        except ValueError:
            horas = 12.0
        ajustes = {}
        for k, v in request.args.items():
            if k.startswith("v") and k[1:].isdigit() and v.strip():
                n = pav.numero(v)
                if n is not None:
                    ajustes[int(k[1:])] = n
        b = pav.borrador_lp(cuit, prov, request.args.get("desde", ""), request.args.get("hasta", ""), horas, ajustes) if prov else None
        return render_template("puesto_lp.html", c=info, p=pu.puestero(cuit), provs=provs, prov=prov, b=b)

    @app.route("/puesto/<cuit>/nocturna")
    @A.requiere_login
    def puesto_nocturna(cuit):
        from . import puesto_nocturna as pn
        info = _info(cuit)
        try:
            f = dt.date.fromisoformat(request.args.get("fecha") or dt.date.today().isoformat())
        except ValueError:
            f = dt.date.today()
        p = pu.puestero(cuit)
        sim = pn.generar(cuit, f, tope=p.get("nocturna_tope"))
        sim["conceptos"] = sim.get("conceptos") or pn.conceptos_de(cuit, f, len(sim.get("importes") or []),
                                                                  p.get("nocturna_concepto") or pn.CONCEPTO)
        sim["comprado"] = pu.productos_comprados(cuit, f)
        return render_template("puesto_nocturna.html", c=info, p=p, f=f, sim=sim,
                               hist=pn.historial(cuit), modos=pn.MODOS, hora=pn.HORA)

    @app.route("/puesto/<cuit>/acreditaciones", methods=["GET", "POST"])
    @A.requiere_login
    def puesto_acreditaciones(cuit):
        from . import puesto_avisos as pav
        info = _info(cuit)
        if request.method == "POST":
            A._controlar_csrf()
            try:
                if request.form.get("accion") == "borrar":
                    pu.borrar_acreditacion(cuit, request.form.get("fecha", ""), request.form.get("cuenta", ""),
                                           float(request.form.get("importe") or 0))
                    flash("Acreditación borrada", "ok")
                    return redirect(url_for("puesto_acreditaciones", cuit=cuit))
                filas = []
                cuenta = (request.form.get("cuenta") or "").strip()[:60]
                for a in [x for x in request.files.getlist("archivo") if x and x.filename][:10]:
                    filas += pav.leer_acreditaciones(pav.grilla(a.filename, a.read()[:15_000_000], a.mimetype or ""), cuenta or a.filename)
                texto = (request.form.get("texto") or "").strip()
                if texto:
                    filas += pav.leer_acreditaciones(pav.filas_de_texto(texto), cuenta)
                n = pu.agregar_acreditaciones(cuit, filas, session["usuario"])
                flash(f"{n} acreditaciones nuevas cargadas ({len(filas) - n} repetidas o sin datos)" if filas
                      else "No encontré fechas con importes", "ok" if n else "error")
            except (pav.ErrorAviso, pu.ErrorPuesto, ValueError) as e:
                flash(str(e), "error")
            return redirect(url_for("puesto_acreditaciones", cuit=cuit))
        hoy = dt.date.today()
        lista = pu.acreditaciones(cuit, (hoy.replace(day=1) - dt.timedelta(days=62)).isoformat())
        return render_template("puesto_acreditaciones.html", c=info, lista=list(reversed(lista)),
                               ajuste=pu.ajuste_acreditaciones(cuit, hoy))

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
