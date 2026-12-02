# Auditoría final de UMP

**BLOCKED — CRITICAL ISSUES FOUND.**

Auditoría del 1 al 2 de diciembre de 2026 en Ciudad de México. La rama de preparación `release/ump-1.0` parte de `588231e03784b4f46f58e1c77c4ddb8a052572ce`. Ese árbol incluye las fases 0.1–0.8 y la estabilización previa a 0.9. `main` sigue en `8a2e473`. Los nueve PR de fase siguen abiertos. El historial local de `refactor/ump-deep-cleanup` coincide con Fase 8 en `da83eb4`. La búsqueda remota y la revisión de commits carecen de evidencia de finalización de 9.5. [Integración y resultados](integration-report.md).

Los estados se refieren a funciones y al entorno indicado. **VERIFIED** requiere evidencia funcional reproducible. **IMPLEMENTED**, **PARTIALLY_IMPLEMENTED**, **EXPERIMENTAL**, **DISABLED**, **BLOCKED**, **DEPRECATED** y **NOT_IMPLEMENTED** registran el estado técnico y no confieren conformidad ni madurez estable.

| Versión | Componente y función | Estado | Perfil previsto | Implementación y pruebas | Seguridad y compatibilidad | Límites de lanzamiento |
| --- | --- | --- | --- | --- | --- | --- |
| 0.1 | Core, Registry, Runtime síncrono | VERIFIED | Core, Service | Python y HTTP, registro, ejecución y persistencia en Compose | Identidad y pin de versión, esquemas 2020-12 | Falta interoperabilidad independiente |
| 0.2 | Runtime DAG, JetStream, estado, artefactos | VERIFIED | Runtime, Artifact | DAG real, outbox/inbox, retries, recuperación de eventos y cinco rechazos de corrupción | Token por rol, ACL y hash antes de dependencias, compatibilidad HTTP 0.1 | Quorum perdido y recuperación física pendientes |
| 0.3 | Factory de plantillas confiables | VERIFIED | Factory | OCI, validación, aprobación humana, despliegue, reutilización, revocación y rollback | Digest y evidencia vinculados, identidades separadas | Cadena de firmas y escaneo de admisión de producción pendientes |
| 0.3 | Factory de código arbitrario generado | DISABLED | Factory | Plantilla confiable en la demostración A | Aislamiento requerido para C | Validación e infraestructura de sandbox pendientes |
| 0.4 | Cognitive, memoria con consentimiento y RAG | VERIFIED | AI | Flujo determinista con APIs reales y auditoría propia | Validación independiente, ámbito y límites | Proveedores externos y recuperación integral requieren sus pruebas |
| 0.4 | Proveedor IA externo y modelo local | EXPERIMENTAL | AI | Adaptadores y perfiles separados | Overlay opt-in, salida controlada | La demostración B requiere una ejecución actual con proveedor real |
| 0.5 | Adaptive, evaluación, promoción y rollback | VERIFIED | AI | Holdout, retención y rollback con autorización | Rechazo legítimo de la muestra de 2.77 %. Umbral de 10 % | Intermitencia del ensayo de rendimiento |
| 0.6 | Studio, editor, ejecución, aprobación y API | VERIFIED | Ecosistema | Chromium, axe, API operativa, demo separado | Sesión, origen, CSRF y proyecciones por propietario | Centro de conformidad pendiente, operación externa requiere identidad y TLS |
| 0.7 | Federación directa | VERIFIED | Federation | Dos y tres autoridades, mTLS, transferencia y revocación en Compose | Confianza no transitiva, grants por alcance | Un motor local y proveedor de referencia |
| 0.8 | Helm, escalado y recuperación | VERIFIED | Infraestructura opcional | K3s de un nodo, HPA, backup y rollback | Admisión por digest aprobado, RBAC y NetworkPolicy | Despliegue productivo BLOCKED por hallazgos OCI y failover de datos |
| 0.9 | Negociación universal, SDK y runner | NOT_IMPLEMENTED | Core, Service y otros previstos | Auditoría previa y clientes Python heredados | Contratos heredados tienen perfiles distintos | Especificación, negociación y prueba multilenguaje pendientes |
| 9.5 | Limpieza profunda | NOT_IMPLEMENTED | Mantenimiento | Rama sin cambios respecto de Fase 8 | Mantener referencias dinámicas y contratos | Requiere inventario y cambios verificables |
| Final | Puerta de liberación | VERIFIED | Herramienta del repositorio | Ocho pruebas en contenedor y evaluación del expediente real | Cierre seguro, contenedor sin red y criterios en código | Evaluación actual BLOCKED. Revisión humana obligatoria |

Las rutas operativas siguen contenidas en imágenes OCI. Compose sirve para desarrollo y K3s para la referencia de laboratorio. El protocolo define identidades, contratos, autorización e integridad que otras tecnologías pueden implementar. La autoridad de despliegue y las claves permanecen separadas del núcleo y del modelo. [Arquitectura](../architecture/overview.md) · [Conformidad](conformance-report.md) · [Seguridad](security-audit.md) · [Rendimiento](performance-report.md) · [Recuperación](disaster-recovery-report.md) · [Decisión automatizada](release-readiness.md).

## Autonomía y demostración

A0 y A1 están verificados en los perfiles de referencia. A2 admite el candidato de receta fija, con código arbitrario deshabilitado. A3 está verificado para la receta confiable y autorización humana. A4 y A5 permanecen experimentales como niveles de autonomía. La referencia prueba experimentos y aprobación independiente. El promotor automático y la administración autónoma quedan pendientes.

El flujo determinista A ya muestra solicitud, planificación, capacidad faltante, suspensión y alta aprobada de plantilla, reanudación, resultado y consultas desde Studio. La prueba de reutilización se ejecuta con las suites Factory y Adaptive. B, con proveedor real, y C, con generación real y sandbox reforzado, requieren evidencia independiente para esta revisión. La demostración de lanzamiento con cuatro lenguajes queda pendiente. [Factory](../factory.md) · [Cognitive](../cognitive.md) · [Adaptive](../adaptive.md) · [Studio](../studio.md).

## Instalación y operación

| Perfil solicitado | Ruta disponible | Garantías documentadas |
| --- | --- | --- |
| Minimal | `docker compose up --build -d --wait` desde el checkout | Runtime y Registry HTTP, PostgreSQL y demo de ejecución |
| Developer | `compose.yaml` con `compose.distributed.yaml` | DAG, workers, JetStream y Artifact Store |
| AI | Overlays de Cognitive, local y externo según configuración | Control, presupuestos y aprobación independiente |
| Studio | Overlay de Studio y perfiles explícitos según vista | Gateway autorizado, modo demo y operativo |
| Production | Helm para el laboratorio aislado | Reemplazo de pods y restauración, aplicación productiva bloqueada |
| Federation | Compose de instancias enlazadas vía mTLS | Exportación explícita y soberanía local |

`docker compose stop` pausa contenedores y conserva volúmenes. `docker compose down -v` elimina los volúmenes de ese proyecto. La configuración y los comandos completos están en las guías versionadas. [Instalación](../../README.md) · [Guía de operador](../production/operations.md) · [SDK del worker](../worker-sdk.md).
