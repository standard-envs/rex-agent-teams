-- A carried board arrives with fresh copy times. As in downs.sql, count only this VM's newest run.
-- A helper can write an event or comment in that run before its first team action.
with current_rows as (
    select tbl, key, copied, row->>'run_id' as run_id, row->'body' as body,
           row->>'event' as log_event,
           row->>'detail' as log_detail,
           case when pg_input_is_valid(coalesce(row->>'n', key), 'bigint')
                then coalesce(row->>'n', key)::bigint else 0 end as log_n,
           case tbl when 'messages' then row->'body'->>'utc'
                    when 'events' then row->'body'->>'ts'
                    when 'seats' then row->>'last_seen'
                    when 'sessions' then row->>'started'
                    else row->>'ts' end as stamp,
           coalesce(row->'body'->>'by', row->>'by', case when tbl = 'messages' then row->'body'->>'from' end,
                    row->>'seat', row->>'tab', '')
               not in ('minder', 'checker', 'pr-queue', 'board') as active
    from record
    where vm = :'vm' and row->>'run_id' = (
        select r.key from record r where r.vm = :'vm' and r.tbl = 'runs'
        order by (r.row->>'started')::timestamptz desc limit 1)
), timed as (
    select *, case when pg_input_is_valid(stamp, 'timestamptz') then stamp::timestamptz end as source_time
    from current_rows
), activity as (
    -- mac.sql gives a batch one copy time. Events and messages have separate sequences and second precision.
    -- Treat ties as fresh work so a poke cannot hide a later action in the same second.
    select count(*) filter (where active and tbl in ('events', 'comments')) > 0 as started,
           max(array[copied, coalesce(source_time, 'infinity')]) filter (where active) as last_active,
           max(array[copied, coalesce(source_time, '-infinity')]) filter (where tbl = 'messages'
               and body->>'from' = 'minder' and body->>'text' like 'Nothing new has reached the board for%') as last_poke,
           exists (
               select 1 from (
                   select distinct on (log_detail) log_event
                   from timed
                   where tbl = 'logbook' and log_event in ('shutdown-requested', 'shutdown-canceled')
                   order by log_detail, coalesce(source_time, copied) desc, log_n desc
               ) latest
               where log_event = 'shutdown-requested'
           ) as shutting_down,
           max(run_id) as run_id
    from timed
)
select started, last_active[1], coalesce(last_poke > last_active, false) or shutting_down as poked_after, run_id from activity;
