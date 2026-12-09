# Personal data protection

Change data capture copies everything, including personal data. Data protection laws (GDPR, LGPD, Chile's Law 21.719) require knowing where personal data goes and limiting who can read it. Changekeep protects the fields you declare before the event leaves the connector, so the queue and the data lake never receive the original value.

| | Status |
|---|---|
| `drop`, `mask` and `tokenize` on every source | Available, tested on MongoDB, PostgreSQL and MySQL. SQL Server not run yet |
| `encrypt` and `shred` | Available, see [Encrypt and forget](encryption.md) |
| Assisted detection of personal data | Available as a script, see [Find personal data](scan.md) |

The chart refuses to install a policy it cannot enforce: an action that is not available for a source fails at `helm install`, it is never ignored.

## Declaring the policy

Under each source, list the tables and the action for each field. Tables use the same names as `include`.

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

| Action | What the destination receives | Use it when |
|---|---|---|
| `drop` | Nothing: the field is removed from the event | Analytics does not need the field |
| `mask` | A fixed run of asterisks (`pii.maskLength`, 10 by default) | It is enough to know the field exists |
| `tokenize` | The SHA-256 of a secret salt plus the value, as 64 hexadecimal characters. The same value always gives the same token | You join or count by the field without reading it |

A full example is in [examples/pii.yaml](https://github.com/jportal93/changekeep/blob/main/examples/pii.yaml).

The policy applies to the initial snapshot, to inserts, updates and deletes, and to the before and after images of each change.

## MongoDB

`drop` is done by the connector. `mask` and `tokenize` are done by a transform of Changekeep's own, because the MongoDB connector has no masking.

- **Nested fields.** `contact.phone` protects `phone` inside `contact` and keeps the rest.
- **Arrays.** A path that crosses an array applies to every element: `contacts.value` protects `value` in each document of `contacts`. A protected field that holds an array of values is protected value by value.
- **Updates.** The fields listed in `updateDescription.updatedFields` are protected too, whether the update names the field (`contact.phone`), a position in an array (`contacts.1.value`) or the whole parent document.
- **Values that are not text.** `mask` replaces any value, of any type, with the asterisks. `tokenize` hashes the text form of numbers, dates and booleans, and writes the token as text. A destination that expected a number receives text.
- **The token is the same as in the SQL sources**: SHA-256 of the salt plus the value. The same email gives the same token in PostgreSQL and in MongoDB when both use the same salt.
- **`_id` cannot be protected.** It is the key of the event. The chart refuses it.
- **If a document cannot be read, the connector stops.** It never delivers an event without the protection you declared. The error names the collection and does not quote the document.

The transform is a set of Java files shipped inside the chart, also used by `encrypt` and `shred` on every source. An init container compiles them at start with the compiler that the Debezium Server image carries, in about two seconds. Nothing is downloaded and there is no extra image. If an image without a compiler is used, the pod does not start.

Not covered: field names that contain a dot, and the `ExtractNewDocumentState` transform, which Changekeep does not configure.

## The salt

`tokenize` needs a secret salt. Add it to the source's credentials Secret as `CK_PII_SALT`: at least 32 characters, only letters, digits, `-` and `_`.

```bash
openssl rand -hex 32
```

- The salt is never written to the ConfigMap. On the SQL sources an init container reads it from the Secret and writes the final configuration to an in-memory volume; on MongoDB the transform reads it from the environment.
- On the SQL sources Debezium prints its configuration at start, and the salt is part of it. For those sources, when they tokenize, Changekeep silences that logger (`io.debezium.connector.common.BaseSourceTask`), so you also lose its progress lines ("records sent", "Found previous partition offset"). The metrics carry the same information.
- Use the same salt in two sources if you need their tokens to match, for example to join customers across databases.
- Changing the salt changes every token. Rows already in the destination keep the old ones.

## What this does not do

- **Tokens are pseudonyms, not anonymous data.** Whoever has the salt can test guesses against a token, and values with few possibilities, like phone numbers or national IDs, can be recovered that way. Guard the salt like a password, and keep treating tokenized data as personal data under the law.
- **It does not protect what you did not declare.** A new column with emails travels in clear until you add it to the policy. Review the policy on every schema change.
- **It does not look inside values.** A national ID typed into a free-text field that you did not declare is not detected.
- **On the SQL sources, `mask` and `tokenize` only work on text columns.** Numbers and dates are left untouched: use `drop` for them. If the column has a maximum length shorter than 64, the token is cut to fit.
- **Primary key columns are not covered.** The key of each message is built from the primary key, and protecting key columns has not been tested. Do not use personal data as a primary key in captured tables.
- **It does not clean history.** Events delivered before you added a field to the policy stay as they were in the queue and the data lake.
- **Schema change events** (`sources[].schemaChanges`) carry column names, never values.

## How it is tested

`./test/e2e/run.py --source postgres --sink pubsub --scenario pii` installs the chart with a policy, writes rows with an email, a phone and a note, updates one and deletes one. The test fails if:

- any of the three values appears anywhere in what the queue received, snapshot rows included;
- a tokenized field is not exactly the SHA-256 of the salt plus the value;
- a masked field is not the fixed run of asterisks, or a dropped field is present;
- the salt appears in the connector logs or in the ConfigMap.

The MongoDB transform also has its own tests, with checks on nested fields, arrays, updates, types and errors: `./test/transform/run.sh`.

The same run without the policy fails and reports all three values in clear, so the check does detect a leak.

| Source | Result |
|---|---|
| PostgreSQL | Pass |
| MySQL | Pass |
| MongoDB (`tokenize`, `mask` on a nested field, `drop`) | Pass |
| SQL Server | Not run yet |

## Roadmap

- Runs against AWS, Azure and Google Cloud for the keys of `encrypt` and `shred`.
- Partial masks, such as `j***@example.com`.

## Baseline

- TLS on every hop: source, connector, queue, destination.
- Encryption at rest with customer-managed keys in the queue and the data lake.
- Audit of who reads protected fields in the destination.
