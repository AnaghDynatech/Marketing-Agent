-- OPTIONAL, NOT RUN. The prompt system works WITHOUT this script: each prompt-system image already stores its
-- spec in audit_log (action 'image_prompt_spec', entity 'post_version', entity_id '<post>:<platform>:<version>')
-- and in a sidecar file next to the image (data/generated_images/<image>.prompt.json).
--
-- Run it only if you want the spec on the post_versions row itself (simpler queries, one place to look).
-- Plan:
--   1. Take a backup first:   pg_dump -Fc -t post_versions -t audit_log <db> > post_versions_before_prompt_spec.dump
--   2. Run this file once in a transaction (it is safe to run twice: IF NOT EXISTS).
--   3. Then add the two columns to PostVersion in app/db/models.py and fill them where _save_prompt_spec_audit
--      runs (app/routers/content.py) - a separate, small code change.
--   4. Optional backfill from audit_log (the UPDATE below), then check a few rows.
--   Rollback: ALTER TABLE post_versions DROP COLUMN IF EXISTS image_prompt_spec, DROP COLUMN IF EXISTS image_prompt_versions;

BEGIN;

ALTER TABLE post_versions ADD COLUMN IF NOT EXISTS image_prompt_spec JSONB NULL;
ALTER TABLE post_versions ADD COLUMN IF NOT EXISTS image_prompt_versions JSONB NULL;

-- Backfill: the latest spec recorded for each version (entity_id = post_id:platform_name:version_number).
UPDATE post_versions pv
SET image_prompt_spec = a.details -> 'spec',
    image_prompt_versions = a.details -> 'versions'
FROM (
    SELECT DISTINCT ON (entity_id) entity_id, details
    FROM audit_log
    WHERE action = 'image_prompt_spec' AND entity_type = 'post_version'
    ORDER BY entity_id, id DESC
) a
JOIN platforms p ON true
WHERE a.entity_id = pv.post_id || ':' || p.name || ':' || pv.version_number
  AND p.id = pv.platform_id
  AND pv.image_prompt_spec IS NULL;

COMMIT;
