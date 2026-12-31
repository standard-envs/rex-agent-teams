-- The Mac's copy of every lane's record; safe to run again. A lane is its VM's id, which Docker never
-- uses twice: names come back, and each lane numbers its own runs and messages from the start.
create table if not exists lane (
    vm text primary key,
    name text not null,
    first timestamptz not null default now(),
    copied timestamptz not null default now()  -- the last full copy
);
alter table lane add column if not exists seen bigint not null default 0;  -- what lane.sql starts from at the next copy
-- Each seat's CLI sessions, oldest first, as {"orchestrator": ["<id>"], "agent3": ["<id>", "<id after a /clear>"]}:
-- the saved session logs that are that seat's. mac.sql sets it from the copied rows at every copy.
alter table lane add column if not exists agents jsonb not null default '{}';
create table if not exists record (
    vm text not null,
    tbl text not null,   -- the lane's table
    key text not null,   -- the row's key in it
    row jsonb not null,  -- the row itself
    copied timestamptz not null default now(),
    primary key (vm, tbl, key)
);
-- For reading. vm tells apart two lanes that had one name. A lane starts with the board's history from the
-- last lane of its name (carry-out.sql), so the newest lane of a name holds all of it, and the rows it carried
-- are under each lane that had them: join `newest` on (lane, vm) to read each once.
create or replace view newest as
    select distinct on (name) name as lane, vm from lane order by name, first desc;
create or replace view messages as
    select l.name as lane, r.vm, (r.key)::bigint as n, r.row->'body'->>'utc' as utc, r.row->'body'->>'from' as sender,
           r.row->'body'->>'to' as seat, r.row->'body'->>'text' as text
    from record r join lane l using (vm) where r.tbl = 'messages';
create or replace view logbook as
    select l.name as lane, r.vm, (r.key)::bigint as n, r.row->>'ts' as ts, r.row->>'seat' as seat,
           r.row->>'event' as event, r.row->>'detail' as detail, r.row->>'pr' as pr
    from record r join lane l using (vm) where r.tbl = 'logbook';
create or replace view comments as
    select l.name as lane, r.vm, (r.key)::bigint as n, r.row->>'ts' as ts, r.row->>'by' as by,
           r.row->>'ticket' as ticket, r.row->>'body' as body
    from record r join lane l using (vm) where r.tbl = 'comments';
create or replace view events as
    select l.name as lane, r.vm, (r.key)::bigint as n, r.row->'body' as body
    from record r join lane l using (vm) where r.tbl = 'events';
-- What each agent's work on each ticket was worth, from the newest copy of the ticket's row: carried rows are under
-- every lane that had them. An entry the agent was graded again after is left out, and so is another team's: one that a
-- lane's agents started to try the plugin. A row that is not a list of points is left out too, so that one lane's cannot
-- keep every lane's from being added up. A ticket counts once its orchestrator has graded an attempt at it: a lane also
-- writes a row for a ticket of an earlier run that it only noted something on, with points and no words.
create index if not exists record_grades on record (tbl) where tbl in ('grades', 'notes');
create or replace view grades as
    select t.lane, t.ticket, t.updated_at, e.entry->>'model' as model, e.entry,
        -- By ticket: an attempt that was dropped names no PR, and the seat that took over opened one.
        jsonb_path_exists(t.results, '$[*].pr ? (@ != null)') as with_pr
    from (select distinct on (row->>'team', row->>'ticket') row->>'team' as lane, row->>'ticket' as ticket,
              (row->>'updated_at')::timestamptz as updated_at, row->'results' as results
          from record join lane using (vm) where tbl = 'grades' and row->>'team' = name
          order by row->>'team', row->>'ticket', (row->>'updated_at')::timestamptz desc) t,
        jsonb_array_elements(case jsonb_typeof(t.results) when 'array' then t.results else '[]' end) as e (entry)
    where not e.entry ? 'replaced' and jsonb_typeof(e.entry->'points') = 'number'
        and jsonb_path_exists(t.results, '$[*].graded_at ? (@ != null)');
-- Every lane's grades by model, worked out again by mac.sql when a copy brings one, and sent to each lane by ./lane follow.
-- The same table as in a lane (schema/006-grades.sql). An orchestrator's own deductions are not its model's work.
create table if not exists master_grades (
    model text primary key,
    tickets int not null,
    average numeric not null,  -- in points: 4 is an A
    good_at text,  -- what each run said, one per line, the newest first
    bad_at text,
    metrics jsonb not null,
    results jsonb not null,
    updated_at timestamptz not null default now()
);
create or replace function update_master() returns void as $$
begin
    lock table master_grades in exclusive mode;  -- of two lanes copied at once, the second counts the first's too
    delete from master_grades m where not exists (
        select from grades g where g.model = m.model and g.entry->>'agent' <> 'orchestrator');
    insert into master_grades as m
    with said as (
        select what, model, string_agg(format('%s, %s: %s', lane, to_char(ts, 'YYYY-MM-DD'), text), E'\n' order by ts desc, lane) as text
        from (
            -- A lane starts with the notes of the last one of its name, so one note is under both.
            select distinct name as lane, split_part(row->>'key', ':', 1) as what,
                substring(row->>'key' from ':([^ ]+)') as model, (row->>'ts')::timestamptz as ts, row->>'value' as text
            from record join lane using (vm) where tbl = 'notes' and row->>'key' ~ '^(good|bad)_at:' and row->>'team' = name
        ) n group by what, model
    )
    select g.model, count(distinct (g.lane, g.ticket)), round(avg((g.entry->>'points')::numeric), 2),
        (select text from said where what = 'good_at' and said.model = g.model),
        (select text from said where what = 'bad_at' and said.model = g.model),
        jsonb_build_object(
            'fix_rounds', sum((g.entry->>'fix_rounds')::int), 'followups', sum((g.entry->>'followups')::int),
            'regressions', sum((g.entry->>'regressions')::int), 'mistakes', sum((g.entry->>'mistakes')::int),
            -- Apart, as work with no PR has no review rounds to lose points on.
            'prs', count(*) filter (where g.with_pr), 'pr_average', round(avg((g.entry->>'points')::numeric) filter (where g.with_pr), 2),
            'others', count(*) filter (where not g.with_pr), 'other_average', round(avg((g.entry->>'points')::numeric) filter (where not g.with_pr), 2),
            'median_minutes', round(percentile_cont(0.5) within group (order by (g.entry->>'minutes')::float))),
        jsonb_agg(g.entry || jsonb_build_object('lane', g.lane, 'ticket', g.ticket) order by g.updated_at desc, g.lane, g.ticket),
        clock_timestamp()
    from grades g where g.entry->>'agent' <> 'orchestrator' group by g.model
    on conflict (model) do update set tickets = excluded.tickets, average = excluded.average, good_at = excluded.good_at,
        bad_at = excluded.bad_at, metrics = excluded.metrics, results = excluded.results, updated_at = excluded.updated_at
        where (m.good_at, m.bad_at, m.metrics, m.results) is distinct from
            (excluded.good_at, excluded.bad_at, excluded.metrics, excluded.results);
end;
$$ language plpgsql;
-- One row per saved run, written by end() once the run's folder is in place (and its logs converted), and a
-- notification on channel run_saved that wakes trace-to-skill to refine from it. The row is the record: a reader that
-- was not listening catches up from it. Matches trace-to-skill's sql/run_saved.sql.
create table if not exists saved (
    id bigserial primary key,
    vm text,
    lane text not null,
    folder text not null,
    saved_at timestamptz not null default now()
);
create index if not exists saved_saved_at on saved (saved_at);
create or replace function saved_notify() returns trigger as $$
begin
    perform pg_notify('run_saved', row_to_json(new)::text);
    return new;
end;
$$ language plpgsql;
create or replace trigger saved_notify after insert on saved for each row execute function saved_notify();
