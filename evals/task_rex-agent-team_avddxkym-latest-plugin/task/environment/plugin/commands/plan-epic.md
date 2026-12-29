---
description: "[any machine] Plan a large change with the user as an epic of one-PR specs, with question-and-answer rounds, before a team builds it"
argument-hint: <path to the user's note> [epic folder to write into]
---

The user's message is `$ARGUMENTS`. Load the `plan-epic` skill and follow it.

- **The note** is the path they name. If they name none, ask them which note, and do nothing else until they answer.
- **The epic folder** is the one they name. Otherwise propose one beside their other ticket folders and ask before you write there.
- **Tools.** `python3 <plugin>/scripts/epic.py` (`list`, `check`, `questions`, `status`), where `<plugin>` is `${CLAUDE_PLUGIN_ROOT}` resolved to an absolute path once. Templates are in `<plugin>/templates/epic/`.

Start by reading: the note, every doc it names, the past commits and PRs on the subject (an outsider's open PR only if the user says so), and the code at today's `main`. Then write the README and the specs. Settle what code and logs can answer, and put the first round of questions to the user, each with your recommendation.
