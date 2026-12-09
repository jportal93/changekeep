# Instalar en un cluster

Esta página instala Changekeep con una fuente MongoDB y Google Cloud Pub/Sub como destino. Las demás combinaciones siguen los mismos cinco pasos: lo que cambia está en [Fuentes](sources/mongodb.md) y [Destinos](destinations.md).

## Antes de empezar

- Un cluster de Kubernetes y Helm 3.
- Una StorageClass por defecto, o una que indiques en `storage.storageClass`. Cada fuente necesita un volumen persistente pequeño (1 Gi por defecto).
- Acceso por red privada desde el cluster a la base de datos: misma VPC, VPN, peering, Private Service Connect o PrivateLink. Changekeep no abre ningún camino de red.
- La base de datos preparada para la captura de cambios. La página de cada fuente lista los requisitos exactos.

## 1. Crear el usuario de base de datos

Crea un usuario dedicado que solo pueda leer los cambios y las tablas capturadas. Los permisos por base de datos están en la página de cada fuente.

## 2. Crear el Secret

Un Secret por fuente, en el namespace donde instalas el chart.

| Tipo de fuente | Llaves |
|---|---|
| `mongodb` | `CK_CONNECTION_STRING` |
| `postgres`, `sqlserver` | `CK_HOST`, `CK_PORT`, `CK_USER`, `CK_PASSWORD`, `CK_DATABASE` |
| `mysql` | `CK_HOST`, `CK_PORT`, `CK_USER`, `CK_PASSWORD` |
| Cualquier fuente que tokenice datos personales | además `CK_PII_SALT` |

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: orders-mongodb-cdc
type: Opaque
stringData:
  CK_CONNECTION_STRING: mongodb+srv://changekeep_reader:change-me@cluster.example.com/?authSource=admin&tls=true
```

En producción, crea el Secret con External Secrets Operator o un driver CSI desde tu gestor de secretos, no a mano.

## 3. Crear los tópicos

Changekeep no crea tópicos. Crea uno por tabla o colección capturada, más uno para los heartbeats:

| Tópico | Ejemplo |
|---|---|
| `<topicPrefix>.<base>.<colección>` (MongoDB, MySQL) | `orders.shop.orders` |
| `<topicPrefix>.<esquema>.<tabla>` (PostgreSQL) | `orders.public.orders` |
| `<topicPrefix>.<base>.<esquema>.<tabla>` (SQL Server) | `orders.shop.dbo.orders` |
| Heartbeats (`heartbeat.topic`) | `changekeep-heartbeat` |

!!! warning "Un tópico faltante detiene el conector"
    Si una tabla capturada no tiene tópico, el destino rechaza el mensaje y el conector falla. El log muestra `NOT_FOUND`.

Azure Event Hubs es la excepción: todos los cambios van a un solo hub.

## 4. Dar permiso de publicación al conector

En Google Cloud, vincula una cuenta de servicio de Google con `roles/pubsub.publisher` sobre esos tópicos a la cuenta de servicio de Kubernetes del chart, usando Workload Identity. No interviene ningún archivo de llave. El equivalente para cada nube está en [Destinos](destinations.md).

## 5. Instalar

```yaml title="values.yaml"
sink:
  type: pubsub
  pubsub:
    projectId: my-gcp-project

serviceAccount:
  annotations:
    iam.gke.io/gcp-service-account: changekeep@my-gcp-project.iam.gserviceaccount.com

sources:
  - name: orders
    type: mongodb
    topicPrefix: orders
    credentialsSecret: orders-mongodb-cdc
    include:
      collections: [shop.orders, shop.customers]
```

```bash
helm install changekeep oci://ghcr.io/jportal93/charts/changekeep --version 0.1.0 -n cdc --create-namespace -f values.yaml
```

El chart va firmado. Para comprobarlo antes de instalar, con [cosign](https://docs.sigstore.dev/cosign/system_config/installation/):

```bash
cosign verify ghcr.io/jportal93/charts/changekeep:0.1.0 \
  --certificate-identity-regexp '^https://github.com/jportal93/changekeep/' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

Cada versión es también un archivo en los [releases](https://github.com/jportal93/changekeep/releases) del repositorio.

## Comprobar que funciona

```bash
kubectl -n cdc get pods
kubectl -n cdc logs changekeep-orders-0 -c debezium | grep -i snapshot
```

- El pod `changekeep-<nombre de la fuente>-0` queda listo.
- En el primer arranque el log muestra un snapshot que comienza y `Snapshot ended with SnapshotResult [status=COMPLETED`. Cada fila existente se publica una vez.
- Después, cada cambio en la base aparece en su tópico en segundos, y el tópico de heartbeats recibe un mensaje cada 10 segundos.

Si el pod no queda listo, ve a [Solución de problemas](troubleshooting.md).

## De la cola al warehouse

Changekeep llega hasta la cola. De Pub/Sub a BigQuery, usa una [suscripción de BigQuery](https://cloud.google.com/pubsub/docs/bigquery) por tópico. El camino para las otras nubes está en [Destinos](destinations.md).

La entrega es al menos una vez: deduplica en el warehouse por llave primaria y posición del log.

## Siguientes pasos recomendados

- Activa las alertas y los dashboards: [Observabilidad](observability.md).
- Declara una política para los datos personales: [Datos personales](pii.md).
- Recorre la lista de endurecimiento: [Seguridad](security.md).
