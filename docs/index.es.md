# Changekeep

**Captura de cambios sin huecos, desde cualquier base de datos a la nube.**

Changekeep es un chart de Helm que ejecuta [Debezium Server](https://debezium.io/documentation/reference/stable/operations/debezium-server.html) como debe correr en producción: un conector por fuente, offsets que sobreviven a los reinicios, heartbeats que mantienen en movimiento las tablas con poca actividad, recuperación automática y monitoreo incluido.

![Arquitectura](img/architecture-es.gif)

## El problema

Mover datos de las bases operacionales a un data lake con procesos batch nocturnos significa reportes atrasados, carga sobre producción y borrados que se pierden. La captura de cambios (CDC) lo resuelve: lee el log de cambios de la propia base y publica cada inserción, actualización y borrado en segundos.

Ejecutar Debezium es fácil. Ejecutarlo sin perder datos en silencio no lo es. Changekeep empaqueta los valores por defecto que importan:

| Problema | Qué hace Changekeep |
|---|---|
| Los reinicios pierden datos si el offset no se guarda | Los offsets y el historial de esquema viven en un volumen persistente, que nunca se borra al arrancar |
| Las tablas con poca actividad congelan el offset hasta que el log rota | Heartbeats cada 10 s, enviados a su propio tópico |
| La posición guardada desapareció tras una caída larga | El conector se reconstruye con un snapshot en vez de quedarse caído |
| Ese snapshot recarga colecciones enteras | Un snapshot acotado lee solo lo que cambió desde la posición guardada (MongoDB, PostgreSQL, MySQL) |
| Los datos personales se copian al data lake | Los campos declarados se eliminan, enmascaran o tokenizan antes de salir del conector |
| Nadie nota un conector detenido | Métricas de Prometheus, alertas y dashboards de Grafana incluidos |
| Credenciales en archivos de configuración | Las credenciales vienen de Secrets de Kubernetes; autenticación sin llaves hacia la nube donde existe |

## Qué se soporta

| Fuentes | Destinos |
|---|---|
| [MongoDB y MongoDB Atlas](sources/mongodb.md) | [Google Cloud Pub/Sub](destinations.md#google-cloud-pubsub) |
| [PostgreSQL](sources/postgres.md), incluidos los servicios administrados y compatibles | [AWS Kinesis](destinations.md#aws-kinesis) |
| [MySQL](sources/mysql.md) | [Kafka](destinations.md#kafka) (MSK, Confluent, Redpanda) |
| [SQL Server](sources/sqlserver.md) | [Azure Event Hubs](destinations.md#azure-event-hubs) |

Las fuentes pueden estar en cualquier lugar que el cluster alcance por red privada: on-premises, Google Cloud, Azure o AWS.

## Qué es el núcleo y qué es opcional

El núcleo es la captura sin pérdidas: offsets persistentes, heartbeats, recuperación cuando la fuente descarta la posición guardada y el snapshot acotado. Viene activado y es lo que más cubren las pruebas.

Todo lo demás está apagado hasta que lo pidas:

| Opcional | Se activa con |
|---|---|
| Eliminar, enmascarar o tokenizar datos personales | `sources[].pii` |
| Cifrar campos y olvidar a una persona | `encrypt` y `shred` en `sources[].pii` |
| Llaves envueltas por Vault, AWS KMS, Google Cloud KMS o Azure Key Vault | `pii.kms.provider` |
| Alertas y dashboards para tu Prometheus y Grafana | `metrics.*.enabled`, `logs.*.enabled` |
| Un Prometheus y un Grafana pequeños propios | `monitoring.bundled.enabled` |
| NetworkPolicy | `networkPolicy.enabled` |
| Encontrar datos personales en una base | la herramienta `scan/`, fuera del chart |

## Hasta dónde está probado

Todo lo siguiente corre en un cluster de Kubernetes local y en integración continua, contra bases de datos reales y colas emuladas. El método y los resultados completos están en [Pruebas](testing.md).

| Qué | Estado |
|---|---|
| No se pierde ningún cambio al borrar el pod del conector mientras se escriben filas | Pasa en MongoDB, PostgreSQL y MySQL, y en los cuatro destinos |
| Recuperación automática cuando la base descarta la posición guardada | Pasa en MongoDB, PostgreSQL y MySQL |
| Snapshot de recuperación acotado | Pasa en MongoDB, PostgreSQL y MySQL |
| Los datos personales nunca llegan en claro a la cola | Pasa en MongoDB, PostgreSQL y MySQL |
| Rechazo sin TLS, NetworkPolicy efectiva, sin credenciales en los logs | Pasan |
| SQL Server | Reinicio, datos personales, cifrado y recuperación acotada pasan en integración continua. Sin ejecutar en otro lugar |
| Autenticación sin llaves en las nubes reales | Aún sin verificar |
| Carga y rendimiento | [Medido en un laptop](performance.md) con PostgreSQL y MongoDB. Sin medir en una nube |

## Por dónde seguir

- [Pruébalo en local](getting-started.md) en dos minutos, con Docker Compose y sin cuenta de nube.
- [Instálalo en un cluster](install.md).
- Lee los [casos de borde](edge-cases.md): las formas en que la captura de cambios pierde datos sin avisar.
