-- team.py log --pr takes a PR or a spec number, so it is text.
alter table logbook alter column pr type text using pr::text;
