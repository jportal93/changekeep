# Destinations

Changekeep publishes every change to a queue in your cloud. From there, each cloud has a managed path into its warehouse.

| Cloud | `sink.type` | Queue | Path to the warehouse | Status |
|---|---|---|---|---|
| Google Cloud | `pubsub` | Pub/Sub | BigQuery subscription | Tested end to end (emulator) |
| AWS | `kinesis` | Kinesis Data Streams | Firehose to S3 or Redshift, or Redshift streaming ingestion | Tested end to end (LocalStack) |
| Any | `kafka` | Kafka, Amazon MSK, Confluent, Redpanda | Your existing Kafka connectors | Tested end to end (Redpanda) |
| Azure | `eventhubs` | Event Hubs | Fabric, Synapse or Data Explorer | Tested end to end (Microsoft emulator) |

"Tested end to end" means: 400 rows written while the connector pod is deleted, and all 400 changes found in the queue. Keyless authentication against the real clouds cannot be tested locally and has not been verified.

One topic or stream per captured table is needed, named `<topicPrefix>.<schema or database>.<table>`, plus the heartbeat topic. Event Hubs is the exception: everything goes to one hub.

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

Authentication: Workload Identity. The Google service account needs `roles/pubsub.publisher` on the topics.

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

Authentication: IAM Roles for Service Accounts, with `kinesis:PutRecord`, `kinesis:PutRecords` and `kinesis:DescribeStream` on the streams. Without IRSA, put `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` in the Secret named by `sink.credentialsSecret`.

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

Any key under `sink.kafka.producer` is passed to the Kafka producer. Keep secrets in the Secret named by `sink.credentialsSecret` and reference them as `${VARIABLE}`.

Event Hubs also speaks the Kafka protocol, so `kafka` works as an alternative to `eventhubs` on Azure.

## Azure Event Hubs

```yaml
sink:
  type: eventhubs
  credentialsSecret: eventhubs-connection
  eventhubs:
    hubName: changekeep
```

The Secret must contain `CK_EVENTHUBS_CONNECTION_STRING`. Use the namespace-level connection string:

- without a trailing `;`
- without `EntityPath=...`

Debezium appends `;EntityPath=<hubName>` itself, so either of those makes the connector fail at start with `Connection string has invalid key value pair`.

Event Hubs limits partition keys to 128 characters and Debezium's message keys are longer. Changekeep hashes the key with SHA-256 (`hashmessagekeyfunction=sha256`), which keeps all changes of one row in the same partition, in order.

## Sources on managed services

| Service | Use `type` | Notes |
|---|---|---|
| MongoDB Atlas | `mongodb` | Connect through Private Service Connect or PrivateLink |
| Amazon RDS / Aurora PostgreSQL, Cloud SQL, Azure Database for PostgreSQL | `postgres` | Enable logical replication in the parameter group or flags |
| AlloyDB | `postgres` | PostgreSQL compatible; enable the `alloydb.logical_decoding` flag. Not tested yet |
| Amazon RDS / Azure SQL / Cloud SQL for SQL Server | `sqlserver` | CDC must be enabled per database and table |
| Amazon RDS / Aurora MySQL, Cloud SQL for MySQL | `mysql` | Binlog in `ROW` format with enough retention |
