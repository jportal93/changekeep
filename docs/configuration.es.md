# Configuración

Todos los valores del chart. Los valores por defecto están en [`charts/changekeep/values.yaml`](https://github.com/jportal93/changekeep/blob/main/charts/changekeep/values.yaml), y hay ejemplos completos en [`examples/`](https://github.com/jportal93/changekeep/tree/main/examples).

## Fuentes

`sources` es una lista. Cada entrada se convierte en un conector.

| Llave | Por defecto | Descripción |
|---|---|---|
| `name` | obligatorio | Nombre único. Se usa para el StatefulSet y, en PostgreSQL, para el slot y la publicación |
| `type` | obligatorio | `mongodb`, `postgres`, `mysql` o `sqlserver` |
| `topicPrefix` | obligatorio | Primera parte del nombre de cada tópico |
| `credentialsSecret` | | Secret con las llaves `CK_*` |
| `include.databases` | todas | MongoDB: bases a capturar |
| `include.collections` | todas | MongoDB: colecciones, como `base.colección` |
| `include.tables` | todas | PostgreSQL, MySQL, SQL Server: tablas |
| `tls` | `true` | Exige TLS hacia la fuente |
| `snapshotMode` | `recovery.snapshotMode` | Modo de snapshot para esta fuente |
| `boundedSnapshot` | ninguno | Tabla o colección, y su campo de fecha, para un [snapshot de recuperación acotado](recovery.md#snapshot-acotado) |
| `boundedSnapshotClock` | ver enlace | SQL Server: la [tabla reloj](recovery.md#sql-server) que usa el snapshot acotado |
| `pii` | ninguna | [Política de datos personales](pii.md): tabla, campo y `drop`, `mask`, `tokenize`, `encrypt` o `shred` |
| `piiSubjects` | ninguno | Para `shred`: tabla y el campo que identifica a la persona. Ver [Cifrar y olvidar](encryption.md) |
| `piiScope` | nombre de la fuente | Para `shred`: las fuentes con el mismo ámbito comparten personas |
| `captureMode` | `change_streams_update_full` | Modo de captura de MongoDB |
| `serverId` | | MySQL: obligatorio, ID de réplica único |
| `schemaChanges` | `false` | MySQL, SQL Server: publica los eventos DDL en el tópico `<topicPrefix>` |
| `slotName`, `publicationName` | `changekeep_<name>` | PostgreSQL |
| `publicationAutocreateMode` | `filtered` | PostgreSQL |
| `trustServerCertificate` | `false` | SQL Server |
| `resources` | `resources` | Recursos de este conector |
| `extra` | `{}` | Cualquier otra propiedad, escrita tal cual. Usa el nombre completo, por ejemplo `debezium.source.max.batch.size` |

## Destino

| Llave | Por defecto | Descripción |
|---|---|---|
| `sink.type` | `pubsub` | `pubsub`, `kinesis`, `kafka` o `eventhubs` |
| `sink.credentialsSecret` | | Secret con las credenciales del destino, cuando hacen falta |
| `sink.pubsub.projectId` | | Proyecto de Google Cloud |
| `sink.pubsub.ordering` | `true` | Mantiene en orden los cambios de una misma fila |
| `sink.pubsub.address` | | Dirección del emulador, para pruebas |
| `sink.kinesis.region` | | Región de AWS |
| `sink.kinesis.endpoint` | | Endpoint propio, para pruebas |
| `sink.kafka.bootstrapServers` | | Brokers |
| `sink.kafka.producer` | `{}` | Propiedades extra del productor de Kafka |
| `sink.eventhubs.hubName` | | Event Hub que recibe todos los cambios |
| `serviceAccount.create` | `true` | Crea la cuenta de servicio de Kubernetes |
| `serviceAccount.annotations` | `{}` | Anotación de Workload Identity o IRSA |

## Confiabilidad

| Llave | Por defecto | Descripción |
|---|---|---|
| `heartbeat.intervalMs` | `10000` | Intervalo de heartbeat |
| `heartbeat.topic` | `changekeep-heartbeat` | Tópico para todos los heartbeats |
| `recovery.snapshotMode` | `when_needed` | Hace snapshot cuando no hay una posición válida |
| `recovery.boundedSnapshotMarginSeconds` | `600` | Margen que se resta a la posición guardada en un snapshot acotado |
| `storage.size` | `1Gi` | Volumen para offsets e historial de esquema |
| `storage.storageClass` | la del cluster | StorageClass |

## Datos personales

| Llave | Por defecto | Descripción |
|---|---|---|
| `pii.maskLength` | `10` | Cantidad de asteriscos que escribe `mask` |

## Observabilidad

| Llave | Por defecto | Descripción |
|---|---|---|
| `metrics.enabled` | `true` | Métricas de Prometheus en el puerto 9404 |
| `metrics.jmxExporter.download` | `true` | Descarga el agente de métricas, verificado contra un SHA-256. Se descarga una vez, desde Maven Central o su espejo de Google, y se guarda en el volumen de datos: los arranques siguientes no necesitan la red |
| `metrics.serviceMonitor.enabled` | `false` | Crea un ServiceMonitor |
| `metrics.prometheusRule.enabled` | `false` | Crea las alertas de métricas |
| `metrics.prometheusRule.maxLagSeconds` | `300` | Umbral de `ChangekeepLagHigh` |
| `metrics.prometheusRule.maxSilenceMinutes` | `60` | Umbral de `ChangekeepNoEvents` |
| `metrics.grafanaDashboard.enabled` | `false` | Dashboard de métricas para el sidecar de Grafana |
| `monitoring.bundled.enabled` | `false` | Instala un Prometheus y un Grafana pequeños que vigilan solo este release |
| `monitoring.bundled.prometheus` | | `image`, `interval` (`30s`), `retention` (`7d`), `storage.size` y `storage.storageClass` (volumen temporal si está vacío), `alertmanagers`, `resources` |
| `monitoring.bundled.grafana` | | `image`, `resources` |
| `logs.lokiRules.enabled` | `false` | Alertas de logs para Loki |
| `logs.lokiRules.format` | `configmap` | `configmap` o `prometheusRule` |
| `logs.grafanaDashboard.enabled` | `false` | Dashboard de logs |
| `logs.streamSelector` | namespace y contenedor | Selector de Loki que usan las reglas y el dashboard |
| `podAnnotations`, `podLabels` | `{}` | Metadatos extra del pod |

## Pods

| Llave | Por defecto | Descripción |
|---|---|---|
| `image.repository` | `quay.io/debezium/server` | Imagen de Debezium Server |
| `image.tag` | `appVersion` del chart | Tag de la imagen |
| `image.digest` | | Fija la imagen por digest |
| `javaOpts` | ver `values.yaml` | Opciones de la JVM, incluido el heap |
| `resources` | ver `values.yaml` | Recursos por defecto de cada conector |
| `pii.kms.provider` | ninguno | `vault`, `aws`, `azure` o `gcp`: las llaves del Secret van envueltas por ese servicio. Ver [Cifrar y olvidar](encryption.md) |
| `pii.kms.vault` | | `address`, `key`, `role`, y opcionalmente `mount` (`transit`), `auth` (`kubernetes` o `token`), `authMount`, y `ca` (`secret` o `configMap`, y `key`) para una autoridad certificadora privada |
| `pii.kms.aws` | | `region`, y opcionalmente `endpoint` |
| `pii.kms.gcp` | | `key`, el nombre completo de la llave |
| `pii.kms.azure` | | `vaultUrl`, `key`, y opcionalmente `version` cuando la llave envuelta no lleva su identificador de llave |
| `pii.keyStore.table` | `changekeep_keys` | Tabla del almacén de llaves que usa `shred` |
| `pii.keyStore.cacheSeconds` | `60` | Cuánto recuerda el conector la llave de una persona antes de volver a consultar el almacén |
| `pii.transform.resources` | 100m, 256Mi, límite 512Mi | Recursos del init container que compila las transformaciones |
| `configInit.resources` | pequeños | Recursos del init container que prepara la configuración |
| `networkPolicy.enabled` | `false` | Restringe el tráfico |
| `networkPolicy.metricsFrom` | `[]` | Pares autorizados a leer las métricas |
| `networkPolicy.egress` | `[]` | Reglas de salida permitidas |
| `podSecurityContext`, `securityContext` | endurecidos | Contextos de seguridad |
| `nodeSelector`, `tolerations`, `affinity` | | Ubicación de los pods |
