DO $$
BEGIN
    IF has_table_privilege('ump_studio', 'distributed.workflows', 'INSERT')
       OR has_table_privilege('ump_studio', 'factory.approvals', 'INSERT')
       OR has_table_privilege('ump_studio', 'artifact.objects', 'SELECT') THEN
        RAISE EXCEPTION 'Studio database grants exceed its authority';
    END IF;
    IF NOT EXISTS (SELECT FROM studio.audit WHERE operation='factory.approval_granted' AND actor='approver-a')
       OR NOT EXISTS (SELECT FROM factory.approvals WHERE granted)
       OR NOT EXISTS (SELECT FROM studio.services WHERE service_id='stats-v1' AND image_digest IS NOT NULL) THEN
        RAISE EXCEPTION 'Factory evidence, registration or Studio audit missing';
    END IF;
    IF NOT EXISTS (
        SELECT FROM studio.submissions s JOIN distributed.workflows w ON w.id=s.id
        JOIN studio.drafts d ON d.id=s.draft_id
        WHERE w.status='COMPLETED' AND d.owner=w.owner
    ) THEN
        RAISE EXCEPTION 'No completed execution linked to a durable Studio revision';
    END IF;
END $$;
