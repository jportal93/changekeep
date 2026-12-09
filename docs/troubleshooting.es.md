# Solución de problemas

Empieza por aquí:

```bash
kubectl -n cdc get pods
kubectl -n cdc describe pod changekeep-<fuente>-0
kubectl -n cdc logs changekeep-<fuente>-0 -c debezium | grep -E '"level":"(ERROR|WARN)"'
kubectl -n cdc logs changekeep-<fuente>-0 -c debezium --previous
```

Los logs son JSON. `--previous` muestra el log del contenedor antes de su último reinicio, que es donde está la causa de un ciclo de caídas.

## El pod no arranca

| Síntoma | Causa | Solución |
|---|---|---|
| El pod queda en `Pending` | No hay StorageClass, o no se puede crear el volumen | Configura `storage.storageClass` |
| Falla el init container `jmx-exporter` | El cluster no puede descargar el agente de métricas, o su checksum no coincide | Permite el acceso a Maven Central, o construye `images/Dockerfile` y pon `metrics.jmxExporter.download=false` |
| Falla el init container `config` con `CK_PII_SALT must be at least 32 characters` | La sal falta en el Secret o tiene otros caracteres | Ver [Datos personales](pii.md#la-sal) |
| `secret "..." not found` | El Secret indicado en `credentialsSecret` no está en el namespace del release | Créalo ahí |

## El pod se reinicia en ciclo

| Mensaje en el log | Causa | Solución |
|---|---|---|
| `NOT_FOUND` | Un tópico o stream no existe | Crea un tópico por tabla capturada y el de heartbeats |
| `PERMISSION_DENIED` | La identidad del conector no puede publicar | Otorga permiso de publicación sobre los tópicos |
| `The server does not support SSL`, o un error de handshake TLS | Se exige TLS y la base no lo ofrece | Habilita TLS en la base. `tls: false` solo para pruebas locales |
| `Connection string has invalid key value pair` | Event Hubs: la cadena de conexión termina en `;` o contiene `EntityPath` | Quita ambos |
| `IllegalArgumentException` que menciona la partition key | Event Hubs: llave de mensaje de más de 128 caracteres | El chart ya aplica un hash a la llave. Revisa que `extra` no pise `hashmessagekeyfunction` |
| Falla de autenticación | Usuario o clave incorrectos en el Secret | Corrige el Secret y borra el pod |
| Terminado con `OOMKilled` (en `kubectl describe pod`) | Memoria insuficiente, típicamente durante una primera carga grande | Sube `resources.limits.memory` y el heap en `javaOpts` |

Si el mismo snapshot se repite en cada reinicio, el conector se está cayendo antes de guardar su primer offset. La causa es una de las filas de arriba.

## El pod corre pero no llegan eventos

| Revisa | Significado |
|---|---|
| ¿La tabla está en `include`? | Los nombres son `base.colección`, `esquema.tabla` o `base.tabla` según la fuente |
| ¿La fila cambió de verdad? | MongoDB y MySQL no emiten nada si una actualización escribe el mismo valor |
| PostgreSQL: ¿la tabla está en la publicación? | Con `publicationAutocreateMode: disabled` la publicación la mantienes tú |
| SQL Server: ¿CDC está habilitado en esa tabla? | ¿Y SQL Server Agent está corriendo? |
| ¿El tópico de heartbeats recibe mensajes? | Si los recibe, el conector está vivo y conectado a ambos lados |

## Los eventos llegan dos veces

Es lo esperado tras un reinicio o una recuperación: la entrega es al menos una vez. Deduplica en el destino por llave primaria y posición del log.

## `Flush of the offsets failed`

El conector no puede escribir su posición en el volumen: permisos incorrectos, disco lleno o sistema de archivos de solo lectura. Sigue transmitiendo y solo deja esta advertencia en el log, así que todo parece sano hasta el siguiente reinicio, que pierde o repite cambios. Arregla el volumen antes de reiniciar. La alerta `ChangekeepOffsetNotSaved` lo vigila.

## El conector se reconstruyó con un snapshot

`Last recorded offset is no longer available on the server` significa que la base descartó la posición guardada mientras el conector estaba caído o detenido. Ver [Reinicios y recuperación](recovery.md). Para que ocurra menos, aumenta la retención del log en la fuente y alerta cuando un conector se detenga.

## Empezar de cero

Para que una fuente olvide su posición y cargue todo otra vez:

```bash
kubectl -n cdc scale statefulset changekeep-<fuente> --replicas=0
kubectl -n cdc delete pvc data-changekeep-<fuente>-0
kubectl -n cdc scale statefulset changekeep-<fuente> --replicas=1
```

El nombre del volumen sigue al nombre del release; puedes listarlos con `kubectl -n cdc get pvc`. En PostgreSQL borra además el slot de replicación mientras el conector está detenido, para que se cree de nuevo desde la posición actual.

!!! warning "Atención"
    Esto publica otra vez todas las filas capturadas.
