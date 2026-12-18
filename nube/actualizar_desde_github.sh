#!/bin/bash
# =====================================================================================================
#  Actualización automática desde GitHub (la corre root cada 5 minutos con un temporizador de systemd).
#
#  Flujo para cambiar el robot:  pedirle el cambio a Claude Code sobre el repositorio de GitHub -> queda en la rama
#  "main" -> este script lo detecta, CORRE LAS PRUEBAS sobre el código nuevo y:
#     - si pasan: lo instala (robots + web), reinicia la web y anota la versión;
#     - si fallan: NO lo instala, sigue la versión anterior y deja el motivo en la pantalla Sistema de la web.
#  Nunca se corta una corrida de robots a la mitad: espera el candado de las corridas.
#
#  A mano:  sudo bash /opt/monitoreo/repo/nube/actualizar_desde_github.sh --ya       (sin esperar los 5 minutos)
#           sudo bash /opt/monitoreo/repo/nube/actualizar_desde_github.sh --volver   (vuelve a la versión anterior)
# =====================================================================================================
set -uo pipefail
# 13/12/2026: el script corre desde UNA COPIA. Al instalar hace "git checkout" del repo, que reescribe este mismo archivo
# mientras bash lo está leyendo: con un cambio grande en el script, bash seguía leyendo desde el medio del archivo nuevo
# y la instalación quedaba colgada (el temporizador no vuelve a lanzar un servicio que no terminó).
if [ -z "${MONITOREO_COPIA:-}" ]; then
  COPIA=$(mktemp --suffix=.sh /tmp/monitoreo_actualizar.XXXXXX); cp "$0" "$COPIA"
  MONITOREO_COPIA=1 exec /bin/bash "$COPIA" "$@"
fi
trap 'rm -f "$0"' EXIT
REPO=/opt/monitoreo/repo
RAMA=main
PUB=/var/lib/robots/publico
LOG=/var/log/monitoreo-actualizacion.log
paso() {   # $1 = versión, $2 = qué está haciendo
  python3 -c 'import json,sys,datetime; json.dump({"version": sys.argv[1], "paso": sys.argv[2], "desde": datetime.datetime.now().isoformat(timespec="seconds")}, open(sys.argv[3], "w"), ensure_ascii=False)' \
      "$1" "$2" "$PUB/actualizacion_paso.json" 2>/dev/null
  tail -n 40 "$LOG" > "$PUB/actualizacion_log.txt" 2>/dev/null
  publicar "$PUB/actualizacion_paso.json" "$PUB/actualizacion_log.txt"
}
publicar() {   # 14/12/2026: que la web pueda leer lo que el instalador deja en publico/ (mismo dueño y permisos que version.json)
  chown robot:robotsweb "$@" 2>/dev/null; chmod 644 "$@" 2>/dev/null
}
probar() {   # $1 = archivo de prueba, $2 = tope en segundos
  paso "$CORTO" "probando $1"
  echo "$(date) probando $CORTO: $1" >> "$LOG"
  (cd "$PRUEBA" && timeout -k 30 "$2" nice -n "${NICE_PRUEBAS:-10}" sudo -u robot env PYTHONPATH="$PRUEBA" HOME=/home/robot \
       /home/robot/venv/bin/python "$1" 2>&1)
  local rc=$?
  [ "$rc" = 124 ] || [ "$rc" = 137 ] && echo "✘ $1: se cortó por tiempo (más de $(( $2 / 60 )) minutos)"
  return $rc
}
ANT=/opt/monitoreo/anterior
exec 8>/tmp/monitoreo_actualizacion.lock; flock -n 8 || exit 0
[ -d "$REPO/.git" ] || exit 0
cd "$REPO" || exit 1

# Dirección alternativa (19/11/2026): algunas redes de celular no resuelven *.sslip.io (ERR_NAME_NOT_RESOLVED).
# Se suma <ip>.nip.io, que apunta al mismo servidor; Caddy saca su candado solo. Idempotente: se hace una vez.
CF=/etc/caddy/Caddyfile
if [ -f "$CF" ] && ! grep -q 'nip\.io' "$CF"; then
  SS=$(grep -oE '^[0-9-]+\.sslip\.io' "$CF" | head -1)
  if [ -n "$SS" ]; then
    cp -a "$CF" "$CF.antes_nipio"
    sed -i "s/^$SS {/$SS, ${SS%.sslip.io}.nip.io {/" "$CF"
    if caddy validate --config "$CF" --adapter caddyfile >/dev/null 2>&1; then
      systemctl reload caddy && echo "$(date) agregada la dirección ${SS%.sslip.io}.nip.io" >> "$LOG"
    else
      cp -a "$CF.antes_nipio" "$CF"; echo "$(date) no se pudo agregar nip.io (Caddyfile restaurado)" >> "$LOG"
    fi
  fi
fi

anotar() {   # estado legible para la web (pantalla Sistema, solo administradores)
  python3 - "$@" <<'PY'
import json, sys, os, datetime as dt
pub = "/var/lib/robots/publico"; ruta = os.path.join(pub, "actualizaciones.json")
try: lista = json.load(open(ruta))
except Exception: lista = []
nuevo = {"fecha": dt.datetime.now().isoformat(timespec="seconds"), "estado": sys.argv[1],
         "commit": sys.argv[2], "mensaje": sys.argv[3], "detalle": sys.argv[4][-3000:]}
if lista and lista[0].get("estado", "").startswith("esperando") and lista[0].get("commit") == sys.argv[2]:
    lista[0] = nuevo          # la espera de esta misma versión se reemplaza (no se repite cada 5 minutos)
else:
    lista.insert(0, nuevo)
json.dump(lista[:40], open(ruta + ".tmp", "w"), ensure_ascii=False, indent=1); os.replace(ruta + ".tmp", ruta)
if sys.argv[1] == "instalada":
    json.dump({"commit": sys.argv[2], "mensaje": sys.argv[3], "fecha": lista[0]["fecha"]},
              open(os.path.join(pub, "version.json"), "w"), ensure_ascii=False)
PY
  chown robot:robotsweb "$PUB"/actualizaciones.json "$PUB"/version.json 2>/dev/null; chmod 640 "$PUB"/actualizaciones.json "$PUB"/version.json 2>/dev/null
}

instalar_robots() {   # $1 = carpeta con robots/
  # 12/12/2026 (Gaby: "¿no debería poder instalarse y seguir la corrida sin suspender?"): cada versión de los robots va
  # a su propia carpeta (/home/robot/releases/<versión>) y /home/robot/app pasa a ser un enlace a la actual. Una corrida
  # en curso sigue con la carpeta con la que arrancó (su directorio de trabajo no cambia, ni el de sus trabajadores);
  # la próxima corrida, y los pedidos del minuto siguiente, arrancan con la nueva. Así nunca se mezclan dos versiones
  # dentro de una corrida y no hace falta esperar a que termine.
  local RELS=/home/robot/releases NUEVA
  mkdir -p "$RELS"
  NUEVA="$RELS/${CORTO:-v$(date +%Y%m%d%H%M%S)}"
  rm -rf "$NUEVA.tmp"; mkdir -p "$NUEVA.tmp"
  rsync -a --exclude '__pycache__' "$1/robots/" "$NUEVA.tmp/robots/" || return 1
  rm -rf "$NUEVA"; mv "$NUEVA.tmp" "$NUEVA"; chown -R robot:robot "$NUEVA"
  if [ -d /home/robot/app ] && [ ! -L /home/robot/app ]; then      # la primera vez: la carpeta de siempre pasa a ser una versión más
    mv /home/robot/app "$RELS/inicial-$(date +%Y%m%d%H%M%S)"
  fi
  ln -sfn "$NUEVA" /home/robot/app.enlace && mv -Tf /home/robot/app.enlace /home/robot/app
  chown -h robot:robot /home/robot/app
  # limpieza: quedan la actual, las 3 anteriores y cualquiera que esté usando una corrida en marcha
  local EN_USO; EN_USO=$(for c in /proc/[0-9]*/cwd; do readlink "$c" 2>/dev/null; done | grep "^$RELS/" | cut -d/ -f1-5 | sort -u)
  ls -1dt "$RELS"/*/ 2>/dev/null | sed 's|/$||' | tail -n +5 | while read -r d; do
    echo "$EN_USO" | grep -qx "$d" || rm -rf "$d"
  done
}

instalar_desde() {   # $1 = carpeta con robots/ y robots_web/
  # 12/12/2026: ya no se espera a que termine la corrida de robots (ver instalar_robots): web y robots se instalan juntos.
  # Si hay una corrida en marcha, queda anotado que sigue con la versión anterior hasta terminar.
  if [ -e /tmp/robots_todo.lock ]; then exec 9</tmp/robots_todo.lock; else exec 9>/tmp/robots_todo.lock; fi
  EN_CURSO=no; flock -n 9 || EN_CURSO=si
  rm -rf "$ANT"; mkdir -p "$ANT"
  cp -a /home/robot/app/robots "$ANT/robots"; cp -a /opt/robots-web/robots_web "$ANT/robots_web"
  instalar_robots "$1" || { echo "$(date) ERROR: no se pudieron copiar los robots" >> "$LOG"; return 1; }
  rsync -a --delete --exclude '__pycache__' "$1/robots_web/" /opt/robots-web/robots_web/
  chown -R root:root /opt/robots-web; chmod -R go-w /opt/robots-web
  [ -f "$1/nube/programar_nube.sh" ] && install -o robot -g robot -m 755 "$1/nube/programar_nube.sh" /home/robot/programar_nube.sh \
      && sudo -u robot bash /home/robot/programar_nube.sh >/dev/null
  # 24/11/2026: si openpyxl no se pudo instalar, que quede anotado (antes fallaba en silencio y la planilla no subía)
  /opt/robots-web/venv/bin/python -c "import openpyxl" 2>/dev/null || /opt/robots-web/venv/bin/pip install -q openpyxl \
      || /opt/robots-web/venv/bin/pip install -q --no-cache-dir openpyxl \
      || echo "$(date) ERROR: no se pudo instalar openpyxl en la web" >> "$LOG"
  # 12/12/2026: carga libre del facturador (PDF) y actas (Word) en la web
  # 14/12/2026 (F.399: «No module named pypdf» en la web): se instala con python -m pip (no depende del script pip),
  # se reintenta sin caché y, si falla, el error queda en el registro (se ve en Más -> Sistema).
  for m in "pypdf:pypdf" "docx:python-docx" "python_calamine:python-calamine"; do   # calamine: Excel viejo (.xls) de los proveedores
    /opt/robots-web/venv/bin/python -c "import ${m%%:*}" 2>/dev/null && continue
    /opt/robots-web/venv/bin/python -m pip install -q "${m#*:}" >> "$LOG" 2>&1 \
      || /opt/robots-web/venv/bin/python -m pip install -q --no-cache-dir "${m#*:}" >> "$LOG" 2>&1 \
      || { /opt/robots-web/venv/bin/python -m ensurepip -q >> "$LOG" 2>&1 && /opt/robots-web/venv/bin/python -m pip install -q "${m#*:}" >> "$LOG" 2>&1; } \
      || echo "$(date) ERROR: no se pudo instalar ${m#*:} en la web" >> "$LOG"
    /opt/robots-web/venv/bin/python -c "import ${m%%:*}" 2>/dev/null || echo "$(date) ERROR: ${m#*:} sigue sin estar en la web" >> "$LOG"
  done
  rm -f /etc/cron.d/monitoreo-revisiones      # 25/11/2026: el reporte por mail de revisiones no va (Tomás)
  # 08/12/2026 (Gaby: "tengo que tocar muchas veces"): la web atiende más pedidos a la vez (3 procesos x 4 hilos):
  # con 3 procesos solos, una página pesada (Tablero, Robots) y los clics repetidos hacían cola.
  if grep -q -- "gunicorn -w 3 -b" /etc/systemd/system/robots-web.service 2>/dev/null; then
    sed -i 's|gunicorn -w 3 -b|gunicorn -w 3 -k gthread --threads 4 --timeout 120 -b|' /etc/systemd/system/robots-web.service
    systemctl daemon-reload
  fi
  # 07/12/2026 (Gaby): facturador del estudio. El ciclo (armar lotes, avisos, emisión de los vencidos) corre cada 30
  # minutos como usuario web; lo que emite lo hace el robot (bandeja). Se instala solo: nadie toca el servidor a mano.
  if [ -f /opt/robots-web/robots_web/facturador.py ]; then
    cat > /etc/cron.d/monitoreo-facturador <<'CRON'
# Facturador del estudio (lo instala actualizar_desde_github.sh)
*/30 * * * * web cd /opt/robots-web && ROBOTS_RAIZ=/var/lib/robots ROBOTS_WEB_DATOS=/var/lib/robots-web ROBOTS_BANDEJA=/var/lib/robots-bandeja /opt/robots-web/venv/bin/python -m robots_web.facturador ciclo >> /var/lib/robots-web/facturador_ciclo.log 2>&1
CRON
    chmod 644 /etc/cron.d/monitoreo-facturador
  fi
  # 18/12/2026 (Gaby): precios de referencia del Mercado Central para Puesto, todos los días 7:20 (baja 2 o 4 ZIP; liviano)
  if [ -f /opt/robots-web/robots_web/precios_mcba.py ]; then
    cat > /etc/cron.d/monitoreo-precios-mcba <<'CRON'
# Precios del Mercado Central para Puesto (lo instala actualizar_desde_github.sh)
20 7 * * * web cd /opt/robots-web && ROBOTS_RAIZ=/var/lib/robots ROBOTS_WEB_DATOS=/var/lib/robots-web ROBOTS_BANDEJA=/var/lib/robots-bandeja /opt/robots-web/venv/bin/python -m robots_web.precios_mcba >> /var/lib/robots-web/precios_mcba.log 2>&1
CRON
    chmod 644 /etc/cron.d/monitoreo-precios-mcba
  fi
  # 10/12/2026 (Gaby): copia de seguridad semanal de los datos (domingo 03:30), queda en /var/backups/monitoreo
  if [ -f "$1/nube/backup_semanal.sh" ]; then
    install -o root -g root -m 700 "$1/nube/backup_semanal.sh" /usr/local/sbin/monitoreo_backup.sh
    printf '%s\n' "# Copia semanal de los datos del Monitoreo fiscal (la instala actualizar_desde_github.sh)" \
      "30 3 * * 0 root /usr/local/sbin/monitoreo_backup.sh" > /etc/cron.d/monitoreo-backup
    chmod 644 /etc/cron.d/monitoreo-backup
    # código para que la máquina de la oficina se traiga la copia semanal (se muestra en Más -> Sistema a los admin)
    if [ ! -s /var/lib/robots-web/backup_token ]; then
      head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' > /var/lib/robots-web/backup_token
    fi
    chown root:web /var/lib/robots-web/backup_token; chmod 640 /var/lib/robots-web/backup_token
  fi
  # 13/12/2026: tope de 3 horas al servicio de actualización: si algo se cuelga, systemd lo corta y el temporizador
  # vuelve a probar a los 5 minutos (antes no tenía tope y una instalación colgada frenaba todas las siguientes).
  U=/etc/systemd/system/monitoreo-actualizar.service
  if [ -f "$U" ] && ! grep -q '^TimeoutStartSec=' "$U"; then
    sed -i 's|^Type=oneshot|Type=oneshot\nTimeoutStartSec=3h|' "$U" && systemctl daemon-reload
  fi
  # 14/12/2026 (cortes de acceso, ERR_CONNECTION_REFUSED): la web y Caddy se levantan solos si se caen (Restart=always),
  # y si falta memoria Linux mata primero un navegador de los robots y no a ellos (OOMScoreAdjust=-500). La web se
  # recarga en caliente al instalar (kill -HUP a gunicorn: los pedidos en curso terminan, los nuevos van a la versión
  # nueva) en vez de reiniciarla, así nadie queda afuera mientras Gabriel sube cambios durante el día.
  CAMBIO_UNIDAD=no
  for SV in robots-web caddy; do
    D=/etc/systemd/system/$SV.service.d; mkdir -p "$D"
    NUEVO_DI=$(printf '%s
' "[Service]" "Restart=always" "RestartSec=3" "OOMScoreAdjust=-500")
    [ "$SV" = robots-web ] && NUEVO_DI=$(printf '%s
' "$NUEVO_DI" 'ExecReload=/bin/kill -HUP $MAINPID')
    if [ "$(cat "$D/monitoreo.conf" 2>/dev/null)" != "$NUEVO_DI" ]; then
      printf '%s
' "$NUEVO_DI" > "$D/monitoreo.conf"; CAMBIO_UNIDAD=si
      echo "$(date) $SV: Restart=always, OOMScoreAdjust=-500" >> "$LOG"
    fi
  done
  [ "$CAMBIO_UNIDAD" = si ] && systemctl daemon-reload
  # vigilancia de la web cada minuto y diagnóstico del servidor cada 30 minutos (se ven en Más -> Sistema)
  for SC in vigilar_web diagnostico_servidor; do
    [ -f "$1/nube/$SC.sh" ] && install -o root -g root -m 700 "$1/nube/$SC.sh" "/usr/local/sbin/monitoreo_$SC.sh"
  done
  printf '%s\n' "# Vigilancia de la web y diagnóstico del servidor (los instala actualizar_desde_github.sh)" \
    "* * * * * root /usr/local/sbin/monitoreo_vigilar_web.sh >/dev/null 2>&1" \
    "*/30 * * * * root /usr/local/sbin/monitoreo_diagnostico_servidor.sh >/dev/null 2>&1" > /etc/cron.d/monitoreo-vigilar
  chmod 644 /etc/cron.d/monitoreo-vigilar
  /usr/local/sbin/monitoreo_diagnostico_servidor.sh >/dev/null 2>&1 || true
  if [ "$CAMBIO_UNIDAD" = si ] || ! systemctl is-active --quiet robots-web; then
    systemctl restart robots-web; systemctl is-active --quiet caddy || systemctl restart caddy
  else
    systemctl reload robots-web || systemctl restart robots-web
  fi
  [ "$EN_CURSO" = si ] && echo "$(date) instalada con una corrida en marcha: esa corrida termina con la versión anterior" >> "$LOG"
  flock -u 9 2>/dev/null || true
}

if [ "${1:-}" = "--volver" ]; then
  [ -d "$ANT/robots" ] || { echo "No hay versión anterior guardada"; exit 1; }
  instalar_desde "$ANT" && anotar "vuelta atrás" "$(git rev-parse --short HEAD)" "se volvió a la versión anterior" ""
  echo "Listo: versión anterior instalada"; exit 0
fi

git fetch -q origin "$RAMA" 2>>"$LOG" || { echo "$(date) no se pudo leer GitHub" >> "$LOG"; exit 0; }
NUEVO=$(git rev-parse "origin/$RAMA"); ACTUAL=$(cat /opt/monitoreo/instalado 2>/dev/null || echo ninguno)
[ "$NUEVO" = "$ACTUAL" ] && [ "${1:-}" != "--ya" ] && exit 0
[ "$NUEVO" = "$(cat /opt/monitoreo/rechazado 2>/dev/null)" ] && [ "${1:-}" != "--ya" ] && exit 0
MSJ=$(git log -1 --format=%s "$NUEVO"); CORTO=$(git rev-parse --short "$NUEVO")
echo "$(date) nueva versión $CORTO: $MSJ" >> "$LOG"
paso "$CORTO" "bajó la versión nueva y arma la prueba"
# 29/11/2026 (Gaby): las versiones que esperan para instalarse, para la pantalla Sistema (con la hora estimada)
{ if [ "$ACTUAL" != "ninguno" ] && git cat-file -e "$ACTUAL^{commit}" 2>/dev/null; then
    TZ=America/Argentina/Buenos_Aires git log --format='%h%x09%cd%x09%s' --date=iso-strict-local "$ACTUAL..$NUEVO"
  else TZ=America/Argentina/Buenos_Aires git log -1 --format='%h%x09%cd%x09%s' --date=iso-strict-local "$NUEVO"; fi; } \
  | python3 -c 'import json,sys,datetime; l=[x.rstrip("\n").split("\t",2) for x in sys.stdin if x.strip()]
json.dump({"revisado": datetime.datetime.now().isoformat(timespec="seconds"), "instalada": sys.argv[1][:7],
           "nuevos": [{"commit": c, "fecha": f, "mensaje": m} for c, f, m in l]}, open(sys.argv[2], "w"), ensure_ascii=False)' \
  "$ACTUAL" "$PUB/pendientes.json" 2>/dev/null; publicar "$PUB/pendientes.json"

# 08/12/2026: el facturador ya no usa lxml (arca_fe usa la librería XML de Python)
PRUEBA=$(mktemp -d /tmp/monitoreo_prueba.XXXX); chmod 755 "$PRUEBA"
git --work-tree="$PRUEBA" checkout -q "$NUEVO" -- . && chown -R robot:robot "$PRUEBA"
# 05/12/2026 (Gaby: "toco otra cosa del menú y no responde"): las pruebas corren con la prioridad más baja para que
# no le saquen el procesador a la web ni a los robots mientras se prueba una versión nueva. Con prioridad baja tardan
# más cuando hay corridas: el tope pasa de 20/15 minutos a 1 hora (una versión se rechazó por tiempo, sin ✘).
# 13/12/2026 (Gaby: "algo frena las actualizaciones y después se destraban"): cada prueba corre con su propio tope de
# tiempo, como usuario robot y con prioridad baja (antes solo la primera de la lista; las demás corrían sin tope y una
# colgada frenaba el instalador por horas). Y queda publicado qué prueba está corriendo y desde cuándo, más el final del
# registro, para verlo en Más -> Sistema sin entrar a la consola.
# solo cambia la web (no robots/ ni nube/): se puede instalar aunque haya una corrida de robots en curso
SOLO_WEB=no
if [ "$ACTUAL" != "ninguno" ] && git cat-file -e "$ACTUAL^{commit}" 2>/dev/null; then
  # 14/12/2026: los scripts de nube/ tampoco los prueban las pruebas con navegador; antes un cambio en el instalador
  # hacía correr las ~25 pruebas de robots (horas con una corrida en marcha) y nada se instalaba en toda la mañana
  OTROS=$(git diff --name-only "$ACTUAL" "$NUEVO" | grep -vE '^(robots_web/|pruebas/|docs/|nube/)|\.md$' || true)
  [ -z "$OTROS" ] && SOLO_WEB=si
fi
# 14/12/2026 (Gaby: "que no vuelva a trabarse"): con la prioridad más baja (nice 19) y una corrida usando los dos
# procesadores, las pruebas recibían migajas y tardaban horas: las versiones se instalaban recién al terminar la
# corrida. Ahora: prioridad intermedia (nice 10, la web y los robots siguen primero) y, si la versión solo cambia la
# web, no se corren las pruebas de los robots con navegador (las más pesadas).
SALIDA=$(probar pruebas/test_web_radar.py 3600; echo "CODIGO=$?")
PRUEBAS_WEB="pruebas/test_parte_suelta.py pruebas/test_asientos.py pruebas/test_facturador.py pruebas/test_puesto.py \
  pruebas/test_sueldos.py pruebas/test_saldos_iibb.py pruebas/test_portal_iva.py pruebas/test_f399.py pruebas/test_precios_mcba.py pruebas/test_acred_ventas.py pruebas/test_puesto_semaforos.py"
SALIDA2=$(R=0
  if [ "$SOLO_WEB" = si ]; then LISTA="$PRUEBAS_WEB"; else LISTA=""; fi
  for t in ${LISTA:-robots/pruebas/test_agip_simulado.py robots/pruebas/test_observados_pantalla.py pruebas/test_parte_suelta.py \
           robots/pruebas/test_cruce_apoc.py robots/pruebas/test_limpieza.py robots/pruebas/test_conciliacion_compras.py \
           robots/pruebas/test_ccma.py robots/pruebas/test_sct_historico.py robots/pruebas/test_mis_retenciones.py \
           robots/pruebas/test_vep_deuda.py robots/pruebas/test_vep_iva90.py robots/pruebas/test_dfe_rutinarias.py \
           robots/pruebas/test_abrir_servicio.py robots/pruebas/test_servicio_no_habilitado.py robots/pruebas/test_sircreb.py \
           robots/pruebas/test_iva_ddjj.py robots/pruebas/test_iva_ddjj_simulado.py robots/pruebas/test_saldos_compensables.py \
           robots/pruebas/test_arba_retenciones.py robots/pruebas/test_sistema_registral.py robots/pruebas/test_deuda_cierre.py \
           robots/pruebas/test_corridas.py robots/pruebas/test_resumen_mensual.py robots/pruebas/test_bajas.py \
           pruebas/test_asientos.py pruebas/test_facturador.py robots/pruebas/test_dtv.py pruebas/test_puesto.py \
           pruebas/test_sueldos.py pruebas/test_saldos_iibb.py pruebas/test_portal_iva.py pruebas/test_f399.py}; do
    probar "$t" 1200 || { R=1; break; }
  done; echo "CODIGO=$R")
paso "$CORTO" "terminó de probar"
if echo "$SALIDA" | grep -q "CODIGO=0" && echo "$SALIDA2" | grep -q "CODIGO=0"; then
  if instalar_desde "$PRUEBA"; then
    echo "$NUEVO" > /opt/monitoreo/instalado
    # 14/12/2026: si el checkout fallaba (archivos tocados a mano en el repo), el repo quedaba en una versión vieja y el
    # instalador seguía corriendo su copia vieja: nada nuevo del instalador se aplicaba. Ahora se fuerza y queda anotado.
    git checkout -q --detach "$NUEVO" 2>>"$LOG" || { echo "$(date) checkout falló: se fuerza" >> "$LOG"; git checkout -q -f --detach "$NUEVO" 2>>"$LOG"; }
    python3 -c 'import json,sys,datetime; json.dump({"revisado": datetime.datetime.now().isoformat(timespec="seconds"), "instalada": sys.argv[1], "nuevos": []}, open(sys.argv[2], "w"))' \
        "$CORTO" "$PUB/pendientes.json" 2>/dev/null
    publicar "$PUB/pendientes.json"
    # paquete para la máquina "robots" de la oficina (Gaby 28/11/2026): se baja desde Sistema (solo administradores)
    PQ="$PUB/paquete_oficina"; mkdir -p "$PQ" && rm -f "$PQ"/*.tgz "$PQ"/actualizar_oficina.sh
    if bash /opt/monitoreo/repo/nube/armar_paquete_oficina.sh "$PQ" >/dev/null 2>>"$LOG"; then
      chown -R robot:robotsweb "$PQ" 2>/dev/null; chmod 750 "$PQ"; chmod 640 "$PQ"/* 2>/dev/null
    fi
    anotar "instalada" "$CORTO" "$MSJ" "$(echo "$SALIDA" | tail -3)"
    # fecha y hora de la versión (29/11/2026): la oficina se compara con esto (Más -> Sistema y /version)
    python3 -c 'import json,sys; r=sys.argv[1]; d=json.load(open(r)); d["fecha_version"]=sys.argv[2]; json.dump(d, open(r,"w"), ensure_ascii=False)' \
        "$PUB/version.json" "$(TZ=America/Argentina/Buenos_Aires git log -1 --format=%cd --date=iso-strict-local "$NUEVO")" 2>/dev/null
    echo "$(date) instalada $CORTO" >> "$LOG"
  fi
else
  echo "$NUEVO" > /opt/monitoreo/rechazado
  # 05/12/2026: el renglón "✘ Clave Ciudad incorrecta" sale siempre (es una prueba de que el robot lo detecta) y
  # tapaba la falla real en la pantalla Sistema: se saca, y se muestran los totales "N/M OK" de cada prueba.
  anotar "rechazada: fallaron las pruebas" "$CORTO" "$MSJ" "$( { echo "$SALIDA"; echo "$SALIDA2"; } | grep -v 'Clave Ciudad incorrecta' | grep -E '✘|Traceback|Error|FALL|[0-9]+/[0-9]+ OK' | head -25; { echo "$SALIDA"; echo "$SALIDA2"; } | grep -q 'CODIGO=124' && echo 'una prueba se pasó del tiempo (servidor muy cargado): se reintenta sola en la próxima versión')"
  echo "$(date) RECHAZADA $CORTO (pruebas)" >> "$LOG"
fi
rm -rf "$PRUEBA"
paso "$CORTO" "terminado"
