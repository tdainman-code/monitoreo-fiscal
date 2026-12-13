"""Pantalla para controlar el archivo de ventas del Portal IVA (RG 3685) antes de presentarlo (13/12/2026)."""
from __future__ import annotations

from flask import render_template, request, session

from . import portal_iva as pi


def registrar(app, A):
    @app.route("/portal_iva/control", methods=["GET", "POST"])
    @A.requiere_login
    def portal_iva_control():
        r, error, info = None, "", {}
        if request.method == "POST":
            A._controlar_csrf()
            archivos = [x for x in request.files.getlist("archivo") if x and x.filename][:4]
            try:
                if not archivos:
                    raise pi.ErrorPortal("Elegí el TXT de alícuotas de ventas (y, si lo tenés, el de comprobantes)")
                alic = cbtes = None
                cuit, per = request.form.get("cuit", "").strip(), request.form.get("periodo", "").strip()
                for a in archivos:
                    crudo = a.read()[:30_000_000]
                    t = pi.tipo_archivo(crudo)
                    if t == "alicuotas":
                        alic = pi.leer_alicuotas(crudo)
                    elif t == "comprobantes":
                        cbtes = pi.leer_comprobantes(crudo)
                    else:
                        raise pi.ErrorPortal(f"{a.filename}: no es un TXT de ventas del Portal IVA (alícuotas de 62 "
                                             "caracteres o comprobantes de 266)")
                    c2, p2 = pi.cuit_periodo_de_nombre(a.filename)
                    cuit, per = cuit or c2, per or p2
                cuit = "".join(ch for ch in cuit if ch.isdigit())
                if cuit and not A._puede(cuit):
                    raise pi.ErrorPortal("Ese CUIT no está en tu cartera")
                from . import puesto
                emit = puesto._mis_comprobantes(cuit, per) if cuit and per else None
                es_puestero = bool(cuit) and cuit in puesto.puesteros()
                r = pi.controlar(alic, cbtes, emit, puestero=es_puestero, pv_otras=puesto.pv_otras(cuit) if es_puestero else None)
                info = {"cuit": cuit, "periodo": per, "puestero": es_puestero, "mc": emit is not None,
                        "cliente": (A._cliente_info(cuit) or {}).get("razon_social") if cuit else ""}
                A.usuarios.registrar(session["usuario"], "control archivo Portal IVA", f"{cuit} {per}", A._ip())
            except pi.ErrorPortal as e:
                error = str(e)
        return render_template("portal_iva_control.html", r=r, error=error, info=info)
