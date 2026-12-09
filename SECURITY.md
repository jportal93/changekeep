# Security

## Reporting a vulnerability

Please use GitHub's private vulnerability reporting on this repository ("Security" tab, "Report a vulnerability"). Do not open a public issue for security problems.

## What Changekeep handles

Changekeep reads every change from your databases, so it sees all the data in the captured tables, including personal data. It holds database credentials and permission to publish to your queues.

## Defaults

| Area | Default | Verified |
|---|---|---|
| Database credentials | Read from a Kubernetes Secret, never written to the ConfigMap | Rendered configuration contains only `${CK_*}` references |
| Credentials in logs | Debezium masks passwords and connection strings | End-to-end test fails if a credential appears in the connector log |
| TLS to sources | Required for every source type. Set `sources[].tls: false` only for local tests | MongoDB and PostgreSQL: the `tls` test requires TLS against a plaintext server and the connector refuses to connect. MySQL: the test connects with `ssl.mode=required`. SQL Server not verified yet |
| Sink authentication | Workload Identity on GKE, IAM Roles for Service Accounts on EKS. No keys | Not verified on real clouds yet |
| Container | Non-root, read-only root filesystem, no capabilities, `RuntimeDefault` seccomp | End-to-end tests run with these settings |
| JMX agent download | Checked against a pinned SHA-256 before use | Init container fails on mismatch |
| Init image | Pinned by digest | |
| Offsets | Persistent volume, retained on uninstall | Restart test in every end-to-end run |
| NetworkPolicy | Off. When on: no inbound except the metrics peers you list, outbound only to DNS and the destinations you list | The `--network-policy` test runs the full restart test with the policy on and checks that another pod cannot reach the connector and that the connector cannot reach a port that is not listed |
| Personal data | Off. When a policy is declared under `sources[].pii`: fields are dropped, masked or tokenized before the event leaves the connector. The tokenization salt is read from a Secret and kept out of the ConfigMap and the logs | The `pii` test fails if a declared value reaches the queue in clear, or if the salt appears in the logs or the ConfigMap. PostgreSQL, MySQL and MongoDB. SQL Server not verified yet |
| Chart manifests | Checked with kube-linter in CI | No findings |

## Hardening checklist

- Use a dedicated database user with only replication or CDC permissions, and read access only to the captured tables.
- Reach sources over private networking: VPN, Interconnect, Private Service Connect or PrivateLink.
- Create the Secrets with External Secrets Operator or a CSI driver from your secret manager, not by hand.
- Pin the Debezium Server image with `image.digest`.
- In clusters without internet access, or to avoid downloads at start, build the image in `images/Dockerfile` and set `metrics.jmxExporter.download=false`.
- Enable `networkPolicy` and list the egress destinations: sources, sink and DNS.
- Grant the sink identity publish permission only on Changekeep's topics.
- For stricter TLS, add `database.sslmode: verify-full` (PostgreSQL) or the equivalent under `sources[].extra`.
- Declare a personal data policy under `sources[].pii` for every captured table that holds personal data, and review it on every schema change: [docs/pii.md](docs/pii.md).
- Restrict who can read the connector logs and the queues: change events contain the data itself.

## Vulnerabilities in the Debezium Server image

Changekeep does not build Debezium Server; it runs the upstream image. A scan of `quay.io/debezium/server:3.7.1.Final` with Grype on 2026-12-08 reported 10 critical and 78 high known vulnerabilities, almost all in bundled Java libraries, most of them with a fix available upstream. Not every one is reachable from a CDC connector, but they have not been triaged.

What this means for you:

- Keep the image current: set `image.tag` to the newest Debezium Server release that your sources support.
- Reduce exposure: enable the NetworkPolicy, keep the pods off the internet, and give the sink identity only publish permission.
- CI reports the critical and high findings every week (`image-vulnerabilities` job).

## Known limitations

- Personal data is protected only in the fields you declare; a scan can propose them, and it can miss some. Field encryption keys can be wrapped by Vault, AWS KMS, Azure Key Vault or Google Cloud KMS; only Vault has been tested end to end. Tokens are pseudonyms, not anonymous data. See [docs/pii.md](docs/pii.md).
- Azure Event Hubs authenticates with a connection string, which is a key.
- The Kafka, Kinesis and Event Hubs sinks rely on the transport security of the endpoint you configure.
- The initial snapshot reads whole tables; run it with a user that can only read the captured tables.
