# Shared instruction loader

`load_instruction_sets(root, enabled_specialties=...)` is the server-only entry
point for both web and agent code. It validates one in-memory file snapshot before
returning an immutable `InstructionSets` bundle; it does not log content, create an
API, select questions or start an agent.

```python
from pathlib import Path
from matchwise_core.instructions import DEVELOPMENT_SPECIALTIES, load_instruction_sets

instructions = load_instruction_sets(
    Path("instruction-sets"), enabled_specialties=DEVELOPMENT_SPECIALTIES
)
version = instructions.instruction_version
```

## Availability and content boundaries

The explicit development set contains only `internal-medicine`, as approved in
issue #2. The source registry remains unchanged. The bundle reports the enabled
IDs and `disabled_active_specialty_ids`, currently including General Surgery.
Without an explicit set, the loader validates every registry-active specialty and
fails on missing Surgery content. Explicitly enabling it also fails. Unknown,
inactive, duplicate or empty enabled selections are rejected.

Private runtime data is in `core` and the read-only `specialties` mapping. The
models mirror the supplied YAML, with frozen fields, tuple sequences and read-only
nested mappings. Markdown is immutable text. Content does not appear in object
representations. `InstructionLoadError` exposes only a relative file, sanitized
field path and fixed error code; parser inputs, dynamic unknown keys and chained
raw errors are excluded from normal diagnostics.

Only `public_specialties` is a public metadata projection. Each entry contains
`id`, `name` and effective `status`; it contains no bank, rubric or prompt fields.
Never serialize the private bundle to a response or import the content into the
client. Issue #23 owns the actual public endpoint, and #46 owns cross-layer
disclosure checks; this loader does not implement those future gates.

## Validation contract

Required files are `RELEASE`, `specialties.yaml`, seven core YAML files, three core
Markdown files and four YAML/two Markdown files for each enabled specialty, as
listed in the supplied instruction README. YAML uses safe construction and rejects
duplicate keys. Required Markdown must contain non-whitespace text. Unknown runtime
YAML/Markdown files under core or enabled pack directories are rejected; README and
AGENTS files are excluded at every level. Runtime symlinks/out-of-root paths are
rejected.

Validation covers strict scalar types, enums, IDs, unique identifiers, required
mapping keys, budgets, scale/weights and cross-file identity/reference consistency.
It retains actual format distinctions: paired follow-ups contain wording rather
than item IDs, score keys are strings, APP can have zero weight, and
`COMM_DELIVERY` is a supplied optional-item measurement marker. Fixed/excluded item
IDs, domain references, variants and optional-source references must resolve.
Settled draw/probing-related configuration follows Prompt Architecture; question
selection, exhaustion handling and live-plan projection remain issue #5.

## Deterministic version

`instruction_version = RELEASE.strip() + "+" + sha256(runtime_content)[:8]`.
`RELEASE` is a validated nonempty label and supplies the prefix, not digest input.
The digest includes `specialties.yaml`, all required core runtime files and all
required enabled-specialty runtime files. It excludes unselected specialty files,
README/AGENTS files and unrelated non-runtime files. The selected IM contract has
17 digest files, listed by `runtime_files`.

For each relative POSIX path in lexical order, hash these bytes in order:

1. Eight-byte unsigned big-endian UTF-8 path length, then the UTF-8 path.
2. Eight-byte unsigned big-endian content length, then the UTF-8 content.

Decode source files strictly as UTF-8 and canonicalize CRLF/CR to LF before both
validation and hashing. Preserve all other characters and whitespace; comments in
runtime files therefore affect the hash. Length framing prevents ambiguous
concatenation. Absolute paths, filesystem order, timestamps and platform newline
conventions do not affect the version. Hash the same in-memory snapshot that was
validated, with no second filesystem read.

Changing the registry, selected runtime content or release label changes the
version. Malformed/missing content produces an error instead of a version. The
loader never modifies the source packs or bumps their release.
