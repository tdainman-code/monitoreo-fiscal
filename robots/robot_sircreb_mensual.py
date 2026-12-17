"""SIRCREB / SIRCUPA mensual detallado, solo (Gaby 17/12/2026): «un botón en Puesto y en el resto de los clientes para
bajar SIRCREB y SIRCUPA mensuales detallados, para saber cuánto dinero mueven en sus cuentas».

Entra a SIFERE Web Consultas (COMARB) con la clave fiscal y lee el padrón y el detalle mensual de las recaudaciones
bancarias (bancos: CBU) y de billeteras (SIRCUPA: CVU) de los meses pedidos (12 por defecto, hasta 36). Lo leído queda
en la Biblioteca (fuente «sircreb»), igual que lo que baja la corrida de SIFERE. No lee DDJJ, deuda ni pagos.
"""
from __future__ import annotations

import os
import re

from . import arca
from . import robot_sifere as sf

DATOS = sf.DATOS


def paso(cuit: str, pers: list[tuple[int, int]], estado: dict):
    def fn(ctx, portal):
        http_comarb: list[str] = []
        anotar = lambda req: http_comarb.append(req.url) if re.match(r"^http://[^/]*comarb\.gob\.ar", req.url) else None  # noqa: E731
        ctx.on("request", anotar)
        try:
            try:
                page = arca.abrir_servicio(ctx, portal, "sifere_consultas")
            except arca.RequiereIntervencion:
                estado["sircreb"] = ("SIN SERVICIO: el CUIT no tiene el servicio «SIFERE Consultas» (COMARB) en la clave "
                                     "fiscal; sin él no se puede ver el SIRCREB")
                return dict(estado)
            page.wait_for_load_state("domcontentloaded")
            sf._pasar_a_https(page, http_comarb)
            sf.elegir_contribuyente(page, cuit, http_comarb)
            from . import robot_sircreb

            def ir(url):
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=60_000)
                except Exception:
                    if not page.url.startswith(("chrome-error", "http://")) and not http_comarb:
                        raise
                arca.pausa(1.0, 2.0)
                sf._pasar_a_https(page, http_comarb)
            estado["sircreb"] = robot_sircreb.leer(page, cuit, ir, pers=pers)
            page.close()
            return dict(estado)
        finally:
            ctx.remove_listener("request", anotar)
    return fn


def correr(cuit, periodo, usuario, clave, metodo="Directo", visible=False, meses=12, **_):
    meses = max(1, min(int(meses or 12), 36))
    pers = [(int(p[:4]), int(p[5:])) for p in sorted(arca.periodos_ultimos(meses, periodo or None))]
    estado: dict = {}
    r = arca.ejecutar(usuario, clave, [("sircreb", paso(cuit, pers, estado))], os.path.join(DATOS, cuit, "capturas"), visible)
    return {"cuit": cuit, "sircreb": estado.get("sircreb", ""), "reingresos": r["_reingresos"]}
