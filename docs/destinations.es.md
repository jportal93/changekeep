# Destinos

Changekeep publica cada cambio en una cola de tu nube. Desde ahí, cada nube tiene un camino administrado hacia su warehouse.

| Nube | `sink.type` | Cola | Camino al warehouse | Estado |
|---|---|---|---|---|
| Google Cloud | `pubsub` | Pub/Sub | Suscripción de BigQuery | Probado de extremo a extremo (emulador) |
| AWS | `kinesis` | Kinesis Data Streams | Firehose a S3 o Redshift, o ingesta por streaming de Redshift | Probado de extremo a extremo (LocalStack) |
| Cualquiera | `kafka` | Kafka, Amazon MSK, Confluent, Redpanda | Tus conectores de Kafka existentes | Probado de extremo a extremo (Redpanda) |
| Azure | `eventhubs` | Event Hubs | Fabric, Synapse o Data Explorer | Probado de extremo a extremo (emulador de Microsoft) |

"Probado de extremo a extremo" significa: se escriben 400 filas mientras se borra el pod del conector, y los 400 cambios aparecen en la cola. La autenticación sin llaves contra las nubes reales no se puede probar en local y no está verificada.

Hace falta un tópico o stream por tabla capturada, con el nombre `<topicPrefix>.<esquema o base>.<tabla>`, más el tópico de heartbeats. Event Hubs es la excepción: todo va a un solo hub.

## Google Cloud Pub/Sub

```yaml
sink:
  type: pubsub
  pubsub:
    projectId: my-gcp-project
serviceAccount:
  annotations:
    iam.gke.io/gcp-service-account: changekeep@my-gcp-project.iam.gserviceaccount.com
```

Autenticación: Workload Identity. La cuenta de servicio de Google necesita `roles/pubsub.publisher` sobre los tópicos.

## AWS Kinesis

```yaml
sink:
  type: kinesis
  kinesis:
    region: us-east-1
serviceAccount:
  annotations:
    eks.amazonaws.com/role-arn: arn:aws:iam::123456789012:role/changekeep
```

Autenticación: IAM Roles for Service Accounts, con `kinesis:PutRecord`, `kinesis:PutRecords` y `kinesis:DescribeStream` sobre los streams. Sin IRSA, pon `AWS_ACCESS_KEY_ID` y `AWS_SECRET_ACCESS_KEY` en el Secret indicado en `sink.credentialsSecret`.

## Kafka

```yaml
sink:
  type: kafka
  credentialsSecret: kafka-credentials
  kafka:
    bootstrapServers: broker-1.example.com:9093
    producer:
      security.protocol: SASL_SSL
      sasl.mechanism: SCRAM-SHA-512
      sasl.jaas.config: ${CK_KAFKA_SASL_JAAS_CONFIG}
```

Cualquier llave bajo `sink.kafka.producer` se pasa al productor de Kafka. Guarda los secretos en el Secret indicado en `sink.credentialsSecret` y refiérelos como `${VARIABLE}`.

Event Hubs también habla el protocolo de Kafka, así que `kafka` sirve como alternativa a `eventhubs` en Azure.

## Azure Event Hubs

```yaml
sink:
  type: eventhubs
  credentialsSecret: eventhubs-connection
  eventhubs:
    hubName: changekeep
```

El Secret debe contener `CK_EVENTHUBS_CONNECTION_STRING`. Usa la cadena de conexión a nivel de namespace:

- sin `;` al final
- sin `EntityPath=...`

Debezium agrega `;EntityPath=<hubName>` por su cuenta, así que cualquiera de las dos cosas hace que el conector falle al arrancar con `Connection string has invalid key value pair`.

Event Hubs limita las partition keys a 128 caracteres y las llaves de mensaje de Debezium son más largas. Changekeep aplica SHA-256 a la llave (`hashmessagekeyfunction=sha256`), lo que mantiene todos los cambios de una fila en la misma partición y en orden.

## Fuentes en servicios administrados

| Servicio | Usa `type` | Notas |
|---|---|---|
| MongoDB Atlas | `mongodb` | Conecta por Private Service Connect o PrivateLink |
| Amazon RDS / Aurora PostgreSQL, Cloud SQL, Azure Database for PostgreSQL | `postgres` | Habilita la replicación lógica en el grupo de parámetros o los flags |
| AlloyDB | `postgres` | Compatible con PostgreSQL; habilita el flag `alloydb.logical_decoding`. Aún sin probar |
| Amazon RDS / Azure SQL / Cloud SQL para SQL Server | `sqlserver` | CDC debe habilitarse por base y por tabla |
| Amazon RDS / Aurora MySQL, Cloud SQL para MySQL | `mysql` | Binlog en formato `ROW` con retención suficiente |
