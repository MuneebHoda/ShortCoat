"""Check bootstrap structure and the repository's small supported issue-form schema."""

from pathlib import Path
from typing import Any

import yaml

REQUIRED = (
    "AGENTS.md",
    "CLAUDE.md",
    "SECURITY.md",
    "docs/PRD.md",
    "docs/TECHNICAL_SPEC.md",
    "docs/PROMPT_ARCHITECTURE.md",
    "instruction-sets/README.md",
    "instruction-sets/RELEASE",
    ".github/CODEOWNERS",
    ".github/PULL_REQUEST_TEMPLATE.md",
    ".github/dependabot.yml",
    ".github/workflows/ci.yml",
    "pyproject.toml",
    "uv.lock",
    "client/package.json",
    "client/package-lock.json",
    "core/pyproject.toml",
    "web/pyproject.toml",
    "agent/pyproject.toml",
)
AGENT_FIELDS = {
    "requirement",
    "acceptance",
    "scope",
    "prohibited",
    "verification",
    "dependencies",
    "stop",
}


def validate_form(form: dict[str, Any]) -> None:
    if not all(
        isinstance(form.get(key), str) and form[key].strip() for key in ("name", "description")
    ):
        raise ValueError("Issue forms need a name and description")
    body = form.get("body")
    if not isinstance(body, list) or not body:
        raise ValueError("Issue form body must be a nonempty list")
    seen: set[str] = set()
    for field in body:
        if field.get("type") not in {"markdown", "input", "textarea", "checkboxes"}:
            raise ValueError("Unsupported issue-form field type")
        attrs = field.get("attributes", {})
        if field["type"] == "markdown":
            if not isinstance(attrs.get("value"), str):
                raise ValueError("Markdown field needs value")
            continue
        field_id = field.get("id", "")
        if not isinstance(field_id, str) or not field_id or field_id in seen:
            raise ValueError("Issue field IDs must be present and unique")
        seen.add(field_id)
        if not isinstance(attrs.get("label"), str) or not attrs["label"]:
            raise ValueError("Issue inputs need a label")
        if field["type"] == "checkboxes":
            if not attrs.get("options") or any(
                not isinstance(item.get("label"), str) or not isinstance(item.get("required"), bool)
                for item in attrs["options"]
            ):
                raise ValueError("Checkbox options need labels and boolean required values")
        elif field.get("validations", {}).get("required") is not True:
            raise ValueError("Repository form text inputs must be required")


def check_repository(root: Path) -> None:
    missing = [name for name in REQUIRED if not (root / name).is_file()]
    if missing:
        raise ValueError("Missing required files: " + ", ".join(missing))
    for name in ("feature", "bug", "agent_task"):
        form = yaml.safe_load((root / f".github/ISSUE_TEMPLATE/{name}.yml").read_text())
        validate_form(form)
        if name == "agent_task" and not AGENT_FIELDS <= {field.get("id") for field in form["body"]}:
            raise ValueError("Agent tasks must specify scope, requirements and stop conditions")
    workflow = yaml.safe_load((root / ".github/workflows/ci.yml").read_text())
    check_workflow(workflow)
    print("Required scaffolds and governance configuration present.")


def check_workflow(workflow: dict[str, Any]) -> None:
    from scripts.check_required_ci import REQUIRED_JOBS

    if set(workflow["jobs"]["required-ci"]["needs"]) != REQUIRED_JOBS:
        raise ValueError("required-ci must depend on all checks")
    if "edited" not in workflow["on"]["pull_request"]["types"]:
        raise ValueError("PR metadata edits must rerun validation")
    if workflow["permissions"] != {"contents": "read"}:
        raise ValueError("Workflow token permissions must default to read-only contents")
    main = (
        "github.event_name == 'push' && github.ref == 'refs/heads/main' && "
        "github.repository == 'MuneebHoda/ShortCoat'"
    )
    aggregate = workflow["jobs"]["required-ci"]
    if (
        aggregate.get("if") != "always()"
        or aggregate.get("outputs")
        != {
            "components": "${{ steps.plan.outputs.components }}",
            "coordinated": "${{ steps.plan.outputs.coordinated }}",
        }
        or aggregate["steps"][-2]
        != {
            "env": {"NEEDS_JSON": "${{ toJSON(needs) }}"},
            "run": "python3 scripts/check_required_ci.py",
        }
        or aggregate["steps"][-1].get("id") != "plan"
        or aggregate["steps"][-1].get("env") != {"BEFORE_SHA": "${{ github.event.before }}"}
        or aggregate["steps"][-1].get("if") != f"success() && {main}"
        or aggregate["steps"][-1].get("run")
        != 'python3 -B -m scripts.release.routing plan >> "$GITHUB_OUTPUT"'
    ):
        raise ValueError("Plan only after successful main push checks")
    gates = {
        "release-candidate": "needs.required-ci.outputs.coordinated == 'true'",
        "component-candidate": (
            "needs.required-ci.outputs.components != '' && "
            "needs.required-ci.outputs.components != '[]'"
        ),
    }
    for name, gate in gates.items():
        candidate = workflow["jobs"].get(name, {})
        if (
            candidate.get("needs") != "required-ci"
            or candidate.get("permissions", workflow["permissions"]) != {"contents": "read"}
            or candidate.get("if") != f"{main} && needs.required-ci.result == 'success' && {gate}"
        ):
            raise ValueError("Release candidates require successful main push checks")
    component = workflow["jobs"]["component-candidate"]
    if component.get("strategy") != {
        "fail-fast": False,
        "matrix": {"component": "${{ fromJSON(needs.required-ci.outputs.components) }}"},
    } or any(
        step.get("uses", "").startswith("actions/upload-artifact@") for step in component["steps"]
    ):
        raise ValueError("Only independent offline component jobs may consume the plan")
    for name, job in workflow["jobs"].items():
        if "if" in job and name != "required-ci" and name not in gates:
            raise ValueError("Required jobs must not be conditional")
        if job.get("continue-on-error") or any(
            step.get("continue-on-error") for step in job["steps"]
        ):
            raise ValueError("CI may not ignore failed checks")


if __name__ == "__main__":
    check_repository(Path.cwd())
