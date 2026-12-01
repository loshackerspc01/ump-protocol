CREATE SCHEMA studio;

CREATE TABLE studio.sessions (
    digest text PRIMARY KEY,
    actor text NOT NULL,
    expires_at timestamptz NOT NULL
);
CREATE INDEX studio_session_expiry ON studio.sessions (expires_at);
CREATE TABLE studio.drafts (
    id uuid PRIMARY KEY,
    owner text NOT NULL,
    current_revision integer NOT NULL,
    title text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX studio_draft_owner ON studio.drafts (owner,updated_at);
CREATE TABLE studio.revisions (
    draft_id uuid NOT NULL REFERENCES studio.drafts,
    revision integer NOT NULL,
    title text NOT NULL,
    definition jsonb NOT NULL,
    layout jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (draft_id,revision)
);
CREATE TABLE studio.submissions (
    id uuid PRIMARY KEY,
    draft_id uuid NOT NULL,
    revision integer NOT NULL,
    definition jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (draft_id,revision) REFERENCES studio.revisions
);
CREATE TABLE studio.audit (
    sequence bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner text NOT NULL,
    actor text NOT NULL,
    operation text NOT NULL,
    resource uuid,
    result text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX studio_audit_owner ON studio.audit (owner,sequence);

CREATE VIEW studio.services AS
    SELECT service_id,version,capability,manifest,NULL::text AS image_digest FROM distributed.bindings;
CREATE VIEW studio.factory_requests AS
    SELECT NULL::uuid AS id,NULL::text AS owner,NULL::text AS capability,NULL::text AS version,NULL::text AS state,
           NULL::uuid AS workflow_id,NULL::timestamptz AS deadline,NULL::timestamptz AS created_at
    WHERE false;
DO $$
BEGIN
    IF to_regclass('factory.active_bindings') IS NOT NULL THEN
        EXECUTE $view$CREATE OR REPLACE VIEW studio.services AS
            SELECT service_id,version,capability,manifest,NULL::text AS image_digest FROM distributed.bindings
            WHERE capability NOT LIKE 'factory.%' AND service_id NOT IN ('stats-v1','stats-v2')
            UNION ALL SELECT service_id,version,capability,manifest,image_digest FROM factory.active_bindings$view$;
        EXECUTE $view$CREATE OR REPLACE VIEW studio.factory_requests AS
            SELECT id,document->>'requested_by' AS owner,capability,version,state,
                (document->>'workflow_id')::uuid AS workflow_id,deadline,created_at FROM factory.requests$view$;
    END IF;
END $$;

CREATE VIEW studio.workflows AS
    SELECT id,owner,correlation_id,status,created_at,finished_at FROM distributed.workflows;
CREATE VIEW studio.workflow_tasks AS
    SELECT w.owner,t.workflow_id,t.id AS task_id,t.spec - 'payload' AS specification
    FROM distributed.tasks t JOIN distributed.workflows w ON w.id=t.workflow_id;
CREATE VIEW studio.artifacts AS
    SELECT id,reference->>'ownership' AS owner,reference,expires_at
    FROM artifact.objects WHERE state='READY' AND expires_at>now();

CREATE INDEX studio_outbox_workflow ON distributed.outbox ((body->>'workflow_id'),sequence)
    WHERE subject LIKE 'ump.event.%';
CREATE INDEX studio_outbox_request ON distributed.outbox ((coalesce(body->>'capability_request_id',body->>'request_id')),sequence)
    WHERE subject LIKE 'ump.event.%';

-- The view carries operational metadata only. Runtime/Factory ownership is authoritative.
CREATE VIEW studio.events AS
    SELECT o.sequence,o.message_id,w.owner,o.body->>'message_type' AS type,o.body->>'source_service' AS source,
           o.body->>'task_id' AS task_id,w.id AS workflow_id,
           coalesce(o.body->>'capability_request_id',o.body->>'request_id') AS request_id,w.correlation_id::text AS correlation_id,o.created_at AS at
    FROM distributed.outbox o JOIN distributed.workflows w ON o.body->>'workflow_id'=w.id::text
    WHERE o.subject LIKE 'ump.event.%' AND o.created_at>now()-interval '2 days'
    UNION ALL
    SELECT o.sequence,o.message_id,f.owner,o.body->>'message_type',o.body->>'source_service',
           o.body->>'task_id',f.workflow_id,f.id::text,o.body->>'correlation_id',o.created_at
    FROM distributed.outbox o JOIN studio.factory_requests f ON coalesce(o.body->>'capability_request_id',o.body->>'request_id')=f.id::text
    WHERE o.subject LIKE 'ump.event.%' AND o.body->>'workflow_id' IS NULL AND o.created_at>now()-interval '2 days';

GRANT USAGE ON SCHEMA studio TO ump_studio;
GRANT SELECT ON ALL TABLES IN SCHEMA studio TO ump_studio;
GRANT INSERT,DELETE ON studio.sessions TO ump_studio;
GRANT INSERT ON studio.drafts,studio.revisions,studio.submissions,studio.audit TO ump_studio;
GRANT UPDATE (current_revision,title,updated_at) ON studio.drafts TO ump_studio;
GRANT USAGE ON SEQUENCE studio.audit_sequence_seq TO ump_studio;
