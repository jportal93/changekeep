# Cómo funciona

## Un conector por fuente

Por cada entrada en `sources`, el chart crea:

- un **StatefulSet** con un pod que ejecuta Debezium Server;
- un **volumen persistente** para los offsets y, en MySQL y SQL Server, el historial de esquema;
- un **ConfigMap** con la configuración del conector;
- un **Service** headless para los chequeos de salud y las métricas.

Las fuentes son independientes: un conector que falla no detiene a los demás, y cada uno puede tener sus propios recursos.

Un conector es un solo pod a propósito. Dos lectores del mismo log de cambios publicarían cada cambio dos veces, así que el chart nunca ejecuta más de una réplica por fuente.

## El camino de un cambio

1. La aplicación escribe en la base de datos.
2. La base registra el cambio en su propio log: el oplog en MongoDB, el WAL en PostgreSQL, el binlog en MySQL, las tablas de CDC en SQL Server.
3. El conector lee el log, convierte cada cambio en un evento y lo publica en la cola.
4. Cuando la cola confirma, el conector guarda su posición en el log (el *offset*) en su volumen. Esto ocurre cada 5 segundos.
5. Un servicio administrado de tu nube lleva los eventos de la cola al warehouse.

Como la posición se guarda después de publicar, una caída entre los pasos 3 y 4 hace que el conector vuelva a publicar algunos eventos al regresar. No se pierde nada; algunos eventos se repiten. Esto es entrega *al menos una vez*.

## Cómo es un evento

```json
{
  "before": null,
  "after": {"id": 42, "item": "coffee", "qty": 2},
  "source": {"db": "shop", "table": "orders", "ts_ms": 1765238400000},
  "op": "c",
  "ts_ms": 1765238400123
}
```

| Campo | Significado |
|---|---|
| `op` | `c` inserción, `u` actualización, `d` borrado, `r` fila leída por un snapshot |
| `after` | La fila después del cambio. `null` en los borrados |
| `before` | La fila antes del cambio, cuando la base la entrega |
| `source` | De dónde viene el cambio, incluida la posición en el log |
| `ts_ms` | Cuándo procesó el conector el cambio |

En MongoDB, `after` es un texto que contiene el documento como JSON.

El formato exacto es el de Debezium: consulta la [documentación de Debezium](https://debezium.io/documentation/reference/stable/connectors/index.html) de cada conector.

## Tópicos

Cada tabla o colección capturada va a su propio tópico:

| Fuente | Nombre del tópico |
|---|---|
| MongoDB | `<topicPrefix>.<base>.<colección>` |
| PostgreSQL | `<topicPrefix>.<esquema>.<tabla>` |
| MySQL | `<topicPrefix>.<base>.<tabla>` |
| SQL Server | `<topicPrefix>.<base>.<esquema>.<tabla>` |

Todos los heartbeats de todas las fuentes van a un solo tópico, `changekeep-heartbeat` por defecto. Los consumidores pueden ignorarlo.

## Heartbeats

Un conector solo mueve su posición cuando recibe un cambio. En una tabla con poca actividad, la posición guardada puede quedar horas atrás mientras el resto de la base sigue escribiendo y el log rota. Tras un reinicio, la posición guardada ya no existe.

Cada 10 segundos el conector emite un heartbeat que lleva la posición actual, así el offset sigue avanzando aunque nada cambie. Los detalles están en [Casos de borde](edge-cases.md).

## Cuando algo sale mal

| Situación | Qué ocurre |
|---|---|
| El pod se reinicia | Retoma desde el offset guardado. Algunos eventos pueden repetirse |
| La base no responde | El conector reintenta; las alertas se disparan si no se recupera |
| La posición guardada ya no está en el log de la base | El conector se reconstruye con un snapshot: ver [Reinicios y recuperación](recovery.md) |
| El destino rechaza un mensaje | El conector se detiene en vez de saltarse el cambio |
