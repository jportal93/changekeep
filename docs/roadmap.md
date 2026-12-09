# Roadmap

Changekeep is at version 0.1. It has been tested on a local cluster, not yet in production.

## Next

- First run of the SQL Server tests, including its bounded recovery snapshot.
- Validation on the real clouds: keyless authentication on GKE and EKS, managed databases, AlloyDB.
- Load tests in a cloud, with MySQL and SQL Server, and of the snapshots. A first [load test](performance.md) on a laptop is published.

## Personal data

- For the scan that finds personal data: a run against the Claude API and SQL Server, a measure of its accuracy, and national ID patterns for more countries.
- For field encryption: runs against AWS KMS, Azure Key Vault and Google Cloud KMS. Encryption, crypto-shredding, key rotation and keys wrapped by Vault already work.

## Operations

- `changekeep` command line: generate values, check the prerequisites of each source, create topics and subscriptions.
- An ExternalSecret template.
- Signed releases and a published Helm repository.
- A Kubernetes operator.

## Not planned

- A managed service.
- Destinations written directly by Changekeep. It stops at the queue, and each cloud's managed service takes the data into the warehouse.
