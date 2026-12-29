-- Comments on tickets: the person's from the board page, a seat's from board.py comment. Append only.
create table comments (
    n bigserial primary key,
    team text not null,
    run_id text references runs (id),
    ticket text not null,
    ts timestamptz not null default now(),
    by text not null,   -- a seat name; the person's seat (human.py) from the page
    body text not null
);
create index comments_ticket on comments (team, ticket, n);
