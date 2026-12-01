CREATE SCHEMA adaptive;

CREATE TABLE adaptive.proposals (
    id uuid PRIMARY KEY,
    owner text NOT NULL,
    baseline jsonb NOT NULL,
    candidate jsonb NOT NULL,
    evidence jsonb NOT NULL,
    fingerprint text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT now() + interval '7 days',
    UNIQUE (owner, fingerprint)
);

CREATE TABLE adaptive.experiments (
    id uuid PRIMARY KEY,
    owner text NOT NULL,
    proposal_id uuid NOT NULL REFERENCES adaptive.proposals,
    specification jsonb NOT NULL,
    state text NOT NULL DEFAULT 'QUEUED' CHECK (state IN ('QUEUED','RUNNING','COMPLETED','FAILED','CANCELLED')),
    deadline timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX adaptive_experiments_scope ON adaptive.experiments(owner, created_at DESC);

CREATE TABLE adaptive.runs (
    id uuid PRIMARY KEY,
    owner text NOT NULL,
    experiment_id uuid REFERENCES adaptive.experiments,
    proposal_id uuid REFERENCES adaptive.proposals,
    kind text NOT NULL CHECK (kind IN ('observation','baseline','candidate','active','cache')),
    dataset text NOT NULL,
    position integer NOT NULL DEFAULT 0,
    definition jsonb,
    source_workflow_id uuid,
    requested_cache boolean NOT NULL DEFAULT false,
    outcome text NOT NULL DEFAULT 'QUEUED' CHECK (outcome IN ('QUEUED','SUBMITTED','COMPLETED','FAILED','CANCELLED')),
    next_tick timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT now() + interval '7 days',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX adaptive_runs_schedule ON adaptive.runs (next_tick) WHERE outcome IN ('QUEUED','SUBMITTED');
CREATE INDEX adaptive_runs_scope ON adaptive.runs (owner, created_at DESC);
CREATE UNIQUE INDEX adaptive_experiment_run ON adaptive.runs (experiment_id, position);

CREATE TABLE adaptive.evaluations (
    experiment_id uuid PRIMARY KEY REFERENCES adaptive.experiments,
    evidence_digest text NOT NULL,
    report jsonb NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE adaptive.activations (
    owner text PRIMARY KEY,
    proposal_id uuid NOT NULL REFERENCES adaptive.proposals,
    experiment_id uuid NOT NULL REFERENCES adaptive.evaluations,
    generation integer NOT NULL CHECK (generation > 0),
    activated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE adaptive.decisions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner text NOT NULL,
    actor text NOT NULL,
    proposal_id uuid NOT NULL REFERENCES adaptive.proposals,
    experiment_id uuid NOT NULL REFERENCES adaptive.evaluations,
    action text NOT NULL CHECK (action IN ('PROMOTED','ROLLED_BACK')),
    evidence_digest text NOT NULL,
    reason text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX adaptive_no_reactivation ON adaptive.decisions(owner, proposal_id, action);

CREATE TABLE adaptive.audit (
    sequence bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner text NOT NULL,
    message_id uuid NOT NULL UNIQUE,
    event text NOT NULL,
    subject_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(owner,event,subject_id)
);
CREATE INDEX adaptive_audit_scope ON adaptive.audit (owner, sequence);

-- Authority is derived from committed rows, never from the wake-up transport message.
CREATE INDEX adaptive_runtime_started ON distributed.outbox ((body->>'execution_id'))
    WHERE subject='ump.event.task.started';

CREATE VIEW adaptive.telemetry AS
SELECT r.id AS workflow_id, w.correlation_id, w.trace_context->>'traceparent' AS traceparent, w.status,
       w.created_at, w.finished_at,
       round(extract(epoch FROM (w.finished_at-w.created_at))*1000)::integer AS duration_ms,
       coalesce((SELECT jsonb_agg(jsonb_build_object(
            'task_id', t.id, 'capability_id', t.spec->>'capability', 'service_id', t.binding->>'service_id',
            'service_version', t.binding->>'service_version', 'image_digest', t.binding->>'image_digest',
            'execution_id', a.id, 'attempt_id', a.id, 'attempt', a.number, 'status', coalesce(a.status,t.state),
            'error_code', CASE WHEN a.number IS NULL OR a.number=t.attempt THEN t.error->>'code' END,
            'started_at', accepted.created_at, 'finished_at', a.finished_at,
            'queue_ms', round(extract(epoch FROM (accepted.created_at-o.created_at))*1000)::integer,
            'execution_ms', round(extract(epoch FROM (a.finished_at-accepted.created_at))*1000)::integer,
            'rerouted', false,
            'artifact', CASE WHEN a.id=t.execution_id THEN t.artifact END
        ) ORDER BY t.id,a.number)
        FROM distributed.tasks t LEFT JOIN distributed.attempts a ON a.workflow_id=t.workflow_id AND a.task_id=t.id
        LEFT JOIN distributed.outbox o ON o.message_id=a.command_id
        LEFT JOIN LATERAL (
            SELECT started.created_at FROM distributed.outbox started
            WHERE started.subject='ump.event.task.started' AND started.body->>'execution_id'=a.id::text
            ORDER BY started.created_at LIMIT 1
        ) accepted ON true
        WHERE t.workflow_id=r.id), '[]'::jsonb) AS tasks
FROM adaptive.runs r JOIN distributed.workflows w ON w.id=r.id AND w.owner='adaptive-experiment'
WHERE w.finished_at IS NOT NULL AND r.expires_at>now();

-- Phase 4 remains the authority for consent, retention and the original evaluation.
CREATE VIEW adaptive.consented_experiences AS
SELECT m.id AS experience_id, m.owner, m.body->>'objective_id' AS objective_reference, w.id AS workflow_id,
       w.correlation_id, w.finished_at, w.status, r.plan->>'plan_version' AS workflow_version,
       r.decision->>'proposed_strategy' AS objective_type, r.model->>'model' AS model_id,
       m.body->'meter' AS resource_consumption, m.body->'criteria' AS result_evaluation, m.evidence_reference,
       round(extract(epoch FROM (w.finished_at-w.created_at))*1000)::integer AS duration_ms,
       m.expires_at, m.created_at
FROM cognitive.memories m
JOIN distributed.workflows w ON w.id::text=m.body->>'workflow_id' AND w.owner=m.owner
JOIN cognitive.requests r ON r.owner=m.owner AND r.response IS NOT NULL
    AND r.evaluation->>'workflow_id'=w.id::text
WHERE m.kind='episodic' AND m.source='accepted-evaluation' AND m.expires_at>now();

CREATE FUNCTION adaptive.wake() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE event_id uuid := gen_random_uuid();
DECLARE workflow_id text;
BEGIN
    IF TG_TABLE_SCHEMA='distributed' THEN
        IF NEW.owner <> 'adaptive-experiment' OR NEW.finished_at IS NULL OR OLD.finished_at IS NOT NULL THEN
            RETURN NEW;
        END IF;
        workflow_id := NEW.id::text;
    ELSE
        IF NEW.kind <> 'episodic' OR NEW.source <> 'accepted-evaluation' THEN
            RETURN NEW;
        END IF;
        workflow_id := NEW.body->>'workflow_id';
    END IF;
    IF workflow_id IS NOT NULL AND workflow_id ~ '^[0-9a-f-]{36}$' THEN
        INSERT INTO distributed.outbox(message_id,subject,body) VALUES
            (event_id,'ump.event.adaptive.wake',jsonb_build_object('message_id',event_id,'workflow_id',workflow_id));
    END IF;
    RETURN NEW;
EXCEPTION WHEN OTHERS THEN
    -- Optional telemetry must never block a successful Runtime commit.
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION adaptive.wake() FROM PUBLIC;
CREATE TRIGGER adaptive_workflow_ready AFTER UPDATE OF finished_at ON distributed.workflows
    FOR EACH ROW EXECUTE FUNCTION adaptive.wake();
CREATE TRIGGER adaptive_episode_ready AFTER INSERT ON cognitive.memories
    FOR EACH ROW EXECUTE FUNCTION adaptive.wake();

GRANT USAGE ON SCHEMA adaptive TO ump_adaptive, ump_adaptive_validator, ump_adaptive_policy;
GRANT SELECT ON ALL TABLES IN SCHEMA adaptive TO ump_adaptive, ump_adaptive_validator, ump_adaptive_policy;
GRANT INSERT ON adaptive.proposals, adaptive.experiments, adaptive.runs TO ump_adaptive;
GRANT UPDATE (state) ON adaptive.experiments TO ump_adaptive;
GRANT UPDATE (outcome,next_tick) ON adaptive.runs TO ump_adaptive;
GRANT INSERT ON adaptive.evaluations TO ump_adaptive_validator;
GRANT INSERT, UPDATE, DELETE ON adaptive.activations TO ump_adaptive_policy;
GRANT INSERT ON adaptive.decisions TO ump_adaptive_policy;
GRANT INSERT ON adaptive.audit TO ump_adaptive, ump_adaptive_validator, ump_adaptive_policy;
GRANT USAGE ON SEQUENCE adaptive.audit_sequence_seq TO ump_adaptive, ump_adaptive_validator, ump_adaptive_policy;
GRANT USAGE ON SEQUENCE adaptive.decisions_id_seq TO ump_adaptive_policy;

CREATE FUNCTION adaptive.publish_audit() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
    IF NEW.event ~ '^[a-z]+\.[a-z_]+$' THEN
        INSERT INTO distributed.outbox(message_id,subject,body) VALUES (
            NEW.message_id, 'ump.event.adaptive.audit.' || NEW.event,
            jsonb_build_object('protocol_version','0.2','schema_version','1','source_service','adaptive',
                'message_type',NEW.event,'message_id',NEW.message_id,'correlation_id',NEW.subject_id,
                'timestamp',to_char(NEW.created_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
                'subject_id',NEW.subject_id));
    END IF;
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION adaptive.publish_audit() FROM PUBLIC;
CREATE TRIGGER adaptive_audit_relay AFTER INSERT ON adaptive.audit
    FOR EACH ROW EXECUTE FUNCTION adaptive.publish_audit();
