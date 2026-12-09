{{- define "changekeep.name" -}}
{{- .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "changekeep.fullname" -}}
{{- if contains .Chart.Name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "changekeep.sourceName" -}}
{{- printf "%s-%s" (include "changekeep.fullname" .root) .source.name | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "changekeep.labels" -}}
app.kubernetes.io/name: {{ include "changekeep.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{- define "changekeep.selectorLabels" -}}
app.kubernetes.io/name: {{ include "changekeep.name" .root }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
changekeep.io/source: {{ .source.name }}
{{- end -}}

{{- define "changekeep.serviceAccountName" -}}
{{- default (include "changekeep.fullname" .) .Values.serviceAccount.name -}}
{{- end -}}

{{- define "changekeep.connectorClass" -}}
{{- $classes := dict "mongodb" "io.debezium.connector.mongodb.MongoDbConnector" "sqlserver" "io.debezium.connector.sqlserver.SqlServerConnector" "postgres" "io.debezium.connector.postgresql.PostgresConnector" "mysql" "io.debezium.connector.mysql.MySqlConnector" -}}
{{- $class := get $classes .type -}}
{{- if not $class -}}
{{- fail (printf "source %q: unsupported type %q (mongodb, sqlserver, postgres, mysql)" .name .type) -}}
{{- end -}}
{{- $class -}}
{{- end -}}

{{- define "changekeep.properties" -}}
{{- $root := .root -}}
{{- $s := .source -}}
{{- $v := $root.Values -}}
{{- $tls := true -}}
{{- if hasKey $s "tls" -}}{{- $tls = $s.tls -}}{{- end -}}
debezium.sink.type={{ $v.sink.type }}
{{- if eq $v.sink.type "pubsub" }}
debezium.sink.pubsub.project.id={{ required "sink.pubsub.projectId is required" $v.sink.pubsub.projectId }}
debezium.sink.pubsub.ordering.enabled={{ $v.sink.pubsub.ordering }}
{{- with $v.sink.pubsub.address }}
debezium.sink.pubsub.address={{ . }}
{{- end }}
{{- else if eq $v.sink.type "kinesis" }}
debezium.sink.kinesis.region={{ required "sink.kinesis.region is required" $v.sink.kinesis.region }}
{{- with $v.sink.kinesis.endpoint }}
debezium.sink.kinesis.endpoint={{ . }}
{{- end }}
{{- else if eq $v.sink.type "eventhubs" }}
debezium.sink.eventhubs.connectionstring=${CK_EVENTHUBS_CONNECTION_STRING}
debezium.sink.eventhubs.hubname={{ required "sink.eventhubs.hubName is required" $v.sink.eventhubs.hubName }}
debezium.sink.eventhubs.hashmessagekeyfunction=sha256
{{- else if eq $v.sink.type "kafka" }}
debezium.sink.kafka.producer.bootstrap.servers={{ required "sink.kafka.bootstrapServers is required" $v.sink.kafka.bootstrapServers }}
debezium.sink.kafka.producer.key.serializer=org.apache.kafka.common.serialization.StringSerializer
debezium.sink.kafka.producer.value.serializer=org.apache.kafka.common.serialization.StringSerializer
{{- range $k, $val := $v.sink.kafka.producer }}
debezium.sink.kafka.producer.{{ $k }}={{ $val }}
{{- end }}
{{- else }}
{{- fail (printf "unsupported sink.type %q (pubsub, kinesis, eventhubs, kafka)" $v.sink.type) }}
{{- end }}
debezium.source.connector.class={{ include "changekeep.connectorClass" $s }}
debezium.source.topic.prefix={{ required (printf "source %q: topicPrefix is required" $s.name) $s.topicPrefix }}
debezium.source.offset.storage.file.filename=/changekeep/data/offsets.dat
debezium.source.offset.flush.interval.ms=5000
debezium.source.snapshot.mode={{ default $v.recovery.snapshotMode $s.snapshotMode }}
debezium.source.heartbeat.interval.ms={{ $v.heartbeat.intervalMs }}
debezium.source.topic.heartbeat.prefix=__changekeep-heartbeat
{{- $protect := false }}
{{- range $table, $fields := $s.pii }}
{{- range $field, $action := $fields }}
{{- if or (has $action (list "encrypt" "shred")) (and (eq $s.type "mongodb") (has $action (list "mask" "tokenize"))) }}
{{- $protect = true }}
{{- end }}
{{- end }}
{{- end }}
debezium.transforms={{ ternary "pii,heartbeat" "heartbeat" $protect }}
debezium.transforms.heartbeat.type=org.apache.kafka.connect.transforms.RegexRouter
debezium.transforms.heartbeat.regex=__changekeep-heartbeat\\..*
debezium.transforms.heartbeat.replacement={{ $v.heartbeat.topic }}
{{- if eq $s.type "mongodb" }}
debezium.source.mongodb.connection.string=${CK_CONNECTION_STRING}
debezium.source.mongodb.ssl.enabled={{ $tls }}
debezium.source.capture.mode={{ default "change_streams_update_full" $s.captureMode }}
{{- with $s.include }}
{{- if .databases }}
debezium.source.database.include.list={{ join "," .databases }}
{{- end }}
{{- if .collections }}
debezium.source.collection.include.list={{ join "," .collections }}
{{- end }}
{{- end }}
{{- else }}
debezium.source.database.hostname=${CK_HOST}
debezium.source.database.port=${CK_PORT}
debezium.source.database.user=${CK_USER}
debezium.source.database.password=${CK_PASSWORD}
{{- with $s.include }}
{{- if .tables }}
debezium.source.table.include.list={{ join "," .tables }}
{{- end }}
{{- end }}
{{- end }}
{{- if eq $s.type "sqlserver" }}
debezium.source.database.names=${CK_DATABASE}
debezium.source.database.encrypt={{ $tls }}
debezium.source.database.trustServerCertificate={{ default false $s.trustServerCertificate }}
{{- end }}
{{- if eq $s.type "postgres" }}
debezium.source.database.dbname=${CK_DATABASE}
debezium.source.plugin.name=pgoutput
debezium.source.database.sslmode={{ ternary "require" "disable" $tls }}
debezium.source.slot.name={{ default (printf "changekeep_%s" ($s.name | replace "-" "_")) $s.slotName }}
debezium.source.publication.name={{ default (printf "changekeep_%s" ($s.name | replace "-" "_")) $s.publicationName }}
debezium.source.publication.autocreate.mode={{ default "filtered" $s.publicationAutocreateMode }}
{{- end }}
{{- if eq $s.type "mysql" }}
debezium.source.database.server.id={{ required (printf "source %q: serverId is required for mysql" $s.name) $s.serverId }}
debezium.source.database.ssl.mode={{ ternary "required" "disabled" $tls }}
{{- end }}
{{- if has $s.type (list "sqlserver" "mysql") }}
debezium.source.schema.history.internal=io.debezium.storage.file.history.FileSchemaHistory
debezium.source.include.schema.changes={{ default false $s.schemaChanges }}
debezium.source.schema.history.internal.file.filename=/changekeep/data/schema-history.dat
{{- end }}
{{- $drop := list -}}
{{- $mask := list -}}
{{- $tokenize := list -}}
{{- $encrypt := list -}}
{{- $shred := list -}}
{{- $mongo := eq $s.type "mongodb" -}}
{{- range $table, $fields := $s.pii }}
{{- range $field, $action := $fields }}
{{- $column := printf "%s.%s" $table $field }}
{{- if not (has $action (list "drop" "mask" "tokenize" "encrypt" "shred")) }}
{{- fail (printf "source %q: unknown pii action %q on %s (drop, mask, tokenize, encrypt, shred)" $s.name $action $column) }}
{{- end }}
{{- if and $mongo (ne $action "drop") (or (eq $field "_id") (hasPrefix "_id." $field)) }}
{{- fail (printf "source %q: %s cannot be protected, _id is the key of the event" $s.name $column) }}
{{- end }}
{{- if eq $action "drop" }}
{{- $drop = append $drop $column }}
{{- else if eq $action "mask" }}
{{- $mask = append $mask $column }}
{{- else if eq $action "tokenize" }}
{{- $tokenize = append $tokenize $column }}
{{- else if eq $action "encrypt" }}
{{- $encrypt = append $encrypt $column }}
{{- else }}
{{- if not (get (default (dict) $s.piiSubjects) $table) }}
{{- fail (printf "source %q: shred on %s needs piiSubjects.%s, the field that identifies the person" $s.name $column $table) }}
{{- end }}
{{- $shred = append $shred $column }}
{{- end }}
{{- end }}
{{- end }}
{{- if $drop }}
debezium.source.{{ ternary "field" "column" $mongo }}.exclude.list={{ join "," $drop }}
{{- end }}
{{- if and (or $tokenize $encrypt $shred) (not $s.credentialsSecret) }}
{{- fail (printf "source %q: pii tokenize, encrypt and shred need credentialsSecret (CK_PII_SALT, CK_PII_KEY, CK_KEYSTORE_URL)" $s.name) }}
{{- end }}
{{- if or $encrypt $shred (and $mongo (or $mask $tokenize)) }}
debezium.transforms.pii.type=io.changekeep.transforms.{{ ternary "MongoFieldProtect" "RowFieldProtect" $mongo }}
debezium.transforms.pii.mask.length={{ $v.pii.maskLength }}
{{- if and $mongo $mask }}
debezium.transforms.pii.mask.fields={{ join "," $mask }}
{{- end }}
{{- if and $mongo $tokenize }}
debezium.transforms.pii.tokenize.fields={{ join "," $tokenize }}
{{- end }}
{{- if $encrypt }}
debezium.transforms.pii.encrypt.fields={{ join "," $encrypt }}
{{- end }}
{{- $kms := $v.pii.kms }}
{{- if and $kms.provider (or $encrypt $shred) }}
{{- if not (has $kms.provider (list "aws" "azure" "gcp" "vault")) }}
{{- fail (printf "pii.kms.provider %q is not supported (aws, azure, gcp, vault)" $kms.provider) }}
{{- end }}
debezium.transforms.pii.kms.provider={{ $kms.provider }}
{{- if eq $kms.provider "aws" }}
debezium.transforms.pii.kms.aws.region={{ required "pii.kms.aws.region is required" $kms.aws.region }}
{{- with $kms.aws.endpoint }}
debezium.transforms.pii.kms.aws.endpoint={{ . }}
{{- end }}
{{- with $kms.aws.stsEndpoint }}
debezium.transforms.pii.kms.aws.stsEndpoint={{ . }}
{{- end }}
{{- else if eq $kms.provider "gcp" }}
debezium.transforms.pii.kms.gcp.key={{ required "pii.kms.gcp.key is required" $kms.gcp.key }}
{{- else if eq $kms.provider "azure" }}
debezium.transforms.pii.kms.azure.vaultUrl={{ required "pii.kms.azure.vaultUrl is required" $kms.azure.vaultUrl }}
debezium.transforms.pii.kms.azure.key={{ required "pii.kms.azure.key is required" $kms.azure.key }}
{{- with $kms.azure.version }}
debezium.transforms.pii.kms.azure.version={{ . }}
{{- end }}
{{- else }}
debezium.transforms.pii.kms.vault.address={{ required "pii.kms.vault.address is required" $kms.vault.address }}
debezium.transforms.pii.kms.vault.mount={{ $kms.vault.mount }}
debezium.transforms.pii.kms.vault.key={{ required "pii.kms.vault.key is required" $kms.vault.key }}
debezium.transforms.pii.kms.vault.auth={{ $kms.vault.auth }}
{{- $ca := $kms.vault.ca | default dict }}
{{- if and $ca.secret $ca.configMap }}
{{- fail "pii.kms.vault.ca takes a secret or a configMap, not both" }}
{{- end }}
{{- if or $ca.secret $ca.configMap }}
{{- if not (hasPrefix "https://" $kms.vault.address) }}
{{- fail "pii.kms.vault.address must start with https:// when pii.kms.vault.ca is set" }}
{{- end }}
debezium.transforms.pii.kms.vault.caFile=/changekeep/vault-ca/{{ $ca.key | default "ca.crt" }}
{{- end }}
{{- if ne $kms.vault.auth "token" }}
debezium.transforms.pii.kms.vault.authMount={{ $kms.vault.authMount }}
debezium.transforms.pii.kms.vault.role={{ required "pii.kms.vault.role is required" $kms.vault.role }}
{{- end }}
{{- end }}
{{- end }}
{{- if $shred }}
{{- $subjects := list }}
{{- range $table, $field := $s.piiSubjects }}
{{- $subjects = append $subjects (printf "%s=%s" $table $field) }}
{{- end }}
debezium.transforms.pii.shred.fields={{ join "," $shred }}
debezium.transforms.pii.shred.subjects={{ join "," $subjects }}
debezium.transforms.pii.shred.scope={{ default $s.name $s.piiScope }}
debezium.transforms.pii.store.table={{ $v.pii.keyStore.table }}
debezium.transforms.pii.store.cache.seconds={{ $v.pii.keyStore.cacheSeconds }}
{{- end }}
{{- end }}
{{- if not $mongo }}
{{- if $mask }}
debezium.source.column.mask.with.{{ $v.pii.maskLength }}.chars={{ join "," $mask }}
{{- end }}
{{- if $tokenize }}
debezium.source.column.mask.hash.v2.SHA-256.with.salt.__CK_PII_SALT__={{ join "," $tokenize }}
quarkus.log.category."io.debezium.connector.common.BaseSourceTask".level=WARN
{{- end }}
{{- end }}
{{- if $s.boundedSnapshot }}
{{- if eq $s.type "mongodb" }}
debezium.source.snapshot.collection.filter.overrides={{ join "," (keys $s.boundedSnapshot | sortAlpha) }}
{{- range $collection, $field := $s.boundedSnapshot }}
debezium.source.snapshot.collection.filter.overrides.{{ $collection }}={"{{ $field }}":{"$gte":{"$date":"__CK_SNAPSHOT_SINCE__"}}}
{{- end }}
{{- else if has $s.type (list "postgres" "mysql") }}
{{- $quote := ternary "`" "\"" (eq $s.type "mysql") }}
{{- $since := ternary "FROM_UNIXTIME(__CK_SNAPSHOT_SINCE_EPOCH__)" "to_timestamp(__CK_SNAPSHOT_SINCE_EPOCH__)" (eq $s.type "mysql") }}
debezium.source.snapshot.select.statement.overrides={{ join "," (keys $s.boundedSnapshot | sortAlpha) }}
{{- range $table, $column := $s.boundedSnapshot }}
{{- $parts := splitList "." $table }}
{{- if ne (len $parts) 2 }}
{{- fail (printf "source %q: boundedSnapshot table %q must be written as schema.table or database.table" $s.name $table) }}
{{- end }}
debezium.source.snapshot.select.statement.overrides.{{ $table }}=SELECT * FROM {{ $quote }}{{ index $parts 0 }}{{ $quote }}.{{ $quote }}{{ index $parts 1 }}{{ $quote }} WHERE {{ $quote }}{{ $column }}{{ $quote }} >= {{ $since }}
{{- end }}
{{- else if eq $s.type "sqlserver" }}
{{- $clock := default (dict) $s.boundedSnapshotClock }}
{{- $clockTable := default "dbo.changekeep_clock" $clock.table }}
{{- $clockTime := default "local" $clock.time }}
{{- if not (has $clockTime (list "local" "utc")) }}
{{- fail (printf "source %q: boundedSnapshotClock.time must be local or utc" $s.name) }}
{{- end }}
debezium.source.heartbeat.action.query=INSERT INTO {{ $clockTable }} (lsn, at_local, at_utc) SELECT m.lsn, m.at_local, DATEADD(minute, DATEDIFF(minute, GETDATE(), GETUTCDATE()), m.at_local) FROM (SELECT sys.fn_cdc_get_max_lsn() AS lsn, sys.fn_cdc_map_lsn_to_time(sys.fn_cdc_get_max_lsn()) AS at_local) m WHERE m.lsn IS NOT NULL AND m.at_local IS NOT NULL AND NOT EXISTS (SELECT 1 FROM {{ $clockTable }} c WHERE c.lsn >= m.lsn OR c.at_local > DATEADD(second, -60, m.at_local)); DELETE FROM {{ $clockTable }} WHERE at_utc < DATEADD(day, -{{ default 30 $clock.retentionDays }}, GETUTCDATE())
debezium.source.snapshot.select.statement.overrides={{ join "," (keys $s.boundedSnapshot | sortAlpha) }}
{{- range $table, $column := $s.boundedSnapshot }}
{{- $parts := splitList "." $table }}
{{- if ne (len $parts) 2 }}
{{- fail (printf "source %q: boundedSnapshot table %q must be written as schema.table" $s.name $table) }}
{{- end }}
debezium.source.snapshot.select.statement.overrides.{{ $table }}=SELECT * FROM [{{ index $parts 0 }}].[{{ index $parts 1 }}] WHERE [{{ $column }}] >= DATEADD(second, -{{ $v.recovery.boundedSnapshotMarginSeconds }}, COALESCE((SELECT MAX(at_{{ $clockTime }}) FROM {{ $clockTable }} WHERE lsn <= 0x__CK_SNAPSHOT_LSN__), '19000101'))
{{- end }}
{{- else }}
{{- fail (printf "source %q: boundedSnapshot is not available for %s" $s.name $s.type) }}
{{- end }}
{{- end }}
{{- range $k, $val := $s.extra }}
{{ $k }}={{ $val }}
{{- end }}
quarkus.log.console.json=true
{{- end -}}


{{- define "changekeep.logSelector" -}}
{{- default (printf "{namespace=%q, container=\"debezium\"}" .Release.Namespace) .Values.logs.streamSelector -}}
{{- end -}}

{{- define "changekeep.lokiRuleGroups" -}}
{{- $sel := include "changekeep.logSelector" . -}}
groups:
  - name: changekeep-logs
    rules:
      - alert: ChangekeepPositionLost
        expr: |-
          sum by (namespace, pod) (count_over_time({{ $sel }} |~ `(?i)no longer available on the server|ChangeStreamHistoryLost|resume token (was )?not found|resume of change stream was not possible` [10m])) > 0
        labels:
          severity: critical
        annotations:
          summary: "{{ "{{" }} $labels.pod {{ "}}" }}: the saved position is no longer in the source log; changes may have been lost"
      - alert: ChangekeepOffsetNotSaved
        expr: |-
          sum by (namespace, pod) (count_over_time({{ $sel }} |~ `Flush of the offsets failed` [10m])) > 0
        for: 5m
        labels:
          severity: critical
        annotations:
          summary: "{{ "{{" }} $labels.pod {{ "}}" }} cannot save its offset; the next restart will lose or repeat changes"
      - alert: ChangekeepSnapshotRan
        expr: |-
          sum by (namespace, pod) (count_over_time({{ $sel }} |~ `Snapshot ended with SnapshotResult \[status=(COMPLETED|ABORTED)|Preparing to use \d+ thread\(s\) to snapshot|Snapshot step 1 -` [10m])) > 0
        labels:
          severity: warning
        annotations:
          summary: "{{ "{{" }} $labels.pod {{ "}}" }} ran a snapshot: it had no valid offset"
      - alert: ChangekeepSinkRejected
        expr: |-
          sum by (namespace, pod) (count_over_time({{ $sel }} |~ `PERMISSION_DENIED|NOT_FOUND|INVALID_ARGUMENT|RESOURCE_EXHAUSTED` | json | level=~"ERROR|FATAL" [10m])) > 0
        for: 5m
        labels:
          severity: critical
        annotations:
          summary: "{{ "{{" }} $labels.pod {{ "}}" }}: the sink is rejecting messages (permissions, missing topic or message too large)"
      - alert: ChangekeepReplicationSlotMissing
        expr: |-
          sum by (namespace, pod) (count_over_time({{ $sel }} |~ `(?i)replication slot .* does not exist` [10m])) > 0
        labels:
          severity: critical
        annotations:
          summary: "{{ "{{" }} $labels.pod {{ "}}" }}: the PostgreSQL replication slot is gone"
      - alert: ChangekeepErrorBurst
        expr: |-
          sum by (namespace, pod) (count_over_time({{ $sel }} | json | level=~"ERROR|FATAL" [10m])) > {{ .Values.logs.lokiRules.maxErrorsPer10m }}
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: "{{ "{{" }} $labels.pod {{ "}}" }} logged {{ "{{" }} $value {{ "}}" }} errors in 10 minutes"
{{- end -}}

{{- define "changekeep.ruleGroups" -}}
{{- $r := .Values.metrics.prometheusRule -}}
- name: changekeep
  rules:
    - alert: ChangekeepLagHigh
      expr: max by (namespace, server) (debezium_metrics_MilliSecondsBehindSource{context="streaming"}) / 1000 > {{ $r.maxLagSeconds }}
      for: 10m
      labels:
        severity: warning
      annotations:
        summary: "{{ "{{" }} $labels.server {{ "}}" }} is {{ "{{" }} $value | humanizeDuration {{ "}}" }} behind its source"
    - alert: ChangekeepNoEvents
      expr: min by (namespace, server) (debezium_metrics_MilliSecondsSinceLastEvent{context="streaming"}) / 60000 > {{ $r.maxSilenceMinutes }}
      for: 5m
      labels:
        severity: info
      annotations:
        summary: "{{ "{{" }} $labels.server {{ "}}" }} has not captured a change for {{ "{{" }} $value | printf \"%.0f\" {{ "}}" }} minutes"
    - alert: ChangekeepNotStreaming
      expr: max by (namespace, server) (debezium_metrics_Connected{context="streaming"}) == 0
      for: 5m
      labels:
        severity: critical
      annotations:
        summary: "{{ "{{" }} $labels.server {{ "}}" }} lost its connection to the source and did not recover"
    - alert: ChangekeepSnapshotRunning
      expr: max by (namespace, server) (debezium_metrics_SnapshotRunning{context="snapshot"}) == 1
      for: 15m
      labels:
        severity: warning
      annotations:
        summary: "{{ "{{" }} $labels.server {{ "}}" }} has been snapshotting for more than 15 minutes"
{{- end -}}

{{- define "changekeep.monitoringSelector" -}}
app.kubernetes.io/name: {{ include "changekeep.name" .root }}-monitoring
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end -}}

{{- define "changekeep.monitoringLabels" -}}
{{ include "changekeep.monitoringSelector" . }}
app.kubernetes.io/managed-by: {{ .root.Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .root.Chart.Name .root.Chart.Version }}
{{- end -}}
