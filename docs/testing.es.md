# Pruebas

`test/e2e/run.py` levanta un cluster local de minikube dedicado, instala el chart real contra una base de datos real y una cola emulada, y comprueba qué llega. Nada sale de tu máquina y no se toca ningún otro contexto de Kubernetes.

```bash
./test/e2e/run.py --source mongodb --sink pubsub
./test/e2e/run.py --source postgres --sink kafka
./test/e2e/run.py --source mysql --sink pubsub --scenario recovery
./test/e2e/run.py --source mongodb --sink pubsub --scenario bounded
./test/e2e/run.py --source postgres --sink pubsub --scenario pii
./test/e2e/run.py --source mongodb --sink pubsub --scenario tls
./test/e2e/run.py --source mongodb --sink pubsub --network-policy
./test/e2e/run.py all
./test/e2e/run.py down
```

Necesitas Docker, minikube, kubectl, Helm y Python 3.

## Qué demuestran las pruebas locales y qué no

Demuestran el comportamiento del chart y de Debezium contra motores de base de datos reales: reinicios, recuperación, enmascarado, reglas de red.

No demuestran nada que solo exista en una nube real: autenticación sin llaves, cuotas, particularidades de los servicios administrados o rendimiento con volumen. Eso aún no está verificado.

## Escenarios

### `restart`

Escribe 400 filas y borra el pod del conector a la mitad. Falla si falta una fila, si el conector no retomó desde su offset guardado, si el offset no se pudo escribir o si una credencial de base de datos aparece en los logs.

| Fuente | Destino | Resultado |
|---|---|---|
| MongoDB | Pub/Sub (emulador) | 400 de 400, sin duplicados |
| MongoDB | Kafka (Redpanda) | 400 de 400, sin duplicados |
| MongoDB | Kinesis (LocalStack) | 400 de 400, sin duplicados |
| MongoDB | Event Hubs (emulador de Microsoft) | 400 de 400, sin duplicados |
| PostgreSQL | Pub/Sub (emulador) | 400 de 400, 5 duplicados |
| PostgreSQL | Kafka (Redpanda) | 400 de 400, sin duplicados |
| MySQL | Pub/Sub (emulador) | 400 de 400, sin duplicados |
| SQL Server | Pub/Sub (emulador) | Pasa en integración continua |

### `recovery`

Detiene el conector, sigue escribiendo y hace que la base descarte la posición que el conector había guardado. Al arrancar, el conector debe notarlo, reconstruirse con un snapshot y entregar todas las filas.

| Fuente | Cómo se pierde la posición | Resultado |
|---|---|---|
| MongoDB | Se llena el oplog hasta que el resume token queda fuera | 140 de 140 |
| PostgreSQL | Se borra el slot de replicación | 140 de 140 |
| MySQL | Se purgan los archivos de binlog | 140 de 140 |

Cada ejecución repite 50 filas que ya se habían entregado.

### `bounded`

El escenario de recuperación, con 2.000 filas más antiguas en la tabla. La recuperación no debe leerlas otra vez. En PostgreSQL y MySQL comprueba además que los datos personales sigan protegidos en el snapshot de recuperación.

| Fuente | Resultado |
|---|---|
| MongoDB | 140 de 140, y 0 de los 2.000 documentos antiguos leídos otra vez |
| PostgreSQL | 140 de 140, y 0 de las 2.000 filas antiguas leídas otra vez |
| MySQL | 140 de 140, y 0 de las 2.000 filas antiguas leídas otra vez |

### `pii`

Declara una política de datos personales, escribe filas con un correo, un teléfono y una nota, actualiza una y borra otra. Falla si alguno de esos valores llega a la cola, si un campo no queda protegido exactamente como se declaró, o si la sal de tokenización aparece en los logs o en el ConfigMap.

| Fuente | Resultado |
|---|---|
| PostgreSQL | Pasa |
| MySQL | Pasa |
| MongoDB | Pasa |
| SQL Server | Pasa en integración continua |

Sin la política, la misma comprobación falla y reporta los tres valores en claro.

### `shred`

Cifra un campo con la llave de la fuente y otro con una llave por persona, guardada en un almacén de llaves. Vuelve a leer los valores con las llaves, destruye la llave de una persona y falla a menos que los valores de esa persona queden ilegibles, sus filas nuevas lleguen enmascaradas, también después de un reinicio, y nadie más se vea afectado. Luego rota la llave de la fuente y comprueba que los valores antiguos y nuevos se leen con las llaves correctas. Agrega `--kms vault` para que las llaves vayan envueltas por OpenBao y se abran con la cuenta de servicio del pod, o `--kms vault-tls` para además llegar a él sobre TLS con una autoridad certificadora privada (necesita `openssl`). Necesita `pip install -r keys/requirements.txt`. Detalles en [Cifrar y olvidar](encryption.md).

| Fuente | Resultado |
|---|---|
| PostgreSQL | Pasa |
| MySQL | Pasa |
| MongoDB | Pasa |
| SQL Server | Pasa en integración continua |

### `tls`

Exige TLS contra una base que solo habla sin cifrar. El conector debe negarse a conectar.

| Fuente | Resultado |
|---|---|
| MongoDB | Se niega |
| PostgreSQL | Se niega |

### `monitoring`

Instala el Prometheus y el Grafana incluidos con la NetworkPolicy activa. Falla a menos que Prometheus vea el conector transmitiendo, las reglas de alerta estén cargadas, Grafana muestre el dashboard y lea Prometheus sin inicio de sesión, el administrador por defecto no pueda entrar y ningún otro pod llegue al puerto de métricas. Pasa en PostgreSQL con Kafka.

### `--network-policy`

Corre el escenario de reinicio con la NetworkPolicy activa, y luego comprueba que otro pod no puede alcanzar al conector y que el conector no puede alcanzar un puerto que no está en la lista. Un pod sin la política sí alcanza ese mismo destino, así que el bloqueo viene de la política.

| Fuente | Resultado |
|---|---|
| MongoDB a Pub/Sub | Pasa |

## Licencias

El emulador de Event Hubs y SQL Server son imágenes de Microsoft que exigen aceptar sus licencias: agrega `--accept-eventhubs-eula` o `--accept-mssql-eula`.

## Integración continua

`.github/workflows/e2e.yaml` corre los mismos escenarios en cada push, más las pruebas unitarias del escaneo de datos personales y de la transformación de MongoDB, un lint del chart, una revisión de seguridad de sus manifiestos y un escaneo semanal de vulnerabilidades de la imagen de Debezium Server.

## Prueba de carga

`./test/load/run.py` mide cuánto mueve un conector y cuánto cuesta, en el mismo cluster local. Resultados y método en [Rendimiento](performance.md).
