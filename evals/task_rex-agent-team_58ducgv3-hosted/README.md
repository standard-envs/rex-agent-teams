# Rex startup and pongs, as the platform runs it

The same start as [the local version](../task_rex-agent-team_58ducgv3/task/README.md), in the shape of an ordinary task:
the platform builds one image and runs the whole team in it.

- `task/environment/initial_state/` holds the Linear board, Git history, open pull requests and the app's database.
- `task/environment/Dockerfile` puts them in the image with the services and the plugin's skills.
- `task/environment/world/start` runs when the container starts. It brings the services up and clones the repository to
  `/workspace/repo`. The health check holds every agent until that is done.
- The `stop-rule` member ends the run once the orchestrator has read a pong from all ten workers.

Agents talk over the platform's own message board with `team send`. The local version tests Rex's shared session.

Everything the image is built from is in `task/environment/`. To run it, copy `.env.example` to `.env`, name your proxy and
judge there, and run `./start.sh`. It needs Docker, uv and access to the Team Harness repository.
