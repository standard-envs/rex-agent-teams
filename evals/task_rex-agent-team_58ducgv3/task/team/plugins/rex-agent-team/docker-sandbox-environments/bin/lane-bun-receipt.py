"""Read or record an installed Bun tool's checkout-local receipt."""

import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

EXACT_VERSION = re.compile(r"v?(\d+\.\d+\.\d+(?:-[\w.-]+)?(?:\+[\w.-]+)?)", re.ASCII)
PACKAGE_NAME = re.compile(r"(?:@[\w.-]+/)?[\w.-]+", re.ASCII)
# The receipt covers tool inputs and required direct packages. The tool's setup owns transitive installation.
RECEIPT = Path("node_modules/.bun-install-receipt.json")


def digest(content):
    """Hash the exact bytes the installer reads."""
    return hashlib.sha256(content).hexdigest()


def installed_packages(manifest):
    """Read each required direct manifest and verify exact pins."""
    required = manifest.get("devDependencies", {}) | manifest.get("dependencies", {})
    packages = {}
    for name, spec in required.items():
        if name in manifest.get("optionalDependencies", {}):
            continue
        if not PACKAGE_NAME.fullmatch(name) or name in {".", ".."} or name.endswith(("/.", "/..")):
            raise ValueError(f"invalid package name {name}")
        installed = json.loads((RECEIPT.parent / name / "package.json").read_bytes())
        actual_name, actual_version = installed["name"], installed["version"]
        if not isinstance(actual_name, str) or not actual_name or not isinstance(actual_version, str) or not actual_version:
            raise ValueError(f"missing installed name or version for {name}")
        expected_name = name
        if spec.startswith("npm:"):
            expected_name, _, spec = spec[4:].rpartition("@")
        if (exact := EXACT_VERSION.fullmatch(spec)) and (actual_name, actual_version) != (expected_name, exact[1]):
            raise ValueError(f"{name} pinned to {spec} has {actual_name}@{actual_version}")
        packages[name] = {"name": actual_name, "version": actual_version}
    return packages


def current_state():
    """Build the shared receipt from the inputs and installed direct packages."""
    manifest = Path("package.json").read_bytes()
    config = Path("bunfig.toml")
    return {
        "schema": 1,
        "manifest": digest(manifest),
        "lock": digest(Path("bun.lock").read_bytes()),
        "config": digest(config.read_bytes()) if config.exists() else None,
        "packages": installed_packages(json.loads(manifest)),
    }


def record(state):
    """Replace the receipt atomically after a successful setup."""
    RECEIPT.parent.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=RECEIPT.parent, delete_on_close=False) as temp:
        json.dump(state, temp, sort_keys=True)
        temp.flush()
        os.replace(temp.name, RECEIPT)


def main(mode):
    """Check without writes, clear before setup, or record verified state."""
    try:
        if mode == "clear":
            RECEIPT.unlink(missing_ok=True)
            return 0
        state = current_state()
        if mode == "record":
            record(state)
            return 0
        saved = json.loads(RECEIPT.read_bytes())
        return int(saved != state or type(saved["schema"]) is not int)
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as error:
        if mode == "record":
            print(f"lane-ready: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
