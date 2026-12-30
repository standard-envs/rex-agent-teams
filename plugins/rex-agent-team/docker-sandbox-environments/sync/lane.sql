-- Runs in a lane's Postgres: every row that is new or changed since the Mac's last copy, one per line, as table, key, row.
-- :have is the oldest transaction that was still open at that copy. A row's number would not do: rows can be saved out of order.
-- A lane from an image built before the sessions or grades table has none, and copies the rest.
select case when to_regclass('sessions') is null then '' else
    'union all select ''sessions'', team || ''/'' || seat || ''/'' || session_id, xmin, to_jsonb(t) from sessions t' end as sessions,
    case when to_regclass('grades') is null then '' else
    'union all select ''grades'', team || ''/'' || ticket, xmin, to_jsonb(t) from grades t' end as grades \gset
copy (
    with rows (tbl, key, saved_by, row) as (
        select 'runs', id, xmin, to_jsonb(t) from runs t
        union all select 'seats', team || '/' || tab, xmin, to_jsonb(t) from seats t
        union all select 'notes', team || '/' || key, xmin, to_jsonb(t) from notes t
        union all select 'events', n::text, xmin, to_jsonb(t) from events t
        union all select 'ledger', n::text, xmin, to_jsonb(t) from ledger t
        union all select 'messages', n::text, xmin, to_jsonb(t) from messages t
        union all select 'logbook', n::text, xmin, to_jsonb(t) from logbook t
        union all select 'comments', n::text, xmin, to_jsonb(t) from comments t
        :sessions
        :grades
    )
    select tbl, key, row from rows where saved_by::text::bigint >= :'have'::bigint
    union all select 'end', pg_snapshot_xmin(pg_current_snapshot())::text, '{}'
) to stdout;
