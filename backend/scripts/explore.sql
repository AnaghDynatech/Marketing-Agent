-- Quick look around the Marketing Agent database.
-- Run with:  Get-Content scripts\explore.sql | powershell -File .\scripts\open_psql.ps1
-- (from the backend/ folder), or open an interactive shell with open_psql.ps1
-- and run: \i scripts/explore.sql

-- 1. All 17 tables
\dt

-- 2. Row count per table, so you can see what's actually populated
SELECT 'users' AS table_name, COUNT(*) FROM users
UNION ALL SELECT 'industries', COUNT(*) FROM industries
UNION ALL SELECT 'platforms', COUNT(*) FROM platforms
UNION ALL SELECT 'platform_accounts', COUNT(*) FROM platform_accounts
UNION ALL SELECT 'sources', COUNT(*) FROM sources
UNION ALL SELECT 'source_items', COUNT(*) FROM source_items
UNION ALL SELECT 'video_transcripts', COUNT(*) FROM video_transcripts
UNION ALL SELECT 'research_runs', COUNT(*) FROM research_runs
UNION ALL SELECT 'topics', COUNT(*) FROM topics
UNION ALL SELECT 'posts', COUNT(*) FROM posts
UNION ALL SELECT 'post_platforms', COUNT(*) FROM post_platforms
UNION ALL SELECT 'post_versions', COUNT(*) FROM post_versions
UNION ALL SELECT 'assets', COUNT(*) FROM assets
UNION ALL SELECT 'jobs', COUNT(*) FROM jobs
UNION ALL SELECT 'post_attempts', COUNT(*) FROM post_attempts
UNION ALL SELECT 'notifications', COUNT(*) FROM notifications
UNION ALL SELECT 'audit_log', COUNT(*) FROM audit_log
ORDER BY table_name;

-- 3. Reference data
SELECT * FROM industries;
SELECT * FROM platforms;

-- 4. Sources imported from the xlsx
SELECT id, source_type, category, url, auto_fetchable FROM sources ORDER BY source_type, category;

-- 5. Research runs (append-only: a day can have several, one per refresh)
SELECT id, industry_id, ist_date, status, candidate_count, warnings
FROM research_runs
ORDER BY id DESC;

-- 6. Topics from the most recent research run
SELECT rank, topic_name, caption, score, source_type, source_link
FROM topics
WHERE research_run_id = (SELECT MAX(id) FROM research_runs)
ORDER BY rank;

-- 7. Fetch log (every item ever pulled from a source)
SELECT id, source_id, title, url, published_at, fetched_at
FROM source_items
ORDER BY fetched_at DESC
LIMIT 20;

-- 7b. Video transcripts (permanent cache, keyed by video url)
SELECT video_id, has_transcript, transcript_language, duration_seconds,
       LENGTH(transcript_text) AS transcript_chars, fetched_at
FROM video_transcripts
ORDER BY fetched_at DESC
LIMIT 20;

-- 8. Recent jobs and audit trail
SELECT id, job_type, industry_id, status, tries, created_at FROM jobs ORDER BY id DESC LIMIT 20;
SELECT id, action, entity_type, entity_id, details, created_at FROM audit_log ORDER BY id DESC LIMIT 20;
