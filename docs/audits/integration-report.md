# Integración y regresiones

Base auditada `588231e03784b4f46f58e1c77c4ddb8a052572ce`. Los PR #1–#6 están apilados desde `main`, #7 depende de #6, #8 usa `integration/stabilization-audit` y #9 depende de #8. Los nueve siguen abiertos. La rama de lanzamiento usa como padre la cabecera de #9. El árbol de #9 contiene las ocho revisiones de fase y los commits de estabilización. `main` conserva `8a2e473`. [Matriz de ramas y compatibilidad](../conformance/prerequisite-audit.md).

En GitHub Actions, tanto push como pull request del commit base aprobaron los nueve jobs. Se conservan los resultados previos de Adaptive y las correcciones de las pruebas. Cada evidencia se atribuye a su SHA. [Push](https://github.com/loshackerspc01/ump-protocol/actions/runs/46787765456) · [PR](https://github.com/loshackerspc01/ump-protocol/actions/runs/46787777544).

Para integrar con autorización del propietario, revisar #1 a #7 en orden y comprobar que cada siguiente base conserva los cambios de revisión. Incorporar los commits de estabilización antes de revisar #8. A continuación revisar #9 y actualizar el borrador de lanzamiento sobre ese árbol. El historial actual ya preserva las bases y se consolidó por ascendencia sin conflictos. Si se reescribe una base, regenerar la comparación y repetir la suite exacta antes de promoción. GitHub reportó `protected=false` para `main` el 2 de diciembre. Proponer revisión obligatoria, checks al día, bloqueo de pushes directos, borrado y force push. [Auditoría de las bases](../conformance/prerequisite-audit.md).

## Corrida del 1 de diciembre de 2026

Docker Engine 29.10.1 en Linux AArch64 dentro de Docker Desktop. Motor con 10 CPU lógicas y 15.6 GiB de memoria. Proyectos desechables y subredes de prueba reservadas. Chromium, Python, servicios, benchmark y compilación corrieron dentro de contenedores.

| Suite en el árbol base | Código inicial | Evidencia observable |
| --- | ---: | --- |
| Foundation | 0 | Ejecución persistente y reemplazo de Runtime, Registry y PostgreSQL |
| Distributed | 0 | Comando pendiente preservado, cinco reinicios de worker y cinco corrupciones rechazadas |
| Factory | 0 | OCI, validación, decisión humana vinculada al digest, revocación y rollback |
| Cognitive | 0 | Solicitud determinista, plan aprobado, flujos reales y artefactos verificados |
| Adaptive | 1 | Holdout rechazado por latencia. Medianas de 4.437 y 4.314 s. Mejora 2.77 % ante el mínimo de 10 %. Las demás condiciones fueron verdaderas |
| Studio | 0 | Playwright sobre APIs reales, aislamiento y flujos de operación |
| Federación de dos y tres autoridades | 0 en cada una | Catálogo, mTLS, ejecución remota, recuperación, revocación y Chromium |
| Infraestructura | 0 | Helm, HPA, rollback, persistencia y restauración cifrada |

El rechazo de Adaptive ejercita la regla de seguridad. La expectativa de promoción de la prueba falló. En la repetición del mismo SHA, la mediana base fue de 3.138 s y la candidata de 1.946 s. La mejora del 37.99 % superó el mismo umbral de 10 % y la suite salió con código 0. También se rechazó el candidato degradado por latencia y calidad. La variabilidad del holdout persiste como límite de la prueba de rendimiento. [Criterio de validación](../../services/adaptive/validation.py) · [Prueba del ciclo](../../tests/adaptive/run.sh).

## Integridad histórica

En el [fallo original](https://github.com/loshackerspc01/ump-protocol/actions/runs/46512794643/job/142180303379), la corrupción fue posterior a la validación. Las correcciones `bd8edd7` y `6b5ca1b` sincronizan el ensayo. En las cinco repeticiones nuevas el ensayo observó la referencia válida antes del fallo, obtuvo HTTP 409 tras alterar los bytes y verificó workflow `FAILED`. El Runtime canceló el dependiente sin asignarle intento. Los resultados tardíos, duplicados y no autorizados se evalúan dentro de la suite. La recuperación de outbox usa presupuestos acotados y una comprobación del intento recuperado. [Auditoría histórica](../architecture/stabilization-audit.md) · [Aserciones del escenario](../../tests/distributed/scenario.py).

## Studio y Figma

El 1 de diciembre se recuperaron los tres renders oficiales de 1440 × 960 mediante Figma MCP. El contraste visual con las capturas de Chromium confirma sidebar, paleta e inspectores en Overview, Workflow Builder y Factory. El fixture `DEMO DATA` presenta topología y etapas ilustrativas, incluida la etiqueta de scan de seguridad. La vista operativa usa proyecciones autenticadas y evidencia real de validación y aprobación. El Centro de Conformidad sigue pendiente.

- Diseño y capturas del sistema. [Figma](https://www.figma.com/design/8zBXvLCBoqdz9UZiuLNJZb?node-id=1-21) · [Chromium](../images/studio/overview.png).
- Diseño y capturas del DAG. [Figma](https://www.figma.com/design/8zBXvLCBoqdz9UZiuLNJZb?node-id=1-133) · [Chromium](../images/studio/workflow.png).
- Factory y revisión humana. [Figma](https://www.figma.com/design/8zBXvLCBoqdz9UZiuLNJZb?node-id=1-227) · [Chromium demo](../images/studio/factory.png) · [Captura operativa](../images/studio/operational-approval.png).
- Capturas y axe del commit base. [Federación](https://github.com/loshackerspc01/ump-protocol/actions/runs/46787765456/artifacts/15559474177) · [Inventario Kubernetes](https://github.com/loshackerspc01/ump-protocol/actions/runs/46787765456/artifacts/15561445319).

Los tres frames son referencias de demo. Las capturas adaptables, ejecución, federación e infraestructura se contrastaron con las pruebas de comportamiento correspondientes. Las capturas archivadas conservan su fase de origen. Lee el [informe de Studio](../architecture/studio.md) y el [runner Playwright](../../tests/studio/run.sh).

## Verificación del endurecimiento

La suite de administración agrega comprobaciones de propiedad, selección de overlays y dry run sin socket Docker. Studio conserva la regresión de Chromium y CI construye sin caché para un proyecto desechable. Los resultados de cada SHA se conservan en el [PR #10](https://github.com/loshackerspc01/ump-protocol/pull/10). La evidencia de laboratorio distingue Linux CI y Docker Desktop ARM64. [Limpieza](final-cleanup-report.md).
