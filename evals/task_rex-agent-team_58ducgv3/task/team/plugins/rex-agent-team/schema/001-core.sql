-- The team's rolling record. A team is a lineup name (mac, server); a run is one start of its seats.
-- Event, ledger and message rows keep the JSON shapes the file store writes, so board.py and
-- team.py fold them the same way.

create table schema_version (
    version int primary key,
    applied timestamptz not null default now()
);

create table runs (
    id text primary key,
    team text not null,
    started timestamptz not null default now(),
    scratch text not null,
    roster jsonb not null default '{}'  -- agents.json's top level, without its agents
);

create table seats (
    team text not null,
    tab text not null,
    run_id text references runs (id),
    started timestamptz not null default now(),
    last_seen timestamptz not null default now(),
    body jsonb not null,  -- one agents.json agent: model, command, cli, tmux_target, ...
    primary key (team, tab)
);

create table events (
    n bigserial primary key,
    team text not null,
    run_id text references runs (id),
    body jsonb not null  -- one tickets.jsonl event
);
create index events_team on events (team, n);

create table ledger (
    n bigserial primary key,
    team text not null,
    run_id text references runs (id),
    body jsonb not null  -- one ledger.jsonl row
);
create index ledger_team on ledger (team, n);

create table messages (
    n bigserial primary key,
    team text not null,
    run_id text references runs (id),
    body jsonb not null  -- one messages.jsonl row
);
create index messages_team on messages (team, n);

create table logbook (
    n bigserial primary key,
    team text not null,
    run_id text references runs (id),
    ts timestamptz not null default now(),
    seat text not null,
    event text not null,
    detail text not null,
    pr int
);
create index logbook_team on logbook (team, n);

-- The orchestrator's own table: any key, any JSON value.
create table notes (
    team text not null,
    key text not null,
    value jsonb not null,
    by text,
    ts timestamptz not null default now(),
    primary key (team, key)
);
