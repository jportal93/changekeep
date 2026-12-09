#!/usr/bin/env python3
"""Load test on the local minikube cluster of the end-to-end tests.

Measures what one connector moves and what it costs, with the resources the chart asks for by default:

  catch-up   the connector is stopped, rows are written, the connector starts again: how fast it empties the backlog
  steady     rows are written at a fixed rate: how long a change takes from the commit in the database to the sink

    ./test/load/run.py --source postgres
    ./test/load/run.py --source mongodb --profile encrypt --rows 100000
    ./test/load/run.py --source postgres --profile all --out results.json

The sink is Kafka (Redpanda, one node). Everything runs locally. The numbers describe this machine, not a cloud.
"""
import argparse
import importlib.util
import json
import os
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("e2e", os.path.join(HERE, "..", "e2e", "run.py"))
e2e = importlib.util.module_from_spec(spec)
spec.loader.exec_module(e2e)

PEOPLE = 1000
POD = "changekeep-orders-0"
RESOURCES = {"requests": {"cpu": "100m", "memory": "512Mi"}, "limits": {"memory": "1Gi"}}
JAVA_OPTS = "-Xms256m -Xmx768m"


def postgres_load(source, ns, run, first, count, chunk, pause_ms):
    last = first + count - 1
    sleep = f"perform pg_sleep({pause_ms / 1000}); " if pause_ms else ""
    sql = (f"do $$ begin for b in 0..{(count - 1) // chunk} loop "
           "insert into orders (test, n, customer, email, phone, notes, address, diagnosis) "
           f"select '{run}', i, i % {PEOPLE} + 1, 'user' || i || '@example.com', '+56 9 5550 ' || i, repeat('n', 120), 'Calle ' || i, 'asthma ' || i "
           f"from generate_series({first} + b * {chunk}, least({first} + (b + 1) * {chunk} - 1, {last})) i; commit; {sleep}end loop; end $$")
    return ["kubectl", "--context", e2e.PROFILE, "-n", ns, "exec", source.workload, "--", *source.psql(sql)]


def mongodb_load(source, ns, run, first, count, chunk, pause_ms):
    last = first + count - 1
    script = (f"d = db.getSiblingDB('shop').orders; for (b = 0; b <= {(count - 1) // chunk}; b++) {{ rows = []; "
              f"for (i = {first} + b * {chunk}; i <= Math.min({first} + (b + 1) * {chunk} - 1, {last}); i++) {{ "
              f"rows.push({{test: '{run}', n: i, customer: i % {PEOPLE} + 1, at: new Date(), email: 'user' + i + '@example.com', notes: 'n'.repeat(120), "
              "address: 'Calle ' + i, contact: {phone: '+56 9 5550 ' + i, city: 'Santiago'}, health: {diagnosis: 'asthma ' + i, since: 2020}}) }; "
              f"d.insertMany(rows); {f'sleep({pause_ms}); ' if pause_ms else ''}}}")
    return ["kubectl", "--context", e2e.PROFILE, "-n", ns, "exec", source.workload, "--", *source.mongosh(script)]


LOADERS = {"postgres": postgres_load, "mongodb": mongodb_load}


def committed_at(source, payload):
    """When the change was committed in the database, in milliseconds."""
    if source.name == "mongodb":
        at = json.loads(payload["after"]).get("at", {}).get("$date")
        return at if isinstance(at, (int, float)) else None
    return payload["source"]["ts_ms"]


def delivered(sink, ns, topic):
    """How many messages the topic holds. Zero while it does not exist."""
    for _ in range(10):
        out = e2e.execute(ns, sink.workload, "rpk", "topic", "describe", topic, "-p", check=False)
        lines = [line.split() for line in out.splitlines() if line.strip()]
        if lines and "HIGH-WATERMARK" in lines[0]:
            column = lines[0].index("HIGH-WATERMARK")
            return sum(int(line[column]) for line in lines[1:])
        if "UNKNOWN_TOPIC_OR_PARTITION" in out:
            return 0
        time.sleep(1)
    sys.exit(f"the sink did not describe {topic}")


def usage(ns):
    """CPU seconds used so far and memory of the connector container, from its control group."""
    result = subprocess.run(["kubectl", "--context", e2e.PROFILE, "-n", ns, "exec", POD, "-c", "debezium", "--", "sh", "-c",
                             "cat /sys/fs/cgroup/cpu.stat; echo current $(cat /sys/fs/cgroup/memory.current); echo peak $(cat /sys/fs/cgroup/memory.peak 2>/dev/null)"],
                            capture_output=True, text=True)
    fields = dict(line.split(None, 1) for line in result.stdout.splitlines() if len(line.split(None, 1)) == 2)
    try:
        return {"cpu": int(fields["usage_usec"]) / 1e6, "memory": int(fields["current"]), "peak": int(fields.get("peak") or 0)}
    except (KeyError, ValueError):
        return None


def wait_for(sink, ns, topic, target, timeout, samples=None):
    deadline = time.time() + timeout
    while time.time() < deadline:
        count = delivered(sink, ns, topic)
        if samples is not None:
            samples.append((time.time(), count))
        if count >= target:
            return count
        time.sleep(2)
    sys.exit(f"only {delivered(sink, ns, topic)} of {target} changes reached the sink in {timeout} s")


def overrides(source, profile):
    values = {"resources": RESOURCES, "javaOpts": JAVA_OPTS}
    if profile == "protect":
        values["source"] = {"pii": source.pii}
    if profile == "encrypt":
        values["source"] = source.shred_policy
        values["manifests"] = [("keystore.yaml", "deploy/keystore")]
        values["secret"] = {"CK_PII_KEY": e2e.PII_KEY, "CK_PII_SALT": e2e.PII_SALT, "CK_KEYSTORE_URL": "jdbc:postgresql://keystore:5432/keys",
                            "CK_KEYSTORE_USER": "postgres", "CK_KEYSTORE_PASSWORD": e2e.KEYSTORE_PASSWORD}
    return values


def percentile(values, q):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * q))]


def measure(source_name, profile, rows, rate, seconds, keep):
    source, sink = e2e.SOURCES[source_name](), e2e.SINKS["kafka"]()
    load = LOADERS[source_name]
    ns = f"load-{source.name}-{profile}"
    print(f"== {source.name}, {profile}", flush=True)
    e2e.deploy(source, sink, ns, overrides(source, profile))
    if profile == "encrypt":
        e2e.execute(ns, "deploy/keystore", "psql", "-U", "postgres", "-d", "keys", "-v", "ON_ERROR_STOP=1", "-c",
                    open(os.path.join(HERE, "..", "..", "keys", "schema.sql")).read())
    run = f"load-{int(time.time())}"
    base = delivered(sink, ns, source.topic)
    e2e.sh(*load(source, ns, run, 1, 100, 100, 0))
    base = wait_for(sink, ns, source.topic, base + 100, 180)

    e2e.kubectl(ns, "scale", "statefulset/changekeep-orders", "--replicas=0")
    e2e.kubectl(ns, "wait", "--for=delete", f"pod/{POD}", "--timeout=180s")
    started = time.time()
    e2e.sh(*load(source, ns, run, 101, rows, 5000, 0))
    written = time.time() - started
    print(f"   {rows} rows written in {written:.0f} s while the connector was stopped", flush=True)
    e2e.kubectl(ns, "scale", "statefulset/changekeep-orders", "--replicas=1")
    scaled = time.time()
    samples = [(scaled, base)]
    first_usage = None
    while samples[-1][1] < base + rows:
        if time.time() - scaled > 1800:
            sys.exit(f"only {samples[-1][1] - base} of {rows} changes reached the sink in 30 minutes")
        time.sleep(1)
        samples.append((time.time(), delivered(sink, ns, source.topic)))
        if first_usage is None and samples[-1][1] > base:
            first_usage = (samples[-1], usage(ns))
    last_usage = usage(ns)
    time.sleep(6)
    extra = delivered(sink, ns, source.topic) - base - rows
    (t0, c0), u0 = first_usage
    t1, c1 = samples[-1]
    result = {"source": source.name, "profile": profile, "rows": rows, "duplicates": extra,
              "catch_up": {"first_change_after_s": round(t0 - scaled, 1), "changes_per_s": round((c1 - c0) / (t1 - t0)) if t1 > t0 else None,
                           "measured_over_s": round(t1 - t0, 1), "measured_changes": c1 - c0}}
    if u0 and last_usage and t1 > t0:
        cpu = last_usage["cpu"] - u0["cpu"]
        result["catch_up"].update(cpu_cores=round(cpu / (t1 - t0), 2), cpu_s_per_million=round(cpu / (c1 - c0) * 1e6) if c1 > c0 else None,
                                  memory_mib=round(last_usage["memory"] / 2**20), memory_peak_mib=round(last_usage["peak"] / 2**20) or None)
    print(f"   catch-up: {json.dumps(result['catch_up'])}", flush=True)

    start = delivered(sink, ns, source.topic)
    count = rate * seconds
    before = usage(ns)
    started = time.time()
    e2e.sh(*load(source, ns, run, 101 + rows, count, max(1, rate // 10), 100))
    took = time.time() - started
    after = usage(ns)
    wait_for(sink, ns, source.topic, start + count, 300)
    out = e2e.execute(ns, sink.workload, "rpk", "topic", "consume", source.topic, "-o", f"{start}:{start + count}", "-f", "%d %v\n")
    delays, sizes = [], []
    for line in out.splitlines():
        stamp, _, value = line.partition(" ")
        if not value.startswith("{"):
            continue
        envelope = json.loads(value)
        at = committed_at(source, envelope.get("payload", envelope))
        if at:
            delays.append(int(stamp) - at)
        sizes.append(len(value.encode()))
    result["steady"] = {"written_per_s": round(count / took), "changes": len(sizes), "bytes_per_change": round(statistics.mean(sizes)) if sizes else None}
    if delays:
        result["steady"].update(delay_ms_p50=percentile(delays, 0.5), delay_ms_p95=percentile(delays, 0.95), delay_ms_p99=percentile(delays, 0.99), delay_ms_max=max(delays))
    if before and after:
        result["steady"]["cpu_cores"] = round((after["cpu"] - before["cpu"]) / took, 2)
    print(f"   steady: {json.dumps(result['steady'])}", flush=True)
    result["ok"] = extra == 0 and len(sizes) == count
    if not result["ok"]:
        print(f"   FAIL: {extra} changes more than written after catching up, {len(sizes)} of {count} read back in the steady phase", flush=True)
    if not keep:
        e2e.sh("kubectl", "--context", e2e.PROFILE, "delete", "namespace", ns, "--wait=false")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", choices=sorted(LOADERS), default="postgres")
    parser.add_argument("--profile", choices=["plain", "protect", "encrypt", "all"], default="plain",
                        help="plain: no personal data policy. protect: mask, tokenize and drop. encrypt: encrypt and shred, with a key store")
    parser.add_argument("--rows", type=int, default=300000, help="rows written while the connector is stopped")
    parser.add_argument("--rate", type=int, default=500, help="rows per second in the steady phase")
    parser.add_argument("--seconds", type=int, default=60, help="length of the steady phase")
    parser.add_argument("--out", help="write the results to this file as JSON")
    parser.add_argument("--keep", action="store_true", help="keep the namespaces")
    args = parser.parse_args()
    e2e.start_cluster()
    profiles = ["plain", "protect", "encrypt"] if args.profile == "all" else [args.profile]
    results = [measure(args.source, profile, args.rows, args.rate, args.seconds, args.keep) for profile in profiles]
    if args.out:
        with open(args.out, "w") as f:
            json.dump(results, f, indent=2)
    sys.exit(0 if all(r["ok"] for r in results) else 1)


if __name__ == "__main__":
    main()
