# MySQL

Funciona con MySQL y los servicios administrados compatibles (Amazon RDS y Aurora MySQL, Cloud SQL para MySQL). Los cambios se leen del log binario (binlog).

| | |
|---|---|
| `type` | `mysql` |
| Probado con | MySQL 8 |
| Pruebas que pasan | Reinicio, recuperación, snapshot acotado, datos personales |
| Sin probar | Los servicios administrados, MariaDB |

## Requisitos

- **Binlog en formato `ROW`** con `binlog_row_image = FULL`. Es el valor por defecto en MySQL 8.
- **Retención suficiente del binlog** (`binlog_expire_logs_seconds`) para cubrir la caída más larga que quieras soportar sin snapshot.
- **Un usuario con** `SELECT`, `RELOAD`, `SHOW DATABASES`, `REPLICATION SLAVE` y `REPLICATION CLIENT`.
- **Un server ID único.** El conector se une al servidor como una réplica, y `serverId` no puede coincidir con el de ninguna otra réplica o conector.

!!! note "Nota"
    Las pruebas de este proyecto corren con el usuario `root`. Los permisos mínimos vienen de la documentación de Debezium y no están verificados.

## Secret

```yaml
stringData:
  CK_HOST: mysql.internal.example.com
  CK_PORT: "3306"
  CK_USER: changekeep_reader
  CK_PASSWORD: change-me
```

## Valores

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

| Llave | Por defecto | Descripción |
|---|---|---|
| `serverId` | obligatorio | ID numérico único entre todas las réplicas del servidor |
| `include.tables` | todas | Tablas a capturar, como `base.tabla` |
| `schemaChanges` | `false` | Publica también las sentencias DDL en el tópico `<topicPrefix>` |
| `tls` | `true` | `ssl.mode=required` |
| `boundedSnapshot` | ninguno | Tabla y columna de fecha: ver [Reinicios y recuperación](../recovery.md#snapshot-acotado) |
| `pii` | ninguna | `drop`, `mask`, `tokenize`: ver [Datos personales](../pii.md) |

## Cosas que conviene saber

- **Los eventos de cambio de esquema vienen apagados.** El conector puede publicar cada sentencia DDL en un tópico que se llama solo como el prefijo. Si ese tópico no existe, el conector se cae antes de guardar su primer offset y repite el snapshot en cada reinicio. Activa `schemaChanges` solo después de crear el tópico.
- **Una actualización que escribe el mismo valor no produce evento.**
- **El historial de esquema vive en el volumen**, junto a los offsets. Perder el volumen significa un snapshot nuevo.
- **Si los archivos de binlog se purgan** mientras el conector está caído, lo nota y se reconstruye con un snapshot. Probado: ver [Reinicios y recuperación](../recovery.md).
