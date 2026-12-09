# Testing

`test/e2e/run.py` starts a dedicated local minikube cluster, installs the real chart against a real database and an emulated queue, and checks what arrives. Nothing leaves your machine and no other Kubernetes context is touched.

```bash
./test/e2e/run.py --source mongodb --sink pubsub
./test/e2e/run.py --source postgres --sink kafka
./test/e2e/run.py --source mysql --sink pubsub --scenario recovery
./test/e2e/run.py --source mongodb --sink pubsub --scenario bounded
./test/e2e/run.py --source postgres --sink pubsub --scenario pii
./test/e2e/run.py --source mongodb --sink pubsub --scenario tls
./test/e2e/run.py --source mongodb --sink pubsub --network-policy
./test/e2e/run.py all
./test/e2e/run.py down
```

You need Docker, minikube, kubectl, Helm and Python 3.

## What local testing does and does not prove

It proves the behaviour of the chart and of Debezium against real database engines: restarts, recovery, masking, network rules.

It does not prove anything that only exists in a real cloud: keyless authentication, quotas, managed-service quirks, or performance at volume. Those are not verified yet.

## Scenarios

### `restart`

Writes 400 rows and deletes the connector pod halfway. Fails if a row is missing, if the connector did not resume from its saved offset, if the offset could not be written, or if a database credential appears in the logs.

| Source | Destination | Result |
|---|---|---|
| MongoDB | Pub/Sub (emulator) | 400 of 400, no duplicates |
| MongoDB | Kafka (Redpanda) | 400 of 400, no duplicates |
| MongoDB | Kinesis (LocalStack) | 400 of 400, no duplicates |
| MongoDB | Event Hubs (Microsoft emulator) | 400 of 400, no duplicates |
| PostgreSQL | Pub/Sub (emulator) | 400 of 400, 5 duplicates |
| PostgreSQL | Kafka (Redpanda) | 400 of 400, no duplicates |
| MySQL | Pub/Sub (emulator) | 400 of 400, no duplicates |
| SQL Server | Pub/Sub (emulator) | Passes in continuous integration |

### `recovery`

Stops the connector, keeps writing, and makes the database discard the position the connector had saved. On start the connector must notice, rebuild itself with a snapshot and deliver every row.

| Source | How the position is lost | Result |
|---|---|---|
| MongoDB | The oplog is filled until the resume token falls out of it | 140 of 140 |
| PostgreSQL | The replication slot is dropped | 140 of 140 |
| MySQL | The binlog files are purged | 140 of 140 |

Each run repeats 50 rows that had already been delivered.

### `bounded`

The recovery scenario with 2,000 older rows in the table. The recovery must not read them again. On PostgreSQL and MySQL it also checks that personal data stays protected in the recovery snapshot.

| Source | Result |
|---|---|
| MongoDB | 140 of 140, and 0 of the 2,000 old documents read again |
| PostgreSQL | 140 of 140, and 0 of the 2,000 old rows read again |
| MySQL | 140 of 140, and 0 of the 2,000 old rows read again |

### `pii`

Declares a personal data policy, writes rows with an email, a phone and a note, updates one and deletes one. Fails if any of those values reaches the queue, if a field is not protected exactly as declared, or if the tokenization salt appears in the logs or the ConfigMap.

| Source | Result |
|---|---|
| PostgreSQL | Pass |
| MySQL | Pass |
| MongoDB | Pass |
| SQL Server | Passes in continuous integration |

Run without the policy, the same check fails and reports the three values in clear.

### `shred`

Encrypts one field with the key of the source and another with a key per person, kept in a key store. Reads the values back with the keys, destroys the key of one person and fails unless that person's values become unreadable, their new rows arrive masked, also after a restart, and nobody else is affected. It then rotates the key of the source and checks that old and new values are read with the right keys. Add `--kms vault` to keep the keys wrapped by OpenBao, opened with the pod's service account, or `--kms vault-tls` to also reach it over TLS with a private certificate authority (needs `openssl`). Needs `pip install -r keys/requirements.txt`. Details in [Encrypt and forget](encryption.md).

| Source | Result |
|---|---|
| PostgreSQL | Pass |
| MySQL | Pass |
| MongoDB | Pass |
| SQL Server | Passes in continuous integration |

### `tls`

Requires TLS against a database that only speaks plaintext. The connector must refuse to connect.

| Source | Result |
|---|---|
| MongoDB | Refused |
| PostgreSQL | Refused |

### `monitoring`

Installs the bundled Prometheus and Grafana with the NetworkPolicy on. Fails unless Prometheus sees the connector streaming, the alert rules are loaded, Grafana shows the dashboard and reads Prometheus without a login, the default administrator cannot sign in, and no other pod reaches the metrics port. Passes on PostgreSQL with Kafka.

### `--network-policy`

Runs the restart scenario with the NetworkPolicy on, then checks that another pod cannot reach the connector and that the connector cannot reach a port that is not listed. A pod without the policy reaches the same destination, so the block comes from the policy.

| Source | Result |
|---|---|
| MongoDB to Pub/Sub | Pass |

## Licenses

The Event Hubs emulator and SQL Server are Microsoft images that require accepting their licenses: add `--accept-eventhubs-eula` or `--accept-mssql-eula`.

## Continuous integration

`.github/workflows/e2e.yaml` runs the same scenarios on every push, plus the unit tests of the personal data scan and of the MongoDB transform, a lint of the chart, a security check of its manifests and a weekly vulnerability scan of the Debezium Server image.

## Load test

`./test/load/run.py` measures what one connector moves and what it costs, on the same local cluster. Results and method in [Performance](performance.md).
