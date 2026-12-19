"""Use this task's configured CLI proxy, independent of the paid judge."""

import os
from pathlib import Path
import runpy
from run_team import HERE, check_endpoint, proxy_pair, settings


def main():
    url, key = proxy_pair(settings(HERE / ".env") if (HERE / ".env").is_file() else {})
    if not key or check_endpoint(url).scheme != "https":
        raise RuntimeError(
            "The review worker needs an HTTPS CLI proxy in the task .env"
        )
    os.environ.update(LANE_PROXY=url, LANE_PROXY_KEY=key, GYM_FORGE="1")
    if not os.environ.get("GYM_OCR_SOURCE"):
        raise RuntimeError("Missing trusted Open Code Review checkout")
    runpy.run_path(str(Path(__file__).with_name("review.py")), run_name="__main__")


if __name__ == "__main__":
    main()
