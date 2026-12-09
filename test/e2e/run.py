#!/usr/bin/env python3
"""End-to-end test on a dedicated local minikube cluster.

Writes 400 rows while deleting the connector pod, then checks that all 400
changes reached the sink. Everything runs locally: no cloud account is used
and no other kube context is touched.

    ./test/e2e/run.py --source mongodb --sink pubsub
    ./test/e2e/run.py --source postgres --sink kafka
    ./test/e2e/run.py --source sqlserver --sink pubsub --accept-mssql-eula
    ./test/e2e/run.py --source mysql --sink pubsub --scenario recovery
    ./test/e2e/run.py --source postgres --sink pubsub --scenario pii
    ./test/e2e/run.py --source mongodb --sink pubsub --scenario bounded
    ./test/e2e/run.py all
    ./test/e2e/run.py down
"""
import argparse
import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time

PROFILE = "changekeep"
HERE = os.path.dirname(os.path.abspath(__file__))
CHART = os.path.join(HERE, "..", "..", "charts", "changekeep")
HEARTBEAT = "changekeep-heartbeat"
ROWS = 400
PII_SALT = "e2e-pii-salt-0123456789abcdefghijklmnop"
PII_ROWS = 20
OLD_ROWS = 2000
PII_RELATIONAL = {"email": "tokenize", "phone": "mask", "notes": "drop"}
PII_KEY = "ZTJlLXBpaS1rZXktMDEyMzQ1Njc4OWFiY2RlZmdoaWo="
PII_KEY_NEW = "ZTJlLXBpaS1uZXcta2V5LTAxMjM0NTY3ODlhYmNkZWY="
KEYSTORE_PASSWORD = "e2e-Secret-Keys-654"
KEYSTORE_PORT = 15432
PEOPLE = 5

os.environ["KUBECONFIG"] = os.path.join(tempfile.gettempdir(), "changekeep-e2e-kubeconfig")


def sh(*args, check=True, stdin=None):
    result = subprocess.run(args, capture_output=True, text=True, input=stdin)
    if check and result.returncode != 0:
        sys.exit(f"command failed: {' '.join(args)}\n{result.stdout}\n{result.stderr}")
    return result.stdout


def kubectl(ns, *args, **kwargs):
    return sh("kubectl", "--context", PROFILE, "-n", ns, *args, **kwargs)


def execute(ns, target, *command, **kwargs):
    return kubectl(ns, "exec", target, "--", *command, **kwargs)


class MongoDB:
    name = "mongodb"
    workload = "deploy/mongo"
    topic = "orders.shop.orders"
    source = {"type": "mongodb", "tls": False, "include": {"collections": ["shop.orders"]}}
    secrets = ["e2e-Secret-Mongo-456"]

    def mongosh(self, script):
        return ["mongosh", "--quiet", "-u", "root", "-p", self.secrets[0], "--authenticationDatabase", "admin", "--eval", script]

    def init(self, ns):
        script = 'try { rs.status().ok } catch (e) { rs.initiate({_id: "rs0", members: [{_id: 0, host: "mongo:27017"}]}).ok }'
        execute(ns, self.workload, *self.mongosh(script))
        time.sleep(8)
        execute(ns, self.workload, *self.mongosh(
            'db.getSiblingDB("shop").orders.insertOne({seed: true, email: "seed@example.com", notes: "allergic to seeds", '
            'contact: {phone: "+56 9 5550 0000", city: "Santiago"}})'))
        if self.old_rows:
            self.write_old(ns)

    def writer(self, ns, run, first=1, count=ROWS, delay_ms=100):
        script = (f"d = db.getSiblingDB('shop').orders; for (i = {first}; i < {first + count}; i++) "
                  f"{{ d.insertOne({{test: '{run}', n: i, updatedAt: new Date()}}); sleep({delay_ms}) }}")
        return ["kubectl", "--context", PROFILE, "-n", ns, "exec", self.workload, "--", *self.mongosh(script)]

    def lose_position(self, ns):
        """Write more than the oplog holds (990 MB in this test) so the saved resume token falls out of it."""
        fill = "j = db.getSiblingDB('junk').filler; p = 'x'.repeat(1024 * 1024); for (i = 0; i < %d; i++) { j.insertOne({p: p}) }"
        execute(ns, self.workload, *self.mongosh(fill % 1300))
        time.sleep(75)  # the oplog is only truncated after the next checkpoint, and by new writes
        execute(ns, self.workload, *self.mongosh(fill % 100))
        execute(ns, self.workload, *self.mongosh("db.getSiblingDB('junk').dropDatabase().ok"))

    pii = {"shop.orders": {"email": "tokenize", "notes": "drop", "contact.phone": "mask"}}
    bounded = {"shop.orders": "updatedAt"}
    old_rows = 0

    def write_old(self, ns):
        script = ("d = db.getSiblingDB('shop').orders; when = new Date(Date.now() - 2 * 86400000); rows = []; "
                  f"for (i = 1; i <= {self.old_rows}; i++) {{ rows.push({{test: 'old', n: i, updatedAt: when}}) }}; d.insertMany(rows).acknowledged")
        execute(ns, self.workload, *self.mongosh(script))

    def pii_write(self, ns, run):
        script = (f"d = db.getSiblingDB('shop').orders; for (i = 1; i <= {PII_ROWS}; i++) {{ d.insertOne({{test: '{run}', n: i, "
                  "email: 'user' + i + '@example.com', notes: 'allergic to nuts ' + i, contact: {phone: '+56 9 5550 ' + (1000 + i), city: 'Santiago'}}) }; "
                  f"d.updateOne({{test: '{run}', n: 1}}, {{$set: {{email: 'changed@example.com', 'contact.phone': '+56 9 5550 9999'}}}}); "
                  f"d.deleteOne({{test: '{run}', n: 2}})")
        execute(ns, self.workload, *self.mongosh(script))

    def pii_check(self, row, n):
        token = hashlib.sha256((PII_SALT + f"user{n}@example.com").encode()).hexdigest()
        return row.get("email") == token and "notes" not in row and row.get("contact") == {"phone": "*" * 10, "city": "Santiago"}

    def row(self, payload):
        return json.loads(payload["after"]) if payload.get("after") else {}

    shred_policy = {"pii": {"shop.orders": {"email": "tokenize", "address": "encrypt", "health.diagnosis": "shred"}},
                    "piiSubjects": {"shop.orders": "customer"}}

    def shred_write(self, ns, run, first, count):
        script = (f"d = db.getSiblingDB('shop').orders; for (i = {first}; i < {first + count}; i++) {{ d.insertOne({{test: '{run}', n: i, customer: i % {PEOPLE} + 1, "
                  "email: 'user' + i + '@example.com', address: 'Calle ' + i, health: {diagnosis: 'asthma ' + i, since: 2020}}) }")
        execute(ns, self.workload, *self.mongosh(script))

    def shred_change(self, ns, run, n):
        script = (f"db.getSiblingDB('shop').orders.updateOne({{test: '{run}', n: {n}}}, "
                  "{$set: {address: 'Calle changed', 'health.diagnosis': 'flu changed'}}).modifiedCount")
        execute(ns, self.workload, *self.mongosh(script))

    def shred_values(self, row):
        return row.get("customer"), row.get("address"), (row.get("health") or {}).get("diagnosis")


class Relational:
    """What the SQL sources share for the personal data scenario."""

    stamp = "updated_at timestamp default current_timestamp"
    old_stamp = "current_timestamp"
    old_rows = 0

    @property
    def columns(self):
        return f"email varchar(128), phone varchar(32), notes varchar(255), customer int, address varchar(255), diagnosis varchar(255), {self.stamp}"

    @property
    def bounded(self):
        return {self.source["include"]["tables"][0]: "updated_at"}

    def write_old(self, ns):
        for first in range(1, self.old_rows + 1, 500):
            rows = ", ".join(f"('old', {i}, {self.old_stamp})" for i in range(first, min(first + 500, self.old_rows + 1)))
            execute(ns, self.workload, *self.statement(f"insert into orders (test, n, updated_at) values {rows}"))

    def touch_while_down(self, ns, run):
        """Gives the rows personal data while the connector is down, so the recovery snapshot has to protect it."""
        execute(ns, self.workload, *self.statement(
            f"update orders set email = concat('user', n, '@example.com'), updated_at = current_timestamp where test = '{run}'"))

    seed = "insert into orders (test, n, email, phone, notes) values ('seed', 0, 'seed@example.com', '+56 9 5550 0000', 'allergic to seeds')"

    @property
    def pii(self):
        return {self.source["include"]["tables"][0]: PII_RELATIONAL}

    def pii_write(self, ns, run):
        rows = ", ".join(f"('{run}', {i}, 'user{i}@example.com', '+56 9 5550 {1000 + i}', 'allergic to nuts {i}')" for i in range(1, PII_ROWS + 1))
        for sql in (f"insert into orders (test, n, email, phone, notes) values {rows}",
                    f"update orders set email = 'changed@example.com', phone = '+56 9 5550 9999' where test = '{run}' and n = 1",
                    f"delete from orders where test = '{run}' and n = 2"):
            execute(ns, self.workload, *self.statement(sql))

    def pii_check(self, row, n):
        token = hashlib.sha256((PII_SALT + f"user{n}@example.com").encode()).hexdigest()
        return row.get("email") == token and row.get("phone") == "*" * 10 and "notes" not in row

    @property
    def shred_policy(self):
        table = self.source["include"]["tables"][0]
        return {"pii": {table: dict(PII_RELATIONAL, address="encrypt", diagnosis="shred")}, "piiSubjects": {table: "customer"}}

    def shred_write(self, ns, run, first, count):
        rows = ", ".join(f"('{run}', {i}, {i % PEOPLE + 1}, 'user{i}@example.com', 'Calle {i}', 'asthma {i}')" for i in range(first, first + count))
        execute(ns, self.workload, *self.statement(f"insert into orders (test, n, customer, email, address, diagnosis) values {rows}"))

    def shred_change(self, ns, run, n):
        execute(ns, self.workload, *self.statement(f"update orders set address = 'Calle changed', diagnosis = 'flu changed' where test = '{run}' and n = {n}"))

    def shred_values(self, row):
        return row.get("customer"), row.get("address"), row.get("diagnosis")


class Postgres(Relational):
    stamp = "updated_at timestamptz default now()"
    old_stamp = "now() - interval '2 days'"
    name = "postgres"
    workload = "deploy/postgres"
    topic = "orders.public.orders"
    source = {"type": "postgres", "tls": False, "include": {"tables": ["public.orders"]}}
    secrets = ["e2e-Secret-Pg-123"]

    def statement(self, sql):
        return self.psql(sql)

    def psql(self, sql):
        return ["psql", "-U", "postgres", "-d", "shop", "-v", "ON_ERROR_STOP=1", "-c", sql]

    def init(self, ns):
        execute(ns, self.workload, *self.psql(f"create table if not exists orders (id serial primary key, test text, n int, {self.columns})"))
        execute(ns, self.workload, *self.psql(self.seed))
        if self.old_rows:
            self.write_old(ns)

    def writer(self, ns, run, first=1, count=ROWS, delay_ms=100):
        sql = (f"do $$ begin for i in {first}..{first + count - 1} loop insert into orders (test, n) values ('{run}', i); commit; "
               f"perform pg_sleep({delay_ms / 1000}); end loop; end $$")
        return ["kubectl", "--context", PROFILE, "-n", ns, "exec", self.workload, "--", *self.psql(sql)]

    def lose_position(self, ns):
        """Drop the replication slot while the connector is stopped."""
        execute(ns, self.workload, *self.psql("select pg_drop_replication_slot('changekeep_orders')"))

    def row(self, payload):
        return payload.get("after") or {}


class MySQL(Relational):
    stamp = "updated_at timestamp default current_timestamp on update current_timestamp"
    old_stamp = "now() - interval 2 day"
    name = "mysql"
    workload = "deploy/mysql"
    topic = "orders.shop.orders"
    source = {"type": "mysql", "serverId": 184054, "include": {"tables": ["shop.orders"]}}
    secrets = ["e2e-Secret-My-321"]

    def statement(self, sql):
        return self.mysql(sql)

    def mysql(self, sql):
        return ["env", f"MYSQL_PWD={self.secrets[0]}", "mysql", "-uroot", "-h127.0.0.1", "shop", "-e", sql]

    def init(self, ns):
        for _ in range(60):  # over TCP: the server that prepares the data directory only listens on the socket, and stops afterwards
            if kubectl(ns, "exec", self.workload, "--", *self.mysql("select 1"), check=False):
                break
            time.sleep(5)
        else:
            sys.exit("MySQL did not accept connections in 5 minutes:\n" + kubectl(ns, "logs", self.workload, "--tail=40", check=False))
        execute(ns, self.workload, *self.mysql(f"create table if not exists orders (id int auto_increment primary key, test varchar(64), n int, {self.columns})"))
        execute(ns, self.workload, *self.mysql(self.seed))
        if self.old_rows:
            self.write_old(ns)

    def writer(self, ns, run, first=1, count=ROWS, delay_ms=100):
        loop = (f"export MYSQL_PWD={self.secrets[0]}; for i in $(seq {first} {first + count - 1}); do "
                f"mysql -uroot -h127.0.0.1 shop -e \"insert into orders (test, n) values ('{run}', $i)\"; sleep {delay_ms / 1000}; done")
        return ["kubectl", "--context", PROFILE, "-n", ns, "exec", self.workload, "--", "sh", "-c", loop]

    def lose_position(self, ns):
        """Rotate and purge the binlog files the connector was reading."""
        execute(ns, self.workload, *self.mysql("flush binary logs; purge binary logs before date_add(now(), interval 1 day)"))

    def row(self, payload):
        return payload.get("after") or {}


class SQLServer(Relational):
    """Needs the Microsoft SQL Server license accepted (--accept-mssql-eula)."""

    name = "sqlserver"
    workload = "deploy/mssql"
    topic = "orders.shop.dbo.orders"
    source = {"type": "sqlserver", "trustServerCertificate": True, "include": {"tables": ["dbo.orders"]}}
    stamp = "updated_at datetime2 default sysdatetime()"
    old_stamp = "dateadd(day, -2, sysdatetime())"
    secrets = ["e2e-Secret-Sql-789"]

    def statement(self, sql):
        return self.sqlcmd(sql)

    def sqlcmd(self, sql, database="shop"):
        return ["/opt/mssql-tools18/bin/sqlcmd", "-S", "localhost", "-U", "sa", "-P", self.secrets[0], "-C", "-b", "-d", database, "-Q", sql]

    def init(self, ns):
        for _ in range(40):
            if "1" in kubectl(ns, "exec", self.workload, "--", *self.sqlcmd("select 1", "master"), check=False):
                break
            time.sleep(5)
        execute(ns, self.workload, *self.sqlcmd("if db_id('shop') is null create database shop", "master"))
        execute(ns, self.workload, *self.sqlcmd("if (select is_cdc_enabled from sys.databases where name = 'shop') = 0 exec sys.sp_cdc_enable_db"))
        execute(ns, self.workload, *self.sqlcmd(f"if object_id('dbo.orders') is null create table dbo.orders (id int identity primary key, test varchar(64), n int, {self.columns})"))
        execute(ns, self.workload, *self.sqlcmd(
            "if not exists (select 1 from cdc.change_tables where source_object_id = object_id('dbo.orders')) "
            "exec sys.sp_cdc_enable_table @source_schema = 'dbo', @source_name = 'orders', @role_name = null"))
        execute(ns, self.workload, *self.sqlcmd(self.seed))
        if self.old_rows:
            execute(ns, self.workload, *self.sqlcmd(
                "if object_id('dbo.changekeep_clock') is null create table dbo.changekeep_clock "
                "(lsn binary(10) not null primary key, at_local datetime2 not null, at_utc datetime2 not null)"))
            self.write_old(ns)

    def writer(self, ns, run, first=1, count=ROWS, delay_ms=100):
        sql = (f"set nocount on; declare @i int = {first}; while @i < {first + count} begin insert into dbo.orders (test, n) values ('{run}', @i); "
               f"waitfor delay '00:00:00.{delay_ms:03d}'; set @i += 1; end")
        return ["kubectl", "--context", PROFILE, "-n", ns, "exec", self.workload, "--", *self.sqlcmd(sql)]

    def lose_position(self, ns):
        """Clean the change table up to the newest LSN, once the capture job has copied what was written."""
        count, stable = None, 0
        for _ in range(24):
            now = kubectl(ns, "exec", self.workload, "--", *self.sqlcmd("set nocount on; select count(*) from cdc.dbo_orders_CT"), check=False).split()
            stable = stable + 1 if now and now == count else 0
            count = now
            if stable >= 2:
                break
            time.sleep(5)
        execute(ns, self.workload, *self.sqlcmd(
            "declare @lsn binary(10) = sys.fn_cdc_get_max_lsn(); "
            "exec sys.sp_cdc_cleanup_change_table @capture_instance = 'dbo_orders', @low_water_mark = @lsn"))

    def row(self, payload):
        return payload.get("after") or {}


class PubSub:
    name = "pubsub"
    workload = "deploy/pubsub"
    values = {"type": "pubsub", "pubsub": {"projectId": "demo", "address": "pubsub:8085"}}
    api = "http://localhost:8085/v1/projects/demo"

    def call(self, ns, method, path, body=None):
        command = ["curl", "-s", "-X", method, f"{self.api}/{path}"]
        if body is not None:
            command += ["-H", "Content-Type: application/json", "-d", json.dumps(body)]
        return execute(ns, self.workload, *command)

    def setup(self, ns, topics):
        for topic in topics:
            self.call(ns, "PUT", f"topics/{topic}")
            self.call(ns, "PUT", f"subscriptions/e2e-{topic}", {"topic": f"projects/demo/topics/{topic}", "ackDeadlineSeconds": 60})

    def read(self, ns, topic):
        messages, empty = [], 0
        while empty < 3:
            out = json.loads(self.call(ns, "POST", f"subscriptions/e2e-{topic}:pull", {"maxMessages": 500, "returnImmediately": True}) or "{}")
            received = out.get("receivedMessages", [])
            if not received:
                empty += 1
                continue
            empty = 0
            messages += [base64.b64decode(m["message"]["data"]).decode() for m in received]
            self.call(ns, "POST", f"subscriptions/e2e-{topic}:acknowledge", {"ackIds": [m["ackId"] for m in received]})
        return messages


class Kafka:
    name = "kafka"
    workload = "deploy/kafka"
    values = {"type": "kafka", "kafka": {"bootstrapServers": "kafka:9092"}}

    def setup(self, ns, topics):
        execute(ns, self.workload, "rpk", "topic", "create", *topics, check=False)

    def read(self, ns, topic):
        out = execute(ns, self.workload, "rpk", "topic", "consume", topic, "-o", ":end", "-f", "%v\n")
        return [line for line in out.splitlines() if line.strip()]


class Kinesis:
    name = "kinesis"
    workload = "deploy/localstack"
    values = {
        "type": "kinesis",
        "credentialsSecret": "sink-credentials",
        "kinesis": {"region": "us-east-1", "endpoint": "http://localstack:4566"},
    }

    def aws(self, ns, *args):
        return execute(ns, self.workload, "awslocal", "kinesis", *args, "--region", "us-east-1", "--output", "json")

    def setup(self, ns, topics):
        for topic in topics:
            execute(ns, self.workload, "awslocal", "kinesis", "create-stream", "--stream-name", topic, "--shard-count", "1", "--region", "us-east-1", check=False)
        time.sleep(5)

    def read(self, ns, topic):
        iterator = json.loads(self.aws(ns, "get-shard-iterator", "--stream-name", topic, "--shard-id", "shardId-000000000000", "--shard-iterator-type", "TRIM_HORIZON"))["ShardIterator"]
        messages = []
        while iterator:
            out = json.loads(self.aws(ns, "get-records", "--shard-iterator", iterator, "--limit", "1000"))
            messages += [base64.b64decode(r["Data"]).decode() for r in out["Records"]]
            if not out["Records"] and out.get("MillisBehindLatest", 0) == 0:
                break
            iterator = out.get("NextShardIterator")
        return messages


class EventHubs:
    """Azure Event Hubs emulator. Every change and heartbeat goes to one hub."""

    name = "eventhubs"
    workload = "deploy/eventhubs"
    values = {"type": "eventhubs", "credentialsSecret": "sink-credentials", "eventhubs": {"hubName": "changekeep"}}
    reader = """
import threading, time
from azure.eventhub import EventHubConsumerClient
client = EventHubConsumerClient.from_connection_string(
    "Endpoint=sb://localhost;SharedAccessKeyName=RootManageSharedAccessKey;SharedAccessKey=SAS_KEY_VALUE;UseDevelopmentEmulator=true;",
    consumer_group="e2e", eventhub_name="changekeep")
last = [time.time()]
def on_event(partition, event):
    if event:
        print(event.body_as_str(), flush=True)
        last[0] = time.time()
threading.Thread(target=lambda: client.receive(on_event=on_event, starting_position="-1"), daemon=True).start()
while time.time() - last[0] < 10:
    time.sleep(1)
"""

    def __init__(self):
        self.messages = None

    def setup(self, ns, topics):
        pass

    def read(self, ns, topic):
        if self.messages is None:
            out = kubectl(ns, "exec", self.workload, "-c", "tools", "--", "python", "-c", self.reader)
            self.messages = [line for line in out.splitlines() if line.startswith("{")]
        heartbeats = [m for m in self.messages if '"io.debezium.connector.common.Heartbeat"' in m]
        return heartbeats if topic == HEARTBEAT else [m for m in self.messages if m not in heartbeats]


SOURCES = {c.name: c for c in (MongoDB, Postgres, MySQL, SQLServer)}
SINKS = {c.name: c for c in (PubSub, Kafka, Kinesis, EventHubs)}


def start_cluster():
    if subprocess.run(["minikube", "status", "-p", PROFILE], capture_output=True).returncode != 0:
        sh("minikube", "start", "-p", PROFILE, "--driver=docker", "--cpus=4", "--memory=6g", "--cni=calico")
    sh("minikube", "update-context", "-p", PROFILE)


NETWORK_POLICY = {
    "enabled": True,
    "egress": [
        {"to": [{"podSelector": {}}], "ports": [{"port": 27017}, {"port": 5432}, {"port": 3306}, {"port": 1433},
                                                 {"port": 8085}, {"port": 9092}, {"port": 4566}, {"port": 5672}]},
        {"ports": [{"port": 443}]},
    ],
}


def deploy(source, sink, ns, overrides=None, wait=True):
    sh("kubectl", "--context", PROFILE, "delete", "namespace", ns, "--ignore-not-found", "--wait=true")
    sh("kubectl", "--context", PROFILE, "create", "namespace", ns)
    for manifest, workload in ((f"source-{source.name}.yaml", source.workload), (f"sink-{sink.name}.yaml", sink.workload)):
        kubectl(ns, "apply", "-f", os.path.join(HERE, manifest))
        kubectl(ns, "rollout", "status", workload, "--timeout=600s")

    overrides = dict(overrides or {})
    before = overrides.pop("before", None)
    if before:
        before(ns)
    for manifest, workload in overrides.pop("manifests", []):
        kubectl(ns, "apply", "-f", os.path.join(HERE, manifest))
        kubectl(ns, "rollout", "status", workload, "--timeout=600s")
    secret = overrides.pop("secret", {})
    prepare = overrides.pop("prepare", None)
    if prepare:
        secret = prepare(ns, secret)
    if secret:
        patch_secret(ns, secret)

    source.init(ns)
    sink.setup(ns, [source.topic, HEARTBEAT])

    values = {
        "sink": sink.values,
        "storage": {"size": "100Mi"},
        "javaOpts": "-Xms128m -Xmx512m",
        "resources": {"requests": {"cpu": "100m", "memory": "384Mi"}, "limits": {"memory": "768Mi"}},
        "sources": [dict(source.source, name="orders", topicPrefix="orders", credentialsSecret="source-credentials")],
    }
    for key, value in (overrides or {}).items():
        if key == "source":
            values["sources"][0].update(value)
        else:
            values[key] = value
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(values, f)
    sh("helm", "upgrade", "--install", "changekeep", CHART, "--kube-context", PROFILE, "-n", ns, "-f", f.name)
    os.unlink(f.name)
    if wait:
        kubectl(ns, "rollout", "status", "statefulset/changekeep-orders", "--timeout=600s")
        time.sleep(20)


def patch_secret(ns, values):
    kubectl(ns, "patch", "secret", "source-credentials", "--type", "merge", "-p", json.dumps({"stringData": values}))


def wrap_key(ns, key):
    """What goes in the Secret for a key: the key itself, or the key wrapped by the key service of this run."""
    return key


def vault_certificates(ns):
    """Makes a certificate authority and a certificate for OpenBao with openssl, and stores them where the manifests expect them."""
    with tempfile.TemporaryDirectory() as d:
        def openssl(*args):
            subprocess.run(["openssl", *args], cwd=d, check=True, capture_output=True)

        openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=changekeep e2e CA", "-keyout", "ca.key", "-out", "ca.crt",
                "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign")
        openssl("req", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=openbao", "-keyout", "tls.key", "-out", "tls.csr")
        with open(os.path.join(d, "ext"), "w") as f:
            f.write("subjectAltName=DNS:openbao\nextendedKeyUsage=serverAuth\n")
        openssl("x509", "-req", "-in", "tls.csr", "-CA", "ca.crt", "-CAkey", "ca.key", "-CAcreateserial", "-days", "2", "-extfile", "ext", "-out", "tls.crt")
        with open(os.path.join(d, "listener.hcl"), "w") as f:
            f.write('listener "tcp" {\n  address = "0.0.0.0:8300"\n  tls_cert_file = "/tls/tls.crt"\n  tls_key_file = "/tls/tls.key"\n}\n')
        kubectl(ns, "create", "secret", "generic", "openbao-tls", *(f"--from-file={os.path.join(d, name)}" for name in ("tls.crt", "tls.key", "listener.hcl")))
        kubectl(ns, "create", "configmap", "vault-ca", f"--from-file={os.path.join(d, 'ca.crt')}")


def use_vault(ns, secret):
    """Sets up OpenBao (the Vault API) with a transit key and Kubernetes authentication, and wraps the keys with it."""
    global wrap_key

    def bao(*args):
        return execute(ns, "deploy/openbao", "env", "BAO_ADDR=http://127.0.0.1:8200", "BAO_TOKEN=root", "bao", *args)

    binding = f"changekeep-e2e-openbao-{ns}"
    sh("kubectl", "--context", PROFILE, "delete", "clusterrolebinding", binding, "--ignore-not-found")
    sh("kubectl", "--context", PROFILE, "create", "clusterrolebinding", binding, "--clusterrole=system:auth-delegator", f"--serviceaccount={ns}:openbao")
    bao("secrets", "enable", "transit")
    bao("write", "-f", "transit/keys/changekeep")
    bao("auth", "enable", "kubernetes")
    bao("write", "auth/kubernetes/config", "kubernetes_host=https://kubernetes.default.svc")
    execute(ns, "deploy/openbao", "sh", "-c", "export BAO_ADDR=http://127.0.0.1:8200 BAO_TOKEN=root; "
            "echo 'path \"transit/decrypt/changekeep\" { capabilities = [\"update\"] }' | bao policy write changekeep -")
    bao("write", "auth/kubernetes/role/changekeep", "bound_service_account_names=changekeep", f"bound_service_account_namespaces={ns}",
        "policies=changekeep", "ttl=10m")
    wrap_key = lambda ns, key: bao("write", "-field=ciphertext", "transit/encrypt/changekeep", f"plaintext={key}").strip()  # noqa: E731
    return dict(secret, CK_PII_KEY=wrap_key(ns, secret["CK_PII_KEY"]))


def write(source, ns, run_id, first, count):
    result = subprocess.run(source.writer(ns, run_id, first, count, 0), capture_output=True, text=True)
    if result.returncode != 0:
        sys.exit(f"writer failed: {result.stderr}")


def collect(source, sink, ns, run_id):
    """Returns (operation, n) for every change of this run found in the sink."""
    events = []
    for message in sink.read(ns, source.topic):
        envelope = json.loads(message)
        payload = envelope.get("payload", envelope)
        row = source.row(payload)
        if row.get("test") == run_id:
            events.append((payload.get("op"), row["n"]))
    return events


def connector_messages(ns, previous=False):
    args = ["logs", "changekeep-orders-0", "-c", "debezium"] + (["--previous"] if previous else [])
    messages = []
    for line in kubectl(ns, *args, check=False).splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        messages.append((entry.get("level"), entry.get("message", "").replace("\n", " ")))
    return messages


def restart_scenario(source, sink, ns):
    run_id = f"run-{int(time.time())}"
    print(f"   writing {ROWS} rows and deleting the connector pod halfway", flush=True)
    writer = subprocess.Popen(source.writer(ns, run_id), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    time.sleep(12)
    kubectl(ns, "delete", "pod", "changekeep-orders-0", "--wait=false")
    if writer.wait() != 0:
        sys.exit(f"writer failed: {writer.stderr.read()}")
    kubectl(ns, "rollout", "status", "statefulset/changekeep-orders", "--timeout=300s")
    time.sleep(25)

    seen = [n for _, n in collect(source, sink, ns, run_id)]
    heartbeats = len(sink.read(ns, HEARTBEAT))
    logs = kubectl(ns, "logs", "changekeep-orders-0", "-c", "debezium")
    resumed = "Found previous partition offset" in logs
    flush_failed = "Flush of the offsets failed" in logs
    leaked = any(secret in logs for secret in source.secrets)

    missing = sorted(set(range(1, ROWS + 1)) - set(seen))
    ok = not missing and heartbeats > 0 and resumed and not flush_failed and not leaked
    print(f"   received {len(seen)}, distinct {len(set(seen))} of {ROWS}, duplicates {len(seen) - len(set(seen))}, "
          f"heartbeats {heartbeats}, resumed from offset: {resumed}, offset flush failed: {flush_failed}, credentials in logs: {leaked}")
    print(f"   {'PASS' if ok else 'FAIL'}" + (f" (missing: {missing[:20]})" if missing else ""), flush=True)
    return ok


def recovery_scenario(source, sink, ns):
    """The connector is down while the source discards the log position it had saved."""
    run_id = f"run-{int(time.time())}"
    lose_and_recover(source, ns, run_id)
    return recovery_tail(source, sink, ns, run_id, 140)


def lose_and_recover(source, ns, run_id):
    print("   writing 50 rows with the connector running", flush=True)
    write(source, ns, run_id, 1, 50)
    time.sleep(15)

    print("   stopping the connector, writing 70 rows and discarding the source log in between", flush=True)
    kubectl(ns, "scale", "statefulset/changekeep-orders", "--replicas=0")
    kubectl(ns, "wait", "--for=delete", "pod/changekeep-orders-0", "--timeout=180s", check=False)
    write(source, ns, run_id, 51, 50)
    if hasattr(source, "touch_while_down") and source.old_rows:
        source.touch_while_down(ns, run_id)
    source.lose_position(ns)
    write(source, ns, run_id, 101, 20)

    print("   starting the connector again", flush=True)
    kubectl(ns, "scale", "statefulset/changekeep-orders", "--replicas=1")
    kubectl(ns, "rollout", "status", "statefulset/changekeep-orders", "--timeout=300s", check=False)
    time.sleep(40)
    write(source, ns, run_id, 121, 20)
    time.sleep(30)


def bounded_scenario(source, sink, ns):
    """Same loss as recovery, but the snapshot that rebuilds the connector must only read what changed since the saved position."""
    run_id = f"run-{int(time.time())}"
    total = 140
    lose_and_recover(source, ns, run_id)

    old, seen, reread = [], [], {}
    raw = sink.read(ns, source.topic)
    for message in raw:
        envelope = json.loads(message)
        payload = envelope.get("payload", envelope)
        row = source.row(payload)
        if row.get("test") == "old":
            old.append(row["n"])
        elif row.get("test") == run_id:
            seen.append(row["n"])
            if payload.get("op") == "r":
                reread[row["n"]] = row
    protected = True
    if hasattr(source, "touch_while_down"):
        exposed = "@example.com" in "\n".join(raw)
        protected = not exposed and len(reread) >= 100 and all(
            row.get("email") == hashlib.sha256((PII_SALT + f"user{n}@example.com").encode()).hexdigest() for n, row in reread.items() if n <= 100)
        print(f"   recovery snapshot read {len(reread)} rows of this run, personal data protected in them: {protected}")
    init = kubectl(ns, "logs", "changekeep-orders-0", "-c", "config", check=False).strip()
    text = " ".join(m for _, m in connector_messages(ns) + connector_messages(ns, previous=True))
    snapshot = "Snapshot ended with SnapshotResult [status=COMPLETED" in text
    print(f"   init container: {init[:200]}")

    missing = sorted(set(range(1, total + 1)) - set(seen))
    first_load_complete = set(old) == set(range(1, source.old_rows + 1))
    ok = not missing and snapshot and first_load_complete and len(old) == source.old_rows and "modified since" in init and protected
    print(f"   received {len(seen)}, distinct {len(set(seen))} of {total}, duplicates {len(seen) - len(set(seen))}, rebuilt with a snapshot: {snapshot}, "
          f"old rows in the first load: {len(set(old))} of {source.old_rows}, old rows read again on recovery: {len(old) - len(set(old))}")
    print(f"   {'PASS' if ok else 'FAIL'}" + (f" (missing: {missing[:20]}, {len(missing)} rows)" if missing else ""), flush=True)
    return ok


def recovery_tail(source, sink, ns, run_id, total):
    events = collect(source, sink, ns, run_id)
    seen = [n for _, n in events]
    operations = {op: sum(1 for o, _ in events if o == op) for op in sorted({o for o, _ in events})}
    messages = connector_messages(ns) + connector_messages(ns, previous=True)
    text = " ".join(m for _, m in messages)
    snapshot = "Snapshot ended with SnapshotResult [status=COMPLETED" in text
    leaked = any(secret in text for secret in source.secrets)
    hints = ("no longer available", "ChangeStreamHistoryLost", "resume token", "not possible", "does not exist", "is not valid", "will be performed", "napshot is required")
    for message in dict.fromkeys(m for _, m in messages if any(h in m for h in hints)):
        print(f"   connector: {message[:230]}")
    for message in dict.fromkeys(m for level, m in messages if level == "ERROR"):
        print(f"   connector error: {message[:230]}")

    missing = sorted(set(range(1, total + 1)) - set(seen))
    ok = not missing and snapshot and not leaked
    print(f"   received {len(seen)}, distinct {len(set(seen))} of {total}, duplicates {len(seen) - len(set(seen))}, "
          f"by operation {operations}, rebuilt with a snapshot: {snapshot}, credentials in logs: {leaked}")
    print(f"   {'PASS' if ok else 'FAIL'}" + (f" (missing: {missing[:20]}{'...' if len(missing) > 20 else ''}, {len(missing)} rows)" if missing else ""), flush=True)
    return ok


def tls_scenario(source, sink, ns):
    """TLS is required but the test database only speaks plaintext: the connector must refuse to connect."""
    print("   requiring TLS against a database without it", flush=True)
    time.sleep(100)
    ready = kubectl(ns, "get", "pod", "changekeep-orders-0", "-o", "jsonpath={.status.containerStatuses[0].ready}", check=False)
    lines = kubectl(ns, "logs", "changekeep-orders-0", "-c", "debezium", check=False) + kubectl(ns, "logs", "changekeep-orders-0", "-c", "debezium", "--previous", check=False)
    reasons = [line for line in lines.splitlines() if any(word in line for word in ("SSL", "TLS", "handshake"))]
    refused = ready != "true" and bool(reasons)
    if reasons:
        try:
            print(f"   connector: {json.loads(reasons[-1]).get('message', '')[:230]}")
        except ValueError:
            print(f"   connector: {reasons[-1][:230]}")
    print(f"   connector ready: {ready == 'true'}, refused for a TLS reason: {refused}")
    print(f"   {'PASS' if refused else 'FAIL'}", flush=True)
    return refused


def pii_scenario(source, sink, ns):
    """Personal data must be dropped, masked or tokenized before it reaches the sink, in the snapshot and in every later change."""
    run_id = f"run-{int(time.time())}"
    print(f"   writing {PII_ROWS} rows with personal data, then one update and one delete", flush=True)
    source.pii_write(ns, run_id)
    time.sleep(25)

    raw = sink.read(ns, source.topic)
    creates, operations, snapshot = {}, set(), False
    for message in raw:
        envelope = json.loads(message)
        payload = envelope.get("payload", envelope)
        operations.add(payload.get("op"))
        snapshot = snapshot or payload.get("op") == "r"
        row = source.row(payload)
        if row.get("test") == run_id and payload.get("op") == "c":
            creates[row["n"]] = row
    text = "\n".join(raw)
    exposed = [word for word in ("@example.com", "+56 9", "allergic") if word in text]
    protected = len(creates) == PII_ROWS and all(source.pii_check(row, n) for n, row in creates.items())

    logs = kubectl(ns, "logs", "changekeep-orders-0", "--all-containers", check=False)
    config = kubectl(ns, "get", "configmap", "changekeep-orders", "-o", "yaml")
    salt_exposed = PII_SALT in logs or PII_SALT in config
    leaked = any(secret in logs for secret in source.secrets)

    ok = protected and not exposed and snapshot and {"c", "u", "d"} <= operations and not salt_exposed and not leaked
    print(f"   received {len(creates)} of {PII_ROWS} inserts, operations {sorted(o for o in operations if o)}, snapshot rows included: {snapshot}, "
          f"fields protected as declared: {protected}, raw personal data in the sink: {exposed or 'none'}, "
          f"salt in logs or ConfigMap: {salt_exposed}, credentials in logs: {leaked}")
    print(f"   {'PASS' if ok else 'FAIL'}", flush=True)
    return ok


def shred_scenario(source, sink, ns):
    """Fields are encrypted with the key of the source or of each person. Destroying a person's key makes their values unreadable for good."""
    sys.path.insert(0, os.path.join(HERE, "..", "..", "keys"))
    try:
        import changekeep_keys as keys
        import cryptography  # noqa: F401
        import pg8000  # noqa: F401
    except ImportError:
        sys.exit("this scenario needs: pip install -r keys/requirements.txt")

    execute(ns, "deploy/keystore", "psql", "-U", "postgres", "-d", "keys", "-v", "ON_ERROR_STOP=1", "-c",
            open(os.path.join(HERE, "..", "..", "keys", "schema.sql")).read())
    forward = subprocess.Popen(["kubectl", "--context", PROFILE, "-n", ns, "port-forward", "svc/keystore", f"{KEYSTORE_PORT}:5432"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(4)
    try:
        return shred_checks(source, sink, ns, keys)
    finally:
        forward.terminate()


def shred_checks(source, sink, ns, keys):
    run_id = f"run-{int(time.time())}"
    ring = keys.Ring(PII_KEY, "")
    victim = 3
    stars = "*" * 10

    def store():
        return keys.Store(f"jdbc:postgresql://127.0.0.1:{KEYSTORE_PORT}/keys", "postgres", KEYSTORE_PASSWORD)

    def read():
        """Returns the raw text and, for every change of this run that carries a row, (operation, n, customer, address, diagnosis)."""
        raw = sink.read(ns, source.topic)
        events = []
        for message in raw:
            envelope = json.loads(message)
            payload = envelope.get("payload", envelope)
            row = source.row(payload)
            if row.get("test") == run_id:
                events.append((payload.get("op"), row["n"], *source.shred_values(row)))
        return "\n".join(raw), events

    def opens(value, keystore, with_ring=None):
        if not isinstance(value, str):
            return "(missing)"
        try:
            return keys.decrypt(value, with_ring or ring, keystore)
        except ValueError:
            return "(unreadable)"

    print(f"   writing {PII_ROWS} rows of {PEOPLE} people, with one update", flush=True)
    source.shred_write(ns, run_id, 1, PII_ROWS)
    source.shred_change(ns, run_id, 1)
    time.sleep(25)
    text, first = read()
    keystore = store()
    creates = {n: (customer, address, diagnosis) for op, n, customer, address, diagnosis in first if op == "c"}
    updates = [(address, diagnosis) for op, n, _, address, diagnosis in first if op == "u"]
    readable = len(creates) == PII_ROWS and all(
        opens(address, keystore) == f"Calle {n}" and opens(diagnosis, keystore) == f"asthma {n}" and str(diagnosis).startswith("ck2.")
        for n, (_, address, diagnosis) in creates.items())
    updated = bool(updates) and all(opens(a, keystore) == "Calle changed" and opens(d, keystore) == "flu changed" for a, d in updates)
    key_ids = {}
    for customer, _, diagnosis in creates.values():
        key_ids.setdefault(customer, set()).add(str(diagnosis).split(".")[1] if str(diagnosis).count(".") == 2 else diagnosis)
    one_key_each = len(key_ids) == PEOPLE and all(len(ids) == 1 for ids in key_ids.values()) and len(set.union(*key_ids.values())) == PEOPLE
    rows, _ = keystore.run("SELECT count(*), count(wrapped_key) FROM {table}")
    print(f"   received {len(creates)} of {PII_ROWS} inserts and {len(updates)} update, readable with the keys: {readable and updated}, "
          f"one key per person: {one_key_each}, keys in the store: {rows[0][1]} of {rows[0][0]}")

    print(f"   destroying the key of person {victim}, then writing {PII_ROWS} more rows", flush=True)
    result = keystore.shred(keys.subject_id("orders", victim))
    forgotten = all(opens(d, keystore) is None for c, _, d in creates.values() if c == victim)
    others = all(opens(d, keystore) == f"asthma {n}" for n, (c, _, d) in creates.items() if c != victim)
    still_encrypted = all(opens(a, keystore) == f"Calle {n}" for n, (_, a, _) in creates.items())
    time.sleep(12)
    source.shred_write(ns, run_id, PII_ROWS + 1, PII_ROWS)
    time.sleep(20)
    text2, second = read()
    later = {n: (customer, diagnosis) for op, n, customer, _, diagnosis in second if op == "c"}
    masked = len(later) == PII_ROWS and all(d == stars for c, d in later.values() if c == victim)
    kept = all(opens(d, keystore) == f"asthma {n}" for n, (c, d) in later.items() if c != victim)

    print("   deleting the connector pod, then writing again", flush=True)
    kubectl(ns, "delete", "pod", "changekeep-orders-0", "--wait=true")
    kubectl(ns, "rollout", "status", "statefulset/changekeep-orders", "--timeout=600s")
    source.shred_write(ns, run_id, 2 * PII_ROWS + 1, PII_ROWS)
    time.sleep(30)
    text3, third = read()
    last = {n: (customer, diagnosis) for op, n, customer, _, diagnosis in third if op == "c"}
    masked_after_restart = len(last) == PII_ROWS and all(d == stars for c, d in last.values() if c == victim)
    kept_after_restart = all(opens(d, keystore) == f"asthma {n}" for n, (c, d) in last.items() if c != victim)
    rows, _ = keystore.run("SELECT count(*), count(wrapped_key) FROM {table}")
    no_new_key = (rows[0][0], rows[0][1]) == (PEOPLE, PEOPLE - 1)

    print("   rotating the key of the source, then wrapping the keys of the people with the new one", flush=True)
    both = keys.Ring(PII_KEY_NEW, PII_KEY)

    def restart_and_write(secret, first):
        patch_secret(ns, secret)
        kubectl(ns, "delete", "pod", "changekeep-orders-0", "--wait=true")
        kubectl(ns, "rollout", "status", "statefulset/changekeep-orders", "--timeout=600s")
        source.shred_write(ns, run_id, first, PII_ROWS)
        time.sleep(30)
        raw, events = read()
        return raw, {n: (customer, address, diagnosis) for op, n, customer, address, diagnosis in events if op == "c"}

    def healthy(rows):
        return len(rows) == PII_ROWS and all(
            str(address).startswith(f"ck1.{both.current_id}.") and opens(address, keystore, both) == f"Calle {n}"
            and (diagnosis == stars if customer == victim else
                 opens(diagnosis, keystore, both) == f"asthma {n}" and {str(diagnosis).split(".")[1]} == key_ids[customer])
            for n, (customer, address, diagnosis) in rows.items())

    text4, rotated = restart_and_write({"CK_PII_KEY": wrap_key(ns, PII_KEY_NEW), "CK_PII_KEYS_OLD": wrap_key(ns, PII_KEY)}, 3 * PII_ROWS + 1)
    after_rotation = healthy(rotated)
    changed, _ = keystore.rewrap(both)
    wrapped, _ = keystore.run("SELECT wrapped_key FROM {table} WHERE wrapped_key IS NOT NULL")
    rewrapped = changed == PEOPLE - 1 and all(row[0].startswith(both.current_id + ".") for row in wrapped)
    text5, final = restart_and_write({"CK_PII_KEYS_OLD": ""}, 4 * PII_ROWS + 1)
    without_old_key = healthy(final)
    old_values = all(opens(address, keystore, both) == f"Calle {n}" and (customer == victim or opens(diagnosis, keystore, both) == f"asthma {n}")
                     for n, (customer, address, diagnosis) in creates.items())
    new_key_alone = any(opens(address, keystore, keys.Ring(PII_KEY_NEW, "")) == "(unreadable)" for _, address, _ in creates.values())
    keystore.close()

    everything = "\n".join((text, text2, text3, text4, text5))
    exposed = [word for word in ("@example.com", "Calle", "asthma", "flu") if word in everything]
    logs = kubectl(ns, "logs", "changekeep-orders-0", "--all-containers", check=False)
    config = kubectl(ns, "get", "configmap", "changekeep-orders", "-o", "yaml")
    secrets_exposed = any(secret in logs or secret in config for secret in (PII_KEY, PII_KEY_NEW, KEYSTORE_PASSWORD, PII_SALT))

    ok = (readable and updated and one_key_each and result == "destroyed" and forgotten and others and still_encrypted and masked and kept
          and masked_after_restart and kept_after_restart and no_new_key and not exposed and not secrets_exposed
          and after_rotation and rewrapped and without_old_key and old_values and new_key_alone)
    print(f"   after destroying the key: that person's old values unreadable: {forgotten}, other people still readable: {others}, "
          f"values with the source key still readable: {still_encrypted}")
    print(f"   new rows of that person masked: {masked} ({len(later)} rows), after a restart: {masked_after_restart} ({len(last)} rows), "
          f"other people encrypted and readable: {kept and kept_after_restart}, no new key for that person: {no_new_key}")
    print(f"   after rotating: new values carry the new key and people keep theirs: {after_rotation}, keys of the people wrapped again: {rewrapped} ({changed}), "
          f"connector works without the old key: {without_old_key}, old values still readable with both keys: {old_values}, "
          f"and not with the new key alone: {new_key_alone}")
    print(f"   raw personal data in the sink: {exposed or 'none'}, key, salt or store password in logs or ConfigMap: {secrets_exposed}")
    print(f"   {'PASS' if ok else 'FAIL'}", flush=True)
    return ok


def network_policy_check(ns, sink):
    """With the policy on, nothing may reach the connector and it may not reach arbitrary destinations."""
    target = "http://changekeep-orders-0.changekeep-orders:8080/q/health/live"
    inbound = kubectl(ns, "exec", sink.workload, "--", "curl", "-s", "-m", "6", "-o", "/dev/null", "-w", "%{http_code}", target, check=False)
    outbound = kubectl(ns, "exec", "changekeep-orders-0", "-c", "debezium", "--", "curl", "-s", "-m", "6", "-o", "/dev/null", "-w", "%{http_code}", "http://example.com", check=False)
    blocked = inbound.strip() in ("", "000") and outbound.strip() in ("", "000")
    print(f"   network policy: inbound from another pod blocked: {inbound.strip() in ('', '000')}, "
          f"outbound to a port not listed blocked: {outbound.strip() in ('', '000')}")
    return blocked


def monitoring_scenario(source, sink, ns):
    """The bundled Prometheus scrapes the connector through the network policy and Grafana shows it, read only and without a login."""
    kubectl(ns, "rollout", "status", "statefulset/changekeep-prometheus", "--timeout=300s")
    kubectl(ns, "rollout", "status", "deploy/changekeep-grafana", "--timeout=300s")
    write(source, ns, f"run-{int(time.time())}", 1, 50)

    def fetch(workload, url):
        return kubectl(ns, "exec", workload, "--", "wget", "-q", "-O", "-", "-T", "8", url, check=False)

    def value(out):
        try:
            return json.loads(out)["data"]["result"][0]["value"][1]
        except (ValueError, KeyError, IndexError):
            return None

    query = "/api/v1/query?query=" + f'debezium_metrics_Connected{{context="streaming",namespace="{ns}"}}'.replace('"', "%22")
    connected = None
    for _ in range(30):
        connected = value(fetch("statefulset/changekeep-prometheus", "http://localhost:9090" + query))
        if connected == "1":
            break
        time.sleep(5)
    rules = fetch("statefulset/changekeep-prometheus", "http://localhost:9090/api/v1/rules")
    grafana = "http://changekeep-grafana:3000"
    dashboards = fetch("statefulset/changekeep-prometheus", grafana + "/api/search?type=dash-db")
    through = value(fetch("statefulset/changekeep-prometheus", grafana + "/api/datasources/proxy/uid/changekeep" + query))
    admin = fetch("statefulset/changekeep-prometheus", grafana.replace("//", "//admin:admin@") + "/api/admin/settings")
    direct = fetch("deploy/changekeep-grafana", "http://changekeep-orders:9404/metrics")
    checks = {"Prometheus sees the connector streaming": connected == "1", "alert rules loaded": "ChangekeepNotStreaming" in rules,
              "dashboard in Grafana without a login": '"uid":"changekeep"' in dashboards, "Grafana reads Prometheus": through == "1",
              "the default administrator cannot sign in": admin.strip() == "", "only Prometheus reaches the metrics port": "debezium_metrics" not in direct}
    print("   " + ", ".join(f"{name}: {ok}" for name, ok in checks.items()), flush=True)
    print(f"   {'PASS' if all(checks.values()) else 'FAIL'}", flush=True)
    return all(checks.values())


SCENARIOS = {"restart": restart_scenario, "recovery": recovery_scenario, "tls": tls_scenario, "pii": pii_scenario, "bounded": bounded_scenario,
             "shred": shred_scenario, "monitoring": monitoring_scenario}


def run(source_name, sink_name, keep, scenario="restart", network_policy=False, kms=None):
    source, sink = SOURCES[source_name](), SINKS[sink_name]()
    ns = f"e2e-{source.name}-{sink.name}" + ("" if scenario == "restart" else f"-{scenario}")
    print(f"== {source.name} -> {sink.name} ({scenario}{', network policy' if network_policy else ''})", flush=True)
    overrides = {"networkPolicy": NETWORK_POLICY} if network_policy else {}
    if scenario == "tls":
        overrides["source"] = {"tls": True}
    if scenario == "bounded":
        if not hasattr(source, "bounded"):
            sys.exit(f"the bounded snapshot is not available for {source.name} yet")
        source.old_rows = OLD_ROWS
        overrides["source"] = {"boundedSnapshot": source.bounded}
        if hasattr(source, "touch_while_down"):
            overrides["source"]["pii"] = source.pii
    if scenario == "pii":
        overrides["source"] = {"pii": source.pii}
    if scenario == "monitoring":
        overrides["networkPolicy"] = NETWORK_POLICY
        overrides["monitoring"] = {"bundled": {"enabled": True, "prometheus": {"interval": "5s"}}}
    if scenario == "shred":
        overrides["source"] = source.shred_policy
        overrides["pii"] = {"keyStore": {"cacheSeconds": 5}}
        overrides["manifests"] = [("keystore.yaml", "deploy/keystore")]
        if kms == "vault":
            overrides["manifests"].append(("kms-vault.yaml", "deploy/openbao"))
            overrides["prepare"] = use_vault
            overrides["pii"]["kms"] = {"provider": "vault", "vault": {"address": "http://openbao:8200", "key": "changekeep", "role": "changekeep"}}
        if kms == "vault-tls":
            overrides["before"] = vault_certificates
            overrides["manifests"].append(("kms-vault-tls.yaml", "deploy/openbao"))
            overrides["prepare"] = use_vault
            overrides["pii"]["kms"] = {"provider": "vault", "vault": {"address": "https://openbao:8300", "key": "changekeep", "role": "changekeep",
                                                                      "ca": {"configMap": "vault-ca"}}}
        overrides["secret"] = {"CK_PII_KEY": PII_KEY, "CK_PII_SALT": PII_SALT, "CK_KEYSTORE_URL": "jdbc:postgresql://keystore:5432/keys",
                               "CK_KEYSTORE_USER": "postgres", "CK_KEYSTORE_PASSWORD": KEYSTORE_PASSWORD}
    deploy(source, sink, ns, overrides, wait=scenario != "tls")
    ok = SCENARIOS[scenario](source, sink, ns)
    if network_policy:
        ok = network_policy_check(ns, sink) and ok
        print(f"   {'PASS' if ok else 'FAIL'} with network policy", flush=True)
    if ok and not keep:
        sh("kubectl", "--context", PROFILE, "delete", "namespace", ns, "--wait=false")
    return ok


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", nargs="?", choices=["all", "down"])
    parser.add_argument("--source", choices=SOURCES, default="mongodb")
    parser.add_argument("--sink", choices=SINKS, default="pubsub")
    parser.add_argument("--scenario", choices=SCENARIOS, default="restart",
                        help="restart: delete the pod while writing. recovery: discard the source log while the connector is down. "
                             "tls: require TLS against a plaintext database and expect a refusal. "
                             "bounded: like recovery, and the rebuilding snapshot must skip rows that did not change. "
                             "pii: declare personal data fields and check that they never reach the sink in clear. "
                             "shred: encrypt fields, destroy the key of one person and check that their values cannot be read again. "
                             "monitoring: the bundled Prometheus and Grafana show the connector, with the network policy on")
    parser.add_argument("--network-policy", action="store_true", help="install with the NetworkPolicy on and check that it is enforced")
    parser.add_argument("--kms", choices=["vault", "vault-tls"], help="with --scenario shred: keep the keys wrapped by OpenBao (the Vault API), opened with the pod's service account. "
                        "vault-tls: over TLS, with a certificate authority made for the run (needs openssl)")
    parser.add_argument("--keep", action="store_true", help="keep the namespace after a passing run")
    parser.add_argument("--accept-eventhubs-eula", action="store_true", help="accept the Microsoft Event Hubs emulator license")
    parser.add_argument("--accept-mssql-eula", action="store_true", help="accept the Microsoft SQL Server license (Developer edition)")
    args = parser.parse_args()

    if args.command == "down":
        sh("minikube", "delete", "-p", PROFILE)
        return
    if args.sink == "eventhubs" and args.command != "all" and not args.accept_eventhubs_eula:
        sys.exit("The Event Hubs emulator needs its license accepted: rerun with --accept-eventhubs-eula")
    if args.source == "sqlserver" and args.command != "all" and not args.accept_mssql_eula:
        sys.exit("SQL Server needs its license accepted: rerun with --accept-mssql-eula")
    start_cluster()
    if args.command == "all":
        sources = [s for s in SOURCES if s != "sqlserver" or args.accept_mssql_eula]
        sinks = [s for s in SINKS if s != "eventhubs" or args.accept_eventhubs_eula]
        results = [run(source, sink, args.keep, args.scenario, args.network_policy, args.kms) for source in sources for sink in sinks]
    else:
        results = [run(args.source, args.sink, args.keep, args.scenario, args.network_policy, args.kms)]
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
