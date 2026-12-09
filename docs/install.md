# Install on a cluster

This page installs Changekeep with one MongoDB source and Google Cloud Pub/Sub as the destination. Other combinations follow the same five steps: see [Sources](sources/mongodb.md) and [Destinations](destinations.md) for what changes.

## Before you start

- A Kubernetes cluster and Helm 3.
- A default StorageClass, or one you name in `storage.storageClass`. Each source needs a small persistent volume (1 Gi by default).
- Private network access from the cluster to the database: same VPC, VPN, peering, Private Service Connect or PrivateLink. Changekeep does not open any network path.
- The database prepared for change data capture. Each source page lists the exact requirements.

## 1. Create the database user

Create a dedicated user that can only read changes and the captured tables. The permissions per database are on each source page.

## 2. Create the Secret

One Secret per source, in the namespace where you install the chart.

| Source type | Keys |
|---|---|
| `mongodb` | `CK_CONNECTION_STRING` |
| `postgres`, `sqlserver` | `CK_HOST`, `CK_PORT`, `CK_USER`, `CK_PASSWORD`, `CK_DATABASE` |
| `mysql` | `CK_HOST`, `CK_PORT`, `CK_USER`, `CK_PASSWORD` |
| Any source that tokenizes personal data | also `CK_PII_SALT` |

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: orders-mongodb-cdc
type: Opaque
stringData:
  CK_CONNECTION_STRING: mongodb+srv://changekeep_reader:change-me@cluster.example.com/?authSource=admin&tls=true
```

In production, create the Secret with External Secrets Operator or a CSI driver from your secret manager, not by hand.

## 3. Create the topics

Changekeep does not create topics. Create one per captured table or collection, plus one for heartbeats:

| Topic | Example |
|---|---|
| `<topicPrefix>.<database>.<collection>` (MongoDB, MySQL) | `orders.shop.orders` |
| `<topicPrefix>.<schema>.<table>` (PostgreSQL) | `orders.public.orders` |
| `<topicPrefix>.<database>.<schema>.<table>` (SQL Server) | `orders.shop.dbo.orders` |
| Heartbeats (`heartbeat.topic`) | `changekeep-heartbeat` |

!!! warning "A missing topic stops the connector"
    If a captured table has no topic, the destination rejects the message and the connector fails. The log shows `NOT_FOUND`.

Azure Event Hubs is the exception: every change goes to one hub.

## 4. Give the connector permission to publish

On Google Cloud, bind a Google service account with `roles/pubsub.publisher` on those topics to the chart's Kubernetes service account using Workload Identity. No key file is involved. The equivalent for each cloud is in [Destinations](destinations.md).

## 5. Install

```yaml title="values.yaml"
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
helm install changekeep oci://ghcr.io/jportal93/charts/changekeep --version 0.1.0 -n cdc --create-namespace -f values.yaml
```

The chart is signed. To check it before installing, with [cosign](https://docs.sigstore.dev/cosign/system_config/installation/):

```bash
cosign verify ghcr.io/jportal93/charts/changekeep:0.1.0 \
  --certificate-identity-regexp '^https://github.com/jportal93/changekeep/' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

Each version is also a file in the [releases](https://github.com/jportal93/changekeep/releases) of the repository.

## Check that it works

```bash
kubectl -n cdc get pods
kubectl -n cdc logs changekeep-orders-0 -c debezium | grep -i snapshot
```

- The pod `changekeep-<source name>-0` becomes ready.
- On the first start the log shows a snapshot starting and `Snapshot ended with SnapshotResult [status=COMPLETED`. Every existing row is published once.
- After that, each change in the database appears in its topic within seconds, and the heartbeat topic receives a message every 10 seconds.

If the pod does not become ready, go to [Troubleshooting](troubleshooting.md).

## From the queue to the warehouse

Changekeep stops at the queue. From Pub/Sub to BigQuery, use a [BigQuery subscription](https://cloud.google.com/pubsub/docs/bigquery) per topic. The path for other clouds is in [Destinations](destinations.md).

Delivery is at least once: deduplicate in the warehouse by primary key and log position.

## Recommended next steps

- Turn on alerts and dashboards: [Observability](observability.md).
- Declare a policy for personal data: [Personal data](pii.md).
- Go through the hardening checklist: [Security](security.md).
