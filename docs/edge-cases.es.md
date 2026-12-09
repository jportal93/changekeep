# Casos de borde

La captura de cambios rara vez falla con ruido. Estas son las formas en que pierde datos en silencio, y cómo maneja Changekeep cada una.

## 1. Las tablas quietas congelan el offset

Un conector solo mueve su posición en el log cuando recibe un cambio. Si una tabla o colección recibe pocas escrituras, el offset guardado puede quedar horas atrás. Mientras tanto el resto de la base sigue escribiendo y el log rota (el oplog de MongoDB es una colección de tamaño fijo; el CDC de SQL Server limpia a los 3 días por defecto; MySQL purga los binlogs). Tras un reinicio, la posición guardada ya no existe y los cambios intermedios se pierden.

**Changekeep:** los heartbeats cada `heartbeat.intervalMs` mueven el offset aunque nada cambie.

## 2. Filtrar los heartbeats vuelve a congelar el offset

Descartar los registros de heartbeat con el SMT `Filter` elimina justamente el evento que lleva el nuevo offset, así que el problema de (1) regresa.

**Changekeep:** los heartbeats se enrutan con `RegexRouter` a un solo tópico (`heartbeat.topic`) que los consumidores pueden ignorar.

## 3. Borrar el offset al arrancar

Un script de arranque que borra el archivo de offsets para "partir limpio" convierte cada reinicio en un hueco.

**Changekeep:** los offsets y el historial de esquema viven en un volumen persistente que sobrevive a los reinicios y se conserva si se borra el release.

## 4. Snapshots completos después de una caída

Cuando se pierde la posición, un snapshot completo recarga tablas enteras, carga la fuente e inunda el destino.

**Changekeep:** `snapshot.mode=when_needed` hace snapshot solo cuando no hay un offset válido. La prueba de recuperación pierde la posición en MongoDB, PostgreSQL y MySQL y comprueba que cada fila llega igual. Ese snapshot lee la tabla entera, así que las filas ya entregadas llegan otra vez. En MongoDB, PostgreSQL y MySQL, `sources[].boundedSnapshot` lo limita a lo modificado desde la posición guardada: ver [Reinicios y recuperación](recovery.md#snapshot-acotado).

## 5. Los slots de replicación de PostgreSQL llenan el disco

A diferencia de otras fuentes, PostgreSQL conserva el WAL de un slot inactivo. Un conector caído por mucho tiempo puede llenar el disco de la base.

**Qué hacer:** configura `max_slot_wal_keep_size` en la base y alerta con `ChangekeepNotStreaming`.

## 6. Duplicados

La entrega es al menos una vez. Tras un reinicio, algunos eventos pueden enviarse de nuevo.

**Qué hacer:** deduplica en el destino por llave primaria y posición del log.

## 7. Actualizaciones que no cambian nada

En algunas fuentes, como MongoDB y MySQL, una actualización que escribe el mismo valor no produce evento de cambio. Un pipeline probado así parece roto.

**Qué hacer:** prueba con cambios reales.

## 8. Cambios de esquema en SQL Server

Después de un `ALTER TABLE`, SQL Server sigue capturando con la instancia de captura anterior. Las columnas nuevas no se capturan hasta que se crea una nueva instancia de captura.

**Qué hacer:** crea una nueva instancia de captura después de cada cambio de esquema.

## 9. Mensajes grandes

Un documento más grande que el límite de mensaje del destino (10 MB en Pub/Sub) detiene el conector.

**Qué hacer:** excluye los campos grandes con `field.exclude.list`, o déjalos fuera de las colecciones capturadas.

## 10. El offset no se puede escribir

Si el conector no puede escribir su archivo de offsets (permisos de volumen incorrectos, disco lleno, sistema de archivos de solo lectura), sigue transmitiendo y solo deja una advertencia en el log: `Flush of the offsets failed`. Todo parece sano hasta el siguiente reinicio, cuando el conector parte de una posición vieja o de nada.

**Changekeep:** el chart configura `fsGroup` para que el volumen sea escribible, y la alerta de logs `ChangekeepOffsetNotSaved` se dispara cuando el guardado falla.

## 11. Los eventos de cambio de esquema necesitan su propio tópico

Los conectores de MySQL y SQL Server también publican cada sentencia DDL en un tópico que se llama solo como el prefijo (`<topicPrefix>`). Si ese tópico no existe, el destino rechaza el mensaje, el conector se cae antes de guardar su primer offset, y cada reinicio repite el snapshot: las mismas filas llegan una y otra vez.

**Changekeep:** los eventos de cambio de esquema vienen apagados. Pon `sources[].schemaChanges: true` y crea el tópico `<topicPrefix>` si los necesitas.
