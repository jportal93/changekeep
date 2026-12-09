# Reinicios y recuperación

## Reinicios

El conector guarda su posición en el log de la base en un volumen persistente. Tras un reinicio, el vaciado de un nodo o una actualización, retoma desde ahí.

- No se pierde nada.
- Algunos eventos pueden publicarse dos veces: los enviados después del último guardado. Deduplica en el destino.
- El volumen se conserva al desinstalar el release, así que reinstalar también retoma.

Probado borrando el pod mientras se escriben 400 filas: llegan las 400, en todas las fuentes y destinos probados. Ver [Pruebas](testing.md).

## Cuando la posición guardada ya no existe

Las bases de datos no conservan su log de cambios para siempre. Si el conector está caído más tiempo del que se retiene el log, la posición que guardó deja de existir:

| Fuente | La posición se pierde cuando |
|---|---|
| MongoDB | El oplog dio la vuelta y dejó atrás el resume token guardado |
| PostgreSQL | Se borró el slot de replicación |
| MySQL | Se purgaron los archivos de binlog |
| SQL Server | La limpieza de CDC eliminó las filas de cambios (3 días por defecto) |

Debezium sin más falla aquí y se queda caído hasta que alguien interviene. Changekeep configura `snapshot.mode=when_needed`: el conector lo nota, vuelve a leer las tablas capturadas con un snapshot y sigue transmitiendo desde la posición actual.

Lo que obtienes:

- **Llega cada fila que todavía existe**, como evento de snapshot (`op: r`).
- **Las filas ya entregadas llegan otra vez.** Deduplica en el destino.
- **Los borrados hechos durante la brecha no se recuperan.** Un snapshot solo ve las filas que existen. Si los necesitas, compara llaves en el destino después de una recuperación.
- El log muestra `Last recorded offset is no longer available on the server` y se dispara la alerta `ChangekeepPositionLost`.

Probado en MongoDB, PostgreSQL y MySQL: llegan 140 de 140 filas después de descartar la posición.

Para apagar esto y que falle, pon en `recovery.snapshotMode` o `sources[].snapshotMode` otro [modo de snapshot de Debezium](https://debezium.io/documentation/reference/stable/connectors/index.html).

## Snapshot acotado

Un snapshot de recuperación lee tablas enteras. En una tabla con cientos de millones de filas eso significa horas de carga sobre la fuente y una avalancha en el destino, para recuperar los cambios de unas pocas horas.

Con un snapshot acotado, la recuperación lee solo lo que se modificó desde la posición que el conector tenía guardada. Probado en MongoDB, PostgreSQL y MySQL. Escrito para SQL Server, donde funciona de otra manera y aún no se ha ejecutado: ver [más abajo](#sql-server).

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

Para cada tabla o colección, indica el campo que guarda la fecha de la última modificación.

### Requisitos

- **El campo debe escribirse en cada inserción y actualización.** Una fila que cambia sin tocar ese campo no se vuelve a leer y su cambio se pierde. Si no puedes garantizarlo para una tabla, déjala fuera: recibe un snapshot completo.
- **El campo debe ser una fecha con zona horaria conocida.** Una fecha BSON en MongoDB, `timestamptz` en PostgreSQL, `TIMESTAMP` en MySQL. Las columnas sin zona horaria (`timestamp` en PostgreSQL, `DATETIME` en MySQL) se comparan en la zona horaria de la sesión de la base, así que solo sirven si la aplicación las escribe en esa misma zona. Ese caso no se ha probado.
- **Un índice sobre el campo**, o el snapshot acotado recorre igual toda la tabla.
- **Ninguna transacción de escritura más larga que el margen.** Una transacción pone la fecha cuando escribe y se hace visible cuando confirma. Si queda abierta más tiempo que `recovery.boundedSnapshotMarginSeconds` (10 minutos por defecto), sus filas pueden llevar una fecha anterior al corte y quedar fuera. Sube el margen por encima de tu transacción de escritura más larga.

### Cómo decide

Cada vez que arranca el pod, un init container lee la posición guardada, que contiene la hora del último cambio procesado, y fija el filtro del snapshot en esa hora menos un margen (`recovery.boundedSnapshotMarginSeconds`, 10 minutos por defecto). El margen cubre las diferencias de reloj entre la aplicación que escribe el campo de fecha y la base de datos.

| Situación | Snapshot |
|---|---|
| Primera instalación: no hay posición guardada | Todo |
| Primera carga interrumpida a medias | Todo |
| Posición guardada y aún válida | Ninguno, se retoma la transmisión |
| Posición guardada pero ya fuera del log de la base | Solo lo modificado desde la posición guardada, menos el margen |
| La posición guardada no se puede leer | Todo |
| Tabla no listada en `boundedSnapshot` | Todo, para esa tabla |

Ante la duda lee todo: el error posible es trabajo de más, nunca datos de menos.

El init container deja escrita su decisión en el log:

```
bounded snapshot: if the position is lost, only what was modified since 2026-12-09T02:19:50Z is read again
```

La política de datos personales se aplica a un snapshot acotado igual que a cualquier otro evento.

### SQL Server

!!! warning "Aún sin ejecutar"
    Como todo lo de SQL Server en este proyecto, esto está escrito y forma parte de la matriz de CI, pero nunca ha corrido. No dependas de ello antes de su primera ejecución en CI.

La posición guardada de SQL Server es un número de secuencia del log (LSN) que no trae hora, y SQL Server olvida la hora de un LSN junto con las filas de cambios. Por eso Changekeep lleva su propio reloj: en cada heartbeat el conector escribe el LSN actual y su hora de confirmación en una tabla pequeña de la base de origen. En la recuperación, el snapshot lee solo las filas modificadas desde la entrada más reciente del reloj que sea igual o anterior al LSN guardado, menos el margen.

Crea la tabla una vez en la base capturada y deja que el usuario del conector escriba en ella:

```sql
CREATE TABLE dbo.changekeep_clock (
  lsn binary(10) NOT NULL PRIMARY KEY,
  at_local datetime2 NOT NULL,
  at_utc datetime2 NOT NULL
);
GRANT SELECT, INSERT, DELETE ON dbo.changekeep_clock TO changekeep_reader;
```

| Llave | Por defecto | Descripción |
|---|---|---|
| `boundedSnapshotClock.table` | `dbo.changekeep_clock` | La tabla reloj |
| `boundedSnapshotClock.time` | `local` | `local` si la columna de fecha se escribe en la hora local del servidor (`GETDATE()`, `SYSDATETIME()`), `utc` si se escribe en UTC (`GETUTCDATE()`, `SYSUTCDATETIME()`) |
| `boundedSnapshotClock.retentionDays` | `30` | Las entradas del reloj más antiguas se borran. Déjalo más largo que la caída más larga para la que quieras una recuperación acotada |

La tabla recibe a lo más una fila por minuto. Si no tiene una entrada igual o anterior a la posición guardada, el snapshot lee todo.

Este es el único lugar donde Changekeep escribe en una base de origen.

### Límites

- Los borrados hechos durante la brecha no se recuperan, como en cualquier snapshot.
- Si un snapshot de recuperación acotado se interrumpe, el siguiente arranque lee todo. Esto se desprende del diseño y no se ha probado.
- Lee la hora desde el offset que guarda Debezium, cuyo formato no es un contrato público. En MongoDB esa hora está dentro del resume token. Si una versión futura cambia el formato, la posición no se puede leer y el conector vuelve a leer todo.

### Prueba

`./test/e2e/run.py --source postgres --sink pubsub --scenario bounded` carga 2.000 filas con fecha de dos días atrás, instala el chart y luego pierde la posición igual que la prueba de recuperación. En PostgreSQL y MySQL las filas reciben además un correo mientras el conector está caído, con una política que lo tokeniza.

| Comprobación | MongoDB | PostgreSQL | MySQL |
|---|---|---|---|
| La primera carga entrega las 2.000 filas antiguas | 2.000 de 2.000 | 2.000 de 2.000 | 2.000 de 2.000 |
| Llegan las 140 filas escritas alrededor de la caída | 140 de 140 | 140 de 140 | 140 de 140 |
| Filas antiguas leídas otra vez en la recuperación | 0 | 0 | 0 |
| Datos personales protegidos en el snapshot de recuperación | Sin comprobar | Sí | Sí |

SQL Server: aún sin ejecutar.

La misma prueba con un snapshot completo lee las 2.000 filas antiguas por segunda vez (observado en MongoDB).
