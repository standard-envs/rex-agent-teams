-- Runs in the Mac's database: every lane's grades by model, one model per line, for a lane that was last sent them at
-- :since. A model with nothing newer comes by name only, so the lane keeps its row of it, and drops any not named.
copy (select model, case when updated_at > :'since' then to_jsonb(m) end from master_grades m) to stdout;
