-- Runs in a lane's Postgres: loads what master-out.sql printed on the Mac, for `board models`.
begin;
create temp table incoming (model text, row jsonb) on commit drop;
\copy incoming from pstdin
delete from master_grades where model not in (select model from incoming) or model in (select model from incoming where row is not null);
insert into master_grades select (jsonb_populate_record(null::master_grades, row)).* from incoming where row is not null;
commit;
