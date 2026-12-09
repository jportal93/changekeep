# Find personal data

`changekeep_scan.py` reads the schema and a small sample of each table, classifies every field and writes a policy proposal for a person to review. It runs once, at setup, and again when the schema changes. It only reads: it never changes the source or the chart.

**AI detects, deterministic rules protect.** A model can help find personal data at setup. Data in flight is protected by the fixed rules in [Personal data](pii.md), never by a model deciding event by event.

| | Status |
|---|---|
| Rules only (`--ai off`) | Tested on PostgreSQL, MySQL and MongoDB |
| Local model (`--ai local`) | Tested on PostgreSQL and MongoDB with Ollama |
| Claude (`--ai claude`) | Written, not run yet |
| SQL Server | Written, not run yet |

## Run it

```bash
pip install -r scan/requirements.txt

export CK_HOST=db.internal CK_PORT=5432 CK_USER=changekeep_scan CK_PASSWORD=... CK_DATABASE=crm
./scan/changekeep_scan.py --type postgres --name crm --tables public.customers,public.tickets
```

The variables are the same ones the connector reads from its Secret. MongoDB uses `CK_CONNECTION_STRING`. Without `--tables`, every table the user can see is scanned.

Use a read-only user and, if you have one, a replica. The user needs `SELECT` on the tables and access to `information_schema`.

It writes two files:

- `pii-report.md`: every field that may hold personal data, what it looks like, how sure the scan is, and why. It never contains a value from the database.
- `pii-proposal.yaml`: the `pii` block to paste under the source in your values.

```yaml
sources:
  - name: crm
    type: postgres
    pii:
      public.customers:
        c7: tokenize
        contacto: mask
        obs: drop
```

## Three ways to detect

=== "Rules only"

    ```bash
    ./scan/changekeep_scan.py --type postgres --name crm
    ```

    Nothing leaves the machine and no model is used. It finds what has a format (emails, card numbers, Chilean RUT, Brazilian CPF, IP addresses, phones), long free text, and columns whose name suggests personal data, in English, Spanish and Portuguese.

    It misses what has no format and an unhelpful name: an address in a column called `col_x`.

=== "Local model"

    ```bash
    ./scan/changekeep_scan.py --type postgres --name crm --ai local --model qwen2.5
    ```

    The columns the rules did not settle go to a model served by [Ollama](https://ollama.com) at `--local-url` (default `http://127.0.0.1:11434`). Sampled values are sent to that address and nowhere else.

=== "Claude"

    ```bash
    ant auth login   # or set ANTHROPIC_API_KEY
    ./scan/changekeep_scan.py --type postgres --name crm --ai claude
    ```

    By default Claude receives the table, the column name, its type and the **shape** of the values, not the values: `Ana Diaz` is sent as `Aaa Aaaa`, `+56 9 1234 5678` as `+99 9 9999 9999`. Column names are sent as they are.

    `--send-samples` sends real sampled values instead. That sends personal data to the API: use it only if your agreements allow it.

    The API is billed per token by Anthropic. The cost of a scan has not been measured yet.

## What the model can and cannot do

- It only sees the columns the rules left unsettled. A column the rules marked with high confidence is never sent.
- It can add findings. It cannot remove one: if the rules flagged a column and the model says it is not personal data, the column stays in the report.
- It does not choose the action. The action comes from a fixed table, below.
- Its answers are checked: a column that was not asked about, or a category outside the list, is ignored.
- If its reason repeats a sampled value, the reason is withheld from the report.

## The proposed action

| Looks like | Proposed |
|---|---|
| Email, national ID | `tokenize` |
| Phone, name, IP address | `mask` |
| Address, birth date, card number, credential, health data, free text | `drop` |

Exceptions:

- A column that is not text: `drop`, because `mask` and `tokenize` only work on text.
- A primary key column: no proposal. The report says "decide by hand".
- Low confidence: listed in the report, left out of the proposal.

## Limits

- **It is a proposal, not a guarantee.** A scan can miss personal data. Review the fields that are not listed too.
- **The sample is small.** 200 rows per table by default (`--sample`). In relational databases they are the first rows the database returns, not a random sample. A column that is empty in the sample is judged by its name alone.
- **A column name alone gives medium confidence** and goes into the proposal. `nombre_completo` is proposed for masking even with no values to confirm it.
- **Free text is detected by length**, not by content, unless a model is used.
- **MongoDB fields inside arrays of documents** are reported with the path of the array (`contacts.value`). Masking and tokenizing such a field is covered by the transform's tests; dropping it has not been tested end to end.
- The national ID patterns cover Chile and Brazil. Other countries are found only by column name or by a model.

## Tested

Run on this project with a table of 300 fake customers whose column names give little away:

| Column | Holds | Rules only | With a local model |
|---|---|---|---|
| `c7` | Emails | Found | Found |
| `ref` | Chilean RUT | Found | Found |
| `contacto` | Phones | Found | Found |
| `last_ip` | IP addresses | Found | Found |
| `nombre_completo` | Names | Found, by name | Found |
| `fecha_nacimiento` | Birth dates | Found, by name | Found |
| `obs` | Medical notes | Found as long text | Found as health data |
| `col_x` | Postal addresses | **Missed** | Found |
| `product_name`, `status`, `amount`, `sku` | Not personal | Not flagged | Not flagged |

No sampled value appeared in any report or proposal, and the proposals render with `helm template`. One table and two local models are not a measure of accuracy.

```bash
python -m unittest discover scan
```
