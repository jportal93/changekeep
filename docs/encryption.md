# Encrypt and forget

`drop`, `mask` and `tokenize` destroy the value. Two more actions keep it, for the people who hold a key:

| Action | What the destination receives | Use it when |
|---|---|---|
| `encrypt` | The value encrypted with the key of the source | A few roles need the real value, and everyone else must not see it |
| `shred` | The value encrypted with a key that belongs to one person | You must be able to make one person's data unreadable for good, the right to be forgotten, without rewriting the queue or the data lake |

| | Status |
|---|---|
| `encrypt` | Tested on PostgreSQL, MySQL and MongoDB. SQL Server not run yet |
| `shred` | Tested on PostgreSQL, MySQL and MongoDB, with the key store in PostgreSQL. SQL Server, and a key store in MySQL, not run yet |
| Keys wrapped by a key management service, key rotation | Available, see the status of each service below |

## Encrypt

```yaml
sources:
  - name: crm
    type: postgres
    credentialsSecret: crm-postgres-cdc
    pii:
      public.customers:
        address: encrypt
```

Add the key to the source's credentials Secret as `CK_PII_KEY`: 32 random bytes in base64.

```bash
openssl rand -base64 32
```

The destination receives `ck1.<key id>.<encrypted value>`. The key id says which key wrote the value; it does not reveal the key. The same value encrypts to a different text every time, so you cannot join or count by an encrypted field: use `tokenize` for that.

!!! warning "If the key is lost, every encrypted value is lost"
    Keep a copy of `CK_PII_KEY` outside the cluster. There is no way to recover the values without it.

## Shred

Each person gets their own key, created the first time one of their values is seen. To forget a person you destroy their key: everything that was encrypted with it, in the queue, in the data lake and in every copy and backup of them, can no longer be read.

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

`piiSubjects` names, for each table, the field that identifies the person. In MongoDB it can be a nested field, such as `profile.customerId`.

The destination receives `ck2.<key id>.<encrypted value>`.

### The key store

The keys of the people live in a table of a database that you choose: the key store. It can be PostgreSQL, MySQL or SQL Server. Create the table with [keys/schema.sql](https://github.com/jportal93/changekeep/blob/main/keys/schema.sql):

```sql
CREATE TABLE changekeep_keys (
  subject     CHAR(64)     NOT NULL PRIMARY KEY,
  key_id      CHAR(32)     NOT NULL UNIQUE,
  wrapped_key VARCHAR(255) NULL,
  created_at  TIMESTAMP    NOT NULL,
  shredded_at TIMESTAMP    NULL
);
```

In SQL Server use `DATETIME2` instead of `TIMESTAMP`.

Add to the source's credentials Secret:

| Key | Value |
|---|---|
| `CK_PII_KEY` | 32 random bytes in base64, as for `encrypt` |
| `CK_KEYSTORE_URL` | JDBC address of the key store, such as `jdbc:postgresql://keys.internal:5432/keys` |
| `CK_KEYSTORE_USER`, `CK_KEYSTORE_PASSWORD` | A user that can `SELECT` and `INSERT` on the table |

- The store never holds a key in clear. Each key is itself encrypted with `CK_PII_KEY`, so reading a value needs both the store and that key.
- The store never holds the person in clear. `subject` is the SHA-256 of the scope and the person's identifier.
- **Do not capture the key store with Changekeep or any other replication.** A copy of the table keeps the keys you destroy.
- With the NetworkPolicy on, allow egress to the key store.

### People across tables and sources

The scope decides which identifiers are the same person. By default it is the source name: `customer_id = 7` in two tables of the same source is one person with one key. To share people between sources, give them the same `piiScope`:

```yaml
sources:
  - name: crm
    piiScope: customers
  - name: app
    piiScope: customers
```

### Forgetting a person

```bash
pip install -r keys/requirements.txt
export CK_KEYSTORE_URL=jdbc:postgresql://keys.internal:5432/keys CK_KEYSTORE_USER=... CK_KEYSTORE_PASSWORD=...

./keys/changekeep_keys.py shred --scope crm --subject 4521
```

From that moment:

- Values already delivered for that person cannot be read by anyone.
- New changes of that person arrive with the field masked (`pii.maskLength` asterisks). No new key is ever created for them, also after a restart.
- A running connector learns about it within `pii.keyStore.cacheSeconds` (60 by default). What it encrypts in between uses the destroyed key, so it is unreadable too.

The user that destroys keys needs `UPDATE` on the table. The connector's user does not.

## Keys in a key management service

Without this, `CK_PII_KEY` in the Secret is the key itself. With a key management service, the Secret holds the key **wrapped** by the service, and the connector asks the service to open it once, when it starts. Whoever reads the Secret gets nothing without permission to call the service, and every opening is in the service's audit log.

| Service | Status |
|---|---|
| Vault or OpenBao, transit engine, with the pod's service account | Tested end to end with OpenBao |
| Vault or OpenBao with a token | Tested against OpenBao |
| Vault or OpenBao with a private certificate authority | Tested end to end with OpenBao |
| AWS KMS | Tested against LocalStack, which does not verify signatures. Not run against AWS |
| Google Cloud KMS | Written, checked only against a stand-in. Not run against Google Cloud |
| Azure Key Vault | Tested against Lowkey Vault, an emulator, with a stand-in for the sign-in. Not run against Azure |

=== "Vault or OpenBao"

    ```yaml
    pii:
      kms:
        provider: vault
        vault:
          address: https://vault.internal:8200
          key: changekeep
          role: changekeep
    ```

    The pod logs in with its Kubernetes service account (`auth: kubernetes`, the default) and needs a policy with `update` on `transit/decrypt/changekeep`. With `auth: token`, put the token in the Secret as `CK_VAULT_TOKEN`.

    ```bash
    vault write -field=ciphertext transit/datakey/wrapped/changekeep bits=256
    ```

    Put the output, which starts with `vault:v1:`, in the Secret as `CK_PII_KEY`.

    When Vault's certificate comes from a private certificate authority, give that authority to the connector:

    ```yaml
    pii:
      kms:
        vault:
          address: https://vault.internal:8200
          ca:
            secret: vault-ca
            key: ca.crt
    ```

    `ca.secret` or `ca.configMap` names an object in the namespace of the release that holds the authority's certificates in PEM under `key` (`ca.crt` by default). The connector then trusts Vault only if that authority issued its certificate, and the address must start with `https://`. After changing the certificate authority, restart the connector: it is read when the connector starts.

=== "AWS KMS"

    ```yaml
    pii:
      kms:
        provider: aws
        aws:
          region: us-east-1
    ```

    The pod needs `kms:Decrypt` on the key, through the role of its service account, EKS Pod Identity or access keys in the environment.

    ```bash
    aws kms generate-data-key-without-plaintext --key-id alias/changekeep --key-spec AES_256 --query CiphertextBlob --output text
    ```

    Put the output in the Secret as `CK_PII_KEY`.

=== "Google Cloud KMS"

    ```yaml
    pii:
      kms:
        provider: gcp
        gcp:
          key: projects/my-project/locations/global/keyRings/changekeep/cryptoKeys/pii
    ```

    The pod needs `roles/cloudkms.cryptoKeyDecrypter` on the key, through Workload Identity.

    ```bash
    openssl rand 32 | gcloud kms encrypt --location global --keyring changekeep --key pii --plaintext-file - --ciphertext-file - | base64 | tr -d '\n'
    ```

    Put the output in the Secret as `CK_PII_KEY`.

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
        azure.workload.identity/client-id: <client id of the identity>
    podLabels:
      azure.workload.identity/use: "true"
    ```

    The key in the vault is an RSA key. The identity of the pod needs the decrypt operation on it, for example the role Key Vault Crypto User, through workload identity. Without workload identity, put `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and `AZURE_CLIENT_SECRET` in the Secret.

    ```bash
    az keyvault key encrypt --vault-name my-vault --name changekeep --algorithm RSA-OAEP-256 --data-type base64 \
      --value "$(openssl rand -base64 32)" --query "join(' ', [kid, result])" -o tsv
    ```

    Put the output in the Secret as `CK_PII_KEY`. It is the key id, a space and the wrapped key. The key id carries the version of the vault key: Key Vault only opens a wrapped key with the version that wrapped it, so after rotating the vault key the old wrapped keys still open.

- If the service cannot be reached or refuses, the connector does not start. It never falls back to another key.
- The service is only called at start. A running connector keeps the opened key in memory.
- Rotating the key inside the service needs nothing from Changekeep: the service still opens what it wrapped before. In Azure this holds because the wrapped key carries its key id.
- With the NetworkPolicy on, allow egress to the service.
- Without `pii.kms.vault.ca`, Vault must present a certificate that Java trusts by default. A certificate the connector does not trust stops it at start, with a message that says so.

To read values, open the key with the service and give it to the tool:

```bash
export CK_PII_KEY=$(vault write -field=plaintext transit/decrypt/changekeep ciphertext="$WRAPPED")
export CK_PII_KEY=$(aws kms decrypt --ciphertext-blob fileb://<(echo "$WRAPPED" | base64 -d) --query Plaintext --output text)
export CK_PII_KEY=$(echo "$WRAPPED" | base64 -d | gcloud kms decrypt --location global --keyring changekeep --key pii --ciphertext-file - --plaintext-file - | base64)
export CK_PII_KEY=$(az keyvault key decrypt --id "<key id>" --algorithm RSA-OAEP-256 --data-type base64 --value "<wrapped key>" --query result -o tsv)
```

## Rotating the key

Every value carries the id of the key that wrote it, so old and new keys can live side by side.

1. Create a new key. Put it in the Secret as `CK_PII_KEY` and move the previous one to `CK_PII_KEYS_OLD` (several earlier keys are separated by commas). Restart the connector: `kubectl rollout restart statefulset/<name>`. From here on, new values use the new key.
2. If you use `shred`, wrap the keys of the people with the new key. Run it with both keys in the environment:

    ```bash
    export CK_PII_KEY=<new> CK_PII_KEYS_OLD=<previous>
    ./keys/changekeep_keys.py rewrap
    ```

3. Remove `CK_PII_KEYS_OLD` from the connector's Secret and restart it. The connector no longer has the previous key.

**Rotation protects what is written from now on.** Values already delivered stay encrypted with the previous key, because the queue and the data lake are not rewritten. Whoever needs to read them keeps the previous key, in `CK_PII_KEYS_OLD` when using the tool. Values encrypted for one person (`shred`) are not affected: their key is the person's, only its wrapping changes.

If the connector meets a person whose key was wrapped with a key it does not have, it stops and names the missing key id.

## Reading encrypted values

```bash
export CK_PII_KEY=...
./keys/changekeep_keys.py decrypt ck1.1a2b3c4d.AbCd...
bq query --format=csv 'select diagnosis from lake.visits' | ./keys/changekeep_keys.py decrypt
```

A value whose key was destroyed prints `(key destroyed)`.

To read values in your own code, the format is:

- `<data>` is URL-safe base64 without padding of: 24 random bytes, then the AES-256-GCM ciphertext and its 16-byte tag.
- The key of each value is `HMAC-SHA256(key, "changekeep-v1" + first 12 random bytes)`. The other 12 random bytes are the nonce. There is no associated data.
- For `ck1.<key id>.<data>`, `key` is the source key with that id. The id of a key is the first 8 hexadecimal characters of `SHA-256("changekeep-key-id" + key)`.
- For `ck2.<key id>.<data>`, `key` is the person's key: read `wrapped_key` from the store by `key_id`. It is written as `<source key id>.<data>`; open `<data>` the same way with that source key.

A key derived per value means one key can encrypt any number of values. The format is Changekeep's own: the encryption functions of BigQuery and other warehouses do not read it.

## If something fails

Changekeep stops instead of delivering a value in clear, and continues from the same position once the cause is fixed.

| Situation | What happens |
|---|---|
| The key store cannot be reached | The connector stops and the pod restarts until the store is back. Nothing is lost. Tested on PostgreSQL |
| A column to encrypt is not text (SQL sources) | The connector stops and names the column. Use `drop` for it |
| A column to encrypt is part of the primary key | The connector stops and names the column |
| The row has no value in the field that identifies the person | The field is masked |
| `CK_PII_KEY` is not the key the store was written with | The connector stops |

An alert on restarts of the connector covers all of these.

## What this does not do

- **Without a key management service, the key is a value in a Kubernetes Secret.** Whoever can read that Secret can read every `encrypt` field and, with the store, every `shred` field.
- **With one, the opened key still lives in the memory of the pod**, and whoever can call the service as the pod can open it.
- **Rotation does not re-encrypt what was already delivered.**
- **Shredding only covers the `shred` fields.** Other fields of that person, their tokens (a token is still personal data) and anything someone decrypted and saved elsewhere are not affected.
- **A backup of the key store keeps destroyed keys.** Restoring an old backup brings them back. Let backups of the store expire quickly, and do not restore one over newer data.
- **If the key store is lost, every `shred` value is lost.** It needs backups for that reason, which is in tension with the point above: decide the retention on purpose.
- **In the SQL sources only plain text columns can be encrypted.** Numbers, dates, JSON and UUID columns cannot. In MongoDB any value can, and it is written as text.
- **Encrypted values are longer** than the original: about 60 characters plus a third more than the value.
- **If the field that identifies the person changes in a row**, later values use the key of the new person.
- **Performance has not been measured.** Each value costs one encryption, and each person one read of the store per `cacheSeconds`.
- **The scan does not propose these actions.** [Find personal data](scan.md) proposes `drop`, `mask` and `tokenize`; choosing `encrypt` or `shred` is yours.

## How it is tested

`./test/e2e/run.py --source postgres --sink pubsub --scenario shred` installs the chart with a key store, writes rows of five people and reads them back with the keys. It then destroys the key of one person and fails unless:

- that person's earlier values can no longer be read, and everyone else's still can;
- that person's new rows arrive masked, also after the connector pod is deleted;
- no new key is created for that person;
- no value, key or password appears in the queue, the logs or the ConfigMap.

It then rotates the key of the source, wraps the keys of the people again, removes the old key from the connector and checks that new and old values are still read with the right keys. With `--kms vault` the keys are wrapped by OpenBao and opened with the pod's service account: that variant passes on PostgreSQL. With `--kms vault-tls` OpenBao is reached over TLS with a certificate authority made for the run, mounted by the chart: it also passes on PostgreSQL.

| Source | Result |
|---|---|
| PostgreSQL | Pass |
| MySQL | Pass |
| MongoDB | Pass |
| SQL Server | Not run yet |

The transforms have 140 checks of their own (`./test/transform/run.sh`), `./test/transform/kms.sh` opens keys with LocalStack, OpenBao (also over TLS with its own certificate authority) and Lowkey Vault running locally, and the key tool is tested against a second implementation of the format (`python -m unittest discover keys`).
