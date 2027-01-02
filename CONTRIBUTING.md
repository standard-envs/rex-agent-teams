# Contributing

Thanks for helping. Issues are welcome: bug reports, questions, and ideas for lineups on other machines or better docs. Pull requests are open to collaborators only for now, so describe a change in an issue rather than opening a PR.

## Before you start

- Open an issue and say what you want changed and why.
- Security problems go through private reporting, as [SECURITY.md](SECURITY.md) describes, never a public issue.

## Running the tests

The scripts use only the Python standard library. The tests need `pytest`:

```
uvx --python 3.14 pytest -q plugins/rex-agent-team/tests plugins/rex-issue-lanes/tests
```

or, with your own environment, `python3 -m pytest -q plugins/rex-agent-team/tests plugins/rex-issue-lanes/tests`.

No test starts a database: one that needs a team's Postgres record uses the `fake_pg` stand-in in `plugins/rex-agent-team/tests/conftest.py`. The tests use fakes for the agent CLIs, cmux, tmux and Tailscale too, so they run anywhere. The SQL itself (`scripts/pg.py`, `scripts/store.py`, `docker-sandbox-environments/sync/`) has no test: check a change to it on a real lane.

CI does not run the tests, to save its minutes: run the suite yourself before you open or update a PR. CI runs only the two AI review workflows, and only on branches of this repository, since a fork's PR gets no secrets.

## Making a change

- Work on a branch and open a pull request against `main`.
- A fix that changes what a script does comes with one short test that would have caught it. Extend an existing test first, and write none for wording, a printed message, where an option stands or a constant's value.
- Keep scripts standard-library-only, and keep `python3` 3.14 as the floor.
- Keep personal details out of shipped files: no hostnames, tailnet names, home paths or private repo names in lineups, docs or tests. Use `~`, `<repo>` or an example name instead.
- Update the plugin's README when you change a command, flag, setting or file layout, and add a line to [CHANGELOG.md](CHANGELOG.md).
- Bump the plugin's `version` in both its `.claude-plugin/plugin.json` and the root `.claude-plugin/marketplace.json` when a change is released.

## Lineups and rosters

A lineup for another kind of machine is a good issue to open. A lineup puts the machine's description in `host` and keeps its models in its own roster file, and `launch/<setup> --dry-run` prints the tabs it would open.

## Code of conduct

This project follows the [Code of Conduct](CODE_OF_CONDUCT.md). By taking part you agree to it.
