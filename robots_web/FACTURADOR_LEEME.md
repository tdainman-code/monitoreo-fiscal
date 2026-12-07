# Facturador del estudio · v0.1 (07/12/2026)

Va dentro del Monitoreo fiscal: usa sus usuarios, encargados, bandeja de pedidos, mails y la **misma bóveda**.
No hay otro link ni otra bóveda. La web no ve claves ni certificados.

## Archivos nuevos
| Archivo | Qué hace |
|---|---|
| `robots_web/facturador.py` | Fichas, lotes (semanal / mensual / monotributistas), avisos y ciclo automático |
| `robots_web/facturador_web.py` | Pantallas: Más → 🧾 Facturador |
| `robots_web/templates/facturador_*.html` | Lista, contribuyente, lote |
| `robots/facturador_emitir.py` | Emisión WSFE con el certificado de cada contribuyente (desde la bóveda) |
| `robots/arca_fe.py` | Copia del `arca.py` de Peuya v0.20.1 (WSAA + WSFEv1, ya probado) |
| `pruebas/test_facturador.py` | Prueba completa con ARCA simulado |

Cambios chicos en: `robots/pedidos.py` (2 pedidos nuevos), `robots_web/pedidos.py` (2 funciones),
`robots_web/app.py` (registro de pantallas, al final), `mas.html` (botón), `monotributistas_cliente.html` (botón
«Armar las facturas del mes en el Facturador»). **Agregar `pruebas/test_facturador.py` a la lista de pruebas de
`nube/actualizar_desde_github.sh`.**

## Instalación
Se instala sola con la actualización automática (`nube/actualizar_desde_github.sh`): instala `lxml` en los robots,
corre `pruebas/test_facturador.py` con las demás pruebas y deja el cron del ciclo cada 30 minutos
(`/etc/cron.d/monitoreo-facturador`, usuario web). El link de los mails usa la dirección del monitoreo
(se puede cambiar con la variable `FACTURADOR_URL`).
Feriados (opcional): `/var/lib/robots-web/facturador/feriados.json` → `["2026-12-08", "2026-12-25"]`.

**Emisión automática** (07/12/2026): por contribuyente, en su ficha del Facturador («Emitir solo si nadie confirma
después del 2º aviso»). Apagada salvo que se active. Sin ella, el lote espera a que alguien confirme.

## Poner en marcha un contribuyente (una vez)
En la máquina robots:
```
python3 -m robots.facturador_emitir csr <CUIT> "<RAZÓN SOCIAL>"
```
Con la **clave fiscal del contribuyente** (bóveda) en ARCA:
1. Administración de Certificados Digitales → agregar alias → subir el `.csr` → bajar el `.crt`.
2. Administrador de Relaciones → nueva relación → «Facturación electrónica» (wsfe) → al alias.
3. Administración de puntos de venta → nuevo → «Factura electrónica – Monotributo / Responsable Inscripto – Web Services».
```
python3 -m robots.facturador_emitir certificado <CUIT> archivo.crt
python3 -m robots.facturador_emitir probar <CUIT> <punto de venta>
```
En la web: Facturador → Agregar contribuyente (condición y punto de venta) → Importar agenda → tildar «Activo».

## Cómo funciona
- **Sesiones** (psicóloga): una factura por sesión, con la fecha en la descripción («F sesion: d-m-aa»).
  Viernes 9 h se arma la semana (sábado a viernes) → aviso al encargado (si no hay, a la supervisora) →
  lunes 2º aviso (encargado + supervisora) → martes, si nadie confirmó, se emiten solas las automáticas.
- Solo son automáticas las fichas **Regular con días cargados**. «A revisar», sin días, ajustes que tocan o contratos
  vencidos quedan marcados para decidir a mano; nunca se emiten solos.
- **Abonos y alquileres**: primer día hábil del mes, por mes adelantado, mismo esquema de avisos.
- **Monotributistas** (Bianchi, Techsite): desde su pantalla, «Armar las facturas del mes»: solo lo informado.
  Ese lote no se emite solo: lo confirma quien cargó los datos. Cada monotributista necesita su alta en el
  facturador con su punto de venta y su certificado.
- USD: cotización oficial de ARCA del día; se informa que se cobra en dólares.
- Un renglón emitido nunca se vuelve a emitir. Si se corta ARCA, se verifica el número antes de dar error.

## Pendiente (próximas versiones)
- PDF de cada factura y mail al paciente (para el reintegro de la obra social).
- Robot que haga solo el paso del certificado en ARCA con la clave fiscal de la bóveda.
- Notas de crédito desde el lote.
