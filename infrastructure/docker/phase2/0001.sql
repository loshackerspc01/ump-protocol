CREATE SCHEMA distributed;
CREATE SCHEMA artifact;

CREATE TABLE distributed.bindings (
    service_id text NOT NULL,
    version text NOT NULL,
    capability text NOT NULL,
    manifest jsonb NOT NULL,
    PRIMARY KEY (service_id, version)
);
CREATE INDEX bindings_capability ON distributed.bindings (capability);

CREATE TABLE distributed.workflows (
    id uuid PRIMARY KEY,
    owner text NOT NULL,
    definition bytea NOT NULL,
    correlation_id uuid NOT NULL,
    trace_context jsonb,
    status text NOT NULL CHECK (status IN ('RUNNING','COMPLETED','FAILED','CANCELLED')),
    created_at timestamptz NOT NULL DEFAULT now(),
    deadline timestamptz NOT NULL,
    next_scan timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);
CREATE INDEX active_workflows ON distributed.workflows (created_at) WHERE status = 'RUNNING';

CREATE TABLE distributed.tasks (
    workflow_id uuid NOT NULL REFERENCES distributed.workflows,
    id text NOT NULL,
    spec jsonb NOT NULL,
    state text NOT NULL CHECK (state IN ('PENDING','WAITING_DEPENDENCIES','WAITING_CAPABILITY','READY',
        'DISPATCHED','RUNNING','VALIDATING','COMPLETED','FAILED','RETRY_SCHEDULED','TIMED_OUT','CANCELLED','DEAD_LETTERED')),
    binding jsonb,
    attempt integer NOT NULL DEFAULT 0,
    execution_id uuid,
    artifact jsonb,
    error jsonb,
    retry_at timestamptz,
    PRIMARY KEY (workflow_id, id)
);
CREATE TABLE distributed.dependencies (
    workflow_id uuid NOT NULL,
    task_id text NOT NULL,
    slot text NOT NULL,
    required_task text NOT NULL,
    PRIMARY KEY (workflow_id, task_id, slot),
    FOREIGN KEY (workflow_id, task_id) REFERENCES distributed.tasks,
    FOREIGN KEY (workflow_id, required_task) REFERENCES distributed.tasks
);
CREATE TABLE distributed.attempts (
    id uuid PRIMARY KEY,
    workflow_id uuid NOT NULL,
    task_id text NOT NULL,
    number integer NOT NULL,
    command_id uuid NOT NULL UNIQUE,
    started_at timestamptz,
    finished_at timestamptz,
    deadline timestamptz NOT NULL,
    status text NOT NULL,
    UNIQUE (workflow_id, task_id, number),
    FOREIGN KEY (workflow_id, task_id) REFERENCES distributed.tasks
);
CREATE TABLE distributed.inbox (
    subject text NOT NULL,
    message_id uuid NOT NULL,
    receipt_hash text NOT NULL,
    outcome text NOT NULL,
    duplicates integer NOT NULL DEFAULT 0,
    received_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (subject, message_id)
);
CREATE TABLE distributed.quarantine (
    subject text NOT NULL,
    receipt_hash text NOT NULL,
    reason text NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (subject, receipt_hash)
);
CREATE TABLE distributed.outbox (
    sequence bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    message_id uuid NOT NULL UNIQUE,
    subject text NOT NULL,
    body jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    sent_at timestamptz,
    failures integer NOT NULL DEFAULT 0,
    retry_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX pending_outbox ON distributed.outbox (retry_at, sequence) WHERE sent_at IS NULL;

CREATE TABLE artifact.grants (
    execution_id uuid PRIMARY KEY REFERENCES distributed.attempts,
    workflow_id uuid NOT NULL,
    task_id text NOT NULL,
    owner text NOT NULL,
    worker text NOT NULL,
    output_schema text NOT NULL,
    inputs jsonb NOT NULL,
    correlation_id uuid NOT NULL,
    command_id uuid NOT NULL,
    trace_context jsonb,
    expires_at timestamptz NOT NULL,
    active boolean NOT NULL DEFAULT true
);
CREATE TABLE artifact.objects (
    id uuid PRIMARY KEY REFERENCES artifact.grants,
    reference jsonb NOT NULL,
    expires_at timestamptz NOT NULL,
    state text NOT NULL CHECK (state IN ('PENDING','READY','DELETING','DELETED')),
    reserved_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX artifact_expiry ON artifact.objects (expires_at) WHERE state <> 'DELETED';

GRANT USAGE ON SCHEMA distributed TO ump_registry, ump_runtime, ump_dispatcher, ump_artifact;
GRANT SELECT, INSERT ON distributed.bindings TO ump_registry;
GRANT SELECT, INSERT, UPDATE ON distributed.workflows, distributed.tasks, distributed.attempts, distributed.inbox TO ump_runtime;
GRANT SELECT, INSERT ON distributed.dependencies, distributed.quarantine TO ump_runtime;
GRANT SELECT (id, status) ON distributed.workflows TO ump_artifact;
GRANT INSERT (message_id, subject, body) ON distributed.outbox TO ump_registry, ump_runtime, ump_artifact;
GRANT USAGE ON SEQUENCE distributed.outbox_sequence_seq TO ump_registry, ump_runtime, ump_artifact;
GRANT SELECT (sent_at) ON distributed.outbox TO ump_runtime;
GRANT SELECT ON distributed.outbox TO ump_dispatcher;
GRANT UPDATE (sent_at, failures, retry_at) ON distributed.outbox TO ump_dispatcher;
GRANT USAGE ON SCHEMA artifact TO ump_runtime, ump_artifact;
GRANT SELECT, INSERT ON artifact.grants TO ump_runtime;
GRANT UPDATE (active) ON artifact.grants TO ump_runtime;
GRANT SELECT ON artifact.grants TO ump_artifact;
GRANT SELECT, INSERT, UPDATE ON artifact.objects TO ump_artifact;
