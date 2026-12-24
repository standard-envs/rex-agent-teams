# Query plans: a short digest

Our own summary, PostgreSQL first. For depth, the full `efficient-queries` skill (see this skill's
SKILL.md).

- **Get the real plan.** `EXPLAIN (ANALYZE, BUFFERS)` runs the query: use it only on a read-only
  query, or inside a transaction you roll back. `EXPLAIN` alone shows the estimate.
- **Estimate against actual.** Compare `rows=` estimated with the actual rows at each node. An error
  of ten times or more is the usual cause of a bad join or scan choice: fix the statistics
  (`ANALYZE`, extended statistics on correlated columns) before rewriting the query.
- **Scans.** A sequential scan of a big table for a few rows wants an index; a bitmap scan suits many
  scattered rows; an index-only scan needs the visibility map current (`VACUUM`).
- **Joins.** Nested loop for few outer rows with an indexed inner side; hash join for large unsorted
  inputs that fit in `work_mem`; merge join for inputs already sorted.
- **Sorts and grouping.** `Sort Method: external merge` means it spilled to disk: an index in that
  order, or more `work_mem` for that query, not the server.
- **CTEs and functions.** A CTE referenced once is inlined; a function in `WHERE` may hide a column
  from the planner (see `indexing.md`).
- **Profiling.** `pg_stat_statements` ranks queries by total time; fix the top of that list, and
  measure again after the change.
- **Report.** Put the before and after plan lines that changed in the PR, with the row counts they
  ran on.
