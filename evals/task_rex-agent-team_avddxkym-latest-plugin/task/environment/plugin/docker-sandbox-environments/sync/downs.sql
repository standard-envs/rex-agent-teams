-- follow's notifications: the minder's unresolved down and held_lead rows of a lane copied after :since, oldest first,
-- as copied, text, op. Only the lane's own run: a lane starts with the board's history from the last lane of its name
-- (carry-in.sql), and what that history holds is no news. A down row cleared by a later up, or a held_lead row cleared
-- by a later held_lead_clear, for the same seat is left out.
select d.copied, d.row->'body'->>'text', d.row->'body'->>'op' from record d
where d.vm = :'vm' and d.tbl = 'events' and d.row->'body'->>'by' = 'minder'
    and d.row->'body'->>'op' in ('down', 'held_lead') and d.copied > :'since'
    and d.row->>'run_id' = (select r.key from record r where r.vm = :'vm' and r.tbl = 'runs' order by (r.row->>'started')::timestamptz desc limit 1)
    and not exists (
        select from record u where u.vm = d.vm and u.tbl = 'events' and u.row->>'run_id' = d.row->>'run_id'
            and u.row->'body'->>'by' = 'minder'
            and u.row->'body'->>'op' = case d.row->'body'->>'op' when 'down' then 'up' else 'held_lead_clear' end
            and u.row->'body'->>'for_seat' = d.row->'body'->>'for_seat' and u.key::bigint > d.key::bigint)
order by d.copied;
