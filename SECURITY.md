# Security

## Reporting a problem

Please report security problems privately through GitHub: on this repository's **Security** tab, choose **Report a vulnerability**. That opens a private advisory that only the maintainers can see. Do not open a public issue for a security problem.

Include what you found, how to reproduce it, and what an attacker could do with it. You should get a first reply within a week. Fixes go into the latest release only, so check that the problem still happens on `main`.

## What these plugins do on your machine

Knowing these facts helps you decide where to run a team and what to keep out of its reach.

**Agents run without permission prompts.** The shipped rosters start each agent CLI with its prompts off:

| CLI | Flag in the shipped roster |
|---|---|
| Claude Code | `--dangerously-skip-permissions` |
| Codex | `--dangerously-bypass-approvals-and-sandbox` |
| Antigravity | `--dangerously-skip-permissions` |
| Cursor (`cursor-agent`) | `--yolo` |

Every seat's `command` lives in its roster file (`plugins/*/lineups/*-roster.json`) and is yours to edit. The agents run as your user, with your credentials, your `gh` login and your shell environment, in the repo you point them at.

**A team runs what its repo holds.** The launcher also skips each CLI's trust prompts for the folder the team starts in, so that folder's own hooks, MCP servers and agent instructions run without review, as your user. Start a team only in a repo whose contents you trust.

**A team works from issues.** The orchestrator is told to treat an issue or comment by anyone who cannot push to the repo and is not in your Linear workspace as a report, and to ask you before it becomes work. That is an instruction to a model, not a lock: on a repo where strangers can open issues, look at what the team is about to start.

**The board listens on the network.**

- On the Mac, the board server binds to `127.0.0.1` unless the lineup's `board_bind` says otherwise.
- On the Linux server, it binds to the server's Tailscale IPv4 address.
- For issue lanes and alert triage, it binds to the Mac's Tailscale IPv4 address, or `127.0.0.1` without Tailscale. With `store` taken out of their lineup they have no board server: they serve their **whole run folder** read-only on the Tailscale address while the board session runs (`python3 -m http.server --directory <run>`). Briefs, plans, messages and logs in that folder can be read by anyone your tailnet lets reach the Mac. That server does not check the `Host` header, so a web page open in a browser on one of your tailnet devices could use DNS rebinding to read the folder too. Keep secrets out of run folders.

To block DNS rebinding, the board server (`board_server.py`) accepts its configured address and its tailnet names on a tailnet bind. On a loopback bind it accepts its configured address, `localhost`, and valid `*.localhost` names on the listening port. A comment, and a grade given on the master board, must meet both conditions.

- Its `Origin` is exactly `http://` followed by the accepted `Host`, and the request targets the board's listening port.
- The request comes from this machine (on a loopback board), or from a device that belongs to the same Tailscale user who runs the board (checked with `tailscale whois`).

A saved comment is delivered to an agent's prompt, so anyone who can post a comment can instruct that agent. The reason of a grade is read by the orchestrators of every lane. On a loopback board that is any account on the machine: run a team on a Mac nobody else signs in to.

What a reviewer writes on a run's PR is delivered to an agent's prompt too (`plugins/rex-agent-team/scripts/minder.py`), but only from the repo's owner, members and collaborators and the bots installed on it. A bot can repeat what a stranger wrote, and an agent can still read the whole PR itself with `gh`.

The board page loads its fonts from Google Fonts, so Google sees each viewer's IP address. The font request is sent with no `Referer`, so the board's address does not go with it.

**The run record.** Postgres runs keep tickets, comments and rosters in the database the lineup's `store` names. On the Linux server, `setup-db` installs the Postgres package if needed, then makes a cluster on localhost port 5433 with peer login over the local socket, so no password is stored anywhere. File runs keep them in the run folder. Neither holds credentials, unless an agent writes one into a ticket or message.

## Supported versions

Only the latest release on `main` gets fixes.
