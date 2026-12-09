# How it works

## One connector per source

For every entry in `sources`, the chart creates:

- a **StatefulSet** with one pod running Debezium Server;
- a **persistent volume** for the offsets and, on MySQL and SQL Server, the schema history;
- a **ConfigMap** with the connector configuration;
- a headless **Service** for health checks and metrics.

Sources are independent: a failing connector does not stop the others, and each one can have its own resources.

A connector is a single pod on purpose. Two readers of the same change log would publish every change twice, so the chart never runs more than one replica per source.

## The path of a change

1. The application writes to the database.
2. The database records the change in its own log: the oplog in MongoDB, the WAL in PostgreSQL, the binlog in MySQL, the CDC tables in SQL Server.
3. The connector reads the log, turns each change into an event and publishes it to the queue.
4. Once the queue confirms, the connector saves its position in the log (the *offset*) on its volume. This happens every 5 seconds.
5. A managed service of your cloud moves the events from the queue into the warehouse.

Because the position is saved after publishing, a crash between steps 3 and 4 makes the connector publish some events again when it comes back. Nothing is lost; some events are repeated. This is *at-least-once* delivery.

## What an event looks like

```json
{
  "before": null,
  "after": {"id": 42, "item": "coffee", "qty": 2},
  "source": {"db": "shop", "table": "orders", "ts_ms": 1765238400000},
  "op": "c",
  "ts_ms": 1765238400123
}
```

| Field | Meaning |
|---|---|
| `op` | `c` insert, `u` update, `d` delete, `r` row read by a snapshot |
| `after` | The row after the change. `null` on deletes |
| `before` | The row before the change, when the database provides it |
| `source` | Where the change comes from, including the log position |
| `ts_ms` | When the connector processed the change |

On MongoDB, `after` is a string containing the document as JSON.

The exact format is Debezium's: see the [Debezium documentation](https://debezium.io/documentation/reference/stable/connectors/index.html) for each connector.

## Topics

Each captured table or collection goes to its own topic:

| Source | Topic name |
|---|---|
| MongoDB | `<topicPrefix>.<database>.<collection>` |
| PostgreSQL | `<topicPrefix>.<schema>.<table>` |
| MySQL | `<topicPrefix>.<database>.<table>` |
| SQL Server | `<topicPrefix>.<database>.<schema>.<table>` |

All heartbeats from all sources go to one topic, `changekeep-heartbeat` by default. Consumers can ignore it.

## Heartbeats

A connector only moves its position when it receives a change. On a quiet table the saved position can stay hours behind while the rest of the database keeps writing and the log rotates. After a restart, the saved position no longer exists.

Every 10 seconds the connector emits a heartbeat that carries the current position, so the offset keeps moving even when nothing changes. Details in [Edge cases](edge-cases.md).

## When things go wrong

| Situation | What happens |
|---|---|
| The pod restarts | It resumes from the saved offset. Some events may repeat |
| The database is unreachable | The connector retries; alerts fire if it does not recover |
| The saved position is no longer in the database log | The connector rebuilds itself with a snapshot: see [Restarts and recovery](recovery.md) |
| The destination rejects a message | The connector stops rather than skip the change |
