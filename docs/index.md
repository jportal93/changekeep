# Changekeep

**Gapless change data capture from any database to the cloud.**

Changekeep is a Helm chart that runs [Debezium Server](https://debezium.io/documentation/reference/stable/operations/debezium-server.html) the way it should run in production: one connector per source, offsets that survive restarts, heartbeats that keep quiet tables moving, automatic recovery, and monitoring included.

![Architecture](img/architecture.gif)

## The problem

Moving data from operational databases to a data lake with nightly batch jobs means stale reports, load on production, and lost deletes. Change data capture fixes that: it reads the database's own change log and publishes every insert, update and delete within seconds.

Running Debezium is easy. Running it without silently losing data is not. Changekeep packages the defaults that matter:

| Problem | What Changekeep does |
|---|---|
| Restarts lose data when the offset is not persisted | Offsets and schema history live on a persistent volume, never deleted on start |
| Quiet tables freeze the offset until the log rotates away | Heartbeats every 10 s, routed to their own topic |
| The saved position is gone after a long outage | The connector rebuilds itself with a snapshot instead of crashing |
| That snapshot reloads whole collections | A bounded snapshot reads only what changed since the saved position (MongoDB, PostgreSQL, MySQL) |
| Personal data is copied to the data lake | Declared fields are dropped, masked or tokenized before they leave the connector |
| Nobody notices a stalled connector | Prometheus metrics, alerts and Grafana dashboards included |
| Credentials in config files | Credentials come from Kubernetes Secrets; keyless authentication to the cloud where it exists |

## What is supported

| Sources | Destinations |
|---|---|
| [MongoDB and MongoDB Atlas](sources/mongodb.md) | [Google Cloud Pub/Sub](destinations.md#google-cloud-pubsub) |
| [PostgreSQL](sources/postgres.md), including managed and compatible services | [AWS Kinesis](destinations.md#aws-kinesis) |
| [MySQL](sources/mysql.md) | [Kafka](destinations.md#kafka) (MSK, Confluent, Redpanda) |
| [SQL Server](sources/sqlserver.md) | [Azure Event Hubs](destinations.md#azure-event-hubs) |

Sources can run anywhere the cluster can reach privately: on-premises, Google Cloud, Azure or AWS.

## How far it has been tested

Everything below runs on a local Kubernetes cluster against real databases and emulated queues. See [Testing](testing.md) for the method and the full results.

| What | Status |
|---|---|
| No change lost when the connector pod is deleted while rows are written | Passes on MongoDB, PostgreSQL and MySQL, and on all four destinations |
| Self-recovery when the source discards the saved log position | Passes on MongoDB, PostgreSQL and MySQL |
| Bounded recovery snapshot | Passes on MongoDB, PostgreSQL and MySQL |
| Personal data never reaches the queue in clear | Passes on MongoDB, PostgreSQL and MySQL |
| TLS refusal, NetworkPolicy enforcement, no credentials in logs | Pass |
| SQL Server | Written, not run yet |
| Keyless authentication on the real clouds | Not verified yet |
| Load and performance | [Measured on a laptop](performance.md) with PostgreSQL and MongoDB. Not measured in a cloud |

## Where to go next

- [Try it locally](getting-started.md) in two minutes, with Docker Compose and no cloud account.
- [Install on a cluster](install.md).
- Read the [edge cases](edge-cases.md): the ways change data capture loses data quietly.
