"""Puesto v0.1 (12/12/2026): estadística de facturación, estacionalidad y plan simulado. Libro IVA inventado."""
import datetime as dt
import json
import os
import sys
import tempfile

T = tempfile.mkdtemp()
os.environ["ROBOTS_WEB_DATOS"] = os.path.join(T, "web")
os.environ["ROBOTS_DATOS"] = os.path.join(T, "datos")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from robots_web import datos, puesto as pu  # noqa: E402

datos.DATOS = os.path.join(T, "datos")
pu.BASE = os.path.join(T, "web", "puesto")
ok = True


def chk(c, m):
    global ok
    print(("✔ " if c else "✘ ") + m)
    ok = ok and bool(c)


C = "30999999993"


def libro(per, comps):
    os.makedirs(os.path.join(datos.DATOS, C, "libro_iva"), exist_ok=True)
    json.dump({"comprobantes_ventas": comps}, open(os.path.join(datos.DATOS, C, "libro_iva", f"{per}.json"), "w"))


# 2025-11 (base del plan) y 2026-01..2026-11: cada mes, una A a un identificado el lunes 3 / martes, un LP, y CF
# concentrado a fin de mes (como factura hoy el facturista)
for a, m in [(2025, 11)] + [(2026, x) for x in range(1, 12)]:
    per = f"{a}-{m:02d}"
    comps = [{"fecha": f"{a}-{m:02d}-05", "tipo": 1, "cuit": "30111111118", "total": 1000.0},
             {"fecha": f"{a}-{m:02d}-06", "tipo": 60, "cuit": "20222222223", "total": 500.0}]
    ult = 30 if m != 2 else 28
    comps += [{"fecha": f"{a}-{m:02d}-{ult}", "tipo": 6, "cuit": "0", "total": 300.0} for _ in range(10)]
    comps += [{"fecha": f"{a}-{m:02d}-10", "tipo": 6, "cuit": "", "total": 200.0}]
    libro(per, comps)
pu.alta(C, "prueba")
e = pu.estadistica(C, dt.date(2026, 12, 12))
chk(e["faltan"] == ["2025-12"] and len(e["meses"]) == 11, f"12 meses cerrados: lee los 11 que hay y dice cuál falta ({e['faltan']})")
chk(e["totales"]["cf"] == 11 * 3200 and e["totales"]["identificado"] == 11000 and e["totales"]["lp"] == 5500,
    "separa consumidor final, identificados y líquidos producto")
chk(e["ult3_pct"] > 0.6 and e["cf_facturas"] == 121 and round(e["cf_promedio"], 2) == round(3200 / 11, 2),
    f"concentración a fin de mes y factura promedio a CF ({e['ult3_pct']})")
est = pu.estacionalidad(C, dt.date(2026, 12, 12))
chk(est["mes"][2] == 1.0 and est["mes"][11] is None, "coeficiente por mes (sin datos: vacío)")
chk(sum(x or 0 for x in est["dow"]) == 7.0, f"coeficientes por día de la semana suman 7 ({est['dow']})")
plan = pu.plan_mes(C, 2026, 11, dt.date(2026, 11, 15))
chk(plan["meta"] is None and "compras" in plan["motivo"], "plan: sin compras en los Libros IVA no inventa una meta")
chk(all(d["importe"] == 0 for d in plan["dias"] if d["peso"] == 0), "plan: los días sin movimiento real no llevan facturación")
chk(pu.plan_mes(C, 2028, 3)["meta"] is None, "plan: sin el mes del año anterior, avisa")
f = {"consignatario": "si", "camara_frio": "si", "mercado": "Mercado Central", "puesto": "123"}
for i, p in enumerate(pu.productos_base()):
    f[f"p{i}-usa"] = "on"
    f[f"p{i}-vida"] = str(p["vida_util_horas"])
    f[f"p{i}-merma"] = str(p["merma"] * 100)
    f[f"p{i}-baja"] = str(p["baja_hora"] * 100)
    f[f"p{i}-tol"] = str(p["tolerancia"] * 100)
f["p0-vida"] = "120"
pu.guardar_ficha(C, f)
ps = pu.productos(C)
chk(len(ps) == 41 and ps[0]["vida_util_horas"] == 120 and ps[0]["cambiado"] == ["vida_util_horas"] and not ps[1]["cambiado"],
    "ficha: 41 productos de la planilla; lo cambiado para el puestero queda marcado")
# DTV (SENASA): kilos por producto y consignación (datos inventados)
dd = os.path.join(pu.datos.DATOS, C, "dtv"); os.makedirs(dd, exist_ok=True)
def _dtv(n, est, prop, kg, f="2026-12-10"):
    with open(os.path.join(dd, f"{n}.json"), "w", encoding="utf-8") as fh:
        json.dump({"numero": n, "estado": est, "carga": f, "propietario": prop, "kilos": kg, "procedencia": {"id": "X"},
                   "carga_detalle": [{"producto": "Papa (Solanum tuberosum)", "unidad": "Kg.", "envio": {"total": kg}, "arribo": {}}]}, fh)
_dtv("0099000001-1", "Emitido", "PRODUCTORA INVENTADA S A", 1000)
_dtv("0099000002-2", "Anulado", "PRODUCTORA INVENTADA S A", 500)
_dtv("0099000003-3", "Vencido", "PUESTERO DE PRUEBA SRL", 200)
_dtv("0099000004-4", "Emitido", "OTRA SA", 300, "2026-10-01")
r = pu.dtv_resumen(C, "Puestero de Prueba S.R.L.", hoy=dt.date(2026, 12, 12))
chk(r["dtv"] == 2 and r["productos"] == {"Papa (Kg.)": 1200}, f"DTV: anulados y viejos no cuentan ({r['productos']})")
chk(list(r["consignacion"]) == ["PRODUCTORA INVENTADA S A"] and r["consignacion"]["PRODUCTORA INVENTADA S A"]["kilos"] == 1000,
    "DTV: consignación = propietario distinto del puestero")
# Avisos de proveedores: dos formatos distintos, sin programar ninguno (datos inventados)
from robots_web import puesto_avisos as pa  # noqa: E402
agrupado = [["Distribuidora Inventada srl", None, None, None, None, None, None, None, "10/12/2026"],
            [None, None, None, None, None, "Reporte de Pedidos (NP) emitidos", None, None, None],
            [None] * 7 + ["Cantidad", "Precio"],
            ["PEREZ JUAN CARLOS**", None, None, None, None, "1234", None, None, None],
            ["NP", None, 100.0, None, None, "29/11/2026", None, None, None],
            [1, None, 10.0, "BANANA BOLIVIA . . .", None, "29/11/2026", None, 42, 20000],
            [2, None, 20.0, "PALTA MARCA X . . .", None, "29/11/2026", None, 16, 60000],
            [2, None, 20.0, "PALTA MARCA X . . .", None, "29/11/2026", None, 16, 60000],
            ["GOMEZ ANA**", None, None, None, None, "99", None, None, None],
            ["NP", None, 101.0, None, None, "30/11/2026", None, None, None],
            [3, None, 30.0, "KIWI MARCA Y . . .", None, "30/11/2026", None, 30, 53000]]
r = pa.renglones(agrupado)
r["renglones"] = pa.duplicados(r["renglones"])
chk(r["proveedor"] == "Distribuidora Inventada srl" and r["puesteros"] == ["GOMEZ ANA", "PEREZ JUAN CARLOS"]
    and len(r["renglones"]) == 4, f"avisos agrupados por cliente con NP ({r['puesteros']}, {len(r['renglones'])})")
chk(r["renglones"][0]["comprobante"] == "NP 100" and r["renglones"][0]["producto"] == "BANANA BOLIVIA"
    and r["renglones"][0]["bultos"] == 42 and r["renglones"][0]["precio"] == 20000 and r["renglones"][0]["origen"] == "BOLIVIA",
    "avisos: NP, producto limpio, bultos, precio y origen")
chk("repetido" in r["renglones"][2]["aviso"], "avisos: renglón repetido marcado")
titulos = [["Importadora de Prueba"], [], ["Cliente:  LOPEZ MARIA"], [], [],
           ["Fec.Env.", "Descripcion", "Cantidad", "Precio", "Nu.Guia"],
           [dt.datetime(2026, 11, 29), "BANANA ECUADOR TROPICAL 19 KG CAJA", 216, 34293.879495, "0017-00000001"],
           [dt.datetime(2026, 11, 30), "PIÑA ECUADOR CAJA", 12, 39056.9, "0017-00000002"],
           [None, "Total", 228, None, None]]
r = pa.renglones(titulos)
chk(r["proveedor"] == "Importadora de Prueba" and r["puesteros"] == ["LOPEZ MARIA"] and len(r["renglones"]) == 2
    and r["renglones"][0]["kg_bulto"] == 19 and r["renglones"][0]["comprobante"] == "0017-00000001", "avisos con fila de títulos")
txt = "PEREZ JUAN CARLOS\tFRUTAS\nFECHA\tCANTIDAD\tMERCADERIA\tPRECIO\n22/11/2026\t42\tBANANA MARCA Z\t33.000,00\n23/11/2026\t\tBANCO\t\n"
r = pa.renglones(pa.filas_de_texto(txt), ["PEREZ JUAN CARLOS"])
chk(r["puesteros"] == ["PEREZ JUAN CARLOS"] and len(r["renglones"]) == 1 and r["renglones"][0]["precio"] == 33000,
    "avisos: planilla propia (foto o texto) con el nombre del puestero arriba")
pa_base = pu.productos_base()
chk(pa.producto_base("PIÑA ECUADOR", pa_base)["producto"] == "Ananá" and pa.producto_base("CEREZA X", pa_base) is None,
    "avisos: producto de la tabla de depreciación")
chk(pa.precio_estimado(21000, {"baja_hora": 0.01}, 10) == 18900 and pa.precio_estimado(21000, {"baja_hora": 0.02}, 80) == 0,
    "avisos: el precio sugerido baja con las horas y no queda negativo")
_d0 = pu.puestero(C); _d0["comision"] = 0.05; pu._guardar(pu._ruta(C), _d0)
pa.guardar(C, "Proveedor X", [{"fecha": "2026-12-01", "producto": "CEREZA X", "bultos": 10.0, "precio": 20004.76, "importe": 0,
                               "comprobante": "1", "aviso": "", "kg_bulto": None, "origen": "", "puestero": ""}], "x", "prueba")
_b = pa.borrador_lp(C, "Proveedor X", horas=0)
chk(_b["iva_venta"] == round(_b["bruto"] * 0.105, 2) and abs(_b["neto"] - 210_000) < 1,
    f"LP: IVA 10,5 % de la venta y de la comisión; neto = (bruto − comisión) × 1,105 ({_b['neto']})")
chk(pa.asignar("PEREZ JUAN CARLOS", {"20000000001": "Perez Juan Carlos", "20000000002": "Gomez Ana"}) == "20000000001",
    "avisos: asigna el puestero por el nombre")
# Facturación nocturna a consumidor final (importes al azar parecidos a los reales)
from robots_web import puesto_nocturna as pn  # noqa: E402
hist = [1200.0, 2500.0, 3100.0, 4800.0, 900.0, 15000.0]
g = pn.generar(C, dt.date(2026, 12, 12), historicos=hist, meta=50_000, ya=8_000)
chk(g["falta"] == 42_000 and g["total"] <= 42_000 and g["total"] >= 42_000 - 900 and len(g["importes"]) >= 3,
    f"nocturna: completa lo que falta de la meta sin pasarse ({g['total']}, {len(g['importes'])} facturas)")
chk(all(v % 100 == 0 and v <= 15000 * 1.1 + 100 for v in g["importes"]), "nocturna: importes redondeados y parecidos a los reales")
g2 = pn.generar(C, dt.date(2026, 12, 12), historicos=hist, meta=50_000, ya=8_000)
g3 = pn.generar(C, dt.date(2026, 12, 13), historicos=hist, meta=50_000, ya=8_000)
chk(g2["importes"] == g["importes"] and g3["importes"] != g["importes"], "nocturna: el mismo día da lo mismo; otro día, otro azar")
chk(all(v <= 3000 for v in pn.generar(C, dt.date(2026, 12, 12), historicos=hist, meta=50_000, ya=0, tope=3000)["importes"]),
    "nocturna: respeta el tope por factura")
chk(not pn.generar(C, dt.date(2026, 12, 12), historicos=hist, meta=5_000, ya=6_000)["importes"], "nocturna: meta cubierta, no factura")
chk(not pn.ciclo(dt.datetime(2026, 12, 12, 21, 0)), "nocturna: antes de las 22 h no hace nada")
from robots_web import facturador as _fz  # noqa: E402
_c = _fz.config(C); _c.update({"pv": 3, "activo": True, "condicion": "RI", "razon_social": "PUESTERO DE PRUEBA"}); _fz.guardar_config(_c)
_d = pu.puestero(C); _d["nocturna"] = "borrador"; pu._guardar(pu._ruta(C), _d)
_orig = pn.generar
pn.generar = lambda cuit, f, **k: _orig(cuit, f, historicos=hist, meta=20_000, ya=0)
reg = pn.ciclo(dt.datetime(2026, 12, 12, 22, 30))
pn.generar = _orig
_h = pn.historial(C)
_lo = _fz.lote(_h[0]["lote"]) if _h and _h[0].get("lote") else None
chk(_lo and _lo["nocturna"] and _lo["estado"] == "borrador" and abs(sum(i["importe"] for i in _lo["items"]) - _h[0]["total"]) < 0.01
    and all(i["cond_iva"] == "Consumidor Final" for i in _lo["items"]), f"nocturna: arma el lote para confirmar ({reg})")
chk(not pn.ciclo(dt.datetime(2026, 12, 12, 23, 0)), "nocturna: una sola vez por día")
# Comisión desde los Libros IVA: LP entero en compras, comisión en ventas (datos inventados)
_dl = os.path.join(pu.datos.DATOS, "20000000019", "libro_iva"); os.makedirs(_dl, exist_ok=True)
def _lp(n, venta, com, pv=7):
    return ({"fecha": "2026-11-10", "tipo": 60, "punto_venta": pv, "numero": n, "cuit": "30000000007", "nombre": "PROV X",
             "neto": com, "iva": round(com * .105, 2), "total": round(com * 1.105, 2), "no_gravado": 0, "exento": 0},
            {"fecha": "2026-11-10", "tipo": 60, "punto_venta": pv, "numero": n, "cuit": "30000000007", "nombre": "PROV X",
             "neto": venta, "iva": round(venta * .105, 2), "total": round(venta * 1.105, 2), "b_c": False})
_v, _c = zip(_lp(1, 100000, 8000), _lp(2, 50000, 4000), _lp(3, 20000, 2000))
with open(os.path.join(_dl, "2026-11.json"), "w") as fh:
    json.dump({"comprobantes_ventas": list(_v) + [{**_lp(4, 1, 1)[0]}], "comprobantes_compras": list(_c)}, fh)
_r = pu.comision_libro_iva("20000000019", dt.date(2026, 12, 12))
chk(_r["pct"] == 0.08 and len(_r["raros"]) == 1 and _r["raros"][0]["lp"] == "00007-00000003" and len(_r["sueltos"]) == 1,
    f"comisión desde el Libro IVA: 8 %, un LP con otra comisión y uno en un solo libro ({_r['pct']})")
# Controles mensuales: mercadería vs LP y base de IIBB del consignatario (datos inventados)
_dv = list(_v) + [{"fecha": "2026-11-11", "tipo": 6, "punto_venta": 1, "numero": 9, "cuit": "", "nombre": "", "neto": 0,
                   "iva": 0, "total": 165_750.0, "no_gravado": 0, "exento": 0}]
with open(os.path.join(_dl, "2026-11.json"), "w") as fh:
    json.dump({"comprobantes_ventas": _dv, "comprobantes_compras": list(_c)}, fh)
_da = os.path.join(pu.datos.DATOS, "20000000019", "arba"); os.makedirs(_da, exist_ok=True)
with open(os.path.join(_da, "2026-11.json"), "w") as fh:
    json.dump({"actividades": [{"codigo": "462120", "base_imponible": 164_000, "alicuota": 1.5}]}, fh)
_ct = next(x for x in pu.controles("20000000019", dt.date(2026, 12, 12)) if x["periodo"] == "2026-11")
chk(_ct["lp_compras"] == 170_000 and round(_ct["ventas_mercaderia"]) == 150_000
    and any("más de lo que se vendió" in a for a in _ct["alertas"]), f"control: liquidó más de lo que vendió ({_ct})")
_dv2 = [dict(x, fecha="2026-10-10") for x in _v] + [{"fecha": "2026-10-11", "tipo": 6, "punto_venta": 1, "numero": 10, "cuit": "",
         "nombre": "", "neto": 0, "iva": 0, "total": 221_000.0, "no_gravado": 0, "exento": 0}]
with open(os.path.join(_dl, "2026-10.json"), "w") as fh:
    json.dump({"comprobantes_ventas": _dv2, "comprobantes_compras": list(_c)}, fh)
with open(os.path.join(_da, "2026-10.json"), "w") as fh:
    json.dump({"actividades": [{"codigo": "462120", "base_imponible": 214_000, "alicuota": 1.5}]}, fh)
_ct2 = next(x for x in pu.controles("20000000019", dt.date(2026, 12, 12)) if x["periodo"] == "2026-10")
chk(_ct2["periodo"] == "2026-10" and round(_ct2["base_estimada"]) == 44_000 and not any("vendió" in a for a in _ct2["alertas"])
    and any("venta total" in a for a in _ct2["alertas"]), f"control: IIBB declarado sobre la venta total ({_ct2['base_estimada']})")
# Acreditaciones: piso de lo vendido, ajuste hacia adelante (datos inventados)
_ac = pa.leer_acreditaciones(pa.filas_de_texto("10/12/2026  Mercado Pago  350.000\n11/12/2026  Banco X cuenta 1  120.500,50\nTotal  470.500,50"))
chk(len(_ac) == 2 and _ac[0]["importe"] == 350000 and _ac[1]["importe"] == 120500.5 and _ac[0]["cuenta"] == "Mercado Pago",
    f"acreditaciones: lee fecha, importe y cuenta, saltea totales ({_ac})")
_C3 = "20000000027"
chk(pu.agregar_acreditaciones(_C3, _ac, "prueba") == 2 and pu.agregar_acreditaciones(_C3, _ac, "prueba") == 0, "acreditaciones: no se duplican")
_pesos = [1.0] * 7
_aj = pu.ajuste_acreditaciones(_C3, dt.date(2026, 12, 12), _pesos)
chk(_aj["acreditado"] == 470500.5 and _aj["facturado"] == 0 and _aj["ajuste"] == round(470500.5 / 20, 2),
    f"acreditaciones: la diferencia se reparte en los días que quedan del mes ({_aj['ajuste']})")
chk(pu.ajuste_acreditaciones(_C3, dt.date(2026, 12, 11), _pesos)["acreditado"] == 350000,
    "acreditaciones: solo cuenta las de días anteriores")
chk(pu.ajuste_acreditaciones(_C3, dt.date(2027, 1, 5), _pesos)["ajuste"] == 0, "acreditaciones: mes sin acreditaciones, sin ajuste")
# Apertura por tipo de cliente (RI, LP, monotributistas, CF) y ranking (datos inventados)
_C4 = "20000000035"; _d4 = os.path.join(pu.datos.DATOS, _C4, "libro_iva"); os.makedirs(_d4, exist_ok=True)
_vv = [{"fecha": "2026-11-02", "tipo": 1, "cuit": "30000000007", "total": 1210.0},
       {"fecha": "2026-11-02", "tipo": 6, "cuit": "20111111112", "total": 500.0},
       {"fecha": "2026-11-03", "tipo": 6, "cuit": "", "total": 300.0},
       {"fecha": "2026-11-03", "tipo": 6, "cuit": "12345678", "total": 200.0},
       {"fecha": "2026-11-03", "tipo": 8, "cuit": "", "total": 100.0},
       {"fecha": "2026-11-03", "tipo": 60, "cuit": "30000000007", "total": 890.0}]
with open(os.path.join(_d4, "2026-11.json"), "w") as fh:
    json.dump({"comprobantes_ventas": _vv, "comprobantes_compras": []}, fh)
_ap = pu.apertura(_C4, dt.date(2026, 12, 13))
_t = _ap["meses"]["2026-11"]["tipos"]
chk(_t["ri"]["n"] == 1 and _t["mono"]["n"] == 1 and _t["cf"]["n"] == 2 and _t["cf"]["importe"] == 400 and _t["lp"]["importe"] == 890
    and _ap["meses"]["2026-11"]["total"] == 3000 and _t["ri"]["pct"] == round(1210 / 3000, 4) and _t["cf"]["diario"] == 200,
    f"apertura: RI, LP, monotributistas y CF con cantidad, importe, % y promedio diario ({_t})")
_rk = pu.ranking(C, 3650, dt.date(2026, 12, 13))
chk(_rk["dtv"] and _rk["dtv"][0][0] == "Papa" and isinstance(_rk["ventas"], list), f"ranking: qué compra por DTV ({_rk['dtv'][:1]})")
# Previsión: lo que entra se vende; CF = venta − identificados; estacionalidad del mismo mes × tendencia (datos inventados)
_C5 = "20000000043"; _d5 = os.path.join(pu.datos.DATOS, _C5, "libro_iva"); os.makedirs(_d5, exist_ok=True)
def _mes5(per, lp, propia, ident):
    with open(os.path.join(_d5, f"{per}.json"), "w") as fh:
        json.dump({"comprobantes_ventas": [{"fecha": per + "-10", "tipo": 1, "cuit": "30000000007", "total": ident}],
                   "comprobantes_compras": [{"fecha": per + "-05", "tipo": 60, "neto": lp / 1.105, "iva": lp - lp / 1.105, "total": lp},
                                            {"fecha": per + "-06", "tipo": 1, "neto": propia / 1.105, "iva": propia - propia / 1.105, "total": propia},
                                            {"fecha": per + "-07", "tipo": 1, "neto": 100.0, "iva": 21.0, "total": 121.0}]}, fh)
_mes5("2025-12", 1_000_000, 200_000, 300_000)
for _p, _f in (("2025-09", 1), ("2025-10", 1), ("2025-11", 1), ("2026-09", 1.1), ("2026-10", 1.1), ("2026-11", 1.1)):
    _mes5(_p, 500_000 * _f, 100_000 * _f, 300_000 * _f)
_pl = pu.plan_mes(_C5, 2026, 12, dt.date(2026, 12, 13))
_dd = _pl["detalle"]
_ventaesp = (1_200_000 * 1.1 * (1_000_000 / 1_200_000) + 1_200_000 * 1.1 * (200_000 / 1_200_000) * 1.2) * 0.95
chk(abs(_dd["tendencia"] - 1.1) < 1e-6 and abs(_dd["compras"] - 1_320_000) < 1 and abs(_dd["venta"] - _ventaesp) < 1,
    f"previsión: diciembre anterior × tendencia, menos merma y con margen en lo propio ({_dd['compras']}, {_dd['venta']})")
chk(abs(_dd["identificados"] - 1_320_000 * 0.5) < 1 and abs(_pl["meta"] - (_ventaesp - 660_000)) < 1,
    "previsión: consumidor final = venta − identificados (en la proporción de los últimos meses)")
_fut = [d for d in _pl["dias"] if not d["pasado"]]
chk(abs(sum(d["importe"] for d in _fut) - _pl["meta"]) < 1 and max(_fut, key=lambda d: d["importe"])["dia"] == "sábado"
    and min(_fut, key=lambda d: d["importe"])["dia"] in ("lunes", "martes"), "previsión: lo que falta, en los días que quedan, más fuerte el fin de semana")
_av = pa.guardar(_C5, "Prov", [{"fecha": "2026-12-05", "producto": "PAPA NEGRA", "bultos": 10.0, "precio": 1.0, "importe": 10.0,
                               "comprobante": "1", "aviso": "", "kg_bulto": None, "origen": "", "puestero": ""},
                              {"fecha": "2026-12-06", "producto": "BANANA ECUADOR", "bultos": 30.0, "precio": 1.0, "importe": 30.0,
                               "comprobante": "2", "aviso": "", "kg_bulto": None, "origen": "", "puestero": ""}], "x", "prueba")
_pc = pu.productos_comprados(_C5, dt.date(2026, 12, 13))
_cs = pn.conceptos_de(_C5, dt.date(2026, 12, 13), 40)
chk(_pc == {"Banana": 0.75, "Papa": 0.25} and set(_cs) <= {"Banana", "Papa"} and _cs.count("Banana") > _cs.count("Papa"),
    f"nocturna: factura solo lo que se compró, en proporción ({_pc})")
# Controles de cómo se factura (caso real reproducido con datos inventados)
_C6 = "20000000051"; _d6 = os.path.join(pu.datos.DATOS, _C6, "libro_iva"); os.makedirs(_d6, exist_ok=True)
_vs = [{"fecha": "2026-11-29", "tipo": 6, "punto_venta": 7, "numero": 100 + i, "cuit": "", "neto": 1000.0, "iva": 105.0, "total": 1105.0}
       for i in range(50)]
_vs += [{"fecha": "2026-11-0%d" % (i % 9 + 1), "tipo": 1, "punto_venta": 7, "numero": 10 + i, "cuit": "30000000007",
         "neto": 1000.0, "iva": 210.0 if i == 0 else 105.0, "total": 1210.0 if i == 0 else 1105.0} for i in range(5)]
_vs += [{"fecha": "2026-11-10", "tipo": 60, "punto_venta": 6, "numero": 1, "cuit": "30000000007", "neto": 60.0, "iva": 6.3, "total": 66.3}]
_cs6 = [{"fecha": "2026-11-10", "tipo": 60, "punto_venta": 6, "numero": 1, "neto": 1000.0, "iva": 105.0, "total": 1105.0}]
with open(os.path.join(_d6, "2026-11.json"), "w") as fh:
    json.dump({"comprobantes_ventas": _vs, "comprobantes_compras": _cs6}, fh)
_vo = [{"fecha": "2026-10-0%d" % (i % 9 + 1), "tipo": 1, "punto_venta": 7, "numero": 1 + i, "cuit": "30000000007",
        "neto": 1000.0, "iva": 105.0, "total": 1105.0} for i in range(3)]
_vo += [{"fecha": "2026-10-10", "tipo": 60, "punto_venta": 6, "numero": 9, "cuit": "30000000007", "neto": 50.0, "iva": 5.25, "total": 55.25}]
with open(os.path.join(_d6, "2026-10.json"), "w") as fh:
    json.dump({"comprobantes_ventas": _vo, "comprobantes_compras": [dict(_cs6[0], numero=9, fecha="2026-10-10")]}, fh)
os.makedirs(os.path.join(pu.datos.DATOS, _C6, "2026-11"), exist_ok=True)
with open(os.path.join(pu.datos.DATOS, _C6, "2026-11", "emitidos.csv"), "w", encoding="utf-8") as fh:
    fh.write("Fecha de Emisión;Tipo de Comprobante;Punto de Venta;Número Desde;Número Hasta\n")
    fh.write("29/11/2026;6;7;100;149\n")
    for i in range(5):
        fh.write(f"01/11/2026;1;7;{10 + i};{10 + i}\n")
    fh.write("29/11/2026;1;4;4234;4237\n")
_k = {x["periodo"]: x for x in pu.controles(_C6, dt.date(2026, 12, 13))}
_a11, _a10 = " | ".join(_k["2026-11"]["alertas"]), " | ".join(_k["2026-10"]["alertas"])
chk("4 comprobante(s) emitidos en ARCA que NO están en el Libro IVA" in _a11, f"control: emitido en ARCA y no en el Libro IVA ({_a11})")
chk("1 líquido(s) producto en el Libro IVA que no figuran emitidos" in _a11, "control: LP sin CAE")
chk("se facturó solo" in _a11 and "100 % del consumidor final se facturó en un solo día" in _a11, "control: pocos días y concentración")
chk("ventas al 21 %" in _a11 and "la comisión cambió: 6,00 % contra 5,00 %" in _a11, "control: 21 % y comisión que cambia")
chk("ninguna venta a consumidor final" in _a10, "control: mes sin consumidor final")
# Nocturna por unidades mayoristas: producto comprado × unidades enteras × precio por unidad (piso: una unidad)
_d7 = pu.puestero(_C5)
_d7["productos"] = {"Banana": {"usa": True, "precio_unidad": 30000.0}, "Papa": {"usa": True, "precio_unidad": 12000.0}}
_d7["cf_min"], _d7["cf_max"] = 20000.0, 150000.0
pu._guardar(pu._ruta(_C5), _d7)
_g = pn.generar(_C5, dt.date(2026, 12, 13), meta=1_000_000, ya=0)
_okmult = all(any(abs(v / pr - round(v / pr)) < 1e-9 and round(v / pr) >= 1 for pr in (30000, 12000)) for v in _g["importes"])
chk(_g.get("por_unidad") and _okmult and all(20000 <= v <= 150000 for v in _g["importes"]) and _g["total"] <= 1_000_000
    and _g["total"] > 1_000_000 - 30000 and all(c.split(" × ")[0] in ("Banana", "Papa") for c in _g["conceptos"]),
    f"nocturna por unidades: cajones/bolsas enteros, dentro del rango ({_g['conceptos'][:3]}, {_g['total']})")
chk(any("cajones" in c or "cajón" in c for c in _g["conceptos"]) and any("bolsa" in c for c in _g["conceptos"]),
    "nocturna por unidades: dice la unidad mayorista (cajón, bolsa)")
# 13/12/2026 (Gaby): punto de venta de otra actividad (fletes al 21 %): fuera de los controles del puesto
_C9 = "20333333334"
pu.alta(_C9, "prueba")
pu.guardar_ficha(_C9, {"consignatario": "si", "pv_otras": "9, 12"})
_d9 = {"comprobantes_ventas": [{"tipo": 1, "punto_venta": 4, "numero": 1, "total": 110.5, "neto": 100, "iva": 10.5},
                               {"tipo": 1, "punto_venta": 9, "numero": 1, "total": 121, "neto": 100, "iva": 21}]}
chk([c["punto_venta"] for c in pu.ventas_puesto(_C9, _d9)] == [4] and pu.pv_otras(_C9) == {9, 12},
    "puntos de venta de otras actividades: sus ventas no cuentan para el puesto")
try:
    pu.guardar_ficha(_C9, {"pv_otras": "nueve"})
    chk(False, "punto de venta inválido")
except pu.ErrorPuesto:
    chk(True, "punto de venta inválido")
_hoy9 = dt.date.today(); _p9 = pu._per(_hoy9.year, _hoy9.month, -1)
os.makedirs(os.path.join(datos.DATOS, _C9, "libro_iva"), exist_ok=True)
json.dump(_d9, open(os.path.join(datos.DATOS, _C9, "libro_iva", f"{_p9}.json"), "w"))
os.makedirs(os.path.join(datos.DATOS, _C9, "sistema_registral"), exist_ok=True)
json.dump({"actividades": [{"codigo": "463140"}, {"codigo": "461019"}]}, open(os.path.join(datos.DATOS, _C9, "sistema_registral", "2026-12-01.json"), "w"))
_i9 = pu.inscripcion_otras_actividades(_C9)
chk(_i9 and _i9[0]["nivel"] == "alerta" and "solo tiene inscriptas actividades de frutas y verduras" in _i9[0]["texto"],
    f"factura al 21 % y solo tiene frutas y verduras inscriptas: alerta ({_i9})")
json.dump({"actividades": [{"codigo": "463140"}, {"codigo": "477110", "descripcion": "VENTA AL POR MENOR DE ROPA"}]},
          open(os.path.join(datos.DATOS, _C9, "sistema_registral", "2026-12-02.json"), "w"))
_i9 = pu.inscripcion_otras_actividades(_C9)
chk(_i9 and _i9[0]["nivel"] == "info" and "477110" in _i9[0]["texto"],
    f"con otra actividad inscripta (tienda de ropa): solo mención, no alerta ({_i9})")
chk(pu.es_frutas_verduras("12490") and pu.es_frutas_verduras("472160") and not pu.es_frutas_verduras("492280"),
    "códigos de frutas y verduras contra el resto")
pu.baja(_C9)
# 15/12/2026 Normalización (solo mide)
from robots_web import puesto_normalizacion as pn
_CN, _OTRO, _CLI = "20000000108", "20000000116", "30711111118"
pu.alta(_CN, "prueba", "PUESTERO NORMA"); pu.alta(_OTRO, "prueba", "OTRO PUESTERO")
_hn = dt.date(2026, 12, 15)
os.makedirs(os.path.join(datos.DATOS, _CN, "libro_iva"), exist_ok=True)
json.dump({"comprobantes_ventas": [
    {"tipo": 6, "punto_venta": 1, "numero": 1, "total": 1000, "neto": 905, "iva": 95, "cuit": "0", "fecha": "10/11/2026"},
    {"tipo": 1, "punto_venta": 1, "numero": 2, "total": 500, "neto": 452, "iva": 48, "cuit": _OTRO, "fecha": "11/11/2026"},
    {"tipo": 1, "punto_venta": 1, "numero": 3, "total": 300, "neto": 271, "iva": 29, "cuit": _CLI, "fecha": "12/11/2026"},
    {"tipo": 1, "punto_venta": 1, "numero": 4, "total": 200, "neto": 181, "iva": 19, "cuit": "30999999995", "fecha": "12/11/2026"}],
    "comprobantes_compras": [{"tipo": 60, "punto_venta": 2, "numero": 7, "total": 800, "neto": 724, "iva": 76, "cuit": "20333333335",
                              "nombre": "PRODUCTOR UNO SRL", "fecha": "13/11/2026"}]},
    open(os.path.join(datos.DATOS, _CN, "libro_iva", "2026-11.json"), "w"))
os.makedirs(os.path.join(datos.DATOS, _CN, "dtv"), exist_ok=True)
for _n, _prop, _kg in (("0000000001-1", "PRODUCTOR UNO S R L", 900), ("0000000002-2", "SIN PAPELES SA", 100)):
    json.dump({"numero": _n, "carga": "2026-11-05", "estado": "Emitido", "propietario": _prop, "kilos": _kg,
               "procedencia": {"titular": _prop}}, open(os.path.join(datos.DATOS, _CN, "dtv", f"{_n}.json"), "w"))
pu.agregar_acreditaciones(_CN, [{"fecha": "2026-11-20", "cuenta": "x", "importe": 1500}], "prueba")
_rn = pn.puestero(_CN, _hn, 12, clientes={_CLI, _CN, _OTRO}, puesteros={_CN, _OTRO})
_m = _rn["meses"]["2026-11"]
chk(_m["ventas"] == {"cf": 1000, "terceros": 200, "clientes": 300, "puesteros": 500} and _m["facturado"] == 2000,
    f"normalización: ventas a CF / terceros / clientes del estudio / otros puesteros ({_m['ventas']})")
chk(_m["acred_fuera"] and round(_m["acred_dif"], 4) == 0.3333, "facturado vs acreditaciones fuera de la banda del 10 %")
chk(_m["dtv_kilos"] == 1000 and _m["dtv_pct_documentado"] == 0.9 and _m["compras"]["lp_a"] == 800,
    f"kilos de DTV con su LP: 90 % ({_m['dtv_pct_documentado']})")
chk([p["estado"] for p in _rn["productores"]] == ["documentado", "sin documentar"] and _rn["matriz"] == {_OTRO: 500.0},
    "productores por volumen (documentado / sin documentar) y matriz entre puesteros")
_x = pn.excel({**_rn, "nombres": {_OTRO: "OTRO PUESTERO"}}, _CN)
import io as _io, openpyxl as _ox
_wb = _ox.load_workbook(_io.BytesIO(_x))
chk("Ventas a otros puesteros" in _wb.sheetnames and _wb["Ventas a otros puesteros"]["A2"].value == "OTRO PUESTERO",
    "normalización: Excel con ventas a otros puesteros")
# 15/12/2026 Excel de productores y cobertura (solo mide)
from robots_web import puesto_productores as pp
json.dump({"numero": "0000000003-3", "carga": "2026-10-03", "estado": "Emitido", "propietario": "PRODUCTOR UNO SRL", "kilos": 500,
           "procedencia": {"titular": "PRODUCTOR UNO SRL", "id": "01.001.0.00001/00"}},
          open(os.path.join(datos.DATOS, _CN, "dtv", "0000000003-3.json"), "w"))
json.dump({"numero": "0000000004-4", "carga": "2026-11-09", "estado": "Anulado", "propietario": "SIN PAPELES SA", "kilos": 999,
           "procedencia": {"titular": "SIN PAPELES SA"}}, open(os.path.join(datos.DATOS, _CN, "dtv", "0000000004-4.json"), "w"))
os.makedirs(os.path.join(datos.DATOS, _OTRO, "dtv"), exist_ok=True)
json.dump({"numero": "0000000005-5", "carga": "2026-11-20", "estado": "Emitido", "propietario": "SIN PAPELES S.A.", "kilos": 300,
           "procedencia": {"titular": "SIN PAPELES S.A.", "id": "02.002.0.00002/00"}},
          open(os.path.join(datos.DATOS, _OTRO, "dtv", "0000000005-5.json"), "w"))
os.makedirs(os.path.join(datos.DATOS, _OTRO, "2026-11"), exist_ok=True)
with open(os.path.join(datos.DATOS, _OTRO, "2026-11", "emitidos.csv"), "w", encoding="utf-8") as _fh:
    _fh.write("Fecha;Tipo;Punto de Venta;Número Desde;Número Hasta;Nro. Doc. Receptor;Denominación Receptor;Imp. Total\n"
              "2026-11-25;61 - Cuenta de Venta y Líquido producto B;3;10;10;20444444446;SIN PAPELES SA;1.234,50\n")
_rp = pp.informe(_hn, 12, puesteros={_CN, _OTRO}, clientes={_CLI, _CN, _OTRO})
_pc = next(x for x in _rp["puesteros"] if x["cuit"] == _CN)
_uno, _sin = _pc["productores"]["PRODUCTOR UNO"], _pc["productores"]["SIN PAPELES"]
chk(_uno["documentado"] and _uno["desde"] == "2026-11" and _uno["cuit"] == "20333333335" and _uno["condicion"] == "Inscripto (LP A)"
    and _uno["kilos"] == 1400 and len(_uno["meses"]) == 2 and _uno["renspa"] == {"01.001.0.00001/00"},
    f"productores: documentado con LP A desde 2026-11, CUIT del LP, 2 meses ({_uno['desde']}, {_uno['condicion']})")
chk(not _sin["documentado"] and _sin["kilos"] == 100 and _sin["puesteros"] == {"PUESTERO NORMA", "OTRO PUESTERO"},
    "productor sin LP en este puestero, le manda a 2 puesteros del estudio (el anulado no cuenta)")
_t = _rp["total"]["productores"]["SIN PAPELES"]
chk(_t["documentado"] and _t["condicion"].startswith("Monotributo") and _t["cuit"] == "20444444446" and _t["kilos"] == 400,
    f"total del estudio: documentado por otro puestero con LP B de Mis Comprobantes ({_t['condicion']})")
_mo, _mn = _pc["meses"]["2026-10"], _pc["meses"]["2026-11"]
chk(_mo["kilos"] == 500 and _mo["kilos_lp"] == 0 and _mn["kilos_lp"] == 900 and _mn["cobertura"] == 0.9
    and _mn["lp_pesos"] == 800 and _mn["nuevos"] == ["PRODUCTOR UNO S R L"] and _mn["compras_puesteros"] == 0,
    f"cobertura mensual: oct sin LP, nov 90 % y productor nuevo documentado ({_mn['cobertura']})")
_wp = _ox.load_workbook(_io.BytesIO(pp.excel(_rp)))
_r = list(_wp["Ranking productores"].iter_rows(min_row=3, values_only=True))
chk(_wp.sheetnames == ["Ranking productores", "Cobertura mensual", "Ventas mensuales", "Resumen"]
    and _r[0][0] == pp.ESTUDIO and _r[0][1] == "PRODUCTOR UNO S R L" and len(_wp["Resumen"]._charts) == 2,
    f"Excel: 4 hojas, total del estudio arriba (ordenado por kilos), 2 gráficos ({_r[0][:2]})")
_pr = [x for x in _r if x[0] == "PUESTERO NORMA"]
chk(pp._pct_real(_pc["meses"]["2026-11"]) == 0.75, "% venta real: CF + terceros + clientes del estudio (1.500 de 2.000), sin otros puesteros")
chk([x[1] for x in _pr] == ["SIN PAPELES SA", "PRODUCTOR UNO S R L"] and _pr[0][11] == "no" and _pr[0][2] == "20444444446",
    "por puestero: primero el no documentado (aunque tenga menos kilos), con el CUIT que dio el LP de otro puestero")
# 16/12/2026 Bordes de la pileta (solo mide; la meta la confirma Liz)
from robots_web import puesto_pileta as pl
_CP = "20000000124"
pu.alta(_CP, "prueba", "PUESTERO PILETA")
_b = os.path.join(datos.DATOS, _CP, "biblioteca", "2026-11", "sircreb")
os.makedirs(_b, exist_ok=True)
json.dump({"fecha": "2026-12-10", "filas": [], "inclusion": {"alicuota": 1.8},
           "detalle": {"alicuota": 1.8, "agentes": [
               {"agente": "30500001735", "razon_social": "BANCO UNO S.A.", "cbu": "0070056620000009128695", "importe": 18000},
               {"agente": "30703088534", "razon_social": "MERCADOLIBRE S.R.L.", "cbu": "0000003100012345678901", "importe": 9000}]}},
          open(os.path.join(_b, "2026-12-10.json"), "w"))
_ac = pl.acreditaciones_mes(_CP, "2026-11")
chk(_ac["bancos"]["acreditado"] == 1000000 and _ac["billeteras"]["acreditado"] == 500000 and _ac["total"] == 1500000
    and _ac["cheque"] is None, f"acreditaciones: retenido / alícuota del mes, CBU bancos y CVU billeteras ({_ac['padron']})")
_csv = "Producto;Fecha;$/kg\nTomate;2026-11-02;1.000\nPapa;03/11/2026;500\nTomate;2026-12-07;1.200\n".encode()
chk(pl.cargar_precios(_csv, "precios.csv", "prueba") == 3 and pl.precio_kg("TOMATE - CONSUMO", dt.date(2026, 11, 20)) == 1000
    and pl.precio_kg("TOMATE", dt.date(2026, 12, 10)) == 1200 and pl.precio_kg("ZAPALLO", dt.date(2026, 11, 20)) is None,
    "precios de referencia: carga CSV, semana anterior más cercana, producto dentro del nombre del DTV-e")
os.makedirs(os.path.join(datos.DATOS, _CP, "dtv"), exist_ok=True)
for _n, _f, _prop, _det in (("0000000011-1", "2026-11-05", "QUINTA SIN PAPELES", [("TOMATE - CONSUMO", 1000)]),
                             ("0000000012-2", "2026-11-12", "PRODUCTOR CON LP", [("PAPA - CONSUMO", 2000), ("ZAPALLO", 100)]),
                             ("0000000013-3", "2026-12-03", "QUINTA SIN PAPELES", [("TOMATE", 500)])):
    json.dump({"numero": _n, "carga": _f, "estado": "Emitido", "propietario": _prop, "kilos": sum(k for _, k in _det),
               "carga_detalle": [{"producto": p_, "envio": {"total": k}} for p_, k in _det]},
              open(os.path.join(datos.DATOS, _CP, "dtv", f"{_n}.json"), "w"))
os.makedirs(os.path.join(datos.DATOS, _CP, "libro_iva"), exist_ok=True)
json.dump({"comprobantes_ventas": [
    {"tipo": 6, "punto_venta": 2, "numero": 1, "cuit": "", "total": 400000},
    {"tipo": 1, "punto_venta": 2, "numero": 2, "cuit": "30777777775", "total": 300000}],
    "comprobantes_compras": [{"tipo": 60, "punto_venta": 1, "numero": 9, "cuit": "20555555556", "nombre": "PRODUCTOR CON LP", "total": 800000}]},
    open(os.path.join(datos.DATOS, _CP, "libro_iva", "2026-11.json"), "w"))
for _p in ("2026-09", "2026-10"):
    json.dump({"comprobantes_ventas": [{"tipo": 1, "punto_venta": 2, "numero": 3, "cuit": "30777777775", "total": 300000}],
               "comprobantes_compras": []}, open(os.path.join(datos.DATOS, _CP, "libro_iva", f"{_p}.json"), "w"))
_hoy = dt.date(2026, 12, 11)
_pr = pl.puestero(_CP, _hoy)
_m = _pr["meses"]["2026-11"]
chk(_m["compras"]["valor_ref"] == 1000000 and _m["compras"]["valor_lp"] == 800000 and _m["compras"]["total"] == 1800000
    and _m["compras"]["kg_sin_precio"] == 100,
    f"compras valorizadas: kg × precio de referencia; con LP, el valor real del LP; sin precio no suma ({_m['compras']})")
chk(_m["venta_estimada"] == 1890000 and _m["facturado"] == 700000 and _m["diferencia_cf"] == 1190000,
    f"venta estimada (+5 %) y diferencia = la mayor entre acreditaciones y venta estimada, menos lo facturado ({_m['diferencia_cf']})")
_P = _pr["propuesta"]
chk(_P["compras_al_dia"]["valor_ref"] == 500000 and _P["compras_proyectadas"] == round(500000 * 31 / 10, 2)
    and _P["acreditaciones_ref"] == {"periodo": "2026-11", "total": 1500000} and _P["reserva"]["total"] == 300000
    and _P["meta_cf"] == round(max(_P["venta_estimada"], 1500000) - 300000, 2),
    f"propuesta del mes: proyección, acreditaciones del último mes y reserva de compradores habituales ({_P['meta_cf']})")
pl.confirmar(_CP, "2026-12", 1234567.0, "liz")
_pl = pu.plan_mes(_CP, 2026, 12, _hoy)
chk(_pl["meta"] == 1234567.0 and "meta confirmada por liz" in _pl["detalle"]["origen"], "plan del mes: usa la meta confirmada")
pl.anular(_CP, "2026-12")
chk(pu.plan_mes(_CP, 2026, 12, _hoy).get("meta") != 1234567.0, "anulada, el plan vuelve a su estimación")
_wb = pl.total(_hoy)
chk(_wb["total"]["2026-11"]["acreditado"] >= 1500000, "vista total de todos los puesteros")
pu.baja(_CP)
pu.baja(_CN); pu.baja(_OTRO)
print("fin", "OK" if ok else "CON FALLAS")
sys.exit(0 if ok else 1)
