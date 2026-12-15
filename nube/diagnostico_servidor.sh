#!/bin/bash
# Diagnóstico del servidor (14/12/2026, cortes de acceso a la web): memoria, reinicios, falta de memoria (OOM),
# arranques y paradas de Caddy y de la web, e instalaciones por día. Lo instala actualizar_desde_github.sh y corre
# cada 30 minutos como root; deja el resultado en publico/diagnostico.txt (se ve en Más -> Sistema, solo admin).
set -u
PUB=/var/lib/robots/publico
LOG=/var/log/monitoreo-actualizacion.log
OUT="$PUB/diagnostico.txt"
{
  echo "Diagnóstico del servidor · $(date '+%d/%m/%Y %H:%M')"
  echo
  echo "== Procesadores y memoria"
  echo "procesadores: $(nproc)"
  free -h
  echo
  echo "== Carga y tiempo encendido"
  uptime
  echo
  echo "== Últimos reinicios del servidor"
  last -x reboot 2>/dev/null | head -5
  echo
  echo "== Falta de memoria (Linux mató procesos) en los últimos 3 días"
  journalctl -k --since "3 days ago" --no-pager 2>/dev/null | grep -iE "out of memory|oom-kill|killed process" | tail -15 || true
  echo "(total: $(journalctl -k --since '3 days ago' --no-pager 2>/dev/null | grep -ciE 'killed process') procesos)"
  echo
  echo "== Caddy (entrada https): arranques y paradas, 3 días"
  journalctl -u caddy --since "3 days ago" --no-pager 2>/dev/null | grep -iE "started|stopped|stopping|exited|killed|failed" | tail -15 || true
  echo
  echo "== Web (robots-web): arranques y paradas, 3 días"
  journalctl -u robots-web --since "3 days ago" --no-pager 2>/dev/null | grep -iE "started|stopped|stopping|exited|killed|failed|reload" | tail -25 || true
  echo "(arranques de la web en 3 días: $(journalctl -u robots-web --since '3 days ago' --no-pager 2>/dev/null | grep -ci 'started'))"
  echo
  echo "== Versiones instaladas por día (registro del instalador)"
  grep " instalada " "$LOG" 2>/dev/null | awk '{print $1, $2, $3}' | uniq -c | tail -7 || true
  echo
  echo "== Navegadores de los robots ahora"
  NAV=$(pgrep -c -f 'chrom' 2>/dev/null); COR=$(pgrep -c -f 'robots.correr' 2>/dev/null)
  echo "${NAV:-0} procesos de navegador · ${COR:-0} de corridas"
  echo
  echo "== Disco"
  df -h / /var/lib 2>/dev/null | sort -u
} > "$OUT.tmp" 2>&1
mv "$OUT.tmp" "$OUT"
chown robot:robotsweb "$OUT" 2>/dev/null; chmod 644 "$OUT" 2>/dev/null
