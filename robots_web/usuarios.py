"""Usuarios de la aplicación web (propios, no son las claves fiscales) y registro de actividad.

Alta y mantenimiento desde la máquina robots:
  sudo -u web /opt/robots-web/venv/bin/python -m robots_web.usuarios crear gabriel "Gabriel Mancovsky" --admin
  sudo -u web /opt/robots-web/venv/bin/python -m robots_web.usuarios crear juan "Juan Pérez"
  sudo -u web /opt/robots-web/venv/bin/python -m robots_web.usuarios clave juan       (nueva contraseña)
  sudo -u web /opt/robots-web/venv/bin/python -m robots_web.usuarios baja juan
  sudo -u web /opt/robots-web/venv/bin/python -m robots_web.usuarios listar
La contraseña se pide por teclado (no se ve) y se guarda solo como hash.
"""
from __future__ import annotations

import datetime as dt
import getpass
import json
import os
import re
import sqlite3
import sys

from werkzeug.security import check_password_hash, generate_password_hash

BASE = os.environ.get("ROBOTS_WEB_DATOS", "/var/lib/robots-web")
DB = os.path.join(BASE, "web.db")
MIN_LARGO = 10
BLOQUEO_INTENTOS, BLOQUEO_MIN = 5, 15


def conectar():
    os.makedirs(BASE, exist_ok=True)
    nueva = not os.path.exists(DB)
    con = sqlite3.connect(DB)
    if nueva:
        os.chmod(DB, 0o600)
    con.executescript("""
    CREATE TABLE IF NOT EXISTS usuarios (usuario TEXT PRIMARY KEY, nombre TEXT, hash TEXT NOT NULL,
        rol TEXT NOT NULL DEFAULT 'colaborador', activo INTEGER NOT NULL DEFAULT 1, fallos INTEGER NOT NULL DEFAULT 0,
        bloqueado_hasta TEXT, creado TEXT, ultimo_ingreso TEXT);
    CREATE TABLE IF NOT EXISTS actividad (fecha TEXT, usuario TEXT, accion TEXT, detalle TEXT, ip TEXT);
    CREATE TABLE IF NOT EXISTS notas (id INTEGER PRIMARY KEY, cuit TEXT, fecha TEXT, usuario TEXT, nombre TEXT,
        texto TEXT, borrada INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS sugerencias (id INTEGER PRIMARY KEY, fecha TEXT, usuario TEXT, nombre TEXT,
        tipo TEXT, texto TEXT, estado TEXT NOT NULL DEFAULT 'Nueva', respuesta TEXT);
    CREATE TABLE IF NOT EXISTS descartes (clave TEXT PRIMARY KEY, cuit TEXT, tipo TEXT, texto TEXT, motivo TEXT, nota TEXT,
                                          fecha TEXT, usuario TEXT, nombre TEXT);
    CREATE TABLE IF NOT EXISTS descartes_items (clave TEXT, cuit TEXT, tipo TEXT, item TEXT, anio INTEGER, fecha TEXT,
                                                motivo TEXT, usuario TEXT, nombre TEXT, PRIMARY KEY (cuit, tipo, item));
    CREATE TABLE IF NOT EXISTS vistos (clave TEXT PRIMARY KEY, cuit TEXT, fecha TEXT, usuario TEXT, nombre TEXT, nota TEXT);
    CREATE TABLE IF NOT EXISTS informadas (id TEXT PRIMARY KEY, cuit TEXT, fecha TEXT, usuario TEXT, nombre TEXT);
    CREATE TABLE IF NOT EXISTS datos_cliente (cuit TEXT PRIMARY KEY, datos TEXT, actualizado TEXT, usuario TEXT);
    CREATE TABLE IF NOT EXISTS pendientes_sistema (id TEXT PRIMARY KEY, estado TEXT, fecha TEXT, usuario TEXT);
    """)
    try:                                   # mail de cada usuario (avisos al encargado, 17/11/2026)
        con.execute("ALTER TABLE usuarios ADD COLUMN email TEXT")
    except sqlite3.OperationalError:
        pass
    try:                                   # áreas del estudio de cada usuario (13/12/2026)
        con.execute("ALTER TABLE usuarios ADD COLUMN areas TEXT")
    except sqlite3.OperationalError:
        pass
    for t in ("descartes", "descartes_items"):     # alertas eliminadas para siempre (25/11/2026)
        try:
            con.execute(f"ALTER TABLE {t} ADD COLUMN siempre INTEGER NOT NULL DEFAULT 0")
        except sqlite3.OperationalError:
            pass
    with con:                              # el rol "empleado" pasó a llamarse "colaborador" (18/11/2026)
        con.execute("UPDATE usuarios SET rol='colaborador' WHERE rol='empleado'")
    return con


def ahora():
    return dt.datetime.now().isoformat(timespec="seconds")


def registrar(usuario, accion, detalle="", ip=""):
    con = conectar()
    with con:
        con.execute("INSERT INTO actividad VALUES (?,?,?,?,?)", (ahora(), usuario, accion, detalle[:300], ip))
    con.close()


def verificar(usuario: str, clave: str) -> tuple[dict | None, str]:
    con = conectar()
    f = con.execute("SELECT usuario, nombre, hash, rol, activo, fallos, bloqueado_hasta FROM usuarios WHERE usuario=?",
                    (usuario.strip().lower(),)).fetchone()
    if not f or not f[4]:
        con.close()
        return None, "Usuario o contraseña incorrectos"
    if f[6] and f[6] > ahora():
        con.close()
        return None, f"Usuario bloqueado por intentos fallidos. Probá de nuevo en {BLOQUEO_MIN} minutos."
    ok = check_password_hash(f[2], clave)
    with con:
        if ok:
            con.execute("UPDATE usuarios SET fallos=0, bloqueado_hasta=NULL, ultimo_ingreso=? WHERE usuario=?", (ahora(), f[0]))
        else:
            fallos = f[5] + 1
            hasta = (dt.datetime.now() + dt.timedelta(minutes=BLOQUEO_MIN)).isoformat(timespec="seconds") \
                if fallos >= BLOQUEO_INTENTOS else None
            con.execute("UPDATE usuarios SET fallos=?, bloqueado_hasta=? WHERE usuario=?",
                        (0 if hasta else fallos, hasta, f[0]))
    con.close()
    if ok:
        return {"usuario": f[0], "nombre": f[1], "rol": f[3]}, ""
    return None, "Usuario o contraseña incorrectos"


def cambiar_clave(usuario: str, nueva: str) -> str:
    if len(nueva) < MIN_LARGO:
        return f"La contraseña tiene que tener al menos {MIN_LARGO} caracteres"
    con = conectar()
    with con:
        con.execute("UPDATE usuarios SET hash=? WHERE usuario=?", (generate_password_hash(nueva), usuario))
    con.close()
    return ""


# ---------------------------------------------------------------- "¿Olvidaste tu clave?" (solo administradores, 1/12/2026)
RESET_MIN = 30                 # el link vale 30 minutos y una sola vez
RESET_POR_HORA = 3


def _tabla_reset(con) -> None:
    con.execute("CREATE TABLE IF NOT EXISTS reset_clave (token_hash TEXT PRIMARY KEY, usuario TEXT, creado TEXT, vence TEXT, usado INTEGER DEFAULT 0)")


def pedir_reset(usuario: str) -> tuple[str, str] | None:
    """(mail, token) si el usuario es administrador activo con mail cargado; None si no (sin decir por qué)."""
    import hashlib
    import secrets
    con = conectar()
    _tabla_reset(con)
    f = con.execute("SELECT usuario, email FROM usuarios WHERE usuario=? AND activo=1 AND rol='admin'",
                    ((usuario or "").strip().lower(),)).fetchone()
    if not f or not EMAIL_RE.match(f[1] or ""):
        con.close()
        return None
    hace_1h = (dt.datetime.now() - dt.timedelta(hours=1)).isoformat(timespec="seconds")
    n = con.execute("SELECT COUNT(*) FROM reset_clave WHERE usuario=? AND creado>=?", (f[0], hace_1h)).fetchone()[0]
    if n >= RESET_POR_HORA:
        con.close()
        return None
    token = secrets.token_urlsafe(32)
    vence = (dt.datetime.now() + dt.timedelta(minutes=RESET_MIN)).isoformat(timespec="seconds")
    with con:
        con.execute("INSERT INTO reset_clave (token_hash, usuario, creado, vence) VALUES (?,?,?,?)",
                    (hashlib.sha256(token.encode()).hexdigest(), f[0], ahora(), vence))
    con.close()
    return f[1], token


def usuario_de_reset(token: str) -> str | None:
    import hashlib
    con = conectar()
    _tabla_reset(con)
    f = con.execute("SELECT usuario, vence, usado FROM reset_clave WHERE token_hash=?",
                    (hashlib.sha256((token or "").encode()).hexdigest(),)).fetchone()
    con.close()
    if not f or f[2] or f[1] < ahora():
        return None
    return f[0]


def usar_reset(token: str, nueva: str) -> tuple[str | None, str]:
    """(usuario, error). Cambia la clave, marca el link como usado y desbloquea el usuario."""
    import hashlib
    u = usuario_de_reset(token)
    if not u:
        return None, "El link venció o ya se usó. Pedí uno nuevo."
    err = cambiar_clave(u, nueva)
    if err:
        return None, err
    con = conectar()
    with con:
        con.execute("UPDATE reset_clave SET usado=1 WHERE token_hash=?", (hashlib.sha256(token.encode()).hexdigest(),))
        con.execute("UPDATE usuarios SET fallos=0, bloqueado_hasta=NULL WHERE usuario=?", (u,))
    con.close()
    return u, ""


USUARIO_RE = re.compile(r"^[a-z0-9._-]{2,30}$")


# supervisor (27/11/2026, para Daniela; 09/12: también corrige razón social y asigna encargados): ve y atiende a TODOS
# los clientes como un administrador, pero sin las
# funciones de administrador (Facturación entre clientes, usuarios, sistema, bajas)
ROLES = ("colaborador", "supervisor", "admin")
NOMBRE_ROL = {"colaborador": "colaborador", "supervisor": "supervisor de atención al cliente", "admin": "administrador"}


def cambiar_rol(usuario: str, rol: str) -> str:
    if rol not in ROLES:
        return "Rol inválido"
    con = conectar()
    try:
        with con:
            con.execute("UPDATE usuarios SET rol=? WHERE usuario=?", (rol, usuario))
    finally:
        con.close()
    return ""


def crear(usuario: str, nombre: str, clave: str, rol: str = "colaborador") -> str:
    """Alta desde la pantalla. Devuelve un mensaje de error, o '' si salió bien."""
    usuario = usuario.strip().lower()
    if not USUARIO_RE.match(usuario):
        return "El usuario va en minúsculas, sin espacios ni tildes (2 a 30 caracteres: letras, números, punto, guion)"
    if len(clave) < MIN_LARGO:
        return f"La contraseña tiene que tener al menos {MIN_LARGO} caracteres"
    if rol == "empleado":                                   # nombre viejo del rol
        rol = "colaborador"
    if rol not in ROLES:
        return "Rol inválido"
    con = conectar()
    try:
        if con.execute("SELECT 1 FROM usuarios WHERE usuario=?", (usuario,)).fetchone():
            return f"Ya existe el usuario '{usuario}'"
        with con:
            con.execute("INSERT INTO usuarios (usuario, nombre, hash, rol, activo, creado) VALUES (?,?,?,?,1,?)",
                        (usuario, (nombre.strip() or usuario)[:80], generate_password_hash(clave), rol, ahora()))
    finally:
        con.close()
    return ""


def poner_activo(usuario: str, activo: bool) -> str:
    con = conectar()
    try:
        f = con.execute("SELECT rol, activo FROM usuarios WHERE usuario=?", (usuario,)).fetchone()
        if not f:
            return "No existe ese usuario"
        if not activo and f[0] == "admin":
            n = con.execute("SELECT COUNT(*) FROM usuarios WHERE rol='admin' AND activo=1").fetchone()[0]
            if n <= 1:
                return "No se puede dar de baja al único administrador"
        with con:
            con.execute("UPDATE usuarios SET activo=?, fallos=0, bloqueado_hasta=NULL WHERE usuario=?", (1 if activo else 0, usuario))
    finally:
        con.close()
    return ""


def rol_actual(usuario: str) -> tuple[str, bool] | None:
    """(rol, activo) vigente en la base (09/12/2026: el rol cambiado vale sin volver a ingresar)."""
    con = conectar()
    try:
        r = con.execute("SELECT rol, activo FROM usuarios WHERE usuario=?", (usuario,)).fetchone()
        return (r[0], bool(r[1])) if r else None
    finally:
        con.close()


def existe(usuario: str) -> bool:
    con = conectar()
    r = con.execute("SELECT 1 FROM usuarios WHERE usuario=?", (usuario,)).fetchone()
    con.close()
    return bool(r)


def actividad(n=200):
    con = conectar()
    filas = con.execute("SELECT fecha, usuario, accion, detalle, ip FROM actividad ORDER BY fecha DESC LIMIT ?", (n,)).fetchall()
    con.close()
    return filas


def agregar_nota(cuit, usuario, nombre, texto):
    con = conectar()
    with con:
        con.execute("INSERT INTO notas (cuit, fecha, usuario, nombre, texto) VALUES (?,?,?,?,?)",
                    (cuit, ahora(), usuario, nombre, texto[:2000]))
    con.close()


def notas(cuit=None, n=200):
    con = conectar()
    if cuit:
        filas = con.execute("SELECT id, cuit, fecha, usuario, nombre, texto FROM notas WHERE cuit=? AND borrada=0 "
                            "ORDER BY fecha DESC LIMIT ?", (cuit, n)).fetchall()
    else:
        filas = con.execute("SELECT id, cuit, fecha, usuario, nombre, texto FROM notas WHERE borrada=0 "
                            "ORDER BY fecha DESC LIMIT ?", (n,)).fetchall()
    con.close()
    return [dict(zip(("id", "cuit", "fecha", "usuario", "nombre", "texto"), f)) for f in filas]


def borrar_nota(id_, usuario, es_admin):
    con = conectar()
    with con:
        if es_admin:
            con.execute("UPDATE notas SET borrada=1 WHERE id=?", (id_,))
        else:
            con.execute("UPDATE notas SET borrada=1 WHERE id=? AND usuario=?", (id_, usuario))
    con.close()


def agregar_sugerencia(usuario, nombre, tipo, texto):
    con = conectar()
    with con:
        con.execute("INSERT INTO sugerencias (fecha, usuario, nombre, tipo, texto) VALUES (?,?,?,?,?)",
                    (ahora(), usuario, nombre, tipo, texto[:4000]))
    con.close()


def sugerencias():
    con = conectar()
    filas = con.execute("SELECT id, fecha, nombre, tipo, texto, estado, respuesta FROM sugerencias "
                        "ORDER BY CASE estado WHEN 'Nueva' THEN 0 WHEN 'En curso' THEN 1 ELSE 2 END, fecha DESC").fetchall()
    con.close()
    return [dict(zip(("id", "fecha", "nombre", "tipo", "texto", "estado", "respuesta"), f)) for f in filas]


PENDIENTES_ARCHIVO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pendientes_sistema.json")


def pendientes_sistema() -> list[dict]:
    """13/12/2026 (Gaby): pendientes del sistema que propone Claude (robots_web/pendientes_sistema.json, viene con cada
    versión). En la web se tildan; Claude los da por hechos en el archivo cuando los cumple."""
    try:
        with open(PENDIENTES_ARCHIVO, encoding="utf-8") as fh:
            lista = json.load(fh)
    except (OSError, ValueError):
        lista = []
    con = conectar()
    marcas = {i: (e, f, u) for i, e, f, u in con.execute("SELECT id, estado, fecha, usuario FROM pendientes_sistema")}
    con.close()
    out = []
    for x in lista:
        e, f, u = marcas.get(x.get("id"), ("", "", ""))
        hecho = bool(x.get("hecho")) or e == "hecho"
        out.append({**x, "hecho": hecho, "por": "Claude" if x.get("hecho") else u, "fecha": f})
    return out


def marcar_pendiente(id_: str, hecho: bool, usuario: str) -> None:
    con = conectar()
    with con:
        con.execute("INSERT OR REPLACE INTO pendientes_sistema VALUES (?,?,?,?)",
                    (id_[:60], "hecho" if hecho else "abierto", ahora(), usuario))
    con.close()


def responder_sugerencia(id_, estado, respuesta):
    con = conectar()
    with con:
        con.execute("UPDATE sugerencias SET estado=?, respuesta=? WHERE id=?", (estado, respuesta[:2000], id_))
    con.close()


# ---------------------------------------------------------------- traído de Radar fiscal (17/11/2026)
def marcar_informada(id_, cuit, usuario, nombre, informada=True):
    """Comunicación del DFE que alguien del estudio ya le informó al cliente (sale de las pendientes)."""
    con = conectar()
    with con:
        if informada:
            con.execute("INSERT OR REPLACE INTO informadas VALUES (?,?,?,?,?)", (id_, cuit, ahora(), usuario, nombre))
        else:
            con.execute("DELETE FROM informadas WHERE id=?", (id_,))
    con.close()


def marcar_visto(clave, cuit, usuario, nombre, nota="", visto=True):
    """Deuda histórica (Convenio, Cuentas Tributarias) que el encargado ya revisó: "visto, me ocupo" (17/11/2026)."""
    con = conectar()
    with con:
        if visto:
            con.execute("INSERT OR REPLACE INTO vistos VALUES (?,?,?,?,?,?)", (clave, cuit, ahora(), usuario, nombre, nota[:500]))
        else:
            con.execute("DELETE FROM vistos WHERE clave=?", (clave,))
    con.close()


def vistos(cuit=None) -> dict:
    con = conectar()
    q = "SELECT clave, fecha, nombre, nota, usuario FROM vistos" + (" WHERE cuit=?" if cuit else "")
    r = {f[0]: {"fecha": f[1], "nombre": f[2], "nota": f[3], "usuario": f[4]} for f in con.execute(q, (cuit,) if cuit else ())}
    con.close()
    return r


MOTIVOS_DESCARTE = ["Avisado al cliente", "Alerta sin relevancia", "Otro"]
DIAS_DESCARTE = 30
# 20/11/2026: lo descartado de períodos ANTERIORES a este año (deuda o falta de presentación) no vuelve nunca más.
ANIO_DESCARTE_PERMANENTE = 2020


def clave_alerta(cuit: str, tipo: str, texto: str) -> str:
    """Identifica una alerta por cliente + tipo + texto: si la alerta cambia, es otra y vuelve a aparecer."""
    import hashlib
    return hashlib.sha1(f"{cuit}|{tipo}|{texto}".encode("utf-8")).hexdigest()[:20]


def descartar(cuit, tipo, texto, motivo, nota, usuario, nombre, items=None, siempre: bool = False):
    """items: [(período/obligación, año), ...] que forman la alerta (deuda, faltas de presentación). Se recuerdan uno por
    uno: los de antes de ANIO_DESCARTE_PERMANENTE quedan descartados para siempre; los demás, DIAS_DESCARTE días.
    siempre=True (25/11/2026): la alerta (y sus períodos) no vuelve nunca, salvo que alguien la "vuelva a mostrar"."""
    clave, f = clave_alerta(cuit, tipo, texto), ahora()
    con = conectar()
    with con:
        con.execute("INSERT OR REPLACE INTO descartes (clave, cuit, tipo, texto, motivo, nota, fecha, usuario, nombre, siempre) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (clave, cuit, tipo[:200], texto[:1000], motivo, nota[:300], f, usuario, nombre, int(bool(siempre))))
        for item, anio in items or []:
            con.execute("INSERT OR REPLACE INTO descartes_items (clave, cuit, tipo, item, anio, fecha, motivo, usuario, nombre, "
                        "siempre) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (clave, cuit, tipo[:200], str(item)[:300], anio, f, motivo, usuario, nombre, int(bool(siempre))))
    con.close()


def restaurar_descarte(clave):
    con = conectar()
    with con:
        con.execute("DELETE FROM descartes WHERE clave=?", (clave,))
        con.execute("DELETE FROM descartes_items WHERE clave=?", (clave,))
    con.close()


def items_descartados() -> dict:
    """(cuit, tipo, item) -> descarte vigente: los anteriores a ANIO_DESCARTE_PERMANENTE siempre; el resto, 30 días."""
    limite = (dt.datetime.now() - dt.timedelta(days=DIAS_DESCARTE)).isoformat(timespec="seconds")
    con = conectar()
    r = {}
    for f in con.execute("SELECT clave, cuit, tipo, item, anio, fecha, motivo, usuario, nombre, siempre FROM descartes_items"):
        permanente = bool(f[9]) or (f[4] is not None and f[4] < ANIO_DESCARTE_PERMANENTE)
        f = f[:9]
        if permanente or f[5] >= limite:
            r[(f[1], f[2], f[3])] = dict(zip(("clave", "anio", "fecha", "motivo", "usuario", "nombre"), (f[0],) + f[4:]),
                                         permanente=permanente)
    con.close()
    return r


def descartes_vigentes() -> dict:
    """Descartes de los últimos 30 días (pedido del 18/11/2026: pasado ese plazo, si sigue igual, la alerta vuelve)."""
    limite = (dt.datetime.now() - dt.timedelta(days=DIAS_DESCARTE)).isoformat(timespec="seconds")
    con = conectar()
    r = {f[0]: dict(zip(("cuit", "tipo", "texto", "motivo", "nota", "fecha", "usuario", "nombre", "siempre"), f[1:]))
         for f in con.execute("SELECT clave, cuit, tipo, texto, motivo, nota, fecha, usuario, nombre, siempre FROM descartes "
                              "WHERE fecha >= ? OR siempre = 1", (limite,))}
    con.close()
    return r


# ---------------------------------------------------------------- Proyección de IVA (Gaby 02/12/2026)
def _tablas_proy_iva(con):
    con.execute("CREATE TABLE IF NOT EXISTS iva_ajustes (id INTEGER PRIMARY KEY AUTOINCREMENT, cuit TEXT, periodo TEXT, tipo TEXT, "
                "lado TEXT, importe REAL, detalle TEXT, usuario TEXT, fecha TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS iva_target (cuit TEXT PRIMARY KEY, importe REAL, usuario TEXT, fecha TEXT)")
    # 17/12/2026 (Gaby): regla del objetivo cuando no es un monto fijo: "pct_venta" (valor = %) o "costos"
    con.execute("CREATE TABLE IF NOT EXISTS iva_regla (cuit TEXT PRIMARY KEY, tipo TEXT, valor REAL, usuario TEXT, fecha TEXT)")


def iva_ajustes(periodo: str, cuit: str | None = None) -> dict:
    """cuit -> [ajustes del mes] (IVA de tickets y de despachos cargado a mano por el equipo)."""
    con = conectar()
    _tablas_proy_iva(con)
    q = "SELECT id, cuit, tipo, lado, importe, detalle, usuario, fecha FROM iva_ajustes WHERE periodo=?"
    args = [periodo]
    if cuit:
        q += " AND cuit=?"
        args.append(cuit)
    out: dict = {}
    for f in con.execute(q + " ORDER BY id", args):
        out.setdefault(f[1], []).append({"id": f[0], "tipo": f[2], "lado": f[3], "importe": f[4], "detalle": f[5],
                                         "usuario": f[6], "fecha": f[7]})
    con.close()
    return out


def agregar_iva_ajuste(cuit: str, periodo: str, tipo: str, lado: str, importe: float, detalle: str, usuario: str) -> None:
    con = conectar()
    with con:
        _tablas_proy_iva(con)
        con.execute("INSERT INTO iva_ajustes (cuit, periodo, tipo, lado, importe, detalle, usuario, fecha) VALUES (?,?,?,?,?,?,?,?)",
                    (cuit, periodo, tipo, lado, float(importe), str(detalle)[:200], usuario, ahora()))
    con.close()


def borrar_iva_ajuste(cuit: str, id_: int) -> None:
    con = conectar()
    with con:
        _tablas_proy_iva(con)
        con.execute("DELETE FROM iva_ajustes WHERE id=? AND cuit=?", (int(id_), cuit))
    con.close()


def _tabla_seg_iva(con):
    con.execute("CREATE TABLE IF NOT EXISTS iva_seguimiento (cuit TEXT, periodo TEXT, enviado INTEGER DEFAULT 0, "
                "enviado_por TEXT, enviado_fecha TEXT, comentario TEXT, comentario_por TEXT, comentario_fecha TEXT, "
                "PRIMARY KEY (cuit, periodo))")
    cols = {r[1] for r in con.execute("PRAGMA table_info(iva_seguimiento)")}
    if "similar" not in cols:                      # 04/12/2026: "no se envió porque es similar a la anterior"
        con.execute("ALTER TABLE iva_seguimiento ADD COLUMN similar INTEGER DEFAULT 0")
        con.execute("ALTER TABLE iva_seguimiento ADD COLUMN similar_por TEXT")
        con.execute("ALTER TABLE iva_seguimiento ADD COLUMN similar_fecha TEXT")
    # 04/12/2026 (Gaby): historial de cada proyección (una por corrida) para comparar con la anterior
    con.execute("CREATE TABLE IF NOT EXISTS iva_proy_hist (cuit TEXT, periodo TEXT, corrida TEXT, resultado REAL, "
                "debito REAL, credito REAL, PRIMARY KEY (cuit, periodo, corrida))")


def iva_seguimiento(periodo: str) -> dict:
    """cuit -> {enviado, enviado_por, enviado_fecha, comentario, ...} de la Proyección de IVA del mes (Gaby 03/12/2026)."""
    con = conectar()
    _tabla_seg_iva(con)
    r = {f[0]: {"enviado": bool(f[1]), "enviado_por": f[2], "enviado_fecha": f[3], "comentario": f[4] or "",
                "comentario_por": f[5], "comentario_fecha": f[6], "similar": bool(f[7]), "similar_por": f[8],
                "similar_fecha": f[9]}
         for f in con.execute("SELECT cuit, enviado, enviado_por, enviado_fecha, comentario, comentario_por, comentario_fecha, "
                              "similar, similar_por, similar_fecha FROM iva_seguimiento WHERE periodo=?", (periodo,))}
    con.close()
    return r


def guardar_iva_seguimiento(cuit: str, periodo: str, usuario: str, enviado: bool | None = None, comentario: str | None = None,
                            similar: bool | None = None) -> None:
    con = conectar()
    with con:
        _tabla_seg_iva(con)
        con.execute("INSERT OR IGNORE INTO iva_seguimiento (cuit, periodo) VALUES (?,?)", (cuit, periodo))
        if enviado is not None:
            con.execute("UPDATE iva_seguimiento SET enviado=?, enviado_por=?, enviado_fecha=? WHERE cuit=? AND periodo=?",
                        (1 if enviado else 0, usuario if enviado else None, ahora() if enviado else None, cuit, periodo))
        if comentario is not None:
            con.execute("UPDATE iva_seguimiento SET comentario=?, comentario_por=?, comentario_fecha=? WHERE cuit=? AND periodo=?",
                        (comentario[:2000], usuario, ahora(), cuit, periodo))
        if similar is not None:
            con.execute("UPDATE iva_seguimiento SET similar=?, similar_por=?, similar_fecha=? WHERE cuit=? AND periodo=?",
                        (1 if similar else 0, usuario if similar else None, ahora() if similar else None, cuit, periodo))
    con.close()


def iva_proy_hist(periodo: str) -> dict:
    """cuit -> [(corrida, resultado), ...] guardado al mirar la Proyección de IVA."""
    con = conectar()
    _tabla_seg_iva(con)
    out: dict = {}
    for c, fe, r in con.execute("SELECT cuit, corrida, resultado FROM iva_proy_hist WHERE periodo=? ORDER BY corrida", (periodo,)):
        out.setdefault(c, []).append((fe, r))
    con.close()
    return out


def iva_proy_anterior(periodo: str, actuales: dict) -> dict:
    """04/12/2026 (Gaby): guarda la proyección de cada corrida y devuelve, por cliente, la de la corrida ANTERIOR a la
    actual ({resultado, corrida}). actuales: cuit -> (corrida, resultado, debito, credito)."""
    con = conectar()
    out = {}
    with con:
        _tabla_seg_iva(con)
        for cuit, (corrida, res, deb, cred) in actuales.items():
            if not corrida:
                continue
            con.execute("INSERT OR REPLACE INTO iva_proy_hist VALUES (?,?,?,?,?,?)", (cuit, periodo, corrida, res, deb, cred))
            f = con.execute("SELECT corrida, resultado FROM iva_proy_hist WHERE cuit=? AND periodo=? AND corrida<? "
                            "ORDER BY corrida DESC LIMIT 1", (cuit, periodo, corrida)).fetchone()
            if f:
                out[cuit] = {"corrida": f[0], "resultado": f[1]}
    con.close()
    return out


def iva_targets() -> dict:
    con = conectar()
    _tablas_proy_iva(con)
    r = {f[0]: f[1] for f in con.execute("SELECT cuit, importe FROM iva_target")}
    con.close()
    return r


def iva_reglas() -> dict:
    """cuit -> {"tipo": "fijo"|"pct_venta"|"costos", "valor"} (fijo sale de iva_target)."""
    con = conectar()
    _tablas_proy_iva(con)
    r = {f[0]: {"tipo": f[1], "valor": f[2], "usuario": f[3], "fecha": f[4]} for f in con.execute(
        "SELECT cuit, tipo, valor, usuario, fecha FROM iva_regla")}
    for f in con.execute("SELECT cuit, importe, usuario, fecha FROM iva_target"):
        r.setdefault(f[0], {"tipo": "fijo", "valor": f[1], "usuario": f[2], "fecha": f[3]})
    con.close()
    return r


def poner_iva_regla(cuit: str, tipo: str | None, valor: float | None, usuario: str) -> None:
    """tipo None = sin objetivo; "fijo" = IVA a pagar fijo (iva_target); "pct_venta"; "costos"."""
    con = conectar()
    with con:
        _tablas_proy_iva(con)
        con.execute("DELETE FROM iva_regla WHERE cuit=?", (cuit,))
        con.execute("DELETE FROM iva_target WHERE cuit=?", (cuit,))
        if tipo == "fijo" and valor is not None:
            con.execute("INSERT INTO iva_target (cuit, importe, usuario, fecha) VALUES (?,?,?,?)", (cuit, float(valor), usuario, ahora()))
        elif tipo in ("pct_venta", "costos"):
            con.execute("INSERT INTO iva_regla (cuit, tipo, valor, usuario, fecha) VALUES (?,?,?,?,?)",
                        (cuit, tipo, float(valor) if valor is not None else None, usuario, ahora()))
    con.close()


def poner_iva_target(cuit: str, importe: float | None, usuario: str) -> None:
    con = conectar()
    with con:
        _tablas_proy_iva(con)
        con.execute("DELETE FROM iva_regla WHERE cuit=?", (cuit,))
        if importe is None:
            con.execute("DELETE FROM iva_target WHERE cuit=?", (cuit,))
        else:
            con.execute("INSERT OR REPLACE INTO iva_target (cuit, importe, usuario, fecha) VALUES (?,?,?,?)",
                        (cuit, float(importe), usuario, ahora()))
    con.close()


# ---------------------------------------------------------------- DDJJ prescriptas (Gaby 02/12/2026)
def _tabla_prescriptas(con):
    con.execute("CREATE TABLE IF NOT EXISTS ddjj_prescriptas (cuit TEXT, item TEXT, detalle TEXT, fecha TEXT, usuario TEXT, "
                "nombre TEXT, PRIMARY KEY (cuit, item))")


def marcar_prescriptas(cuit: str, items: list, usuario: str, nombre: str) -> int:
    """items: [(item, detalle)]. item = 'impuesto|concepto|período' (como datos.item_ddjj). No se muestran más como falta."""
    con = conectar()
    with con:
        _tabla_prescriptas(con)
        for item, detalle in items:
            con.execute("INSERT OR REPLACE INTO ddjj_prescriptas (cuit, item, detalle, fecha, usuario, nombre) VALUES (?,?,?,?,?,?)",
                        (cuit, str(item)[:300], str(detalle)[:300], ahora(), usuario, nombre))
    con.close()
    return len(items)


def desmarcar_prescripta(cuit: str, item: str) -> None:
    con = conectar()
    with con:
        _tabla_prescriptas(con)
        con.execute("DELETE FROM ddjj_prescriptas WHERE cuit=? AND item=?", (cuit, item))
    con.close()


def prescriptas(cuit: str) -> dict:
    """item -> {detalle, fecha, usuario, nombre} de las DDJJ marcadas prescriptas de un cliente."""
    con = conectar()
    _tabla_prescriptas(con)
    r = {f[0]: {"detalle": f[1], "fecha": f[2], "usuario": f[3], "nombre": f[4]}
         for f in con.execute("SELECT item, detalle, fecha, usuario, nombre FROM ddjj_prescriptas WHERE cuit=?", (cuit,))}
    con.close()
    return r


def informadas() -> dict:
    con = conectar()
    r = {f[0]: {"fecha": f[1], "nombre": f[2]} for f in con.execute("SELECT id, fecha, nombre FROM informadas")}
    con.close()
    return r


def asignados(usuario: str) -> set:
    """CUITs que lleva un usuario: es el encargado o está en el equipo del cliente (pedido del 18/11/2026:
    cada colaborador ve solo sus clientes; los administradores ven todo)."""
    import json as _json
    con = conectar()
    filas = con.execute("SELECT cuit, datos FROM datos_cliente").fetchall()
    con.close()
    out = set()
    for cuit, txt in filas:
        try:
            d = _json.loads(txt or "{}")
        except ValueError:
            continue
        equipo = {x.strip() for x in str(d.get("equipo") or "").split(",") if x.strip()}
        if d.get("encargado") == usuario or usuario in equipo:
            out.add(cuit)
    return out


def encargados() -> dict:
    """{cuit: usuario encargado} de todos los clientes (para el tablero, 20/11/2026)."""
    import json as _json
    con = conectar()
    filas = con.execute("SELECT cuit, datos FROM datos_cliente").fetchall()
    con.close()
    out = {}
    for cuit, txt in filas:
        try:
            out[cuit] = (_json.loads(txt or "{}") or {}).get("encargado") or ""
        except ValueError:
            pass
    return out


def borrar_cliente(cuit: str, usuario: str) -> int:
    """Baja de un cliente en la web (25/11/2026): datos, encargado y equipo, descartes y vistos. La actividad queda."""
    con = conectar()
    n = 0
    with con:
        for t in ("datos_cliente", "descartes", "descartes_items", "vistos", "informadas"):
            try:
                n += con.execute(f"DELETE FROM {t} WHERE cuit=?", (cuit,)).rowcount
            except sqlite3.OperationalError:
                pass
        con.execute("INSERT INTO actividad VALUES (?,?,?,?,?)", (ahora(), usuario, "cliente dado de baja", cuit, ""))
    con.close()
    return n


def datos_cliente(cuit) -> dict:
    import json as _json
    con = conectar()
    f = con.execute("SELECT datos, actualizado, usuario FROM datos_cliente WHERE cuit=?", (cuit,)).fetchone()
    con.close()
    if not f:
        return {}
    try:
        d = _json.loads(f[0])
    except ValueError:
        d = {}
    d["_actualizado"], d["_usuario"] = f[1], f[2]
    return d


def razones_corregidas() -> dict:
    """{cuit: razón social} corregida a mano por un admin (se ve enseguida, antes de que el robot la publique)."""
    import json as _json
    con = conectar()
    filas = con.execute("SELECT cuit, datos FROM datos_cliente").fetchall()
    con.close()
    out = {}
    for cuit, txt in filas:
        try:
            r = (_json.loads(txt or "{}") or {}).get("razon_social_corregida")
        except ValueError:
            r = None
        if r:
            out[cuit] = r
    return out


def guardar_datos_cliente(cuit, datos: dict, usuario):
    import json as _json
    con = conectar()
    with con:
        con.execute("INSERT OR REPLACE INTO datos_cliente VALUES (?,?,?,?)",
                    (cuit, _json.dumps(datos, ensure_ascii=False), ahora(), usuario))
    con.close()
    try:
        publicar_contactos()
    except OSError:
        pass


def listar():
    con = conectar()
    filas = con.execute("SELECT usuario, nombre, rol, activo, ultimo_ingreso, email FROM usuarios ORDER BY usuario").fetchall()
    con.close()
    return filas


# 13/12/2026 (Gaby): el estudio se divide en áreas. Un área con módulo propio deja ver, SOLO en ese módulo, a todos los
# clientes que lo usan (la liquidadora liquida sueldos de clientes de otros encargados). Lo demás de esos clientes no.
AREAS = {"impuestos": "Impuestos", "sueldos": "Sueldos", "auditoria": "Auditoría",
         "atencion": "Servicios al cliente", "sistemas": "Sistemas", "puesto": "Puesteros (facturación)"}
MODULO_AREA = {"sueldos": "sueldos", "puesto": "puesto"}       # módulo -> área que lo abre para todos los clientes


def areas_de(usuario: str) -> set:
    con = conectar()
    f = con.execute("SELECT areas FROM usuarios WHERE usuario=?", ((usuario or "").strip().lower(),)).fetchone()
    con.close()
    return {a for a in str((f or [""])[0] or "").split(",") if a in AREAS}


def areas_todos() -> dict:
    con = conectar()
    filas = con.execute("SELECT usuario, areas FROM usuarios").fetchall()
    con.close()
    return {u: [a for a in str(x or "").split(",") if a in AREAS] for u, x in filas}


def poner_areas(usuario: str, areas) -> None:
    con = conectar()
    with con:
        con.execute("UPDATE usuarios SET areas=? WHERE usuario=?",
                    (",".join(a for a in AREAS if a in set(areas or [])), (usuario or "").strip().lower()))
    con.close()


EMAIL_RE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")


def poner_email(usuario: str, email: str) -> str:
    email = (email or "").strip()
    if email and not EMAIL_RE.match(email):
        return "El mail no es válido"
    con = conectar()
    with con:
        con.execute("UPDATE usuarios SET email=? WHERE usuario=?", (email, usuario))
    con.close()
    publicar_contactos()
    return ""


def publicar_contactos() -> None:
    """Deja en la bandeja los contactos que usan los avisos del robot (el robot no ve la base de la web):
    {cuit: {razon_social, encargado, encargado_nombre, encargado_email, emails_cliente}}."""
    import json as _json
    from . import pedidos
    if not pedidos.listo():
        return
    con = conectar()
    us = {u: (n, e) for u, n, e in con.execute("SELECT usuario, nombre, email FROM usuarios WHERE activo=1")}
    admins = [e for (e,) in con.execute("SELECT email FROM usuarios WHERE activo=1 AND rol='admin' AND email<>''") if e]
    supervisores = [e for (e,) in con.execute("SELECT email FROM usuarios WHERE activo=1 AND rol='supervisor' AND email<>''") if e]
    filas = con.execute("SELECT cuit, datos FROM datos_cliente").fetchall()
    con.close()
    out = {}
    for cuit, d in filas:
        try:
            d = _json.loads(d)
        except ValueError:
            continue
        enc = d.get("encargado", "")
        out[cuit] = {"encargado": enc, "encargado_nombre": (us.get(enc) or ("", ""))[0] or "",
                     "encargado_email": (us.get(enc) or ("", ""))[1] or "",
                     "medios_vep": [m for m in (d.get("medios_vep") or "").split(", ") if m],
                     "emails_cliente": [m.strip() for m in re.split(r"[,;\s]+", d.get("emails", "")) if EMAIL_RE.match(m.strip())],
                     # 25/11/2026: el robot no entra a la jurisdicción que no le corresponde (régimen local)
                     "regimen_iibb": d.get("regimen_iibb", ""), "jurisdicciones_iibb": d.get("jurisdicciones_iibb", ""),
                     "no_corresponde": d.get("no_corresponde", ""),
                     "iva_90_dias": d.get("iva_90_dias", ""),
                     # 04/12/2026 (Gaby): exento / monotributo no usan el Portal IVA: los robots lo leen de acá
                     "condicion_iva": d.get("condicion_iva", "")}
    out["_admins"] = admins
    out["_supervisores"] = supervisores
    ruta = os.path.join(pedidos.PEDIDOS, "_contactos.txt")
    tmp = ruta + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        _json.dump(out, f, ensure_ascii=False)
    os.replace(tmp, ruta)


def _pedir_clave():
    while True:
        a = getpass.getpass(f"Contraseña nueva (mínimo {MIN_LARGO} caracteres, no se ve): ")
        b = getpass.getpass("Repetila: ")
        if a != b:
            print("No coinciden.")
        elif len(a) < MIN_LARGO:
            print("Muy corta.")
        else:
            return a


def _main(a):
    if not a or a[0] not in ("crear", "clave", "baja", "alta", "listar"):
        print(__doc__)
        return 1
    con = conectar()
    if a[0] == "listar":
        for u in listar():
            print(f"{u[0]:15} {u[1] or '':30} {u[2]:9} {'activo' if u[3] else 'BAJA':7} último ingreso: {u[4] or '-'}")
        return 0
    usuario = a[1].strip().lower()
    if a[0] == "crear":
        nombre = a[2] if len(a) > 2 and not a[2].startswith("--") else usuario
        rol = "admin" if "--admin" in a else "colaborador"
        clave = _pedir_clave()
        with con:
            con.execute("INSERT OR REPLACE INTO usuarios (usuario, nombre, hash, rol, activo, creado) VALUES (?,?,?,?,1,?)",
                        (usuario, nombre, generate_password_hash(clave), rol, ahora()))
        print(f"Usuario '{usuario}' creado ({rol}).")
    elif a[0] == "clave":
        print(cambiar_clave(usuario, _pedir_clave()) or "Contraseña cambiada.")
    elif a[0] in ("baja", "alta"):
        with con:
            con.execute("UPDATE usuarios SET activo=? WHERE usuario=?", (1 if a[0] == "alta" else 0, usuario))
        print(f"Usuario '{usuario}': {a[0]}.")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
