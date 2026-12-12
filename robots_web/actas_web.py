"""Pantallas del repositorio de actas (12/12/2026). Ver actas.py."""
from __future__ import annotations

import datetime as dt
import re

from flask import Response, abort, flash, redirect, render_template, request, send_file, session, url_for

from . import actas as ac


def es_juridica(cuit: str) -> bool:
    return bool(re.match(r"^(30|33|34)\d{9}$", cuit or ""))


def registrar(app, A):
    def _cliente(cuit):
        if not A.datos.CUIT_RE.match(cuit or "") or not A._puede(cuit):
            abort(404)
        return A._cliente_info(cuit)

    def _importar(cuit_fijo=None):
        arch = [(f.filename, f.read(25_000_001)) for f in request.files.getlist("archivos") if f and f.filename][:200]
        if not arch:
            flash("Elegí los archivos de las actas", "error")
            return
        clientes = [(c["cuit"], c.get("razon_social") or "") for c in A.datos.lista_clientes() if A._puede(c["cuit"])]
        r = ac.importar_lote(arch, clientes, session["usuario"], cuit_fijo)
        A.usuarios.registrar(session["usuario"], "actas: importar", f"{len(r['cargadas'])} cargadas", A._ip())
        flash(f"Actas cargadas en el historial: {len(r['cargadas'])}.", "ok")
        if r["sin_sociedad"]:
            flash("No encontré a qué cliente corresponden (subilas desde la pantalla de Actas de esa sociedad): "
                  + " · ".join(f"{a} ({d})" for a, d in r["sin_sociedad"][:15]), "error")
        if r["errores"]:
            flash("No se cargaron: " + " · ".join(f"{a}: {e}" for a, e in r["errores"][:15]), "error")

    @app.route("/actas", methods=["GET", "POST"])
    @A.requiere_login
    def actas_lista():
        """Todas las sociedades con datos de actas y sus recordatorios; y las jurídicas sin cargar."""
        if request.method == "POST":
            A._controlar_csrf()
            _importar()
            return redirect(url_for("actas_lista"))
        hoy = dt.date.today()
        cargadas = [c for c in ac.todas() if A._puede(c)]
        rs = {c["cuit"]: c.get("razon_social", "") for c in A.datos.lista_clientes()}
        filas = []
        for c in cargadas:
            d = ac.leer(c)
            filas.append({"cuit": c, "razon_social": d["sociedad"].get("denominacion") or rs.get(c, ""),
                          "tipo": d["sociedad"].get("tipo"), "n": len(d["actas"]), "recordatorios": ac.recordatorios(c, hoy)})
        orden = {"rojo": 0, "amarillo": 1, "gris": 2}
        filas.sort(key=lambda f: (min([orden[r["nivel"]] for r in f["recordatorios"]] or [3]), f["razon_social"]))
        sin = sorted(({"cuit": c, "razon_social": n} for c, n in rs.items()
                      if es_juridica(c) and c not in cargadas and A._puede(c)), key=lambda x: x["razon_social"])
        return render_template("actas_lista.html", filas=filas, sin=sin)

    @app.route("/cliente/<cuit>/actas", methods=["GET", "POST"])
    @A.requiere_login
    def actas_cliente(cuit):
        info = _cliente(cuit)
        if request.method == "POST":
            A._controlar_csrf()
            f = request.form
            try:
                if f.get("accion") == "sociedad":
                    ac.guardar_sociedad(cuit, f.to_dict())
                    flash("Datos de la sociedad guardados", "ok")
                elif f.get("accion") == "documento":
                    arch = request.files.get("archivo")
                    if not arch or not arch.filename:
                        raise ac.ErrorActas("Elegí el archivo")
                    r = ac.subir_documento(cuit, f.get("tipo_doc", ""), arch.filename, arch.read(25_000_001),
                                           session["usuario"], f.get("cierre_balance", ""))
                    A.usuarios.registrar(session["usuario"], "actas: documento", f"{cuit} {r.get('tipo')}", A._ip())
                    if r.get("tipo") == "balance":
                        faltan = [n for k, n in (("resultado", "el resultado del ejercicio"), ("patrimonio_neto", "el patrimonio neto"))
                                  if k not in r]
                        flash(f"Balance al {r['cierre'][8:]}/{r['cierre'][5:7]}/{r['cierre'][:4]} guardado"
                              + (f": resultado $ {r['resultado']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
                                 if "resultado" in r else "")
                              + (f". No encontré {' ni '.join(faltan)}: se completa a mano en el acta" if faltan else ""),
                              "error" if faltan else "ok")
                    else:
                        flash("Documento guardado. " + (f"Mandato de las autoridades: {r['ejercicios']} ejercicio(s)."
                              if r.get("ejercicios") else "Mandato por tiempo indeterminado." if r.get("indeterminado")
                              else "No encontré la duración del mandato: cargala a mano en los datos de la sociedad."),
                              "ok" if (r.get("ejercicios") or r.get("indeterminado")) else "error")
                elif f.get("accion") == "importar":
                    _importar(cuit)
                elif f.get("accion") == "nueva":
                    a = ac.nueva(cuit, f.get("tipo", ""), f.to_dict(), session["usuario"])
                    A.usuarios.registrar(session["usuario"], "actas: nueva", f"{cuit} {a['tipo']}", A._ip())
                    return redirect(url_for("acta_ver", cuit=cuit, aid=a["id"]))
            except ac.ErrorActas as e:
                flash(str(e), "error")
            return redirect(url_for("actas_cliente", cuit=cuit, tipo=f.get("tipo", "")))
        d = ac.leer(cuit)
        s = d["sociedad"]
        if not s.get("denominacion"):
            s["denominacion"] = info.get("razon_social", "")
        if not s.get("tipo"):
            rs = (info.get("razon_social") or "").upper()
            s["tipo"] = ("S.A.S." if re.search(r"\bS\.?\s?A\.?\s?S\.?$", rs) else "S.R.L." if re.search(r"S\.?\s?R\.?\s?L", rs)
                         else "S.A." if re.search(r"\bS\.?\s?A\.?$|SOCIEDAD AN[OÓ]NIMA", rs)
                         else "Fideicomiso" if "FIDEICOMISO" in rs else "")
        tipo = request.args.get("tipo") or ""
        cierre = ac.ultimo_cierre(s, dt.date.today())
        bal = (s.get("balances") or {}).get(cierre.isoformat()) if cierre else None
        mv, como = ac.vencimiento_mandato(d)
        return render_template("actas_cliente.html", c=info, s=s, bal=bal, mandato=(mv, como), designacion=ac.designacion(d), socios=ac.socios_calc(s), actas=d["actas"],
                               recordatorios=ac.recordatorios(cuit), modelos=ac.MODELOS, comunes=ac.CAMPOS_COMUNES,
                               tipo=tipo if tipo in ac.MODELOS else "", tipos=ac.TIPOS_SOCIEDAD,
                               cierre=cierre, hoy=dt.date.today().isoformat())

    @app.route("/cliente/<cuit>/actas/<aid>", methods=["GET", "POST"])
    @A.requiere_login
    def acta_ver(cuit, aid):
        info = _cliente(cuit)
        try:
            d, a = ac.acta(cuit, aid)
        except ac.ErrorActas:
            abort(404)
        if request.method == "POST":
            A._controlar_csrf()
            try:
                if request.files.get("escaneo") and request.files["escaneo"].filename:
                    e = request.files["escaneo"]
                    ac.guardar_escaneo(cuit, aid, e.filename, e.read(20_000_001), session["usuario"])
                    flash("Escaneo guardado", "ok")
                else:
                    ac.actualizar(cuit, aid, request.form.to_dict(), session["usuario"])
                    flash("Acta guardada", "ok")
                A.usuarios.registrar(session["usuario"], "actas: cambio", f"{cuit} {aid}", A._ip())
            except ac.ErrorActas as e:
                flash(str(e), "error")
            return redirect(url_for("acta_ver", cuit=cuit, aid=aid))
        return render_template("acta.html", c=info, a=a, estados=ac.ESTADOS)

    @app.route("/cliente/<cuit>/actas/<aid>/acta.docx")
    @A.requiere_login
    def acta_docx(cuit, aid):
        _cliente(cuit)
        try:
            _, a = ac.acta(cuit, aid)
            datos = ac.docx(cuit, aid)
        except ac.ErrorActas:
            abort(404)
        except ImportError:
            flash("El generador de Word todavía no está instalado en el servidor: copiá el texto", "error")
            return redirect(url_for("acta_ver", cuit=cuit, aid=aid))
        nombre = re.sub(r"[^\w]+", "_", f"Acta_{a['nombre']}_{a['fecha']}").strip("_") + ".docx"
        return Response(datos, mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": f"attachment; filename={nombre}"})

    @app.route("/cliente/<cuit>/actas/escaneo/<archivo>")
    @A.requiere_login
    def acta_escaneo(cuit, archivo):
        _cliente(cuit)
        try:
            ruta = ac.ruta_escaneo(cuit, archivo)
        except ac.ErrorActas:
            abort(404)
        try:
            return send_file(ruta, as_attachment=False, download_name=archivo)
        except OSError:
            abort(404)
