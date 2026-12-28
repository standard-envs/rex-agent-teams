---
name: context-check
description: "Use in a team run, in every seat, before planning a ticket (Stop 1): what to find out first about the ticket, the rulings, the code, what really happens now, what is undecided and what it waits on, with each answer in the plan."
---

# Before you plan, find out

Record each observation as you go under "What I read". Pair the claim with file ranges or both clock
endpoints, the revision, command and observed verdict. Label skipped, inferred and unverified results
separately. A plan without this gets no approval, and planning blind is a deduction (`no-context`).

1. **The ticket:** read the ticket text, every comment, its last handoff line, its spec, and this run's
   rulings first. Only when neither the spec nor the rulings mark the ticket offline or local-only (or
   forbid remote access), check remote branches with `git ls-remote origin '*<ticket id>*'` (with the id
   in lower case for a Linear ticket, as its branch names it: `*eng-42*`); otherwise list local refs
   instead (`git branch -a --list '*<ticket id>*'`) and record that under "What I read". Read any branch
   it finds before you plan, and build on it.
2. **The rulings, then the repo's own docs:** this run's rulings and the repo rules that apply to the files you'll
   touch. Then, before the code, its architecture notes, decision records and runbooks for the area, found through
   its index or docs graph when it has one. Name each note, what it decides for this ticket, and whether the code
   agrees. When there is none, say where you looked.
3. **The code:** everything that reads or writes what you're changing. Before you say a change alters no stored
   figure, search every place that stores it. When your change must agree with a rule other code already has
   (which rows count, how ids match, what a launch fills in, which text is hidden), name the function that
   owns it, by file:line, and call it. When it cannot be called from there (another language, another
   process), say why, and plan one test that runs both on the same cases. A rule nothing else has yet needs
   neither.
4. **What really happens now:** a log line or a read-only count. If you have no access, ask for the
   number.
5. **What's undecided:** anything the user would see or choose, and every design question. Sort each:
   - **One the architecture already established answers** (the repo's ADRs, how the code already
     does the same thing): decide it by common sense along those patterns, and write it on the ticket
     (`board note <ticket> "decided: <question>; options; picked <x> because <why>"`) and on its
     tracker issue as a comment when it has one and you have tracker write tools (check tool names
     case-insensitively); otherwise record the decision on the board and ask the orchestrator to
     mirror it, where the user can reverse it. Never one the user's own words
     answer: a difference from them is theirs to approve.
   - **A vague ticket, or a design or architecture question the code does not settle:** neither guess
     nor ask the user. Write it as one research prompt (research-brief's
     `references/research-prompt/SKILL.md`) and send it to the orchestrator, which puts it on a
     research ticket for the seat best graded at research. Its verdict answers the question.
   - **An action that needs the user's yes** (production, deleting data) is the only one that waits
     on them: `board block <ticket> "<question; options; your recommendation>" --human`.
6. **What this waits on:** research or a PR that isn't finished means don't plan yet.

**While reading:** search first, then read the part you need. Write what you learn in the plan file.
After a compaction, read the plan and the rulings before any code.

**At Stop 2:** planned size and actual size, and the repo rules checked against the whole diff, one line
per rule: the rule, then the file:line it touches or 'not touched'. Read it from `git diff origin/main...HEAD`
through the last hunk of every changed file. Record the command, revision and result as each check
finishes. Label any monkeypatched or simulated failure branch in a local real run as simulated (never "real"),
and state any unmeasured case or missing baseline explicitly beside each claim. Run a failing test alone on
main and record that result before blaming the baseline. Run every check on the head you will push. When a
diff changes firewall, kernel, systemd, container-boot, or OS config rules and a targeted test skips in the
lane (for example missing root, `CAP_NET_ADMIN`, or runtime binary), list each skipped test by name and
reason in the Stop 2 diff file and run the parser/behavior check on a companion host listed in `brief.md`
(`Where things are`) when available, or mark that surface explicitly unverified before merge. Give a
verdict for every local-review finding (builder/review-findings, Local review).

Before sending Stop 2 or updating a PR body, run one mechanical consistency check at the final commit:
verify every cited `file:line`, `git diff --numstat`, the full browser console log's `[ERROR]` count (not
only a CLI summary count), every `rg` caller and mock of changed exports or enums, and any repo migration
or schema guard, and update the PR body whenever the head or test counts change. After any edit, rebase, or
amend, re-read every cited production and test `file:line` range at the final commit SHA in a fresh read or
grep call before writing the Stop 2 diff file, and never report a `board bg` run green before its completion
message arrives and its log is opened.

For each sentence you added or changed in a doc, guide, ADR, docstring or attestation that says what the code
does, one line in the diff file: the sentence, then the file:line of every condition the code checks for it,
read at this head. Cut a sentence you cannot source, or link to the one place that states the rule. A typo, a
heading or a moved line needs none. For each new test, name only an edit to the code that you actually applied
and observed failing the test's assertion in this session — never a predicted edit that was not run and never a
setup, `NameError`, or `ReferenceError` failure that stopped the test before its assertion.
