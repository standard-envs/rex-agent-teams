---
name: database-work
description: "Use for any team ticket of the database class, or any ticket that writes SQL, a migration, a trigger, a lock, a guard on queries, an index or reads a query plan: who may take it, and which reference answers which question, including how to test database behavior with no test database."
---

# Database work

The rung for database tickets is the `database` class's in the run's `team.toml`. A seat below it that
finds its ticket touches migrations, triggers, locking or a query plan hands it up before Stop 1. In the run
this skill came from, database guards and migrations on MEDIUM and LOW seats grew into a five-PR
chain of about 11,700 lines; the one HIGH seat that read these references first measured read-only,
matched results exactly and reported a missed target honestly.

## Before Stop 1

1. Measure first, read-only: run the query, read its plan, count the rows. Never build on a spec's
   claim about the data or the plan.
2. Before planning a column, permission or publication change, list every reader and publisher of the
   table, each reader's access predicate and which write invalidates its stored results.
3. Open the reference for your question (below) and name it in your Stop 1 plan.
4. Plan the tests as `references/testing-without-a-database.md` says: no new test may need a database.
   Cover allowed and denied reads and a visibility change after a result was stored.
   A scratch database for checking your own work is allowed; never ask.
5. A script that will run inside a live image gets a `--selftest` that makes every import the live path makes and
   needs no database. Put those imports in one function that both paths call. Run the self-test inside that same live
   image before asking for the one approved run: a pass in your worktree proves nothing about the deployed build. A
   script that runs only on your scratch database does not need this.

A migration nobody has run says so in the PR, and goes first on the QA list.

## Which reference

| Question | Open |
| --- | --- |
| a migration, a backfill, a trigger, quoting a value into SQL, a rebase that moved the migration chain | `references/migrations.md` |
| proving database behavior with no test database | `references/testing-without-a-database.md` |
| which index, why the index is not used, pagination, ORDER BY or GROUP BY, an ORM's N+1 | `references/indexing.md` |
| reading a plan, a slow query, wrong row estimates, join methods, sorts that spill | `references/query-plans.md` |

Open only the one you need. When a question goes past a reference, say so in your plan rather than
answering from memory.

## The fuller books

`indexing.md` and `query-plans.md` are short digests in our own words. The full skills are
`use-the-index-luke` (from Markus Winand's *Use The Index, Luke!*) and `efficient-queries` (from a
PostgreSQL query-tuning book), each made with book-to-skill from a copy of the book you own; they
are syntheses of copyrighted books with no licence that clears redistribution, so they are not
shipped here. Make them with book-to-skill from your own copy of each book; a seat that has them
installed may use them the same way.

## Growing this skill

After a run, the wind-down may add a reference here for a database lesson the team learned, with
the event that taught it.
