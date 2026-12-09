# SQL Server

Works with SQL Server and its managed versions (Azure SQL, Amazon RDS, Cloud SQL for SQL Server). Changes are read from SQL Server's own CDC tables.

!!! warning "Not run yet"
    The SQL Server tests are written and part of the CI matrix, but they have not run: the SQL Server image only exists for Intel and AMD processors, and the development machine is ARM. Treat this source as unverified until its first CI run.

| | |
|---|---|
| `type` | `sqlserver` |
| Tests passed | None yet |

## Requirements

- **CDC enabled on the database and on every captured table**, with SQL Server Agent running:

    ```sql
    EXEC sys.sp_cdc_enable_db;
    EXEC sys.sp_cdc_enable_table @source_schema = 'dbo', @source_name = 'orders', @role_name = NULL;
    ```

- **A user that can read the captured tables and the `cdc` schema.** If you pass a role in `@role_name`, the user must be a member of it.
- **Enough CDC retention.** SQL Server cleans the change tables after 3 days by default.

## Secret

```yaml
stringData:
  CK_HOST: sqlserver.internal.example.com
  CK_PORT: "1433"
  CK_USER: changekeep_reader
  CK_PASSWORD: change-me
  CK_DATABASE: billing
```

## Values

```yaml
sources:
  - name: billing
    type: sqlserver
    topicPrefix: billing
    credentialsSecret: billing-sqlserver-cdc
    include:
      tables: [dbo.invoices, dbo.payments]
```

| Key | Default | Description |
|---|---|---|
| `include.tables` | all tables with CDC | Tables to capture, as `schema.table` |
| `tls` | `true` | `encrypt=true` |
| `trustServerCertificate` | `false` | Accept a certificate that cannot be verified. Only for tests |
| `schemaChanges` | `false` | Also publish DDL events to the `<topicPrefix>` topic |
| `boundedSnapshot` | none | Table and date column. Needs a clock table: see [Restarts and recovery](../recovery.md#sql-server) |
| `pii` | none | `drop`, `mask`, `tokenize`: see [Personal data](../pii.md) |

## Things to know

- **`ALTER TABLE` does not reach the capture.** After a schema change, SQL Server keeps capturing with the old column list. New columns are not captured until you create a new capture instance for the table.
- **Topic names include the database**: `<topicPrefix>.<database>.<schema>.<table>`.
- **Schema change events are off by default**, for the same reason as on [MySQL](mysql.md#things-to-know).
