# Rex startup and pongs

The whole Rex team starts on the recorded realtime-tracing request, and every worker answers the orchestrator's ping. It is
one ordinary task: one image is built from `task/environment/`, and the whole team runs in it.

- `task/environment/initial_state/` holds the Linear board, Git history, open pull requests and the app's database.
- `task/environment/Dockerfile` puts them in the image with the services. The skills come with the team's plugin.
- `task/environment/world/start` runs when the container starts. It brings the services up and clones the repository to
  `/workspace/repo`. The health check holds every agent until that is done.
- The `stop-rule` member ends the run once the orchestrator has read a pong from all ten workers.

Agents talk over Team Harness's message board with `team send`. This does not test Rex's own shared session.

Everything the image is built from is in `task/environment/`. To run it, copy `.env.example` to `.env`, name your proxy and
judge there, and run `./start.sh`. It needs Docker, uv and access to the Team Harness repository.
