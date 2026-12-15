"""Pruebas del ranking de saldos a favor de IIBB (datos inventados)."""
import json
import os
import sys
import tempfile

T = tempfile.mkdtemp()
os.environ["ROBOTS_DATOS"] = os.path.join(T, "datos")
os.environ["ROBOTS_WEB_DATOS"] = os.path.join(T, "web")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from robots_web import datos, saldos_iibb as si  # noqa: E402

datos.DATOS = os.environ["ROBOTS_DATOS"]
ok = True


def chk(c, n):
    global ok
    ok = ok and bool(c)
    print(("✔ " if c else "✘ ") + n)


def mes(cuit, per, jurs):
    d = os.path.join(datos.DATOS, cuit, "sifere")
    os.makedirs(d, exist_ok=True)
    json.dump({"jurisdicciones": {j: {"liquidacion": v} for j, v in jurs.items()}}, open(os.path.join(d, f"{per}.json"), "w"))


A, B = "30000000007", "30000000015"
for i in range(14):
    per = f"{2025 + (i + 10) // 12}-{(i + 10) % 12 + 1:02d}"          # 2025-11 .. 2026-12
    # A en Buenos Aires: SIRCREB siempre mayor que el impuesto, el saldo crece
    mes(A, per, {"902": {"determinado": 100.0, "retenciones": 10.0, "recaudaciones_bancarias": 150.0, "percepciones": 0.0,
                         "favor_contribuyente": 1000.0 + 60 * i},
                 "901": {"determinado": 500.0, "retenciones": 0.0, "recaudaciones_bancarias": 0.0, "percepciones": 0.0,
                         "favor_contribuyente": 0.0, "monto_a_ingresar": 500.0}})
    # B en CABA: tiene saldo pero se va consumiendo
    mes(B, per, {"901": {"determinado": 300.0, "retenciones": 0.0, "recaudaciones_bancarias": 50.0, "percepciones": 0.0,
                         "favor_contribuyente": 3000.0 - 150 * i}})
r = si.ranking([{"cuit": A, "razon_social": "A SA"}, {"cuit": B, "razon_social": "B SA"}])
chk([(f["nombre"], f["jurisdiccion"]) for f in r] == [("A SA", "Buenos Aires"), ("B SA", "CABA")], f"ranking por saldo ({[(f['nombre'], f['saldo']) for f in r]})")
a, b = r
chk(a["saldo"] == 1780 and a["desde"] == "2025-11" and a["variacion"] == 720 and a["estructural"] and a["causa_clave"] == "sircreb"
    and "SIRCREB" in a["sugerencia"], "A: estructural por SIRCREB, creció en 12 meses, qué pedir")
chk(not b["estructural"] and b["variacion"] < 0 and "consumiendo" in b["sugerencia"], "B: saldo que se va consumiendo")
chk(all(f["jurisdiccion"] != "CABA" or f["nombre"] != "A SA" for f in r), "sin saldo a favor no entra al ranking")
# 15/12/2026 (Gaby, caso Gamparts): saldo del organismo contra el de la DDJJ
from robots_web import saldo_iibb_org as _so
_c = "30711111118"; _b = os.path.join(datos.DATOS, _c)
for _d in ("sifere", "arba_dfe/2026-12-14", "agip/2026-12-14"):
    os.makedirs(os.path.join(_b, _d), exist_ok=True)
json.dump({"jurisdicciones": {"902": {"liquidacion": {"favor_contribuyente": 500000}}, "901": {"liquidacion": {"favor_contribuyente": 120000}},
           "904": {"liquidacion": {"favor_contribuyente": 30000}}}}, open(os.path.join(_b, "sifere", "2026-11.json"), "w"))
json.dump({"fecha": "2026-12-14", "cuenta": {"saldo_favor_total": 80000, "juicios": True}}, open(os.path.join(_b, "arba_dfe/2026-12-14/resultado.json"), "w"))
json.dump({"fecha": "2026-12-14", "cct": {"saldo_favor": 119000, "saldo_deudor": 0}}, open(os.path.join(_b, "agip/2026-12-14/resultado.json"), "w"))
_e = {f["jur"]: f["estado"] for f in _so.comparar(_c)["filas"]}
chk(_e == {"901": "coincide", "902": "no_coincide", "904": "sin_portal"}, f"organismo vs DDJJ: coincide / no coincide / sin portal ({_e})")
_a = _so.avisos(_c)
chk(len(_a) == 1 and "juicio" in _a[0]["texto"] and "no coincide" in _a[0]["texto"], "aviso al encargado: no coincide, con juicios")
chk(_so.difiere(7668510.62, 7607700.98) and not _so.difiere(1558214.04, 1558214.00),
    "Gun Part: CABA DDJJ 7.668.510,62 vs AGIP 7.607.700,98 no coincide; Buenos Aires 1.558.214,04 vs ARBA 1.558.214,00 sí")
print("fin", "OK" if ok else "CON FALLAS")
sys.exit(0 if ok else 1)
