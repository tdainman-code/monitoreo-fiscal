"""Pruebas del control del TXT de ventas del Portal IVA (RG 3685), con datos inventados."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from robots_web import portal_iva as pi  # noqa: E402

ok = True


def chk(c, n):
    global ok
    ok = ok and bool(c)
    print(("✔ " if c else "✘ ") + n)


def a(t, pv, n, neto, alic, iva):
    return f"{t:03d}{pv:05d}{n:020d}{round(neto * 100):015d}{alic:04d}{round(iva * 100):015d}"


def c(t, pv, n, total, cant, doc_tipo=80, hasta=None, exento=0.0):
    r = ("20261005" + f"{t:03d}{pv:05d}{n:020d}{(hasta or n):020d}{doc_tipo:02d}{'30000000007':0>20}" + "CLIENTE DE PRUEBA".ljust(30)
         + f"{round(total * 100):015d}" + "0" * 15 * 2 + f"{round(exento * 100):015d}" + "0" * 15 * 4 + "PES" + "0001000000"
         + str(cant) + "0" + "0" * 15 + "00000000")
    assert len(r) == 266, len(r)
    return r


ALIC = "\r\n".join([a(1, 4, 100, 1000, 4, 105), a(1, 4, 101, 2000, 4, 210), a(1, 4, 101, 100, 5, 21),
                    a(1, 4, 103, 500, 4, 60), a(1, 4, 103, 500, 4, 52.5), a(6, 4, 1, 300, 4, 31.5)]) + "\r\n"
CBTE = "\r\n".join([c(1, 4, 100, 1105, 1), c(1, 4, 101, 2331, 2), c(1, 4, 103, 1200, 1), c(1, 4, 104, 50, 0, exento=50),
                    c(6, 4, 1, 331.5, 1, doc_tipo=99), c(1, 4, 105, 999, 1)])
chk(pi.tipo_archivo(ALIC) == "alicuotas" and pi.tipo_archivo(CBTE) == "comprobantes", "reconoce los dos archivos")
la, lc = pi.leer_alicuotas(ALIC), pi.leer_comprobantes(CBTE)
chk(la["renglones"][0]["neto"] == 1000 and la["renglones"][0]["iva"] == 105 and lc["renglones"][1]["cant_alic"] == 2, "lee importes")
r = pi.controlar(la, puestero=True)
t = " | ".join(x for _, x in r["alertas"])
print(t)
chk("al 21 %" in t and "flete" in t and any(n == "revisar" and "21 %" in x for n, x in r["alertas"]), "puestero: ventas al 21 % para revisar (puede ser un servicio)")
chk("no es el neto por la alícuota" in t and "103" in t, "IVA mal calculado")
chk("repetido" in t, "comprobante repetido con la misma alícuota")
chk("faltan 1 número" in t and "102" in t, "salto de numeración en las A")
chk(r["totales"][0]["alic"] == "10,5 %" and r["totales"][0]["n"] == 5, "totales por alícuota")
r2 = pi.controlar(la, lc, emitidos_arca={(1, 4, 100), (1, 4, 101), (1, 4, 102), (1, 4, 103), (1, 4, 104), (6, 4, 1)})
t2 = " | ".join(x for _, x in r2["alertas"])
print(t2)
chk("sin sus renglones" in t2 and "105" in t2, "comprobante sin alícuotas")
chk("total no cierra" in t2, "total que no cierra")
chk("emitidos en ARCA" in t2 and "102" in t2, "emitido en ARCA que falta en el archivo")
chk("no figuran emitidos" in t2 and "105" in t2, "en el archivo y no en Mis Comprobantes")
chk("21 %" not in t2, "no puestero: el 21 % no es error")
chk(pi.cuit_periodo_de_nombre("20-12345678-9_2026-10_4_Ventas_LID_rg3685_alicuotas.txt") == ("20123456789", "2026-10"), "CUIT y período del nombre")
chk(pi.leer_alicuotas("123\n")["malos"] == [1], "renglón con otro largo")
r3 = pi.controlar(pi.leer_alicuotas(a(60, 6, 10, 1000, 4, 105)), emitidos_arca=set())
t3 = " | ".join(f"{n}:{x}" for n, x in r3["alertas"])
chk("info:1 líquido" in t3 and "revisar" not in t3 and r3["revisar"] == 0, f"líquido producto: aviso informativo, no para revisar ({t3})")
r4 = pi.controlar(la, puestero=True, pv_otras={4})
t4 = " | ".join(f"{n}:{x}" for n, x in r4["alertas"])
chk("info:ventas al 21 % de los puntos de venta de otras actividades" in t4 and not any(n == "revisar" and "21 %" in x for n, x in r4["alertas"]),
    "punto de venta de otra actividad: el 21 % no se marca")
print("fin", "OK" if ok else "CON FALLAS")
sys.exit(0 if ok else 1)
