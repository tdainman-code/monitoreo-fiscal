"""Pantallas de «Acreditaciones vs ventas» (18/12/2026, Gaby): lista de todos los clientes, detalle 12/24 meses con
justificados y marca, Excel y parámetros (solo administradores)."""
from __future__ import annotations

from io import BytesIO

from flask import abort, flash, redirect, render_template, request, send_file, session, url_for

from . import acred_ventas as av

SEMAFORO_TXT = {"verde": "🟢", "amarillo": "🟡", "rojo": "🔴", "sin_dato": "⚪"}
_ORDEN_COLOR = {"rojo": 0, "amarillo": 1, "verde": 2, "sin_dato": 3}


def _num(t) -> float | None:
    from .puesto_pileta import _num as n
    return n(t)


def registrar(app, A):
    @app.route("/acred_ventas", methods=["GET", "POST"])
    @A.requiere_login
    def acred_ventas():
        if request.method == "POST":          # 18/12/2026 (Gaby): bajar SIRCREB / SIRCUPA de los que no lo tienen
            A._controlar_csrf()
            if session.get("rol") != "admin":
                abort(403)
            meses = int(request.form.get("meses", "12") or 12)
            meses = meses if meses in (12, 24, 36) else 12
            f_enc = request.form.get("encargado", "")
            enc = A.usuarios.encargados()
            ok_, ya, mal = 0, 0, []
            for c in A.datos.lista_clientes(A._solo()):
                if f_enc and enc.get(c["cuit"], "") != f_enc:
                    continue
                try:
                    r = av.resumen_guardado(c["cuit"]) or av.resumen(c["cuit"])
                    if r["r12"]["meses_con_dato"] >= 12 and meses == 12:
                        ya += 1
                        continue
                    A.pedidos.encolar(c["cuit"], "sircreb", session["usuario"], periodo=A._ultimo_mes_cerrado(), meses=meses)
                    ok_ += 1
                except Exception as e:      # noqa: BLE001
                    mal.append(f"{c.get('razon_social') or c['cuit']}: {e}")
            A.usuarios.registrar(session["usuario"], f"acreditaciones vs ventas: pidió SIRCREB / SIRCUPA de {meses} meses "
                                 f"de {ok_} clientes", f_enc, A._ip())
            flash(f"Pedidos {ok_} SIRCREB / SIRCUPA de {meses} meses ({ya} ya tenían los 12 meses). Van de a uno, unos minutos "
                  "cada uno: conviene pedirlo después de las 18 o un fin de semana.", "ok")
            for m in mal[:5]:
                flash(m, "error")
            if len(mal) > 5:
                flash(f"… y {len(mal) - 5} más sin pedir", "error")
            return redirect(url_for("acred_ventas", encargado=f_enc))
        p = av.parametros()
        solo = A._solo()
        enc = A.usuarios.encargados()
        nombres = {u[0]: (u[1] or u[0]) for u in A.usuarios.listar()}
        f_enc, f_color = request.args.get("encargado", ""), request.args.get("color", "")
        filas = []
        for c in A.datos.lista_clientes(solo):
            if f_enc and enc.get(c["cuit"], "") != f_enc:
                continue
            try:
                r = av.resumen(c["cuit"], p=p)
            except Exception:       # noqa: BLE001  un cliente con datos rotos no tira la lista
                continue
            if f_color and r["r12"]["semaforo"] != f_color:
                continue
            filas.append({**c, **r, "encargado": nombres.get(enc.get(c["cuit"], ""), enc.get(c["cuit"], ""))})
        orden = request.args.get("orden", "excedente")      # 18/12/2026 (Gaby): de mayor a menor excedente, por defecto
        claves = {"excedente": lambda x: -x["r12"]["excedente_neto"],
                  "excedente24": lambda x: -x["r24"]["excedente_neto"],
                  "indice": lambda x: -(x["r12"]["indice_neto"] if x["r12"]["indice_neto"] is not None else -1),
                  "prioridad": lambda x: (x["prioridad"] != "alta", _ORDEN_COLOR[x["r12"]["semaforo"]], -x["r12"]["excedente_neto"])}
        orden = orden if orden in claves else "excedente"
        filas.sort(key=claves[orden])
        cuenta = {k: sum(1 for x in filas if x["r12"]["semaforo"] == k) for k in _ORDEN_COLOR}
        if request.args.get("excel"):
            return _excel_lista(filas)
        encs = sorted({u for u in enc.values() if u}, key=lambda u: nombres.get(u, u).upper())
        return render_template("acred_ventas.html", filas=filas, p=p, cuenta=cuenta, sem=SEMAFORO_TXT,
                               encargados=[(u, nombres.get(u, u)) for u in encs], f_enc=f_enc, f_color=f_color, orden=orden,
                               hasta=av.ultimo_mes_cerrado(), es_admin=session.get("rol") == "admin")

    @app.route("/cliente/<cuit>/acred_ventas", methods=["GET", "POST"])
    @A.requiere_login
    def cliente_acred_ventas(cuit):
        info = A._cliente_info(cuit)
        if request.method == "POST":
            A._controlar_csrf()
            acc = request.form.get("accion", "")
            try:
                if acc == "justificado":
                    av.agregar_justificado(cuit, request.form.get("periodo", ""), _num(request.form.get("importe")) or 0,
                                           request.form.get("tipo", ""), request.form.get("respaldo", ""),
                                           request.form.get("nota", ""), session["usuario"])
                    flash("Crédito justificado cargado", "ok")
                elif acc == "borrar":
                    av.borrar_justificado(cuit, int(request.form.get("id", "0") or 0))
                    flash("Crédito justificado borrado", "ok")
                elif acc == "marca":
                    av.poner_marca(cuit, request.form.get("marca", ""), session["usuario"])
                    flash("Marca guardada", "ok")
                elif acc == "rol_lp":
                    av.poner_rol_lp(cuit, request.form.get("rol_lp", ""), session["usuario"])
                    flash("Guardado: cómo se cuentan las LP del libro de ventas", "ok")
                A.usuarios.registrar(session["usuario"], f"acreditaciones vs ventas: {acc}", cuit, A._ip())
            except (av.ErrorAV, ValueError) as e:
                flash(str(e), "error")
            return redirect(url_for("cliente_acred_ventas", cuit=cuit, meses=request.args.get("meses", "12")))
        n = 24 if request.args.get("meses") == "24" else 12
        r = av.calcular(cuit)
        try:                                            # el Tablero queda al día con lo que se acaba de ver
            av.guardar_resumen(cuit, {k: r[k] for k in ("cuit", "r12", "r24", "marca", "informado_arca", "prioridad",
                                                       "monotributo", "fuente_ventas")})
        except OSError:
            pass
        filas = r["filas"][-n:]
        if request.args.get("excel"):
            return _excel_cliente(info, r, filas, n)
        return render_template("cliente_acred_ventas.html", c=info, r=r, filas=filas, n=n, res=r["r12"] if n == 12 else r["r24"],
                               sem=SEMAFORO_TXT, tipos=av.TIPOS_JUSTIFICADO, marcas=av.MARCAS, roles_lp=av.ROLES_LP,
                               periodo_txt=A.analisis.periodo_txt)

    @app.route("/acred_ventas/parametros", methods=["GET", "POST"])
    @A.requiere_admin
    def acred_ventas_parametros():
        if request.method == "POST":
            A._controlar_csrf()
            try:
                f = request.form
                av.guardar_parametros({**{k: _num(f.get(k)) for k in av.PARAMETROS_DEFECTO if k != "norma"},
                                       "norma": f.get("norma", "")}, session["usuario"])
                A.usuarios.registrar(session["usuario"], "acreditaciones vs ventas: parámetros", "", A._ip())
                flash("Parámetros guardados", "ok")
            except (av.ErrorAV, TypeError, ValueError) as e:
                flash(str(e) if isinstance(e, av.ErrorAV) else "Revisá los números", "error")
            return redirect(url_for("acred_ventas_parametros"))
        return render_template("acred_ventas_parametros.html", p=av.parametros())


def _libro():
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    return wb, Font


def _cerrar(wb, nombre: str):
    for ws in wb.worksheets:
        for fila in ws.iter_rows():
            for c in fila:
                c.font = c.font.copy(name="Arial")
    b = BytesIO()
    wb.save(b)
    return send_file(BytesIO(b.getvalue()), as_attachment=True, download_name=nombre,
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


_FMT = '#,##0.00;-#,##0.00;"-"'


def _excel_cliente(info, r, filas, n):
    wb, Font = _libro()
    ws = wb.active
    ws.title = f"{n} meses"
    ws.append([f"{info.get('razon_social') or ''} ({info['cuit']}): acreditaciones vs ventas facturadas, {n} meses hasta {r['hasta']}"])
    ws.append(["Acreditaciones: la mayor entre desagio SIRCREB/SIRCUPA, impuesto al cheque y extractos. "
               f"Ventas: total facturado menos notas de crédito ({r['fuente_ventas']})."])
    ws.append([])
    ws.append(["Mes", "Acreditaciones", "Origen", "Ventas facturadas", "Diferencia (+ excedente / − faltante)",
               "Diferencia acumulada", "Justificados", "Supera tope mensual"])
    for c in ws[4]:
        c.font = Font(bold=True)
    i0 = 5
    for i, f in enumerate(filas, start=i0):
        ws.append([f["periodo"], f["acreditaciones"] if f["acred_dato"] else None, f["origen"], f["ventas"],
                   f"=IF(AND(ISNUMBER(B{i}),ISNUMBER(D{i})),B{i}-D{i},\"\")",
                   f"=SUM($E${i0}:E{i})", f["justificados"] or None, "SÍ" if f["supera_tope"] else ""])
    u = i0 + len(filas) - 1
    ws.append(["Total", f"=SUMPRODUCT((B{i0}:B{u}<>\"\")*(D{i0}:D{u}<>\"\"),B{i0}:B{u})", None,
               f"=SUMPRODUCT((B{i0}:B{u}<>\"\")*(D{i0}:D{u}<>\"\"),D{i0}:D{u})", f"=SUM(E{i0}:E{u})", None,
               f"=SUMPRODUCT((B{i0}:B{u}<>\"\")*(D{i0}:D{u}<>\"\"),G{i0}:G{u})"])
    t = u + 1
    ws.append(["Índice acumulado bruto", f"=IF(D{t}>0,B{t}/D{t},\"\")"])
    ws.append(["Índice neto de justificados", f"=IF(D{t}>0,(B{t}-G{t})/D{t},\"\")"])
    ws.append(["(los totales e índices usan solo los meses que tienen acreditaciones y ventas)"])
    for fila in ws.iter_rows(min_row=i0, max_row=t):
        for c in fila[1:7]:
            if c.column != 3:
                c.number_format = _FMT
    for fila in ws.iter_rows(min_row=t, max_row=t + 2):
        fila[0].font = Font(bold=True)
    ws[f"B{t + 1}"].number_format = ws[f"B{t + 2}"].number_format = "0.00"
    for col, w in zip("ABCDEFGH", (24, 18, 18, 18, 22, 18, 14, 12)):
        ws.column_dimensions[col].width = w
    if r["justificados"]:
        w2 = wb.create_sheet("Justificados")
        w2.append(["Mes", "Importe", "Tipo", "Respaldo", "Nota", "Cargado por", "Fecha"])
        for c in w2[1]:
            c.font = Font(bold=True)
        for j in r["justificados"]:
            w2.append([j["periodo"], j["importe"], av.TIPOS_JUSTIFICADO.get(j["tipo"], j["tipo"]), j["respaldo"], j["nota"],
                       j["por"], j["fecha"][:10]])
            w2.cell(w2.max_row, 2).number_format = _FMT
    return _cerrar(wb, f"acreditaciones_vs_ventas_{info['cuit']}_{n}m.xlsx")


def _excel_lista(filas):
    wb, Font = _libro()
    ws = wb.active
    ws.title = "Acreditaciones vs ventas"
    ws.append(["Cliente", "CUIT", "Encargado", "Semáforo", "Índice 12 m (neto)", "Índice 24 m (neto)",
               "Excedente 12 m (neto)", "Supera tope (meses)", "Prioridad", "Marca",
               "Meses con excedente", "Tendencia (3 meses)", "Qué está pasando"])
    for c in ws[1]:
        c.font = Font(bold=True)
    for x in filas:
        ws.append([x.get("razon_social") or "", x["cuit"], x["encargado"], x["r12"]["semaforo"], x["r12"]["indice_neto"],
                   x["r24"]["indice_neto"], x["r12"]["excedente_neto"], ", ".join(x["informado_arca"]), x["prioridad"],
                   av.MARCAS.get(x["marca"], "") if x["marca"] else "",
                   f"{x['r12'].get('meses_excedente', 0)} de {x['r12']['meses_con_dato']}" if x["r12"]["meses_con_dato"] else "",
                   x["r12"].get("tendencia", ""), x["r12"].get("lectura", "")])
        ws.cell(ws.max_row, 5).number_format = ws.cell(ws.max_row, 6).number_format = "0.00"
        ws.cell(ws.max_row, 7).number_format = _FMT
    for col, w in zip("ABCDEFGHIJKLM", (38, 14, 16, 10, 12, 12, 18, 22, 10, 30, 12, 12, 80)):
        ws.column_dimensions[col].width = w
    return _cerrar(wb, "acreditaciones_vs_ventas.xlsx")
