# Configuration

Every value of the chart. Defaults are in [`charts/changekeep/values.yaml`](https://github.com/jportal93/changekeep/blob/main/charts/changekeep/values.yaml), and complete examples in [`examples/`](https://github.com/jportal93/changekeep/tree/main/examples).

## Sources

`sources` is a list. Each entry becomes one connector.

| Key | Default | Description |
|---|---|---|
| `name` | required | Unique name. Used for the StatefulSet and, on PostgreSQL, the slot and publication |
| `type` | required | `mongodb`, `postgres`, `mysql` or `sqlserver` |
| `topicPrefix` | required | First part of every topic name |
| `credentialsSecret` | | Secret with the `CK_*` keys |
| `include.databases` | all | MongoDB: databases to capture |
| `include.collections` | all | MongoDB: collections, as `database.collection` |
| `include.tables` | all | PostgreSQL, MySQL, SQL Server: tables |
| `tls` | `true` | Require TLS to the source |
| `snapshotMode` | `recovery.snapshotMode` | Snapshot mode for this source |
| `boundedSnapshot` | none | Table or collection, and its date field, for a [bounded recovery snapshot](recovery.md#bounded-snapshot) |
| `boundedSnapshotClock` | see link | SQL Server: the [clock table](recovery.md#sql-server) used by the bounded snapshot |
| `pii` | none | [Personal data policy](pii.md): table, field and `drop`, `mask`, `tokenize`, `encrypt` or `shred` |
| `piiSubjects` | none | For `shred`: table and the field that identifies the person. See [Encrypt and forget](encryption.md) |
| `piiScope` | source name | For `shred`: sources with the same scope share people |
| `captureMode` | `change_streams_update_full` | MongoDB capture mode |
| `serverId` | | MySQL: required, unique replica ID |
| `schemaChanges` | `false` | MySQL, SQL Server: publish DDL events to the `<topicPrefix>` topic |
| `slotName`, `publicationName` | `changekeep_<name>` | PostgreSQL |
| `publicationAutocreateMode` | `filtered` | PostgreSQL |
| `trustServerCertificate` | `false` | SQL Server |
| `resources` | `resources` | Resources for this connector |
| `extra` | `{}` | Any other property, written as is. Use the full name, for example `debezium.source.max.batch.size` |

## Destination

| Key | Default | Description |
|---|---|---|
| `sink.type` | `pubsub` | `pubsub`, `kinesis`, `kafka` or `eventhubs` |
| `sink.credentialsSecret` | | Secret with destination credentials, when needed |
| `sink.pubsub.projectId` | | Google Cloud project |
| `sink.pubsub.ordering` | `true` | Keep the changes of one row in order |
| `sink.pubsub.address` | | Emulator address, for tests |
| `sink.kinesis.region` | | AWS region |
| `sink.kinesis.endpoint` | | Custom endpoint, for tests |
| `sink.kafka.bootstrapServers` | | Brokers |
| `sink.kafka.producer` | `{}` | Extra Kafka producer properties |
| `sink.eventhubs.hubName` | | Event Hub that receives all changes |
| `serviceAccount.create` | `true` | Create the Kubernetes service account |
| `serviceAccount.annotations` | `{}` | Workload Identity or IRSA annotation |

## Reliability

| Key | Default | Description |
|---|---|---|
| `heartbeat.intervalMs` | `10000` | Heartbeat interval |
| `heartbeat.topic` | `changekeep-heartbeat` | Topic for all heartbeats |
| `recovery.snapshotMode` | `when_needed` | Snapshot when there is no valid position |
| `recovery.boundedSnapshotMarginSeconds` | `600` | Margin subtracted from the saved position in a bounded snapshot |
| `storage.size` | `1Gi` | Volume for offsets and schema history |
| `storage.storageClass` | cluster default | StorageClass |

## Personal data

| Key | Default | Description |
|---|---|---|
| `pii.maskLength` | `10` | Number of asterisks written by `mask` |

## Observability

| Key | Default | Description |
|---|---|---|
| `metrics.enabled` | `true` | Prometheus metrics on port 9404 |
| `metrics.jmxExporter.download` | `true` | Download the metrics agent, checked against a SHA-256. It is downloaded once, from Maven Central or its Google mirror, and kept on the data volume: later starts do not need the network |
| `metrics.serviceMonitor.enabled` | `false` | Create a ServiceMonitor |
| `metrics.prometheusRule.enabled` | `false` | Create metric alerts |
| `metrics.prometheusRule.maxLagSeconds` | `300` | Threshold for `ChangekeepLagHigh` |
| `metrics.prometheusRule.maxSilenceMinutes` | `60` | Threshold for `ChangekeepNoEvents` |
| `metrics.grafanaDashboard.enabled` | `false` | Metrics dashboard for the Grafana sidecar |
| `monitoring.bundled.enabled` | `false` | Install a small Prometheus and Grafana that watch only this release |
| `monitoring.bundled.prometheus` | | `image`, `interval` (`30s`), `retention` (`7d`), `storage.size` and `storage.storageClass` (temporary volume when empty), `alertmanagers`, `resources` |
| `monitoring.bundled.grafana` | | `image`, `resources` |
| `logs.lokiRules.enabled` | `false` | Log alerts for Loki |
| `logs.lokiRules.format` | `configmap` | `configmap` or `prometheusRule` |
| `logs.grafanaDashboard.enabled` | `false` | Logs dashboard |
| `logs.streamSelector` | namespace and container | Loki selector used by rules and dashboard |
| `podAnnotations`, `podLabels` | `{}` | Extra pod metadata |

## Pods

| Key | Default | Description |
|---|---|---|
| `image.repository` | `quay.io/debezium/server` | Debezium Server image |
| `image.tag` | chart `appVersion` | Image tag |
| `image.digest` | | Pin the image by digest |
| `javaOpts` | see `values.yaml` | JVM options, including the heap |
| `resources` | see `values.yaml` | Default resources for every connector |
| `pii.kms.provider` | none | `vault`, `aws`, `azure` or `gcp`: the keys in the Secret are wrapped by that service. See [Encrypt and forget](encryption.md) |
| `pii.kms.vault` | | `address`, `key`, `role`, and optionally `mount` (`transit`), `auth` (`kubernetes` or `token`), `authMount`, and `ca` (`secret` or `configMap`, and `key`) for a private certificate authority |
| `pii.kms.aws` | | `region`, and optionally `endpoint` |
| `pii.kms.gcp` | | `key`, the full name of the key |
| `pii.kms.azure` | | `vaultUrl`, `key`, and optionally `version` when the wrapped key does not carry its key id |
| `pii.keyStore.table` | `changekeep_keys` | Table of the key store used by `shred` |
| `pii.keyStore.cacheSeconds` | `60` | How long the connector remembers a person's key before asking the store again |
| `pii.transform.resources` | 100m, 256Mi, limit 512Mi | Resources of the init container that compiles the transforms |
| `configInit.resources` | small | Resources of the init container that prepares the configuration |
| `networkPolicy.enabled` | `false` | Restrict traffic |
| `networkPolicy.metricsFrom` | `[]` | Peers allowed to scrape metrics |
| `networkPolicy.egress` | `[]` | Allowed outbound rules |
| `podSecurityContext`, `securityContext` | hardened | Security contexts |
| `nodeSelector`, `tolerations`, `affinity` | | Scheduling |
