# Compatibility

## Debezium Server

Each version of the chart is built for one version of Debezium Server, the `appVersion` of the chart. Version 0.1 is built for Debezium Server 3.7.1.

| Debezium Server | Status |
|---|---|
| 3.7.1 | The default. Every test runs with it |
| 3.6.2 | The personal data transforms compile and pass their 140 checks. The end-to-end tests do not run with it |
| Older | Not tested |

Rules:

- The chart changes its default only to a version that passes every test.
- The personal data transforms are checked against the default and the previous minor version on every change.
- To run another version, set `image.tag`. The transforms are compiled when the pod starts, with the image you chose: if they do not compile with it, the pod does not start and its `transform` init container says why. Nothing is captured without the protection you declared.
- An image without the Java compiler cannot run `mask` and `tokenize` on MongoDB, nor `encrypt` or `shred` on any source. The Debezium Server images include it.

## Kubernetes

The end-to-end tests run on the Kubernetes version that minikube installs by default at the time of each run. No older version is tested. The chart uses only stable APIs: StatefulSet, Service, ConfigMap, NetworkPolicy.

## Versions of the chart

Changekeep follows semantic versioning. Before 1.0, a minor version may change values or behaviour: the [changelog](https://github.com/jportal93/changekeep/blob/main/CHANGELOG.md) says what to change when upgrading.
