# Frozen Rex evaluations

Run `./start.sh` in either eval folder. Your existing `.env` and jobs stay there. The outer `start.sh` forwards to the same entry point for SE. Each package carries its own runtime wheels, Docker recipes, instructions, grader and initial files. Supply model credentials outside the package. Internet is required for public build dependencies.

* [Startup roll call](task_rex-agent-team_58ducgv3/task/README.md) starts all eleven seats on a Rex lane beside the recorded services, and ends when the orchestrator has a pong from all ten workers.
* [User Model](task_rex-agent-team_avddxkym/task/README.md) includes the historical board, attachment, Git history and service inputs. Use its launcher on a Docker host that supports the native lane and services. A hosted executor limited to one team image cannot start this scenario.

Keep credentials and raw job logs private. To derive another scenario, change the inputs, recompute the manifests, and review the prompt, reference outcomes and grader together in a new task. Preserve the original snapshots.

Run `evals/check-judge-image.sh IMAGE` from the repository root to check the installed judge CLIs and their update settings offline after building either verifier.
