# Changelog

Notable changes of each version. Changekeep follows semantic versioning; before 1.0, a minor version may change values or behaviour.

## Unreleased

### Added

- Bundled monitoring: a small Prometheus and Grafana that watch only the release (`monitoring.bundled.enabled`).
- Logo.
- The metrics agent is downloaded once, with retries and a second source, and kept on the data volume: a restart no longer depends on the network.
- Compatibility policy, and the personal data transforms tested with Debezium Server 3.6.2.
- SQL Server passes its restart, personal data, encryption and bounded recovery tests in continuous integration.

## 0.1.0

First public version.

- One connector per source: MongoDB, PostgreSQL, MySQL and SQL Server. Destinations: Google Cloud Pub/Sub, AWS Kinesis, Kafka and Azure Event Hubs.
- Persistent offsets, heartbeats, recovery when the source discards the saved position, and a bounded recovery snapshot.
- Personal data: drop, mask, tokenize, encrypt, and forget a person by destroying their key.
- Keys wrapped by Vault or OpenBao, AWS KMS, Google Cloud KMS or Azure Key Vault. Key rotation.
- A tool to find personal data in a database, with rules and an optional model.
- Metrics, alerts and dashboards for Prometheus, Grafana and Loki.
- End-to-end tests, a load test, and documentation in English and Spanish.
