# Encontrar datos personales

`changekeep_scan.py` lee el esquema y una muestra pequeña de cada tabla, clasifica cada campo y escribe una propuesta de política para que una persona la revise. Corre una vez, al configurar, y de nuevo cuando cambia el esquema. Solo lee: nunca cambia la fuente ni el chart.

**La IA detecta, las reglas deterministas protegen.** Un modelo puede ayudar a encontrar datos personales al configurar. Los datos en tránsito los protegen las reglas fijas de [Datos personales](pii.md), nunca un modelo que decide evento por evento.

| | Estado |
|---|---|
| Solo reglas (`--ai off`) | Probado en PostgreSQL, MySQL y MongoDB |
| Modelo local (`--ai local`) | Probado en PostgreSQL y MongoDB con Ollama |
| Claude (`--ai claude`) | Escrito, aún sin ejecutar |
| SQL Server | Escrito, aún sin ejecutar |

## Ejecutarlo

```bash
pip install -r scan/requirements.txt

export CK_HOST=db.internal CK_PORT=5432 CK_USER=changekeep_scan CK_PASSWORD=... CK_DATABASE=crm
./scan/changekeep_scan.py --type postgres --name crm --tables public.customers,public.tickets
```

Las variables son las mismas que el conector lee de su Secret. MongoDB usa `CK_CONNECTION_STRING`. Sin `--tables` se escanean todas las tablas que el usuario puede ver.

Usa un usuario de solo lectura y, si tienes, una réplica. El usuario necesita `SELECT` sobre las tablas y acceso a `information_schema`.

Escribe dos archivos:

- `pii-report.md`: cada campo que puede tener datos personales, a qué se parece, qué tan seguro está el escaneo y por qué. Nunca contiene un valor de la base.
- `pii-proposal.yaml`: el bloque `pii` para pegar bajo la fuente en tus values.

```yaml
sources:
  - name: crm
    type: postgres
    pii:
      public.customers:
        c7: tokenize
        contacto: mask
        obs: drop
```

## Tres formas de detectar

=== "Solo reglas"

    ```bash
    ./scan/changekeep_scan.py --type postgres --name crm
    ```

    Nada sale de la máquina y no se usa ningún modelo. Encuentra lo que tiene formato (correos, números de tarjeta, RUT chileno, CPF brasileño, direcciones IP, teléfonos), texto libre largo y columnas cuyo nombre sugiere datos personales, en inglés, español y portugués.

    Se le escapa lo que no tiene formato y tiene un nombre que no ayuda: una dirección en una columna llamada `col_x`.

=== "Modelo local"

    ```bash
    ./scan/changekeep_scan.py --type postgres --name crm --ai local --model qwen2.5
    ```

    Las columnas que las reglas no resolvieron van a un modelo servido por [Ollama](https://ollama.com) en `--local-url` (por defecto `http://127.0.0.1:11434`). Los valores de muestra se envían a esa dirección y a ningún otro lugar.

=== "Claude"

    ```bash
    ant auth login   # o define ANTHROPIC_API_KEY
    ./scan/changekeep_scan.py --type postgres --name crm --ai claude
    ```

    Por defecto Claude recibe la tabla, el nombre de la columna, su tipo y la **forma** de los valores, no los valores: `Ana Diaz` se envía como `Aaa Aaaa`, `+56 9 1234 5678` como `+99 9 9999 9999`. Los nombres de columna se envían tal cual.

    `--send-samples` envía valores reales de la muestra. Eso envía datos personales a la API: úsalo solo si tus acuerdos lo permiten.

    Anthropic cobra la API por token. El costo de un escaneo aún no se ha medido.

## Qué puede y qué no puede hacer el modelo

- Solo ve las columnas que las reglas dejaron sin resolver. Una columna que las reglas marcaron con confianza alta nunca se envía.
- Puede agregar hallazgos. No puede quitar uno: si las reglas marcaron una columna y el modelo dice que no es dato personal, la columna sigue en el informe.
- No elige la acción. La acción sale de una tabla fija, abajo.
- Sus respuestas se validan: una columna por la que no se preguntó, o una categoría fuera de la lista, se ignora.
- Si su motivo repite un valor de la muestra, el motivo no se escribe en el informe.

## La acción propuesta

| Se parece a | Propuesta |
|---|---|
| Correo, número de identidad | `tokenize` |
| Teléfono, nombre, dirección IP | `mask` |
| Dirección, fecha de nacimiento, número de tarjeta, credencial, datos de salud, texto libre | `drop` |

Excepciones:

- Una columna que no es de texto: `drop`, porque `mask` y `tokenize` solo funcionan sobre texto.
- Una columna de la llave primaria: sin propuesta. El informe dice "decide by hand".
- Confianza baja: aparece en el informe, queda fuera de la propuesta.

## Límites

- **Es una propuesta, no una garantía.** Un escaneo puede no ver datos personales. Revisa también los campos que no aparecen.
- **La muestra es pequeña.** 200 filas por tabla por defecto (`--sample`). En bases relacionales son las primeras filas que devuelve la base, no una muestra al azar. Una columna vacía en la muestra se juzga solo por su nombre.
- **El nombre de la columna por sí solo da confianza media** y entra en la propuesta. `nombre_completo` se propone para enmascarar aunque no haya valores que lo confirmen.
- **El texto libre se detecta por su largo**, no por su contenido, salvo que se use un modelo.
- **Los campos de MongoDB dentro de arreglos de documentos** se informan con la ruta del arreglo (`contacts.value`). Enmascarar y tokenizar un campo así está cubierto por las pruebas de la transformación; eliminarlo no se ha probado de punta a punta.
- Los patrones de número de identidad cubren Chile y Brasil. Los de otros países solo se encuentran por el nombre de la columna o con un modelo.
- El informe se escribe en inglés.

## Probado

Ejecutado en este proyecto con una tabla de 300 clientes ficticios cuyos nombres de columna dicen poco:

| Columna | Contiene | Solo reglas | Con un modelo local |
|---|---|---|---|
| `c7` | Correos | Encontrado | Encontrado |
| `ref` | RUT chileno | Encontrado | Encontrado |
| `contacto` | Teléfonos | Encontrado | Encontrado |
| `last_ip` | Direcciones IP | Encontrado | Encontrado |
| `nombre_completo` | Nombres | Encontrado, por el nombre | Encontrado |
| `fecha_nacimiento` | Fechas de nacimiento | Encontrado, por el nombre | Encontrado |
| `obs` | Notas médicas | Encontrado como texto largo | Encontrado como datos de salud |
| `col_x` | Direcciones postales | **No encontrado** | Encontrado |
| `product_name`, `status`, `amount`, `sku` | No son personales | Sin marcar | Sin marcar |

Ningún valor de la muestra apareció en ningún informe ni propuesta, y las propuestas se renderizan con `helm template`. Una tabla y dos modelos locales no son una medida de exactitud.

```bash
python -m unittest discover scan
```
