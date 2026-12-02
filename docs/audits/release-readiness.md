# Puerta de preparación para lanzamiento

**Estado actual, BLOCKED.** Los hallazgos S-01 y S-02 permanecen abiertos. Faltan evaluación independiente de conformidad, manifiesto de artefactos exactos, procedencia verificable y aprobación final del propietario. [Registro de seguridad](security-audit.md) · [Evidencia de referencia](readiness-evidence.json).

```sh
sh tests/release/run.sh
sh tools/release/check.sh docs/audits/readiness-evidence.json
```

La primera orden verifica el evaluador en un contenedor OCI, sin red y con filesystem de sólo lectura. La segunda deriva HEAD y el estado del worktree mediante Git y compara la evidencia con ese commit. Un dossier futuro se crea **después** de sellar el commit de revisión. Pásalo como primer argumento. Pasa como segundo argumento el manifiesto que enumera artefactos y sus digests. Su SHA-256 debe coincidir con el de la evidencia.

| Resultado | Código | Condición |
| --- | ---: | --- |
| BLOCKED | 3 | Un control registra un bloqueo, incluso si además falta evidencia |
| NOT_READY | 2 | Worktree sucio, fallo o vacío de evidencia obligatoria, CI inconcluso o desalineación de commit/digest |
| REQUIRES_REVIEW | 4 | Las comprobaciones técnicas están completas y falta decisión en un control de revisión |
| READY | 0 | Cada control obligatorio pasó, el CI exige todos los jobs exitosos para el commit y coincide el manifiesto |

El evaluador comprueba estructura, evidencia obligatoria, asociación de commit y digest, estado de Git y todos los nombres de CI requeridos. El JSON de ejemplo acredita el árbol anterior, así que carece del nuevo job y del commit de la rama final. Una evidencia omitida, inválida o un job saltado nunca produce READY. Los criterios están fijados en código revisable y el contenedor recibe datos de sólo lectura. El expediente de publicación debe proceder de fuentes verificadas por el propietario. La revisión confirma autenticidad, protección de rama, aceptación de riesgos altos y aprobación explícita. La herramienta evalúa el expediente y la ejecución de una publicación sigue siendo una decisión del propietario. [Gobernanza](../../GOVERNANCE.md).
