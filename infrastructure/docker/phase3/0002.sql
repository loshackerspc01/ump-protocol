CREATE SCHEMA factory;

CREATE TABLE factory.requests (
    id uuid PRIMARY KEY,
    capability text NOT NULL,
    version text NOT NULL,
    document jsonb NOT NULL,
    state text NOT NULL CHECK (state IN ('REQUESTED','DISCOVERING','EXISTING_CAPABILITY_FOUND',
        'COMPOSITION_FOUND','PROVISIONING','AVAILABLE','FAILED','EXPIRED','CANCELLED')),
    deadline timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX provisioning_version ON factory.requests (capability, version)
    WHERE state IN ('REQUESTED','DISCOVERING','PROVISIONING','AVAILABLE');
CREATE TABLE factory.subscriptions (
    workflow_id uuid NOT NULL,
    task_id text NOT NULL,
    request_id uuid NOT NULL REFERENCES factory.requests,
    PRIMARY KEY (workflow_id, task_id)
);
CREATE TABLE factory.candidates (
    request_id uuid PRIMARY KEY REFERENCES factory.requests,
    specification jsonb NOT NULL,
    bundle jsonb NOT NULL,
    digest text NOT NULL,
    provenance jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE factory.builds (
    request_id uuid PRIMARY KEY REFERENCES factory.requests,
    state text NOT NULL CHECK (state IN ('BUILDING','BUILT','FAILED')),
    attempts integer NOT NULL,
    lease_until timestamptz NOT NULL,
    lease_id uuid NOT NULL,
    image_digest text,
    config_digest text,
    base_digest text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE factory.validations (
    request_id uuid PRIMARY KEY REFERENCES factory.requests,
    image_digest text NOT NULL,
    report jsonb NOT NULL,
    digest text NOT NULL,
    passed boolean NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE factory.approvals (
    request_id uuid PRIMARY KEY REFERENCES factory.requests,
    decision jsonb NOT NULL,
    signature text NOT NULL,
    granted boolean NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE factory.deployments (
    request_id uuid PRIMARY KEY REFERENCES factory.requests,
    deployment_id uuid NOT NULL UNIQUE,
    image_digest text NOT NULL,
    config_digest text NOT NULL,
    manifest jsonb NOT NULL,
    state text NOT NULL CHECK (state IN ('DEPLOYING','HEALTH_CHECKING','READY','DEGRADED','UNHEALTHY',
        'DRAINING','STOPPED','REVOKED','RETIRED','ROLLED_BACK')),
    container_id text,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX managed_identity ON factory.deployments
    ((manifest->>'service_id'), (manifest->>'service_version'));

CREATE VIEW factory.waiting AS
SELECT w.id AS workflow_id, w.owner, w.correlation_id, w.deadline, t.id AS task_id,
       t.spec->>'service_version' AS version, t.spec->>'target_service' AS target_service,
       (SELECT p.binding->>'output_schema' FROM distributed.tasks p
        WHERE p.workflow_id = w.id AND p.id = t.spec->'dependencies'->>'source') AS source_schema
FROM distributed.workflows w JOIN distributed.tasks t ON t.workflow_id = w.id
WHERE w.status = 'RUNNING' AND t.state = 'WAITING_CAPABILITY'
  AND t.spec->>'capability' = 'factory.statistics'
  AND t.spec->'dependencies' ? 'source'
  AND t.spec->'payload' = '{}'::jsonb
  AND (t.spec->'dependencies') - 'source'::text = '{}'::jsonb;

CREATE VIEW factory.active_bindings AS
SELECT manifest->>'service_id' AS service_id, manifest->>'service_version' AS version,
       manifest->>'capability' AS capability, manifest, image_digest, deployment_id
FROM factory.deployments WHERE state IN ('READY','DRAINING');

GRANT USAGE ON SCHEMA factory TO ump_factory, ump_builder, ump_validator, ump_policy, ump_controller, ump_runtime, ump_registry;
GRANT SELECT ON ALL TABLES IN SCHEMA factory TO ump_factory;
GRANT SELECT ON factory.requests, factory.candidates, factory.builds TO ump_builder;
GRANT SELECT ON factory.requests, factory.candidates, factory.builds, factory.validations TO ump_validator;
GRANT SELECT ON factory.requests, factory.candidates, factory.builds, factory.validations, factory.approvals TO ump_policy;
GRANT SELECT ON factory.requests, factory.candidates, factory.builds, factory.validations, factory.approvals, factory.deployments TO ump_controller;
GRANT SELECT ON factory.active_bindings TO ump_runtime, ump_registry, ump_controller;
GRANT INSERT, UPDATE ON factory.requests TO ump_factory;
GRANT INSERT ON factory.candidates, factory.subscriptions TO ump_factory;
GRANT INSERT, UPDATE ON factory.builds TO ump_builder;
GRANT INSERT, UPDATE ON factory.validations TO ump_validator;
GRANT INSERT, UPDATE ON factory.approvals TO ump_policy;
GRANT INSERT, UPDATE ON factory.deployments TO ump_controller;
GRANT USAGE ON SCHEMA distributed TO ump_factory, ump_builder, ump_validator, ump_policy, ump_controller;
GRANT SELECT ON distributed.bindings TO ump_factory;
GRANT INSERT (message_id, subject, body) ON distributed.outbox TO ump_factory, ump_builder, ump_validator, ump_policy, ump_controller;
GRANT USAGE ON SEQUENCE distributed.outbox_sequence_seq TO ump_factory, ump_builder, ump_validator, ump_policy, ump_controller;
