# Edge cases

Change data capture rarely fails loudly. These are the ways it loses data quietly, and how Changekeep handles each one.

## 1. Quiet tables freeze the offset

A connector only moves its position in the log when it receives a change. If a table or collection gets few writes, the saved offset can stay hours behind. Meanwhile the rest of the database keeps writing and the log rotates (the MongoDB oplog is a capped collection; SQL Server CDC cleans up after 3 days by default; MySQL purges binlogs). After a restart, the saved position no longer exists and the changes in between are lost.

**Changekeep:** heartbeats every `heartbeat.intervalMs` move the offset even when nothing changes.

## 2. Filtering heartbeats freezes the offset again

Dropping heartbeat records with the `Filter` SMT discards the event that carries the new offset, so the problem in (1) comes back.

**Changekeep:** heartbeats are routed with `RegexRouter` to a single topic (`heartbeat.topic`) that consumers can ignore.

## 3. Deleting the offset on start

A startup script that removes the offset file to "start clean" turns every restart into a gap.

**Changekeep:** offsets and schema history live on a persistent volume that survives restarts and is retained if the release is deleted.

## 4. Full snapshots after an outage

When the position is lost, a full snapshot reloads entire tables, loads the source and floods the sink.

**Changekeep:** `snapshot.mode=when_needed` snapshots only when there is no valid offset. The recovery test loses the position on MongoDB, PostgreSQL and MySQL and checks that every row still arrives. That snapshot reads the whole table, so rows already delivered arrive again. On MongoDB, PostgreSQL and MySQL, `sources[].boundedSnapshot` limits it to what was modified since the saved position: see [Restarts and recovery](recovery.md#bounded-snapshot).

## 5. PostgreSQL replication slots fill the disk

Unlike other sources, PostgreSQL keeps WAL for an inactive slot. A connector that is down for long can fill the database disk.

**What to do:** set `max_slot_wal_keep_size` on the database and alert on `ChangekeepNotStreaming`.

## 6. Duplicates

Delivery is at least once. After a restart some events can be sent again.

**What to do:** deduplicate in the destination by primary key and log position.

## 7. Updates that change nothing

On some sources, such as MongoDB and MySQL, an update that writes the same value produces no change event. A pipeline tested this way looks broken.

**What to do:** test with real changes.

## 8. Schema changes in SQL Server

After `ALTER TABLE`, SQL Server keeps capturing with the old capture instance. New columns are not captured until a new capture instance is created.

**What to do:** create a new capture instance after every schema change.

## 9. Large messages

A document larger than the sink's message limit (10 MB in Pub/Sub) stops the connector.

**What to do:** exclude large fields with `field.exclude.list`, or keep them out of the captured collections.

## 10. The offset cannot be written

If the connector cannot write its offset file (wrong volume permissions, full disk, read-only filesystem), it keeps streaming and only logs a warning: `Flush of the offsets failed`. Everything looks healthy until the next restart, when the connector starts from an old position or from nothing.

**Changekeep:** the chart sets `fsGroup` so the volume is writable, and the `ChangekeepOffsetNotSaved` log alert fires when the flush fails.

## 11. Schema change events need their own topic

The MySQL and SQL Server connectors also publish every DDL statement to a topic named after the prefix alone (`<topicPrefix>`). If that topic does not exist, the sink rejects the message, the connector crashes before saving its first offset, and every restart repeats the snapshot: the same rows arrive again and again.

**Changekeep:** schema change events are off by default. Set `sources[].schemaChanges: true` and create the `<topicPrefix>` topic if you need them.
