# PostgreSQL

Funciona con PostgreSQL y los servicios administrados compatibles (Amazon RDS y Aurora, Cloud SQL, Azure Database for PostgreSQL, AlloyDB). Los cambios se leen con replicación lógica y el plugin `pgoutput`, que ya viene incluido: no hay que instalar nada en el servidor.

| | |
|---|---|
| `type` | `postgres` |
| Probado con | PostgreSQL 16 |
| Pruebas que pasan | Reinicio (Pub/Sub, Kafka), recuperación, snapshot acotado, datos personales, rechazo sin TLS |
| Sin probar | AlloyDB y los servicios administrados |

## Requisitos

- **`wal_level = logical`.** En los servicios administrados es un parámetro o flag: `rds.logical_replication` en RDS, `cloudsql.logical_decoding` en Cloud SQL, `alloydb.logical_decoding` en AlloyDB.
- **Un usuario con `REPLICATION` y `LOGIN`**, y `SELECT` sobre las tablas capturadas.
- **Una publicación.** Por defecto el conector crea una llamada `changekeep_<nombre de la fuente>` para las tablas capturadas, lo que exige que el usuario sea dueño de esas tablas. Si no lo es, crea tú la publicación y pon `publicationAutocreateMode: disabled`:

    ```sql
    CREATE PUBLICATION changekeep_orders FOR TABLE public.orders, public.customers;
    ```

- **Un límite al WAL retenido.** Configura `max_slot_wal_keep_size` en el servidor (ver más abajo).

!!! note "Nota"
    Las pruebas de este proyecto corren con el superusuario `postgres`. Los permisos mínimos vienen de la documentación de Debezium y no están verificados.

## Secret

```yaml
stringData:
  CK_HOST: postgres.internal.example.com
  CK_PORT: "5432"
  CK_USER: changekeep_reader
  CK_PASSWORD: change-me
  CK_DATABASE: crm
```

Una fuente captura una base de datos. Para otra base, agrega otra fuente.

## Valores

```yaml
sources:
  - name: crm
    type: postgres
    topicPrefix: crm
    credentialsSecret: crm-postgres-cdc
    include:
      tables: [public.customers, public.orders]
```

| Llave | Por defecto | Descripción |
|---|---|---|
| `include.tables` | todas | Tablas a capturar, como `esquema.tabla` |
| `slotName` | `changekeep_<name>` | Slot de replicación |
| `publicationName` | `changekeep_<name>` | Publicación |
| `publicationAutocreateMode` | `filtered` | `filtered` crea una publicación para las tablas capturadas; `disabled` usa la tuya |
| `tls` | `true` | `sslmode=require`. Para verificar el certificado agrega `database.sslmode: verify-full` bajo `extra` |
| `boundedSnapshot` | ninguno | Tabla y columna de fecha: ver [Reinicios y recuperación](../recovery.md#snapshot-acotado) |
| `pii` | ninguna | `drop`, `mask`, `tokenize`: ver [Datos personales](../pii.md) |

## Cosas que conviene saber

- **Un slot inactivo llena el disco.** PostgreSQL conserva todo el WAL que un slot de replicación no ha consumido. Un conector caído por mucho tiempo puede llenar el disco de la base y tumbarla. Configura `max_slot_wal_keep_size` y alerta con `ChangekeepNotStreaming`.
- **Una base quieta en un servidor con actividad.** Si la base capturada no recibe escrituras mientras otras bases del mismo servidor sí, el slot no puede avanzar y el WAL se acumula. La respuesta de Debezium es una consulta de heartbeat que escribe en una tabla pequeña de la base capturada: configura `heartbeat.action.query` bajo `extra`. Este caso no se ha probado aquí.
- **Desinstalar no borra el slot.** Después de retirar una fuente para siempre, borra su slot o retendrá WAL indefinidamente:

    ```sql
    SELECT pg_drop_replication_slot('changekeep_crm');
    ```

- **Las actualizaciones y los borrados solo traen la llave primaria en `before`**, salvo que la tabla tenga `REPLICA IDENTITY FULL`.
- **Si el slot se borra**, el conector lo nota y se reconstruye con un snapshot. Probado: ver [Reinicios y recuperación](../recovery.md).
