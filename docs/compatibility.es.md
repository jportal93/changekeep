# Compatibilidad

## Debezium Server

Cada versión del chart se construye para una versión de Debezium Server, el `appVersion` del chart. La versión 0.1 se construye para Debezium Server 3.7.1.

| Debezium Server | Estado |
|---|---|
| 3.7.1 | La versión por defecto. Todas las pruebas corren con ella |
| 3.6.2 | Las transformaciones de datos personales compilan y pasan sus 140 comprobaciones. Las pruebas de extremo a extremo no corren con ella |
| Anteriores | Sin probar |

Reglas:

- El chart cambia su versión por defecto solo a una que pase todas las pruebas.
- Las transformaciones de datos personales se comprueban contra la versión por defecto y la versión menor anterior en cada cambio.
- Para usar otra versión, define `image.tag`. Las transformaciones se compilan cuando el pod arranca, con la imagen que elegiste: si no compilan con ella, el pod no arranca y su init container `transform` dice por qué. Nada se captura sin la protección que declaraste.
- Una imagen sin el compilador de Java no puede ejecutar `mask` ni `tokenize` en MongoDB, ni `encrypt` o `shred` en ninguna fuente. Las imágenes de Debezium Server lo incluyen.

## Kubernetes

Las pruebas de extremo a extremo corren en la versión de Kubernetes que minikube instala por defecto en el momento de cada ejecución. No se prueba ninguna versión anterior. El chart usa solo APIs estables: StatefulSet, Service, ConfigMap, NetworkPolicy.

## Versiones del chart

Changekeep sigue el versionado semántico. Antes de la 1.0, una versión menor puede cambiar valores o comportamiento: el [changelog](https://github.com/jportal93/changekeep/blob/main/CHANGELOG.md) dice qué cambiar al actualizar.
