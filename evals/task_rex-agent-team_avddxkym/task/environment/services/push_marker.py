"""Execute the pinned CI push marker without giving workflow code a forge shell."""

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
import re
import subprocess

WORKFLOW = ".github/workflows/ci.yml"


def run_marker(command, steps):
    """Only the opening workflow's single literal echo is supported in the forge."""
    # No shell, expansion or option parsing. Reject nonliteral workflow steps.
    message = re.fullmatch(r'echo "((?!-)[^"\x60$\\\r\n\x00]+)"', command)
    if not message or len(steps) != 1 or steps[0].get("run") != command:
        return "failure", "Unsupported or modified CI marker\n"
    result = subprocess.run(
        ["/bin/echo", message[1]], capture_output=True, text=True
    )
    return ("failure" if result.returncode else "success"), result.stdout + result.stderr


async def serve(repo, opening):
    """Process actual push jobs and let Fullsend aggregate the workflow result."""
    import yaml
    from sqlalchemy import select, text

    from app.api.actions import _job_log_path
    from app.database import async_session
    from app.models.actions import Workflow, WorkflowJob, WorkflowRun
    from app.models.repository import Repository
    from app.services.workflow_scheduler import check_run_completion

    disk = Path("/tmp/ghdata/repos/admin") / (repo + ".git")

    def workflow(sha):
        if not re.fullmatch("[0-9a-f]{40}", sha):
            raise ValueError("Invalid workflow revision")
        return subprocess.check_output(["git", "show", f"{sha}:{WORKFLOW}"], cwd=disk)

    original = workflow(opening["base_sha"])
    marker = yaml.safe_load(original)["jobs"]["merged"]
    (step,) = marker["steps"]
    command = step["run"]
    query = (
        select(WorkflowJob, WorkflowRun)
        .join(WorkflowRun, WorkflowRun.id == WorkflowJob.run_id)
        .join(Workflow, Workflow.id == WorkflowRun.workflow_id)
        .join(Repository, Repository.id == WorkflowRun.repo_id)
        .where(
            Repository.name == repo,
            Repository.disk_path == str(disk),
            Workflow.repo_id == Repository.id,
            Workflow.path == WORKFLOW,
            WorkflowRun.head_branch == opening["base_ref"],
            WorkflowRun.event == "push",
            WorkflowRun.status == "in_progress",
            WorkflowJob.run_attempt == WorkflowRun.run_attempt,
            WorkflowJob.job_key == "merged",
            WorkflowJob.status == "queued",
            WorkflowJob.runner_id.is_(None),
        )
    )
    while True:
        async with async_session() as db:
            # Recheck under the write lock so a concurrent cancellation wins.
            if (await db.execute(query.limit(1))).first():
                await db.rollback()
                await db.execute(text("BEGIN IMMEDIATE"))
                for job, run in (await db.execute(query)).all():
                    job.started_at = datetime.now(timezone.utc)
                    job.runner_name = "local-push-marker"
                    try:
                        if workflow(run.head_sha) != original:
                            raise ValueError("CI workflow changed since the opening")
                        state, output = run_marker(command, job.steps)
                    except (OSError, ValueError, subprocess.CalledProcessError) as error:
                        state, output = "failure", f"Marker failed: {error}\n"
                    log = Path(_job_log_path(job.id))
                    log.parent.mkdir(parents=True, exist_ok=True)
                    log.write_text(f"{run.head_sha} attempt {run.run_attempt}\n{output}")
                    job.status, job.conclusion = "completed", state
                    job.completed_at = datetime.now(timezone.utc)
                    job.steps = [
                        dict(s, status="completed", conclusion=state) for s in job.steps
                    ]
                    await db.flush()
                    await check_run_completion(db, run.id)
                await db.commit()
        await asyncio.sleep(1)


if __name__ == "__main__":
    seed = Path("/seed")
    repo = json.loads((seed / "manifest.json").read_bytes())["work_repo"].split("/")[-1]
    asyncio.run(serve(repo, json.loads((seed / "initial-state.json").read_bytes())))
