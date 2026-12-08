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

## 2. Administrador de Relaciones (wsfe al alias) — relevado 08/12/2026
- Portal → **Administrador de Relaciones de Clave Fiscal** (en casi todos los clientes) o **SubAdministrador de
  Relaciones** (cuando el estudio entra como subadministrador, p. ej. Tallpir): las pantallas siguientes son iguales.
- `serviciosweb.afip.gob.ar/claveFiscal/adminRel/selectAuthority.aspx`: "Autoridad de Aplicación — Por favor
  seleccione el contribuyente..." → `<select>` "RAZÓN[CUIT con guiones]" → el cliente.
- `.../adminRel/main.aspx`: botones ADHERIR SERVICIO / **Nueva Relación** / CONSULTAR / CONSULTAR.
- **Nueva Relación** → `relationAdd.aspx` (Autorizante, Representado, Servicio [BUSCAR], Representante [BUSCAR]).
  Servicio → BUSCAR → `ClaveFiscal/AdminRel/serviceSearch2.aspx?representado=<cuit>&returnto=selfRelationAdd`:
  logos de organismos → **ARCA** → **WebServices** → link **"Facturación Electrónica"** (javascript:setService(
  'selfRelationAdd', 'ws://wsfe')).
- → `userSearch.aspx?representado=<cuit>&serviceName=ws://wsfe`: "Selección del Representante a autorizar":
  **Computador Fiscal** `<select>` → el alias ("Tallpir factura web service"); (alternativa CUIT/CUIL usuario +
  BUSCAR, no se usa).
- → `relationAdd.aspx?representado=<cuit>&serviceName=ws://wsfe&representante=...`: "Incorporar nueva Relación":
  Servicio "Facturación Electrónica (Nivel de seguridad mínimo requerido 3)", Representante "Computador Fiscal
  identificado como <alias> relacionado con la persona <cuit>" → **CONFIRMAR**.
- Pendiente: la pantalla después de CONFIRMAR.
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

## Después de CONFIRMAR la relación (Gaby, 08/12/2026, su propio CUIT)

- Antes de confirmar, en «Incorporar nueva Relación» la fila **Representante** viene con la persona (ej. "MANCOVSKY GABRIEL
  ERNESTO [Clave Fiscal Nivel 3]"): hay que tocar BUSCAR de esa fila y elegir el **certificado** (alias, ej. "Gabriel
  Mancovsky Facturacion web service"). Servicio: "Facturación Electrónica (Nivel de seguridad mínimo requerido 3)".
- Al CONFIRMAR, ARCA va a `ClaveFiscal/AdminRel/goMain.aspx?destination=main.aspx&tipoOperacion=E&relation=...` y
  muestra solo texto: «Si la página no redirecciona automáticamente…», «Haga click **aquí** para Imprimir el formulario
  correspondiente a su operación» y «Haga click **aquí** para volver a la página principal». Esa pantalla = terminado
  (el robot la toma como éxito, puede guardar el formulario y vuelve con el segundo «aquí»).
