# SQL Server

Funciona con SQL Server y sus versiones administradas (Azure SQL, Amazon RDS, Cloud SQL para SQL Server). Los cambios se leen de las tablas de CDC del propio SQL Server.

!!! warning "Aún sin ejecutar"
    Las pruebas de SQL Server están escritas y forman parte de la matriz de CI, pero no han corrido: la imagen de SQL Server solo existe para procesadores Intel y AMD, y la máquina de desarrollo es ARM. Considera esta fuente como no verificada hasta su primera ejecución en CI.

| | |
|---|---|
| `type` | `sqlserver` |
| Pruebas que pasan | Ninguna todavía |

## Requisitos

- **CDC habilitado en la base y en cada tabla capturada**, con SQL Server Agent en ejecución:

    ```sql
    EXEC sys.sp_cdc_enable_db;
    EXEC sys.sp_cdc_enable_table @source_schema = 'dbo', @source_name = 'orders', @role_name = NULL;
    ```

- **Un usuario que pueda leer las tablas capturadas y el esquema `cdc`.** Si pasas un rol en `@role_name`, el usuario debe ser miembro de él.
- **Retención de CDC suficiente.** SQL Server limpia las tablas de cambios a los 3 días por defecto.

## Secret

```yaml
stringData:
  CK_HOST: sqlserver.internal.example.com
  CK_PORT: "1433"
  CK_USER: changekeep_reader
  CK_PASSWORD: change-me
  CK_DATABASE: billing
```

## Valores

```yaml
sources:
  - name: billing
    type: sqlserver
    topicPrefix: billing
    credentialsSecret: billing-sqlserver-cdc
    include:
      tables: [dbo.invoices, dbo.payments]
```

| Llave | Por defecto | Descripción |
|---|---|---|
| `include.tables` | todas las tablas con CDC | Tablas a capturar, como `esquema.tabla` |
| `tls` | `true` | `encrypt=true` |
| `trustServerCertificate` | `false` | Acepta un certificado que no se puede verificar. Solo para pruebas |
| `schemaChanges` | `false` | Publica también los eventos DDL en el tópico `<topicPrefix>` |
| `boundedSnapshot` | ninguno | Tabla y columna de fecha. Necesita una tabla reloj: ver [Reinicios y recuperación](../recovery.md#sql-server) |
| `pii` | ninguna | `drop`, `mask`, `tokenize`: ver [Datos personales](../pii.md) |

## Cosas que conviene saber

- **Un `ALTER TABLE` no llega a la captura.** Tras un cambio de esquema, SQL Server sigue capturando con la lista de columnas anterior. Las columnas nuevas no se capturan hasta que crees una nueva instancia de captura para la tabla.
- **Los nombres de tópico incluyen la base**: `<topicPrefix>.<base>.<esquema>.<tabla>`.
- **Los eventos de cambio de esquema vienen apagados**, por la misma razón que en [MySQL](mysql.md#cosas-que-conviene-saber).
