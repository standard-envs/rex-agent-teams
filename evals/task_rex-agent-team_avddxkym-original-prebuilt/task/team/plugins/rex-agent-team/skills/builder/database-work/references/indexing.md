# Indexing: a short digest

Our own summary of the indexing questions database tickets raise. For depth, the full
`use-the-index-luke` skill (see this skill's SKILL.md).

- **Access or filter.** Read every condition in a plan as an access predicate (it narrows the index
  range scanned) or a filter (applied to rows already read). A slow query usually filters what it
  should access.
- **Column order.** In a multi-column index, put the columns compared with `=` first and the range
  (`<`, `>`, `BETWEEN`, `LIKE 'x%'`) last; columns after a range only filter.
- **Functions hide columns.** `WHERE lower(email) = ...` or a cast cannot use an index on `email`;
  index the expression, or compare the column as stored.
- **`LIKE`.** A leading wildcard (`'%x'`) cannot use a B-tree range; a prefix can.
- **`NULL`.** Know how your database indexes `NULL` before relying on `IS NULL` using the index.
- **Joins.** A nested-loop join wants an index on the inner table's join column; a hash join wants
  none but needs memory. Index the join column of the side the plan probes.
- **`ORDER BY` and `GROUP BY`.** An index in the sort order lets the database skip the sort and stop
  early; the plan shows whether it did.
- **Pagination.** `OFFSET` reads and discards every skipped row. Page by the last row seen (keyset:
  `WHERE (k1, k2) > (:last1, :last2) ORDER BY k1, k2 LIMIT n`) with an index on those keys.
- **Covering.** An index holding every column the query reads avoids the table visit (an index-only
  scan); worth it only on hot read paths.
- **ORMs.** One query per row (N+1) shows as many identical statements in the log; load the related
  rows in one query.
- **Write cost.** Every index slows every insert and every update of its columns. Name the read path
  that pays for a new index.
