# Hoja de ruta

Changekeep está en la versión 0.1. Se ha probado en un cluster local, todavía no en producción.

## Lo siguiente

- Primera ejecución de las pruebas de SQL Server, incluido su snapshot de recuperación acotado.
- Validación en las nubes reales: autenticación sin llaves en GKE y EKS, bases administradas, AlloyDB.
- Pruebas de carga en una nube, con MySQL y SQL Server, y de los snapshots. Ya hay una primera [prueba de carga](performance.md) en un laptop.

## Datos personales

- Para el escaneo que encuentra datos personales: una ejecución contra la API de Claude y SQL Server, una medida de su exactitud y patrones de número de identidad de más países.
- Para el cifrado por campo: ejecuciones contra AWS KMS, Azure Key Vault y Google Cloud KMS. El cifrado, el borrado criptográfico, la rotación de llaves y las llaves envueltas por Vault ya funcionan.

## Operación

- Línea de comandos `changekeep`: genera los valores, revisa los requisitos de cada fuente y crea tópicos y suscripciones.
- Una plantilla de ExternalSecret.
- Releases firmados y un repositorio de Helm publicado.
- Un operador de Kubernetes.

## Fuera de los planes

- Un servicio administrado.
- Destinos escritos directamente por Changekeep. Llega hasta la cola, y el servicio administrado de cada nube lleva los datos al warehouse.
