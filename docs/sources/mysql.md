# MySQL

Works with MySQL and compatible managed services (Amazon RDS and Aurora MySQL, Cloud SQL for MySQL). Changes are read from the binary log.

| | |
|---|---|
| `type` | `mysql` |
| Tested with | MySQL 8 |
| Tests passed | Restart, recovery, bounded snapshot, personal data |
| Not tested | The managed services, MariaDB |

## Requirements

- **Binary log in `ROW` format** with `binlog_row_image = FULL`. This is the default in MySQL 8.
- **Enough binlog retention** (`binlog_expire_logs_seconds`) to cover the longest outage you want to survive without a snapshot.
- **A user with** `SELECT`, `RELOAD`, `SHOW DATABASES`, `REPLICATION SLAVE` and `REPLICATION CLIENT`.
- **A unique server ID.** The connector joins the server as a replica, and `serverId` must not collide with any other replica or connector.

!!! note
    The tests here run with the `root` user. The minimum permissions come from Debezium's documentation and have not been verified.

## Secret

```yaml
stringData:
  CK_HOST: mysql.internal.example.com
  CK_PORT: "3306"
  CK_USER: changekeep_reader
  CK_PASSWORD: change-me
```

## Values

```yaml
sources:
  - name: shop
    type: mysql
    topicPrefix: shop
    credentialsSecret: shop-mysql-cdc
    serverId: 184054
    include:
      tables: [shop.orders, shop.customers]
```

| Key | Default | Description |
|---|---|---|
| `serverId` | required | Unique numeric ID among all replicas of the server |
| `include.tables` | all | Tables to capture, as `database.table` |
| `schemaChanges` | `false` | Also publish DDL statements to the `<topicPrefix>` topic |
| `tls` | `true` | `ssl.mode=required` |
| `boundedSnapshot` | none | Table and date column: see [Restarts and recovery](../recovery.md#bounded-snapshot) |
| `pii` | none | `drop`, `mask`, `tokenize`: see [Personal data](../pii.md) |

## Things to know

- **Schema change events are off by default.** The connector can publish every DDL statement to a topic named after the prefix alone. If that topic does not exist, the connector crashes before saving its first offset and repeats the snapshot on every restart. Turn `schemaChanges` on only after creating the topic.
- **An update that writes the same value produces no event.**
- **The schema history lives on the volume**, next to the offsets. Losing the volume means a new snapshot.
- **If the binlog files are purged** while the connector is down, it notices and rebuilds itself with a snapshot. Tested: see [Restarts and recovery](../recovery.md).
