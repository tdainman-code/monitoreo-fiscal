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


def sugerir_destinos(scth: dict, impuesto: str, saldo: float) -> list[dict]:
    """Deudas del mismo CUIT para aplicar el saldo: si el origen es de cargas sociales, primero las del F.931; la más
    vieja primero. Es una sugerencia: se corrige en la pantalla."""
    ss = impuesto.lstrip("0") in {c.lstrip("0") for c in f399_ss()}
    deudas = [m for m in scth.get("movimientos") or [] if (m.get("deuda") or 0) > 0
              and (not ss or m.get("impuesto", "").lstrip("0") in {c.lstrip("0") for c in f399_ss()})]
    out, resto = [], round(saldo, 2)
    for m in sorted(deudas, key=lambda m: (m.get("periodo") or "", m.get("impuesto") or "")):
        if resto <= 0 or len(out) >= f399.MAX_DESTINOS:
            break
        imp = round(min(resto, m["deuda"]), 2)
        out.append({"impuesto": m["impuesto"], "concepto": _cod(m.get("concepto")), "subconcepto": _cod(m.get("concepto")),
                    "periodo": _per(m.get("periodo")), "importe": imp, "deuda": m["deuda"]})
        resto = round(resto - imp, 2)
    return out


def f399_ss():
    from . import datos
    return datos.F931_COD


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
        return render_template("f399_lista.html", filas=filas, total=round(sum(f["sld"] for f in filas), 2),
                               n_clientes=len({f["cuit"] for f in filas}))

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
                 "o_importe": (s or {}).get("sld") or ""}
            for i, y in enumerate(sugerir_destinos(scth, imp, float((s or {}).get("sld") or 0)) if s else []):
                f.update({f"d{i}_{k}": y[k] for k in ("impuesto", "concepto", "subconcepto", "periodo", "importe")})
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
                        f["p_obligacion"] = f.get("p_obligacion") or ""
                        flash(f"Comprobante del VEP {j['vep']} leído. Falta el N° de tique y la sucursal del F.800 (el "
                              f"N° de transacción del VEP, {j['transaccion_vep']}, es otro número).", "error")
                    else:
                        flash("F.800 leído con IA: revisá los datos antes de armar el formulario.", "ok")
                except f399.ErrorF399 as e:
                    flash(str(e), "error")
            else:
                d = {"cuit": cuit, "nombre": f.get("nombre"), "firmante": f.get("firmante"), "caracter": f.get("caracter"),
                     "pago": {k: f.get(f"p_{k}", "") for k in ("fecha", "transaccion", "obligacion", "banco", "sucursal", "importe")},
                     "origen": {k: f.get(f"o_{k}", "") for k in ("impuesto", "concepto", "subconcepto", "periodo", "anticipo",
                                                                 "establecimiento", "determinado", "importe")},
                     "destinos": [{k: f.get(f"d{i}_{k}", "") for k in ("impuesto", "concepto", "subconcepto", "periodo",
                                                                        "anticipo", "establecimiento", "importe")}
                                  for i in range(f399.MAX_DESTINOS)]}
                try:
                    n = f399.normalizar(d)
                    contenido, nombre = f399.zip_archivos(n)
                    A.usuarios.registrar(session["usuario"], "armó F.399", f"{cuit} {n['origen']['impuesto']} {n['origen']['periodo']}", A._ip())
                    return Response(contenido, mimetype="application/zip",
                                    headers={"Content-Disposition": f'attachment; filename="{nombre}"'})
                except f399.ErrorF399 as e:
                    flash(str(e), "error")
        return render_template("f399_armar.html", c=info, cuit=cuit, f=f, n=f399.MAX_DESTINOS, caracteres=f399.CARACTERES,
                               saldos=scth.get("saldos_recuperar") or [], per=_per,
                               deudas=sorted([m for m in scth.get("movimientos") or [] if (m.get("deuda") or 0) > 0],
                                             key=lambda m: (m.get("periodo") or ""))[:60])
