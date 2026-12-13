"""Pruebas de Sueldos (control de cargas sociales) con datos inventados."""
import datetime as dt
import json
import os
import sys
import tempfile

TMP = tempfile.mkdtemp()
os.environ["ROBOTS_RAIZ"] = TMP
os.environ["ROBOTS_DATOS"] = os.path.join(TMP, "datos")
os.environ["ROBOTS_WEB_DATOS"] = os.path.join(TMP, "web")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from robots_web import sueldos as su  # noqa: E402

su.datos.DATOS = os.environ["ROBOTS_DATOS"]
ok = True


def chk(cond, nombre):
    global ok
    ok = ok and bool(cond)
    print(("✔ " if cond else "✘ ") + nombre)


C = "30000000007"
d = os.path.join(su.datos.DATOS, C, "f931")
os.makedirs(d)


def mes(per, emp, rem, nrem=0.0, sec=0, ctrl="OK"):
    with open(os.path.join(d, f"{per}.json"), "w") as fh:
        json.dump({"Periodo": per, "Secuencia": sec, "Empleados": emp, "Remuneración total (con no remunerativos)": rem,
                   "No remunerativo": nrem, "Total aportes (retenidos al empleado)": rem * 0.17,
                   "TOTAL CARGAS SOCIALES": rem * 0.25, "Control SIPA+NoSIPA": ctrl}, fh)


mes("2026-01", 5, 5_000_000)
mes("2026-02", 5, 5_000_000)
mes("2026-03", 5, 5_100_000)
mes("2026-05", 5, 5_100_000)             # falta abril
mes("2026-06", 6, 6_000_000)
mes("2026-07", 6, 3_000_000)             # cae el promedio con la misma nómina
mes("2026-08", 6, 6_000_000, nrem=2_500_000, sec=2)
mes("2026-09", 6, 6_000_000, ctrl="DIFERENCIA 1.000,00")
mes("2026-10", 6, 6_000_000)
os.makedirs(os.path.join(su.datos.DATOS, C, "pagos_sct"))
with open(os.path.join(su.datos.DATOS, C, "pagos_sct", "2026-12-01.json"), "w") as fh:
    json.dump({"desde": "2026-01-01", "pagos": [
        {"impuesto": "351 - CONTRIBUCIONES SEG. SOCIAL", "periodo": "202609", "importe": 6_000_000 * 0.42},
        {"impuesto": "351", "periodo": "202610", "importe": 1_000_000.0},
        {"impuesto": "30 - IVA", "periodo": "202610", "importe": 9_000_000.0}]}, fh)
c = su.control(C, dt.date(2026, 12, 15))
m = {x["periodo"]: x for x in c["meses"]}
t = lambda p: " | ".join(m[p]["alertas"])  # noqa: E731
chk("hueco" in t("2026-04"), "F.931: hueco entre meses presentados")
chk("sin presentar" in t("2026-11"), "F.931: el último mes vencido sin presentar")
chk("empleados: 5 → 6" in t("2026-06"), "empleados que cambian")
chk("promedio cayó" in t("2026-07"), "sueldo promedio que cae con la misma nómina")
chk("2 rectificativas" in t("2026-08") and "no remunerativo alto" in t("2026-08"), "rectificativas y no remunerativo alto")
chk("no cierra" in t("2026-09") and "pagado" not in t("2026-09"), "F.931 que no cierra; pagado completo sin alerta")
chk("pagado 1.000.000 contra" in t("2026-10"), "pagos de seguridad social que no alcanzan (el IVA no cuenta)")
chk(C in su.clientes_con_sueldos(), "lista de clientes con F.931")
print("fin", "OK" if ok else "CON FALLAS")
sys.exit(0 if ok else 1)
