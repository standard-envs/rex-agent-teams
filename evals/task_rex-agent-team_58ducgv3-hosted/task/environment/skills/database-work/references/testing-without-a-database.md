# Testing database behavior without a test database

Some repos allow no test database in the suite. Database behavior still has to be shown to work.

## Assert behavior, not SQL text

- A test that pins the exact SQL string proves only that the string did not change. Assert what the
  query does: the rows it would select from a given set, the guard's verdict on each statement of a
  corpus, the order a pagination returns.
- Write the behavior as a pure function the query mirrors (the filter, the sort key, the verdict)
  and test that function on a table of cases.

## Fixtures from the schema

- Build fixture rows that satisfy every `CHECK`, `NOT NULL`, foreign key and unique constraint the
  real table has. A fixture the real database would reject proves nothing.
- Read the constraints from the migration or the schema dump, not from memory.

## Negative cases

For each change, one case per way it can go wrong:

- the empty set, one row, the boundary row (equal to the limit, the last page);
- `NULL` in each nullable column the query reads;
- a value that needs quoting (a quote, a backslash, a semicolon, unicode);
- the write path the trigger or guard does not expect (an `UPDATE` of another column, a bulk load);
- the statement the guard must refuse, next to the near-identical one it must allow.

## The real proof

A mock-only proof of database behavior is a rubric deduction (`mock-proof`). The proof that counts
is a read-only run against a real database, a migration applied by the release, or a trial. Say in
the PR which one you ran, with its output, and list what no real run exercised as not verified.

Planted mutants: at Stop 2 a LOW seat may plant small changes in your query or guard. A mutant your
tests do not catch is a deduction for each one (`mutant`), so test the behavior that would change.
