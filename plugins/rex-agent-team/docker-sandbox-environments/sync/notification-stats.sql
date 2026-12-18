-- Only the newest copy of each board. Messages and events have independent sequences.
begin read only;
with history as (
    select dense_rank() over (order by lane, row->>'team', row->>'run_id') as run,
           tbl, key::bigint as n, row->'body' as b
    from newest join record using (vm)
    where tbl in ('messages', 'events') and (:'scope' = 'all' or lane = :'name')
), timed as (
    select *, b->>'from' as sender, b->>'to' as seat, b->>'text' as msg,
           max(b->>'by') filter (where tbl = 'events' and b->>'op' = 'started') over (partition by run) as boss,
           case when pg_input_is_valid(stamp, 'timestamptz') then stamp::timestamptz end as at
    from history cross join lateral (select coalesce(b->>'utc', b->>'ts') as stamp) s
), nudges as (
    select *, case when sender = 'checker' then 'checker'
                   when sender = 'pr-queue' then 'queue'
                   when msg like 'Minder counts:%' then 'count'
                   when msg like '% still has this running in %' then 'server'
                   when msg like '% is failing its checks at %' then 'trunk'
                   when msg like '%CLI ends on a model error%' then 'model'
                   when msg like 'Nothing new has reached the board for %' then 'idle'
                   when msg like 'Wrap up now:%' then 'wrap'
                   else 'unknown' end as kind
    from timed where tbl = 'messages' and sender in ('minder', 'checker', 'pr-queue')
), counts as (
    -- Checker warnings also go to workers. Their replies are not lead actions.
    select *, case when sender = 'checker' then coalesce(boss, 'orchestrator') else seat end as actor,
           kind = 'count' and lag(msg) over (partition by run, seat, kind order by n) = msg as repeated,
           regexp_split_to_array(msg, '[^A-Za-z0-9_-]+') as names
    from nudges
), matches as (
    select c.run, c.n, c.kind, c.repeated, c.at, min(a.at) as first_at,
           bool_or(a.n is not null and a.at is null) as untimed
    from counts c left join timed a on a.run = c.run and (a.at > c.at or a.at is null) and (
        (a.tbl = 'messages' and a.sender = c.actor and (a.msg like 'Your ticket is %' or a.seat = any(c.names)))
        or (a.tbl = 'events' and a.b->>'by' = c.actor and (
            (a.b->>'op' = 'reassign' and a.seat = any(c.names))
            or (a.b->>'id' <> '-' and a.b->>'id' = any(c.names)))))
    group by c.run, c.n, c.kind, c.repeated, c.at
), responses as (
    select *, case when at is null or (first_at is null and untimed) then 'missing'
                   when first_at is null then 'unmatched'
                   else ceil(extract(epoch from first_at - at))::text end as seconds
    from matches
)
select dense_rank() over (order by run), kind, seconds, count(*), count(*) filter (where repeated)
from responses group by run, kind, seconds order by 1, 2, 3;
commit;
