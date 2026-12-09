# PostgreSQL

Works with PostgreSQL and compatible managed services (Amazon RDS and Aurora, Cloud SQL, Azure Database for PostgreSQL, AlloyDB). Changes are read with logical replication and the built-in `pgoutput` plugin: nothing has to be installed on the server.

| | |
|---|---|
| `type` | `postgres` |
| Tested with | PostgreSQL 16 |
| Tests passed | Restart (Pub/Sub, Kafka), recovery, bounded snapshot, personal data, TLS refusal |
| Not tested | AlloyDB and the managed services |

## Requirements

- **`wal_level = logical`.** On managed services this is a parameter group or flag: `rds.logical_replication` on RDS, `cloudsql.logical_decoding` on Cloud SQL, `alloydb.logical_decoding` on AlloyDB.
- **A user with `REPLICATION` and `LOGIN`**, and `SELECT` on the captured tables.
- **A publication.** By default the connector creates one named `changekeep_<source name>` for the captured tables, which requires the user to own those tables. If it does not, create the publication yourself and set `publicationAutocreateMode: disabled`:

    ```sql
    CREATE PUBLICATION changekeep_orders FOR TABLE public.orders, public.customers;
    ```

- **A limit on retained WAL.** Set `max_slot_wal_keep_size` on the server (see below).

!!! note
    The tests here run with the `postgres` superuser. The minimum permissions come from Debezium's documentation and have not been verified.

## Secret

```yaml
stringData:
  CK_HOST: postgres.internal.example.com
  CK_PORT: "5432"
  CK_USER: changekeep_reader
  CK_PASSWORD: change-me
  CK_DATABASE: crm
```

One source captures one database. Add another source for another database.

## Values

```yaml
sources:
  - name: crm
    type: postgres
    topicPrefix: crm
    credentialsSecret: crm-postgres-cdc
    include:
      tables: [public.customers, public.orders]
```

| Key | Default | Description |
|---|---|---|
| `include.tables` | all | Tables to capture, as `schema.table` |
| `slotName` | `changekeep_<name>` | Replication slot |
| `publicationName` | `changekeep_<name>` | Publication |
| `publicationAutocreateMode` | `filtered` | `filtered` creates a publication for the captured tables; `disabled` uses yours |
| `tls` | `true` | `sslmode=require`. For certificate verification add `database.sslmode: verify-full` under `extra` |
| `boundedSnapshot` | none | Table and date column: see [Restarts and recovery](../recovery.md#bounded-snapshot) |
| `pii` | none | `drop`, `mask`, `tokenize`: see [Personal data](../pii.md) |

## Things to know

- **An idle slot fills the disk.** PostgreSQL keeps all WAL that a replication slot has not consumed. A connector that is down for long can fill the database disk and take the database down with it. Set `max_slot_wal_keep_size`, and alert on `ChangekeepNotStreaming`.
- **A quiet database on a busy server.** If the captured database receives no writes while other databases on the same server do, the slot cannot advance and WAL accumulates. Debezium's answer is a heartbeat query that writes to a small table in the captured database: set `heartbeat.action.query` under `extra`. This case has not been tested here.
- **Uninstalling does not drop the slot.** After removing a source for good, drop its slot, or it retains WAL forever:

    ```sql
    SELECT pg_drop_replication_slot('changekeep_crm');
    ```

- **Updates and deletes carry only the primary key in `before`** unless the table has `REPLICA IDENTITY FULL`.
- **If the slot is dropped**, the connector notices and rebuilds itself with a snapshot. Tested: see [Restarts and recovery](../recovery.md).
