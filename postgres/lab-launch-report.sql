\set ON_ERROR_STOP on
\pset pager off
\x on

\if :{?start_at}
\else
    \set start_at ''
\endif
\if :{?end_at}
\else
    \set end_at ''
\endif
\if :{?exclude_ids}
\else
    \set exclude_ids ''
\endif

BEGIN READ ONLY;

SELECT pg_is_in_recovery() AS primary_recovery
\gset
\if :primary_recovery
    DO $$ BEGIN RAISE EXCEPTION 'Run this report on PostgreSQL primary'; END; $$;
\endif

WITH bounds (start_at, end_at, timestamp_pattern) AS (
    VALUES (:'start_at', :'end_at',
        '^[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}([.][0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})$')
)
SELECT CASE
    WHEN start_at ~ timestamp_pattern AND end_at ~ timestamp_pattern
         AND pg_input_is_valid(start_at, 'timestamp with time zone')
         AND pg_input_is_valid(end_at, 'timestamp with time zone')
    THEN start_at::timestamptz < end_at::timestamptz
    ELSE false
END AS valid_window
FROM bounds
\gset
\if :valid_window
\else
    DO $$ BEGIN
        RAISE EXCEPTION 'Provide start_at and end_at in increasing order, with explicit UTC offsets (YYYY-MM-DDTHH:MM:SS+05:00)';
    END; $$;
\endif

SELECT (:'exclude_ids' = '' OR :'exclude_ids' ~ '^[1-9][0-9]*(,[1-9][0-9]*)*$')
       AND pg_input_is_valid('{' || :'exclude_ids' || '}', 'bigint[]') AS valid_exclusions
\gset
\if :valid_exclusions
\else
    DO $$ BEGIN
        RAISE EXCEPTION 'exclude_ids must be empty or a comma-separated list of positive bigint IDs';
    END; $$;
\endif

-- Review IDs privately for team members, tests, bots, and duplicate accounts.
-- Assign a single exclusion reason to each in-window account.
WITH account_checks AS (
    SELECT CASE
        WHEN role <> 'user' THEN 'non_user'
        WHEN NOT registered_via_site THEN 'not_site'
        WHEN NOT lab_target_audience THEN 'not_target'
        WHEN id = ANY (string_to_array(:'exclude_ids', ',')::bigint[]) THEN 'reviewed'
        ELSE 'eligible'
    END AS classification
    FROM users
    WHERE created_at >= :'start_at'::timestamptz
      AND created_at < :'end_at'::timestamptz
)
SELECT :'start_at' AS start_at_inclusive,
       :'end_at' AS end_at_exclusive,
       pg_is_in_recovery() AS primary_recovery,
       count(*) AS registrations_in_window,
       count(*) FILTER (WHERE classification = 'eligible') AS eligible_registrations,
       20 AS target,
       count(*) FILTER (WHERE classification <> 'eligible') AS excluded_total,
       count(*) FILTER (WHERE classification = 'non_user') AS excluded_non_user,
       count(*) FILTER (WHERE classification = 'not_site') AS excluded_not_via_site,
       count(*) FILTER (WHERE classification = 'not_target') AS excluded_outside_audience,
       count(*) FILTER (WHERE classification = 'reviewed') AS excluded_after_review
FROM account_checks;

ROLLBACK;
