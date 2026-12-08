# Alta de facturación por web service en ARCA (relevamiento para el robot)

Relevado con Gaby el 08/12/2026 (capturas, producción). Datos de ejemplo genéricos.

## 1. Administración de Certificados Digitales
- Portal ARCA (portalcf) → buscador "admini" → **Administración de Certificados Digitales**
  ("Administre aquí sus Certificados Digitales para webservices").
- `serviciosweb.afip.gob.ar/clavefiscal/adminrel/selectAuthority.aspx`: "Autoridad de Aplicación —
  Por favor seleccione el contribuyente para el que va a operar este servicio" → `<select>` con
  "RAZÓN SOCIAL[CUIT con guiones]" (el usuario y sus representados).
- `.../adminrel/verCertificado.aspx`: encabezado "Bienvenido Usuario X [cuit] / Actuando en representación de
  Y [cuit]"; bloque "Certificados" (lista de alias existentes); botones **Agregar alias** y VOLVER.
- `.../adminrel/agregarCertificado.aspx`: "Usted está solicitando un certificado con las siguientes
  características": CUIT (fijo), **Alias** (input texto), "Para obtener un nuevo certificado, debe subir un CSR
  (Certificate Signing Request) en formato PKCS#10." → `<input type=file>` → botones **Agregar alias** / VOLVER.
- Pendiente de relevar: la pantalla después de "Agregar alias" (descarga del .crt).

## 2. Administrador de Relaciones (wsfe al alias) — pendiente
## 3. Administración de puntos de venta y domicilios (punto de venta Web Services) — pendiente
