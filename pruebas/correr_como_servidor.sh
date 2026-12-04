#!/bin/bash
# Corre EXACTAMENTE las pruebas que corre el servidor antes de instalar (nube/actualizar_desde_github.sh).
# Si alguna da código distinto de 0, el servidor rechaza la versión. Usar SIEMPRE antes de subir (04/12/2026: por no
# correr la lista completa quedaron rechazadas todas las versiones de un día entero).
cd "$(dirname "$0")/.." || exit 1
export PYTHONPATH=.
fail=0
for t in $(grep -oE '(robots/)?pruebas/[a-z_0-9]+\.py' nube/actualizar_desde_github.sh | awk '!s[$0]++'); do
  out=$(timeout 1200 python3 "$t" 2>&1); c=$?
  if [ $c -ne 0 ]; then echo "FALLA $t (código $c)"; echo "$out" | grep -E "✘|Traceback|Error" | head -8; fail=1; fi
done
echo "fin fail=$fail"
exit $fail
