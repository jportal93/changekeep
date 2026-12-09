#!/usr/bin/env bash
# Prints the change events that reach the demo Pub/Sub subscription.
set -euo pipefail
cd "$(dirname "$0")"
api=http://localhost:8085/v1/projects/demo/subscriptions/demo
while true; do
  out=$(docker compose exec -T pubsub curl -s -X POST -H 'Content-Type: application/json' -d '{"maxMessages":50,"returnImmediately":true}' "$api:pull")
  acks=$(printf '%s' "$out" | python3 -c '
import sys, json, base64
ops = {"r": "snapshot", "c": "insert", "u": "update", "d": "delete"}
ids = []
for m in json.load(sys.stdin).get("receivedMessages", []):
    ids.append(m["ackId"])
    v = json.loads(base64.b64decode(m["message"]["data"]))
    p = v.get("payload", v)
    op = ops.get(p.get("op"), p.get("op"))
    doc = p.get("after") or p.get("before") or ""
    print("%-8s %s" % (op, doc), file=sys.stderr)
print(json.dumps({"ackIds": ids}))')
  if [ "$acks" != '{"ackIds": []}' ]; then
    docker compose exec -T pubsub curl -s -X POST -H 'Content-Type: application/json' -d "$acks" "$api:acknowledge" >/dev/null
  fi
  sleep 2
done
