#!/usr/bin/env bash
# Compiles the MongoDB personal data transform the way the chart does, inside the Debezium Server image, and runs its tests.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
image="${1:-quay.io/debezium/server:$(grep '^appVersion:' "$here/../../charts/changekeep/Chart.yaml" | tr -d '" ' | cut -d: -f2)}"
docker run --rm --entrypoint bash -e CK_PII_SALT=unit-test-salt-0123456789abcdefghij -e CK_PII_KEY=MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY= \
  -v "$here/../../charts/changekeep/files:/transform-source:ro" -v "$here:/tests:ro" "$image" -c '
    set -euo pipefail
    cd /debezium
    libs=$(printf "%s:" lib/*.jar)
    java -m jdk.compiler/com.sun.tools.javac.Main -Xlint:all,-path -Werror -cp "$libs" -d /tmp/classes /transform-source/*.java
    java -m jdk.compiler/com.sun.tools.javac.Main -cp "$libs/tmp/classes" -d /tmp/tests /tests/*.java
    for test in MongoFieldProtectTest ProtectorTest KmsTest; do java -cp "$libs/tmp/classes:/tmp/tests" "$test"; done'
