# Contributing

Thank you for looking at Changekeep. It is maintained by one person, so small and focused changes are reviewed fastest.

## Report a problem

Open an issue with the version of the chart, the type of source and destination, your values without credentials, and the log of the connector. For a vulnerability, follow [SECURITY.md](SECURITY.md) instead of opening an issue.

## Propose a change

1. Open an issue first for anything larger than a fix, to agree on the approach.
2. Keep the change to one topic.
3. Run the checks below.
4. Update the documentation in English and Spanish (`docs/*.md` and `docs/*.es.md`), and add a line to `CHANGELOG.md`.

## Checks

```bash
helm lint charts/changekeep -f examples/multi-source.yaml
./test/transform/run.sh                       # personal data transforms, needs Docker
python3 -m unittest discover scan
./test/e2e/run.py --source postgres --sink pubsub   # needs minikube, Docker, kubectl and helm
```

[Testing](https://jportal93.github.io/changekeep/testing/) describes every scenario. The end-to-end tests create their own local cluster and touch no other.

## Rules of the project

- A failure must stop the connector, never deliver unprotected data or skip changes silently.
- No credentials, keys or personal data in logs, ConfigMaps or error messages.
- The documentation says what was tested and what was not.

By contributing you agree that your work is released under the [Apache 2.0 license](LICENSE).
