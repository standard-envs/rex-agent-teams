# <Epic title>: build specs

One file here is one PR and one lane. The plan they come from was agreed on <date>. Files sort in lane order: a spec never depends on a file that sorts after it.

- The user's note this answers: `<path>`
- Plan, doc or page for reading: <link>
- Logbook (what was measured, each command, what failed): <link or path>

Colour key: 🟢 written and ready · 🟣 a decision, now settled · 🟠 a change from the agreed plan · ⚪ not written.

## What the program does

<Two to four changes, in order of importance, in plain words. Then any rule from the user's note that every spec must follow, quoted.>

## Lane order

Status on <date>, read from `gh` and `git log origin/main`. Lanes in the same tier can run at the same time. A lane starts only when every PR in its "Needs" column is merged. `epic.py status` reads this live.

| Tier | PR | Spec | Needs | Status |
|---|---|---|---|---|
| 0 | 01 | [[01-<slug>]] | none | ⚪ not started |

## Changes since the plan was agreed

| What | Why | Where |
|---|---|---|

## Decisions, settled with the user

| # | Decision | Answer | Where the answer comes from | Spec |
|---|---|---|---|---|

"Where the answer comes from" is the user's words, quoted, or "inferred from <their words>, not asked: overrule before lane NN". Never an answer they did not give.

## What every lane does

These come from the repo's `CLAUDE.md` (or `AGENTS.md`). They are listed once here so a spec names only what is special to it.

**Before writing code**

1. Fast-forward the root checkout's `main` to `origin/main`. Never edit in the root checkout.
2. Create the worktree and branch the spec's frontmatter names, under `.worktrees/` only.
3. Use the spec's own test database.
4. Read everything under the spec's "Read first".
5. Line numbers in a spec were read at `<commit>`. `main` moves: find the named function before trusting a number.

**While writing**

- Every fix has a test that fails before it and passes after it. Never weaken an assertion.
- Parity: what the change does for one case of a kind, it does for every case of that kind in the same PR, or the PR body names the case left out and why.
- One purpose per PR. A lane that finds a spec wrong stops, says what it found, and corrects the spec file. It does not build around it. A correction that changes what the user agreed to waits for their yes.
- Performance work records baseline timings before the change and the same flow after it, under the same conditions.

**Before the first push, and after merge**

<The repo's own pre-push and release rules, by reference.>

## Words these specs use

| Word | Meaning | Where it lives |
|---|---|---|

## Numbers to beat

| Measure | Today | Source |
|---|---|---|
