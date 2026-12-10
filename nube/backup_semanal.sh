#!/bin/bash
# Copia de seguridad semanal de los DATOS del Monitoreo fiscal (Gaby, 10/12/2026). La instala actualizar_desde_github.sh
# en /usr/local/sbin y la programa en /etc/cron.d/monitoreo-backup (domingo 03:30).
#
# Qué guarda: /var/lib/robots (datos de clientes, Biblioteca, almacén de claves CIFRADO), /var/lib/robots-web (usuarios,
# fichas, facturador), /var/lib/robots-bandeja y /etc/robots (llaves del almacén). Sin capturas de pantalla ni logs.
# Dónde: /var/backups/monitoreo/monitoreo_AAAA-MM-DD.tar.gz, solo legible por root. Se guardan las 4 últimas.
# La copia NO sale del servidor (las claves nunca se exportan). Para tener una copia fuera de este disco, usar los
# backups automáticos de Vultr (snapshots del servidor entero), que se activan desde el panel de Vultr.
# Si el disco está muy lleno (más de 80 %) o no alcanza el lugar, no hace la copia y lo anota en el log.
#
# A mano:      sudo bash /usr/local/sbin/monitoreo_backup.sh
# Restaurar:   sudo tar -xzf /var/backups/monitoreo/monitoreo_AAAA-MM-DD.tar.gz -C /   (con los servicios frenados)
set -u
DEST=/var/backups/monitoreo
LOG=$DEST/backup.log
GUARDAR=4
mkdir -p "$DEST"; chmod 700 "$DEST"
anotar() { echo "$(date '+%F %T') $*" >> "$LOG"; }
USO=$(df --output=pcent / | tail -1 | tr -dc '0-9')
if [ "${USO:-100}" -gt 80 ]; then
  anotar "NO se hizo la copia: el disco está al ${USO}%"; exit 1
fi
FUENTES=""
for d in /var/lib/robots /var/lib/robots-web /var/lib/robots-bandeja /etc/robots; do [ -d "$d" ] && FUENTES="$FUENTES $d"; done
NECESITA=$(du -sk --exclude='capturas' --exclude='*.log' $FUENTES 2>/dev/null | awk '{s+=$1} END {print s}')
LIBRE=$(df --output=avail -k / | tail -1 | tr -dc '0-9')
if [ "${NECESITA:-0}" -gt "${LIBRE:-0}" ]; then
  anotar "NO se hizo la copia: hacen falta ${NECESITA} KB y hay ${LIBRE} KB libres"; exit 1
fi
ARCH="$DEST/monitoreo_$(date +%F).tar.gz"
nice -n 19 ionice -c3 tar --exclude='capturas' --exclude='*.log' -czf "$ARCH.tmp" $FUENTES 2>>"$LOG"
RC=$?                                # 1 = algún archivo cambió mientras se copiaba (los robots siguen): la copia sirve
if [ "$RC" -le 1 ] && [ -s "$ARCH.tmp" ]; then
  mv "$ARCH.tmp" "$ARCH"; chmod 600 "$ARCH"
  anotar "OK $(basename "$ARCH") $(du -h "$ARCH" | cut -f1)"
else
  rm -f "$ARCH.tmp"; anotar "ERROR al armar la copia"; exit 1
fi
ls -1t "$DEST"/monitoreo_*.tar.gz 2>/dev/null | tail -n +$((GUARDAR + 1)) | xargs -r rm -f
# 10/12/2026 (Gaby): copia para el servidor de la oficina, SIN claves (ni el almacén ni las llaves de /etc/robots).
# La web la entrega con un código (Más -> Sistema) y la máquina de la oficina se la trae los domingos.
OF=/var/backups/monitoreo-oficina
mkdir -p "$OF"; chown root:web "$OF" 2>/dev/null; chmod 750 "$OF"
SIN_CLAVES=""
for d in /var/lib/robots /var/lib/robots-web /var/lib/robots-bandeja; do [ -d "$d" ] && SIN_CLAVES="$SIN_CLAVES $d"; done
AO="$OF/monitoreo_datos_$(date +%F).tar.gz"
nice -n 19 ionice -c3 tar --exclude='capturas' --exclude='*.log' --exclude='almacen.db*' --exclude='backup_token' \
    --exclude='sobres' -czf "$AO.tmp" $SIN_CLAVES 2>>"$LOG"
if [ "$?" -le 1 ] && [ -s "$AO.tmp" ]; then
  mv "$AO.tmp" "$AO"; chown root:web "$AO" 2>/dev/null; chmod 640 "$AO"
  anotar "OK copia para la oficina (sin claves) $(basename "$AO") $(du -h "$AO" | cut -f1)"
else
  rm -f "$AO.tmp"; anotar "ERROR al armar la copia para la oficina"
fi
ls -1t "$OF"/monitoreo_datos_*.tar.gz 2>/dev/null | tail -n +3 | xargs -r rm -f
