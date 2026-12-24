-- follow's notifications: the minder's down rows of a lane copied after :since, oldest first, as copied, text. Only
-- the lane's own run: a lane starts with the board's history from the last lane of its name (carry-in.sql), and
-- what that history holds is no news. A seat the minder has seen answer again since is left out.
select d.copied, d.row->'body'->>'text' from record d
where d.vm = :'vm' and d.tbl = 'events' and d.row->'body'->>'by' = 'minder' and d.row->'body'->>'op' = 'down' and d.copied > :'since'
    and d.row->>'run_id' = (select r.key from record r where r.vm = :'vm' and r.tbl = 'runs' order by (r.row->>'started')::timestamptz desc limit 1)
    and not exists (
        select from record u where u.vm = d.vm and u.tbl = 'events' and u.row->>'run_id' = d.row->>'run_id'
            and u.row->'body'->>'by' = 'minder' and u.row->'body'->>'op' = 'up'
            and u.row->'body'->>'for_seat' = d.row->'body'->>'for_seat' and u.key::bigint > d.key::bigint)
order by d.copied;
