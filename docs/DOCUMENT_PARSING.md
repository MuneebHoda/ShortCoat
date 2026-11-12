# Memory-only applicant documents

## Safe planning failure classifications

The normal HTTP/client path distinguishes `planner_disabled` (planning is not
enabled), `planner_timeout` (the existing deadline expired), `planner_failed`
(provider/configuration failure), and `invalid_profile` (structured output or
grounding validation failed). The first three return 503; invalid profiles return
422. Extraction errors retain their existing codes. Client schema rejection
remains `invalid_response`. Messages are fixed locally; raw provider messages,
document text and model output never enter diagnostics. No automatic retry,
model substitution, deadline increase or successful empty-profile fallback is
introduced. Unknown non-planner failures still return `unavailable`.

The isolated parser can succeed while live planning fails. Successful offline
PDF/DOCX extraction is not proof of live provider readiness; obtain separate
bounded authorization before a synthetic provider request.

Issue #11 provides the ingestion and ownership boundary. The default-off
[setup planner gateway](SETUP_PLANNER.md) implements #29 behind its existing
`Planner` protocol, including source validation, identifier-aware redaction and
bounded repair. Production has no synthetic planner fallback. #31 composes its
private interview handoff and #33 owns the browser flow. No OCR, database content column
or durable recovery is introduced. Existing specifications and confidential
instruction packs remain unchanged.

## HTTP input and no spooling

`POST /api/cv/parse` uses the verified #9 session and same-origin checks **before
reading any body bytes**. Setup ownership includes both the user UUID and an opaque
digest of that particular verified login session. Another user or another login
session for the same user cannot access the state. Submitted user/session IDs are
not accepted.

The input is either:

- `multipart/form-data`: optional `cv` file (PDF/DOCX), optional
  `personalStatement` file (PDF/DOCX), or `personalStatementText` UTF-8 text. A
  statement file and pasted statement cannot be supplied together. Each field may
  occur once; an optional `configuration` JSON text part carries the approved setup
  choices, never a file. Unknown fields fail. File extension, declared PDF/OpenXML media type,
  magic bytes and parser structure must agree. Filenames are validated and discarded.
- `application/json`: optional `personalStatementText` and `configuration`
  properties. `{}` retains the legacy no-document behavior; the browser's configured
  no-document journey sends `{configuration: ...}`. Encoded file uploads are rejected.

Configured setup uses Internal Medicine, applicant/program type, selected styles
and duration, plus optional supplied program name/notes. Interview start must match
the owned setup's choices; it does not receive another copy of the uploads or notes.

Each file is limited to **5 MiB (5,242,880 bytes)** while receiving its data. The
handler counts all raw ASGI frames, including empty frames, and checks lengths
before extending owned buffers. It never calls `UploadFile`, `File`,
`request.form()`, `request.body()` or the framework multipart parser. The pinned
Starlette 1.10.0 multipart implementation creates `SpooledTemporaryFile` at file
header completion, with a 1 MiB spool threshold; reading it later would be too late.
Instead, direct python-multipart callbacks write only into bounded bytearrays.
Truncation, duplicate fields/headers, extra epilogue and incomplete boundaries fail.

These additional bounds are processing safeguards, not new interview policy:

| Resource | Limit |
| --- | --- |
| Pasted or extracted text, per document | 512 KiB encoded as UTF-8 |
| Multipart parts | 3 |
| Boundary / filename | 70 / 255 bytes |
| Part headers | 16, at most 8 KiB |
| Total framing overhead | 64 KiB |
| Whole body | 2 × 5 MiB + 512 KiB + 64 KiB |
| Encoded JSON body | 6 × 512 KiB + 64 KiB, allowing JSON escapes; decoded text remains 512 KiB |
| Raw ASGI frames / receive deadline | 4,096 / 15 seconds |
| Active ingestion operations per process | 2 |

Responses contain only the student's validated review profile, opaque setup ID,
removable fact IDs/current display paths and extraction outcomes. They never return
original uploads, extracted text, derived questions, hidden instructions or evaluator
inputs. Responses use `Cache-Control: no-store`, `Pragma: no-cache`, `Vary: Cookie`.
Errors contain fixed codes/messages, without filenames, parser details or private
exception chains. Failed/cancelled response delivery discards its setup and clears
the response's owned JSON bytes.

Neither document is required. With neither, the response explicitly has no profile;
no planner is called. With documents, an absent planner yields unavailable after
safe validation/extraction and discards the request's content. Empty/scanned/low-text
PDFs have an explicit insufficient-text outcome; no OCR or model fallback occurs.
An explicitly injected mock planner is used only in tests.

## Browser review operations

Issue #33 adds fixed-path operations over the same verified session and setup store:

| Operation | JSON request | Response |
| --- | --- | --- |
| `POST /api/cv/review` | `{setupId}` | Current review envelope described above |
| `POST /api/cv/remove` | `{setupId, factIds}` | Updated review envelope |
| `POST /api/cv/discard` | `{setupId}` | `204`, empty body |

Authentication and same-origin validation precede body reads. JSON bodies are at
most 64 KiB, with the existing bounded frame count and 15-second receive deadline.
Duplicate keys, extra fields, noncanonical UUIDs and incorrectly typed fact IDs
fail with fixed errors. Removal accepts at most 512 IDs, each following the core
`FactId` contract; duplicates or unsupported source IDs are rejected without mutation.
All responses carry the existing no-store headers; response-owned profile bytes are
released after delivery, including failed delivery.

Review/removal return indistinguishable `404 not_found` errors for absent, expired
or foreign setups. Removal unions with previously confirmed removals and does not
extend the absolute setup deadline. Discard is idempotent and acknowledges absent
or foreign IDs without revealing ownership. It atomically removes only the caller's
matching current setup/reservation, so stale cleanup cannot erase a newer upload.
It never closes a claimed interview lease. A browser abort or closed tab alone is
not a guaranteed delivery of discard; the existing bounded server expiry remains
the cleanup safety boundary.

## Bounded document extraction

The locked parser dependencies are `pypdf==6.21.4`, `python-docx==1.2.0`,
`lxml==6.1.3` and `python-multipart==0.0.33`. A disposable Python worker receives
bytes on stdin and returns bounded text/structural metadata on stdout. Private
content never enters command arguments, environment variables, task names or paths.
Workers run with isolated Python imports and bytecode writes disabled, minimal
environment, suppressed child diagnostics and no temporary files. Known parser
APIs consume `BytesIO`; archive members are never extracted to the filesystem.

Each worker has a 3-second CPU limit, a 10-second parent deadline, bounded pipe
output, disabled core dumps and zero regular-file output allowance. Audit guards
reject Python filesystem writes, network sockets and external process launches.
Linux has a 512 MiB address-space ceiling. macOS reserves a very large virtual
address map even for small processes, so its worker instead limits growth to
256 MiB above the measured imported baseline; the parent also checks that owned
child's RSS against 256 MiB every 5 ms. Missing resource enforcement fails closed.
RSS sampling can overshoot between checks; this is not an absolute hard RSS cap
or a general native-code sandbox. CPU, address growth, decoder work and deadline
limits apply independently. Cancellation kills and joins the owned worker and its
pipe tasks before returning; repeated cancellation cannot abandon it.

PDF validation uses strict structure/xrefs, at most 100 pages, bounded pypdf
decoder/parsing work and an explicit bounded Flate preflight that rejects invalid,
truncated or trailing compressed streams. It checks all registered objects for
active actions/attachments and rejects encrypted PDFs. JavaScript, embedded files,
launch actions and unsupported active constructs fail; only text is extracted.
Fewer than 300 extracted characters produces `insufficient_text`, matching the
source's later PDF-model-path threshold without implementing that path.

DOCX validation checks ZIP structure, duplicate/unsafe names, CRC and actual streamed
expansion before python-docx loads it: at most 256 members, 32 MiB total expanded,
8 MiB per member and 100:1 compression ratio. Required OpenXML parts and content
types must match DOCX. Macros, embedded executables/nested containers, external
relationships and unsupported payloads fail. XML preflight forbids DTD/entities and
bounds elements/depth (100,000 / 64). Extraction walks paragraphs and nested tables
without expanding merged-cell grids; text output is bounded. External resources
are never followed. These conservative feature restrictions can reject documents
that need to be re-exported as ordinary text PDFs/DOCX.

## Profiles, provenance and removal

`core/matchwise_core/schemas/cv.py` preserves Technical Specification §7.4's
`CvProfile`: education, experiences, research, awards, skills/languages, interests,
gaps/transitions and talking points. Models are frozen, strict, camelCase and have
private representations. Untrusted callers use the sanitized `.parse()` boundary,
which revalidates constructed models and rejects unknown fields/identifiers.

`PlannerInput` carries raw text and optional validated setup choices as **data
only**. It has no system/tool/control, provider/model, path or destination fields.
`PlannerOutput` requires the profile,
source references for live fragments and dependencies for derived talking points.
Unknown references, missing provenance and cycles fail. Each setup has an immutable
original fact registry: source IDs plus stable IDs for scalar research/skill/interest
facts. Public paths refer to the current camelCase review projection; IDs retain
their original identity after filtering and are scoped to that setup UUID.

Removing a fact transitively removes dependent hooks, live questions, red flags and
inferred-context fragments. Reviewed profiles may have fewer than three hooks after
removal; source profiles still require the supplied three-to-six hook contract.
Evaluator originals remain separate and unchanged, as approved in decision 5.
`OwnedSetup.live()` cannot include the original files or raw extracted text.

Schemas forbid direct-identifier fields and recognizable email, phone, address,
personal URL, government-ID and birth-date forms. A planner with a profile must
explicitly supply its excluded-identifier inventory; known applicant names from
that inventory are rejected wherever they recur in profile/live fragments.
Structural validation cannot discover every arbitrary name hidden inside prose or
prove complete semantic provenance. #29 adds recognized-name redaction and
conservative extractive source validation before these existing schemas, with
synthetic regression tests. It remains explicitly disabled by default; universal
identifier recognition or truth verification is not claimed.

## Memory ownership and handoff

The absolute deadline is initial setup creation plus **1,800 seconds**; reads,
removals and retries never extend it. A newer upload invalidates the old generation,
so a slower response cannot overwrite its replacement. There are at most eight
retained setups/leases and a 96 MiB retained-content budget per API process; claimed
leases continue to occupy that budget. An expiry task and every store operation
remove expired entries. Logout eagerly clears its session's setup/lease references,
even if durable revocation then fails; subsequent requests independently revalidate
durable session expiry/revocation and invitation status.

The browser operations reuse `CvService.review/remove/discard`; the typed `claim`
interface remains server-only. `claim` authenticates again, removes the entry atomically and yields
one bounded `SetupLease`. Repeated/concurrent claims fail. Its context manager closes
on success, error, timeout or cancellation; expiry/logout/shutdown also close held
leases. Consumers must not retain independent aliases beyond their assigned phase.
Cleanup drops owned references, including failed-request traceback locals; it does
not promise physical zeroization of Python-managed or operating-system memory.

This process-local design has no recovery after restart and needs the separately
reviewed routing/scaling composition in OD-11. The approved #31 adapter reuses the
verified request/session and one-time claim, transfers into its existing bounded
ticket, and closes the setup lease in the same task. Evaluator originals have a
separate private field; they never enter `LiveContext`. Destructive consumption,
no replay and the existing 600-second ticket bound remain. See
[Interview flow](INTERVIEW_FLOW.md) for configuration and release limits.

## Verification

Run the documented locked installation and standard Python suite. The focused
commands are:

```sh
uv run --all-packages --locked pytest -q core/tests/test_cv_schemas.py web/tests/test_cv_ingestion.py web/tests/test_cv_parser.py web/tests/test_cv_store.py web/tests/test_cv_service.py web/tests/test_cv_http.py web/tests/test_cv_review_http.py
uv run --all-packages --locked pytest --cov --cov-report=term-missing --cov-report=xml
```

Tests construct synthetic documents in memory. Real request tests exercise direct
multipart ingestion with spool/form/file/tempfile/filesystem and SQL-write spies;
pipe descriptors are distinguished from filesystem writes. Real extraction workers
exercise kernel CPU/address-space enforcement, malformed formats, compression/XML,
active payloads, output bounds and cancellation. HTTP tests use the real #9
authentication/session store on owned disposable PostgreSQL. No real applicant
content or live vendor is used. Exact local/remote results belong to the issue PR.

References: [pypdf security](https://pypdf.readthedocs.io/en/6.21.4/user/security.html),
[pypdf configuration](https://pypdf.readthedocs.io/en/6.21.4/modules/configuration.html),
[python-docx document API](https://python-docx.readthedocs.io/en/latest/api/document.html),
[multipart streaming callbacks](https://multipart.fastapiexpert.com/),
[Apple process memory ABI](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/sys/proc_info.h).
