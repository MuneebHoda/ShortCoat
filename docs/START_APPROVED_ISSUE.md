# Start an approved issue

Use this guide for one explicitly approved GitHub issue in private
`MuneebHoda/ShortCoat`. The repository continues on its current plan: CI is
automatic, while issue approval, scope review and the merge decision are human
responsibilities. `status:ready` records approval; a label alone does not grant it.

The imported `codex-tasks/` files remain unchanged planning references. Their
missing `.agent/PLANS.md`, obsolete numbered AGENTS sections and `mX-*` branches
do not describe the active workflow. No ExecPlan file or new planning framework
is required by this guide.

## Workflow

1. Read the approved issue, including acceptance criteria, allowed/prohibited
   paths, FR IDs, dependencies and stop conditions. Read [AGENTS.md](../AGENTS.md),
   especially **Source of truth**, **Working agreement**, **Privacy and safety
   invariants (must be defended by tests)** and **Deliverables for each issue**.
2. Fetch and inspect Git status, branch history and any existing PR. Preserve
   human edits. For a new issue, branch from current `main` using
   `agent/<issue-number>-<description>`; do not write directly to `main`.
3. Identify relevant requirements in [PRD](PRD.md) under **7. Functional
   requirements**, architecture in [Technical Specification](TECHNICAL_SPEC.md),
   and any applicable [Prompt Architecture](PROMPT_ARCHITECTURE.md) rules. Check
   [open decisions](OPEN_DECISIONS.md) and path-specific instructions. Before
   editing, state affected files, implementation approach and verification.
   Obtain approval for scope or architecture changes; do not invent missing
   contracts.
4. Implement the approved scope with behavior and failure-path tests. Run the
   applicable commands in [README: Checks](../README.md#checks), including the
   standard Python suite for Python changes. After two unsuccessful repairs of
   the same error, stop and report the command, evidence and suspected cause.
5. Push the issue branch and open a draft PR using the
   [PR template](../.github/PULL_REQUEST_TEMPLATE.md). Link the issue, report local
   results, and inspect GitHub Actions for the exact pushed commit. Hand off the
   PR, commit SHA, scope, privacy/dependency effects, results and remaining
   limitations to a human reviewer. Leave approval, merge and deployment to
   authorized humans.

## Copyable prompt

Replace the angle-bracket fields before using this prompt:

```text
Implement approved issue #<issue-number> in MuneebHoda/ShortCoat.
Human-approved scope: <approval reference and acceptance criteria>.
Relevant requirements: <FR IDs and source sections>.
Allowed paths: <paths>. Prohibited changes: <boundaries>.
Dependencies and stop conditions: <issue-specific constraints>.

Read the issue, AGENTS.md (Source of truth, Working agreement, Privacy and safety
invariants (must be defended by tests), Deliverables for each issue), relevant
authoritative documents, docs/OPEN_DECISIONS.md and path-specific instructions.
Fetch and inspect current Git/PR state, preserving existing work. Use
agent/<issue-number>-<description> for this issue; never push directly to main.

Before editing, state the affected files, implementation approach and planned
verification. Then implement the approved scope. Ask for approval only if the
scope or architecture needs to change; report missing contracts without inventing
them. Add appropriate behavior and failure tests, and run README.md's Checks
commands that apply. Stop after two unsuccessful repairs of the same error.

Push the branch and open a draft PR using .github/PULL_REQUEST_TEMPLATE.md,
linking this issue. Inspect CI for the exact pushed commit. Report the PR URL,
commit SHA, changes, local and remote results, privacy/dependency effects and
remaining limitations. Leave the PR unmerged for human review and merge decision.
Do not self-approve, merge, deploy or start another issue.
```
