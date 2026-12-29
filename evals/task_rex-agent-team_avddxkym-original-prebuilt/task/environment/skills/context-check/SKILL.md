---
name: context-check
description: "Use in a team run, in every seat, before planning a ticket (Stop 1): what to find out first about the ticket, the rulings, the code, what really happens now, what is undecided and what it waits on, with each answer in the plan."
---

# Before you plan, find out

Put each answer in your plan under "What I read", with the file and line. A plan without it gets no
approval, and planning blind is a deduction (`no-context`).

1. **The ticket:** its text, every comment, its last handoff line, any branch already started
   (`git ls-remote origin '*<ticket id>*'`, with the id in lower case for a Linear ticket, as its branch
   names it: `*eng-42*`). On a ticket whose spec or ruling says offline or no remote access, list local
   refs instead (`git branch -a --list '*<ticket id>*'`) and say so in "What I read". Read any branch it
   finds before you plan, and build on it.
2. **The rulings:** this run's, and the repo rules that apply to the files you'll touch.
3. **The code:** everything that reads or writes what you're changing.
4. **What really happens now:** a log line or a read-only count. If you have no access, ask for the
   number.
5. **What's undecided:** anything the user would see or choose, and every design question. Sort each:
   - **One the architecture already established answers** (the repo's ADRs, how the code already
     does the same thing): decide it by common sense along those patterns, and write it on the ticket
     (`board note <ticket> "decided: <question>; options; picked <x> because <why>"`) and on its
     Linear issue as a comment when it has one, where the user can reverse it.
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
in full; `--stat` or a truncated read does not count. Then the head every check ran on, which must be the
head you will push, and a verdict for every local-review finding (builder/review-findings, Local review).
