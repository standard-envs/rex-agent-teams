# Rex startup and pongs

Starts the full Rex team on the recorded realtime-tracing request, and checks that all ten workers answer the
orchestrator's ping.

- **Start:** the code, 18 open pull requests and Linear board as they stood when that run began, on 22 December 2026.
- **End:** `environment/done.sh` ends the run once the orchestrator has received ten different workers' pongs. A
  lead that signs off, or 30 minutes, also ends it.
- **Score:** 80% for the share of workers that ponged, counted from their own traces by `tests/startup_report.py`.
  20% for a clean startup, judged from the errors that script lists.

Everything the trial needs is in this folder, with Harbor and Team Harness in `vendor/`. You need Docker, uv, Python
3 and the `ge-verifier:0.4.8` image.

```sh
cp -n .env.example ../.env   # Set LANE_PROXY, LANE_PROXY_KEY and REWARDKIT_JUDGE in it.
./start.sh --setup           # Build the images.
./start.sh --preflight       # Open the lane and services with no models.
./start.sh                   # Run it live, which uses model accounts.
```

While it runs, `../jobs/<job>/<trial>/live/combined.log` shows every agent.
