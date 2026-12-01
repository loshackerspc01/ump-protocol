CREATE SCHEMA cognitive;

CREATE TABLE cognitive.requests (
    id uuid PRIMARY KEY,
    owner text NOT NULL,
    session_id uuid NOT NULL,
    correlation_id uuid NOT NULL,
    fingerprint text NOT NULL,
    document jsonb,
    budget jsonb NOT NULL,
    meter jsonb NOT NULL,
    state text NOT NULL,
    deadline timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    next_tick timestamptz NOT NULL DEFAULT now(),
    lease uuid,
    lease_until timestamptz,
    cancel_requested boolean NOT NULL DEFAULT false,
    objective jsonb,
    decision jsonb,
    model jsonb,
    plan jsonb,
    plan_signature jsonb,
    evaluation jsonb,
    evidence jsonb NOT NULL DEFAULT '[]',
    response jsonb,
    approval jsonb,
    revision integer NOT NULL DEFAULT 0,
    reused boolean NOT NULL DEFAULT false
);
CREATE INDEX cognitive_requests_queue ON cognitive.requests (next_tick);
CREATE INDEX cognitive_requests_scope ON cognitive.requests (owner, session_id);

CREATE TABLE cognitive.plans (
    request_id uuid NOT NULL REFERENCES cognitive.requests ON DELETE CASCADE,
    revision integer NOT NULL,
    workflow_id uuid NOT NULL UNIQUE,
    plan_id uuid NOT NULL,
    signature jsonb NOT NULL,
    PRIMARY KEY (request_id, revision)
);

CREATE TABLE cognitive.events (
    sequence bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner text NOT NULL,
    request_id uuid REFERENCES cognitive.requests ON DELETE CASCADE,
    envelope jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX cognitive_events_scope ON cognitive.events (owner, request_id, sequence);

CREATE TABLE cognitive.documents (
    id uuid PRIMARY KEY,
    owner text NOT NULL,
    title text NOT NULL,
    sensitivity text NOT NULL,
    hash text NOT NULL,
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX cognitive_documents_owner ON cognitive.documents (owner, expires_at);
CREATE TABLE cognitive.chunks (
    document_id uuid NOT NULL REFERENCES cognitive.documents ON DELETE CASCADE,
    position integer NOT NULL,
    content text NOT NULL,
    hash text NOT NULL,
    embedding real[] NOT NULL,
    PRIMARY KEY (document_id, position)
);

CREATE TABLE cognitive.memories (
    id uuid PRIMARY KEY,
    owner text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('fact','preference','episodic','procedure')),
    body jsonb NOT NULL,
    version integer NOT NULL DEFAULT 1,
    sensitivity text NOT NULL,
    source text NOT NULL,
    confidence real NOT NULL,
    evidence_reference text,
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX cognitive_memories_scope ON cognitive.memories (owner, kind, expires_at);

-- Existing dispatcher can relay only sanitized cognitive metadata supplied here.
CREATE FUNCTION cognitive.relay(p_message_id uuid, kind text, document jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    IF kind !~ '^(cognitive|memory|knowledge|procedure)\.[a-z_]{1,32}$'
       OR document->>'message_type' IS DISTINCT FROM kind
       OR document->>'source_service' IS DISTINCT FROM 'cognitive'
       OR document->>'message_id' IS DISTINCT FROM p_message_id::text
       OR pg_column_size(document) > 4096
       OR (document - ARRAY['protocol_version','schema_version','message_type','message_id','correlation_id',
                            'source_service','timestamp','request_id','session_id','workflow_id','plan_id','payload']) <> '{}'::jsonb
       OR ((document->'payload') - ARRAY['state','reason']) <> '{}'::jsonb
       OR coalesce(document#>>'{payload,state}', '') !~ '^[a-z0-9_-]{1,64}$'
       OR coalesce(document#>>'{payload,reason}', 'none') !~ '^[a-z0-9_-]{1,64}$'
    THEN
        RAISE EXCEPTION 'Invalid cognitive audit event';
    END IF;
    INSERT INTO distributed.outbox(message_id, subject, body)
    VALUES (p_message_id, 'ump.event.cognitive.' || kind, document);
END;
$$;
REVOKE ALL ON FUNCTION cognitive.relay(uuid,text,jsonb) FROM PUBLIC;
GRANT USAGE ON SCHEMA cognitive TO ump_cognitive;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA cognitive TO ump_cognitive;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA cognitive TO ump_cognitive;
GRANT EXECUTE ON FUNCTION cognitive.relay(uuid,text,jsonb) TO ump_cognitive;
