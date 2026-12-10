#!/bin/bash
# =====================================================================================================
#  Copia de seguridad en el SERVIDOR DE LA OFICINA (Gaby, 10/12/2026): todos los domingos a las 06:00 se trae de la
#  nube la copia semanal de los datos (clientes, Biblioteca, fichas, usuarios, facturador), SIN las claves: las claves
#  no salen nunca del servidor de la nube. Guarda las 8 últimas en /var/backups/monitoreo-nube.
#
#  Instalar una sola vez (en la consola de la máquina de la oficina, con el código de Más -> Sistema):
#      sudo bash traer_backup_oficina.sh --instalar CODIGO
#  Traer una copia ahora (para probar):
#      sudo bash /usr/local/sbin/traer_backup_nube.sh
# =====================================================================================================
set -u
URL="https://216-238-98-114.sslip.io/backup/datos-semanal"
DEST=/var/backups/monitoreo-nube
CONF=/etc/monitoreo_backup_codigo
GUARDAR=8
[ "$(id -u)" = "0" ] || { echo "Correlo con sudo"; exit 1; }
if [ "${1:-}" = "--instalar" ]; then
  [ -n "${2:-}" ] || { echo "Falta el código: sudo bash traer_backup_oficina.sh --instalar CODIGO"; exit 1; }
  printf '%s' "$2" > "$CONF"; chmod 600 "$CONF"
  install -m 700 "$0" /usr/local/sbin/traer_backup_nube.sh
  echo "0 6 * * 0 root /usr/local/sbin/traer_backup_nube.sh" > /etc/cron.d/monitoreo-backup-nube
  chmod 644 /etc/cron.d/monitoreo-backup-nube
  echo "Listo: los domingos a las 06:00 se trae la copia a $DEST. Para probar ahora: sudo bash /usr/local/sbin/traer_backup_nube.sh"
  exit 0
fi
mkdir -p "$DEST"; chmod 700 "$DEST"
LOG=$DEST/traer.log
[ -s "$CONF" ] || { echo "$(date '+%F %T') falta el código (instalar con --instalar CODIGO)" >> "$LOG"; exit 1; }
TMP="$DEST/descargando.tmp"
CODIGO=$(cat "$CONF")
if curl -sSf -m 3600 -H "X-Backup-Token: $CODIGO" -o "$TMP" "$URL" && tar -tzf "$TMP" >/dev/null 2>&1; then
  F="$DEST/monitoreo_datos_$(date +%F).tar.gz"
  mv "$TMP" "$F"; chmod 600 "$F"
  echo "$(date '+%F %T') OK $(basename "$F") $(du -h "$F" | cut -f1)" >> "$LOG"
  ls -1t "$DEST"/monitoreo_datos_*.tar.gz | tail -n +$((GUARDAR + 1)) | xargs -r rm -f
else
  rm -f "$TMP"; echo "$(date '+%F %T') ERROR: no se pudo traer la copia (¿código? ¿internet? ¿la nube todavía no la armó?)" >> "$LOG"
  exit 1
fi
