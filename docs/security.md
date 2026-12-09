# Security

Changekeep reads every change from your databases, so it sees all the data in the captured tables. It holds database credentials and permission to publish to your queues. Treat it as part of your data platform's trusted core.

The full policy, including how to report a vulnerability, is in [SECURITY.md](https://github.com/jportal93/changekeep/blob/main/SECURITY.md).

## Defaults

| Area | Default |
|---|---|
| Database credentials | Read from a Kubernetes Secret, never written to the ConfigMap |
| Credentials in logs | Masked. The tests fail if a credential appears in the connector log |
| TLS to sources | Required for every source type |
| Authentication to the destination | Workload Identity on GKE, IAM Roles for Service Accounts on EKS. No keys |
| Container | Non-root, read-only root filesystem, no capabilities, `RuntimeDefault` seccomp |
| Metrics agent download | Checked against a pinned SHA-256 |
| Offsets | Persistent volume, retained on uninstall |
| NetworkPolicy | Off. When on: no inbound except the metrics peers you list, outbound only where you allow |
| Personal data | Off. When declared: dropped, masked or tokenized before leaving the connector |

## Hardening checklist

- Use a dedicated database user with only replication or CDC permissions, and read access only to the captured tables.
- Reach sources over private networking.
- Create the Secrets with External Secrets Operator or a CSI driver from your secret manager.
- Pin the Debezium Server image with `image.digest`.
- In clusters without internet access, build the image in `images/Dockerfile` and set `metrics.jmxExporter.download=false`.
- Enable `networkPolicy` and list the destinations the connector may reach: sources, queue and DNS.
- Grant the destination identity publish permission only on Changekeep's topics.
- Declare a [personal data policy](pii.md) for every captured table that holds personal data.
- Restrict who can read the connector logs and the queues: change events contain the data itself.

## Known limitations

- **The Debezium Server image has known vulnerabilities.** A scan of `quay.io/debezium/server:3.7.1.Final` on 2026-12-08 reported 10 critical and 78 high, almost all in bundled Java libraries. They have not been triaged. Changekeep does not build that image: keep `image.tag` current and reduce exposure with the NetworkPolicy.
- Keyless authentication has not been verified on the real clouds.
- Azure Event Hubs authenticates with a connection string, which is a key.
- Personal data is protected only in the fields you declare.
- SQL Server has not been tested.
