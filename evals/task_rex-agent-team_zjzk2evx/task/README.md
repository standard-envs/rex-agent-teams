# Rex Roll Call

Run from the directory containing `task.toml`. Use Docker, Python 3.14 and uv. The host installs the bundled Team Harness, Harbor and RewardKit wheels with the public packages in `requirements.lock`. Harbor builds the team image from `environment/` and the isolated grader from `tests/`. Both start from pinned public base images. First use requires internet access to download public dependencies.

```sh
./start.sh --setup
# Fill in ../.env with your model proxy and judge.
./start.sh --check
./start.sh --dry-run
./start.sh
```

The last command launches the eleven seats and can incur model charges. Only the orchestrator starts immediately. Each of the ten replies must come from its own worker. The verifier checks startup, communication, shutdown and handoff quality. Look under `../jobs/` for the trial, verifier JSON and agent trajectories.

The default run directory is the parent of this task. Keep credentials and jobs outside the task. The platform can supply the same settings as environment variables. Each fresh run uses the bundled instructions and plugin. This scenario needs no ticket board, external Git checkout or service snapshot.

## Local Docker networks

This roster uses 23 isolated bridges plus the verifier network. If Docker runs out of default subnets, reserve an unused private CIDR that avoids host, VPN and Docker routes. Set `TEAM_HARNESS_DOCKER_CIDR` in the local run directory's `.env`. For example, an unused /23 supplies 32 separate /28 networks. Leave enough space for concurrent trials. The verifier uses Docker's normal allocation. No daemon changes or network pruning are necessary.

The host Team Harness wheel includes `vendor/docker-subnets.patch` on the revision in `wheels.json`. It uses Docker's normal allocation when the setting is absent. To reproduce it, apply the patch at that revision and run `uv build --wheel --no-sources`.

The launcher clears inherited `PYTHONHOME` and `PYTHONPATH` before calling the packaged Harbor runtime. The independent verifier uses `tests/requirements.lock` to constrain its public Python dependencies on both CPU architectures. When updating a judge, check the installed CLI version and refresh its artifact digest together.
