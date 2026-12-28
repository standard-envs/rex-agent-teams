# Rex startup and pongs

Starts the full Rex team on the recorded realtime-tracing request, and checks that all ten workers answer the
orchestrator's ping.

- **Start:** the code, 18 open pull requests and Linear board as they stood when that run began, on 22 December 2026.
- **End:** `environment/done.sh` ends the run once the orchestrator has received ten different workers' pongs. A
  lead that signs off, or 30 minutes, also ends it.
- **Score:** 80% for the share of workers that ponged, counted from their own traces by `tests/startup_report.py`.
  20% for a clean startup, judged from the errors that script lists.

Everything the trial starts from is in `environment/initial_state/`, each file with its checksum in
`environment/opening.json`:

| File | What it is |
| --- | --- |
| `board.json` | The Linear project: tickets, comments, states and links |
| `history.pack.*`, `shallow` | The Git history with every open pull request's branch, joined for each run outside this folder |
| `initial-state.json` | The starting commit and the open pull requests |
| `application.dump` | The app's Postgres database, with owners and grants |
| `manifest.json` | The run and commit these came from |

Rex's own database starts empty, and the packaged plugin creates it. Harbor and Team Harness are in `vendor/`. You need
Docker, uv and Python 3.

```sh
cp -n .env.example ../.env   # Set LANE_PROXY and LANE_PROXY_KEY in it. REWARDKIT_JUDGE picks another judge.
./start.sh --setup           # Build the images.
./start.sh --preflight       # Open the lane and services with no models.
./start.sh                   # Run it live, which uses model accounts.
```

While it runs, `../jobs/<job>/<trial>/live/combined.log` shows every agent.
