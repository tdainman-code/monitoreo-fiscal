"""Facturador del estudio: emisión por WSFE con el certificado de CADA contribuyente (Gaby 07/12/2026).

- La llave privada y el certificado de cada contribuyente se guardan CIFRADOS en la misma bóveda del Monitoreo
  (robots/almacen_claves.py), como accesos ARCA con detalle «WSFE llave» y «WSFE certificado <ambiente>».
  Nada de eso queda en disco: se escriben un momento en /var/lib/robots/facturador/arca/<cuit>/ (permisos 600)
  para pedir el ticket de ARCA y se borran al terminar. El ticket (dura 12 h) sí queda guardado: ARCA no da otro
  mientras el anterior esté vigente.
- No se usa ningún certificado del estudio: cada uno factura con lo suyo.
- Un renglón ya emitido no se vuelve a emitir (registro emitidos.json). Si se corta la comunicación, arca_fe verifica
  en ARCA si el número quedó autorizado antes de dar error.

Pedido (lo deja la web): {"robot": "facturador_emitir", "lote", "items": [...], "serv_hasta"}
Resultado: PUBLICO/facturador/<lote>.json  {id_renglón: {ok, numero, cae, vto, ...} | {ok: false, error, dudoso}}

Puesta en marcha de un contribuyente (una sola vez, en la máquina robots):
  python3 -m robots.facturador_emitir csr <CUIT> "<RAZÓN SOCIAL>"
      → genera la llave (queda en la bóveda) y deja el pedido .csr en /var/lib/robots/facturador/csr/
      → en ARCA, con la clave fiscal DEL CONTRIBUYENTE: Administración de Certificados Digitales → alias → subir el
        .csr → bajar el .crt; Administrador de Relaciones → adherir «Facturación electrónica» (wsfe) a ese alias;
        y en «Administración de puntos de venta» crear un punto de venta «Factura electrónica - Web Services».
  python3 -m robots.facturador_emitir certificado <CUIT> /ruta/al/archivo.crt [produccion|homologacion]
  python3 -m robots.facturador_emitir probar <CUIT>            (último número autorizado y cotización)
  python3 -m robots.facturador_emitir estado <CUIT>
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import re
import sys

from . import almacen_claves as boveda
from . import arca_fe

BASE = os.environ.get("ROBOTS_FACTURADOR", "/var/lib/robots/facturador")
PUBLICO = os.environ.get("ROBOTS_PUBLICO", "/var/lib/robots/publico")
DET_LLAVE = "WSFE llave"
TIPO = {"A": 1, "B": 6, "C": 11, "E": 19}
COND = {"Consumidor Final": 5, "Responsable Inscripto": 1, "Monotributo": 6, "IVA Exento": 4, "Cliente del Exterior": 9}
ALIC = {"exento": -1, "0": 0, "10.5": 10.5, "21": 21}


def _det_cert(ambiente: str) -> str:
    return f"WSFE certificado {ambiente}"


def _leer(ruta, defecto):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


def _guardar(ruta, d) -> None:
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    if os.path.dirname(ruta).startswith(PUBLICO):
        try:                         # 08/12/2026: la web (grupo robotsweb) tiene que poder entrar a publico/facturador
            os.chmod(os.path.dirname(ruta), 0o2750)
        except OSError:
            pass
    with open(ruta + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.chmod(ruta + ".tmp", 0o640)
    os.replace(ruta + ".tmp", ruta)


# ---------------------------------------------------------------- certificado en la bóveda
def generar_csr(cuit: str, razon_social: str) -> str:
    """Genera la llave en un lugar temporal, la guarda cifrada en la bóveda y deja el .csr para subir a ARCA."""
    import tempfile
    cuit = re.sub(r"\D", "", cuit)
    try:
        boveda.obtener_clave(cuit, "ARCA", "facturador: ver si ya hay llave", DET_LLAVE)
        raise boveda.ErrorAlmacen("Ese contribuyente ya tiene llave WSFE en la bóveda. Si hay que rehacerla, "
                                  "borrarla primero a mano (y pedir certificado nuevo en ARCA).")
    except boveda.ErrorAlmacen as e:
        if "ya tiene llave" in str(e):
            raise
    with tempfile.TemporaryDirectory() as tmp:
        pem = arca_fe.generar_csr(tmp, "x", cuit, razon_social, f"facturador{cuit}")
        llave = open(os.path.join(tmp, "arca", "x", "clave.key")).read()
    boveda.guardar_acceso(cuit, "ARCA", cuit, llave, detalle=DET_LLAVE, metodo="Certificado")
    ruta = os.path.join(BASE, "csr", f"{cuit}.csr")
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    open(ruta, "wb").write(pem)
    return ruta


def guardar_certificado(cuit: str, contenido: bytes, ambiente: str = "produccion") -> dict:
    """Valida que el .crt sea de la llave de la bóveda (y del CUIT en producción) y lo guarda cifrado."""
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    cuit = re.sub(r"\D", "", cuit)
    _, llave, _ = boveda.obtener_clave(cuit, "ARCA", "facturador: validar certificado", DET_LLAVE)
    try:
        cert = x509.load_pem_x509_certificate(contenido)
    except ValueError:
        cert = x509.load_der_x509_certificate(contenido)
    key = serialization.load_pem_private_key(llave.encode(), None)
    pub = lambda k: k.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    if pub(cert.public_key()) != pub(key.public_key()):
        raise ValueError("Ese certificado no corresponde a la llave de este contribuyente (¿es de otro?).")
    sn = " ".join(a.value for a in cert.subject.get_attributes_for_oid(x509.oid.NameOID.SERIAL_NUMBER))
    if ambiente == "produccion" and cuit not in re.sub(r"\D", "", sn):
        raise ValueError(f"El certificado es de «{sn}», no del CUIT {cuit}.")
    pem = cert.public_bytes(serialization.Encoding.PEM).decode()
    boveda.guardar_acceso(cuit, "ARCA", cuit, pem, detalle=_det_cert(ambiente), metodo="Certificado")
    return {"sujeto": sn, "vence": cert.not_valid_after_utc.strftime("%Y-%m-%d")}


@contextlib.contextmanager
def cliente(cuit: str, ambiente: str, motivo: str):
    """Cliente WSFE con la llave y el certificado del contribuyente, que existen en disco solo mientras dura el bloque."""
    cuit = re.sub(r"\D", "", cuit)
    _, llave, _ = boveda.obtener_clave(cuit, "ARCA", motivo, DET_LLAVE)
    _, cert, _ = boveda.obtener_clave(cuit, "ARCA", motivo, _det_cert(ambiente))
    carp = arca_fe.carpeta(BASE, cuit)
    rutas = [os.path.join(carp, "clave.key"), os.path.join(carp, f"{ambiente}.crt")]
    try:
        for r, txt in zip(rutas, (llave, cert)):
            fd = os.open(r, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(txt)
        yield arca_fe.Cliente(BASE, cuit, cuit, ambiente)
    finally:
        for r in rutas:
            try:
                with open(r, "r+b") as f:          # se pisa antes de borrar
                    f.write(b"\0" * os.path.getsize(r))
                os.remove(r)
            except OSError:
                pass


# ---------------------------------------------------------------- armar el comprobante
def armar(it: dict, hoy: dt.date, cotiz: float, serv_hasta: str = "") -> dict:
    letra = it["letra"]
    alic = ALIC.get(str(it["iva"]), 0)
    precio = float(it["importe"])
    if letra == "B" and alic not in (-1, 0):
        precio = precio / (1 + alic / 100)         # en la B el valor de la ficha es el precio final
    tot = arca_fe.calcular([{"cantidad": 1, "precio_unit": precio, "alicuota": alic}], letra)
    total = arca_fe.r2(tot["neto"] + tot["iva"] + tot["exento"] + tot["no_gravado"])
    doc_tipo, doc_nro = arca_fe.documento(it.get("doc_nro") or "")
    fs = (it.get("fecha_serv") or hoy.isoformat()).replace("-", "")
    fh = (it.get("serv_hasta") or serv_hasta or it.get("fecha_serv") or hoy.isoformat()).replace("-", "")  # 08/12: por renglón
    return {"pv": int(it["pv"]), "tipo": TIPO[letra], "concepto": int(it.get("concepto") or 2), "doc_tipo": doc_tipo,
            "doc_nro": doc_nro, "fecha": hoy.strftime("%Y%m%d"), "total": total, "neto": tot["neto"],
            "iva": tot["iva"], "exento": tot["exento"], "no_gravado": tot["no_gravado"], "tributos": 0.0,
            "alicuotas": tot["alicuotas"] if letra != "C" else {}, "serv_desde": fs, "serv_hasta": max(fs, fh),
            "vto_pago": hoy.strftime("%Y%m%d"), "moneda": it["moneda"], "cotiz": cotiz,
            "misma_moneda": it["moneda"] != "PES", "cond_iva": COND.get(it.get("cond_iva"), 5)}


def _norm(t: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().upper()
    return re.sub(r"[^A-Z0-9 ]", " ", re.sub(r"\s+", " ", t)).strip()


def _paramfex(cli, ambiente: str) -> dict:
    """Países y CUIT país de ARCA (exportación), guardados una semana."""
    ruta = os.path.join(BASE, f"fex_param_{ambiente}.json")
    d = _leer(ruta, {})
    if d.get("fecha", "") >= (dt.date.today() - dt.timedelta(days=7)).isoformat() and d.get("paises"):
        return d
    d = {"fecha": dt.date.today().isoformat(), "paises": cli.fex_paises(), "cuits": cli.fex_cuit_paises()}
    _guardar(ruta, d)
    return d


def pais_fex(param: dict, pais: str, tipo_persona: str = "") -> tuple[int, int]:
    """(Dst_cmp, Cuit_pais_cliente) a partir del nombre del país ("España", "Uruguay") y el tipo de persona."""
    n = _norm(pais)
    if not n:
        raise arca_fe.ErrorArca("Falta el país del cliente del exterior")
    pa = [c for c, ds in param["paises"] if _norm(ds) == n] or [c for c, ds in param["paises"] if n in _norm(ds)]
    if not pa:
        raise arca_fe.ErrorArca(f"El país «{pais}» no está en la lista de ARCA (exportación): escribilo como ARCA, "
                                "p. ej. ESPAÑA, URUGUAY, ESTADOS UNIDOS")
    cu = [(c, _norm(ds)) for c, ds in param["cuits"] if _norm(ds).startswith(n) or n in _norm(ds)]
    juri = "JURIDICA" in _norm(tipo_persona) or "EMPRESA" in _norm(tipo_persona)
    pref = [c for c, ds in cu if ("JURIDICA" in ds) == juri and ("FISICA" in ds or "JURIDICA" in ds)]
    elegido = (pref or [c for c, _ in cu] or [0])[0]
    if not elegido:
        raise arca_fe.ErrorArca(f"ARCA no tiene CUIT genérica para «{pais}» (exportación)")
    return int(pa[0]), int(elegido)


def armar_e(it: dict, hoy: dt.date, cotiz: float, param: dict) -> dict:
    """Factura E de exportación de servicios: un solo renglón, sin IVA."""
    dst, cuit_pais = pais_fex(param, it.get("pais"), it.get("tipo_persona_ext"))
    if not (it.get("domicilio_ext") or "").strip():
        raise arca_fe.ErrorArca("Falta el domicilio del cliente del exterior")
    total = arca_fe.r2(float(it["importe"]))
    return {"pv": int(it["pv"]), "fecha": hoy.strftime("%Y%m%d"), "dst_pais": dst, "cuit_pais": cuit_pais,
            "cliente": it.get("receptor") or "", "domicilio": it["domicilio_ext"], "id_impositivo": it.get("id_fiscal_ext") or "",
            "moneda": it["moneda"], "cotiz": cotiz if it["moneda"] != "PES" else 1.0, "total": total,
            "desc": it.get("desc") or "", "fecha_pago": hoy.strftime("%Y%m%d"), "misma_moneda": it["moneda"] != "PES",
            "forma_pago": ", ".join(it.get("cond_venta") or [])}


def _publicar(lote: str, res: dict) -> None:
    ruta = os.path.join(PUBLICO, "facturador", f"{lote}.json")
    previo = _leer(ruta, {})
    previo.update(res)
    _guardar(ruta, previo)


def procesar(p: dict, hoy: dt.date | None = None, fabrica=None) -> str:
    """Emite los renglones del pedido. `fabrica(cuit, ambiente)` permite probar sin ARCA."""
    hoy = hoy or dt.date.today()
    fabrica = fabrica or (lambda c, a: cliente(c, a, f"facturador lote {p['lote']}"))
    reg_ruta = os.path.join(BASE, "emitidos.json")
    hechos = _leer(reg_ruta, {})
    ok = err = 0
    grupos: dict[tuple, list] = {}
    for it in p["items"]:
        grupos.setdefault((it["emisor"], it["ambiente"]), []).append(it)
    for (emisor, amb), its in grupos.items():
        res = {}
        try:
            with fabrica(emisor, amb) as cli:
                cotiz = {}
                for it in its:
                    if (hechos.get(it["id"]) or {}).get("ok") or (hechos.get(it["id"]) or {}).get("dudoso"):
                        res[it["id"]] = hechos[it["id"]]           # nunca dos veces el mismo renglón
                        continue
                    try:
                        if it["letra"] == "E":                      # 09/12/2026: exportación por WSFEX
                            if it["moneda"] != "PES" and ("E", it["moneda"]) not in cotiz:
                                cotiz[("E", it["moneda"])] = cli.fex_cotizacion(it["moneda"])[0]
                            c = armar_e(it, hoy, cotiz.get(("E", it["moneda"]), 1.0), _paramfex(cli, amb))
                            r = cli.fex_autorizar(c)
                        else:
                            if it["moneda"] != "PES" and it["moneda"] not in cotiz:
                                cotiz[it["moneda"]] = cli.cotizacion(it["moneda"])[0]
                            c = armar(it, hoy, cotiz.get(it["moneda"], 1.0), p.get("serv_hasta") or "")
                            r = cli.autorizar(c)
                        res[it["id"]] = {"ok": True, "numero": f"{it['letra']} {c['pv']:05d}-{r['numero']:08d}",
                                         "nro": r["numero"], "cae": r["cae"], "vto": r["vto"], "fecha": hoy.isoformat(),
                                         "total": c["total"], "moneda": c["moneda"], "cotiz": c["cotiz"],
                                         "obs": r.get("obs") or []}
                        ok += 1
                    except arca_fe.ErrorArca as e:
                        res[it["id"]] = {"ok": False, "error": str(e)[:400], "dudoso": e.dudoso}
                        err += 1
                        if e.dudoso:
                            break          # comunicación dudosa: no seguir con ese emisor hasta verificar
                    hechos[it["id"]] = res[it["id"]]
                    _guardar(reg_ruta, hechos)
                    _publicar(p["lote"], {it["id"]: res[it["id"]]})
        except (boveda.ErrorAlmacen, arca_fe.ErrorArca, OSError) as e:
            for it in its:
                if it["id"] not in res:
                    res[it["id"]] = {"ok": False, "error": f"{type(e).__name__}: {e}"[:400], "dudoso": False}
                    err += 1
        _publicar(p["lote"], res)
    return f"OK {ok} emitidas" + (f", {err} con error" if err else "")


# ---------------------------------------------------------------- certificado desde la web (07/12/2026)
def _estado_cert(cuit: str) -> dict:
    est = {}
    for clave, det in (("llave", DET_LLAVE), ("produccion", _det_cert("produccion")), ("homologacion", _det_cert("homologacion"))):
        try:
            boveda.obtener_clave(cuit, "ARCA", "facturador: estado", det)
            est[clave] = True
        except boveda.ErrorAlmacen:
            est[clave] = False
    return est


def tramite(p: dict) -> str:
    """Pedido 'facturador_cert' de la web: csr | certificado | probar | estado. La llave nunca sale de la bóveda;
    a la web solo vuelven el .csr (público), el estado y el resultado, en publico/facturador/cert_<cuit>.json."""
    cuit, acc = p["cuit"], p["accion"]
    ruta = os.path.join(PUBLICO, "facturador", f"cert_{cuit}.json")
    pub = _leer(ruta, {})
    try:
        if acc == "csr":
            r = generar_csr(cuit, p.get("razon_social") or cuit)
            pub["csr"] = open(r, encoding="ascii").read()
            msg = "OK pedido de certificado (.csr) generado: bajalo y subilo en ARCA"
        elif acc == "certificado":
            r = guardar_certificado(cuit, p["crt"].encode(), p.get("ambiente") or "produccion")
            msg = f"OK certificado guardado en la bóveda: {r['sujeto']}, vence {r['vence']}"
        elif acc == "probar":
            with cliente(cuit, p.get("ambiente") or "produccion", "facturador: prueba desde la web") as cli:
                partes = [f"ARCA {cli.dummy()}", f"dólar {cli.cotizacion('DOL')}"]
                if int(p.get("pv") or 0):
                    partes.append(f"último B del punto de venta {p['pv']}: {cli.ultimo(int(p['pv']), 6)}")
                if int(p.get("pv_e") or 0):               # 09/12/2026: punto de venta de exportación (factura E)
                    try:
                        partes.append(f"último E del punto de venta {p['pv_e']}: {cli.fex_ultimo(int(p['pv_e']))}")
                    except arca_fe.ErrorArca as e:
                        partes.append(f"factura E: {e}")
            msg = "OK conexión: " + "; ".join(str(x) for x in partes)
        else:
            msg = "OK estado"
    except Exception as e:                # 08/12/2026: siempre queda anotado en la pantalla, sea cual sea el error
        msg = f"error: {type(e).__name__}: {e}"
    pub.update({"estado": _estado_cert(cuit), "ultimo": msg[:400], "fecha": dt.datetime.now().isoformat(timespec="seconds")})
    _guardar(ruta, pub)
    return msg


# ---------------------------------------------------------------- factura por mail (08/12/2026)
def pdf_desde_html(html: str, ruta: str) -> None:
    """Imprime la factura (el mismo HTML que se ve en la web) a PDF A4 con Chromium."""
    from playwright.sync_api import sync_playwright
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=True)
        try:
            pg = b.new_page()
            pg.set_content(html, wait_until="load", timeout=30_000)
            try:
                pg.wait_for_load_state("networkidle", timeout=8_000)       # la letra de Google Fonts, si hay internet
            except Exception:
                pass
            pg.pdf(path=ruta, format="A4", print_background=True, margin={"top": "12mm", "bottom": "12mm",
                                                                           "left": "12mm", "right": "12mm"})
        finally:
            b.close()


def mandar_por_mail(p: dict) -> str:
    from . import avisos
    rutas = []
    for d in [{"html": p["html"], "nombre": p["nombre"]}] + list(p.get("extra") or []):   # 08/12/2026: varias por mail
        ruta = os.path.join(BASE, "pdf", p["cuit"], f"{d['nombre']}.pdf")
        pdf_desde_html(d["html"], ruta)
        rutas.append(ruta)
    avisos.encolar_mail(p["para"], p["asunto"] or p["nombre"].replace("_", " "), p["cuerpo"], adjuntos=rutas,
                        motivo=f"factura {p['nombre']} de {p['cuit']} (la mandó {p.get('por')})")
    avisos.enviar_cola()
    return f"OK factura enviada a {', '.join(p['para'])}"


# ---------------------------------------------------------------- consola
def _main():
    a = sys.argv[1:]
    if len(a) >= 3 and a[0] == "csr":
        print("Pedido de certificado:", generar_csr(a[1], " ".join(a[2:])))
    elif len(a) >= 3 and a[0] == "certificado":
        r = guardar_certificado(a[1], open(a[2], "rb").read(), a[3] if len(a) > 3 else "produccion")
        print(f"Certificado guardado en la bóveda: {r['sujeto']}, vence {r['vence']}")
    elif len(a) >= 2 and a[0] == "probar":
        amb = a[3] if len(a) > 3 else "produccion"
        with cliente(a[1], amb, "facturador: prueba") as cli:
            print("ARCA:", cli.dummy())
            print("Cotización dólar:", cli.cotizacion("DOL"))
            if len(a) > 2:
                print(f"Último B del punto de venta {a[2]}:", cli.ultimo(int(a[2]), 6))
    elif len(a) >= 2 and a[0] == "estado":
        for det in (DET_LLAVE, _det_cert("produccion"), _det_cert("homologacion")):
            try:
                boveda.obtener_clave(a[1], "ARCA", "facturador: estado", det)
                print(f"{det}: cargado")
            except boveda.ErrorAlmacen:
                print(f"{det}: falta")
    else:
        print(__doc__)


if __name__ == "__main__":
    _main()
