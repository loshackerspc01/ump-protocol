# Fase 8 · Verificación de infraestructura UMP

El candidato vive en `feature/production-infrastructure`. El [PR #8 en borrador](https://github.com/loshackerspc01/ump-protocol/pull/8) usa como base `integration/stabilization-audit` en `6fa6bcd`. El commit `a644f6d` incorpora la cabecera federada `9944648` y conserva el parche de Vite, las pruebas de corrupción y los diagnósticos redactados. `main` sigue en `8a2e473`.

## Prerrequisitos e integración

La [auditoría de estabilización](../architecture/stabilization-audit.md) conserva los commits, casos fallidos y avisos por dependencia. Los ocho jobs de regresión del [árbol combinado](https://github.com/loshackerspc01/ump-protocol/actions/runs/46776226408) aprobaron. Los ocho jobs previos también aprobaron en el [primer candidato de Fase 8](https://github.com/loshackerspc01/ump-protocol/actions/runs/46778626364). El nuevo job Kubernetes de esa corrida falló al consultar los nodos antes de que K3s registrara el suyo. El guion ahora espera explícitamente que existan el nodo y CoreDNS y después comprueba disponibilidad.

| Fase | PR · base | Verificación heredada | Alcance pendiente |
| --- | --- | --- | --- |
| 1 · Container-Native | [#1](https://github.com/loshackerspc01/ump-protocol/pull/1) · `main` | Compose, contratos HTTP y persistencia tras reemplazos | Identidad y operación de producción |
| 2 · Distributed | [#2](https://github.com/loshackerspc01/ump-protocol/pull/2) · #1 | DAG duradero, outbox/inbox, corrupción rechazada y repetición de reinicios | Fault domains físicos y efectos externos idempotentes |
| 3 · Factory | [#3](https://github.com/loshackerspc01/ump-protocol/pull/3) · #2 | Ciclo OCI real de plantillas confiables, revisión, activación y revocación | Aprovisionamiento Kubernetes, aislamiento de código arbitrario, firma y escaneo en Policy Engine |
| 4 · Cognitive | [#4](https://github.com/loshackerspc01/ump-protocol/pull/4) · #3 | APIs reales en Compose y ejecución sintética autorizada en Kubernetes | Proveedores externos y casos avanzados en Kubernetes |
| 5 · Adaptive | [#5](https://github.com/loshackerspc01/ump-protocol/pull/5) · #4 | Validación, promoción y rollback en Compose | Políticas adaptativas de infraestructura y curvas de carga representativas |
| 6 · Studio | [#6](https://github.com/loshackerspc01/ump-protocol/pull/6) · #5 | Chromium, APIs reales, aislamiento operativo y demo aparte | Consola de producción completa y RBAC de tenant |
| 7 · Federation | [#7](https://github.com/loshackerspc01/ump-protocol/pull/7) · #6 | Dos y tres autoridades Compose con mTLS, delegación y revocación | Hosts independientes y federación Kubernetes |
| 8 · Infraestructura | [#8](https://github.com/loshackerspc01/ump-protocol/pull/8) · auditoría estabilizada | Perfil de referencia documentado abajo | Gates de producción, despliegue multi-host y operación continua |

Los siete PR anteriores estaban abiertos al revisar la pila. #7 y #8 son borradores. Integrar manualmente #1 a #6 en orden, incorporar los commits de estabilización y luego revisar #7 y #8. Reapuntar cada base tras comprobar que la anterior es ancestro del resultado. Preservar los checks de seguridad y los commits ya verificados. `main` carecía de protección en la consulta del 1 de diciembre de 2026. Exigir revisión actualizada, checks de la cabecera, resolución de conversaciones y bloqueo de pushes directos, force pushes y borrado.

## Implementación y decisión por incremento

| Incremento | Entrega y evidencia | Pendiente |
| --- | --- | --- |
| 8A · Integración | Baseline estabilizado, ambas topologías de federación y CI combinado | Integración manual y cierre de hallazgos OCI |
| 8B · Kubernetes | Chart 0.8.0, Deployments, Services, StatefulSets, PVC, Jobs, PDB, quotas, scopes de identidad, probes y runner K3s | Multi-nodo virtual e infraestructura física |
| 8C · Disponibilidad | Dos Runtime, Registry, orquestadores y dispatchers. Un resultado lógico después de cuatro submits simultáneos. Stream JetStream de tres réplicas y reemplazo del líder con recuperación de un workflow en curso | Quorum perdido, HA de PostgreSQL y S3, control plane HA y partición de red |
| 8D · Escalado | Analyzer de una a dos réplicas, continuidad del DAG, límites del chart y HPA de CPU probado con Metrics Server y un máximo de dos réplicas | Event-driven scaling, KEDA, backpressure adaptativo y pruebas de carga sostenida |
| 8E · Seguridad | Admisión rechazó digest extranjero y escalamiento de privilegios. RBAC negó listar Secrets y crear Deployments. NetworkPolicy bloqueó PostgreSQL desde el cliente de pruebas | Cosign, SBOM/provenance en admisión, rotación automática, KMS, mTLS interno y multitenancy |
| 8F · CI y actualizaciones | Helm upgrade y rollback con verificación del resultado. Diagnósticos de CI redactados y manifiestos sin secretos | GitOps funcional, canary, blue-green y promoción firmada |
| 8G · Observabilidad | Readiness, kube API e inventario de Deployments. Muestra puntual de recursos en el runner | Métricas y alertas de producción, trazas, SLOs y FinOps por tenant |
| 8H · Recuperación | PostgreSQL y Garage releyeron el workflow y su artefacto después del reemplazo individual. Helm conservó los PVC al desinstalar | PITR, snapshots coordinados con actividad, copia del broker activo, restauración regional y políticas de retención |
| 8I · Studio | Chromium observó 14 Deployments y 18 réplicas en el namespace, incluidos dos Runtime. La ruta devuelve 401 sin sesión y 403 con rol Developer. La vista móvil de 390 px superó axe | Salud de StatefulSets, multi-cluster, eventos del plano de infraestructura y métricas de coste |
| 8J · Pruebas | Benchmarks de workflows reales sobre datos sintéticos, cifrado y validación de resultados en contenedores | Saturación, recursos por workload, fallos físicos, RPO/RTO y latencia representativa de producción |

El [chart](../../infrastructure/helm/ump/Chart.yaml) y el [runner](../../tests/infrastructure/run.sh) son reproducibles. La API [de infraestructura](../../services/infrastructure/app.py) deriva el inventario de Kubernetes, con TLS y un token de sólo lectura en el namespace. El [operador](kubernetes.md) puede correlacionar las réplicas con kubectl. La [suite de Chromium](../../studio/tests/infrastructure.spec.ts) usa la sesión real de Studio. La vista conserva la disposición de System Overview de Figma mediante el sidebar de 224 px, paleta, tarjetas métricas e inspector existentes. Añade una lista de Deployments y un inspector de digest. Figma aporta los componentes y la identidad visual del panel. La nueva vista de infraestructura tiene su propio flujo.

## Gates de producción

El laboratorio se ejecuta sobre un motor Docker y un nodo virtual K3s. PostgreSQL y Garage conservan un único miembro. La evidencia de reemplazo no cubre el fallo del servidor, un cluster completo o una región. El aprovisionamiento Kubernetes de servicios creados por Factory, Adaptive Runtime sobre infraestructura, federación entre clusters, malla de servicios, infraestructura de proveedor, SLOs y coste de producción quedan pendientes.

El allowlist verifica que el digest esté aprobado en el laboratorio. La disponibilidad de firma, procedencia, SBOM y verificación externa requiere un pipeline y política de admisión independientes. El [informe de seguridad anterior](../architecture/stabilization-audit.md#escaneo-de-las-imágenes-del-candidato) mantiene las coincidencias de severidad alta/crítica de imágenes nativas y los casos donde falta confirmar aplicabilidad. No hay promoción de imágenes ni despliegue productivo.

La [especificación 0.8](../../spec/UMP-0.8.md) distingue comportamiento de protocolo y decisiones de implementación. La Fase 9 puede usar esos casos de conformidad una vez aprobados los gates de la referencia.

## Resultados reproducidos

La [corrida con el arranque corregido](https://github.com/loshackerspc01/ump-protocol/actions/runs/46779435993) aprobó los nueve jobs con el commit `ac127f5`. El artefacto `ump-infrastructure-proof` conserva el render, el inventario, las capturas de Chromium y el benchmark de CI. La corrida posterior de restauración local completó el mismo flujo de seguridad, reemplazo y Helm, además del backup y la prueba en destino.

| Ensayo con tres clientes concurrentes | Workflows | Tareas | Tiempo total | p50 | Máximo | Workflows/min |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Local ARM64, un Analyzer | 9 | 36 | 8.719 s | 2.587 s | 3.608 s | 61.9 |
| Local ARM64, dos Analyzer | 9 | 36 | 9.082 s | 2.769 s | 3.785 s | 59.5 |
| GitHub Actions, un Analyzer, `ac127f5` | 9 | 36 | 11.851 s | 3.630 s | 5.430 s | 45.6 |

Para repetir la referencia de Compose, ejecutar `sh tests/infrastructure/compose-benchmark.sh`. El runner Kubernetes conserva el broker y los volúmenes al comparar una y dos réplicas de Runtime, Registry, orquestador y dispatcher. También emite mediciones durante el experimento HPA y el reemplazo coordinado de Runtime, líder de NATS y worker. Los JSON de CI incluyen tareas por segundo, p95, tasa de éxito y tiempos de escalado y recuperación. La ventana de fallo permite reintentos legítimos y siempre comprueba el resultado.

Muestras sintéticas pequeñas, con espera a finalización y verificación real del SHA-256. La segunda réplica no mejoró esta muestra. Cada corrida usa orquestadores replicados y un solo nodo. Una muestra de Docker para el contenedor K3s que incluye el plano de control y los workloads arrojó 64.43 % de CPU, 1.892 GiB de memoria, 38.1 MB recibidos, 297 kB enviados y 1.63 GB escritos. Son observaciones puntuales o contadores acumulados del runtime, según el campo. Los PVC solicitaron 7 GiB. Se aprovisionaron cero recursos de pago. El coste local y una capacidad representativa de producción quedan sin medir.

El backup en frío cifró el dump PostgreSQL y los artefactos en CMS AES-256-GCM. La restauración utilizó un namespace, credenciales, PVCs y broker nuevos. Verificó 85 objetos, el resultado íntegro de un workflow preexistente y la ejecución de un workflow nuevo. El ensayo tardó 40 s desde el comienzo de la preparación del destino hasta completar esas verificaciones. Esto mide el ejercicio por namespace. El broker previo se dejó drenado antes de tomar la copia, y su historial de entregas no se restauró. El ensayo no cuantifica un RPO de producción ni cubre una pérdida física.

### Escaneo actualizado de imágenes de laboratorio

Trivy 0.77.0 escaneó las tres imágenes ARM64 en contenedores sin red, con la base actualizada el 1 de diciembre de 2026. Los números son coincidencias de paquetes por aviso. La aplicabilidad al camino de ejecución requiere revisión independiente.

| Imagen | Altas | Críticas | Identificadores críticos observados |
| --- | ---: | ---: | --- |
| UMP, etapa `tools` | 102 | 2 | CVE-2023-45853 y CVE-2025-7458 |
| K3s 1.35.10-k3s1 | 21 | 2 | CVE-2026-135388 y CVE-2026-33186 |
| Helm 3.20.2 | 98 | 2 | CVE-2026-111497 y CVE-2026-33186 |

Estos escaneos amplían la revisión anterior al orquestador y cliente Helm. Falta verificar la aplicabilidad, los reemplazos y el escaneo por arquitectura. Helm se utiliza como cliente de administración en un contenedor efímero. K3s permanece dentro del laboratorio local. [Documentación de la base de Trivy](https://trivy.dev/docs/latest/configuration/db/).

## Recomendación

Mantener el PR en borrador hasta validar y revisar el árbol final. Adoptar el perfil sólo como laboratorio reproducible. Antes de producción, cerrar la revisión de imágenes, firmar y verificar la cadena de suministro, validar los backups con una carga y una política de retención representativas, y demostrar el failover de las dependencias de datos y de los hosts. Mantener Compose y los ocho jobs de regresión anteriores como puerta de integración.
