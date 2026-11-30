\set registry_password `cat /run/ump/registry/password`
\set runtime_password `cat /run/ump/runtime/password`

BEGIN;
CREATE ROLE ump_registry LOGIN PASSWORD :'registry_password';
CREATE ROLE ump_runtime LOGIN PASSWORD :'runtime_password';
REVOKE CONNECT, TEMPORARY ON DATABASE ump, postgres, template1 FROM PUBLIC;
GRANT CONNECT ON DATABASE ump TO ump_registry, ump_runtime;
REVOKE ALL ON SCHEMA public FROM PUBLIC;

CREATE SCHEMA registry;
CREATE TABLE registry.manifests (
    service_id text NOT NULL,
    service_version text NOT NULL,
    capability text NOT NULL,
    manifest jsonb NOT NULL,
    PRIMARY KEY (service_id, service_version)
);
CREATE INDEX manifests_capability ON registry.manifests (capability);

CREATE SCHEMA runtime;
CREATE TABLE runtime.executions (
    request_id uuid PRIMARY KEY,
    execution_id uuid NOT NULL UNIQUE,
    request_body bytea NOT NULL,
    status text NOT NULL,
    response jsonb,
    event jsonb,
    artifact_id uuid UNIQUE,
    artifact bytea,
    CHECK (
        (status = 'running' AND response IS NULL AND event IS NULL AND artifact_id IS NULL AND artifact IS NULL)
        OR (status = 'failed' AND response IS NOT NULL AND event IS NOT NULL AND artifact_id IS NULL AND artifact IS NULL)
        OR (status = 'succeeded' AND response IS NOT NULL AND event IS NOT NULL AND artifact_id IS NOT NULL AND artifact IS NOT NULL)
    )
);

GRANT USAGE ON SCHEMA registry TO ump_registry;
GRANT SELECT, INSERT ON registry.manifests TO ump_registry;
GRANT USAGE ON SCHEMA runtime TO ump_runtime;
GRANT SELECT, INSERT ON runtime.executions TO ump_runtime;
GRANT UPDATE (status, response, event, artifact_id, artifact) ON runtime.executions TO ump_runtime;
COMMIT;
