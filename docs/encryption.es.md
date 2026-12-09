# Cifrar y olvidar

`drop`, `mask` y `tokenize` destruyen el valor. Dos acciones más lo conservan, para quienes tienen una llave:

| Acción | Qué recibe el destino | Úsala cuando |
|---|---|---|
| `encrypt` | El valor cifrado con la llave de la fuente | Unos pocos roles necesitan el valor real y nadie más debe verlo |
| `shred` | El valor cifrado con una llave que pertenece a una persona | Debes poder dejar ilegibles para siempre los datos de una persona, el derecho al olvido, sin reescribir la cola ni el data lake |

| | Estado |
|---|---|
| `encrypt` | Probado en PostgreSQL, MySQL y MongoDB. SQL Server aún sin ejecutar |
| `shred` | Probado en PostgreSQL, MySQL y MongoDB, con el almacén de llaves en PostgreSQL. SQL Server, y un almacén de llaves en MySQL, aún sin ejecutar |
| Llaves envueltas por un servicio de gestión de llaves, rotación de llaves | Disponible, ver abajo el estado de cada servicio |

## Cifrar

```yaml
sources:
  - name: crm
    type: postgres
    credentialsSecret: crm-postgres-cdc
    pii:
      public.customers:
        address: encrypt
```

Agrega la llave al Secret de credenciales de la fuente como `CK_PII_KEY`: 32 bytes aleatorios en base64.

```bash
openssl rand -base64 32
```

El destino recibe `ck1.<id de llave>.<valor cifrado>`. El id de llave dice qué llave escribió el valor; no revela la llave. El mismo valor se cifra a un texto distinto cada vez, así que no puedes cruzar ni contar por un campo cifrado: para eso usa `tokenize`.

!!! warning "Si se pierde la llave, se pierden todos los valores cifrados"
    Guarda una copia de `CK_PII_KEY` fuera del cluster. No hay forma de recuperar los valores sin ella.

## Olvidar

Cada persona recibe su propia llave, creada la primera vez que se ve uno de sus valores. Para olvidar a una persona destruyes su llave: todo lo que se cifró con ella, en la cola, en el data lake y en cada copia y respaldo de ellos, ya no se puede leer.

```yaml
sources:
  - name: crm
    type: postgres
    credentialsSecret: crm-postgres-cdc
    pii:
      public.visits:
        diagnosis: shred
        notes: shred
    piiSubjects:
      public.visits: customer_id
```

`piiSubjects` indica, para cada tabla, el campo que identifica a la persona. En MongoDB puede ser un campo anidado, como `profile.customerId`.

El destino recibe `ck2.<id de llave>.<valor cifrado>`.

### El almacén de llaves

Las llaves de las personas viven en una tabla de una base de datos que tú eliges: el almacén de llaves. Puede ser PostgreSQL, MySQL o SQL Server. Crea la tabla con [keys/schema.sql](https://github.com/jportal93/changekeep/blob/main/keys/schema.sql):

```sql
CREATE TABLE changekeep_keys (
  subject     CHAR(64)     NOT NULL PRIMARY KEY,
  key_id      CHAR(32)     NOT NULL UNIQUE,
  wrapped_key VARCHAR(255) NULL,
  created_at  TIMESTAMP    NOT NULL,
  shredded_at TIMESTAMP    NULL
);
```

En SQL Server usa `DATETIME2` en vez de `TIMESTAMP`.

Agrega al Secret de credenciales de la fuente:

| Llave | Valor |
|---|---|
| `CK_PII_KEY` | 32 bytes aleatorios en base64, igual que para `encrypt` |
| `CK_KEYSTORE_URL` | Dirección JDBC del almacén de llaves, como `jdbc:postgresql://keys.internal:5432/keys` |
| `CK_KEYSTORE_USER`, `CK_KEYSTORE_PASSWORD` | Un usuario con `SELECT` e `INSERT` sobre la tabla |

- El almacén nunca guarda una llave en claro. Cada llave va cifrada con `CK_PII_KEY`, así que leer un valor requiere el almacén y además esa llave.
- El almacén nunca guarda a la persona en claro. `subject` es el SHA-256 del ámbito y del identificador de la persona.
- **No captures el almacén de llaves con Changekeep ni con otra replicación.** Una copia de la tabla conserva las llaves que destruyes.
- Con la NetworkPolicy activa, permite la salida hacia el almacén de llaves.

### Personas entre tablas y fuentes

El ámbito decide qué identificadores son la misma persona. Por defecto es el nombre de la fuente: `customer_id = 7` en dos tablas de la misma fuente es una persona con una llave. Para compartir personas entre fuentes, dales el mismo `piiScope`:

```yaml
sources:
  - name: crm
    piiScope: customers
  - name: app
    piiScope: customers
```

### Olvidar a una persona

```bash
pip install -r keys/requirements.txt
export CK_KEYSTORE_URL=jdbc:postgresql://keys.internal:5432/keys CK_KEYSTORE_USER=... CK_KEYSTORE_PASSWORD=...

./keys/changekeep_keys.py shred --scope crm --subject 4521
```

Desde ese momento:

- Los valores ya entregados de esa persona no los puede leer nadie.
- Los cambios nuevos de esa persona llegan con el campo enmascarado (`pii.maskLength` asteriscos). Nunca se le vuelve a crear una llave, tampoco después de un reinicio.
- Un conector en marcha se entera dentro de `pii.keyStore.cacheSeconds` (60 por defecto). Lo que cifre en ese lapso usa la llave destruida, así que también es ilegible.

El usuario que destruye llaves necesita `UPDATE` sobre la tabla. El usuario del conector no.

## Llaves en un servicio de gestión de llaves

Sin esto, `CK_PII_KEY` en el Secret es la llave misma. Con un servicio de gestión de llaves (KMS), el Secret guarda la llave **envuelta** por el servicio, y el conector le pide al servicio que la abra una vez, al arrancar. Quien lea el Secret no obtiene nada sin permiso para llamar al servicio, y cada apertura queda en el registro de auditoría del servicio.

| Servicio | Estado |
|---|---|
| Vault u OpenBao, motor transit, con la cuenta de servicio del pod | Probado de punta a punta con OpenBao |
| Vault u OpenBao con un token | Probado contra OpenBao |
| Vault u OpenBao con una autoridad certificadora privada | Probado de extremo a extremo con OpenBao |
| AWS KMS | Probado contra LocalStack, que no verifica firmas. Sin ejecutar contra AWS |
| Google Cloud KMS | Escrito, comprobado solo contra un sustituto. Sin ejecutar contra Google Cloud |
| Azure Key Vault | Probado contra Lowkey Vault, un emulador, con un sustituto para el inicio de sesión. Sin ejecutar contra Azure |

=== "Vault u OpenBao"

    ```yaml
    pii:
      kms:
        provider: vault
        vault:
          address: https://vault.internal:8200
          key: changekeep
          role: changekeep
    ```

    El pod inicia sesión con su cuenta de servicio de Kubernetes (`auth: kubernetes`, el valor por defecto) y necesita una política con `update` sobre `transit/decrypt/changekeep`. Con `auth: token`, pon el token en el Secret como `CK_VAULT_TOKEN`.

    ```bash
    vault write -field=ciphertext transit/datakey/wrapped/changekeep bits=256
    ```

    Pon la salida, que empieza con `vault:v1:`, en el Secret como `CK_PII_KEY`.

    Cuando el certificado de Vault viene de una autoridad certificadora privada, entrega esa autoridad al conector:

    ```yaml
    pii:
      kms:
        vault:
          address: https://vault.internal:8200
          ca:
            secret: vault-ca
            key: ca.crt
    ```

    `ca.secret` o `ca.configMap` nombra un objeto en el namespace del release que contiene los certificados de la autoridad en PEM bajo `key` (`ca.crt` por defecto). El conector confía entonces en Vault solo si esa autoridad emitió su certificado, y la dirección debe empezar con `https://`. Después de cambiar la autoridad certificadora, reinicia el conector: se lee cuando el conector arranca.

=== "AWS KMS"

    ```yaml
    pii:
      kms:
        provider: aws
        aws:
          region: us-east-1
    ```

    El pod necesita `kms:Decrypt` sobre la llave, mediante el rol de su cuenta de servicio, EKS Pod Identity o llaves de acceso en el entorno.

    ```bash
    aws kms generate-data-key-without-plaintext --key-id alias/changekeep --key-spec AES_256 --query CiphertextBlob --output text
    ```

    Pon la salida en el Secret como `CK_PII_KEY`.

=== "Google Cloud KMS"

    ```yaml
    pii:
      kms:
        provider: gcp
        gcp:
          key: projects/my-project/locations/global/keyRings/changekeep/cryptoKeys/pii
    ```

    El pod necesita `roles/cloudkms.cryptoKeyDecrypter` sobre la llave, mediante Workload Identity.

    ```bash
    openssl rand 32 | gcloud kms encrypt --location global --keyring changekeep --key pii --plaintext-file - --ciphertext-file - | base64 | tr -d '\n'
    ```

    Pon la salida en el Secret como `CK_PII_KEY`.

=== "Azure Key Vault"

    ```yaml
    pii:
      kms:
        provider: azure
        azure:
          vaultUrl: https://my-vault.vault.azure.net
          key: changekeep
    serviceAccount:
      annotations:
        azure.workload.identity/client-id: <id de cliente de la identidad>
    podLabels:
      azure.workload.identity/use: "true"
    ```

    La llave en el vault es una llave RSA. La identidad del pod necesita la operación de descifrado sobre ella, por ejemplo el rol Key Vault Crypto User, mediante workload identity. Sin workload identity, pon `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` y `AZURE_CLIENT_SECRET` en el Secret.

    ```bash
    az keyvault key encrypt --vault-name my-vault --name changekeep --algorithm RSA-OAEP-256 --data-type base64 \
      --value "$(openssl rand -base64 32)" --query "join(' ', [kid, result])" -o tsv
    ```

    Pon la salida en el Secret como `CK_PII_KEY`. Es el identificador de la llave, un espacio y la llave envuelta. El identificador lleva la versión de la llave del vault: Key Vault solo abre una llave envuelta con la versión que la envolvió, así que después de rotar la llave del vault las llaves envueltas antiguas se siguen abriendo.

- Si el servicio no responde o se niega, el conector no arranca. Nunca recurre a otra llave.
- Al servicio solo se le llama al arrancar. Un conector en marcha mantiene la llave abierta en memoria.
- Rotar la llave dentro del servicio no requiere nada de Changekeep: el servicio sigue abriendo lo que envolvió antes. En Azure esto se cumple porque la llave envuelta lleva su identificador de llave.
- Con la NetworkPolicy activa, permite la salida hacia el servicio.
- Sin `pii.kms.vault.ca`, Vault debe presentar un certificado en el que Java confíe por defecto. Un certificado en el que el conector no confía lo detiene al arrancar, con un mensaje que lo dice.

Para leer valores, abre la llave con el servicio y entrégasela a la herramienta:

```bash
export CK_PII_KEY=$(vault write -field=plaintext transit/decrypt/changekeep ciphertext="$WRAPPED")
export CK_PII_KEY=$(aws kms decrypt --ciphertext-blob fileb://<(echo "$WRAPPED" | base64 -d) --query Plaintext --output text)
export CK_PII_KEY=$(echo "$WRAPPED" | base64 -d | gcloud kms decrypt --location global --keyring changekeep --key pii --ciphertext-file - --plaintext-file - | base64)
export CK_PII_KEY=$(az keyvault key decrypt --id "<id de llave>" --algorithm RSA-OAEP-256 --data-type base64 --value "<llave envuelta>" --query result -o tsv)
```

## Rotar la llave

Cada valor lleva el identificador de la llave que lo escribió, así que llaves antiguas y nuevas pueden convivir.

1. Crea una llave nueva. Ponla en el Secret como `CK_PII_KEY` y mueve la anterior a `CK_PII_KEYS_OLD` (varias llaves anteriores se separan con comas). Reinicia el conector: `kubectl rollout restart statefulset/<nombre>`. Desde aquí, los valores nuevos usan la llave nueva.
2. Si usas `shred`, envuelve las llaves de las personas con la llave nueva. Ejecútalo con ambas llaves en el entorno:

    ```bash
    export CK_PII_KEY=<nueva> CK_PII_KEYS_OLD=<anterior>
    ./keys/changekeep_keys.py rewrap
    ```

3. Quita `CK_PII_KEYS_OLD` del Secret del conector y reinícialo. El conector ya no tiene la llave anterior.

**La rotación protege lo que se escribe desde ahora.** Los valores ya entregados siguen cifrados con la llave anterior, porque la cola y el data lake no se reescriben. Quien necesite leerlos conserva la llave anterior, en `CK_PII_KEYS_OLD` cuando usa la herramienta. Los valores cifrados para una persona (`shred`) no se ven afectados: su llave es la de la persona, solo cambia su envoltura.

Si el conector encuentra a una persona cuya llave fue envuelta con una llave que no tiene, se detiene y nombra el identificador de la llave que falta.

## Leer valores cifrados

```bash
export CK_PII_KEY=...
./keys/changekeep_keys.py decrypt ck1.1a2b3c4d.AbCd...
bq query --format=csv 'select diagnosis from lake.visits' | ./keys/changekeep_keys.py decrypt
```

Un valor cuya llave fue destruida imprime `(key destroyed)`.

Para leer valores desde tu propio código, el formato es:

- `<data>` es base64 seguro para URL, sin relleno, de: 24 bytes aleatorios, luego el texto cifrado con AES-256-GCM y su etiqueta de 16 bytes.
- La llave de cada valor es `HMAC-SHA256(llave, "changekeep-v1" + primeros 12 bytes aleatorios)`. Los otros 12 bytes aleatorios son el nonce. No hay datos asociados.
- Para `ck1.<id de llave>.<data>`, `llave` es la llave de la fuente con ese id. El id de una llave son los primeros 8 caracteres hexadecimales de `SHA-256("changekeep-key-id" + llave)`.
- Para `ck2.<id de llave>.<data>`, `llave` es la llave de la persona: lee `wrapped_key` del almacén por `key_id`. Está escrita como `<id de la llave de la fuente>.<data>`; abre `<data>` de la misma forma con esa llave de la fuente.

Derivar una llave por valor permite que una llave cifre cualquier cantidad de valores. El formato es propio de Changekeep: las funciones de cifrado de BigQuery y de otros warehouses no lo leen.

## Si algo falla

Changekeep se detiene en vez de entregar un valor en claro, y continúa desde la misma posición cuando se corrige la causa.

| Situación | Qué pasa |
|---|---|
| No se puede llegar al almacén de llaves | El conector se detiene y el pod se reinicia hasta que el almacén vuelve. No se pierde nada. Probado en PostgreSQL |
| Una columna a cifrar no es de texto (fuentes SQL) | El conector se detiene y nombra la columna. Usa `drop` para ella |
| Una columna a cifrar es parte de la llave primaria | El conector se detiene y nombra la columna |
| La fila no tiene valor en el campo que identifica a la persona | El campo se enmascara |
| `CK_PII_KEY` no es la llave con la que se escribió el almacén | El conector se detiene |

Una alerta sobre reinicios del conector cubre todos estos casos.

## Qué no hace

- **Sin un servicio de gestión de llaves, la llave es un valor en un Secret de Kubernetes.** Quien pueda leer ese Secret puede leer todos los campos `encrypt` y, con el almacén, todos los campos `shred`.
- **Con uno, la llave abierta sigue viviendo en la memoria del pod**, y quien pueda llamar al servicio como el pod puede abrirla.
- **La rotación no vuelve a cifrar lo ya entregado.**
- **Olvidar solo cubre los campos `shred`.** Los demás campos de esa persona, sus tokens (un token sigue siendo un dato personal) y lo que alguien haya descifrado y guardado en otro lugar no se ven afectados.
- **Un respaldo del almacén de llaves conserva las llaves destruidas.** Restaurar un respaldo antiguo las trae de vuelta. Deja que los respaldos del almacén expiren pronto y no restaures uno sobre datos más nuevos.
- **Si se pierde el almacén de llaves, se pierden todos los valores `shred`.** Por eso necesita respaldos, lo que choca con el punto anterior: decide la retención a propósito.
- **En las fuentes SQL solo se pueden cifrar columnas de texto simple.** Números, fechas y columnas JSON o UUID no. En MongoDB se puede cifrar cualquier valor, y se escribe como texto.
- **Los valores cifrados son más largos** que el original: unos 60 caracteres más un tercio del largo del valor.
- **Si el campo que identifica a la persona cambia en una fila**, los valores posteriores usan la llave de la nueva persona.
- **El rendimiento no se ha medido.** Cada valor cuesta un cifrado, y cada persona una lectura del almacén por cada `cacheSeconds`.
- **El escaneo no propone estas acciones.** [Encontrar datos personales](scan.md) propone `drop`, `mask` y `tokenize`; elegir `encrypt` o `shred` es decisión tuya.
- Los mensajes de la herramienta de llaves están en inglés.

## Cómo se prueba

`./test/e2e/run.py --source postgres --sink pubsub --scenario shred` instala el chart con un almacén de llaves, escribe filas de cinco personas y las vuelve a leer con las llaves. Luego destruye la llave de una persona y falla a menos que:

- los valores anteriores de esa persona ya no se puedan leer, y los de las demás sí;
- las filas nuevas de esa persona lleguen enmascaradas, también después de borrar el pod del conector;
- no se cree una llave nueva para esa persona;
- ningún valor, llave ni contraseña aparezca en la cola, los logs o el ConfigMap.

Luego rota la llave de la fuente, vuelve a envolver las llaves de las personas, quita la llave antigua del conector y comprueba que los valores nuevos y antiguos se siguen leyendo con las llaves correctas. Con `--kms vault` las llaves van envueltas por OpenBao y se abren con la cuenta de servicio del pod: esa variante pasa en PostgreSQL. Con `--kms vault-tls` se llega a OpenBao sobre TLS con una autoridad certificadora creada para la ejecución, montada por el chart: también pasa en PostgreSQL.

| Fuente | Resultado |
|---|---|
| PostgreSQL | Pasa |
| MySQL | Pasa |
| MongoDB | Pasa |
| SQL Server | Aún sin ejecutar |

Las transformaciones tienen 140 comprobaciones propias (`./test/transform/run.sh`), `./test/transform/kms.sh` abre llaves con LocalStack, OpenBao (también sobre TLS con su propia autoridad certificadora) y Lowkey Vault corriendo en local, y la herramienta de llaves se prueba contra una segunda implementación del formato (`python -m unittest discover keys`).
