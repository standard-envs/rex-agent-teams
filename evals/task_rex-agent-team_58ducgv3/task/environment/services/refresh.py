"""Refresh same-repository open PRs inside the disposable Fullsend container."""

import os
import sqlite3
import subprocess
import tempfile
from pathlib import Path


def refresh(root):
    db = sqlite3.connect(root / "github_emulator.db", timeout=5)
    try:
        _refresh(db, root)
    finally:
        db.close()


def _refresh(db, root):
    rows = db.execute("""
        SELECT p.id,i.number,r.disk_path,p.base_ref,p.head_ref,p.head_sha
        FROM pull_requests p JOIN repositories r ON p.repo_id=r.id
        JOIN issues i ON p.issue_id=i.id
        WHERE lower(i.state)='open' AND (p.head_repo_id IS NULL OR p.head_repo_id=p.repo_id)
    """).fetchall()
    if not rows:
        raise RuntimeError("No open local PRs")
    for ident, number, path, base, head, recorded in rows:
        folder = Path(path).resolve()
        if not folder.is_relative_to(root.resolve()) or not folder.is_dir():
            raise ValueError("Unexpected repository path")
        if type(number) is not int or number < 1 or head == base:
            raise ValueError("Invalid pull request")
        for name in (base, head):
            subprocess.run(
                ["git", "check-ref-format", "refs/heads/" + name], check=True
            )

        def read(name):
            return subprocess.check_output(
                [
                    "git",
                    "rev-parse",
                    "--verify",
                    "--end-of-options",
                    "refs/heads/" + name + "^{commit}",
                ],
                cwd=folder,
                text=True,
            ).strip()

        before = read(base), read(head)
        with tempfile.TemporaryDirectory() as scratch:
            code = subprocess.run(
                ["git", "merge-tree", "--write-tree", *before],
                cwd=folder,
                stdout=subprocess.DEVNULL,
                env={
                    **os.environ,
                    "GIT_OBJECT_DIRECTORY": scratch,
                    "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(folder / "objects"),
                },
            ).returncode
        if code not in (0, 1) or before != (read(base), read(head)):
            raise RuntimeError(
                "Missing history or a moving branch, retry before grading"
            )
        with db:
            for name, tip in zip((base, head), before, strict=True):
                db.execute(
                    """UPDATE branches SET sha=? WHERE name=? AND repo_id=(
                        SELECT repo_id FROM pull_requests WHERE id=?
                    )""",
                    (tip, name, ident),
                )
            updated = db.execute(
                """UPDATE pull_requests SET mergeable=?,base_sha=?,head_sha=?
                WHERE id=? AND head_sha=? AND head_ref=? AND base_ref=?""",
                (code == 0, before[0], before[1], ident, recorded, head, base),
            )
            if updated.rowcount != 1:
                raise RuntimeError("PR changed, retry before grading")
            # A force push can move the branch while Fullsend keeps advertising the
            # opening pull ref. Lock both input refs while publishing the new head.
            subprocess.run(
                ["git", "update-ref", "--no-deref", "--stdin"],
                input=(
                    f"verify refs/heads/{base} {before[0]}\n"
                    f"verify refs/heads/{head} {before[1]}\n"
                    f"update refs/pull/{number}/head {before[1]}\n"
                ),
                text=True,
                cwd=folder,
                check=True,
            )
        print("PR", number, "clean" if code == 0 else "conflicting")


if __name__ == "__main__":
    refresh(Path("/tmp/ghdata"))
