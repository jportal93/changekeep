# Observability

Changekeep does not ship one integration per vendor. It emits standard signals that every monitoring system can read, and adds optional templates on top.

| Signal | Format | Where |
|---|---|---|
| Logs | JSON on stdout | Every connector pod, container `debezium` |
| Metrics | Prometheus | Port `9404`, path `/metrics` |

Every pod carries the labels `changekeep.io/source` and `changekeep.io/source-type`, so any collector can filter by connector.

## Connecting your stack

| System | Logs | Metrics |
|---|---|---|
| Grafana Loki + Prometheus | Collected by Alloy, Promtail or Fluent Bit with no extra setup | `metrics.serviceMonitor.enabled=true` |
| Google Cloud | Cloud Logging collects them on GKE. Filter: `resource.labels.container_name="debezium" jsonPayload.level="ERROR"` | Managed Service for Prometheus with a `PodMonitoring` on port `metrics` |
| Datadog | Autodiscovery annotations, see [examples/datadog.yaml](https://github.com/jportal93/changekeep/blob/main/examples/datadog.yaml) | Same file, OpenMetrics check |
| Elastic / OpenSearch | Filebeat or Elastic Agent autodiscover, with JSON decoding | Prometheus integration on port `9404` |
| Azure Monitor | Container Insights: `ContainerLogV2 \| where ContainerName == "debezium"` | Azure Monitor managed Prometheus |
| Amazon CloudWatch | Container Insights or Fluent Bit: `filter kubernetes.container_name = "debezium"` | CloudWatch agent with Prometheus scraping |

Use `podAnnotations` and `podLabels` for anything your collector needs.

## Bundled monitoring

Without a monitoring stack in the cluster, the chart can install a small one next to the connectors:

```yaml
monitoring:
  bundled:
    enabled: true
```

```bash
kubectl -n <namespace> port-forward svc/<release>-changekeep-grafana 3000
```

Open `http://localhost:3000`: the Changekeep dashboard is the home page.

- It installs one Prometheus and one Grafana, with the dashboard and the metric alerts of this page loaded.
- Prometheus reads only the connectors of this release. It needs no permissions on the cluster.
- Grafana is read only and has no login: anyone who reaches its Service sees the dashboard. The Services are internal to the cluster. Do not expose them without your own authentication in front.
- With `networkPolicy.enabled`, the bundled Prometheus is the only pod allowed to read the metrics port, besides those in `networkPolicy.metricsFrom`.
- Metrics are kept for 7 days (`prometheus.retention`) in a temporary volume: they are lost when the Prometheus pod is replaced. Set `prometheus.storage.size` to keep them on a persistent volume.
- Alerts show in Prometheus. To be notified, list your Alertmanager in `prometheus.alertmanagers`, for example `["alertmanager.monitoring:9093"]`.
- It adds about 100m CPU and 384Mi of memory requests.

It is meant to watch Changekeep, not to replace a monitoring stack. With Prometheus and Grafana already in the cluster, use the templates below.

## Templates

| Template | Value |
|---|---|
| Metrics dashboard (Grafana) | `metrics.grafanaDashboard.enabled` |
| Metric alerts (PrometheusRule) | `metrics.prometheusRule.enabled` |
| Logs dashboard (Grafana + Loki) | `logs.grafanaDashboard.enabled` |
| Log alerts (Loki ruler) | `logs.lokiRules.enabled` |

Log alerts can be rendered in two formats with `logs.lokiRules.format`:

- `configmap`: a rules file for the Loki ruler sidecar. Set `logs.lokiRules.labels` to the label your sidecar watches, and `logs.lokiRules.annotations` if your tenant needs a target directory.
- `prometheusRule`: a `PrometheusRule` object for Alloy's `loki.rules.kubernetes`.

The queries select `{namespace="<release namespace>", container="debezium"}`. Change it with `logs.streamSelector` if your collector uses other labels.

## Metric alerts

| Alert | Fires when |
|---|---|
| `ChangekeepLagHigh` | The connector is more than `maxLagSeconds` behind its source for 10 minutes |
| `ChangekeepNoEvents` | No change captured for `maxSilenceMinutes` |
| `ChangekeepNotStreaming` | The connector lost its source connection and did not recover |
| `ChangekeepSnapshotRunning` | A snapshot runs for more than 15 minutes |

## What to watch in the logs

Metrics tell you a connector is slow. Logs tell you it is about to lose data.

| Event | Meaning | Alert | Status |
|---|---|---|---|
| `Flush of the offsets failed` | The offset is not being saved. The next restart loses or repeats changes | `ChangekeepOffsetNotSaved` | Verified on 3.7.1 |
| `Connection string has invalid key value pair` | Event Hubs: the connection string ends with `;` or includes `EntityPath` | Connector does not start | Verified on 3.7.1 |
| `Snapshot ended with SnapshotResult [status=COMPLETED` | A snapshot ran: the connector had no valid offset | `ChangekeepSnapshotRan` | Verified on 3.7.1 (MongoDB) |
| `Last recorded offset is no longer available on the server`, `ChangeStreamHistoryLost` | The saved position is gone from the source log. With `when_needed` a snapshot follows | `ChangekeepPositionLost` | Verified on 3.7.1 (MongoDB, PostgreSQL, MySQL) |
| `PERMISSION_DENIED`, `NOT_FOUND`, `INVALID_ARGUMENT` at error level | The sink rejects messages: permissions, missing topic or message too large | `ChangekeepSinkRejected` | `NOT_FOUND: Topic not found` verified on 3.7.1 (Pub/Sub) |
| `replication slot ... does not exist` | The PostgreSQL slot was dropped | `ChangekeepReplicationSlotMissing` | To verify |
| Many errors in 10 minutes | Something fails intermittently | `ChangekeepErrorBurst` | Verified on 3.7.1 |

Debezium changes its log messages between versions. Patterns marked "to verify" come from the Debezium source and documentation and have not been reproduced in a test yet.

Expect `ChangekeepSnapshotRan` once per source on the first install.

Sources that tokenize personal data do not print the connector's progress lines (`records sent`): see [Personal data](pii.md#the-salt).
