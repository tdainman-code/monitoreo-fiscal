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
- Después de **Agregar alias** vuelve a `verCertificado.aspx` con la tabla "Certificados": Alias | Ver Detalle
  ("Ver" por alias).
- **Ver** → `.../adminrel/detalleCertificado.aspx`: CUIT, Alias, DN ("SERIALNUMBER=CUIT nnn, CN=<alias en
  minúsculas>"); tabla Nro Serie | Fecha Emision | Fecha Vencimiento (2 años) | Estado (VALIDO) | **Descargar**
  (ícono) → baja "<Alias>_<nro serie>.crt" (~1,2 KB). Botones "Agregar certificado" / VOLVER.

## 2. Administrador de Relaciones (wsfe al alias) — pendiente
## 3. Administración de puntos de venta y domicilios (relevado 08/12/2026)
- Portal → **Administración de puntos de venta y domicilios** → `fes.afip.gob.ar/pvel/jsp/index_bis.jsp`:
  "Seleccione la Empresa a representar:" → un botón por representado (RAZÓN SOCIAL).
- `.../pvel/jsp/mostrarMenu.do`: encabezado "Usuario / Representando a: CUIT - RAZÓN / Dependencia"; botones
  **A/B/M de puntos de venta / emisión** y "Domicilio - Punto Venta - Vincular".
- `.../pvel/jsp/abmPuntosVenta.do`: "Listado de Puntos de Venta / Emisión" (Número, Nombre de Fantasía, Sistema,
  Baja, ...; p. ej. "Factuweb (Imprenta) - Responsable Inscripto", "Factura en Línea - Responsable Inscripto");
  botones Filtro, Orden, **Agregar..**, Imprimir listado, Volver. Si ya hay uno con Sistema "RECE para aplicativo y
  web services" sin baja, usar ese (no crear otro).
- **Agregar..** abre el diálogo "Alta de Punto de Venta / Emisión": Número (propuesto por ARCA, p. ej. 00005),
  Nombre Fantasía (texto), Dominio Asociado (vacío), **Sistema** = "RECE para aplicativo y web services",
  **Nuevo domicilio** (select; el FISCAL), **Actividad** (select; la primera) → **Aceptar**.
- Confirmación "¿Ha ingresado los datos correctamente?" → **Si**.
- "Punto de venta / emisión dado de alta satisfactoriamente" → Imprimir Constancia / **Aceptar**. El número es el
  del campo Número del diálogo.
