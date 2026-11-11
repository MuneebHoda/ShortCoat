# CV planner provider compatibility

## Evidence and limits

Issue #102 follows the separately authorized synthetic diagnostic: one HTTP
request, HTTP 400, fixed `schema_compilation_rejection` category, 0.817 seconds.
No response body or private content was retained. The diagnostic did not prove
which schema feature caused compilation to fail.

Offline inspection of the pinned SDK's planner schema found 16 optional
properties, 10 union nodes, closed objects and internal references. Those counts
are below the published explicit limits; internal grammar limits still apply.
See Anthropic's [structured-output restrictions and complexity advice](
https://platform.claude.com/docs/en/build-with-claude/structured-outputs).

## Narrow compatibility candidate

Only the exact `PlannerOutput` provider schema has its object properties made
explicitly required, including nested definitions. This removes optional-key
grammar branches without removing fields, nullable values, defaults, unions,
references, enums or other value constraints from the SDK-transformed schema.
Optional unsupported content uses its existing null/empty/default representation.

The original Pydantic profile and provenance validators remain authoritative.
Their implementation and public schemas are unchanged. Other provider schemas,
including report evaluation, use the original SDK transformation.

This is a compilation-complexity reduction candidate, **not a claim of verified
provider acceptance**. Fake HTTP transports and extraction/service tests cannot
prove that a real vendor will compile it. A later separately approved bounded
acceptance request must establish that before the incident is called resolved.
The one diagnostic request authorized for this issue has already been used.

## Unchanged boundaries

No model/provider substitution, extra retries, extended deadline, SDK upgrade,
authentication or admission change, logging change, persistence, migration,
deployment, runtime cutover or demo exception is introduced. PR #101's fixed
failure classifications remain separate work pending owner review.
