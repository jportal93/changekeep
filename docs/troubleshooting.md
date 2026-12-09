# Troubleshooting

Start here:

```bash
kubectl -n cdc get pods
kubectl -n cdc describe pod changekeep-<source>-0
kubectl -n cdc logs changekeep-<source>-0 -c debezium | grep -E '"level":"(ERROR|WARN)"'
kubectl -n cdc logs changekeep-<source>-0 -c debezium --previous
```

Logs are JSON. `--previous` shows the log of the container before its last restart, which is where the cause of a crash loop is.

## The pod does not start

| Symptom | Cause | Fix |
|---|---|---|
| Pod stays `Pending` | No StorageClass, or the volume cannot be created | Set `storage.storageClass` |
| Init container `jmx-exporter` fails | The cluster cannot download the metrics agent, or its checksum does not match | Allow access to Maven Central, or build `images/Dockerfile` and set `metrics.jmxExporter.download=false` |
| Init container `config` fails with `CK_PII_SALT must be at least 32 characters` | The salt is missing from the Secret or has other characters | See [Personal data](pii.md#the-salt) |
| `secret "..." not found` | The Secret named in `credentialsSecret` is not in the release namespace | Create it there |

## The pod restarts in a loop

| Message in the log | Cause | Fix |
|---|---|---|
| `NOT_FOUND` | A topic or stream does not exist | Create one topic per captured table and the heartbeat topic |
| `PERMISSION_DENIED` | The connector identity cannot publish | Grant publish permission on the topics |
| `The server does not support SSL`, or a TLS handshake error | TLS is required and the database does not offer it | Enable TLS on the database. `tls: false` only for local tests |
| `Connection string has invalid key value pair` | Event Hubs: the connection string ends in `;` or contains `EntityPath` | Remove both |
| `IllegalArgumentException` mentioning the partition key | Event Hubs: message key over 128 characters | The chart already hashes the key. Check that `extra` does not override `hashmessagekeyfunction` |
| Authentication failed | Wrong user or password in the Secret | Fix the Secret and delete the pod |
| Killed with `OOMKilled` (in `kubectl describe pod`) | Not enough memory, typically during a large first load | Raise `resources.limits.memory` and the heap in `javaOpts` |

If the same snapshot repeats on every restart, the connector is crashing before it saves its first offset. The cause is one of the rows above.

## The pod runs but no events arrive

| Check | Meaning |
|---|---|
| Is the table in `include`? | Names are `database.collection`, `schema.table` or `database.table` depending on the source |
| Did the row really change? | MongoDB and MySQL emit nothing for an update that writes the same value |
| PostgreSQL: is the table in the publication? | With `publicationAutocreateMode: disabled` you maintain the publication |
| SQL Server: is CDC enabled on that table? | And is SQL Server Agent running? |
| Is the heartbeat topic receiving messages? | If yes, the connector is alive and connected to both sides |

## Events arrive twice

Expected after a restart or a recovery: delivery is at least once. Deduplicate in the destination by primary key and log position.

## `Flush of the offsets failed`

The connector cannot write its position to the volume: wrong permissions, a full disk or a read-only filesystem. It keeps streaming and only logs this warning, so everything looks healthy until the next restart, which loses or repeats changes. Fix the volume before restarting. The `ChangekeepOffsetNotSaved` alert watches for it.

## The connector rebuilt itself with a snapshot

`Last recorded offset is no longer available on the server` means the database discarded the saved position while the connector was down or stalled. See [Restarts and recovery](recovery.md). To make it rarer, increase the log retention on the source, and alert on a stalled connector.

## Starting over

To make a source forget its position and load everything again:

```bash
kubectl -n cdc scale statefulset changekeep-<source> --replicas=0
kubectl -n cdc delete pvc data-changekeep-<source>-0
kubectl -n cdc scale statefulset changekeep-<source> --replicas=1
```

The volume name follows the release name; list them with `kubectl -n cdc get pvc`. On PostgreSQL also drop the replication slot while the connector is stopped, so it is created again from the current position.

!!! warning
    This publishes every captured row again.
