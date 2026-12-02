# Preparación normativa y conformidad

Auditoría del 1 de diciembre de 2026 sobre `588231e`. La implementación de referencia se verifica con las especificaciones existentes y esquemas Draft 2020-12. La capa normativa 1.0 y su catálogo de requisitos permanecen pendientes. Los perfiles siguientes identifican trazas de revisión y reúnen evidencia de referencia, con los IDs de esta tabla reservados para la revisión de la propuesta.

| Perfil previsto | Requisito de revisión | Evidencia por contrato y binding | Resultado |
| --- | --- | --- | --- |
| UMP-Core | CORE-01 Identidad, catálogo local, errores y negociación | 0.1 y 0.2 fijan versión y esquemas. Hello 0.7 se limita a pares autorizados | Base verificada. Negociación universal y formatos interoperables pendientes |
| UMP-Service | SERVICE-01 Registrar una identidad inmutable y ejecutar con pin | HTTP de registro y ejecución, manifiestos y contratos por capacidad | Referencia verificada. Implementación independiente pendiente |
| UMP-Runtime | RUNTIME-01 Validar DAG, aplicar estados duraderos y conservar reintentos idempotentes | DAG distribuido, eventos, idempotencia, leases y recuperación con JetStream | Referencia verificada. Validación independiente pendiente |
| UMP-Artifact | ARTIFACT-01 Comprobar ámbito, tamaño, contrato y SHA-256 antes de liberar dependencias | Artifact Store, grants por intento y cinco corrupciones rechazadas | Referencia verificada. Vectores multilenguaje pendientes |
| UMP-Factory | FACTORY-01 Vincular autorización humana a imagen y política | OCI y attestations locales, pruebas de rollout, registro y revocación | Perfil de plantillas confiables verificado. Firmas de producción y sandbox pendientes |
| UMP-Federation | FEDERATION-01 Autenticar el par y limitar exportación, recuperación y eventos | HTTPS/mTLS, pin de hoja, scopes y reconciliación directa | Referencia verificada. Segundo cliente y catálogo independiente pendientes |
| UMP-AI | AI-01 Validar planes y resultados bajo presupuestos y alcance | Cognitive determinista, trazas y evaluación del resultado | Referencia verificada. Pruebas específicas de proveedores reales pendientes |

Los requisitos que pasen a una futura especificación normativa deben usar términos conforme a [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) y [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174). Las implementaciones pueden escoger perfiles y tecnologías. PostgreSQL, Python, NATS, React y Kubernetes pertenecen a la referencia. Congelar sólo contratos implementados y evaluados. Cambios incompatibles exigen nueva versión, negociación explícita y estrategia de migración.

| SDK | Estado comprobado |
| --- | --- |
| Python | Paquete `ump-protocol` versión `0.1.0.dev0`, clientes y adaptadores de referencia para HTTP, workflows, Cognitive, Adaptive y Federación. El worker usa la referencia JetStream. Hay ejemplos y pruebas de los perfiles heredados |
| TypeScript | Cliente Studio del gateway y contratos de UI. Workers, binding de SDK y conformidad 1.0 pendientes |
| Go, Rust, Java, C# | SDK y pruebas independientes pendientes |

Las pruebas de referencia son internas. El runner portable de conformidad, checksums de reportes, evaluación de terceros y el workflow de cuatro lenguajes quedan pendientes. [Catálogo de esquemas](../../spec/schemas/) · [Binding HTTP](../../spec/transport/HTTP-0.1.md) · [Binding JetStream](../../spec/transport/JetStream-0.2.md) · [Perfil Federación](../../spec/UMP-0.7.md) · [Auditoría 0.9](../conformance/prerequisite-audit.md).

La limpieza preserva los esquemas, rutas de validación y clientes de referencia. Los ensayos de comunicación ejecutan los perfiles existentes. La interoperabilidad independiente y los vectores portables de 0.9 siguen pendientes para el lanzamiento. [Decisión de producción](final-cleanup-report.md).
