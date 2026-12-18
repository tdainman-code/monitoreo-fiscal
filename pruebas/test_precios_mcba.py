"""Precios del Mercado Central (18/12/2026): enlaces irregulares de la página y lectura de las planillas. Sin internet:
la página y los ZIP son inventados."""
import datetime as dt
import io
import os
import sys
import tempfile
import zipfile

T = tempfile.mkdtemp()
os.environ["ROBOTS_WEB_DATOS"] = os.path.join(T, "web")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openpyxl import Workbook  # noqa: E402
from robots_web import puesto as pu, puesto_pileta as pl, precios_mcba as mc  # noqa: E402

pu.BASE = os.path.join(T, "web", "puesto")
ok = True


def chk(c, m):
    global ok
    print(("✔ " if c else "✘ ") + m)
    ok = ok and bool(c)


PAG = """<a href="/sites/default/files/precios_mayoristas/FRUTAS_DICIEMBRE-26_0.zip">x</a>
<a href="https://mercadocentral.gob.ar/sites/default/files/precios_mayoristas/HORTALIZA_DICIEMBRE-26_0.zip">x</a>
<a href="/sites/default/files/precios_mayoristas/FRUTAS_NOVIEMBRE-26.zip">x</a>
<a href="/sites/default/files/precios_mayoristas/HORTALIZA_SEPTIENBRE_26_0.zip">x</a>
<a href="/sites/default/files/precios_mayoristas/FRUTRAS_AGOSTO-26_0.zip">x</a>
<a href="/sites/default/files/precios_mayoristas/HORTALIZAS%20ENERO-26_0.zip">x</a>
<a href="/sites/default/files/precios_mayoristas/HORTALIZAS-MAYO-2026.zip">x</a>"""
L = mc.enlaces(PAG)
chk(L.get(("frutas", 2026, 12), "").endswith("FRUTAS_DICIEMBRE-26_0.zip") and ("hortalizas", 2026, 12) in L
    and ("hortalizas", 2026, 9) in L and ("frutas", 2026, 8) in L and ("hortalizas", 2026, 1) in L
    and ("hortalizas", 2026, 5) in L, f"enlaces con nombres irregulares ({len(L)})")


def xlsx(filas):
    wb = Workbook()
    for f in filas:
        wb.active.append(f)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def zipear(archivos):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, c in archivos.items():
            z.writestr(n, c)
    return b.getvalue()


# formato con precio por bulto y kilos del envase, fecha en el nombre del archivo, títulos en la fila 3
H = xlsx([["MERCADO CENTRAL"], [], ["ESP", "VAR", "PROC", "ENV", "KG", "CAL", "MAPREC", "MOPREC", "MIPREC"],
          ["TOMATE", "REDONDO", "CORRIENTES", "CAJON", 18, "G", 36000, 30000, 25000],
          ["TOMATE", "PERITA", "BS AS", "CAJON", 18, "M", 30000, 27000, 20000],
          ["PAPA", "NEGRA", "BS AS", "BOLSA", 20, "", 9000, 7000, 4000]])
# formato con precio por kilo y columna de fecha
F = xlsx([["FECHA", "ESPECIE", "VARIEDAD", "PRECIO MAXIMO KG", "PRECIO MODAL KG", "PRECIO MINIMO KG"],
          [dt.datetime(2026, 12, 15), "BANANA", "ECUADOR", 2000, 1750, 1500],
          [dt.datetime(2026, 12, 16), "BANANA", "BRASIL", 1900, 1650, 1400]])
ZH = zipear({"RP151226.xlsx": H, "LEAME.pdf": b"%PDF"})
ZF = zipear({"frutas/diciembre.xlsx": F})
r, dg = mc.leer_zip(ZH, 2026, 12)
chk(len(r) == 3 and r[0][1] == dt.date(2026, 12, 15) and round(r[0][2], 2) == round(30000 / 18, 2),
    "hortalizas: modal del bulto / kilos, fecha del nombre del archivo")
r2, _ = mc.leer_zip(ZF, 2026, 12)
chk(len(r2) == 2 and r2[0][2] == 1750, "frutas: precio modal por kilo y fecha de la columna")
r3, dg3 = mc.leer_zip(zipear({"x.xlsx": xlsx([["hola", "chau"], [1, 2]])}), 2026, 12)
chk(not r3 and "Primeras filas" in dg3, "planilla que no se entiende: diagnóstico con las primeras filas")



def dbf(campos, filas):
    import struct
    lreg = 1 + sum(l for _, _, l in campos)
    lcab = 32 + 32 * len(campos) + 1
    b = bytearray(struct.pack("<BBBBIHH20x", 0x03, 126, 12, 1, len(filas), lcab, lreg))
    for n, t, l in campos:
        b += n.encode().ljust(11, b"\0") + t.encode() + b"\0" * 4 + bytes([l]) + b"\0" * 15
    b += b"\r"
    for f in filas:
        b += b" " + b"".join(str(v).encode("latin-1")[:l].rjust(l) if t == "N" else str(v).encode("latin-1")[:l].ljust(l)
                             for v, (_, t, l) in zip(f, campos))
    return bytes(b + b"\x1a")


C_ = [("ESP", "C", 15), ("VAR", "C", 15), ("ENV", "C", 10), ("KG", "N", 6), ("MAPREC", "N", 10), ("MOPREC", "N", 10),
      ("MIPREC", "N", 10), ("MAPRECKG", "N", 10), ("MOPRECKG", "N", 10), ("MIPRECKG", "N", 10)]
D1 = dbf(C_, [["TOMATE", "REDONDO", "CAJON", 18, 36000, 30000, 25000, 2000, 1666.67, 1388.89],
              ["ZANAHORIA", "", "BOLSA", 20, 12000, 10000, 8000, 600, 500, 400]])
r5, d5 = mc.leer_zip(zipear({"RH011226.XLS": D1}), 2026, 12)
chk(len(r5) == 2 and r5[0][1] == dt.date(2026, 12, 1) and r5[0][2] == 1666.67 and r5[1][0] == "ZANAHORIA",
    "MCBA real: .XLS que es dBase (precio modal por kilo, fecha del nombre RH011226)")
HT = ("<table><tr><th>Especie</th><th>Variedad</th><th>Kg</th><th>Precio modal</th></tr>"
      "<tr><td>PAPA</td><td>NEGRA</td><td>20</td><td>7.000,00</td></tr></table>").encode("latin-1")
r6, _ = mc.leer_zip(zipear({"RH021226.XLS": HT}), 2026, 12)
chk(len(r6) == 1 and r6[0][2] == 350 and r6[0][1] == dt.date(2026, 12, 2), ".XLS que es HTML")
TX = "ESPECIE\tVARIEDAD\tKG\tMOPREC\nLIMON\tEUREKA\t18\t17000\n".encode("latin-1")
r7, _ = mc.leer_zip(zipear({"RF031226.XLS": TX}), 2026, 12)
chk(len(r7) == 1 and round(r7[0][2], 2) == round(17000 / 18, 2), ".XLS que es texto separado por tabulaciones")
r8, d8 = mc.leer_zip(zipear({f"RF{d:02d}1226.XLS": b"\x99\x98basura" for d in (1, 2, 3)}), 2026, 12)
chk(not r8 and "Empieza con" in d8 and "(y 2 archivos más igual)" in d8, "formato desconocido: muestra cómo empieza el archivo, una sola vez")
r9, _ = mc.leer_zip(zipear({"HORTALIZAS DICIEMBRE-26.zip": zipear({"RH011226.XLS": D1})}), 2026, 12)
chk(len(r9) == 2, "ZIP adentro de otro ZIP")

RESP = {mc.PAGINA: PAG.encode(), "FRUTAS_DICIEMBRE-26_0.zip": ZF, "HORTALIZA_DICIEMBRE-26_0.zip": ZH}


def falso(url):
    for k, v in RESP.items():
        if url == k or url.endswith(k):
            return v
    raise OSError("404 " + url)


res = mc.correr(2, hoy=dt.date(2026, 12, 18), bajar=falso)
d = pl.precios()
chk(not res["error"] and res["especies"] == 3 and "TOMATE" in d["productos"]
    and d["productos"]["TOMATE"]["semanas"]["2026-12-14"] == round((30000 / 18 + 27000 / 18) / 2, 2),
    f"corrida completa: guarda la mediana por especie y semana ({res['precios']} precios, faltan {res['faltan']})")
chk(pl.precio_kg("TOMATE REDONDO - CONSUMO", dt.date(2026, 12, 3)) and pl.precio_kg("BANANA", dt.date(2026, 12, 17)) == 1700,
    "el precio se usa para valorizar el DTV-e")
chk(mc.estado().get("precios") == res["precios"] and not mc.estado().get("corriendo"), "estado de la última bajada")
r4 = mc.correr(1, hoy=dt.date(2026, 12, 18), bajar=lambda u: (_ for _ in ()).throw(OSError("sin red")))
chk("sin red" in r4["error"], "sin conexión: queda el error a la vista")
print("fin", "OK" if ok else "CON FALLAS")
sys.exit(0 if ok else 1)
