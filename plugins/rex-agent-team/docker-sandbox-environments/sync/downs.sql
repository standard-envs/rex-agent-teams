-- follow's notifications: the minder's unresolved down and held_lead rows, and pr-queue's unresolved github_down rows,
-- of a lane copied after :since, oldest first, as copied, text, op. Only the lane's own run: a lane starts with the
-- board's history from the last lane of its name (carry-in.sql), and what that history holds is no news. A down row
-- cleared by a later up, a held_lead row cleared by a later held_lead_clear (same seat), or a github_down row cleared
-- by a later github_up (same repo) is left out.
select d.copied, d.row->'body'->>'text', d.row->'body'->>'op' from record d
where d.vm = :'vm' and d.tbl = 'events'
    and (
        (d.row->'body'->>'by' = 'minder' and d.row->'body'->>'op' in ('down', 'held_lead'))
        or (d.row->'body'->>'by' = 'pr-queue' and d.row->'body'->>'op' = 'github_down')
    )
    and d.copied > :'since'
    and d.row->>'run_id' = (select r.key from record r where r.vm = :'vm' and r.tbl = 'runs' order by (r.row->>'started')::timestamptz desc limit 1)
    and not exists (
        select from record u where u.vm = d.vm and u.tbl = 'events' and u.row->>'run_id' = d.row->>'run_id'
            and u.row->'body'->>'by' = d.row->'body'->>'by'
            and u.row->'body'->>'op' = case d.row->'body'->>'op'
                when 'down' then 'up'
                when 'held_lead' then 'held_lead_clear'
                else 'github_up'
            end
            and case d.row->'body'->>'op'
                when 'github_down' then u.row->'body'->>'repo' = d.row->'body'->>'repo'
                else u.row->'body'->>'for_seat' = d.row->'body'->>'for_seat'
            end
            and u.key::bigint > d.key::bigint)
order by d.copied;
