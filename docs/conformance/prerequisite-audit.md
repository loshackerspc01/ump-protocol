# Auditoría previa a UMP 0.9

Fecha de revisión, 1 de diciembre de 2026 en Ciudad de México. `feature/protocol-conformance` parte de `da83eb4`, la cabecera verificada de `feature/production-infrastructure`. El árbol contiene los commits de las ocho fases. `main` está en `8a2e473` y GitHub devuelve `protected=false`. Los ocho PR están abiertos y los PR #7 y #8 siguen en borrador. [Base de Fase 8](https://github.com/loshackerspc01/ump-protocol/pull/8) · [Auditoría integrada anterior](../architecture/stabilization-audit.md).

## Integración y regresiones heredadas

| Fase | Rama | PR y base | Evidencia de referencia | Pendiente que afecta la conformidad |
| --- | --- | --- | --- | --- |
| 1 · Foundation | `feature/container-native-foundation` | [#1](https://github.com/loshackerspc01/ump-protocol/pull/1), `main` | Registro autorizado, HTTP 0.1, ejecución y persistencia | Perfil de autenticación portable para despliegues externos |
| 2 · Distributed | `feature/distributed-communication` | [#2](https://github.com/loshackerspc01/ump-protocol/pull/2), #1 | JetStream, DAG, outbox/inbox, reintentos, cancelación y rechazo de artefactos corruptos | Consumidores independientes y vectores de entrega duplicada |
| 3 · Factory | `feature/dynamic-service-factory` | [#3](https://github.com/loshackerspc01/ump-protocol/pull/3), #2 | Ciclo OCI de plantillas confiables y aprobación independiente | Plantillas multilenguaje y ejecución aislada de candidatos |
| 4 · Cognitive | `feature/ai-cognitive-integration` | [#4](https://github.com/loshackerspc01/ump-protocol/pull/4), #3 | Solicitud y evaluación deterministas con Runtime y Artifact Store reales | Perfiles de conformidad de proveedores externos |
| 5 · Adaptive | `feature/adaptive-runtime` | [#5](https://github.com/loshackerspc01/ump-protocol/pull/5), #4 | Holdout, aprobación, rechazo y rollback | Sensibilidad de la muestra sintética al tiempo del runner |
| 6 · Studio | `feature/ump-studio` | [#6](https://github.com/loshackerspc01/ump-protocol/pull/6), #5 | APIs de operación, aislamiento por propietario y Chromium | Conformance Center con evidencia verificable |
| 7 · Federation | `feature/distributed-federation` | [#7](https://github.com/loshackerspc01/ump-protocol/pull/7), #6 | Dos y tres autoridades Compose con confianza directa, mTLS y revocación | Hosts independientes, un segundo cliente y negociación interoperable |
| 8 · Infrastructure | `feature/production-infrastructure` | [#8](https://github.com/loshackerspc01/ump-protocol/pull/8), `integration/stabilization-audit` | Helm, recuperación de pods y backup en el laboratorio K3s | Cierre de avisos nativos, procedencia, failover físico y de datos |

La cabecera base aprobó los nueve jobs del PR. La corrida de push del mismo commit falló inicialmente en la aserción de promoción de Adaptive. La repetición del job fallido aprobó el 1 de diciembre y GitHub registró éxito para el segundo intento de ese mismo run. Se conservó el umbral de 10 %, la ruta de rechazo y el diagnóstico del primer intento. [CI del PR](https://github.com/loshackerspc01/ump-protocol/actions/runs/46781225318) · [CI de push, intento 2](https://github.com/loshackerspc01/ump-protocol/actions/runs/46781218900/attempts/2) · [Diagnóstico del intento 1](https://github.com/loshackerspc01/ump-protocol/actions/runs/46781218900/artifacts/15557147140).

Para integrar, preservar los commits de revisión de #1 a #6 y la rama de estabilización. Comprobar la ascendencia antes de cambiar la base del siguiente PR. Revisar #7 y #8 con sus checks y evidencia. Exigir revisión obligatoria, protección contra pushes directos y borrado, y checks actualizados en `main`.

## Compatibilidad contractual antes de 0.9

| Área | Implementación comprobada por lectura y pruebas existentes | Consecuencia para la especificación |
| --- | --- | --- |
| Registro y descubrimiento | HTTP 0.1 y HTTP de control distribuido tienen endpoints y manifiestos distintos. La autoridad exige credenciales de registro por separado | Publicar una matriz de bindings. Un SDK nuevo necesita adaptadores explícitos por perfil |
| Identidad y versiones | Los mensajes 0.1 y 0.2 fijan versiones de protocolo y esquema en las cabeceras lógicas. El pin de versión de servicio es independiente. El hello 0.7 está restringido a pares federados autorizados | La negociación universal todavía falta. Necesita conservar la autenticación obligatoria y declarar límites y opciones |
| JSON y esquemas | Draft 2020-12, catálogo local, verificación de formatos en la referencia y rechazo de claves duplicadas y números JSON no finitos | Definir precisión interoperable, límites numéricos, profundidad y representación de datos binarios. Resolver formatos localmente |
| Comunicación distribuida | Los workers consumen comandos con bindings, credenciales y mensajes de resultado propios. Runtime conserva el pin y la autoridad de estados | Separar las garantías de HTTP y JetStream. La admisión y el ack del broker son eventos distintos |
| Integridad de artefactos | Artifact Store valida permiso, ámbito, tamaño, esquema y SHA-256. El scheduler valida antes de iniciar dependencias. La fase 2 ya prueba corrupción y recuperación en un stack real | Los vectores deben comparar bytes y hashes exactos. La semántica de JSON equivalente y una eventual firma canónica son decisiones distintas |
| Autorización y cancelación | Credenciales por servicio, otorgamientos de artefactos por intento, propietario del workflow y autorizaciones de Factory y federación independientes | Describir quién puede revocar o aprobar. La cancelación es cooperativa y el intento local tardío pierde autoridad sobre el resultado |
| SDK y evidencia | Hay clientes Python y un cliente Studio sobre su gateway. Faltan workers Go, Rust y TypeScript y un runner portable de conformidad | Reportar perfiles y casos aplicables individualmente. El SDK de navegador usa el gateway y su sesión autorizada |

Fuentes directas del árbol. [HTTP 0.1](../../spec/transport/HTTP-0.1.md) · [JetStream 0.2](../../spec/transport/JetStream-0.2.md) · [Artefactos 0.2](../../spec/artifacts/0.2.md) · [Federación 0.7](../../spec/UMP-0.7.md) · [Infraestructura 0.8](../../spec/UMP-0.8.md) · [Controles de seguridad](../../SECURITY.md).

## Seguridad de las imágenes

Se repitió el escaneo ARM64 con Trivy 0.77.0 y una base actualizada el 1 de diciembre de 2026 a las 13:01 de Ciudad de México. El escáner leyó archivos de imagen en un contenedor sin red y sin acceso al socket Docker. Las cifras son coincidencias por paquete y aviso. El resto de arquitecturas requiere verificación adicional. [Metodología de Trivy](https://trivy.dev/docs/latest/configuration/db/).

| Candidato ARM64 | Altas | Críticas | Decisión |
| --- | ---: | ---: | --- |
| Nginx 1.30.8 Alpine | 8 | 0 | Candidato para Studio y el perímetro de federación. Mantiene usuario 101, sistema de archivos de solo lectura, mTLS, CSP y volúmenes temporales acotados |
| Python 3.11.18 slim Trixie | 56 | 0 | Candidato para las bases de referencia con los mismos lockfiles y Python 3.11 |
| Registry OCI 3.1.2 | 10 | 0 | Candidato para Factory. Incluye correcciones de verificación de digests y dependencias de seguridad |
| Helm 3.22.1, imagen upstream | 20 | 1 | La capa Alpine incluye Brotli afectado. Se evaluó una imagen de herramienta con solo el binario oficial estático y su bundle CA, ambos desde el mismo digest |
| Helm 3.22.1, imagen mínima | 2 | 0 | El binario respondió con la versión esperada como usuario no root. Las operaciones se verifican con el runner de infraestructura |
| PostgreSQL 17.12 Trixie | 98 | 2 | Mantiene `CVE-2026-6653` en libxml2 y `CVE-2025-68121` en el ejecutable `gosu`. No se adopta como cierre |
| K3s 1.36.6-k3s1 | 18 | 1 | Resolvió la coincidencia previa de gRPC en el binario evaluado. Mantiene `CVE-2026-135388` en Pion DTLS 3.1.2. No se adopta como cierre |

Debian mantiene libxml2 afectado en Bookworm y Trixie. El cambio de distribución de PostgreSQL también requiere comprobar volúmenes previos, inicialización y colaciones. El laboratorio mantiene su pin de K3s hasta verificar un reemplazo estable con Pion DTLS 3.1.13 o posterior, o evidencia suficiente para resolver la aplicabilidad. Estas coincidencias de escáner requieren una evaluación de alcance. No se verificó un incidente de seguridad. [Advisory de Debian](https://security-tracker.debian.org/tracker/CVE-2026-6653) · [Advisory de Go](https://pkg.go.dev/vuln/GO-2026-4337) · [Advisory del mantenedor de Pion](https://github.com/pion/dtls/security/advisories/GHSA-7c2r-jhm9-43vf) · [Correcciones de Nginx](https://nginx.org/en/security_advisories.html) · [Notas de Registry](https://github.com/distribution/distribution/releases/tag/v3.1.2).

## Decisión de avance

El requisito previo de resolver errores críticos permanece abierto. La entrega de esta rama cubre la auditoría y las correcciones de estabilización evaluadas en contenedores. El diseño y la implementación normativa de 0.9, la negociación universal, los SDK nuevos, los vectores, el workflow multilenguaje, Factory multilenguaje, Studio Conformance Center y los benchmarks de conformidad siguen pendientes. Las mediciones de Fase 8 pertenecen al laboratorio anterior. [Verificación de Fase 8](../production/verification.md).

Para reanudar el desarrollo de 0.9 se requiere una imagen o una evaluación de aplicabilidad verificadas para PostgreSQL y K3s. Un cambio de PostgreSQL debe preservar la recuperación de datos y la compatibilidad del perfil anterior. Con el prerrequisito resuelto, la primera revisión normativa debe fijar el catálogo de esquemas, los límites de JSON y la negociación autenticada antes de publicar tipos generados o afirmar interoperabilidad.

UMP 1.0 sigue pendiente de contratos estabilizados, validadores independientes, perfiles evaluados, un workflow real de cuatro lenguajes, una matriz reproducible y una política de gobernanza y publicación.
