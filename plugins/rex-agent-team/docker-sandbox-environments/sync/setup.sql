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
alter table lane add column if not exists shared boolean not null default false;  -- it writes its rows here itself (team.start)
-- A lane's rows are in one of two places, and `record` reads both as one. `record_copied` has those brought from a lane
-- that keeps its record in a Postgres of its own. The tables in schema `team` have those a lane writes here itself
-- (LANES_DATABASE_URL); they are the plugin's own (schema/), each row with the lane that wrote it last and when.
do $$ begin
    if (select relkind from pg_class where oid = to_regclass('public.record')) = 'r' then
        alter table public.record rename to record_copied;
    end if;
end $$;
create table if not exists record_copied (
    vm text not null,
    tbl text not null,   -- the lane's table
    key text not null,   -- the row's key in it
    row jsonb not null,  -- the row itself
    copied timestamptz not null default now(),
    primary key (vm, tbl, key)
);
create or replace function team.stamp() returns trigger as $$
begin
    new.vm := coalesce(nullif(current_setting('lanes.vm', true), ''), new.vm);
    new.copied := clock_timestamp();
    return new;
end;
$$ language plpgsql;
do $$
declare t text;
begin
    foreach t in array array['runs', 'seats', 'events', 'ledger', 'messages', 'logbook', 'notes', 'comments', 'sessions', 'grades'] loop
        execute format('alter table team.%I add column if not exists vm text, add column if not exists copied timestamptz', t);
        execute format('create index if not exists %I on team.%I (vm)', t || '_vm', t);
        execute format('create or replace trigger stamp before insert or update on team.%I for each row execute function team.stamp()', t);
    end loop;
end $$;
create or replace view public.record as
    select vm, tbl, key, row, copied from public.record_copied
    union all select vm, 'runs', id, to_jsonb(t) - '{vm,copied}'::text[], copied from team.runs t
    union all select vm, 'seats', team || '/' || tab, to_jsonb(t) - '{vm,copied}'::text[], copied from team.seats t
    union all select vm, 'notes', team || '/' || key, to_jsonb(t) - '{vm,copied}'::text[], copied from team.notes t
    union all select vm, 'events', n::text, to_jsonb(t) - '{vm,copied}'::text[], copied from team.events t
    union all select vm, 'ledger', n::text, to_jsonb(t) - '{vm,copied}'::text[], copied from team.ledger t
    union all select vm, 'messages', n::text, to_jsonb(t) - '{vm,copied}'::text[], copied from team.messages t
    union all select vm, 'logbook', n::text, to_jsonb(t) - '{vm,copied}'::text[], copied from team.logbook t
    union all select vm, 'comments', n::text, to_jsonb(t) - '{vm,copied}'::text[], copied from team.comments t
    union all select vm, 'sessions', team || '/' || seat || '/' || session_id, to_jsonb(t) - '{vm,copied}'::text[], copied from team.sessions t
    union all select vm, 'grades', team || '/' || ticket, to_jsonb(t) - '{vm,copied}'::text[], copied from team.grades t;
-- A lane says it is here before its team starts. Where the last lane of its name had its own Postgres, the board goes on
-- from the copy of it (as carry-out.sql does for Docker lanes): each of its runs that is not here yet, numbered anew. The
-- next lane of the same name would replace the last one's seats and the note that it ended, so those go with the copied
-- rows first, where they stay that lane's.
create or replace function team.start(lane_vm text, lane_name text) returns void as $$
declare
    last public.lane;
    ids jsonb;  -- each run to bring over, and its id here: one that another team has too gets this team's name
    t text;
    cols text;
begin
    perform pg_advisory_xact_lock(hashtext('team.start ' || lane_name));  -- of two at once, the second finds the first's board
    if not exists (select from public.lane where vm = lane_vm and shared) then
        select l.* into last from public.lane l where l.name = lane_name and l.vm <> lane_vm
            and exists (select from public.record r where r.vm = l.vm and r.tbl = 'runs' and r.row->>'team' = lane_name)
            order by l.first desc limit 1;
    end if;
    insert into public.lane (vm, name, shared) values (lane_vm, lane_name, true) on conflict (vm) do update set copied = now(), shared = true;
    if not last.shared then
        select coalesce(jsonb_object_agg(id, case when exists (select from team.runs h where h.id = r.id) then r.id || '-' || lane_name else r.id end), '{}')
            into ids from (select row->>'id' as id from public.record_copied where vm = last.vm and tbl = 'runs' and row->>'team' = lane_name) r
            where not exists (select from team.runs h where h.team = lane_name and h.id in (r.id, r.id || '-' || lane_name));
        insert into team.runs (id, team, started, scratch, roster)
            select ids->>r.id, r.team, r.started, r.scratch, r.roster
            from public.record_copied c, jsonb_populate_record(null::team.runs, c.row) r
            where c.vm = last.vm and c.tbl = 'runs' and r.team = lane_name and ids ? r.id;
        foreach t in array array['events', 'ledger', 'messages', 'logbook', 'comments'] loop
            select string_agg(quote_ident(attname), ', ') into cols from pg_attribute
                where attrelid = ('team.' || t)::regclass and attnum > 0 and not attisdropped and attname not in ('n', 'run_id', 'vm', 'copied');
            execute format('insert into team.%1$I (run_id, %2$s) select $1->>r.run_id, %2$s
                from public.record_copied c, jsonb_populate_record(null::team.%1$I, c.row - ''{vm,copied}''::text[]) r
                where c.vm = $2 and c.tbl = %1$L and r.team = $3 and $1 ? r.run_id order by r.n', t, cols) using ids, last.vm, lane_name;
        end loop;
        insert into team.grades as h (team, ticket, run_id, results, updated_at)
            select r.team, r.ticket, (select id from team.runs where id = coalesce(ids->>r.run_id, r.run_id)), r.results, r.updated_at
            from public.record_copied c, jsonb_populate_record(null::team.grades, c.row) r
            where c.vm = last.vm and c.tbl = 'grades' and r.team = lane_name
            on conflict (team, ticket) do update set run_id = excluded.run_id, results = excluded.results, updated_at = excluded.updated_at
                where h.updated_at < excluded.updated_at;
        insert into team.notes as h (team, key, value, by, ts)
            select r.team, r.key, r.value, r.by, r.ts
            from public.record_copied c, jsonb_populate_record(null::team.notes, c.row) r
            where c.vm = last.vm and c.tbl = 'notes' and r.team = lane_name and r.key <> 'lane-done'
            on conflict (team, key) do update set value = excluded.value, by = excluded.by, ts = excluded.ts where h.ts < excluded.ts;
    end if;
    with gone as (delete from team.seats where team = lane_name and vm <> lane_vm returning *)
    insert into public.record_copied (vm, tbl, key, row, copied)
        select vm, 'seats', team || '/' || tab, to_jsonb(gone) - '{vm,copied}'::text[], copied from gone
        on conflict (vm, tbl, key) do update set row = excluded.row, copied = excluded.copied;
    with gone as (delete from team.notes where team = lane_name and key = 'lane-done' and vm <> lane_vm returning *)
    insert into public.record_copied (vm, tbl, key, row, copied)
        select vm, 'notes', team || '/' || key, to_jsonb(gone) - '{vm,copied}'::text[], copied from gone
        on conflict (vm, tbl, key) do update set row = excluded.row, copied = excluded.copied;
end;
$$ language plpgsql security definer set search_path = public, pg_temp;
-- For reading. vm tells apart two lanes that had one name. A lane starts with the board's history from the
-- last lane of its name (carry-out.sql, team.start), so the newest lane of a name holds all of it, and the rows it carried
-- are under each lane that had them: join `newest` on (lane, vm) to read each once. Lanes of one name that write here
-- themselves have one board, each row under the lane that wrote it, so `newest` has them all.
create or replace view newest as
    select l.name as lane, l.vm from lane l
        join (select distinct on (name) name, vm, shared from lane order by name, first desc) last using (name)
        where l.vm = last.vm or (l.shared and last.shared);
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
create index if not exists record_grades on record_copied (tbl) where tbl in ('grades', 'notes');
create or replace view grades as
    select t.lane, t.ticket, t.updated_at, e.entry->>'model' as model,
        -- A plan that is all an attempt was graded for is the piece of work itself.
        case when jsonb_typeof(e.entry->'points') = 'number' or jsonb_typeof(e.entry->'plan') is distinct from 'object' then e.entry
            else (e.entry - '{plan,means}'::text[]) || ((e.entry->'plan') - 'why')
            || jsonb_build_object('parts', jsonb_build_array(e.entry->'plan' || '{"part": "plan"}')) end as entry,
        -- By ticket: an attempt that was dropped names no PR, and the seat that took over opened one.
        jsonb_path_exists(t.results, '$[*].pr ? (@ != null)') as with_pr,
        -- An entry from an older lane does not say its run: then it is the one that saved the ticket's grades last.
        coalesce(e.entry->>'run', t.run_id) as run_id
    from (select distinct on (row->>'team', row->>'ticket') row->>'team' as lane, row->>'ticket' as ticket, row->>'run_id' as run_id,
              (row->>'updated_at')::timestamptz as updated_at, row->'results' as results
          from record join lane using (vm) where tbl = 'grades' and row->>'team' = name
          order by row->>'team', row->>'ticket', (row->>'updated_at')::timestamptz desc) t,
        jsonb_array_elements(case jsonb_typeof(t.results) when 'array' then t.results else '[]' end) as e (entry)
    where not e.entry ? 'replaced' and jsonb_path_exists(t.results, '$[*].graded_at ? (@ != null)');
-- Which type of work a name stands for, where a grade did not say the type itself. An orchestrator says it with
-- `board work <name> --into <type>`. A row with a lane and a ticket is for that one grade, whatever it said, and a row may
-- say what its type covers. update_master reads it each time, so the grades given before move too.
create table if not exists work_names (
    name text not null default '',  -- in small letters, as work_type writes it
    lane text not null default '',
    ticket text not null default '',
    work text not null,
    means text,
    said_at timestamptz not null default now(),
    primary key (name, lane, ticket)
);
create or replace function work_type(said text, of_lane text, of_ticket text) returns text as $$
    with recursive walk (type, said_at, n) as (  -- a type that was put into another may have had names of its own
        select coalesce((select w.work from work_names w where w.lane = of_lane and w.ticket = of_ticket),
            nullif(lower(btrim(regexp_replace(said, '\s+', ' ', 'g'))), '')), null::timestamptz, 0
        union all
        select w.work, w.said_at, walk.n + 1 from walk join work_names w on w.name = walk.type and w.lane = '' and w.ticket = ''
    ) cycle type set again using path
    select coalesce(  -- names put into each other, two or more: the newest that was said stands for them all
        (select w.type from walk w join walk was on not was.again join walk r on r.again and r.type = was.type
            where w.n > was.n order by w.said_at desc, w.type limit 1),
        (select type from walk order by n desc limit 1));
$$ language sql stable;
-- The person's own grade of work any lane did, given on a master board: of one piece of it, or with no ticket of a whole
-- run. It reaches here as a note of the lane whose board they were on, and update_master keeps the newest. One with no
-- points was taken back.
create table if not exists rated (
    lane text not null,
    run text not null,
    ticket text not null default '',
    attempt int not null default 0,
    points numeric,
    why text not null default '',
    said_at timestamptz not null default now(),
    primary key (lane, run, ticket, attempt)
);
-- Every lane's grades by model, worked out again by mac.sql when a copy brings one, and sent to each lane by ./lane follow.
-- The same table as in a lane (schema/006-grades.sql, 007). An orchestrator's own deductions are not its model's work.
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
alter table master_grades add column if not exists work jsonb;  -- {work, means, pieces, average} for each type of work
create or replace function update_master() returns void as $$
begin
    lock table master_grades in exclusive mode;  -- of two lanes copied at once, the second counts the first's too
    insert into work_names as n (name, work, said_at)  -- 1 is the first column, in distinct on as in order by
    select distinct on (1) substring(r.row->>'key' from '^work:[^:]*:(.*)$'), r.row->>'value', (r.row->>'ts')::timestamptz
    from record r join lane l using (vm) where r.tbl = 'notes' and r.row->>'key' like 'work:%' and r.row->>'team' = l.name
    order by 1, (r.row->>'ts')::timestamptz desc
    on conflict (name, lane, ticket) do update set work = excluded.work, said_at = excluded.said_at where n.said_at < excluded.said_at;
    insert into rated as n (lane, run, ticket, attempt, points, why, said_at)
    select distinct on (1, 2, 3, 4) v->>'lane', v->>'run', v->>'ticket', (v->>'attempt')::int, (v->>'points')::numeric, v->>'why', ts
    from (select r.row->'value' as v, (r.row->>'ts')::timestamptz as ts
        from record r join lane l using (vm) where r.tbl = 'notes' and r.row->>'key' like 'rated:%' and r.row->>'team' = l.name) s
    order by 1, 2, 3, 4, ts desc
    on conflict (lane, run, ticket, attempt) do update set points = excluded.points, why = excluded.why, said_at = excluded.said_at
        where n.said_at < excluded.said_at;
    with said_of as (
        select g.*, work_type(g.entry->>'work', g.lane, g.ticket) as work, work_type(g.entry->'plan'->>'work', null, null) as plan_work,
            -- Before parts had letters, work with no PR was an A nobody gave: it is shown, and not counted.
            not ((g.entry->>'points')::numeric is not distinct from 4 and g.entry->>'pr' is null and g.entry->'deductions' = '[]'
                and coalesce(g.entry->'parts', '[]') = '[]') as counted
        from grades g where g.entry->>'agent' <> 'orchestrator'
    ), graded as materialized (  -- the person's own grade is half of the total, and all of it where nobody else gave one
        select s.*, own.rated, own.person, round(coalesce((lead + own.points) / 2, lead, own.points), 2) as total,
            round(coalesce((plan + own.of_run) / 2, plan), 2) as plan_total  -- a grade of one piece is not one of its plan
        from said_of s cross join lateral (
            select case when s.counted then (s.entry->>'points')::numeric end as lead, (s.entry->'plan'->>'points')::numeric as plan) l
        cross join lateral (  -- their last word on the piece and on its run, a grade taken back too: the newest with points counts
            select coalesce(jsonb_agg(said order by said_at), '[]') as rated,
                (array_agg(said order by said_at desc) filter (where points is not null))[1] as person,
                (array_agg(points order by said_at desc) filter (where points is not null))[1] as points,
                max(points) filter (where ticket = '') as of_run
            from (select *, jsonb_build_object('ticket', ticket, 'points', points, 'why', why, 'said_at', said_at) as said from rated) r
            where r.lane = s.lane and r.run = s.run_id
                and (r.ticket = '' or r.ticket = s.ticket and r.attempt = (s.entry->>'attempt')::int)) own
    ), pieces as (
        select model, work, total as points from graded where total is not null and work is not null
        union all  -- a plan is a piece of work of its own (PLANNING in board.py)
        select model, plan_work, plan_total from graded where plan_work is not null
    ), means as (  -- what the newest grade that named the type said of it, or else one that named what was put into it
        select distinct on (work) work, means from (
            select work, entry->>'means' as means, updated_at as ts, lower(btrim(regexp_replace(entry->>'work', '\s+', ' ', 'g'))) as name
            from graded where entry->>'means' is not null
            union all select work_type(n.work, null, null), n.means, '-infinity', n.work from work_names n where n.means is not null
            union all select work_type('planning', null, null), 'the plan a seat wrote, apart from what it built from it', '-infinity', 'planning'
        ) s order by work, name = work desc, ts desc
    ), types as (
        select model, jsonb_agg(jsonb_build_object('work', work, 'means', means, 'pieces', n, 'average', average) order by n desc, work) as work
        from (select model, work, count(*) as n, round(avg(points), 2) as average from pieces group by model, work) p
        left join means using (work) group by model
    ), said as (
        select what, model, string_agg(format('%s, %s: %s', lane, to_char(ts, 'YYYY-MM-DD'), text), E'\n' order by ts desc, lane) as text
        from (
            -- A lane starts with the notes of the last one of its name, so one note is under both.
            select distinct name as lane, split_part(row->>'key', ':', 1) as what,
                substring(row->>'key' from ':([^ ]+)') as model, (row->>'ts')::timestamptz as ts, row->>'value' as text
            from record join lane using (vm) where tbl = 'notes' and row->>'key' ~ '^(good|bad)_at:' and row->>'team' = name
        ) n group by what, model
    ), summed as (
    select g.model, count(distinct (g.lane, g.ticket)) filter (where total is not null) as tickets,
        round(avg(total), 2) as average,
        (select text from said where what = 'good_at' and said.model = g.model) as good_at,
        (select text from said where what = 'bad_at' and said.model = g.model) as bad_at,
        jsonb_build_object(  -- rounds, mistakes and minutes are of all the work a model did, with a grade or without
            'fix_rounds', sum((g.entry->>'fix_rounds')::int), 'followups', sum((g.entry->>'followups')::int),
            'regressions', sum((g.entry->>'regressions')::int), 'mistakes', sum((g.entry->>'mistakes')::int),
            -- Apart, as work with no PR has no review rounds to lose points on.
            'prs', count(total) filter (where g.with_pr), 'pr_average', round(avg(total) filter (where g.with_pr), 2),
            'others', count(total) filter (where not g.with_pr), 'other_average', round(avg(total) filter (where not g.with_pr), 2),
            'median_minutes', round(percentile_cont(0.5) within group (order by (g.entry->>'minutes')::float))) as metrics,
        jsonb_agg(g.entry || jsonb_build_object('lane', g.lane, 'run', g.run_id, 'ticket', g.ticket, 'work', g.work, 'total', g.total,
                'person', g.person, 'rated', g.rated)
            || case when counted then '{}' else '{"counted": false}' end::jsonb
            || case when plan_work is null then '{}' else jsonb_build_object('plan', g.entry->'plan' || jsonb_build_object('work', plan_work, 'total', plan_total)) end
            order by g.updated_at desc, g.lane, g.ticket) as results
    from graded g group by g.model having count(total) > 0  -- a lane's master_grades takes no model without an average
    ), gone as (
        delete from master_grades m where not exists (select from summed where summed.model = m.model)
    )
    insert into master_grades as m (model, tickets, average, good_at, bad_at, metrics, results, updated_at, work)
    select s.*, clock_timestamp(), types.work from summed s left join types using (model)
    on conflict (model) do update set tickets = excluded.tickets, average = excluded.average, good_at = excluded.good_at,
        bad_at = excluded.bad_at, metrics = excluded.metrics, results = excluded.results, updated_at = excluded.updated_at, work = excluded.work
        where (m.good_at, m.bad_at, m.metrics, m.results, m.work) is distinct from
            (excluded.good_at, excluded.bad_at, excluded.metrics, excluded.results, excluded.work);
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
-- What mac.sql does after each copy, for the rows a lane writes here itself: each seat's sessions, and the grades added up.
create or replace function team.sessions_of() returns trigger as $$
begin
    perform from public.lane where vm = new.vm for update;  -- of two seats that start at once, the second lists the first's too
    update public.lane set agents = coalesce((
        select jsonb_object_agg(seat, ids) from (
            select seat, jsonb_agg(session_id order by started, session_id) as ids from team.sessions where vm = new.vm group by 1) s), '{}')
        where vm = new.vm;
    return null;
end;
$$ language plpgsql security definer set search_path = public, pg_temp;
create or replace trigger sessions_of after insert or update on team.sessions for each row execute function team.sessions_of();
create or replace function team.graded() returns trigger as $$
begin
    perform update_master();
    return null;
exception when others then  -- the lane's own row is saved all the same
    raise warning 'the grades were not added up: %', sqlerrm;
    return null;
end;
$$ language plpgsql security definer set search_path = public, pg_temp;
create or replace trigger graded after insert or update on team.grades for each statement execute function team.graded();
create or replace trigger graded after insert or update on team.notes for each row
    when (new.key ~ '^(good_at|bad_at|work|rated):') execute function team.graded();
-- Every team reads the one table of grades by model, in place of the plugin's own.
do $$ begin
    if (select relkind from pg_class where oid = to_regclass('team.master_grades')) = 'r' then
        drop table team.master_grades;
    end if;
end $$;
create or replace view team.master_grades as select * from public.master_grades;
-- The login in LANES_DATABASE_URL adds and updates rows of the teams' tables alone, and cannot delete any.
revoke execute on function team.start(text, text) from public;
do $$ begin
    if exists (select from pg_roles where rolname = 'lanes_writer') then
        grant usage on schema team to lanes_writer;
        revoke all on all tables in schema team from lanes_writer;  -- what an older version of this file gave
        grant select on all tables in schema team to lanes_writer;
        grant insert on team.events, team.ledger, team.messages, team.logbook, team.comments, team.sessions to lanes_writer;
        grant insert, update on team.runs, team.seats, team.notes, team.grades to lanes_writer;
        grant execute on function team.start(text, text) to lanes_writer;
        grant usage on all sequences in schema team to lanes_writer;
    end if;
end $$;
