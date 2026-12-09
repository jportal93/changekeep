# Restarts and recovery

## Restarts

The connector saves its position in the database log on a persistent volume. After a restart, a node drain or an upgrade, it resumes from there.

- Nothing is lost.
- A few events can be published twice: the ones sent after the last save. Deduplicate in the destination.
- The volume is kept when the release is uninstalled, so reinstalling resumes too.

Tested by deleting the pod while 400 rows are written: all 400 arrive, on every source and destination tested. See [Testing](testing.md).

## When the saved position is gone

Databases do not keep their change log forever. If the connector is down longer than the log is retained, the position it saved no longer exists:

| Source | The position is lost when |
|---|---|
| MongoDB | The oplog has wrapped past the saved resume token |
| PostgreSQL | The replication slot was dropped |
| MySQL | The binlog files were purged |
| SQL Server | CDC cleanup removed the change rows (3 days by default) |

Plain Debezium fails here and stays down until someone intervenes. Changekeep sets `snapshot.mode=when_needed`: the connector notices, reads the captured tables again with a snapshot, and continues streaming from the current position.

What you get:

- **Every row that still exists arrives**, as a snapshot event (`op: r`).
- **Rows already delivered arrive again.** Deduplicate in the destination.
- **Deletes made during the gap are not recovered.** A snapshot only sees rows that exist. If you need them, compare keys in the destination after a recovery.
- The log shows `Last recorded offset is no longer available on the server` and the `ChangekeepPositionLost` alert fires.

Tested on MongoDB, PostgreSQL and MySQL: 140 of 140 rows arrive after the position is discarded.

To turn this off and fail instead, set `recovery.snapshotMode` or `sources[].snapshotMode` to another [Debezium snapshot mode](https://debezium.io/documentation/reference/stable/connectors/index.html).

## Bounded snapshot

A recovery snapshot reads whole tables. On a table with hundreds of millions of rows that means hours of load on the source and a flood in the destination, to recover the changes of a few hours.

With a bounded snapshot, the recovery reads only what was modified since the position the connector had saved. Tested on MongoDB, PostgreSQL and MySQL. Written for SQL Server, where it works differently and has not run yet: see [below](#sql-server).

=== "MongoDB"

    ```yaml
    sources:
      - name: orders
        type: mongodb
        include:
          collections: [shop.orders, shop.customers]
        boundedSnapshot:
          shop.orders: updatedAt
          shop.customers: modifiedAt
    ```

=== "PostgreSQL"

    ```yaml
    sources:
      - name: crm
        type: postgres
        include:
          tables: [public.customers, public.orders]
        boundedSnapshot:
          public.customers: updated_at
          public.orders: updated_at
    ```

=== "MySQL"

    ```yaml
    sources:
      - name: shop
        type: mysql
        serverId: 184054
        include:
          tables: [shop.orders]
        boundedSnapshot:
          shop.orders: updated_at
    ```

=== "SQL Server"

    ```yaml
    sources:
      - name: billing
        type: sqlserver
        include:
          tables: [dbo.invoices]
        boundedSnapshot:
          dbo.invoices: updated_at
    ```

For each table or collection, name the field that holds the date of the last modification.

### Requirements

- **The field must be set on every insert and update.** A row changed without touching that field is not read again and its change is lost. If you cannot guarantee it for a table, leave that table out: it gets a full snapshot.
- **The field must be a date with a known time zone.** A BSON date in MongoDB, `timestamptz` in PostgreSQL, `TIMESTAMP` in MySQL. Columns without a time zone (`timestamp` in PostgreSQL, `DATETIME` in MySQL) are compared in the time zone of the database session, so they only work if the application writes them in that same zone. That case has not been tested.
- **An index on the field**, or the bounded snapshot scans the whole table anyway.
- **No write transaction longer than the margin.** A transaction sets the date when it writes and becomes visible when it commits. If it stays open longer than `recovery.boundedSnapshotMarginSeconds` (10 minutes by default), its rows can carry a date older than the cut and be skipped. Raise the margin above your longest write transaction.

### How it decides

Every time the pod starts, an init container reads the saved position, which contains the time of the last change processed, and sets the snapshot filter to that time minus a margin (`recovery.boundedSnapshotMarginSeconds`, 10 minutes by default). The margin covers clock differences between the application that writes the date field and the database.

| Situation | Snapshot |
|---|---|
| First install: no saved position | Everything |
| First load interrupted halfway | Everything |
| Position saved and still valid | None, streaming resumes |
| Position saved but gone from the database log | Only what was modified since the saved position, minus the margin |
| The saved position cannot be read | Everything |
| Table not listed in `boundedSnapshot` | Everything, for that table |

Whenever in doubt it reads everything: the failure direction is extra work, never missing data.

The init container logs its decision:

```
bounded snapshot: if the position is lost, only what was modified since 2026-12-09T02:19:50Z is read again
```

The personal data policy applies to a bounded snapshot like to any other event.

### SQL Server

!!! warning "Not run yet"
    Like every SQL Server feature here, this is written and part of the CI matrix but has never run. Do not rely on it before its first CI run.

SQL Server's saved position is a log sequence number (LSN) with no time in it, and SQL Server forgets the time of an LSN together with the change rows. So Changekeep keeps its own clock: on every heartbeat the connector writes the current LSN and its commit time into a small table in the source database. On recovery, the snapshot reads only the rows modified since the newest clock entry at or before the saved LSN, minus the margin.

Create the table once in the captured database and let the connector user write to it:

```sql
CREATE TABLE dbo.changekeep_clock (
  lsn binary(10) NOT NULL PRIMARY KEY,
  at_local datetime2 NOT NULL,
  at_utc datetime2 NOT NULL
);
GRANT SELECT, INSERT, DELETE ON dbo.changekeep_clock TO changekeep_reader;
```

| Key | Default | Description |
|---|---|---|
| `boundedSnapshotClock.table` | `dbo.changekeep_clock` | The clock table |
| `boundedSnapshotClock.time` | `local` | `local` if the date column is written in the server's local time (`GETDATE()`, `SYSDATETIME()`), `utc` if it is written in UTC (`GETUTCDATE()`, `SYSUTCDATETIME()`) |
| `boundedSnapshotClock.retentionDays` | `30` | Clock entries older than this are deleted. Keep it longer than the longest outage you want a bounded recovery for |

The table gets at most one row per minute. If it has no entry at or before the saved position, the snapshot reads everything.

This is the only place where Changekeep writes to a source database.

### Limits

- Deletes made during the gap are not recovered, as with any snapshot.
- If a bounded recovery snapshot is itself interrupted, the next start reads everything. This follows from the design and has not been tested.
- It reads the time from the offset that Debezium saves, whose format is not a public contract. On MongoDB that time is inside the resume token. If a future version changes the format, the position cannot be read and the connector falls back to reading everything.

### Test

`./test/e2e/run.py --source postgres --sink pubsub --scenario bounded` loads 2,000 rows dated two days back, installs the chart, then loses the position exactly as the recovery test does. On PostgreSQL and MySQL the rows also receive an email while the connector is down, with a policy that tokenizes it.

| Check | MongoDB | PostgreSQL | MySQL |
|---|---|---|---|
| First load delivers the 2,000 old rows | 2,000 of 2,000 | 2,000 of 2,000 | 2,000 of 2,000 |
| All 140 rows written around the outage arrive | 140 of 140 | 140 of 140 | 140 of 140 |
| Old rows read again on recovery | 0 | 0 | 0 |
| Personal data protected in the recovery snapshot | Not checked | Yes | Yes |

SQL Server: not run yet.

The same test against a full snapshot reads the 2,000 old rows a second time (observed on MongoDB).
