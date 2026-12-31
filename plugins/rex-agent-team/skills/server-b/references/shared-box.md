# The shared box

Every seat in this group shares one server. One seat's heavy job slows every other seat.

## At the start of a run

The orchestrator measures cores, load, memory, and each drive's free space (`df -h`) and free files
(`df -i`), and logs them with `team log`. The brief carries each seat's CPU share, the disk floor, and a line per
drive: what goes on it and what does not, taken from the work repo's own disk notes when it has them.

## CPU

- Heavy jobs (renders, builds, test suites, trials) use at most the CPU share the orchestrator gave
  you, set from the load it measured. Pass it as the job's worker or thread count.
- Trials and long runs the orchestrator wants go to a LOW seat, never to the orchestrator.

## Disk

- Check free disk against the floor before a build.
- A hold pauses every build on the box. The board has no hold flag yet, so a hold is a message from
  the orchestrator, `hold builds: <why>`, and it lasts until the orchestrator sends
  `builds resume`. While one is in force, don't start a build; no hold message means no hold.
  The orchestrator logs both (`team log orchestrator "hold" "<why>"`) so a seat that joins late can
  check `team logbook`.
- Prune or delete only what the user approved, exactly that scope. Never images, caches or
  folders beyond it, and never another seat's.

## Which drive

- Read the brief's drive lines before you write your first file. If they don't say where something goes, ask the
  orchestrator.
- Scratch, staging and logs go in `~/.cache/<ticket>` on the server, never on the shared data drive. Check the
  output path of a command you copy: a script's example can point at the data drive.
- A drive can run out of files with terabytes free. On `No space left on device`, run `df -i` too, then stop and
  report: don't retry, and delete nothing to make room.
- When the repo has its own script for making a folder or committing many files, use it. A plain `mkdir` or
  `git add` can put thousands of small files on the full drive.
- Never register a data repo with a very large number of files as a ticket's worktree: `git status` there can take
  many minutes. Register the ticket's scratch, and run the repo's git through its wrapper when it has one.
- A drive the server has may be missing in the lane. Run what needs it on the server.

## Shared mounts

- Never search a whole shared mount (`find /`, `find <mount>`, `du` of a mount). Search the folder
  your ticket names.
- Leave no caches or uncommitted work in shared roots.
