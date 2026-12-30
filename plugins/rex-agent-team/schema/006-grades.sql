-- What each finished ticket's work was worth, and why: one row per ticket, and in `results` one entry per attempt
-- (board.py's `every_grade` writes them). They are worked out from the events again at each change, which stay the history.
create table grades (
    team text not null,
    ticket text not null,
    run_id text references runs (id),  -- the run that wrote it last
    results jsonb not null,
    updated_at timestamptz not null default now(),
    primary key (team, ticket)
);
-- Every lane's grades by model. The Mac works it out (update_master in sync/setup.sql, whose table this matches), and
-- ./lane sends it here each time it changes. `results` holds the entries behind it, with each one's lane and ticket.
create table master_grades (
    model text primary key,
    tickets int not null,
    average numeric not null,  -- in points: 4 is an A
    good_at text,
    bad_at text,
    metrics jsonb not null,
    results jsonb not null,
    updated_at timestamptz not null default now()
);
