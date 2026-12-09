# Observabilidad

Changekeep no trae una integración por proveedor. Emite señales estándar que cualquier sistema de monitoreo puede leer, y agrega plantillas opcionales encima.

| Señal | Formato | Dónde |
|---|---|---|
| Logs | JSON en stdout | Cada pod de conector, contenedor `debezium` |
| Métricas | Prometheus | Puerto `9404`, ruta `/metrics` |

Cada pod lleva las etiquetas `changekeep.io/source` y `changekeep.io/source-type`, así cualquier recolector puede filtrar por conector.

## Conectar tu stack

| Sistema | Logs | Métricas |
|---|---|---|
| Grafana Loki + Prometheus | Los recolecta Alloy, Promtail o Fluent Bit sin configuración extra | `metrics.serviceMonitor.enabled=true` |
| Google Cloud | Cloud Logging los recolecta en GKE. Filtro: `resource.labels.container_name="debezium" jsonPayload.level="ERROR"` | Managed Service for Prometheus con un `PodMonitoring` sobre el puerto `metrics` |
| Datadog | Anotaciones de autodiscovery, ver [examples/datadog.yaml](https://github.com/jportal93/changekeep/blob/main/examples/datadog.yaml) | El mismo archivo, check de OpenMetrics |
| Elastic / OpenSearch | Autodiscover de Filebeat o Elastic Agent, con decodificación de JSON | Integración de Prometheus sobre el puerto `9404` |
| Azure Monitor | Container Insights: `ContainerLogV2 \| where ContainerName == "debezium"` | Prometheus administrado de Azure Monitor |
| Amazon CloudWatch | Container Insights o Fluent Bit: `filter kubernetes.container_name = "debezium"` | Agente de CloudWatch con scraping de Prometheus |

Usa `podAnnotations` y `podLabels` para lo que tu recolector necesite.

## Plantillas

| Plantilla | Valor |
|---|---|
| Dashboard de métricas (Grafana) | `metrics.grafanaDashboard.enabled` |
| Alertas de métricas (PrometheusRule) | `metrics.prometheusRule.enabled` |
| Dashboard de logs (Grafana + Loki) | `logs.grafanaDashboard.enabled` |
| Alertas de logs (ruler de Loki) | `logs.lokiRules.enabled` |

Las alertas de logs se pueden generar en dos formatos con `logs.lokiRules.format`:

- `configmap`: un archivo de reglas para el sidecar del ruler de Loki. Pon en `logs.lokiRules.labels` la etiqueta que observa tu sidecar, y `logs.lokiRules.annotations` si tu tenant necesita un directorio destino.
- `prometheusRule`: un objeto `PrometheusRule` para `loki.rules.kubernetes` de Alloy.

Las consultas seleccionan `{namespace="<namespace del release>", container="debezium"}`. Cámbialo con `logs.streamSelector` si tu recolector usa otras etiquetas.

## Alertas de métricas

| Alerta | Se dispara cuando |
|---|---|
| `ChangekeepLagHigh` | El conector lleva más de `maxLagSeconds` de atraso respecto a su fuente durante 10 minutos |
| `ChangekeepNoEvents` | No se capturó ningún cambio en `maxSilenceMinutes` |
| `ChangekeepNotStreaming` | El conector perdió la conexión con su fuente y no se recuperó |
| `ChangekeepSnapshotRunning` | Un snapshot lleva más de 15 minutos corriendo |

## Qué vigilar en los logs

Las métricas te dicen que un conector va lento. Los logs te dicen que está por perder datos.

| Evento | Significado | Alerta | Estado |
|---|---|---|---|
| `Flush of the offsets failed` | El offset no se está guardando. El próximo reinicio pierde o repite cambios | `ChangekeepOffsetNotSaved` | Verificado en 3.7.1 |
| `Connection string has invalid key value pair` | Event Hubs: la cadena de conexión termina en `;` o incluye `EntityPath` | El conector no arranca | Verificado en 3.7.1 |
| `Snapshot ended with SnapshotResult [status=COMPLETED` | Corrió un snapshot: el conector no tenía un offset válido | `ChangekeepSnapshotRan` | Verificado en 3.7.1 (MongoDB) |
| `Last recorded offset is no longer available on the server`, `ChangeStreamHistoryLost` | La posición guardada ya no está en el log de la fuente. Con `when_needed` sigue un snapshot | `ChangekeepPositionLost` | Verificado en 3.7.1 (MongoDB, PostgreSQL, MySQL) |
| `PERMISSION_DENIED`, `NOT_FOUND`, `INVALID_ARGUMENT` a nivel de error | El destino rechaza mensajes: permisos, tópico faltante o mensaje demasiado grande | `ChangekeepSinkRejected` | `NOT_FOUND: Topic not found` verificado en 3.7.1 (Pub/Sub) |
| `replication slot ... does not exist` | Se borró el slot de PostgreSQL | `ChangekeepReplicationSlotMissing` | Por verificar |
| Muchos errores en 10 minutos | Algo falla de forma intermitente | `ChangekeepErrorBurst` | Verificado en 3.7.1 |

Debezium cambia sus mensajes de log entre versiones. Los patrones marcados "por verificar" vienen del código y la documentación de Debezium y todavía no se han reproducido en una prueba.

Espera `ChangekeepSnapshotRan` una vez por fuente en la primera instalación.

Las fuentes que tokenizan datos personales no imprimen las líneas de avance del conector (`records sent`): ver [Datos personales](pii.md#la-sal).
