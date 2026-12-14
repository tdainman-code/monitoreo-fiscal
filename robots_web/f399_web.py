"""Pantallas del F.399 (reimputación de pagos): lista de saldos a recuperar y armado del formulario (13/12/2026)."""
from __future__ import annotations

import os
import re

from flask import Response, abort, flash, render_template, request, session

from . import f399


def _scth(A, cuit: str) -> dict:
    d = A.datos
    return d._leer(d._ultimo(os.path.join(d.DATOS, cuit, "sct_historico", "*.json"))) or {}


def _cod(concepto: str) -> str:
    m = re.match(r"\s*(\d+)", concepto or "")
    return m[1] if m else "19"


def _per(p: str) -> str:
    p = re.sub(r"\D", "", p or "")
    return f"{p[:4]}/{p[4:6]}" if len(p) >= 6 else ""


# Gaby 13/12/2026: el F.399 es para cargas sociales; Ganancias, Bienes Personales, IVA y los demás se imputan
# directamente en ARCA (Cuentas Tributarias → Transacciones → Compensación): se muestran aparte, debajo.
IMPUESTOS_F399 = {"301", "302", "312", "28", "351", "352"}


def prescripto(periodo: str, hoy=None) -> bool:
    """Gaby 13/12/2026: un saldo de más de 4 años ARCA ya no lo toma. Misma regla que el resto del sistema
    (datos._prescripto: 4 años desde el fin del período; los anuales, desde el 31/12)."""
    import datetime as _dt
    from . import datos
    p = re.sub(r"\D", "", str(periodo or "")).ljust(8, "0")[:8]
    return datos._prescripto(p, hoy or _dt.date.today())


def _va_por_f399(impuesto) -> bool:
    return str(impuesto or "").lstrip("0") in IMPUESTOS_F399


def _deudas(scth: dict) -> list[dict]:
    """Deudas del CUIT para elegir el destino: las del estado de cumplimiento («deudas», con cuota/anticipo) y, si no
    hay, las de los movimientos. 13/12/2026 (Gaby, DINAFER: ARCA mostraba 29 deudas y la pantalla «no hay deudas»)."""
    filas = [d for d in (scth.get("deudas") or []) if (d.get("deuda") or 0) > 0] or \
        [m for m in scth.get("movimientos") or [] if (m.get("deuda") or 0) > 0]
    vistos, out = set(), []
    for d in sorted(filas, key=lambda m: (m.get("periodo") or "", m.get("impuesto") or "", m.get("cuota") or "")):
        k = (d.get("impuesto"), d.get("periodo"), d.get("cuota"), round(d.get("deuda") or 0, 2))
        if k not in vistos:
            vistos.add(k)
            out.append(d)
    return out[:80]


def registrar(app, A):
    @app.route("/f399")
    @A.requiere_login
    def f399_lista():
        filas = []
        for c in A.datos.lista_clientes(A._solo()):
            for s in (_scth(A, c["cuit"]).get("saldos_recuperar") or []):
                filas.append({"cuit": c["cuit"], "nombre": c.get("razon_social") or c["cuit"], "impuesto": s.get("impuesto"),
                              "detalle": s.get("nombre"), "periodo": _per(s.get("periodo")), "sld": s.get("sld") or 0})
        filas.sort(key=lambda f: -f["sld"])
        for f in filas:
            f["prescripto"] = prescripto(f["periodo"])
        vivos = [f for f in filas if not f["prescripto"]]
        f399s = [f for f in vivos if _va_por_f399(f["impuesto"])]
        comp = [f for f in vivos if not _va_por_f399(f["impuesto"])]
        presc = [f for f in filas if f["prescripto"]]
        return render_template("f399_lista.html", filas=f399s, comp=comp, presc=presc, total=round(sum(f["sld"] for f in f399s), 2),
                               total_comp=round(sum(f["sld"] for f in comp), 2), total_presc=round(sum(f["sld"] for f in presc), 2),
                               n_clientes=len({f["cuit"] for f in f399s}), anios=4)

    @app.route("/f399/<cuit>", methods=["GET", "POST"])
    @A.requiere_login
    def f399_armar(cuit):
        if not A.datos.CUIT_RE.match(cuit or "") or not A._puede(cuit):
            abort(404)
        scth = _scth(A, cuit)
        info = A._cliente_info(cuit) or {}
        f = {k: v for k, v in request.form.items()} if request.method == "POST" else {}
        if request.method == "GET":                      # origen elegido en la lista
            imp, per = request.args.get("impuesto", ""), request.args.get("periodo", "")
            s = next((x for x in scth.get("saldos_recuperar") or [] if x.get("impuesto") == imp and _per(x.get("periodo")) == per), None)
            f = {"nombre": info.get("razon_social") or "", "o_impuesto": imp, "o_periodo": per,
                 "o_concepto": _cod((s or {}).get("concepto")), "o_subconcepto": _cod((s or {}).get("concepto")),
                 "o_importe": (s or {}).get("sld") or "", "o_saldo": (s or {}).get("sld") or ""}
            # los destinos los elige el encargado según el cliente (Gaby 13/12/2026): no se proponen
        if request.method == "POST":
            A._controlar_csrf()
            if request.form.get("accion") == "leer_f800":
                a = request.files.get("f800")
                try:
                    if not a or not a.filename:
                        raise f399.ErrorF399("Elegí el comprobante F.800 (PDF o foto)")
                    from . import carga_libre
                    j = f399.leer_f800(a.read()[:10_000_000], carga_libre.CLAVE_IMAGENES)
                    if j.get("cuit") and re.sub(r"\D", "", j["cuit"]) != cuit:
                        raise f399.ErrorF399(f"El F.800 es de otro CUIT ({j['cuit']})")
                    f.update({"p_fecha": j["fecha"], "p_transaccion": j["transaccion"], "p_banco": j["banco"],
                              "p_sucursal": j["sucursal"], "p_importe": j["importe"]})
                    for k in ("impuesto", "concepto", "subconcepto", "periodo", "anticipo"):
                        if j.get(k):
                            f[f"o_{k}"] = j[k]
                    if j.get("vep"):
                        flash(f"Comprobante del VEP {j['vep']} leído: revisá los datos. Adjuntalo junto con el F.399 en la "
                              "presentación.", "ok")
                    else:
                        flash("F.800 leído con IA: revisá los datos antes de armar el formulario.", "ok")
                except f399.ErrorF399 as e:
                    flash(str(e), "error")
            else:
                d = {"cuit": cuit, "nombre": f.get("nombre"), "firmante": f.get("firmante"), "caracter": f.get("caracter"),
                     "pago": {k: f.get(f"p_{k}", "") for k in ("fecha", "transaccion", "obligacion", "banco", "sucursal", "importe")},
                     "origen": {k: f.get(f"o_{k}", "") for k in ("impuesto", "concepto", "subconcepto", "periodo", "anticipo",
                                                                 "establecimiento", "determinado", "importe", "saldo")},
                     "destinos": [{k: f.get(f"d{i}_{k}", "") for k in ("impuesto", "concepto", "subconcepto", "periodo",
                                                                        "anticipo", "establecimiento", "importe")}
                                  for i in range(f399.MAX_DESTINOS)]}
                try:
                    n = f399.normalizar(d)
                    comp = None
                    a = request.files.get("comprobante")
                    if a and a.filename:
                        crudo = a.read()[:10_000_000]
                        try:
                            from . import carga_libre
                            leido = f399.leer_f800(crudo, carga_libre.CLAVE_IMAGENES)
                        except f399.ErrorF399:
                            leido = {}
                        dif = f399.controlar_comprobante(n, leido)
                        if dif and request.form.get("igual") != "1":
                            raise f399.ErrorF399("El comprobante de pago no coincide con lo cargado: " + "; ".join(dif)
                                                 + ". Corregí los datos, o tildá «armar igual» si está bien así.")
                        comp = (a.filename, crudo)
                    contenido, nombre = f399.zip_archivos(n, comp)
                    A.usuarios.registrar(session["usuario"], "armó F.399", f"{cuit} {n['origen']['impuesto']} {n['origen']['periodo']}", A._ip())
                    return Response(contenido, mimetype="application/zip",
                                    headers={"Content-Disposition": f'attachment; filename="{nombre}"'})
                except f399.ErrorF399 as e:
                    flash(str(e), "error")
        return render_template("f399_armar.html", c=info, cuit=cuit, f=f, n=f399.MAX_DESTINOS, caracteres=f399.CARACTERES,
                               saldos=scth.get("saldos_recuperar") or [], per=_per,
                               deudas=_deudas(scth))
