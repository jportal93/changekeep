# Rendimiento

Lo que movió un conector en una prueba de carga en un laptop. Los números no son una promesa para tu ambiente: muestran el orden de magnitud y cuánto cuesta cada política de datos personales.

## Resultados

Un conector con los recursos que el chart pide por defecto: 100m de CPU y 512Mi solicitados, límite de memoria de 1Gi, sin límite de CPU, `-Xms256m -Xmx768m`.

### Puesta al día

Se detiene el conector, se escriben 300.000 filas y el conector vuelve a arrancar. Es la velocidad con que vacía el atraso.

| Fuente | Política | Cambios por segundo | Núcleos de CPU usados | Segundos de CPU por millón de cambios | Memoria máxima |
|---|---|---|---|---|---|
| PostgreSQL | Ninguna | 18.300 | 1,7 | 95 | 542 MiB |
| PostgreSQL | Mask, tokenize, drop | 19.300 | 2,2 | 114 | 528 MiB |
| PostgreSQL | Encrypt y shred | 16.900 | 2,3 | 136 | 563 MiB |
| MongoDB | Ninguna | 17.400 | 1,9 | 109 | 617 MiB |
| MongoDB | Mask, tokenize, drop | 16.400 | 2,1 | 127 | 607 MiB |
| MongoDB | Encrypt y shred | 14.500 | 2,3 | 156 | 676 MiB |

### Escritura estable

Se escriben unas 470 filas por segundo durante un minuto. La demora es el tiempo desde el commit en la base de datos hasta que el destino guarda el cambio.

| Fuente | Política | Demora, mediana | Demora, 95% | Demora, 99% | Núcleos de CPU usados |
|---|---|---|---|---|---|
| PostgreSQL | Ninguna | 0,61 s | 0,96 s | 0,97 s | 0,08 |
| PostgreSQL | Mask, tokenize, drop | 0,58 s | 0,92 s | 0,98 s | 0,09 |
| PostgreSQL | Encrypt y shred | 0,64 s | 0,96 s | 1,02 s | 0,11 |
| MongoDB | Ninguna | 0,31 s | 0,54 s | 0,57 s | 0,10 |
| MongoDB | Mask, tokenize, drop | 0,31 s | 0,54 s | 0,58 s | 0,12 |
| MongoDB | Encrypt y shred | 0,31 s | 0,55 s | 0,58 s | 0,14 |

Cada ejecución entregó cada cambio exactamente una vez: 300.000 de 300.000 en la puesta al día y 30.000 de 30.000 en la fase estable.

## Qué dicen los números

- En la puesta al día, un conector usó unos dos núcleos de CPU. Con un límite de CPU menor, espera menos.
- Cifrar dos campos por cambio y mantener una llave por persona, para 1.000 personas, costó cerca de 45% más CPU por cambio que sin política, y entre 8% y 17% de la velocidad de puesta al día.
- Mask, tokenize y drop costaron cerca de 20% más CPU por cambio. La velocidad de puesta al día de PostgreSQL con y sin ellas difiere menos que la variación entre ejecuciones.
- La memoria se mantuvo bajo 700 MiB, dentro del límite por defecto de 1Gi.
- A ritmo estable el conector usó cerca de un décimo de núcleo, y un cambio llegó al destino en alrededor de un segundo o menos.

## Cómo se midió

- Cada caso se ejecutó una vez. Trata las diferencias bajo 10% como ruido.
- Máquina: laptop Apple M2 Max, minikube sobre Docker con 4 CPU y 6 GB para todo el cluster: la base de datos, el destino y el conector los comparten.
- Destino: API de Kafka servida por un nodo de Redpanda en modo de desarrollo. Cada cambio pesa entre 3 y 4 KB de JSON, con su esquema.
- Cada fila lleva unos 200 bytes de datos. Solo inserciones.
- La velocidad se cuenta en el destino, desde el primer cambio que llega hasta el último. No incluye el arranque del conector: el primer cambio llegó entre 7 y 11 segundos después de crear el pod.
- La CPU y la memoria vienen del grupo de control del contenedor del conector.
- En PostgreSQL la demora parte en la hora de commit que informa la base de datos. En MongoDB parte cuando el escritor arma el documento, un poco antes del commit.
- El almacén de llaves de `shred` es un PostgreSQL en el mismo cluster. La llave de la fuente está en el Secret, sin servicio de gestión de llaves: a ese servicio solo se le llama cuando el conector arranca.

## Sin medir

- Ninguna nube: bases de datos administradas, Pub/Sub, Kinesis, Event Hubs, distancia de red entre la base de datos y el conector.
- MySQL y SQL Server.
- Actualizaciones y borrados, filas anchas, documentos grandes, muchas tablas.
- El snapshot inicial y el snapshot acotado.
- Ritmos sostenidos sobre 500 cambios por segundo, y ejecuciones de más de un minuto.
- Varios conectores a la vez.

## Ejecútala

```bash
./test/load/run.py --source postgres --profile all
./test/load/run.py --source mongodb --profile encrypt --rows 100000 --rate 1000 --seconds 120
```

Usa el mismo cluster local que las [pruebas de extremo a extremo](testing.md). `--out results.json` escribe los resultados en un archivo. No forma parte de la integración continua: en ejecutores compartidos los números dirían poco.
