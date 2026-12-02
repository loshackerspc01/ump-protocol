# Recuperación ante fallos

Ejercicio del 1 de diciembre de 2026 en `588231e`, Docker Engine 29.10.1 ARM64 y K3s 1.35.10 de un nodo.

- Se verificó quiescencia de escritores, cero workflows activos y outbox drenado antes de exportar PostgreSQL y el inventario S3. El backup se cifró en CMS AES-256-GCM.
- Un namespace aislado del mismo host recibió credenciales, PVC y broker nuevos. Se verificaron byte a byte 193 objetos, el workflow previo y la ejecución de uno nuevo. El ensayo duró 45 s desde el inicio del destino.
- La misma suite ejercitó reemplazos de Runtime, JetStream, worker, PostgreSQL y Garage. Helm instaló, actualizó y revirtió el release, y las PVC se conservaron al desinstalar.
- La suite Compose verificó outbox tras reinicios de PostgreSQL y NATS, y cinco reemplazos de worker. Federación verificó una partición y recuperación de un workflow remoto. Studio probó continuidad de Runtime cuando el gateway y el frontend se detienen.

El ensayo cubre snapshot frío, datos del perfil y broker drenado. Los objetivos de RPO/RTO para un desastre físico siguen pendientes. Quedan por verificar recuperación de mensajes activos, failover de PostgreSQL y S3, pérdida de quorum, pérdida de nodo o región, recuperación de llaves externas, renovación de identidades y restauración conjunta de perfiles con memoria, procedimientos y auditoría.

El rollback de Helm restaura manifiestos y valores. La compatibilidad de esquemas se revisa antes de actualizar. Suspender reintentos con efectos externos hasta reconciliar el estado. [Guía de operaciones](../production/operations.md) · [Fixture de restauración](../../tests/infrastructure/recovery.sh) · [Regresión Kubernetes en CI](https://github.com/loshackerspc01/ump-protocol/actions/runs/46787765456/job/143142061673).
