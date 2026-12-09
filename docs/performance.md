# Performance

What one connector moved in a load test on a laptop. The numbers are not a promise for your environment: they show the order of magnitude and what each personal data policy costs.

## Results

One connector with the resources the chart asks for by default: 100m CPU and 512Mi requested, 1Gi memory limit, no CPU limit, `-Xms256m -Xmx768m`.

### Catching up

The connector is stopped, 300,000 rows are written, and the connector starts again. This is how fast it empties the backlog.

| Source | Policy | Changes per second | CPU cores used | CPU seconds per million changes | Peak memory |
|---|---|---|---|---|---|
| PostgreSQL | None | 18,300 | 1.7 | 95 | 542 MiB |
| PostgreSQL | Mask, tokenize, drop | 19,300 | 2.2 | 114 | 528 MiB |
| PostgreSQL | Encrypt and shred | 16,900 | 2.3 | 136 | 563 MiB |
| MongoDB | None | 17,400 | 1.9 | 109 | 617 MiB |
| MongoDB | Mask, tokenize, drop | 16,400 | 2.1 | 127 | 607 MiB |
| MongoDB | Encrypt and shred | 14,500 | 2.3 | 156 | 676 MiB |

### Steady writes

Rows are written at about 470 per second for one minute. The delay is the time from the commit in the database to the moment the sink stores the change.

| Source | Policy | Delay, median | Delay, 95% | Delay, 99% | CPU cores used |
|---|---|---|---|---|---|
| PostgreSQL | None | 0.61 s | 0.96 s | 0.97 s | 0.08 |
| PostgreSQL | Mask, tokenize, drop | 0.58 s | 0.92 s | 0.98 s | 0.09 |
| PostgreSQL | Encrypt and shred | 0.64 s | 0.96 s | 1.02 s | 0.11 |
| MongoDB | None | 0.31 s | 0.54 s | 0.57 s | 0.10 |
| MongoDB | Mask, tokenize, drop | 0.31 s | 0.54 s | 0.58 s | 0.12 |
| MongoDB | Encrypt and shred | 0.31 s | 0.55 s | 0.58 s | 0.14 |

Every run delivered each change exactly once: 300,000 of 300,000 while catching up and 30,000 of 30,000 in the steady phase.

## What the numbers say

- While catching up, one connector used about two CPU cores. With a CPU limit below that, expect less.
- Encrypting two fields per change and keeping one key per person, for 1,000 people, cost about 45% more CPU per change than no policy, and between 8% and 17% of the catch-up speed.
- Mask, tokenize and drop cost about 20% more CPU per change. The catch-up speed of PostgreSQL with and without it differs by less than the variation between runs.
- Memory stayed under 700 MiB, inside the default limit of 1Gi.
- At a steady rate the connector used about a tenth of a core, and a change reached the sink in about one second or less.

## How it was measured

- Each case ran once. Treat differences under 10% as noise.
- Machine: Apple M2 Max laptop, minikube on Docker with 4 CPUs and 6 GB for the whole cluster: database, sink and connector share them.
- Sink: Kafka API served by one Redpanda node in development mode. Each change is about 3 to 4 KB of JSON, with its schema.
- Each row carries about 200 bytes of data. Only inserts.
- Speed is counted at the sink, from the first change that arrives to the last. Connector start time is not included: the first change arrived 7 to 11 seconds after the pod was created.
- CPU and memory come from the control group of the connector container.
- For PostgreSQL the delay starts at the commit time the database reports. For MongoDB it starts when the writer builds the document, a little before the commit.
- The key store for `shred` is a PostgreSQL in the same cluster. The key of the source sits in the Secret, without a key management service: a service is only called when the connector starts.

## Not measured

- Any cloud: managed databases, Pub/Sub, Kinesis, Event Hubs, network distance between the database and the connector.
- MySQL and SQL Server.
- Updates and deletes, wide rows, large documents, many tables.
- The initial snapshot and the bounded snapshot.
- Sustained rates above 500 changes per second, and runs longer than a minute.
- Several connectors at once.

## Run it

```bash
./test/load/run.py --source postgres --profile all
./test/load/run.py --source mongodb --profile encrypt --rows 100000 --rate 1000 --seconds 120
```

It uses the same local cluster as the [end-to-end tests](testing.md). `--out results.json` writes the results to a file. It is not part of the continuous integration: on shared runners the numbers would mean little.
