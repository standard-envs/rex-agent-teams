-- Runs in a new lane's Postgres before its seats start: loads what carry-out.sql printed on the Mac, so the board,
-- its report cards and its notes go on from the last lane of this name. Rows keep their numbers, and the
-- numbering goes on after them. A row already here stays as it is.
begin;
create temp table incoming (tbl text, row jsonb) on commit drop;
\copy incoming from pstdin
insert into runs select (jsonb_populate_record(null::runs, row)).* from incoming where tbl = 'runs' on conflict do nothing;
insert into events select (jsonb_populate_record(null::events, row)).* from incoming where tbl = 'events' on conflict do nothing;
insert into ledger select (jsonb_populate_record(null::ledger, row)).* from incoming where tbl = 'ledger' on conflict do nothing;
insert into messages select (jsonb_populate_record(null::messages, row)).* from incoming where tbl = 'messages' on conflict do nothing;
insert into logbook select (jsonb_populate_record(null::logbook, row)).* from incoming where tbl = 'logbook' on conflict do nothing;
insert into comments select (jsonb_populate_record(null::comments, row)).* from incoming where tbl = 'comments' on conflict do nothing;
insert into notes select (jsonb_populate_record(null::notes, row)).* from incoming where tbl = 'notes' on conflict do nothing;
insert into grades select (jsonb_populate_record(null::grades, row)).* from incoming where tbl = 'grades' on conflict do nothing;
select setval(pg_get_serial_sequence(t, 'n'), m) from (values
    ('events', (select max(n) from events)), ('ledger', (select max(n) from ledger)),
    ('messages', (select max(n) from messages)), ('logbook', (select max(n) from logbook)),
    ('comments', (select max(n) from comments))) v (t, m)
    where m is not null \g /dev/null
select format('%s rows of this board''s history loaded', count(*)) from incoming;
commit;
