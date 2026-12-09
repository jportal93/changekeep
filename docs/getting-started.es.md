# Pruébalo en local

No hace falta cuenta de nube ni cluster de Kubernetes. La demo levanta MongoDB, el emulador de Pub/Sub y Debezium Server con la configuración de Changekeep sobre Docker Compose.

Necesitas Docker con Compose, y `git`.

## Levantar la demo

```bash
git clone https://github.com/jportal93/changekeep.git
cd changekeep/demo
docker compose up -d
./watch.sh
```

`watch.sh` imprime cada evento de cambio que llega a la suscripción de Pub/Sub.

## Cambiar datos

En otra terminal:

```bash
docker compose exec mongo mongosh --quiet --eval 'db.getSiblingDB("shop").orders.insertOne({_id: 1, item: "coffee", qty: 2})'
docker compose exec mongo mongosh --quiet --eval 'db.getSiblingDB("shop").orders.updateOne({_id: 1}, {$set: {qty: 3}})'
```

Cada comando produce un evento en la primera terminal, en uno o dos segundos.

## Romperlo

Reinicia el conector y borra el documento mientras está caído:

```bash
docker compose restart changekeep
docker compose exec mongo mongosh --quiet --eval 'db.getSiblingDB("shop").orders.deleteOne({_id: 1})'
```

El borrado llega igual. El conector guardó su posición en un volumen antes de detenerse y retomó desde ahí.

## Limpiar

```bash
docker compose down -v
```

## Lo que la demo no es

Es una fuente y un destino en una sola máquina. Muestra el comportamiento; no reemplaza las [pruebas de extremo a extremo](testing.md), que corren el chart real sobre Kubernetes.

Siguiente: [instalar en un cluster](install.md).
