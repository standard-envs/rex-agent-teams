-- Runs in the Mac's database: a board's history, as table and row, one per line, for the next lane of its name.
-- A lane's team is its name, and each lane starts with the history of the last one, so the newest lane of a name
-- holds it all. Seats and sessions belong to the lane they ran in, and lane-done to the lane it ended.
copy (
    select tbl, row from record
    where vm = (select vm from lane where name = :'name' order by first desc limit 1)
        and tbl in ('runs', 'events', 'ledger', 'messages', 'logbook', 'comments', 'notes', 'grades')
        and row->>'team' = :'name'
        and not (tbl = 'notes' and row->>'key' = 'lane-done')
) to stdout;
