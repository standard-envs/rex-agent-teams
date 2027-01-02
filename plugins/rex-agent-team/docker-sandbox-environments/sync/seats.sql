-- Runs in the Mac's database: a lane's seats for its run.json, each with its CLI, its model and its chats, oldest first.
-- A seat that was cleared or restarted has one log per chat, and a chat no message names is tied to the run only here.
select coalesce(jsonb_agg(jsonb_build_object(
        'seat', a.key, 'cli', s.row->'body'->'cli', 'model', s.row->'body'->'model', 'reasoning', s.row->'body'->'reasoning',
        'sessions', (select jsonb_agg(jsonb_build_object('id', id) order by n)
            from jsonb_array_elements_text(a.value) with ordinality as chat (id, n))
    ) order by (s.row->>'ord')::int, a.key), '[]')
from lane l cross join lateral jsonb_each(l.agents) a
    left join record s on s.vm = l.vm and s.tbl = 'seats' and s.row->>'tab' = a.key
where l.vm = :'vm';
