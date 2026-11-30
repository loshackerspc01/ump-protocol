DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM distributed.inbox WHERE duplicates >= 1)
        OR NOT EXISTS (SELECT 1 FROM distributed.inbox WHERE outcome = 'out-of-order')
        OR NOT EXISTS (SELECT 1 FROM distributed.inbox WHERE outcome = 'stale')
        OR NOT EXISTS (SELECT 1 FROM distributed.quarantine WHERE reason = 'invalid-envelope')
        OR NOT EXISTS (SELECT 1 FROM distributed.outbox WHERE subject = 'ump.dead.task.dead_lettered' AND sent_at IS NOT NULL)
        OR NOT EXISTS (SELECT 1 FROM distributed.outbox WHERE subject = 'ump.dead.message' AND sent_at IS NOT NULL)
        OR NOT EXISTS (SELECT 1 FROM distributed.outbox WHERE subject = 'ump.event.artifact.expired') THEN
        RAISE EXCEPTION 'Missing broker dedupe, stale/out-of-order, quarantine, or dead-letter evidence';
    END IF;
    IF EXISTS (
        SELECT 1 FROM distributed.tasks t LEFT JOIN artifact.objects a ON a.id = t.execution_id
        WHERE t.state = 'COMPLETED' AND (a.id IS NULL OR a.reference IS DISTINCT FROM t.artifact)
    ) THEN
        RAISE EXCEPTION 'A completed task lacks matching retained artifact metadata';
    END IF;
    IF has_schema_privilege('ump_dispatcher','artifact','USAGE')
        OR has_table_privilege('ump_registry','distributed.workflows','SELECT')
        OR has_table_privilege('ump_artifact','distributed.attempts','UPDATE')
        OR has_table_privilege('ump_runtime','artifact.objects','UPDATE') THEN
        RAISE EXCEPTION 'Database privileges exceed component scope';
    END IF;
END;
$$;
