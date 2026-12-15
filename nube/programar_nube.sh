#!/bin/bash
# Tareas automáticas del usuario robot en el servidor en la nube (las instala instalar_nube.sh; se puede volver a correr).
#   (esquema del 20/11/2026)
#   lunes a viernes 20:00 corrida DIARIA liviana de TODOS: Cuentas Tributarias (deuda vencida, DDJJ sin presentar,
#                         vencimientos) + e-ventanilla de ARCA. Primero los urgentes; no arranca clientes nuevos
#                         después de las 6:00. Si ARCA pide captcha o rechaza seguido, frena esa noche.
#   sábado y domingo 6:00 corrida COMPLETA: cada cliente tiene fijo el sábado o el domingo (mitad y mitad;
#                         monotributistas semana por medio): deuda, planes, DFE, Libro IVA, F.931, SIFERE,
#                         fiscalizaciones, ARBA, AGIP e informes
#   domingo 20:00         repechaje: los que dieron error en la semana (cortes, portal caído), hasta las 5:00
#   cada 3 minutos        claves cargadas desde la web (bandeja de sobres); si hay una corrida en curso se guardan sin
#                         verificar (las prueba la corrida misma) para no tener dos navegadores compitiendo (25/11/2026)
#   corridas automáticas: hasta 6 clientes a la vez, según memoria y procesadores (2 GB: de a uno; 8 GB: 5; 16 GB: 6)
#   cada minuto           corridas pedidas desde la web
#   cada 30 minutos       avisos de cuotas impagas (4 días: al encargado; 15 días: al cliente) y envío de mails
# Todas usan el mismo candado (/tmp/robots_todo.lock): nunca corren dos robots a la vez.
# La zona horaria del servidor es la de Argentina (la pone el instalador).
# xvfb-run: pantalla virtual (AGIP no deja entrar a navegadores ocultos).
set -u
PY="$HOME/venv/bin/python"
[ -x "$PY" ] || { echo "No encuentro $PY"; exit 1; }
mkdir -p "$HOME/logs"
[ "$(date +%Z)" = "-03" ] || echo "AVISO: la zona horaria no es la de Argentina ($(date +%Z)); revisar con: timedatectl"
TAG="# robots-nube"
# 14/12/2026 (cortes de la web): si falta memoria, que Linux mate primero un navegador de los robots y no la web
# (choom sube su "puntaje" de OOM; la web y Caddy lo tienen en -500).
OOM=""; command -v choom >/dev/null 2>&1 && OOM="choom -n 500 --"
CMD="cd \$HOME/app && flock -w 172800 /tmp/robots_todo.lock $OOM xvfb-run -a $PY -m robots.correr todo --todos --trabajadores 6"
# 26/11/2026 (Gaby): cruce histórico de percepciones (5 años, una vez por cliente) en las noches libres, de a tandas
HIST="cd \$HOME/app && flock -w 600 /tmp/robots_todo.lock $OOM xvfb-run -a $PY -m robots.correr cruce_historico --todos --historico-pendientes --trabajadores 3"
# 08/12/2026 (Gaby): cruce APOC de 5 años de los responsables inscriptos, de a tandas, siempre de noche, una vez por cliente
# 09/12/2026 (Gaby): constancia de inscripción a la Biblioteca de cada cliente, una vez por mes (primero a los que les
# falla el Sistema Registral); si después el Sistema Registral no anda, se lee de la constancia guardada
CONST="cd \$HOME/app && flock -w 600 /tmp/robots_todo.lock $OOM xvfb-run -a $PY -m robots.correr sistema_registral --todos --constancia-pendientes --trabajadores 3"
# 10/12/2026 (Gaby): Convenio Multilateral de los últimos 3 años (DDJJ CM03 con retenciones, bancarias, percepciones y
# aduaneras de cada jurisdicción) a la Biblioteca, una vez por cliente, de noche y de a tandas
EXC="cd \$HOME/app && flock -w 600 /tmp/robots_todo.lock $OOM xvfb-run -a $PY -m robots.correr exclusion_iva --todos --exclusion-pendientes --trabajadores 2"
SRP="cd \$HOME/app && flock -w 600 /tmp/robots_todo.lock $OOM xvfb-run -a $PY -m robots.correr sirpei --todos --sirpei-pendientes --trabajadores 2"
CM3="cd \$HOME/app && flock -w 600 /tmp/robots_todo.lock $OOM xvfb-run -a $PY -m robots.correr sifere_3anios --todos --convenio-pendientes --trabajadores 3"
APOC="cd \$HOME/app && flock -w 600 /tmp/robots_todo.lock $OOM xvfb-run -a $PY -m robots.correr cruce_apoc --todos --apoc-pendientes --trabajadores 3"
NUEVAS=$(cat <<EOT
$TAG corrida diaria liviana de todos los clientes (lun-vie 20:00, no arranca clientes nuevos despues de las 6:00)
0 20 * * 1-5 $CMD --modo diaria --urgentes-primero --horas 10 --hasta 06:00 >> \$HOME/logs/diaria_\$(date +\%F).log 2>&1; $CONST --hasta 03:00 >> \$HOME/logs/constancias_\$(date +\%F).log 2>&1; $SRP --hasta 03:30 >> \$HOME/logs/sirpei_\$(date +\%F).log 2>&1; $EXC --hasta 03:45 >> \$HOME/logs/exclusion_iva_\$(date +\%F).log 2>&1; $CM3 --hasta 04:30 >> \$HOME/logs/convenio3_\$(date +\%F).log 2>&1; $APOC --hasta 06:00 >> \$HOME/logs/apoc_\$(date +\%F).log 2>&1; $HIST --hasta 06:15 >> \$HOME/logs/historico_\$(date +\%F).log 2>&1 $TAG
$TAG cruce histórico de percepciones (5 años por cliente): sigue a la diaria si sobra noche, y el sábado de 21:00 a 05:00
0 21 * * 6 $CONST --hasta 23:30 >> \$HOME/logs/constancias_\$(date +\%F).log 2>&1; $SRP --hasta 00:00 >> \$HOME/logs/sirpei_\$(date +\%F).log 2>&1; $EXC --hasta 00:15 >> \$HOME/logs/exclusion_iva_\$(date +\%F).log 2>&1; $CM3 --hasta 00:30 >> \$HOME/logs/convenio3_\$(date +\%F).log 2>&1; $APOC --hasta 01:00 >> \$HOME/logs/apoc_\$(date +\%F).log 2>&1; $HIST --hasta 05:00 >> \$HOME/logs/historico_\$(date +\%F).log 2>&1 $TAG
$TAG corrida completa de fin de semana (sabado y domingo 6:00; cada cliente tiene su dia)
0 6 * * 6 $CMD --modo completo --fin-de-semana --horas 14 >> \$HOME/logs/finde_\$(date +\%F).log 2>&1 $TAG
0 6 * * 0 $CMD --modo completo --fin-de-semana --horas 13 >> \$HOME/logs/finde_\$(date +\%F).log 2>&1 $TAG
$TAG repechaje de la semana (domingo 20:00)
0 20 * * 0 $CMD --modo completo --solo-fallidos --horas 9 --hasta 05:00 >> \$HOME/logs/repechaje_\$(date +\%F).log 2>&1 $TAG
$TAG claves cargadas desde la web
*/3 * * * * cd \$HOME/app && if flock -n /tmp/robots_todo.lock true; then $PY -m robots.almacen_claves procesar-bandeja; else $PY -m robots.almacen_claves procesar-bandeja --sin-verificar; fi >> \$HOME/logs/bandeja.log 2>&1 $TAG
$TAG corridas pedidas desde la web
* * * * * cd \$HOME/app && flock -n /tmp/robots_pedidos.lock $OOM xvfb-run -a $PY -m robots.pedidos >> \$HOME/logs/pedidos.log 2>&1 $TAG
$TAG pedidos que no usan el navegador: certificado y facturas por web service, mails, destrabar (08/12/2026)
* * * * * cd \$HOME/app && flock -n /tmp/robots_pedidos_rapidos.lock $PY -m robots.pedidos rapidos >> \$HOME/logs/pedidos_rapidos.log 2>&1 $TAG
$TAG pedidos colgados (mas de 2 h 30): se cortan solos para que la fila siga (15/12/2026)
*/5 * * * * cd \$HOME/app && flock -n /tmp/robots_pedidos_vigilar.lock $PY -m robots.pedidos vigilar >> \$HOME/logs/pedidos_vigilar.log 2>&1 $TAG
$TAG avisos de cuotas impagas (4 y 15 dias) y cola de mails
*/30 * * * * cd \$HOME/app && $PY -m robots.avisos evaluar >> \$HOME/logs/avisos.log 2>&1 $TAG
$TAG biblioteca mensual (Mis Comprobantes, Portal IVA, DDJJ IVA): si el disco pasa del 85%, se borra lo anterior a 12 meses
40 5 * * 0 cd \$HOME/app && $PY -m robots.limpieza >> \$HOME/logs/limpieza.log 2>&1 $TAG
$TAG limpieza de logs de mas de 60 dias
30 5 * * 0 find \$HOME/logs -name '*.log' -mtime +60 -delete $TAG
EOT
)
# 10/12/2026 (Gaby: "frená todas las corridas"): con el archivo nube/PAUSA en el repositorio no queda ninguna corrida
# ni pedido programado (solo la limpieza de logs) y se cortan los robots que estén corriendo. Se reanuda borrando PAUSA.
if [ -f "$HOME/app/nube/PAUSA" ] || [ -f /opt/monitoreo/repo/nube/PAUSA ]; then
  NUEVAS=$(echo "$NUEVAS" | grep -E "^\s*#|find .HOME/logs" || true)
  pkill -u "$(id -un)" -f "robots\.(correr|pedidos|almacen_claves|avisos)" 2>/dev/null || true
  echo "PAUSA: corridas, pedidos y claves frenados"
fi
ACTUAL=$(crontab -l 2>/dev/null || true)
[ -n "$ACTUAL" ] && echo "$ACTUAL" > "$HOME/crontab_antes_$(date +%Y%m%d_%H%M%S).txt"
{ echo "$ACTUAL" | grep -v "$TAG"; echo "$NUEVAS"; } | sed '/^$/d' | crontab - || { echo "ERROR al instalar el crontab"; exit 1; }
echo "Tareas instaladas:"; crontab -l | grep -v '^#'
