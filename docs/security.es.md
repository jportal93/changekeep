# Seguridad

Changekeep lee cada cambio de tus bases de datos, así que ve todos los datos de las tablas capturadas. Tiene credenciales de base de datos y permiso para publicar en tus colas. Trátalo como parte del núcleo de confianza de tu plataforma de datos.

La política completa, incluida la forma de reportar una vulnerabilidad, está en [SECURITY.md](https://github.com/jportal93/changekeep/blob/main/SECURITY.md) (en inglés).

## Valores por defecto

| Área | Por defecto |
|---|---|
| Credenciales de base de datos | Se leen de un Secret de Kubernetes, nunca se escriben en el ConfigMap |
| Credenciales en los logs | Enmascaradas. Las pruebas fallan si una credencial aparece en el log del conector |
| TLS hacia las fuentes | Exigido en todos los tipos de fuente |
| Autenticación hacia el destino | Workload Identity en GKE, IAM Roles for Service Accounts en EKS. Sin llaves |
| Contenedor | Sin root, sistema de archivos raíz de solo lectura, sin capabilities, seccomp `RuntimeDefault` |
| Descarga del agente de métricas | Verificada contra un SHA-256 fijo |
| Offsets | Volumen persistente, conservado al desinstalar |
| NetworkPolicy | Apagada. Encendida: nada entra salvo los pares de métricas que listes, y solo sale hacia donde permitas |
| Datos personales | Apagado. Si se declaran: se eliminan, enmascaran o tokenizan antes de salir del conector |

## Lista de endurecimiento

- Usa un usuario de base de datos dedicado, solo con permisos de replicación o CDC, y lectura solo sobre las tablas capturadas.
- Llega a las fuentes por red privada.
- Crea los Secrets con External Secrets Operator o un driver CSI desde tu gestor de secretos.
- Fija la imagen de Debezium Server con `image.digest`.
- En clusters sin acceso a internet, construye la imagen de `images/Dockerfile` y pon `metrics.jmxExporter.download=false`.
- Activa `networkPolicy` y lista los destinos que el conector puede alcanzar: fuentes, cola y DNS.
- Da a la identidad del destino permiso de publicación solo sobre los tópicos de Changekeep.
- Declara una [política de datos personales](pii.md) para cada tabla capturada que los contenga.
- Restringe quién puede leer los logs del conector y las colas: los eventos de cambio contienen los datos mismos.

## Limitaciones conocidas

- **La imagen de Debezium Server tiene vulnerabilidades conocidas.** Un escaneo de `quay.io/debezium/server:3.7.1.Final` el 2026-12-08 reportó 10 críticas y 78 altas, casi todas en librerías Java incluidas. No se ha hecho triage. Changekeep no construye esa imagen: mantén `image.tag` al día y reduce la exposición con la NetworkPolicy.
- La autenticación sin llaves no se ha verificado en las nubes reales.
- Azure Event Hubs se autentica con una cadena de conexión, que es una llave.
- Los datos personales solo se protegen en los campos que declares.
- SQL Server no se ha probado.
