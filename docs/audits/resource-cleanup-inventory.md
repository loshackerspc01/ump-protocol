# Inventario y plan de limpieza

Línea base del 2 de diciembre de 2026, `6d1ef7433548696571cd49af3bc45943021aa6c1`. El punto de recuperación local es `safety/ump-pre-hardening-6d1ef74`. El inventario detallado se tomó con consultas Docker de sólo lectura y se guardó fuera de Git.

| Recurso | Clasificación | Decisión y motivo |
| --- | --- | --- |
| Especificaciones, esquemas, migraciones, bindings, SDK Python y servicios base | KEEP | Son contratos, entrypoints o rutas de recuperación. Se verificaron referencias estáticas y dinámicas antes de considerar cambios. |
| Compose local, CLI, guías y ejemplos | DEVELOPMENT | Mantienen la instalación y la operación reproducibles. |
| Fixtures, overlays, imágenes de validación y suites | TEST | Conservan pruebas de regresión y seguridad. Los runners usan proyectos propios. |
| Studio, Cognitive, Factory, Adaptive, Federation, OTLP y laboratorio K3s | OPTIONAL | Cada perfil mantiene su frontera y sus dependencias. |
| ADRs, capturas y evidencias anteriores | ARCHIVE | Se conservan los registros. Los contextos de compilación excluyen los reportes locales. |
| Imágenes de Playwright de dos pruebas finalizadas | REMOVE | Tags locales con proyecto aleatorio en los registros de construcción. Ningún contenedor activo o detenido referenciaba sus IDs. |
| Caché BuildKit global, volúmenes sin contenedores y recursos sin atribución suficiente | UNKNOWN | Se mantienen. La ausencia de un contenedor asociado no demuestra que se puedan regenerar los datos. |

## Dry run aplicado

Las dos imágenes candidatas pertenecen a las suites Studio documentadas de la línea de auditoría. Se contrastaron los registros de construcción con las etiquetas y los IDs locales, las referencias del repositorio y el inventario de contenedores que usan los IDs. Se volvió a comprobar cada referencia inmediatamente antes de la retirada sin forzarla.

| Imagen de prueba | ID OCI local | Recuperación |
| --- | --- | --- |
| `ump-studio-tmp5o2fuhj7h9-studio-tests:latest` | `sha256:27c5572709921ac94c65fa2c0586f37e35bcebe3f59fd9c756722a4852544164` | Reconstruir desde el checkout de la suite y el Dockerfile de Playwright fijado. |
| `ump-studio-tmpjwf5hf0sfn-studio-tests:latest` | `sha256:0b950172f84224e156641b414cbc6b7b52ac00e2e3b6deec9c97a8a007c25ffb` | Misma ruta reproducible. Se conservó la otra imagen cacheada para comprobaciones locales. |

Docker confirmó la retirada de ambas imágenes. El espacio libre del volumen APFS se mantuvo en 8,028,044 KiB inmediatamente antes y después. El tamaño virtual de una imagen incluye capas compartidas y no se suma como espacio recuperado.

## Red y datos

`ump-local` tiene 30 contenedores de Compose, 26 de ellos saludables y cuatro inicializadores con salida 0, 47 volúmenes y 17 redes. El proyecto detenido `ump-production` tiene roles y volúmenes propios. Se conservó con sus datos y su linaje. Las redes vacías o históricas tienen referencias potenciales en esos perfiles. El pool automático agotado se evita con planes IPAM explícitos que conservan el aislamiento. La caché global se inventarió y quedó fuera de la limpieza.

Los volúmenes de PostgreSQL, NATS, Garage, OCI, credenciales y modelos permanecen bajo retención. Cualquier retiro persistente requiere inventario de datos, copia, restauración verificada y aprobación explícita. Los recursos de la instalación desechable se gestionan por su nombre único y etiquetas de propiedad. [Mantenimiento](../operations/maintenance.md).
