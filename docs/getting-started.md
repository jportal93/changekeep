# Try it locally

No cloud account and no Kubernetes cluster needed. The demo runs MongoDB, the Pub/Sub emulator and Debezium Server with Changekeep's configuration on Docker Compose.

You need Docker with Compose, and `git`.

## Start the demo

```bash
git clone https://github.com/jportal93/changekeep.git
cd changekeep/demo
docker compose up -d
./watch.sh
```

`watch.sh` prints every change event that reaches the Pub/Sub subscription.

## Change some data

In another terminal:

```bash
docker compose exec mongo mongosh --quiet --eval 'db.getSiblingDB("shop").orders.insertOne({_id: 1, item: "coffee", qty: 2})'
docker compose exec mongo mongosh --quiet --eval 'db.getSiblingDB("shop").orders.updateOne({_id: 1}, {$set: {qty: 3}})'
```

Each command produces one event in the first terminal, within a second or two.

## Break it

Restart the connector and delete the document while it is down:

```bash
docker compose restart changekeep
docker compose exec mongo mongosh --quiet --eval 'db.getSiblingDB("shop").orders.deleteOne({_id: 1})'
```

The delete still arrives. The connector saved its position on a volume before stopping, and resumed from it.

## Clean up

```bash
docker compose down -v
```

## What the demo is not

It is one source and one destination on one machine. It shows the behaviour; it does not replace the [end-to-end tests](testing.md), which run the real chart on Kubernetes.

Next: [install on a cluster](install.md).
