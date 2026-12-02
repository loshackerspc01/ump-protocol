# Limpieza y endurecimiento de UMP

**BLOCKED — CRITICAL ISSUES FOUND.** La instalación Compose principal está **RUNNING**. El laboratorio Kubernetes y la verificación de publicación tienen sus propias condiciones de aprobación.

## Línea base y cambios

Línea base `6d1ef7433548696571cd49af3bc45943021aa6c1`, Docker Desktop 29.10.1 en Linux ARM64, 10 CPU y 15,6 GiB disponibles para el motor. Se revisaron las seis cabeceras conocidas, incluida la cabecera desacoplada de seguridad. Todas son ancestros de la rama de lanzamiento. El PR #10 está apilado sobre #9. `main` está en `8a2e473`, sin protección activa según GitHub en la revisión. El registro de stashes se conserva. [Integración](integration-report.md).

La inspección estática de los archivos Python en contenedor y la búsqueda de usos externos justificaron retirar cinco imports sin referencias. Se preservaron los lockfiles, esquemas y entrypoints. El CLI comprueba la propiedad con una sola instantánea etiquetada de Docker. Esto evita consultar IDs efímeros que pueden desaparecer entre comandos. Añade `version`, `test`, inventario en modo de sólo lectura y selección de perfiles Studio, AI y Full. La imagen mínima de Helm declara UID/GID 65532, y su runner registra inmediatamente el arranque fallido del nodo. La regresión Studio en CI construye sin caché de compilación.

| Métrica | Línea base | Evidencia del cambio |
| --- | ---: | --- |
| Archivos y bytes versionados | 354 y 2,803,356 B | Se conserva el cálculo en la comparación cuantitativa de esta revisión. |
| Líneas fuente | 15,997 | Incluye Python, TypeScript, JavaScript, CSS, SQL y shell. |
| Dependencias fijadas | Python 25 y 30 por lockfile, npm 99 entradas | Igual. Se analizaron requisitos directos y transitivos. |
| Contenedores, volúmenes y redes de la instalación principal | 30, 47 y 17 | La limpieza de imágenes prueba dejó intacta la instalación activa. |
| Imágenes de pruebas retiradas | Dos referencias verificadas | Espacio libre APFS igual inmediatamente después. Las capas pueden estar compartidas. |
| Mediana de `./ump status` | 1,99 s | 1,03 s en tres pares de muestras sobre el mismo proyecto. |
| CPU, memoria y tiempos | Muestras del despliegue anterior y de esta revisión | Los tiempos de instalación nueva se reportan separados de arranques previos con caché. |
| Vulnerabilidades críticas y altas aplicables | Alcance de PostgreSQL y K3s abierto | El recuento de aplicabilidad total sigue pendiente. |
| Pruebas | Ambos CI de la base aprobaron 10/10 | Cada ejecución posterior figura con su commit y entorno. |

Los procedimientos de mantenimiento y recuperación conservan datos y credenciales. [Inventario y dry run](resource-cleanup-inventory.md) · [Mantenimiento](../operations/maintenance.md) · [Recuperación de laboratorio](disaster-recovery-report.md).

## Decisión de producción

Debian mantiene libxml2 afectado en el paquete de PostgreSQL fijado. Pion DTLS sigue en el inventario del binario K3s. El mirror embebido está deshabilitado en el laboratorio. La resolución de aplicabilidad o corrección y su aprobación requieren evidencia para los perfiles de producción. El runner multilenguaje, la implementación independiente, la negociación universal y las pruebas de conformidad que aún faltan impiden cerrar 0.9. También quedan por sellar la procedencia, las firmas, los SBOM por arquitectura y el manifiesto exacto de artefactos. El lanzamiento permanece bloqueado. [Seguridad](security-audit.md) · [Conformidad](conformance-report.md) · [Puerta de lanzamiento](release-readiness.md).
