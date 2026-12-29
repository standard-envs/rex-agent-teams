-- Seats keep the order their lineup gives them (the board lists seats in it).
alter table seats add column ord int not null default 0;
