---
name: save-tokens
description: "Use as the orchestrator of any team (Mac, server, issue lanes), from the start of a run: the orchestrator is the most expensive seat, and these nine habits are where its tokens went."
---

# Save tokens

You are the most expensive seat: 89% of one run's spend, at about 335K of context per call, much of it
watching CI and reading PR threads.

1. **A message that changes nothing gets no reply.** No "got it", no "still running". A Minder counts line
   that names only idle seats with nothing at their rung, or free seats you keep back on purpose, gets no reply
   unless you add, split or assign work for them, and no message to the user that nothing has changed.
   If your CLI asks for a visible answer, write `ok` and nothing else. Write to the user only when something they
   asked for or wait on has changed, never to say that nothing has.
2. **You don't watch CI or a PR, and no seat does.** The PR queue tells you when GitHub is done with
   one, and you pass its message to the PR's seat; `board ready` says whether it is ready. Minder
   tells you when the default branch breaks. Send the work and end your turn.
3. **Read a diff once, file by file.** After a new push, read only what changed.
4. **One question, one message.** Put it on the board and leave it there.
5. **Clear a seat between tickets.** One that keeps compacting on a single ticket writes its handoff and
   starts fresh.
6. **One push per review round,** with every fix in it.
7. **A slow push runs in the background** until it finishes.
8. **Simple work goes to a LOW seat.**
9. **Read a long brief's headings first,** then only the section you need. Never wake a seat that holds
   no ticket.
