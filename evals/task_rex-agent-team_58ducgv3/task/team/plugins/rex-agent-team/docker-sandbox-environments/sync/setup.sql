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
