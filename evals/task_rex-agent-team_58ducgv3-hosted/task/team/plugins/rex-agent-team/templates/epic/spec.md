---
pr: NN
tier: N
class: build
size: NNN
needs: []
unblocks: []
worktree: .worktrees/<prefix>-NN-<slug>
branch: <prefix>/NN-<slug>
test_db: <db>_NN
status: spec
---

# PR NN: <title in plain words>

Shared lane rules are in [[00-README]]. This file holds only what is special to this PR. Line numbers are at `<commit>`, `main` on <date>.

## Why

<What is wrong today and what it costs, with the measurement and its source.>

## Read first

- <docs, sections and code the lane reads before touching anything>

## What happens today

| Fact | Code |
|---|---|
| <one fact> | `<file>:<line>` |

## What it does afterwards

<The behaviour after the PR, in plain words.>

## Design

1. <each change, small enough to review on its own>

## Files to change

- `<path>`: <what changes>

## Tests that fail before and pass after

- <test name>: <what it proves>

## Parity

<Every case of the same kind this PR covers, and any left out with its reason.>

## Docs and guides

<In-app guides or docs the change updates in the same PR, or "none" with why.>

## Not verified, for the lane to settle first

- <a point reading could not settle, and what would settle it>

A point settled later becomes `- **Settled <date>, <how>:** <fact>`.

## For the user

1. <a question only the user can answer>. I recommend <answer>, because <reason, in their words where they have said it>.

An answered item becomes `Settled <date>: <answer>`.

## Acceptance

- [ ] <a check anyone can run that shows the PR did its job>

## Out of scope

- <what this PR does not do, and which spec does>

## Drop condition

<The measured result that would make this PR not worth merging.>
