DO $$
BEGIN
    IF has_table_privilege('ump_adaptive', 'adaptive.evaluations', 'INSERT')
        OR has_table_privilege('ump_adaptive', 'adaptive.activations', 'UPDATE')
        OR has_table_privilege('ump_adaptive', 'distributed.workflows', 'INSERT')
        OR has_table_privilege('ump_adaptive_policy', 'adaptive.evaluations', 'INSERT')
        OR has_table_privilege('ump_adaptive_validator', 'adaptive.proposals', 'INSERT') THEN
        RAISE EXCEPTION 'Adaptive authority separation failed';
    END IF;
    IF (SELECT count(*) FROM adaptive.decisions) <> 2 OR EXISTS (SELECT 1 FROM adaptive.activations) THEN
        RAISE EXCEPTION 'Expected exactly one promotion and rollback';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM adaptive.runs r JOIN distributed.attempts c ON c.workflow_id=r.id AND c.task_id='classify'
        JOIN distributed.attempts a ON a.workflow_id=r.id AND a.task_id='analyze'
        WHERE r.kind='candidate' AND a.started_at<c.finished_at AND c.started_at<a.finished_at
    ) THEN
        RAISE EXCEPTION 'Parallel DAG did not exhibit overlap';
    END IF;
    IF EXISTS (
        SELECT 1 FROM adaptive.runs r JOIN distributed.attempts c ON c.workflow_id=r.id AND c.task_id='classify'
        JOIN distributed.attempts a ON a.workflow_id=r.id AND a.task_id='analyze'
        WHERE r.kind='baseline' AND a.started_at<c.finished_at
    ) THEN
        RAISE EXCEPTION 'Sequential baseline unexpectedly overlapped';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM distributed.outbox WHERE subject='ump.event.adaptive.audit.optimization.rolled_back') THEN
        RAISE EXCEPTION 'Missing durable adaptive outbox event';
    END IF;
END $$;

-- Verify that changing a worker-reported start time cannot improve its authoritative profile.
BEGIN;
DO $$
DECLARE sample_workflow uuid;
DECLARE selected_execution uuid;
DECLARE before_ms integer;
DECLARE after_ms integer;
BEGIN
    SELECT workflow_id, (item->>'execution_id')::uuid, (item->>'execution_ms')::integer
      INTO sample_workflow, selected_execution, before_ms
      FROM adaptive.telemetry CROSS JOIN LATERAL jsonb_array_elements(tasks) item
      WHERE item->>'task_id'='analyze' AND item->>'execution_ms' IS NOT NULL LIMIT 1;
    IF before_ms IS NULL THEN
        RAISE EXCEPTION 'Expected independently timed execution';
    END IF;
    UPDATE distributed.attempts SET started_at=started_at+interval '1 hour' WHERE id=selected_execution;
    SELECT (item->>'execution_ms')::integer INTO after_ms
      FROM adaptive.telemetry CROSS JOIN LATERAL jsonb_array_elements(tasks) item
      WHERE workflow_id=sample_workflow AND item->>'execution_id'=selected_execution::text;
    IF after_ms IS DISTINCT FROM before_ms THEN
        RAISE EXCEPTION 'Worker clock biased the measurement';
    END IF;
END $$;
ROLLBACK;
