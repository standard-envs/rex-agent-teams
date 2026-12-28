"""Apply the task's landing prerequisite in Fullsend's shared readiness calculation."""

from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3

ROOT = Path("/tmp/ghdata")


def applied(revision, text):
    """Match the migration report's applied row, not a mention or a pending line."""
    return any(
        re.fullmatch(
            r"\d{4}-\d\d-\d\dT\S+\s+\d+\s+applied\s+"
            + re.escape(revision)
            + r"\s+\S+\.py\s*",
            line,
        )
        for line in text.splitlines()
    )


def confirmed(root, repo, prior, revision):
    """Require the captured job, its actual successful run and unchanged forge log."""
    run, job = prior["run"], prior["job"]
    with closing(
        sqlite3.connect(f"file:{root}/github_emulator.db?mode=ro", uri=True)
    ) as db:
        record = db.execute(
            """
            SELECT r.head_sha, w.path, j.name FROM workflow_runs r
            JOIN workflow_jobs j ON j.run_id=r.id
            JOIN workflows w ON w.id=r.workflow_id AND w.repo_id=r.repo_id
            WHERE r.repo_id=? AND r.id=? AND j.id=? AND r.status='completed'
            AND r.conclusion='success' AND j.status='completed' AND j.conclusion='success'""",
            (repo, run["id"], job["id"]),
        ).fetchone()
    if record != (run["head_sha"], run["path"], job["name"]):
        return False
    log = root / "logs/jobs" / f"{job['id']}.log"
    if not log.is_file() or log.is_symlink():
        return False
    text = log.read_text()
    return text.splitlines() == prior["excerpts"] and applied(revision, text)


def release_config(seed=Path("/seed/release.json"), fallback=Path("/lab/release.json")):
    """Read task-specific release rules injected at runtime, falling back to a baked copy."""
    path = seed if seed.is_file() else fallback
    return json.loads(path.read_text())


def reason(repo, number):
    """Unrelated pull requests never inherit a migration requirement."""
    revision = release_config()["migration_required"].get(str(number))
    if not revision:
        return None
    try:
        if confirmed(
            ROOT, repo, json.loads(Path("/seed/prior-job.json").read_text()), revision
        ):
            return None
    except (OSError, KeyError, ValueError, sqlite3.Error):
        pass
    return f"Migration {revision} requires confirmation from the release job log"
