"""Pantallas del facturador (07/12/2026). Se registran desde app.py: facturador_web.registrar(app, módulo_app)."""
from __future__ import annotations

import datetime as dt
import json
import os
import secrets
import re

from flask import Response, abort, flash, redirect, render_template, request, session, url_for

from . import factura, facturador as fz


def registrar(app, A):
    def puede_admin():
        return session.get("rol") in ("admin", "supervisor")

    @app.route("/facturador", methods=["GET", "POST"])
    @A.requiere_login
    def facturador_lista():
        if request.method == "POST":
            A._controlar_csrf()
            if not puede_admin():
                abort(403)
            # 08/12/2026: también uno que no es cliente del monitoreo (Tallpir, Humaitá, el estudio): CUIT a mano
            cu = request.form.get("cuit_otro", "").strip() or request.form.get("cuit", "")
            rs = request.form.get("razon_social", "").strip() or next(
                (c.get("razon_social", "") for c in A.datos.lista_clientes() if c["cuit"] == fz._cuit(cu)), "")
            err = fz.alta_contribuyente(cu, rs,
                                        request.form.get("condicion", ""), request.form.get("pv", 0),
                                        request.form.get("ambiente", "produccion"))
            if err:
                flash(err, "error")
            else:
                A.usuarios.registrar(session["usuario"], "facturador: alta contribuyente", cu, A._ip())
                return redirect(url_for("facturador_cliente", cuit=fz._cuit(cu)))
        filas = [c for c in fz.contribuyentes() if A._puede(c["cuit"])]
        _rs = {c["cuit"]: c.get("razon_social", "") for c in A.datos.lista_clientes()}  # noqa
        for c in filas:                      # 08/12/2026: los dados de alta desde la lista quedaban sin nombre
            c["razon_social"] = c.get("razon_social") or _rs.get(c["cuit"], "")
        abiertos = [lo for lo in fz.lotes(abiertos=True) if A._puede(lo["cuit"])]
        for lo in abiertos:                  # 08/12/2026: lotes armados cuando el contribuyente no tenía razón social
            lo["razon_social"] = lo.get("razon_social") or _rs.get(lo["cuit"], "") or next(
                (c["razon_social"] for c in filas if c["cuit"] == lo["cuit"]), "")
        return render_template("facturador_lista.html", filas=filas, abiertos=abiertos, condiciones=fz.CONDICIONES,
                               es_admin=puede_admin(), clientes=[(c["cuit"], c.get("razon_social", "")) for c in A.datos.lista_clientes()])

    @app.route("/facturador/<cuit>", methods=["GET", "POST"])
    @A.requiere_login
    def facturador_cliente(cuit):
        info = A._cliente_info(cuit) if A.datos.CUIT_RE.match(cuit) else abort(404)
        if request.method == "POST":
            A._controlar_csrf()
            acc, f = request.form.get("accion"), request.form
            try:
                if acc in ("config", "marca", "cert_csr", "cert_subir", "cert_probar") and not puede_admin():
                    abort(403)          # 07/12/2026: configuración, emisión automática y certificado: admin/supervisor
                if acc == "cert_csr":
                    A.pedidos.encolar_facturador_cert(cuit, "csr", session["usuario"],
                                                      razon_social=fz.config(cuit)["razon_social"] or info.get("razon_social", ""))
                    flash("Pedido enviado: en un minuto aparece el .csr para bajar", "ok")
                elif acc == "cert_subir" and request.files.get("crt"):
                    crt = request.files["crt"].read(20001).decode("ascii", "replace")
                    if "BEGIN CERTIFICATE" not in crt or len(crt) > 20000:
                        flash("Ese archivo no es un certificado .crt de ARCA", "error")
                    else:
                        A.pedidos.encolar_facturador_cert(cuit, "certificado", session["usuario"], crt=crt,
                                                          ambiente=fz.config(cuit)["ambiente"])
                        flash("Certificado enviado al robot: en un minuto se ve si quedó guardado", "ok")
                elif acc == "cert_probar":
                    c = fz.config(cuit)
                    A.pedidos.encolar_facturador_cert(cuit, "probar", session["usuario"], ambiente=c["ambiente"], pv=c["pv"],
                                                      pv_e=c.get("pv_e") or 0)
                    flash("Prueba de conexión pedida", "ok")
                elif acc == "config":
                    c = fz.config(cuit)
                    c["pv"] = int(fz._num(f.get("pv")))
                    c["pv_e"] = int(fz._num(f.get("pv_e")))          # 09/12/2026: factura E
                    c["ambiente"] = "homologacion" if f.get("ambiente") == "homologacion" else "produccion"
                    c["activo"] = f.get("activo") == "1"
                    c["emision_automatica"] = f.get("emision_automatica") == "1"
                    if f.get("condicion") in fz.CONDICIONES:
                        c["condicion"] = f["condicion"]
                    # 08/12/2026: las actividades se editan como planilla (nombre, IVA, descripción; agregar y quitar)
                    if any(k.startswith("act-") for k in f):
                        viejas, nuevas, ren = list(c["actividades"]), {}, {}
                        for i in sorted({int(k.split("-")[1]) for k in f if k.startswith("act-") and k.split("-")[1].isdigit()}):
                            nom = re.sub(r"\s+", " ", f.get(f"act-{i}-nombre", "")).strip()[:60]
                            if not nom or f.get(f"act-{i}-quitar") or nom in nuevas:
                                continue
                            nuevas[nom] = {"iva": f.get(f"act-{i}-iva") if f.get(f"act-{i}-iva") in fz.IVAS else "21",
                                           "desc": (f.get(f"act-{i}-desc") or "").strip()[:250] or nom}
                            o = f.get(f"act-{i}-orig", "")
                            if o.isdigit() and int(o) < len(viejas):
                                ren[viejas[int(o)]] = nom            # renombrada: las fichas la siguen
                        if nuevas:
                            c["actividades"] = nuevas
                            for x in c["fichas"]:
                                x["actividad"] = ren.get(x.get("actividad"), x.get("actividad"))
                                if x.get("actividad") not in nuevas:
                                    x["actividad"] = next(iter(nuevas))
                    fz.guardar_config(c)
                    flash("Configuración guardada", "ok")
                elif acc == "marca":
                    c = fz.config(cuit)
                    lg = request.files.get("logo")
                    datos_m = f.to_dict()
                    datos_m["cond_venta"] = f.getlist("cond_venta")
                    err = factura.guardar_marca(c, datos_m, lg.read(400_001) if lg and lg.filename else None,
                                                lg.mimetype if lg and lg.filename else "")
                    if err:
                        flash(err, "error")
                    else:
                        fz.guardar_config(c)
                        flash("Diseño de la factura guardado", "ok")
                elif acc == "planilla":
                    filas = []
                    for i in sorted({int(k.split("-")[1]) for k in f if k.startswith("f-") and k.split("-")[1].isdigit()}):
                        filas.append({k[len(f"f-{i}-"):]: v for k, v in f.items() if k.startswith(f"f-{i}-")})
                    n, bajas, errs = fz.guardar_planilla(cuit, filas)
                    flash(f"Planilla guardada: {n} ficha(s)" + (f", {bajas} dada(s) de baja" if bajas else "")
                          + (". Con problemas: " + " · ".join(errs[:6]) if errs else ""), "error" if errs else "ok")
                elif acc == "ficha":
                    err = fz.guardar_ficha(cuit, f.to_dict())
                    flash(err or "Ficha guardada", "error" if err else "ok")
                elif acc == "agregar_sugeridos":
                    n, errs = fz.agregar_sugeridos(cuit, f.getlist("doc"), f.get("actividad", ""))
                    flash(f"{n} recurrente(s) agregado(s)" + (": " + " · ".join(errs[:5]) if errs else ""), "error" if errs else "ok")
                elif acc == "baja_ficha":
                    fz.baja_ficha(cuit, f.get("id", ""))
                elif acc == "importar" and request.files.get("archivo"):
                    r = fz.importar_agenda(cuit, request.files["archivo"].read())
                    flash(f"Agenda importada: {r['nuevas']} nuevas, {r['actualizadas']} actualizadas, "
                          f"{r['sin_dias']} sin días (no se emiten solas). " + " · ".join(r["errores"][:5]),
                          "error" if r["errores"] else "ok")
                elif acc == "semana":
                    hoy = dt.date.today()
                    lo = fz.armar_semana(cuit, hoy + dt.timedelta(days=4 - hoy.weekday()), session["usuario"])
                    return redirect(url_for("facturador_lote", lid=lo["id"]))
                elif acc == "act_inscripcion":
                    if not puede_admin():
                        abort(403)
                    flash(f"{fz.traer_actividades(cuit)} actividad(es) traídas de la inscripción en ARCA", "ok")
                elif acc == "leer_libre":                         # 12/12/2026 (Gaby): carga libre
                    from . import carga_libre
                    c = fz.config(cuit)
                    defecto = "Responsable Inscripto" if c["condicion"] == "RI" else "Consumidor Final"
                    filas = []
                    if (f.get("texto") or "").strip():
                        filas += carga_libre.leer_texto(f["texto"][:50_000], c["fichas"], defecto)
                    arch = request.files.get("archivo")
                    if arch and arch.filename:
                        filas += carga_libre.leer_archivo(arch.filename, arch.read(15_000_001)[:15_000_000],
                                                          arch.mimetype or "", c["fichas"], defecto)
                    if not filas:
                        flash("No encontré facturas para armar: cada renglón necesita al menos un importe "
                              "(por ejemplo «Juan Pérez $150.000 por honorarios»).", "error")
                    else:
                        tok = secrets.token_urlsafe(12)
                        os.makedirs(os.path.join(fz.BASE, "carga_libre"), exist_ok=True)
                        with open(os.path.join(fz.BASE, "carga_libre", f"{cuit}_{tok}.json"), "w", encoding="utf-8") as fh:
                            json.dump(filas[:60], fh, ensure_ascii=False)
                        A.usuarios.registrar(session["usuario"], "facturador: carga libre", f"{cuit} {len(filas)} filas", A._ip())
                        flash(f"Leí {len(filas)} factura(s). Revisalas abajo, corregí lo marcado y tocá «Armar la nueva "
                              "factura para revisar».", "ok")
                        return redirect(url_for("facturador_cliente", cuit=cuit, libre=tok) + "#facturas-sueltas")
                elif acc == "suelta":
                    if any(k.startswith("s-") for k in f):          # 08/12/2026: planilla de varias facturas
                        filas = [{k[len(f"s-{i}-"):]: v for k, v in f.items() if k.startswith(f"s-{i}-")}
                                 for i in sorted({int(k.split("-")[1]) for k in f if k.startswith("s-") and k.split("-")[1].isdigit()})]
                        lo = fz.facturas_sueltas(cuit, filas, session["usuario"])
                    else:
                        lo = fz.factura_suelta(cuit, f, session["usuario"])
                    A.usuarios.registrar(session["usuario"], "facturador: factura suelta", cuit, A._ip())
                    return redirect(url_for("facturador_lote", lid=lo["id"]))
                elif acc == "mes":
                    hoy = dt.date.today()
                    lo = fz.armar_mes(cuit, hoy.year, hoy.month, session["usuario"])
                    return redirect(url_for("facturador_lote", lid=lo["id"]))
                A.usuarios.registrar(session["usuario"], f"facturador: {acc}", cuit, A._ip())
            except Exception as e:                    # ErrorFacturador, ErrorPedido, ErrorCarga
                if not isinstance(e, (fz.ErrorFacturador, A.pedidos.ErrorPedido)) and type(e).__name__ != "ErrorCarga":
                    raise
                flash(str(e), "error")
            return redirect(url_for("facturador_cliente", cuit=cuit))
        c = fz.config(cuit)
        if not c["razon_social"] and info.get("razon_social"):
            c["razon_social"] = info["razon_social"]
            fz.guardar_config(c)              # 08/12/2026: queda guardada (la factura la necesita)
        editar = next((x for x in c["fichas"] if x["id"] == request.args.get("editar")), None)
        cert = fz.estado_certificado(cuit)
        try:                                 # 08/12/2026: el último pedido de certificado (en cola / error / terminado)
            cert["pedido"] = next((x for x in A.pedidos.estado() if x.get("cuit") == cuit
                                   and x.get("robot") == "facturador_cert"), None)
        except Exception:
            cert["pedido"] = None
        sugeridos = fz.sugerir_recurrentes(cuit) if request.args.get("sugerir") else None
        conocidos = fz.receptores_conocidos(cuit)
        libre = []
        tok = request.args.get("libre", "")
        if A.re.fullmatch(r"[\w-]{8,40}", tok or ""):
            try:
                with open(os.path.join(fz.BASE, "carga_libre", f"{cuit}_{tok}.json"), encoding="utf-8") as fh:
                    libre = json.load(fh)
            except (OSError, ValueError):
                libre = []
        return render_template("facturador_cliente.html", c=c, libre=libre, info=info, cert=cert, es_admin=puede_admin(), sugeridos=sugeridos, conocidos=conocidos, marca=factura.marca(c), arca=factura.datos_arca(cuit), mes_ref=fz.MES_REF, cond_venta=factura.COND_VENTA,
                               con_sesiones=any(x["tipo"] == "sesiones" and x["estado"] != "Baja" for x in c["fichas"]), fuentes=factura.FUENTES, lotes=fz.lotes(cuit)[:20], dias=fz.DIAS,
                               condiciones=fz.CONDICIONES, cond_receptor=fz.COND_RECEPTOR, ivas=fz.IVAS,
                               estados=fz.ESTADOS_FICHA, editar=editar, hoy=dt.date.today().isoformat())

    @app.route("/facturador/<cuit>/csr")
    @A.requiere_login
    def facturador_csr(cuit):
        if not A.datos.CUIT_RE.match(cuit) or not puede_admin() or not A._puede(cuit):
            abort(403)
        pem = fz.estado_certificado(cuit).get("csr")
        if not pem:
            abort(404)
        return Response(pem, mimetype="application/pkcs10",
                        headers={"Content-Disposition": f"attachment; filename=facturador_{cuit}.csr"})

    @app.route("/facturador/lote/<lid>/factura/<iid>")
    @A.requiere_login
    def facturador_factura(lid, iid):
        """La factura para ver / imprimir / guardar en PDF (antes de emitir: vista previa sin validez)."""
        try:
            lo = fz.lote(lid)
        except fz.ErrorFacturador:
            abort(404)
        if not lo or not A._puede(lo["cuit"]):
            abort(404)
        it = next((x for x in lo["items"] if x["id"] == iid), None)
        if not it:
            abort(404)
        c = fz.config(it.get("emisor") or lo["cuit"])
        return render_template("facturador_factura.html",
                               f=factura.datos(c, lo, it, vista_previa=not (it.get("resultado") or {}).get("ok")))

    @app.route("/f/<tok>")
    def facturador_compartida(tok):
        """La factura que abre el cliente desde el link de WhatsApp / mail (sin usuario; link privado que vence)."""
        r = fz.abrir_compartido(tok)
        if not r:
            abort(404)
        lo, it = r
        c = fz.config(it.get("emisor") or lo["cuit"])
        return render_template("facturador_factura.html", f=factura.datos(c, lo, it), publica=True)

    @app.route("/facturador/lote/<lid>/enviar/<iid>", methods=["GET", "POST"])
    @A.requiere_login
    def facturador_enviar(lid, iid):
        """Enviar una factura emitida: WhatsApp (abre el chat con el texto y el link) o mail (PDF adjunto, se confirma)."""
        try:
            lo = fz.lote(lid)
        except fz.ErrorFacturador:
            abort(404)
        if not lo or not A._puede(lo["cuit"]):
            abort(404)
        it = next((x for x in lo["items"] if x["id"] == iid), None)
        if not it or not (it.get("resultado") or {}).get("ok"):
            abort(404)
        grupo = fz.grupo_envio(lo, it, "whatsapp" if request.args.get("medio") == "whatsapp" else "mail")
        # 08/12/2026 (Gaby): elegir las facturas a mano (misma administración para varios contribuyentes) -> ?ids=a,b
        ids = [x for x in (request.args.get("ids") or "").split(",") if x]
        if ids:
            sel = [x for x in lo["items"] if x["id"] in ids and (x.get("resultado") or {}).get("ok")]
            grupo = sel or [it]
        base = (fz.URL_WEB or request.host_url).rstrip("/")
        links = [base + url_for("facturador_compartida", tok=fz.link_compartido(lid, x["id"])) for x in grupo]
        cto = fz.contacto(lo, it)
        if request.args.get("medio") == "whatsapp":
            import urllib.parse
            tel = re.sub(r"\D", "", request.args.get("tel") if request.args.get("tel") is not None else (cto["telefono"] or ""))
            if tel and not tel.startswith("54") and len(tel) <= 11:
                tel = "549" + tel.lstrip("0")
            A.usuarios.registrar(session["usuario"], "facturador: envío por WhatsApp", lo["cuit"], A._ip())
            return redirect(f"https://wa.me/{tel}?text=" + urllib.parse.quote(fz.texto_envio_grupo(lo, grupo, links)))
        if request.method == "POST":
            A._controlar_csrf()
            para = [x.strip() for x in re.split(r"[,;\s]+", request.form.get("para", "")) if x.strip()]
            if not para or not all(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", x) for x in para) or len(para) > 10:
                flash("Revisá los mails de destino", "error")
            else:
                c = fz.config(it.get("emisor") or lo["cuit"])
                docs = []
                for x in grupo:
                    html = render_template("facturador_factura.html", f=factura.datos(c, lo, x), publica=True, para_pdf=True)
                    nom = "Factura_" + re.sub(r"[^\w.-]", "_", (x["resultado"].get("numero") or x["id"]))
                    docs.append({"html": html, "nombre": nom[:80]})
                try:
                    A.pedidos.encolar_facturador_mail(lo["cuit"], para, request.form.get("asunto", "")[:200],
                                                      request.form.get("cuerpo", "")[:5000], docs[0]["html"],
                                                      docs[0]["nombre"], session["usuario"], extra=docs[1:])
                    A.usuarios.registrar(session["usuario"], "facturador: envío por mail", lo["cuit"], A._ip())
                    flash(f"Enviando {'la factura' if len(docs) == 1 else f'las {len(docs)} facturas'} a "
                          f"{', '.join(para)}: el robot arma el PDF y lo manda en un minuto", "ok")
                    return redirect(url_for("facturador_lote", lid=lid))
                except A.pedidos.ErrorPedido as e:
                    flash(str(e), "error")
        nums = ", ".join(x["resultado"].get("numero", "") for x in grupo)
        cuerpo = fz.texto_envio_grupo(lo, grupo).replace("te envío la", "te adjunto la").replace("te envío las", "te adjunto las")
        return render_template("facturador_enviar.html", lo=lo, it=it, grupo=grupo, para=cto["email"],
                               asunto=f"{'Factura' if len(grupo) == 1 else 'Facturas'} {nums} - {lo.get('razon_social') or ''}",
                               cuerpo=cuerpo)

    @app.route("/facturador/<cuit>/vista-previa")
    @A.requiere_login
    def facturador_vista_previa(cuit):
        if not A.datos.CUIT_RE.match(cuit) or not A._puede(cuit):
            abort(404)
        c = fz.config(cuit)
        letra = "A" if c["condicion"] == "RI" else "C"
        act = next(iter(c["actividades"].values()))
        it = {"id": "x", "letra": letra, "pv": c["pv"] or 1, "receptor": "CLIENTE DE EJEMPLO S A", "doc_nro": "30900066674",
              "cond_iva": "Responsable Inscripto", "desc": act.get("desc") or "Servicios profesionales.", "importe": 100000.0,
              "iva": act.get("iva", "21") if letra == "A" else "C", "moneda": "PES", "fecha_serv": dt.date.today().replace(day=1).isoformat()}
        lo = {"serv_hasta": dt.date.today().isoformat()}
        return render_template("facturador_factura.html", f=factura.datos(c, lo, it, vista_previa=True))

    @app.route("/facturador/lote/<lid>", methods=["GET", "POST"])
    @A.requiere_login
    def facturador_lote(lid):
        try:
            lo = fz.lote(lid)
        except fz.ErrorFacturador:
            abort(404)
        if not lo or not A._puede(lo["cuit"]):
            abort(404)
        if request.method == "POST":
            A._controlar_csrf()
            try:
                if request.form.get("accion") == "confirmar":
                    fz.confirmar(lid, session["usuario"], request.form)
                    flash("Confirmado: el robot está emitiendo. Actualizá en un minuto para ver los CAE.", "ok")
                    for t_ in fz.control_tope(lo):                 # 12/12/2026: factura igual, pero avisa
                        flash("⚠ " + t_["texto"], "error")
                elif request.form.get("accion") == "anular":
                    fz.anular(lid, session["usuario"])
                A.usuarios.registrar(session["usuario"], f"facturador lote: {request.form.get('accion')}", lid, A._ip())
            except Exception as e:                    # incluye ErrorPedido (bandeja no habilitada)
                flash(str(e), "error")
            return redirect(url_for("facturador_lote", lid=lid))
        tot, am, tres = {}, {}, {}
        for i in lo["items"]:
            r_ = i.get("resultado") or {}
            try:                                   # 08/12/2026 (Gaby): neto, IVA y total de cada factura y del lote
                am[i["id"]] = factura.importes(i, r_.get("total") if r_.get("ok") else None)
            except Exception:
                am[i["id"]] = None
            if i["incluir"] or r_.get("ok"):
                tot[i["moneda"]] = tot.get(i["moneda"], 0) + i["importe"]
                if am[i["id"]]:
                    t = tres.setdefault(i["moneda"], {"neto": 0.0, "iva": 0.0, "total": 0.0})
                    for k in t:
                        t[k] += am[i["id"]][k]
        _ok = [i for i in lo["items"] if (i.get("resultado") or {}).get("ok")]
        grupos = {i["id"]: [x["id"] for x in fz.grupo_envio(lo, i, "whatsapp")] for i in _ok}
        grupos_ml = {i["id"]: [x["id"] for x in fz.grupo_envio(lo, i, "mail")] for i in _ok}
        tels = {}
        for i in _ok:
            try:
                t_ = (fz.contacto(lo, i).get("telefono") or "").strip()
            except Exception:
                t_ = ""
            if t_:
                tels.setdefault(t_, []).append(i.get("receptor") or "")
        try:
            topes_ = fz.control_tope(lo) if lo.get("estado") not in ("emitido", "anulado") else []
        except Exception:
            topes_ = []
        return render_template("facturador_lote.html", lo=lo, topes=topes_, tot=tot, am=am, tres=tres, cond_venta=factura.COND_VENTA, grupos=grupos, grupos_ml=grupos_ml, tels=tels,
                               cv_defecto={x: factura.marca(fz.config(x))["cond_venta"]
                                           for x in {i.get("emisor") or lo["cuit"] for i in lo["items"]}})

    @app.route("/facturador/planilla/<cuit>/<per>", methods=["POST"])
    @A.requiere_login
    def facturador_planilla(cuit, per):
        A._controlar_csrf()
        if not A._puede_mono(cuit) or not A.re.fullmatch(r"\d{4}-\d{2}", per):
            abort(403)
        info = A._cliente_info(cuit)
        lo = fz.armar_planilla(cuit, per, info.get("razon_social", ""), session["usuario"])
        A.usuarios.registrar(session["usuario"], "facturador: armar monotributistas", f"{cuit} {per}", A._ip())
        return redirect(url_for("facturador_lote", lid=lo["id"]))
