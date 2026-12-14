#!/bin/bash
# Vigilancia de la web del Monitoreo (14/12/2026, cortes con ERR_CONNECTION_REFUSED). La instala
# actualizar_desde_github.sh en /usr/local/sbin y corre cada minuto como root (cron.d/monitoreo-vigilar).
# Prueba la web por dentro (gunicorn, 127.0.0.1:8000) y por Caddy (https con el dominio). Si falla dos minutos
# seguidos, reinicia ese servicio y lo anota con la hora, la memoria y la carga en publico/caidas.jsonl
# (se ve en Más -> Sistema), para cruzarlo con las corridas.
set -u
PUB=/var/lib/robots/publico
EST=/var/lib/robots-web/vigilar_estado
mkdir -p "$EST"
DOM=$(grep -m1 -oE '^[a-z0-9.-]+\.(sslip|nip)\.io' /etc/caddy/Caddyfile 2>/dev/null || true)

probar() {   # $1 = nombre, $2... = curl
  local nombre=$1; shift
  local cod
  cod=$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$@" 2>/dev/null)
  if [ -n "$cod" ] && [ "$cod" != "000" ] && [ "$cod" -lt 500 ]; then
    rm -f "$EST/$nombre"
    return 0
  fi
  local n
  n=$(( $(cat "$EST/$nombre" 2>/dev/null || echo 0) + 1 ))
  echo "$n" > "$EST/$nombre"
  echo "$n"
  return 1
}

anotar() {   # $1 = qué falló, $2 = qué se hizo
  python3 - "$1" "$2" "$PUB/caidas.jsonl" <<'PY'
import json, sys, datetime, os
mem = {}
try:
    for l in open("/proc/meminfo"):
        k, v = l.split(":", 1)
        mem[k] = int(v.split()[0]) // 1024
except OSError:
    pass
carga = open("/proc/loadavg").read().split()[:3] if os.path.exists("/proc/loadavg") else []
corrida = ""
try:
    corrida = json.load(open("/var/lib/robots/publico/corrida_en_curso.json")).get("robot", "")
except Exception:
    pass
r = {"fecha": datetime.datetime.now().isoformat(timespec="seconds"), "que": sys.argv[1], "accion": sys.argv[2],
     "memoria_libre_mb": mem.get("MemAvailable"), "memoria_total_mb": mem.get("MemTotal"), "carga": " ".join(carga),
     "corrida": corrida}
with open(sys.argv[3], "a") as f:
    f.write(json.dumps(r, ensure_ascii=False) + "\n")
PY
  chown robot:robotsweb "$PUB/caidas.jsonl" 2>/dev/null; chmod 644 "$PUB/caidas.jsonl" 2>/dev/null
}

if n=$(probar web http://127.0.0.1:8000/login); then :; else
  if [ "${n:-0}" -ge 2 ]; then
    systemctl restart robots-web; anotar "la web no respondía ($n minutos)" "se reinició la web"; rm -f "$EST/web"
  fi
fi
if [ -n "$DOM" ]; then
  if n=$(probar caddy --resolve "$DOM:443:127.0.0.1" "https://$DOM/login"); then :; else
    if [ "${n:-0}" -ge 2 ]; then
      if ! systemctl is-active --quiet caddy; then
        systemctl restart caddy; anotar "Caddy (la entrada https) estaba caído" "se reinició Caddy"
      else
        anotar "la entrada https no respondía ($n minutos)" "Caddy estaba andando: se recargó"
        systemctl reload caddy || systemctl restart caddy
      fi
      rm -f "$EST/caddy"
    fi
  fi
fi
