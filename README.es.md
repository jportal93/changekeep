<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/img/changekeep-dark.svg">
    <img src="docs/img/changekeep-light.svg" alt="Changekeep" height="56">
  </picture>
</p>

# Changekeep

[English](README.md) · **Español**

**Captura de cambios sin huecos, desde cualquier base de datos a la nube.**

Changekeep es un chart de Helm que ejecuta [Debezium Server](https://debezium.io/documentation/reference/stable/operations/debezium-server.html) como debe correr en producción: un conector por fuente, offsets que sobreviven a los reinicios, heartbeats que mantienen en movimiento las tablas con poca actividad, recuperación automática y monitoreo incluido.

**Documentación: [jportal93.github.io/changekeep/es](https://jportal93.github.io/changekeep/es/)**

![Arquitectura](docs/img/architecture-es.gif)

## Por qué

Mover datos desde las bases operacionales a un data lake con cargas batch nocturnas significa reportes atrasados, carga sobre producción y deletes que se pierden. La captura de cambios (CDC) lo resuelve: lee el log de cambios de la propia base y publica cada insert, update y delete en segundos.

Correr Debezium es fácil. Correrlo sin perder datos en silencio, no. Changekeep trae resuelto lo que importa:

| Problema | Qué hace Changekeep |
|---|---|
| Los reinicios pierden datos si el offset no se guarda | Offsets e historial de esquema en un volumen persistente, que nunca se borra al arrancar |
| Las tablas con poca actividad congelan el offset hasta que el log rota | Heartbeats cada 10 s, enviados a un tópico propio con `RegexRouter` |
| Tras una caída larga, la posición guardada ya no existe | `snapshot.mode=when_needed` reconstruye el conector en vez de fallar |
| Nadie se entera de que un conector se detuvo | Métricas de Prometheus, alertas y un dashboard de Grafana incluidos |
| Credenciales en archivos de configuración | Credenciales desde un Secret de Kubernetes (compatible con External Secrets) y Workload Identity para el destino |

La lista completa de casos de borde está en [docs/edge-cases.md](docs/edge-cases.es.md).

## Compatibilidad

| Fuentes | Destinos |
|---|---|
| MongoDB y MongoDB Atlas (change streams) | Google Cloud Pub/Sub |
| PostgreSQL (`pgoutput`), incluidos los servicios administrados y compatibles | AWS Kinesis |
| SQL Server (CDC) | Kafka (MSK, Confluent, Redpanda) |
| MySQL (binlog en formato ROW) | Azure Event Hubs |

Las fuentes pueden estar en cualquier lugar al que el cluster llegue por red privada: on-prem, GCP, Azure o AWS. La configuración por nube y el camino hacia cada almacén de datos están en [docs/destinations.md](docs/destinations.es.md).

## Pruébalo en dos minutos

No necesitas una cuenta en la nube: MongoDB, el emulador de Pub/Sub y la configuración de Changekeep sobre Docker Compose.

```bash
cd demo
docker compose up -d
./watch.sh
```

En otra terminal, cambia algunos datos y mira llegar los eventos:

```bash
docker compose exec mongo mongosh --quiet --eval 'db.getSiblingDB("shop").orders.insertOne({_id: 1, item: "coffee", qty: 2})'
docker compose exec mongo mongosh --quiet --eval 'db.getSiblingDB("shop").orders.updateOne({_id: 1}, {$set: {qty: 3}})'
docker compose restart changekeep
docker compose exec mongo mongosh --quiet --eval 'db.getSiblingDB("shop").orders.deleteOne({_id: 1})'
```

El delete hecho durante el reinicio llega igual. Para limpiar: `docker compose down -v`.

## Inicio rápido

1. Crea un Secret por fuente con sus credenciales (ver [examples/credentials-secret.yaml](examples/credentials-secret.yaml)):

   | Tipo de fuente | Llaves |
   |---|---|
   | `mongodb` | `CK_CONNECTION_STRING` |
   | `sqlserver`, `postgres`, `mysql` | `CK_HOST`, `CK_PORT`, `CK_USER`, `CK_PASSWORD`, `CK_DATABASE` |

2. Crea los tópicos de Pub/Sub: uno por tabla capturada (`<topicPrefix>.<db>.<tabla>`) más el tópico de heartbeats (`changekeep-heartbeat`).

3. Dale a la cuenta de servicio de Google el rol `roles/pubsub.publisher` sobre esos tópicos y vincúlala con la cuenta de servicio de Kubernetes del chart mediante Workload Identity.

4. Describe tus fuentes e instala:

   ```yaml
   sink:
     type: pubsub
     pubsub:
       projectId: my-gcp-project

   serviceAccount:
     annotations:
       iam.gke.io/gcp-service-account: changekeep@my-gcp-project.iam.gserviceaccount.com

   sources:
     - name: orders
       type: mongodb
       topicPrefix: orders
       credentialsSecret: orders-mongodb-cdc
       include:
         collections: [shop.orders, shop.customers]
   ```

   ```bash
   helm install changekeep ./charts/changekeep -n cdc --create-namespace -f values.yaml
   ```

5. Para llevar los datos de Pub/Sub a BigQuery, usa una [suscripción de BigQuery](https://cloud.google.com/pubsub/docs/bigquery) por tópico.

Hay más ejemplos en [examples/](examples/).

## Configuración

| Llave | Valor por defecto | Descripción |
|---|---|---|
| `sources[].name` | | Nombre único, usado para el StatefulSet |
| `sources[].type` | | `mongodb`, `sqlserver`, `postgres` o `mysql` |
| `sources[].topicPrefix` | | Prefijo de los nombres de tópico |
| `sources[].credentialsSecret` | | Secret con las llaves `CK_*` |
| `sources[].include.collections` / `.tables` / `.databases` | | Qué capturar |
| `sources[].tls` | `true` | Exige TLS hacia la fuente |
| `sources[].snapshotMode` | `recovery.snapshotMode` | Cambia el modo de snapshot para una fuente |
| `sources[].serverId` | | Obligatorio para MySQL |
| `sources[].boundedSnapshot` | ninguno | Tabla o colección, y su campo de fecha, para que un snapshot de recuperación lea solo lo que cambió desde la posición guardada. Ver [docs/recovery.md](docs/recovery.es.md) |
| `sources[].pii` | ninguna | Política de datos personales: `drop`, `mask` o `tokenize` por campo. Ver [docs/pii.md](docs/pii.es.md) |
| `sources[].schemaChanges` | `false` | MySQL y SQL Server: publica también los cambios de esquema (DDL) en el tópico `<topicPrefix>` |
| `sources[].extra` | `{}` | Cualquier propiedad `debezium.*` adicional |
| `sources[].resources` | `resources` | Recursos por fuente |
| `sink.type` | `pubsub` | `pubsub`, `kinesis`, `kafka` o `eventhubs` |
| `sink.credentialsSecret` | | Secret con las credenciales del destino, cuando las necesita |
| `sink.pubsub.projectId` | | Proyecto de Google Cloud |
| `sink.kinesis.region` | | Región de AWS |
| `sink.kafka.bootstrapServers` / `.producer` | | Brokers y propiedades adicionales del productor |
| `sink.eventhubs.hubName` | | Event Hub que recibe todos los cambios |
| `heartbeat.intervalMs` | `10000` | Intervalo de los heartbeats |
| `heartbeat.topic` | `changekeep-heartbeat` | Tópico que recibe todos los heartbeats |
| `recovery.snapshotMode` | `when_needed` | Hace snapshot solo si no hay un offset válido |
| `storage.size` | `1Gi` | Volumen para offsets e historial de esquema |
| `image.digest` | | Fija la imagen de Debezium Server por digest |
| `metrics.enabled` | `true` | Exportador JMX en el puerto 9404 |
| `metrics.jmxExporter.download` | `true` | Descarga el agente al arrancar y verifica su SHA-256. Ponlo en `false` con una imagen que ya lo incluya |
| `metrics.serviceMonitor.enabled` | `false` | Crea un ServiceMonitor |
| `metrics.prometheusRule.enabled` | `false` | Crea las reglas de alerta |
| `metrics.grafanaDashboard.enabled` | `false` | Crea el ConfigMap del dashboard para el sidecar de Grafana |
| `monitoring.bundled.enabled` | `false` | Instala un Prometheus y un Grafana pequeños que vigilan solo este release |
| `logs.lokiRules.enabled` | `false` | Crea las reglas de alerta por logs para Loki |
| `logs.grafanaDashboard.enabled` | `false` | Crea el dashboard de logs (Loki) |
| `podAnnotations` / `podLabels` | `{}` | Metadatos adicionales del pod, por ejemplo para recolectores de logs |
| `networkPolicy.enabled` | `false` | Restringe el acceso al puerto de métricas, con reglas de salida opcionales |

## Alertas

| Alerta | Se dispara cuando |
|---|---|
| `ChangekeepLagHigh` | El conector lleva 10 minutos con más de `maxLagSeconds` de atraso respecto a la fuente |
| `ChangekeepNoEvents` | No captura ningún cambio durante `maxSilenceMinutes` |
| `ChangekeepNotStreaming` | El conector perdió la conexión con la fuente y no se recuperó |
| `ChangekeepSnapshotRunning` | Un snapshot dura más de 15 minutos |

Las alertas por logs para Loki (offset sin guardar, posición perdida, snapshot ejecutado, rechazos del destino) y la forma de conectar Datadog, Elastic, Cloud Logging, Azure Monitor o CloudWatch están en [docs/observability.md](docs/observability.es.md).

## Pruebas

`test/e2e/run.py` levanta un cluster local de minikube dedicado, instala el chart contra una base y una cola locales, escribe 400 filas mientras borra el pod del conector y comprueba que lleguen los 400 cambios (escenario `restart`). Nada sale de tu equipo.

```bash
./test/e2e/run.py --source mongodb --sink pubsub
./test/e2e/run.py --source postgres --sink kafka
./test/e2e/run.py --source mysql --sink pubsub --scenario recovery
./test/e2e/run.py --source mongodb --sink pubsub --scenario bounded
./test/e2e/run.py --source mongodb --sink pubsub --scenario tls
./test/e2e/run.py --source postgres --sink pubsub --scenario pii
./test/e2e/run.py --source mongodb --sink pubsub --network-policy
./test/e2e/run.py all
./test/e2e/run.py down
```

| Fuente | Destino | Resultado |
|---|---|---|
| MongoDB | Pub/Sub (emulador) | 400 de 400, sin duplicados |
| MongoDB | Kafka (Redpanda) | 400 de 400, sin duplicados |
| MongoDB | Kinesis (LocalStack) | 400 de 400, sin duplicados |
| PostgreSQL | Pub/Sub (emulador) | 400 de 400, 5 duplicados |
| PostgreSQL | Kafka (Redpanda) | 400 de 400, sin duplicados |
| MongoDB | Event Hubs (emulador de Microsoft) | 400 de 400, sin duplicados |
| MySQL | Pub/Sub (emulador) | 400 de 400, sin duplicados |
| SQL Server | Pub/Sub (emulador) | Aún sin ejecutar |

Un segundo escenario, `--scenario recovery`, comprueba el peor caso: el conector está detenido, siguen llegando filas y la base descarta la posición del log que el conector había guardado. Al arrancar, el conector debe notarlo, reconstruirse con un snapshot y entregar todas las filas.

| Fuente | Cómo se pierde la posición | Resultado |
|---|---|---|
| MongoDB | Se llena el oplog hasta que el resume token queda fuera | 140 de 140 |
| PostgreSQL | Se borra el replication slot | 140 de 140 |
| MySQL | Se purgan los archivos de binlog | 140 de 140 |

Un tercer escenario, `--scenario pii`, declara una política de datos personales y falla si un correo, un teléfono o una nota llega en claro a la cola, en el snapshot o en cualquier cambio posterior. Pasa en PostgreSQL, MySQL y MongoDB. Detalles en [docs/pii.md](docs/pii.es.md).

La recuperación repite las filas ya entregadas (50 duplicados en cada prueba), porque el snapshot lee la tabla completa. `--scenario bounded` comprueba el snapshot acotado en MongoDB, PostgreSQL y MySQL: con 2000 filas más antiguas en la tabla, la recuperación entrega las 140 filas y no vuelve a leer ninguna de las antiguas.

Cada prueba de reinicio también falla si el conector no retoma desde su offset guardado, si el offset no se pudo escribir o si una credencial de la base aparece en los logs.

La entrega es "al menos una vez", así que los duplicados tras un reinicio son esperables: hay que deduplicar en el destino. La prueba de SQL Server está escrita, pero aún no se ha ejecutado: la imagen de SQL Server solo existe para amd64, así que necesita un equipo Intel o AMD. Forma parte de la matriz de CI en `.github/workflows/e2e.yaml`.

Las pruebas de Event Hubs y de SQL Server usan imágenes de Microsoft que exigen aceptar sus licencias: agrega `--accept-eventhubs-eula` o `--accept-mssql-eula`.

## Seguridad

- Las credenciales vienen de Secrets de Kubernetes y nunca aparecen en la configuración ni en los logs.
- TLS hacia cada fuente es obligatorio por defecto.
- Sin llaves de cuentas de servicio: Workload Identity en GKE e IAM Roles for Service Accounts en EKS.
- Contenedores sin root, con sistema de archivos de solo lectura, sin capabilities y con NetworkPolicy opcional.
- La descarga del agente JMX se verifica contra un SHA-256 fijo.

Los valores por defecto, lo que está verificado, la lista de endurecimiento y las limitaciones conocidas están en [SECURITY.md](SECURITY.md) (en inglés).

## Hoja de ruta

- CLI `changekeep`: genera los valores, revisa los requisitos de cada fuente y crea tópicos y suscripciones.
- Protección de datos personales, próximos pasos: validación contra AWS KMS, Azure Key Vault y Google Cloud KMS. Ya funciona eliminar, enmascarar y tokenizar los campos declarados ([docs/pii.md](docs/pii.es.md)), también cifrar campos con rotación de llaves y llaves envueltas por un servicio de gestión de llaves, y destruir la llave de una persona ([docs/encryption.md](docs/encryption.es.md)), y un escaneo propone qué campos declarar ([docs/scan.md](docs/scan.es.md)).
- Primera ejecución de la prueba de SQL Server y validación en las nubes reales.
- Operador de Kubernetes.

## Licencia

[Apache 2.0](LICENSE). Changekeep no está afiliado al proyecto Debezium. Debezium es una marca de sus respectivos dueños.
