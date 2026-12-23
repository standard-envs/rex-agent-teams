# Rex User Model

Start here with Docker configured for Linux amd64, Python 3.11 or later, Git and uv. Allow internet access for public dependencies and base images. The historical task inputs and Python runtime wheels are included. Keep model keys in the run directory, outside the task.

```sh
python3 -I bootstrap.py
./start.sh --setup
# Set the shared model proxy and judge in ../.env.
./start.sh --check
./start.sh --preflight
```

Preflight runs the native setup and checks that the captured world can be restored. Start the paid team separately with `./start.sh`. The default run directory is the parent of this task. The launcher reads settings there, installs dependencies in its own virtual environment and stores results under `jobs/`.

The Git history is committed as four parts under `environment/initial_state/`. The launcher joins them locally, verifies their combined SHA-256 against the frozen opening, and reuses the checked pack on later runs. A normal Git checkout and an SE task download both include the bytes. No historical repository credentials or Git LFS setup are needed.

## Public replay data

The 68-issue board, attachment, Git objects and operator inputs here are public fixtures for this scenario. The pack parts restore the original source history. Their checksums detect changes and provide no confidentiality. Keep personal credentials and live run directories out of the package. Review new captures before publishing them.

## What the launcher builds

* `bootstrap.py` verifies seven initial files, three operator inputs and two service archives. These include the Linear board, its Git attachment, starting refs and history, runtime map and independent change.
* `build.py` builds the isolated application services and the native Rex lane. The launch adapter under `runner/` supplies each run with its own opening. The hub uses `environment/Dockerfile`. Historical inputs stay outside the hub build context.
* Harbor builds a separate grader from `tests/Dockerfile`. Its Python 3.14 packages are frozen in `tests/requirements.lock` independently of the Python 3.13 launcher. After a dependency update, build the grader and run `python -m pip check` in the image. It receives the final evidence archive after the team stops. Use `./replay_checks.sh /path/to/rex_final.tar.gz /new/output/path` for offline checks. This does not call the judge.

This package requires a Docker host that runs the included launcher. The stock single-image hosted team path cannot start the native lane and services. See [REHEARSAL.md](REHEARSAL.md) for the application checks.
