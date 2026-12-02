# Rendimiento y resiliencia de referencia

Medido el 1 de diciembre de 2026 en `588231e`, con K3s 1.35.10 en un solo nodo, Docker Engine 29.10.1 ARM64, 10 CPU lógicas y 15.6 GiB de memoria del motor. Cada muestra usa nueve workflows de cuatro tareas y hasta tres clientes. Todas verificaron tamaño, SHA-256 y contenido. p95 usa rango más cercano. Con nueve muestras el p99 queda sin estimar.

| Escenario | Workflows | Tareas/s | Workflows/min | p50 s | p95 s |
| --- | ---: | ---: | ---: | ---: | ---: |
| Plano de aplicación con una réplica | 9/9 | 4.39 | 65.9 | 2.562 | 3.230 |
| Compose de referencia con una réplica | 9/9 | 3.74 | 56.1 | 2.667 | 4.677 |
| Runtime, Registry, orquestador y dispatcher replicados | 9/9 | 4.23 | 63.5 | 2.420 | 3.366 |
| Dos Analyzer por escalado manual | 9/9 | 4.25 | 63.7 | 2.550 | 3.374 |
| Carga durante HPA | 9/9 | 4.25 | 63.8 | 2.544 | 3.368 |
| Ventana de fallo de Runtime, líder JetStream y worker | 9/9 | 4.18 | 62.8 | 2.555 | 3.638 |

El HPA alcanzó dos réplicas listas en 19 s. El workflow interrumpido recuperó su segundo intento en 23 s. Una muestra del contenedor K3s registró 44.40 % de CPU y 2.046 GiB de memoria. Los contadores del contenedor indicaron 59.4 MB recibidos, 437 kB enviados y 1.91 GB escritos. Las PVC de origen solicitaron 7 GiB.

La muestra de Compose se ejecutó el 2 de diciembre sobre el mismo commit. Cada runner genera JSON para las comparaciones. Quedan por medir ráfagas, saturación sostenida, p99 estable, GPU y coste real de inferencia, arranques, builds, consumo por workload y rendimiento con hosts independientes. [Runner reproducible](../../tests/infrastructure/run.sh) · [Benchmark Compose](../../tests/infrastructure/compose-benchmark.sh) · [Mediciones anteriores](../production/verification.md#resultados-reproducidos).

## Administración local

Sobre el mismo proyecto de 30 contenedores, tres pares de muestras de `./ump status` en el Mac midieron 2,20, 1,99 y 1,88 s antes. La consulta por instantánea de etiquetas registró 1,09, 0,90 y 1,03 s después. La comparación mide el CLI de diagnóstico. [Administración](../operations/maintenance.md) · [Inventario](resource-cleanup-inventory.md).
