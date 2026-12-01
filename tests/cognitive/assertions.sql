DO $$
BEGIN
    IF (SELECT count(*) FROM factory.candidates) <> 1 THEN
        RAISE EXCEPTION 'Equivalent requests must reuse a single approved image';
    END IF;
    IF (SELECT count(*) FROM cognitive.memories WHERE kind='procedure') <> 1
       OR (SELECT count(*) FROM cognitive.memories WHERE kind='episodic') <> 2 THEN
        RAISE EXCEPTION 'Consented procedure or experience missing';
    END IF;
    IF EXISTS (SELECT FROM cognitive.requests WHERE state IN ('COMPLETED','FAILED','CANCELLED') AND document IS NOT NULL) THEN
        RAISE EXCEPTION 'Terminal request retained working text';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM distributed.attempts a JOIN distributed.attempts b USING (workflow_id)
        JOIN cognitive.plans p USING (workflow_id)
        WHERE a.task_id='analyze' AND b.task_id='classify' AND a.started_at < b.finished_at AND b.started_at < a.finished_at
    ) THEN
        RAISE EXCEPTION 'No overlap found between independent analysis and classification attempts';
    END IF;
    IF has_table_privilege('ump_cognitive', 'distributed.tasks', 'UPDATE')
       OR has_table_privilege('ump_cognitive', 'factory.approvals', 'INSERT') THEN
        RAISE EXCEPTION 'Cognitive credentials exceed authority';
    END IF;
END $$;
