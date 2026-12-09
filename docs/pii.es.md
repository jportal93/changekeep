# Protección de datos personales

La captura de cambios copia todo, incluidos los datos personales. Las leyes de protección de datos (GDPR, LGPD, la Ley 21.719 de Chile) exigen saber a dónde van los datos personales y limitar quién puede leerlos. Changekeep protege los campos que declares antes de que el evento salga del conector, así la cola y el data lake nunca reciben el valor original.

| | Estado |
|---|---|
| `drop`, `mask` y `tokenize` en todas las fuentes | Disponible, probado en MongoDB, PostgreSQL y MySQL. SQL Server aún sin ejecutar |
| `encrypt` y `shred` | Disponible, ver [Cifrar y olvidar](encryption.md) |
| Detección asistida de datos personales | Disponible como script, ver [Encontrar datos personales](scan.md) |

El chart se niega a instalar una política que no puede cumplir: una acción que no está disponible para una fuente falla en `helm install`, nunca se ignora.

## Declarar la política

Bajo cada fuente, lista las tablas y la acción para cada campo. Las tablas usan los mismos nombres que en `include`.

```yaml
sources:
  - name: crm
    type: postgres
    topicPrefix: crm
    credentialsSecret: crm-postgres-cdc
    include:
      tables: [public.customers]
    pii:
      public.customers:
        email: tokenize
        phone: mask
        notes: drop
```

| Acción | Qué recibe el destino | Úsala cuando |
|---|---|---|
| `drop` | Nada: el campo se quita del evento | El análisis no necesita el campo |
| `mask` | Una cantidad fija de asteriscos (`pii.maskLength`, 10 por defecto) | Basta con saber que el campo existe |
| `tokenize` | El SHA-256 de una sal secreta más el valor, como 64 caracteres hexadecimales. El mismo valor siempre da el mismo token | Cruzas o cuentas por el campo sin leerlo |

Hay un ejemplo completo en [examples/pii.yaml](https://github.com/jportal93/changekeep/blob/main/examples/pii.yaml).

La política se aplica al snapshot inicial, a las inserciones, actualizaciones y borrados, y a las imágenes de antes y después de cada cambio.

## MongoDB

`drop` lo hace el conector. `mask` y `tokenize` los hace una transformación propia de Changekeep, porque el conector de MongoDB no trae enmascarado.

- **Campos anidados.** `contact.phone` protege `phone` dentro de `contact` y conserva el resto.
- **Arreglos.** Una ruta que cruza un arreglo se aplica a cada elemento: `contacts.value` protege `value` en cada documento de `contacts`. Un campo protegido que contiene un arreglo de valores se protege valor por valor.
- **Actualizaciones.** Los campos de `updateDescription.updatedFields` también se protegen, ya sea que la actualización nombre el campo (`contact.phone`), una posición de un arreglo (`contacts.1.value`) o el documento padre completo.
- **Valores que no son texto.** `mask` reemplaza cualquier valor, de cualquier tipo, por los asteriscos. `tokenize` calcula el hash de la forma en texto de números, fechas y booleanos, y escribe el token como texto. Un destino que esperaba un número recibe texto.
- **El token es el mismo que en las fuentes SQL**: SHA-256 de la sal más el valor. El mismo correo da el mismo token en PostgreSQL y en MongoDB cuando ambos usan la misma sal.
- **`_id` no se puede proteger.** Es la llave del evento. El chart lo rechaza.
- **Si un documento no se puede leer, el conector se detiene.** Nunca entrega un evento sin la protección que declaraste. El error nombra la colección y no cita el documento.

La transformación es un conjunto de archivos Java que viaja dentro del chart, y que también usan `encrypt` y `shred` en todas las fuentes. Un init container los compila al arrancar con el compilador que trae la imagen de Debezium Server, en unos dos segundos. No se descarga nada y no hay una imagen adicional. Si se usa una imagen sin compilador, el pod no arranca.

No cubierto: nombres de campo que contienen un punto, y la transformación `ExtractNewDocumentState`, que Changekeep no configura.

## La sal

`tokenize` necesita una sal secreta. Agrégala al Secret de credenciales de la fuente como `CK_PII_SALT`: al menos 32 caracteres, solo letras, dígitos, `-` y `_`.

```bash
openssl rand -hex 32
```

- La sal nunca se escribe en el ConfigMap. En las fuentes SQL un init container la lee del Secret y escribe la configuración final en un volumen en memoria; en MongoDB la transformación la lee del entorno.
- En las fuentes SQL Debezium imprime su configuración al arrancar, y la sal es parte de ella. En esas fuentes, cuando tokenizan, Changekeep silencia ese logger (`io.debezium.connector.common.BaseSourceTask`), así que también se pierden sus líneas de avance ("records sent", "Found previous partition offset"). Las métricas entregan la misma información.
- Usa la misma sal en dos fuentes si necesitas que sus tokens coincidan, por ejemplo para cruzar clientes entre bases.
- Cambiar la sal cambia todos los tokens. Las filas que ya están en el destino conservan los antiguos.

## Lo que esto no hace

- **Los tokens son seudónimos, no datos anónimos.** Quien tenga la sal puede probar valores contra un token, y los valores con pocas posibilidades, como teléfonos o números de identidad, se pueden recuperar así. Cuida la sal como una contraseña, y sigue tratando los datos tokenizados como datos personales ante la ley.
- **No protege lo que no declaraste.** Una columna nueva con correos viaja en claro hasta que la agregues a la política. Revisa la política en cada cambio de esquema.
- **No mira dentro de los valores.** Un número de identidad escrito en un campo de texto libre que no declaraste no se detecta.
- **En las fuentes SQL, `mask` y `tokenize` solo funcionan en columnas de texto.** Los números y las fechas quedan intactos: usa `drop` para ellos. Si la columna tiene un largo máximo menor a 64, el token se corta para que quepa.
- **Las columnas de llave primaria no están cubiertas.** La llave de cada mensaje se construye a partir de la llave primaria, y proteger columnas de llave no se ha probado. No uses datos personales como llave primaria en las tablas capturadas.
- **No limpia el historial.** Los eventos entregados antes de agregar un campo a la política quedan como estaban en la cola y en el data lake.
- **Los eventos de cambio de esquema** (`sources[].schemaChanges`) llevan nombres de columnas, nunca valores.

## Cómo se prueba

`./test/e2e/run.py --source postgres --sink pubsub --scenario pii` instala el chart con una política, escribe filas con un correo, un teléfono y una nota, actualiza una y borra otra. La prueba falla si:

- alguno de los tres valores aparece en cualquier parte de lo que recibió la cola, incluidas las filas del snapshot;
- un campo tokenizado no es exactamente el SHA-256 de la sal más el valor;
- un campo enmascarado no es la cantidad fija de asteriscos, o un campo eliminado está presente;
- la sal aparece en los logs del conector o en el ConfigMap.

La transformación de MongoDB tiene además sus propias pruebas, con comprobaciones sobre campos anidados, arreglos, actualizaciones, tipos y errores: `./test/transform/run.sh`.

La misma ejecución sin la política falla y reporta los tres valores en claro, así que la comprobación sí detecta una fuga.

| Fuente | Resultado |
|---|---|
| PostgreSQL | Pasa |
| MySQL | Pasa |
| MongoDB (`tokenize`, `mask` en un campo anidado, `drop`) | Pasa |
| SQL Server | Aún sin ejecutar |

## Hoja de ruta

- Ejecuciones contra AWS, Azure y Google Cloud para las llaves de `encrypt` y `shred`.
- Máscaras parciales, como `j***@example.com`.

## Base

- TLS en cada tramo: fuente, conector, cola, destino.
- Cifrado en reposo con llaves administradas por el cliente en la cola y en el data lake.
- Auditoría de quién lee los campos protegidos en el destino.
