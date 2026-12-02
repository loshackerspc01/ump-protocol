# Mantenimiento de UMP

Ejecuta los comandos desde el checkout que creó el proyecto. `./ump version` identifica el commit del CLI. `./ump status` muestra el perfil y la URL. `./ump cleanup --dry-run` inventaría los contenedores, las redes y los volúmenes del proyecto con comprobación de propiedad. El mismo modo de sólo lectura se aplica al omitir la opción.

Conserva los volúmenes al detener la instalación mediante `./ump stop`. Usa `./ump restart` para reanudarla con comprobaciones de salud. Para cambiar de perfil, termina el trabajo activo antes de pedir el cambio. El CLI detiene el perfil anterior y aplica el nuevo con los mismos volúmenes. Una instalación de validación usa un nombre de proyecto, un puerto y un plan IPAM independientes.

Las pruebas de administración y del evaluador se ejecutan con `./ump test`. Los ensayos completos usan los runners versionados. El ensayo Studio admite `UMP_STUDIO_COLD_BUILD=1` para construir los servicios y herramientas sin caché de compilación. Usa únicamente un proyecto desechable y prepara su plan de red si el pool automático está agotado. [Operación local](../local-operator.md) · [CI](../../.github/workflows/ci.yml).

Para revisar una actualización, conserva el checkout o commit anterior, el archivo de perfil, el plan IPAM y las referencias de imagen utilizadas. Repite las comprobaciones de salud, un workflow autorizado y la lectura de su artefacto. Antes de revertir imágenes, verifica compatibilidad con las migraciones ya aplicadas. Un rollback de código y un restore de datos requieren procedimientos separados.

El respaldo comprobado del laboratorio cubre PostgreSQL y objetos sintéticos después de drenar escritores y JetStream. La restauración se hace con credenciales y volúmenes nuevos y verifica hashes y nueva ejecución. Para la instalación principal conserva volúmenes y archivos privados. Un respaldo integral de Compose que incluya estado activo del broker, OCI, artefactos y claves requiere un procedimiento y ensayo dedicados. [Recuperación](../production/operations.md) · [Evidencia y alcance](../audits/disaster-recovery-report.md).
