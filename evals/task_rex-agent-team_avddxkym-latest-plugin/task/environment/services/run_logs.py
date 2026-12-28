"""Add the Actions run archive to the local forge before it registers its routers."""

from io import BytesIO
from pathlib import Path
import re
from zipfile import ZipFile, ZIP_DEFLATED

from app.api.actions import (
    get_workflow_run,
    CurrentUser,
    DbSession,
    HTTPException,
    Response,
    _job_log_path,
    list_jobs,
    router,
)


@router.get("/repos/{owner}/{repo}/actions/runs/{run_id}/logs")
async def run_logs(
    owner: str, repo: str, run_id: int, db: DbSession, current_user: CurrentUser
):
    # Reuse Fullsend's access and repository checks. No external requests.
    result = await list_jobs(owner, repo, run_id, db, current_user)
    buffer = BytesIO()
    size = 0
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        for index, job in enumerate(result["jobs"]):
            path = Path(_job_log_path(job["id"]))
            if path.is_symlink() or not path.is_file():
                continue
            size += path.stat().st_size
            if size > 8 * 1024 * 1024:
                raise HTTPException(413, "Run exceeds the local log limit")
            label = re.sub(r"[^a-zA-Z0-9 _.-]", "_", job["name"])[:120]
            archive.write(path, f"{index}_{label}.txt")
    if not size:
        raise HTTPException(404, "No logs for this run")
    return Response(buffer.getvalue(), media_type="application/zip")


@router.get("/repos/{owner}/{repo}/actions/runs/{run_id}")
async def view_run(
    owner: str, repo: str, run_id: int, db: DbSession, current_user: CurrentUser
):
    data = await get_workflow_run(owner, repo, run_id, db, current_user)
    data["jobs_url"] = (
        f"https://forge.test/api/v3/repos/{owner}/{repo}/actions/runs/{run_id}/jobs"
    )
    return data


# Fullsend's response model drops jobs_url. Register the enriched GET first.
router.routes.insert(0, router.routes.pop())


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host="127.0.0.1",
        port=443,
        ssl_certfile="/tmp/lab.crt",
        ssl_keyfile="/tmp/lab.key",
    )
