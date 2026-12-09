<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/img/changekeep-dark.svg">
    <img src="docs/img/changekeep-light.svg" alt="Changekeep" height="56">
  </picture>
</p>

# Changekeep

**English** · [Español](README.es.md)

**Gapless change data capture from any database to the cloud.**

Changekeep is a Helm chart that runs [Debezium Server](https://debezium.io/documentation/reference/stable/operations/debezium-server.html) the way it should run in production: one connector per source, offsets that survive restarts, heartbeats that keep quiet tables moving, automatic recovery, and monitoring included.

**Documentation: [jportal93.github.io/changekeep](https://jportal93.github.io/changekeep/)**

![Architecture](docs/img/architecture.gif)

## Why

Moving data from operational databases to a data lake with nightly batch jobs means stale reports, load on production, and lost deletes. Change data capture fixes that: it reads the database's own change log and publishes every insert, update and delete within seconds.

Running Debezium is easy. Running it without silently losing data is not. Changekeep packages the defaults that matter:

| Problem | What Changekeep does |
|---|---|
| Restarts lose data when the offset is not persisted | Offsets and schema history live on a persistent volume, never deleted on start |
| Quiet tables freeze the offset until the log rotates away | Heartbeats every 10 s, routed to their own topic with `RegexRouter` |
| The saved position is gone after a long outage | `snapshot.mode=when_needed` rebuilds the connector instead of crashing |
| Nobody notices a stalled connector | Prometheus metrics, alerts and a Grafana dashboard out of the box |
| Credentials in config files | Credentials come from a Kubernetes Secret (works with External Secrets), Workload Identity for the sink |

See [docs/edge-cases.md](docs/edge-cases.md) for the full list of failure modes.

## Supported

| Sources | Sinks |
|---|---|
| MongoDB and MongoDB Atlas (change streams) | Google Cloud Pub/Sub |
| PostgreSQL (`pgoutput`), including managed and compatible services | AWS Kinesis |
| SQL Server (CDC) | Kafka (MSK, Confluent, Redpanda) |
| MySQL (binlog, ROW format) | Azure Event Hubs |

Sources can run anywhere the cluster can reach privately: on-prem, GCP, Azure or AWS. Per-cloud configuration and the path into each warehouse are in [docs/destinations.md](docs/destinations.md).

## Try it in two minutes

No cloud account needed: MongoDB, the Pub/Sub emulator and Changekeep's configuration on Docker Compose.

```bash
cd demo
docker compose up -d
./watch.sh
```

In another terminal, change some data and watch the events arrive:

```bash
docker compose exec mongo mongosh --quiet --eval 'db.getSiblingDB("shop").orders.insertOne({_id: 1, item: "coffee", qty: 2})'
docker compose exec mongo mongosh --quiet --eval 'db.getSiblingDB("shop").orders.updateOne({_id: 1}, {$set: {qty: 3}})'
docker compose restart changekeep
docker compose exec mongo mongosh --quiet --eval 'db.getSiblingDB("shop").orders.deleteOne({_id: 1})'
```

The delete made during the restart still arrives. Clean up with `docker compose down -v`.

## Quick start

1. Create one Secret per source with its credentials (see [examples/credentials-secret.yaml](examples/credentials-secret.yaml)):

   | Source type | Keys |
   |---|---|
   | `mongodb` | `CK_CONNECTION_STRING` |
   | `sqlserver`, `postgres`, `mysql` | `CK_HOST`, `CK_PORT`, `CK_USER`, `CK_PASSWORD`, `CK_DATABASE` |

2. Create the Pub/Sub topics: one per captured table (`<topicPrefix>.<db>.<table>`) plus the heartbeat topic (`changekeep-heartbeat`).

3. Give the Google service account `roles/pubsub.publisher` on those topics and bind it to the chart's Kubernetes service account with Workload Identity.

4. Describe your sources and install:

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

5. From Pub/Sub to BigQuery, use a [BigQuery subscription](https://cloud.google.com/pubsub/docs/bigquery) per topic.

More examples in [examples/](examples/).

## Configuration

| Key | Default | Description |
|---|---|---|
| `sources[].name` | | Unique name, used for the StatefulSet |
| `sources[].type` | | `mongodb`, `sqlserver`, `postgres` or `mysql` |
| `sources[].topicPrefix` | | Prefix for the topic names |
| `sources[].credentialsSecret` | | Secret with the `CK_*` keys |
| `sources[].include.collections` / `.tables` / `.databases` | | What to capture |
| `sources[].tls` | `true` | Require TLS to the source |
| `sources[].snapshotMode` | `recovery.snapshotMode` | Override the snapshot mode for one source |
| `sources[].serverId` | | Required for MySQL |
| `sources[].boundedSnapshot` | none | Table or collection, and its date field, so a recovery snapshot reads only what changed since the saved position. See [docs/recovery.md](docs/recovery.md) |
| `sources[].pii` | none | Personal data policy: `drop`, `mask` or `tokenize` per field. See [docs/pii.md](docs/pii.md) |
| `sources[].schemaChanges` | `false` | MySQL and SQL Server: also publish DDL events to the `<topicPrefix>` topic |
| `sources[].extra` | `{}` | Any extra `debezium.*` property |
| `sources[].resources` | `resources` | Per-source resources |
| `sink.type` | `pubsub` | `pubsub`, `kinesis`, `kafka` or `eventhubs` |
| `sink.credentialsSecret` | | Secret with sink credentials, when the sink needs them |
| `sink.pubsub.projectId` | | Google Cloud project |
| `sink.kinesis.region` | | AWS region |
| `sink.kafka.bootstrapServers` / `.producer` | | Brokers and extra producer properties |
| `sink.eventhubs.hubName` | | Event Hub that receives all changes |
| `heartbeat.intervalMs` | `10000` | Heartbeat interval |
| `heartbeat.topic` | `changekeep-heartbeat` | Topic that receives all heartbeats |
| `recovery.snapshotMode` | `when_needed` | Snapshot only when there is no valid offset |
| `storage.size` | `1Gi` | Volume for offsets and schema history |
| `image.digest` | | Pin the Debezium Server image by digest |
| `metrics.enabled` | `true` | JMX exporter on port 9404 |
| `metrics.jmxExporter.download` | `true` | Download the agent at start, checked against a SHA-256. Set to `false` with an image that includes it |
| `metrics.serviceMonitor.enabled` | `false` | Create a ServiceMonitor |
| `metrics.prometheusRule.enabled` | `false` | Create alert rules |
| `metrics.grafanaDashboard.enabled` | `false` | Create the dashboard ConfigMap for the Grafana sidecar |
| `monitoring.bundled.enabled` | `false` | Install a small Prometheus and Grafana that watch only this release |
| `logs.lokiRules.enabled` | `false` | Create log alert rules for Loki |
| `logs.grafanaDashboard.enabled` | `false` | Create the logs dashboard (Loki) |
| `podAnnotations` / `podLabels` | `{}` | Extra pod metadata, for example for log collectors |
| `networkPolicy.enabled` | `false` | Restrict ingress to the metrics port, optional egress rules |

## Alerts

| Alert | Fires when |
|---|---|
| `ChangekeepLagHigh` | The connector is more than `maxLagSeconds` behind its source for 10 minutes |
| `ChangekeepNoEvents` | No change captured for `maxSilenceMinutes` |
| `ChangekeepNotStreaming` | The connector lost its source connection and did not recover |
| `ChangekeepSnapshotRunning` | A snapshot runs for more than 15 minutes |

Log alerts for Loki (offset not saved, position lost, snapshot ran, sink rejections) and how to connect Datadog, Elastic, Cloud Logging, Azure Monitor or CloudWatch are in [docs/observability.md](docs/observability.md).

## Testing

`test/e2e/run.py` starts a dedicated local minikube cluster, installs the chart against a local database and a local queue, writes 400 rows while deleting the connector pod, and checks that all 400 changes arrive (scenario `restart`). Nothing leaves your machine.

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

| Source | Sink | Result |
|---|---|---|
| MongoDB | Pub/Sub (emulator) | 400 of 400, no duplicates |
| MongoDB | Kafka (Redpanda) | 400 of 400, no duplicates |
| MongoDB | Kinesis (LocalStack) | 400 of 400, no duplicates |
| PostgreSQL | Pub/Sub (emulator) | 400 of 400, 5 duplicates |
| PostgreSQL | Kafka (Redpanda) | 400 of 400, no duplicates |
| MongoDB | Event Hubs (Microsoft emulator) | 400 of 400, no duplicates |
| MySQL | Pub/Sub (emulator) | 400 of 400, no duplicates |
| SQL Server | Pub/Sub (emulator) | Not run yet |

A second scenario, `--scenario recovery`, checks the worst case: the connector is stopped, rows keep arriving, and the source discards the log position the connector had saved. On start, the connector must notice, rebuild itself with a snapshot and deliver every row.

| Source | How the position is lost | Result |
|---|---|---|
| MongoDB | The oplog is filled until the resume token falls out of it | 140 of 140 |
| PostgreSQL | The replication slot is dropped | 140 of 140 |
| MySQL | The binlog files are purged | 140 of 140 |

A third scenario, `--scenario pii`, declares a personal data policy and fails if an email, a phone or a note reaches the queue in clear, in the snapshot or in any later change. It passes on PostgreSQL, MySQL and MongoDB. Details in [docs/pii.md](docs/pii.md).

Recovery repeats the rows already delivered (50 duplicates in each run), because the snapshot reads the whole table. `--scenario bounded` checks the bounded snapshot on MongoDB, PostgreSQL and MySQL: with 2,000 older rows in the table, the recovery delivers the 140 rows and reads none of the old ones again.

Each restart run also fails if the connector did not resume from its saved offset, if the offset could not be written, or if a database credential shows up in the logs.

Delivery is at least once, so duplicates after a restart are expected: deduplicate in the destination. The SQL Server test is written but has not run yet: the SQL Server image only exists for amd64, so it needs an Intel or AMD host. It is part of the CI matrix in `.github/workflows/e2e.yaml`.

The Event Hubs and SQL Server tests use Microsoft images that require accepting their licenses: add `--accept-eventhubs-eula` or `--accept-mssql-eula`.

## Security

- Credentials come from Kubernetes Secrets and never appear in the configuration or the logs.
- TLS to every source is required by default.
- No service account keys: Workload Identity on GKE, IAM Roles for Service Accounts on EKS.
- Non-root containers, read-only root filesystem, no capabilities, optional NetworkPolicy.
- The JMX agent download is checked against a pinned SHA-256.

Defaults, what has been verified, the hardening checklist and known limitations are in [SECURITY.md](SECURITY.md).

## Roadmap

- `changekeep` CLI: generate values, check source prerequisites, create topics and subscriptions.
- Personal data protection, next steps: validation against AWS KMS, Azure Key Vault and Google Cloud KMS. Dropping, masking and tokenizing declared fields already work ([docs/pii.md](docs/pii.md)), so do field encryption with key rotation and keys wrapped by a key management service, and destroying one person's key ([docs/encryption.md](docs/encryption.md)), and a scan proposes which fields to declare ([docs/scan.md](docs/scan.md)).
- First run of the SQL Server test, and validation on the real clouds.
- Kubernetes operator.

## License

[Apache 2.0](LICENSE). Changekeep is not affiliated with the Debezium project. Debezium is a trademark of its respective owners.
