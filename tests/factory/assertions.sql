DO $$
BEGIN
    IF (SELECT count(*) FROM factory.deployments WHERE state IN ('REVOKED','RETIRED')) <> 2
        OR (SELECT count(DISTINCT image_digest) FROM factory.deployments) <> 2
        OR (SELECT count(*) FROM factory.validations WHERE passed AND report->'security'->'sbom' IS NOT NULL) <> 2
        OR NOT EXISTS (SELECT FROM factory.builds WHERE attempts = 2 AND state='BUILT')
        OR EXISTS (SELECT FROM factory.active_bindings)
        OR NOT EXISTS (SELECT FROM distributed.outbox WHERE subject = 'ump.event.factory.deployment.rolled_back')
        OR NOT EXISTS (SELECT FROM distributed.outbox WHERE subject = 'ump.event.factory.service.revoked')
        OR NOT EXISTS (SELECT FROM distributed.outbox WHERE subject = 'ump.event.factory.capability.available' AND sent_at IS NOT NULL) THEN
        RAISE EXCEPTION 'Factory did not persist expected image, deployment, retirement, or audit evidence';
    END IF;
    IF has_table_privilege('ump_factory','factory.approvals','INSERT')
        OR has_table_privilege('ump_builder','factory.validations','INSERT')
        OR has_table_privilege('ump_validator','factory.deployments','INSERT')
        OR has_table_privilege('ump_policy','factory.deployments','INSERT')
        OR has_table_privilege('ump_controller','factory.approvals','INSERT') THEN
        RAISE EXCEPTION 'Factory database role can impersonate a different authority';
    END IF;
    IF EXISTS (
        SELECT FROM factory.deployments d LEFT JOIN factory.approvals a ON d.request_id=a.request_id
        WHERE a.granted IS DISTINCT FROM TRUE OR a.decision->>'image_digest' IS DISTINCT FROM d.image_digest
    ) THEN
        RAISE EXCEPTION 'Deployment is not bound to the exact approved image';
    END IF;
END
$$;
