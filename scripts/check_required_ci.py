"""Fail the aggregate check when any required job is absent, skipped or failed."""

import json
import os

REQUIRED_JOBS = {"python", "client", "governance", "security", "dependencies"}


def validate_results(results: dict[str, dict[str, str]]) -> None:
    if set(results) != REQUIRED_JOBS:
        raise ValueError("The aggregate must depend on every required job")
    if any(job.get("result") != "success" for job in results.values()):
        raise ValueError("All required jobs must succeed; skipped/cancelled jobs fail")


if __name__ == "__main__":
    validate_results(json.loads(os.environ["NEEDS_JSON"]))
    print("Every required job passed.")
