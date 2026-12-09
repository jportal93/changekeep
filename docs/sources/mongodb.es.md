# MongoDB

Funciona con replica sets de MongoDB, clusters con sharding y MongoDB Atlas. Los cambios se leen con change streams.

| | |
|---|---|
| `type` | `mongodb` |
| Probado con | MongoDB 7, replica set con autenticación |
| Pruebas que pasan | Reinicio en los cuatro destinos, recuperación, snapshot acotado, datos personales (`drop`), rechazo sin TLS, NetworkPolicy |

## Requisitos

- **Un replica set.** Un servidor standalone no tiene oplog y no se puede capturar.
- **Un oplog lo bastante grande** para cubrir la caída más larga que quieras soportar sin snapshot. Si el conector está caído más tiempo que la ventana del oplog, tiene que [reconstruirse](../recovery.md).
- **Un usuario con permiso de lectura.** Por defecto el conector abre un change stream para todo el despliegue, lo que requiere el rol `readAnyDatabase`. Para darle menos, limita el stream a una base con `capture.scope` y `capture.target` bajo `extra`, y otorga `read` solo sobre esa base.

!!! note "Nota"
    El detalle de permisos viene de la documentación de Debezium. Las pruebas de este proyecto corren con un usuario root, así que el conjunto mínimo de roles no está verificado.

## Secret

```yaml
stringData:
  CK_CONNECTION_STRING: mongodb+srv://changekeep_reader:change-me@cluster.example.com/?authSource=admin&tls=true
```

## Valores

```yaml
sources:
  - name: orders
    type: mongodb
    topicPrefix: orders
    credentialsSecret: orders-mongodb-cdc
    include:
      databases: [shop]
      collections: [shop.orders, shop.customers]
```

| Llave | Por defecto | Descripción |
|---|---|---|
| `include.databases` | todas | Bases a capturar |
| `include.collections` | todas | Colecciones a capturar, como `base.colección` |
| `captureMode` | `change_streams_update_full` | Las actualizaciones traen el documento completo, no solo los campos cambiados |
| `tls` | `true` | Exige TLS |
| `boundedSnapshot` | ninguno | Ver [Reinicios y recuperación](../recovery.md#snapshot-acotado) |
| `pii` | ninguna | Solo está disponible `drop`: ver [Datos personales](../pii.md) |

## Cosas que conviene saber

- **`after` es un texto JSON**, no un objeto. Hay que parsearlo en el destino.
- **Una actualización que escribe el mismo valor no produce evento.** Prueba con cambios reales.
- **Un documento más grande que el límite de mensaje del destino detiene el conector** (10 MB en Pub/Sub). Excluye los campos grandes con `pii: {colección: {campo: drop}}` o déjalos fuera de las colecciones capturadas.
- **La primera carga de una colección grande necesita memoria.** En una prueba local, el primer snapshot de 300.000 documentos pequeños fue terminado por falta de memoria con 512 MB de heap de Java y un límite de 768 Mi en el contenedor. La causa no se investigó. Dale más memoria al conector para primeras cargas grandes (`sources[].resources` y `javaOpts`) y vigila el pod durante el primer arranque.
