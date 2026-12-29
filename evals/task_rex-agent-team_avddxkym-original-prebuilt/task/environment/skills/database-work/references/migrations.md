# Migrations, triggers and quoting

## One head

- Before you write a migration, list the heads (`alembic heads`, or your tool's equivalent). There
  must be one. Other seats land migrations while you build, so check again after every rebase.
- After a rebase onto `origin/main`, if `main` gained a migration, re-chain yours: its
  `down_revision` points at `main`'s new head. Never merge two heads with an empty merge migration
  to make the check pass.
- A migration is applied to a real database only by the release, never by a seat by hand.

## Backfills

- Bound every backfill: a batch size, a `WHERE` that a rerun skips, and a lock that is held per
  batch, not for the whole table.
- A backfill that can run twice must give the same result twice.
- State in the PR how long it runs on the real row count (measured read-only), and whether it
  blocks writes.

## Triggers

- A trigger covers every write path to its table: `INSERT`, `UPDATE` (of which columns), `DELETE`,
  `COPY` and bulk loads. List them in the plan and test each one.
- A trigger that guards an invariant also needs the rows that existed before it: check them in the
  migration or say why none can break it.

## Quoting values into SQL

- Pass values as parameters. When SQL text must be built (an identifier, a dynamic `ORDER BY`), use
  the driver's identifier quoting, and keep a closed list of allowed names.
- Never decide whether a piece of SQL is safe by matching its text with a regular expression. In the
  run this came from, a guard that inspected SQL text had the same class of defect found round after
  round; the fix was to track, in code, which values are immutable strings and which are clauses.
- Two findings of one quoting or guard defect class stop the patching (`board.py finding`): the
  design is wrong, so ask for a redesign ruling.
