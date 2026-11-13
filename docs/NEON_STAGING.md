# Isolated Neon staging PostgreSQL (#48)

## Confirmed target

The owner confirmed on 2026-11-12 that the **entire** `shortcoat_staging`
project (`shy-tooth-42922431`) is dedicated to staging. Its default branch
`br-weathered-snow-bdei05kd` is named `production`; that is not ShortCoat's future
production environment. The endpoint is `ep-patient-credit-bdp0lv8h`, database
`neondb`, region `aws-us-east-2`. Neon control-plane metadata corroborates these
identifiers. Retain this existing resource; do not create another project merely
to match the proposed names below.

Use the existing SQLAlchemy engine, Psycopg driver and Alembic history. No new
ORM, migration framework, automatic startup DDL or database provisioning is
introduced. This procedure does not authorize a migration or publication.

## 1. Isolated resource and identity

Create a **separate Neon project** named `shortcoat-staging`, with an empty
branch named `staging`, a database named `shortcoat_staging` and a dedicated
role named `shortcoat_staging_owner`. Do not branch from production data or
reuse the demo project. These are proposed names, not resources this PR created.
The owner provisions them, approves region/cost and confirms they are staging-only.
Protect production through separate project membership and credentials.

In Neon Console's **Connect** dialog select those exact resources. For this
single-instance staging milestone choose a **direct** connection (connection
pooling off). The current engine already pools application connections.
Neon recommends a direct endpoint for migrations; a pooled endpoint is not
proof of a separate database or environment.

Use certificate-verifying TLS: `sslmode=verify-full`, with an approved CA
configuration. On a libpq version supporting it, `sslrootcert=system` uses the
runtime's system trust store; otherwise configure the appropriate CA bundle.
Do not disable verification to fix a certificate error. `sslmode=require`
encrypts traffic but alone is not sufficient evidence of certificate validation.
The application engine now enforces `verify-full` for Neon hosts even if the URL
requests weaker TLS, preserves an explicit CA bundle, and otherwise uses system
trust. This is a connection-level safeguard, not an edit to saved secrets.
The strict readiness CLI still rejects an inadequately configured URL so that
operator configuration and application enforcement are both checked.
Do not put the connection string in shell arguments, screenshots or chat.

Record the non-secret Neon project/branch identifiers and **endpoint ID**
independently from Neon Console. The endpoint ID excludes `-pooler`. Matching
an owner-confirmed endpoint/database verifies target identity; a Neon hostname
alone cannot establish that a resource is not production.

## 2. Secret placement

The application secret is **`DATABASE_URL`**, containing the entire Neon
PostgreSQL connection string. Use it only in the dedicated staging Replit
project:

1. **Editor:** Tools → Secrets → add/update `DATABASE_URL` for that staging
   project's development environment. This is an intentional external-database
   override, not a request to change the existing demo project's connection.
2. **Staging publication:** Publishing → Adjust settings → deployment secrets /
   environment variables → set the staging deployment's `DATABASE_URL` to the
   same staging target. Verify its presence in the deployment configuration;
   editor presence does not prove deployment configuration or active revision.
3. Never put it in GitHub/Actions, `.env` committed files, Vite variables, browser
   configuration, release manifests, logs or LiveKit agent secrets.

Do not print `env`, the URL or raw SQLAlchemy exceptions to verify this setup.
Changing a secret does not establish that an already-running process uses it.
This task does not restart the current preview or demo.

## 3. Read-only identity and schema check

From a clean reviewed checkout with the locked dependencies:

```sh
uv run --all-packages --locked python -m scripts.release.staging_database \
  --endpoint-id OWNER_CONFIRMED_ENDPOINT_ID --database shortcoat_staging
```

The command requires the independently confirmed endpoint/database, checks
Neon host identity and `verify-full`, uses `create_metadata_engine()`, checks
client TLS and `SELECT 1` inside a read-only transaction, derives the expected
Alembic head from the repository and calls the existing read-only
`check_database()`. It disposes the engine and prints fixed status codes only.
No migrations, account creation or admission changes occur. An uninitialized
database fails schema verification; that is expected before authorized migration.
The CA, role privileges and Neon project/branch identity still require readback.

For full table, column type/nullability/default, index (including predicates),
primary/foreign/unique key and CHECK-definition comparison, generate a reference
from the **same checkout's migrations on a disposable native PostgreSQL server**.
The existing test fixture never uses the staging URL for its local server.
From the repository root, with test dependencies and PostgreSQL binaries installed:

```sh
PYTHONPATH=web/tests uv run --all-packages --locked python - <<'PY'
import json
from contextlib import contextmanager
from pathlib import Path
from postgres_fixtures import postgres_server
from matchwise_web.db import migrate
from scripts.release.database_schema import schema_signature

with contextmanager(postgres_server.__wrapped__)() as server:
    with server.database() as engine:
        with engine.begin() as connection:
            migrate(connection)  # ONLY the test-owned disposable database
        with engine.connect() as connection, connection.begin():
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            reference = schema_signature(connection)
Path("/tmp/shortcoat-schema-reference.json").write_text(json.dumps(reference))
PY

uv run --all-packages --locked python -m scripts.release.staging_database \
  --endpoint-id ep-patient-credit-bdp0lv8h --database neondb \
  --schema-reference /tmp/shortcoat-schema-reference.json
```

The strict comparison does not normalize away changed expressions or index
predicates. PostgreSQL-version reflection differences may therefore fail closed
and require investigation, not accepting drift automatically. This verifies
table/index/constraint definitions, not stored function bodies, grants or triggers.
Without the reference, the command reports `constraint_definitions_verified: false`
and retains the original revision/column-name check only. A reference generated
from staging itself is not independent evidence; never use it to approve staging.

Expected head on the current source baseline: **`0006_privacy_and_specialty_taps`** (#114).
Do not hardcode that as the future head; `scripts.release.build.schema_head`
calculates it from the migration graph without importing migration code.

## 4. Explicit migration gate

First verify target identity, no active interviews, and the current schema.
Present the exact pending revisions and their effects to the owner. Obtain
**new explicit authorization for this named staging target**. Prior connection
checks, previous migration approval or this document are not authorization.
Use the direct endpoint for migration. No automatic migration runs in CI,
build, startup or publication.

Only after that approval, run the repository's existing operation in a
sanitized Python process with `DATABASE_URL` supplied by the secret store:

```python
import os
from pydantic import SecretStr
from matchwise_web.db import create_metadata_engine, metadata_transaction, migrate

engine = create_metadata_engine(SecretStr(os.environ["DATABASE_URL"]))
try:
    with metadata_transaction(engine) as connection:
        connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
        connection.exec_driver_sql("SET LOCAL statement_timeout = '30s'")
        migrate(connection)
finally:
    engine.dispose()
```

Wrap operational execution so exceptions produce only a fixed failure category,
never connection strings. Then repeat section 3. If already at head and shape
matches, no migration is needed. Never downgrade a shared staging database as
an improvised rollback.

## 5. Authentication, allowances and admission evidence

These services already create their engines from `WebSettings.database_url`.
The new factory-binding regression checks the same synthetic setting reaches
authentication, allowances (including admission pause) and admin services.
Run existing behavioral tests against **test-owned disposable PostgreSQL**, not
the configured staging secret:

```sh
uv run --all-packages --locked pytest \
  tests/test_staging_database.py tests/test_release_database.py \
  web/tests/test_auth_store.py web/tests/test_allowance_store.py \
  web/tests/test_admission_pause.py -q
```

Run the full README checks and exact-head CI too. Disposable behavior tests are
not a successful login to a hosted staging application. On the verified staging
connection, read-only service-engine checks may establish target/SELECT access
without creating records. A staging synthetic sign-in, allowance reservation
or pause toggle mutates metadata and must be explicitly authorized for that
target, with cleanup specified. Never run real-applicant acceptance here.

## Sources

- https://neon.com/docs/connect/connection-pooling
- https://docs.replit.com/core-concepts/project-editor/app-setup/secrets
- https://docs.replit.com/features/data-and-storage/connection-details

Keep the evidence ledger in PR #117 explicit about configured, connected,
identity-confirmed, migrated, tested and published. None implies the next.
