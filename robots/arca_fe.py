"""(Copiado del sistema Peuya v0.20.1 el 07/12/2026 para el facturador del estudio; mantener igual en los dos.)
Factura electrónica con ARCA: WSAA (autenticación con certificado) y WSFEv1 (pedido de CAE).

La clave privada de cada empresa se genera en el servidor y nunca sale de él:
    {DATA_DIR}/arca/<empresa_id>/clave.key   (solo lectura para el servicio)
    {DATA_DIR}/arca/<empresa_id>/pedido.csr  (se sube a ARCA para obtener el certificado)
    {DATA_DIR}/arca/<empresa_id>/<ambiente>.crt  (el certificado que devuelve ARCA)
    {DATA_DIR}/arca/<empresa_id>/ta_<ambiente>.xml (ticket de acceso vigente, dura 12 h)
"""
import base64
import json
import os
import re
import ssl
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from xml.sax.saxutils import escape

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.x509.oid import NameOID
import xml.etree.ElementTree as _ET

URLS = {
    "homologacion": {"wsaa": "https://wsaahomo.afip.gov.ar/ws/services/LoginCms",
                     "wsfe": "https://wswhomo.afip.gov.ar/wsfev1/service.asmx",
                     "wsfex": "https://wswhomo.afip.gov.ar/wsfexv1/service.asmx",
                     "padron": "https://awshomo.afip.gov.ar/sr-padron/webservices/personaServiceA5"},
    "produccion": {"wsaa": "https://wsaa.afip.gov.ar/ws/services/LoginCms",
                   "wsfe": "https://servicios1.afip.gov.ar/wsfev1/service.asmx",
                   "wsfex": "https://servicios1.afip.gov.ar/wsfexv1/service.asmx",
                   "padron": "https://aws.afip.gov.ar/sr-padron/webservices/personaServiceA5"},
}
NS_FE = "http://ar.gov.afip.dif.FEV1/"
NS_FEX = "http://ar.gov.afip.dif.fexv1/"
TIPO_E = 19                      # Factura E (exportación). 09/12/2026 (Gaby: "los factura E hacelos desde el facturador")
TIMEOUT = 40

# Códigos de ARCA
TIPOS = {"FA": 1, "NDA": 2, "NCA": 3, "FB": 6, "NDB": 7, "NCB": 8, "FC": 11, "NDC": 12, "NCC": 13}
TIPO_TXT = {v: k for k, v in TIPOS.items()}
NOMBRE_TIPO = {"F": "FACTURA", "NC": "NOTA DE CRÉDITO", "ND": "NOTA DE DÉBITO"}
ALICUOTAS = {0: 3, 2.5: 9, 5: 8, 10.5: 4, 21: 5, 27: 6}
DOC_TIPOS = {80: "CUIT", 86: "CUIL", 96: "DNI", 99: "Sin identificar"}
COND_IVA = {1: "IVA Responsable Inscripto", 4: "IVA Sujeto Exento", 5: "Consumidor Final",
            6: "Responsable Monotributo", 7: "Sujeto No Categorizado", 8: "Proveedor del Exterior",
            9: "Cliente del Exterior", 10: "IVA Liberado - Ley 19.640", 13: "Monotributista Social",
            15: "IVA No Alcanzado", 16: "Monotributo Trabajador Independiente Promovido"}


class ErrorArca(Exception):
    """Error de comunicación o rechazo de ARCA. `dudoso` = no se sabe si ARCA llegó a autorizar."""
    def __init__(self, msg, dudoso=False, detalle=None):
        super().__init__(msg)
        self.dudoso = dudoso
        self.detalle = detalle


# ------------------------------------------------------------------------------
# Datos fiscales: letra, condición del receptor, documento
# ------------------------------------------------------------------------------
def cond_iva_id(texto):
    t = (texto or "").lower()
    if "inscripto" in t or t.strip() in ("ri", "resp. inscripto"):
        return 1
    if "monotrib" in t:
        return 6
    if "exento" in t:
        return 4
    if "exterior" in t:
        return 9
    if "no alcanzado" in t:
        return 15
    if "no categ" in t:
        return 7
    return 5


def letra(empresa_cond, receptor_cond_id):
    """Letra del comprobante según el emisor y el receptor."""
    e = (empresa_cond or "").lower()
    if "monotrib" in e or "exento" in e:
        return "C"
    if receptor_cond_id in (1, 6, 13, 16):     # RI y monotributistas reciben A
        return "A"
    if receptor_cond_id == 9:
        return "E"
    return "B"


def documento(cuit_txt, doc_tipo=None):
    """(DocTipo, DocNro) a partir de lo cargado en el cliente."""
    d = "".join(ch for ch in (cuit_txt or "") if ch.isdigit())
    if not d or int(d) == 0:
        return 99, 0
    if doc_tipo:
        return int(doc_tipo), int(d)
    if len(d) == 11:
        return 80, int(d)
    return 96, int(d)


def cuit_valido(c):
    d = "".join(ch for ch in str(c) if ch.isdigit())
    if len(d) != 11:
        return False
    s = sum(int(a) * b for a, b in zip(d[:10], [5, 4, 3, 2, 7, 6, 5, 4, 3, 2]))
    v = 11 - s % 11
    v = 0 if v == 11 else (9 if v == 10 else v)
    return v == int(d[10])


# ------------------------------------------------------------------------------
# Certificado
# ------------------------------------------------------------------------------
def carpeta(data_dir, empresa_id):
    p = os.path.join(data_dir, "arca", str(empresa_id))
    os.makedirs(p, mode=0o700, exist_ok=True)
    return p


def generar_csr(data_dir, empresa_id, cuit, razon_social, alias):
    """Genera (o reutiliza) la clave privada y devuelve el pedido de certificado en PEM."""
    dirp = carpeta(data_dir, empresa_id)
    kpath = os.path.join(dirp, "clave.key")
    if os.path.exists(kpath):
        key = serialization.load_pem_private_key(open(kpath, "rb").read(), None)
    else:
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        fd = os.open(kpath, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                       serialization.NoEncryption()))
    cuit = "".join(ch for ch in cuit if ch.isdigit())
    nombre = x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME, "AR"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, razon_social[:60]),
        x509.NameAttribute(NameOID.COMMON_NAME, alias[:60]),
        x509.NameAttribute(NameOID.SERIAL_NUMBER, f"CUIT {cuit}"),
    ])
    csr = x509.CertificateSigningRequestBuilder().subject_name(nombre).sign(key, hashes.SHA256())
    pem = csr.public_bytes(serialization.Encoding.PEM)
    open(os.path.join(dirp, "pedido.csr"), "wb").write(pem)
    return pem


def guardar_certificado(data_dir, empresa_id, ambiente, contenido, cuit):
    """Valida que el .crt corresponda a la clave del servidor y al CUIT, y lo guarda."""
    dirp = carpeta(data_dir, empresa_id)
    kpath = os.path.join(dirp, "clave.key")
    if not os.path.exists(kpath):
        raise ValueError("Primero generá el pedido de certificado desde el sistema.")
    try:
        cert = x509.load_pem_x509_certificate(contenido)
    except ValueError:
        cert = x509.load_der_x509_certificate(contenido)
    key = serialization.load_pem_private_key(open(kpath, "rb").read(), None)
    pub = lambda k: k.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    if pub(cert.public_key()) != pub(key.public_key()):
        raise ValueError("Ese certificado no corresponde al pedido generado en este sistema "
                         "(¿es de otra empresa o de otro pedido?).")
    sn = " ".join(a.value for a in cert.subject.get_attributes_for_oid(NameOID.SERIAL_NUMBER))
    cuit = "".join(ch for ch in cuit if ch.isdigit())
    # En homologación (WSASS) ARCA emite el certificado a nombre de la persona que entra, no de la empresa:
    # se acepta y las pruebas se hacen con esa CUIT. En producción tiene que ser la de la empresa.
    open(os.path.join(dirp, f"{ambiente}.crt"), "wb").write(cert.public_bytes(serialization.Encoding.PEM))
    return {"sujeto": sn, "vence": cert.not_valid_after_utc.strftime("%Y-%m-%d")}


def cuit_certificado(dirp, ambiente):
    p = os.path.join(dirp, f"{ambiente}.crt")
    if not os.path.exists(p):
        return None
    c = x509.load_pem_x509_certificate(open(p, "rb").read())
    sn = " ".join(a.value for a in c.subject.get_attributes_for_oid(NameOID.SERIAL_NUMBER))
    d = "".join(ch for ch in sn if ch.isdigit())
    return d if len(d) == 11 else None


def copiar_certificado(data_dir, origen_id, destino_id):
    import shutil
    o, d = carpeta(data_dir, origen_id), carpeta(data_dir, destino_id)
    if not os.path.exists(os.path.join(o, "clave.key")):
        raise ValueError("La otra empresa todavía no tiene certificado.")
    for n in ["clave.key", "pedido.csr"] + [f"{a}.crt" for a in URLS]:
        if os.path.exists(os.path.join(o, n)):
            shutil.copy2(os.path.join(o, n), os.path.join(d, n))
            os.chmod(os.path.join(d, n), 0o600)
    for a in URLS:
        if not os.path.exists(os.path.join(o, f"{a}.crt")) and os.path.exists(os.path.join(d, f"{a}.crt")):
            os.remove(os.path.join(d, f"{a}.crt"))


def estado_certificado(data_dir, empresa_id):
    dirp = carpeta(data_dir, empresa_id)
    res = {"clave": os.path.exists(os.path.join(dirp, "clave.key")),
           "csr": os.path.exists(os.path.join(dirp, "pedido.csr"))}
    for amb in URLS:
        p = os.path.join(dirp, f"{amb}.crt")
        if os.path.exists(p):
            c = x509.load_pem_x509_certificate(open(p, "rb").read())
            res[amb] = c.not_valid_after_utc.strftime("%Y-%m-%d")
            res[amb + "_cuit"] = cuit_certificado(dirp, amb)
    return res


# ------------------------------------------------------------------------------
# Transporte SOAP
# ------------------------------------------------------------------------------
def _ctx():
    # Los servidores de ARCA usan claves Diffie-Hellman cortas que OpenSSL 3 rechaza por defecto.
    c = ssl.create_default_context()
    c.set_ciphers("DEFAULT@SECLEVEL=1")
    return c


def _post(url, body, accion):
    """Hace el POST SOAP. Se puede reemplazar en las pruebas (arca._post = falso)."""
    req = urllib.request.Request(url, data=body.encode("utf-8"),
                                 headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction": f'"{accion}"'})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=_ctx()) as r:
            return r.read().decode("utf-8")
    except urllib.error.HTTPError as e:   # los SOAP Fault vienen como 500
        return e.read().decode("utf-8", "replace")


class _Nodo:
    """08/12/2026: sin lxml (no se instalaba en el servidor y el certificado daba ModuleNotFoundError). Envoltorio
    mínimo sobre la librería XML de Python con el único xpath que se usa: //*[local-name()='A' or ...] y
    //*[local-name()='A']/*[local-name()='B']."""
    def __init__(self, el):
        self.el = el

    @property
    def text(self):
        return self.el.text

    @staticmethod
    def _local(tag):
        return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""

    def xpath(self, expr: str):
        pasos = re.sub(r"^\.?//\*\[", "", expr).split("]/*[")
        nombres = [set(re.findall(r"local-name\(\)='(\w+)'", x)) for x in pasos]
        if expr.startswith("."):
            todos = (d for c in self.el for d in c.iter())
        else:
            todos = self.el.iter()
        nodos = [e for e in todos if self._local(e.tag) in nombres[0]]
        for ns in nombres[1:]:
            nodos = [h for n in nodos for h in n if self._local(h.tag) in ns]
        return [_Nodo(n) for n in nodos]


def _desde_texto(b: bytes):
    return _Nodo(_ET.fromstring(b))


def _xml(txt):
    try:
        return _desde_texto(txt.encode("utf-8"))
    except _ET.ParseError as e:
        raise ErrorArca(f"ARCA devolvió una respuesta ilegible: {txt[:200]}") from e


def _t(nodo, nombre):
    r = nodo.xpath(f".//*[local-name()='{nombre}']")
    return r[0].text if r else None


def _fault(doc):
    f = doc.xpath("//*[local-name()='Fault']")
    if f:
        return _t(f[0], "faultstring") or "error SOAP"
    return None


# ------------------------------------------------------------------------------
# WSAA
# ------------------------------------------------------------------------------
class Cliente:
    def __init__(self, data_dir, empresa_id, cuit, ambiente, log=None):
        self.dir = carpeta(data_dir, empresa_id)
        # Se factura siempre con la CUIT de la empresa. El certificado puede ser de otra CUIT (el «computador
        # fiscal») si la empresa le delegó el servicio wsfe en ARCA: así un mismo certificado sirve a varias empresas.
        self.cuit = int("".join(ch for ch in cuit if ch.isdigit()))
        self.amb = ambiente
        self.url = URLS[ambiente]
        self.log = log or (lambda **k: None)

    # ---- ticket de acceso
    def _ta(self, servicio="wsfe"):
        import fcntl
        crt = os.path.join(self.dir, f"{self.amb}.crt")
        if not os.path.exists(crt):
            raise ErrorArca(f"Falta el certificado de {self.amb} de esta empresa.")
        cert = x509.load_pem_x509_certificate(open(crt, "rb").read())
        tadir = os.path.join(os.path.dirname(self.dir), "ta")
        os.makedirs(tadir, mode=0o700, exist_ok=True)
        suf = "" if servicio == "wsfe" else f"_{servicio}"
        path = os.path.join(tadir, f"{cert.fingerprint(hashes.SHA256()).hex()[:20]}_{self.amb}{suf}.xml")
        with open(path + ".lock", "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            return self._ta_con_candado(path, cert, servicio)

    def _ta_con_candado(self, path, cert, servicio="wsfe"):
        viejo = os.path.join(self.dir, f"ta_{self.amb}.xml")   # v0.10.0-0.10.3 lo guardaban por empresa
        if not os.path.exists(path) and os.path.exists(viejo):
            os.replace(viejo, path)
        if os.path.exists(path):
            d = _Nodo(_ET.parse(path).getroot())
            vence = datetime.fromisoformat(_t(d, "expirationTime"))
            if vence - timedelta(minutes=10) > datetime.now(timezone.utc):
                return _t(d, "token"), _t(d, "sign")
        key = serialization.load_pem_private_key(open(os.path.join(self.dir, "clave.key"), "rb").read(), None)
        ahora = datetime.now(timezone.utc)
        tra = (f'<?xml version="1.0" encoding="UTF-8"?><loginTicketRequest version="1.0"><header>'
               f'<uniqueId>{int(time.time())}</uniqueId>'
               f'<generationTime>{(ahora - timedelta(minutes=10)).isoformat(timespec="seconds")}</generationTime>'
               f'<expirationTime>{(ahora + timedelta(minutes=10)).isoformat(timespec="seconds")}</expirationTime>'
               f'</header><service>{servicio}</service></loginTicketRequest>')
        cms = pkcs7.PKCS7SignatureBuilder().set_data(tra.encode()).add_signer(cert, key, hashes.SHA256()) \
            .sign(serialization.Encoding.DER, [])
        body = ('<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
                'xmlns:wsaa="http://wsaa.view.sua.dvadac.desein.afip.gov"><soapenv:Header/><soapenv:Body>'
                f'<wsaa:loginCms><wsaa:in0>{base64.b64encode(cms).decode()}</wsaa:in0></wsaa:loginCms>'
                '</soapenv:Body></soapenv:Envelope>')
        try:
            resp = _post(self.url["wsaa"], body, "")
        except OSError as e:
            raise ErrorArca(f"No se pudo conectar con ARCA (autenticación): {e}") from e
        doc = _xml(resp)
        f = _fault(doc)
        if f:
            self.log(metodo="loginCms", ok=0, detalle=f)
            if "ya posee un TA valido" in f:
                raise ErrorArca("ARCA dice que ya hay un ticket vigente pero el sistema no lo tiene guardado. "
                                "Esperá unos minutos (vence solo) y volvé a intentar.")
            raise ErrorArca(f"ARCA rechazó la autenticación: {f}")
        ret = _t(doc, "loginCmsReturn")
        open(path, "w").write(ret)
        os.chmod(path, 0o600)
        self.log(metodo="loginCms", ok=1, detalle="ticket nuevo")
        d = _desde_texto(ret.encode())
        return _t(d, "token"), _t(d, "sign")

    # ---- Padrón (constancia de inscripción): actividad de un proveedor. v0.17.2
    def persona(self, cuit):
        """Datos de una CUIT en el padrón de ARCA: {'nombre', 'actividades': [(codigo, descripcion, orden)]}.
        Necesita que el certificado tenga adherido el servicio «ws_sr_constancia_inscripcion»."""
        try:
            tok, sig = self._ta("ws_sr_constancia_inscripcion")
        except ErrorArca as e:
            if "no autorizado" in str(e).lower() or "notauthorized" in str(e).lower() or "computador" in str(e).lower():
                raise ErrorArca("El certificado no tiene el servicio de padrón. En ARCA → Administrador de Relaciones, "
                                "adherí «ws_sr_constancia_inscripcion» al computador fiscal del sistema.") from e
            raise
        body = ('<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
                'xmlns:a5="http://a5.soap.ws.server.puc.sr/"><soapenv:Header/><soapenv:Body><a5:getPersona_v2>'
                f'<token>{tok}</token><sign>{sig}</sign><cuitRepresentada>{self.cuit}</cuitRepresentada>'
                f'<idPersona>{int(cuit)}</idPersona></a5:getPersona_v2></soapenv:Body></soapenv:Envelope>')
        try:
            resp = _post(self.url["padron"], body, "")
        except OSError as e:
            raise ErrorArca(f"No se pudo conectar con el padrón de ARCA: {e}") from e
        doc = _xml(resp)
        f = _fault(doc)
        if f:
            raise ErrorArca(f"Padrón de ARCA: {f}")
        nombre = _t(doc, "razonSocial") or " ".join(x for x in (_t(doc, "apellido"), _t(doc, "nombre")) if x)
        acts = []
        for n in doc.xpath(".//*[local-name()='actividad' or local-name()='actividadMonotributista']"):
            cod, desc, orden = _t(n, "idActividad"), _t(n, "descripcionActividad"), _t(n, "orden")
            if cod:
                acts.append((cod, desc or "", int(orden) if orden and orden.isdigit() else 99))
        acts.sort(key=lambda a: a[2])
        err = _t(doc, "error")
        return {"nombre": nombre, "actividades": acts, "error": err if not acts else None}

    # ---- WSFE
    def _fe(self, metodo, cuerpo="", auth=True):
        a = ""
        if auth:
            tok, sig = self._ta()
            a = f"<ar:Auth><ar:Token>{tok}</ar:Token><ar:Sign>{sig}</ar:Sign><ar:Cuit>{self.cuit}</ar:Cuit></ar:Auth>"
        body = ('<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
                f'xmlns:ar="{NS_FE}"><soapenv:Header/><soapenv:Body><ar:{metodo}>{a}{cuerpo}</ar:{metodo}>'
                '</soapenv:Body></soapenv:Envelope>')
        resp = _post(self.url["wsfe"], body, NS_FE + metodo)
        doc = _xml(resp)
        f = _fault(doc)
        if f:
            raise ErrorArca(f"ARCA devolvió un error: {f}")
        return doc, body, resp

    @staticmethod
    def _errores(doc):
        errs = doc.xpath("//*[local-name()='Errors']/*[local-name()='Err']")
        return [f"{_t(e, 'Code')}: {_t(e, 'Msg')}" for e in errs]

    def dummy(self):
        doc, _, _ = self._fe("FEDummy", auth=False)
        return {k: _t(doc, k) for k in ("AppServer", "DbServer", "AuthServer")}

    def ultimo(self, pv, tipo):
        try:
            doc, _, _ = self._fe("FECompUltimoAutorizado", f"<ar:PtoVta>{pv}</ar:PtoVta><ar:CbteTipo>{tipo}</ar:CbteTipo>")
        except OSError as e:
            raise ErrorArca(f"No se pudo conectar con ARCA: {e}") from e
        errs = self._errores(doc)
        if errs:
            raise ErrorArca("ARCA: " + "; ".join(errs))
        return int(_t(doc, "CbteNro") or 0)

    def cotizacion(self, moneda="DOL"):
        """Cotización oficial que ARCA usa para la moneda (vendedor divisa BNA del día hábil anterior).
        Devuelve (valor, fecha AAAAMMDD)."""
        try:
            doc, _, _ = self._fe("FEParamGetCotizacion", f"<ar:MonId>{moneda}</ar:MonId>")
        except OSError as e:
            raise ErrorArca(f"No se pudo conectar con ARCA: {e}") from e
        errs = self._errores(doc)
        if errs:
            raise ErrorArca("ARCA: " + "; ".join(errs))
        valor = float(_t(doc, "MonCotiz") or 0)
        if valor <= 0:
            raise ErrorArca("ARCA no devolvió la cotización.")
        return valor, _t(doc, "FchCotiz")

    def consultar(self, pv, tipo, nro):
        doc, _, resp = self._fe("FECompConsultar", f"<ar:FeCompConsReq><ar:CbteTipo>{tipo}</ar:CbteTipo>"
                                f"<ar:CbteNro>{nro}</ar:CbteNro><ar:PtoVta>{pv}</ar:PtoVta></ar:FeCompConsReq>")
        if self._errores(doc):
            return None
        r = doc.xpath("//*[local-name()='ResultGet']")
        if not r:
            return None
        g = r[0]
        return {"cae": _t(g, "CodAutorizacion"), "vto": _t(g, "FchVto"), "total": float(_t(g, "ImpTotal") or 0),
                "fecha": _t(g, "CbteFch"), "doc": _t(g, "DocNro"), "resultado": _t(g, "Resultado")}

    def autorizar(self, c):
        """Pide el CAE para el comprobante `c` (dict armado por armar_pedido). Devuelve dict con número y CAE.
        Si la comunicación se corta, verifica en ARCA si el número quedó autorizado antes de dar error."""
        pv, tipo = c["pv"], c["tipo"]
        nro = self.ultimo(pv, tipo) + 1
        cuerpo = _det_xml(c, nro)
        try:
            doc, pedido, resp = self._fe("FECAESolicitar", cuerpo)
        except (OSError, ErrorArca) as e:
            # ¿llegó a autorizarse? se consulta el último número antes de decir nada
            time.sleep(2)
            try:
                ult = self.ultimo(pv, tipo)
                r = self.consultar(pv, tipo, nro) if ult >= nro else None
            except (OSError, ErrorArca):
                raise ErrorArca("Se cortó la comunicación con ARCA y no se pudo verificar si autorizó el "
                                "comprobante. No lo vuelvas a emitir: tocá «Verificar en ARCA» en un rato.",
                                dudoso=True) from e
            if ult < nro:
                raise ErrorArca(f"No se pudo pedir el CAE (no se emitió nada): {e}") from e
            if r and r["cae"] and abs(r["total"] - c["total"]) < 0.01 and r["fecha"] == c["fecha"]:
                self.log(metodo="FECAESolicitar", ok=1, detalle=f"recuperado tras corte: {nro}")
                return {"numero": nro, "cae": r["cae"], "vto": r["vto"], "obs": [], "recuperado": True}
            raise ErrorArca(f"Se cortó la comunicación y ARCA tiene el número {nro} autorizado con otros datos. "
                            "Revisalo antes de seguir.", dudoso=True) from e
        errs = self._errores(doc)
        det = doc.xpath("//*[local-name()='FECAEDetResponse']")
        obs = [f"{_t(o, 'Code')}: {_t(o, 'Msg')}" for o in doc.xpath("//*[local-name()='Obs']")]
        resultado = _t(det[0], "Resultado") if det else _t(doc, "Resultado")
        self.log(metodo="FECAESolicitar", ok=int(resultado == "A"), detalle="; ".join(errs + obs) or resultado,
                 pedido=pedido, respuesta=resp)
        if resultado != "A":
            raise ErrorArca("ARCA rechazó el comprobante: " + ("; ".join(errs + obs) or "sin detalle"))
        return {"numero": nro, "cae": _t(det[0], "CAE"), "vto": _t(det[0], "CAEFchVto"), "obs": obs}

    # ---- WSFEX: factura E de exportación de servicios (09/12/2026). Mismo certificado, servicio «wsfex».
    def _fex(self, metodo, cuerpo="", auth=True, auth_extra=""):
        a = ""
        if auth:
            tok, sig = self._ta("wsfex")
            a = (f"<ar:Auth><ar:Token>{tok}</ar:Token><ar:Sign>{sig}</ar:Sign><ar:Cuit>{self.cuit}</ar:Cuit>"
                 f"{auth_extra}</ar:Auth>")
        body = ('<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
                f'xmlns:ar="{NS_FEX}"><soapenv:Header/><soapenv:Body><ar:{metodo}>{a}{cuerpo}</ar:{metodo}>'
                '</soapenv:Body></soapenv:Envelope>')
        try:
            resp = _post(self.url["wsfex"], body, NS_FEX + metodo)
        except OSError as e:
            raise ErrorArca(f"No se pudo conectar con ARCA (exportación): {e}") from e
        doc = _xml(resp)
        f = _fault(doc)
        if f:
            raise ErrorArca(f"ARCA (exportación) devolvió un error: {f}")
        err = doc.xpath("//*[local-name()='FEXErr']")
        if err and (_t(err[0], "ErrCode") or "0") not in ("0", ""):
            raise ErrorArca(f"ARCA (exportación): {_t(err[0], 'ErrCode')}: {_t(err[0], 'ErrMsg')}")
        return doc, body, resp

    def fex_dummy(self):
        doc, _, _ = self._fex("FEXDummy", auth=False)
        return {k: _t(doc, k) for k in ("AppServer", "DbServer", "AuthServer")}

    def fex_ultimo(self, pv):
        doc, _, _ = self._fex("FEXGetLast_CMP", auth_extra=f"<ar:Pto_venta>{int(pv)}</ar:Pto_venta>"
                                                            f"<ar:Cbte_Tipo>{TIPO_E}</ar:Cbte_Tipo>")
        return int(_t(doc, "Cbte_nro") or 0)

    def fex_ultimo_id(self):
        doc, _, _ = self._fex("FEXGetLast_ID")
        return int(_t(doc, "Id") or 0)

    def fex_cotizacion(self, moneda="DOL"):
        doc, _, _ = self._fex("FEXGetPARAM_Ctz", f"<ar:Mon_id>{moneda}</ar:Mon_id>")
        v = float(_t(doc, "Mon_ctz") or 0)
        if v <= 0:
            raise ErrorArca("ARCA (exportación) no devolvió la cotización.")
        return v, _t(doc, "Mon_fecha")

    def _fex_param(self, metodo, cod, ds):
        doc, _, _ = self._fex(metodo)
        out = []
        for n in doc.xpath("//*[local-name()='ResultGet']/*"):
            c, d = _t(n, cod), _t(n, ds)
            if c:
                out.append((c, d or ""))
        return out

    def fex_paises(self):
        """[(código, nombre)] de los países de destino (Dst_cmp)."""
        return self._fex_param("FEXGetPARAM_DST_pais", "DST_Codigo", "DST_Ds")

    def fex_cuit_paises(self):
        """[(CUIT país, descripción)]: la CUIT genérica de cada país por tipo de persona (Cuit_pais_cliente)."""
        return self._fex_param("FEXGetPARAM_DST_CUIT", "DST_CUIT", "DST_Ds")

    def fex_consultar(self, pv, nro):
        try:
            doc, _, _ = self._fex("FEXGetCMP", f"<ar:Cmp><ar:Cbte_tipo>{TIPO_E}</ar:Cbte_tipo><ar:Punto_vta>{int(pv)}"
                                               f"</ar:Punto_vta><ar:Cbte_nro>{int(nro)}</ar:Cbte_nro></ar:Cmp>")
        except ErrorArca:
            return None
        return {"cae": _t(doc, "Cae"), "vto": _t(doc, "Fch_venc_Cae"), "total": float(_t(doc, "Imp_total") or 0),
                "fecha": _t(doc, "Fecha_cbte")}

    def fex_autorizar(self, c):
        """Factura E (dict de facturador_emitir.armar_e). Igual que autorizar: si se corta, verifica antes de dar error."""
        pv = c["pv"]
        nro = self.fex_ultimo(pv) + 1
        ident = self.fex_ultimo_id() + 1
        cuerpo = _fex_xml(c, nro, ident)
        try:
            doc, pedido, resp = self._fex("FEXAuthorize", cuerpo)
        except ErrorArca as e:
            if "conectar" not in str(e):
                self.log(metodo="FEXAuthorize", ok=0, detalle=str(e), pedido=cuerpo)
                raise ErrorArca(f"ARCA rechazó la factura E: {e}") from e
            time.sleep(2)
            try:
                ult = self.fex_ultimo(pv)
                r = self.fex_consultar(pv, nro) if ult >= nro else None
            except ErrorArca:
                raise ErrorArca("Se cortó la comunicación con ARCA y no se pudo verificar si autorizó la factura E. "
                                "No la vuelvas a emitir: verificá en ARCA en un rato.", dudoso=True) from e
            if ult < nro:
                raise ErrorArca(f"No se pudo pedir el CAE de la factura E (no se emitió nada): {e}") from e
            if r and r["cae"] and abs(r["total"] - c["total"]) < 0.01:
                return {"numero": nro, "cae": r["cae"], "vto": r["vto"], "obs": [], "recuperado": True}
            raise ErrorArca(f"Se cortó la comunicación y ARCA tiene la factura E {nro} autorizada con otros datos. "
                            "Revisala antes de seguir.", dudoso=True) from e
        res = doc.xpath("//*[local-name()='FEXResultAuth']")
        g = res[0] if res else doc
        obs = [x for x in [_t(g, "Motivos_Obs")] if x]
        self.log(metodo="FEXAuthorize", ok=int(_t(g, "Resultado") == "A"), detalle="; ".join(obs) or _t(g, "Resultado"),
                 pedido=pedido, respuesta=resp)
        if _t(g, "Resultado") != "A" or not _t(g, "Cae"):
            raise ErrorArca("ARCA rechazó la factura E: " + ("; ".join(obs) or _t(g, "Resultado") or "sin detalle"))
        return {"numero": int(_t(g, "Cbte_nro") or nro), "cae": _t(g, "Cae"), "vto": _t(g, "Fch_venc_Cae"), "obs": obs}


def _f(x):
    return f"{x:.2f}"


def _fex_xml(c, nro, ident):
    """Cmp de FEXAuthorize para exportación de SERVICIOS (Tipo_expo 2): sin permiso de embarque ni incoterms."""
    e = lambda v: escape(str(v or ""))
    return ("<ar:Cmp>"
            f"<ar:Id>{ident}</ar:Id><ar:Fecha_cbte>{c['fecha']}</ar:Fecha_cbte><ar:Cbte_Tipo>{TIPO_E}</ar:Cbte_Tipo>"
            f"<ar:Punto_vta>{c['pv']}</ar:Punto_vta><ar:Cbte_nro>{nro}</ar:Cbte_nro><ar:Tipo_expo>2</ar:Tipo_expo>"
            f"<ar:Permiso_existente></ar:Permiso_existente><ar:Dst_cmp>{c['dst_pais']}</ar:Dst_cmp>"
            f"<ar:Cliente>{e(c['cliente'])[:200]}</ar:Cliente><ar:Cuit_pais_cliente>{c['cuit_pais']}</ar:Cuit_pais_cliente>"
            f"<ar:Domicilio_cliente>{e(c['domicilio'])[:300]}</ar:Domicilio_cliente>"
            f"<ar:Id_impositivo>{e(c.get('id_impositivo'))[:50]}</ar:Id_impositivo>"
            f"<ar:Moneda_Id>{c['moneda']}</ar:Moneda_Id><ar:Moneda_ctz>{c['cotiz']:.6f}</ar:Moneda_ctz>"
            f"<ar:Obs_comerciales></ar:Obs_comerciales><ar:Imp_total>{_f(c['total'])}</ar:Imp_total><ar:Obs></ar:Obs>"
            f"<ar:Forma_pago>{e(c.get('forma_pago'))[:50]}</ar:Forma_pago><ar:Idioma_cbte>1</ar:Idioma_cbte>"
            "<ar:Items><ar:Item><ar:Pro_codigo>1</ar:Pro_codigo>"
            f"<ar:Pro_ds>{e(c['desc'])[:4000]}</ar:Pro_ds><ar:Pro_qty>1</ar:Pro_qty><ar:Pro_umed>7</ar:Pro_umed>"
            f"<ar:Pro_precio_uni>{_f(c['total'])}</ar:Pro_precio_uni><ar:Pro_bonificacion>0</ar:Pro_bonificacion>"
            f"<ar:Pro_total_item>{_f(c['total'])}</ar:Pro_total_item></ar:Item></ar:Items>"
            f"<ar:Fecha_pago>{c['fecha_pago']}</ar:Fecha_pago>"
            f"<ar:Can_Mis_Mon_Ext>{'S' if c.get('misma_moneda') else 'N'}</ar:Can_Mis_Mon_Ext>"
            "</ar:Cmp>")


def _det_xml(c, nro):
    x = [f"<ar:FeCAEReq><ar:FeCabReq><ar:CantReg>1</ar:CantReg><ar:PtoVta>{c['pv']}</ar:PtoVta>"
         f"<ar:CbteTipo>{c['tipo']}</ar:CbteTipo></ar:FeCabReq><ar:FeDetReq><ar:FECAEDetRequest>",
         f"<ar:Concepto>{c['concepto']}</ar:Concepto><ar:DocTipo>{c['doc_tipo']}</ar:DocTipo>",
         f"<ar:DocNro>{c['doc_nro']}</ar:DocNro><ar:CbteDesde>{nro}</ar:CbteDesde><ar:CbteHasta>{nro}</ar:CbteHasta>",
         f"<ar:CbteFch>{c['fecha']}</ar:CbteFch><ar:ImpTotal>{_f(c['total'])}</ar:ImpTotal>",
         f"<ar:ImpTotConc>{_f(c['no_gravado'])}</ar:ImpTotConc><ar:ImpNeto>{_f(c['neto'])}</ar:ImpNeto>",
         f"<ar:ImpOpEx>{_f(c['exento'])}</ar:ImpOpEx><ar:ImpTrib>{_f(c['tributos'])}</ar:ImpTrib>",
         f"<ar:ImpIVA>{_f(c['iva'])}</ar:ImpIVA>"]
    if c["concepto"] in (2, 3):
        x.append(f"<ar:FchServDesde>{c['serv_desde']}</ar:FchServDesde><ar:FchServHasta>{c['serv_hasta']}"
                 f"</ar:FchServHasta><ar:FchVtoPago>{c['vto_pago']}</ar:FchVtoPago>")
    x.append(f"<ar:MonId>{c['moneda']}</ar:MonId><ar:MonCotiz>{c['cotiz']:.6f}</ar:MonCotiz>")
    if c["moneda"] != "PES":   # S = se cobra en la misma moneda (ARCA exige su cotización oficial)
        x.append(f"<ar:CanMisMonExt>{'S' if c.get('misma_moneda') else 'N'}</ar:CanMisMonExt>")
    x.append(f"<ar:CondicionIVAReceptorId>{c['cond_iva']}</ar:CondicionIVAReceptorId>")
    if c.get("asoc"):
        a = c["asoc"]
        x.append(f"<ar:CbtesAsoc><ar:CbteAsoc><ar:Tipo>{a['tipo']}</ar:Tipo><ar:PtoVta>{a['pv']}</ar:PtoVta>"
                 f"<ar:Nro>{a['nro']}</ar:Nro><ar:Cuit>{a['cuit']}</ar:Cuit><ar:CbteFch>{a['fecha']}</ar:CbteFch>"
                 f"</ar:CbteAsoc></ar:CbtesAsoc>")
    if c.get("trib"):
        x.append("<ar:Tributos>")
        for t in c["trib"]:
            x.append(f"<ar:Tributo><ar:Id>{t['id']}</ar:Id><ar:Desc>{escape(t['desc'])}</ar:Desc>"
                     f"<ar:BaseImp>{_f(t['base'])}</ar:BaseImp><ar:Alic>{_f(t['alic'])}</ar:Alic>"
                     f"<ar:Importe>{_f(t['importe'])}</ar:Importe></ar:Tributo>")
        x.append("</ar:Tributos>")
    if c.get("alicuotas"):
        x.append("<ar:Iva>")
        for alic, (base, imp) in sorted(c["alicuotas"].items()):
            x.append(f"<ar:AlicIva><ar:Id>{ALICUOTAS[alic]}</ar:Id><ar:BaseImp>{_f(base)}</ar:BaseImp>"
                     f"<ar:Importe>{_f(imp)}</ar:Importe></ar:AlicIva>")
        x.append("</ar:Iva>")
    x.append("</ar:FECAEDetRequest></ar:FeDetReq></ar:FeCAEReq>")
    return "".join(x)


# ------------------------------------------------------------------------------
# Cálculo de importes
# ------------------------------------------------------------------------------
def r2(x):
    return float(f"{x + (1e-9 if x >= 0 else -1e-9):.2f}")


def calcular(items, letra_cbte):
    """items: [{cantidad, precio_unit (sin IVA), bonif %, alicuota}] -> totales por alícuota.
    alicuota -1 = exento, -2 = no gravado. En la factura C no se discrimina IVA."""
    res = {"neto": 0.0, "iva": 0.0, "exento": 0.0, "no_gravado": 0.0, "alicuotas": {}}
    for it in items:
        neto = r2(it["cantidad"] * it["precio_unit"] * (1 - (it.get("bonif") or 0) / 100))
        a = it["alicuota"]
        if letra_cbte == "C":
            it["neto"], it["iva"] = neto, 0.0
            res["neto"] += neto
            continue
        if a == -1:
            it["neto"], it["iva"] = neto, 0.0
            res["exento"] += neto
        elif a == -2:
            it["neto"], it["iva"] = neto, 0.0
            res["no_gravado"] += neto
        else:
            iva = r2(neto * a / 100)
            it["neto"], it["iva"] = neto, iva
            b, i = res["alicuotas"].get(a, (0.0, 0.0))
            res["alicuotas"][a] = (b + neto, i + iva)
    # el IVA se recalcula por alícuota sobre la base total (así lo valida ARCA)
    res["alicuotas"] = {a: (r2(b), r2(b * a / 100)) for a, (b, _) in res["alicuotas"].items()}
    res["neto"] = r2(res["neto"] + sum(b for b, _ in res["alicuotas"].values()))
    res["iva"] = r2(sum(i for _, i in res["alicuotas"].values()))
    res["exento"], res["no_gravado"] = r2(res["exento"]), r2(res["no_gravado"])
    return res


# ------------------------------------------------------------------------------
# QR (RG 4892)
# ------------------------------------------------------------------------------
def url_qr(fecha_iso, cuit_emisor, pv, tipo, nro, total, moneda, cotiz, doc_tipo, doc_nro, cae):
    datos = {"ver": 1, "fecha": fecha_iso, "cuit": int(cuit_emisor), "ptoVta": int(pv), "tipoCmp": int(tipo),
             "nroCmp": int(nro), "importe": round(float(total), 2), "moneda": moneda, "ctz": float(cotiz),
             "tipoDocRec": int(doc_tipo), "nroDocRec": int(doc_nro or 0), "tipoCodAut": "E", "codAut": int(cae)}
    return "https://www.afip.gob.ar/fe/qr/?p=" + base64.b64encode(json.dumps(datos).encode()).decode()
