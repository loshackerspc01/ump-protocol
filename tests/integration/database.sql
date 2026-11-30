DO $$
BEGIN
    IF (SELECT count(*) FROM runtime.executions) <> 2 OR EXISTS (
        SELECT 1 FROM runtime.executions
        WHERE status <> 'succeeded'
            OR event->>'execution_id' IS DISTINCT FROM execution_id::text
            OR event->>'message_type' IS DISTINCT FROM 'execution.completed'
            OR event->'artifact_references'->0->>'artifact_id' IS DISTINCT FROM artifact_id::text
            OR event->'artifact_references'->0->>'sha256' IS DISTINCT FROM encode(sha256(artifact), 'hex')
    ) THEN
        RAISE EXCEPTION 'Expected only the two committed executions and their matching artifacts/events';
    END IF;

    IF has_schema_privilege('ump_runtime', 'registry', 'USAGE')
        OR has_schema_privilege('ump_registry', 'runtime', 'USAGE')
        OR has_table_privilege('ump_registry', 'registry.manifests', 'UPDATE, DELETE')
        OR has_table_privilege('ump_runtime', 'runtime.executions', 'DELETE')
        OR has_database_privilege('ump_runtime', 'postgres', 'CONNECT') THEN
        RAISE EXCEPTION 'Application roles have unexpected database privileges';
    END IF;
END;
$$;
