"""Stage Harbor's team plugin from the single frozen task copy, never the host checkout."""

import errno
import hashlib
from pathlib import Path
import shutil
import tempfile


def manifest(root):
    """Reject links and include file modes that matter to the launcher."""
    if root.is_symlink() or not root.is_dir():
        raise SystemExit(f"Invalid plugin directory {root}")
    records = {}
    for path in root.rglob("*"):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise SystemExit(f"Unexpected plugin entry {path}")
        if path.is_file():
            records[path.relative_to(root)] = (
                hashlib.sha256(path.read_bytes()).digest(),
                bool(path.stat().st_mode & 0o111),
            )
    if not records:
        raise SystemExit("Missing frozen plugin files")
    return records


def stage(task):
    """Publish an intact copy atomically. Leave any locally changed copy untouched."""
    source = task / "environment" / "plugin"
    target = task / "team" / "plugins" / "rex-agent-team"
    for parent in [task, source.parent, target.parent.parent, target.parent, target]:
        if parent.is_symlink():
            raise SystemExit(f"Refusing linked staging path {parent}")
    expected = manifest(source)
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            candidate = Path(tmp) / "plugin"
            shutil.copytree(source, candidate, symlinks=True)
            if manifest(candidate) != expected:
                raise SystemExit("Incomplete plugin copy")
            try:
                candidate.rename(target)
            except OSError as error:
                # Another launcher may have published first. Require an exact match below.
                if error.errno not in (errno.EEXIST, errno.ENOTEMPTY):
                    raise
    if manifest(target) != expected:
        raise SystemExit(
            f"Staged plugin differs from the frozen task. Inspect {target}"
        )


if __name__ == "__main__":
    stage(Path(__file__).resolve().parent)
