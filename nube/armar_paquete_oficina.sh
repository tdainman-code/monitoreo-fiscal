#!/bin/bash
# Arma el paquete para actualizar el robot de la oficina con la versión de "main" (sin claves ni datos).
# Uso (en el repositorio):  bash nube/armar_paquete_oficina.sh  [carpeta_destino]
set -euo pipefail
cd "$(dirname "$0")/.."
DEST="${1:-.}"
V=$(git rev-parse --short HEAD); export TZ=America/Argentina/Buenos_Aires
FECHA=$(git log -1 --format=%cd --date=format-local:%Y%m%d-%H%M)   # fecha y hora de la versión
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
git archive HEAD robots robots_web pruebas | tar x -C "$TMP"
git log -1 --format="Versión %h del %cd: %s" --date=format-local:"%d/%m/%Y %H:%M" > "$TMP/VERSION.txt"
git log -1 --format='{"commit": "%h", "fecha_version": "%cd"}' --date=iso-strict-local > "$TMP/VERSION.json"
tar czf "$DEST/monitoreo_oficina_${FECHA}_$V.tgz" -C "$TMP" .
cp nube/actualizar_oficina.sh "$DEST/"
echo "$DEST/monitoreo_oficina_${FECHA}_$V.tgz"
