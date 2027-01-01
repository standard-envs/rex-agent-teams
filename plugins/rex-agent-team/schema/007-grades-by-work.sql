-- Each model's average for each type of work, beside the one overall: a list of {work, means, pieces, average}, the type
-- with the most pieces first. Empty in a row from a Mac that does not work it out yet.
alter table master_grades add column work jsonb;
