CREATE SCHEMA federation;

CREATE TABLE federation.peers (
    id text PRIMARY KEY,
    fingerprint text NOT NULL UNIQUE,
    state text NOT NULL DEFAULT 'TRUSTED' CHECK (state IN ('TRUSTED','CONNECTED','DEGRADED','REVOKED')),
    last_seen timestamptz,
    handshake_until timestamptz,
    latency_ms integer,
    failures integer NOT NULL DEFAULT 0,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE federation.nonces (
    peer_id text NOT NULL REFERENCES federation.peers,
    id uuid NOT NULL,
    valid_until timestamptz NOT NULL,
    PRIMARY KEY(peer_id,id)
);
CREATE TABLE federation.catalog (
    peer_id text NOT NULL REFERENCES federation.peers,
    reference text NOT NULL,
    document jsonb NOT NULL,
    expires_at timestamptz NOT NULL,
    PRIMARY KEY(peer_id,reference)
);
CREATE TABLE federation.outgoing (
    id uuid PRIMARY KEY,
    peer_id text NOT NULL REFERENCES federation.peers,
    workflow_id uuid NOT NULL,
    task_id text NOT NULL,
    worker text NOT NULL,
    correlation_id uuid NOT NULL,
    fingerprint text NOT NULL,
    document jsonb,
    valid_until timestamptz NOT NULL,
    state text NOT NULL DEFAULT 'QUEUED' CHECK (state IN ('QUEUED','RUNNING','COMPLETED','FAILED','CANCELLED')),
    next_at timestamptz NOT NULL DEFAULT now(),
    tries integer NOT NULL DEFAULT 0,
    reconciled boolean NOT NULL DEFAULT false,
    result jsonb,
    result_reference jsonb,
    event_cursor bigint NOT NULL DEFAULT 0,
    remote_workflow_id uuid,
    error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX federation_outgoing_schedule ON federation.outgoing (next_at) WHERE state IN ('QUEUED','RUNNING');
CREATE INDEX federation_outgoing_owner ON federation.outgoing (workflow_id,task_id);
CREATE TABLE federation.incoming (
    peer_id text NOT NULL REFERENCES federation.peers,
    id uuid NOT NULL,
    runtime_id uuid NOT NULL UNIQUE,
    fingerprint text NOT NULL,
    document jsonb,
    correlation_id uuid NOT NULL,
    access_until timestamptz NOT NULL,
    deadline_at timestamptz NOT NULL,
    cancelled boolean NOT NULL DEFAULT false,
    submitted boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(peer_id,id)
);
CREATE INDEX federation_incoming_pending ON federation.incoming (deadline_at) WHERE NOT submitted AND NOT cancelled;
CREATE TABLE federation.events (
    sequence bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    message_id uuid NOT NULL UNIQUE,
    peer_id text,
    correlation_id uuid,
    run_id uuid,
    kind text NOT NULL,
    at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(kind,run_id)
);
CREATE TABLE federation.remote_events (
    peer_id text NOT NULL REFERENCES federation.peers,
    execution_id uuid NOT NULL REFERENCES federation.outgoing,
    message_id uuid NOT NULL,
    sequence bigint NOT NULL,
    kind text NOT NULL,
    at timestamptz NOT NULL,
    PRIMARY KEY(peer_id,message_id),
    UNIQUE(execution_id,sequence)
);
-- The worker's authorized Runtime grant scopes source data when dispatching.
CREATE VIEW federation.local_workflows AS SELECT id, owner, status FROM distributed.workflows;
CREATE VIEW federation.local_grants AS
    SELECT g.execution_id,g.workflow_id,g.task_id,g.owner,g.worker,g.inputs,g.expires_at,g.active,g.correlation_id,g.trace_context,
           t.spec->'payload'->>'classification' AS classification
    FROM artifact.grants g JOIN distributed.tasks t ON t.workflow_id=g.workflow_id AND t.id=g.task_id WHERE g.worker IN ('fed-proxy-classifier','fed-proxy-analyzer');

GRANT USAGE ON SCHEMA federation TO ump_federation;
GRANT SELECT ON ALL TABLES IN SCHEMA federation TO ump_federation;
GRANT INSERT, UPDATE, DELETE ON federation.peers,federation.nonces,federation.catalog,
    federation.outgoing,federation.incoming TO ump_federation;
GRANT INSERT ON federation.remote_events TO ump_federation;
GRANT INSERT ON federation.events TO ump_federation;
GRANT USAGE ON SEQUENCE federation.events_sequence_seq TO ump_federation;
