# MongoDB

Works with MongoDB replica sets, sharded clusters and MongoDB Atlas. Changes are read with change streams.

| | |
|---|---|
| `type` | `mongodb` |
| Tested with | MongoDB 7, replica set with authentication |
| Tests passed | Restart on all four destinations, recovery, bounded snapshot, personal data (`drop`), TLS refusal, NetworkPolicy |

## Requirements

- **A replica set.** A standalone server has no oplog and cannot be captured.
- **An oplog large enough** to cover the longest outage you want to survive without a snapshot. If the connector is down longer than the oplog window, it has to [rebuild itself](../recovery.md).
- **A user with read access.** By default the connector opens one change stream for the whole deployment, which needs the `readAnyDatabase` role. To give it less, limit the stream to one database with `capture.scope` and `capture.target` under `extra`, and grant `read` on that database only.

!!! note
    The permission details come from Debezium's documentation. The tests here run with a root user, so the minimum set of roles has not been verified.

## Secret

```yaml
stringData:
  CK_CONNECTION_STRING: mongodb+srv://changekeep_reader:change-me@cluster.example.com/?authSource=admin&tls=true
```

## Values

```yaml
sources:
  - name: orders
    type: mongodb
    topicPrefix: orders
    credentialsSecret: orders-mongodb-cdc
    include:
      databases: [shop]
      collections: [shop.orders, shop.customers]
```

| Key | Default | Description |
|---|---|---|
| `include.databases` | all | Databases to capture |
| `include.collections` | all | Collections to capture, as `database.collection` |
| `captureMode` | `change_streams_update_full` | Updates carry the whole document, not only the changed fields |
| `tls` | `true` | Require TLS |
| `boundedSnapshot` | none | See [Restarts and recovery](../recovery.md#bounded-snapshot) |
| `pii` | none | Only `drop` is available: see [Personal data](../pii.md) |

## Things to know

- **`after` is a JSON string**, not an object. Parse it in the destination.
- **An update that writes the same value produces no event.** Test with real changes.
- **Documents larger than the destination's message limit stop the connector** (10 MB on Pub/Sub). Exclude large fields with `pii: {collection: {field: drop}}` or keep them out of captured collections.
- **A first load of a large collection needs memory.** In a local test, the first snapshot of 300,000 small documents was killed for memory with a 512 MB Java heap and a 768 Mi container limit. The cause was not investigated. Give the connector more memory for big first loads (`sources[].resources` and `javaOpts`) and watch the pod during the first start.
