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


def _cod_txt(t) -> str:
    m = re.match(r"\s*0*(\d+)", str(t or ""))
    return m[1] if m else ""


# 14/12/2026 (Gaby, PUNTO BAZAR): Cuentas Tributarias a veces trae el concepto en palabras («Intereses», «DDJJ») y el
# F.399 pide los códigos. Intereses resarcitorios de una DDJJ = concepto 19, subconcepto 51.
CONCEPTOS_TXT = [(r"punitori", None), (r"inter[eé]s", ("19", "51")), (r"ddjj|declaraci[oó]n jurada", ("19", "19"))]


def _cod_destino(concepto, subconcepto=None) -> tuple[str, str]:
    """(concepto, subconcepto) en códigos para el F.399. Vacíos si es algo que el operador tiene que completar."""
    c, sc = _cod_txt(concepto), _cod_txt(subconcepto)
    if c:
        return c, sc or c
    t = f"{concepto or ''} {subconcepto or ''}".lower()
    for pat, cods in CONCEPTOS_TXT:
        if re.search(pat, t):
            return cods or ("", "")
    return "19", "19"


def _deudas(scth: dict, cuit: str = "", ya: dict | None = None) -> list[dict]:
    """Destinos posibles (Gaby 13-14/12/2026): la deuda actual de Cuentas Tributarias, VENCIDA Y POR VENCER (anticipos e
    IVA del mes que se deben aunque no vencieron), los próximos vencimientos, y si no hay, la deuda histórica. Cada una
    dice si ya se le reimputó algo antes con el sistema (para no reimputar dos veces al mismo concepto)."""
    from . import datos
    filas = []
    sit = datos._leer(datos._ultimo(os.path.join(datos.DATOS, cuit, "situacion", "*", "resultado.json"))) or {} if cuit else {}
    sct = sit.get("sct") or {}
    for d in sct.get("deudas") or []:
        if (d.get("total") or 0) > 0:
            filas.append({"impuesto": _cod_txt(d.get("impuesto")), "nombre": re.sub(r"^\s*\d+\s*-\s*", "", str(d.get("impuesto") or "")),
                          "concepto": _cod_destino(d.get("concepto"), d.get("subconcepto"))[0], "subconcepto": _cod_destino(d.get("concepto"), d.get("subconcepto"))[1],
                          "periodo": str(d.get("periodo") or ""), "cuota": str(d.get("cuota") or "").lstrip("0") or "",
                          "deuda": float(d.get("total") or 0), "vence": str(d.get("vencimiento") or "")[:10],
                          "estado": "vencida" if d.get("vencida") else "por vencer"})
    vistos = {(f["impuesto"], f["periodo"], f["cuota"]) for f in filas}
    for v in sct.get("vencimientos") or []:
        k = (_cod_txt(v.get("impuesto")), str(v.get("periodo") or ""), str(v.get("cuota") or "").lstrip("0"))
        if k in vistos:
            continue
        vistos.add(k)
        filas.append({"impuesto": k[0], "nombre": re.sub(r"^\s*\d+\s*-\s*", "", str(v.get("impuesto") or "")),
                      "concepto": _cod_destino(v.get("concepto"))[0], "subconcepto": _cod_destino(v.get("concepto"))[1],
                      "periodo": k[1], "cuota": k[2], "deuda": 0.0, "vence": str(v.get("vencimiento") or "")[:10],
                      "estado": "próximo vencimiento (importe a definir)"})
    if not filas:
        for d in [d for d in (scth.get("deudas") or []) if (d.get("deuda") or 0) > 0] or \
                [m for m in scth.get("movimientos") or [] if (m.get("deuda") or 0) > 0]:
            filas.append({"impuesto": _cod_txt(d.get("impuesto")), "nombre": d.get("nombre") or "",
                          "concepto": _cod_destino(d.get("concepto"))[0], "subconcepto": _cod_destino(d.get("concepto"))[1],
                          "periodo": str(d.get("periodo") or ""), "cuota": str(d.get("cuota") or "").lstrip("0"),
                          "deuda": float(d.get("deuda") or 0), "vence": "", "estado": "deuda histórica"})
    ya = ya or {}
    out, vist = [], set()
    for f in sorted(filas, key=lambda m: (m["periodo"], m["impuesto"], m["cuota"])):
        k = (f["impuesto"], _per(f["periodo"]), f["cuota"])
        if k in vist:
            continue
        vist.add(k)
        f["ya"] = ya.get(k) or []
        out.append(f)
    return out[:80]


# ---- registro de lo reimputado con el sistema (14/12/2026, Gaby: «que no vuelva a reimputar al mismo concepto»)
def _registro_path(A) -> str:
    return os.path.join(os.environ.get("ROBOTS_WEB_DATOS", "/var/lib/robots-web"), "f399_registro.jsonl")


def registro(A, cuit: str) -> list[dict]:
    import json
    out = []
    try:
        with open(_registro_path(A), encoding="utf-8") as fh:
            for x in fh:
                try:
                    r = json.loads(x)
                except ValueError:
                    continue
                if r.get("cuit") == cuit:
                    out.append(r)
    except OSError:
        pass
    return out


def anotar(A, n: dict, usuario: str) -> None:
    import json
    import datetime as _dt
    r = {"fecha": _dt.datetime.now().isoformat(timespec="seconds"), "usuario": usuario, "cuit": n["cuit"],
         "origen": {k: n["origen"][k] for k in ("impuesto", "periodo", "importe")},
         "destinos": [{k: y.get(k) for k in ("impuesto", "concepto", "periodo", "anticipo", "importe")} for y in n["destinos"]],
         "transaccion": n["pago"].get("transaccion")}
    os.makedirs(os.path.dirname(_registro_path(A)), exist_ok=True)
    with open(_registro_path(A), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def _ya_destinos(regs: list[dict]) -> dict:
    ya: dict = {}
    for r in regs:
        for y in r.get("destinos") or []:
            k = (str(y.get("impuesto") or "").lstrip("0"), str(y.get("periodo") or ""), str(y.get("anticipo") or "").lstrip("0"))
            ya.setdefault(k, []).append(f"{r['fecha'][:10]} ({r.get('usuario')}): $ {float(y.get('importe') or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", "."))
    return ya


def registrar(app, A):
    @app.route("/f399")
    @A.requiere_login
    def f399_lista():
        filas = []
        for c in A.datos.lista_clientes(A._solo()):
            hechos = {(str(r["origen"]["impuesto"]).lstrip("0"), r["origen"]["periodo"]): r for r in registro(A, c["cuit"])}
            for s in (_scth(A, c["cuit"]).get("saldos_recuperar") or []):
                filas.append({"cuit": c["cuit"], "nombre": c.get("razon_social") or c["cuit"], "impuesto": s.get("impuesto"),
                              "detalle": s.get("nombre"), "periodo": _per(s.get("periodo")), "sld": s.get("sld") or 0,
                              "armado": hechos.get((str(s.get("impuesto") or "").lstrip("0"), _per(s.get("periodo"))))})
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
        regs = registro(A, cuit)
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
                    anotar(A, n, session["usuario"])
                    A.usuarios.registrar(session["usuario"], "armó F.399", f"{cuit} {n['origen']['impuesto']} {n['origen']['periodo']}", A._ip())
                    return Response(contenido, mimetype="application/zip",
                                    headers={"Content-Disposition": f'attachment; filename="{nombre}"'})
                except f399.ErrorF399 as e:
                    flash(str(e), "error")
        return render_template("f399_armar.html", c=info, cuit=cuit, f=f, n=f399.MAX_DESTINOS, caracteres=f399.CARACTERES,
                               saldos=scth.get("saldos_recuperar") or [], per=_per,
                               deudas=_deudas(scth, cuit, _ya_destinos(regs)), regs=regs)
