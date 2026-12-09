# Debezium Server with the Prometheus JMX agent included, for clusters without internet access.
# Install the chart with:
#   --set image.repository=<your registry>/changekeep-server
#   --set metrics.jmxExporter.download=false
#   --set metrics.jmxExporter.path=/opt/jmx/jmx_prometheus_javaagent.jar
ARG DEBEZIUM_VERSION=3.7.1.Final
FROM quay.io/debezium/server:${DEBEZIUM_VERSION}

ARG JMX_EXPORTER_VERSION=1.0.1
ARG JMX_EXPORTER_SHA256=7d61f737fd661610ccc14aea79764faa1ea94a340cbc8f0029b3d2edea3d80c1

USER root
ADD --checksum=sha256:${JMX_EXPORTER_SHA256} --chmod=0444 \
    https://repo1.maven.org/maven2/io/prometheus/jmx/jmx_prometheus_javaagent/${JMX_EXPORTER_VERSION}/jmx_prometheus_javaagent-${JMX_EXPORTER_VERSION}.jar \
    /opt/jmx/jmx_prometheus_javaagent.jar
USER 185
