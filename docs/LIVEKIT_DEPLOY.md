# LiveKit Cloud agent deploy procedure (#48 follow-up, decision D1)

**Who runs this:** Taha or a release operator Taha names. Coding agents never hold
LiveKit credentials and never run these commands. Each environment needs the
owner's explicit authorization. Production comes only after the `matchwise-dev`
run passes and Muneeb and Taha approve.

**Sources:** every command and limit below is from LiveKit's documentation, read on
2026-11-12: `deploy/agents/builds`, `deploy/agents/secrets`,
`deploy/agents/managing-deployments`, `deploy/agents/deployments`,
`deploy/admin/regions/agent-deployment`, `agents/server/options`,
`agents/server/agent-dispatch`, `reference/developer-tools/livekit-cli` (and its
`agent`, `agent/deployment`, `agent/deployment/manage` and `projects` pages), all
under <https://docs.livekit.io/>. Details and quotes are in
[LiveKit evidence](vendor/LIVEKIT.md). Re-check them before the first deploy; the
CLI changes often.

**Evidence rule:** record agent IDs, version IDs, SHAs, instruction versions,
status words and yes/no only. Never paste secret values, API keys or log lines
that contain applicant content.

## 0. What gets deployed

- One reviewed, CI-green Git SHA, merged to `main`. The web on Replit is deployed
  from the same SHA (runbook section 5.2).
- `scripts.release.agent_image stage` builds a clean context from `git archive` of
  that SHA. The context holds only `core/`, `agent/`, `instruction-sets/` (tests
  excluded) and the lock manifests (`pyproject.toml`, `uv.lock`,
  `core/pyproject.toml`, `agent/pyproject.toml`, `web/pyproject.toml`; no web or
  client code). `agent/Dockerfile` becomes the context's `Dockerfile` with the SHA
  and instruction version filled in; the image build fails if the packs compute a
  different instruction version.
- The image: pinned Python 3.12 and uv 0.13.7 base images (by digest),
  `uv sync --locked --no-dev`, unprivileged `appuser`, `AGENT_RUN_MODE=production`,
  command `python -m matchwise_agent.main start`, health endpoint `0.0.0.0:8081`.
  No secrets, no `LIVEKIT_URL`/`LIVEKIT_API_KEY`/`LIVEKIT_API_SECRET` (LiveKit Cloud
  injects those), no client, no tests, no fixtures.
- Limits: build context at most 1 GB (checked when staging), build at most 10
  minutes, health check must pass within 5 minutes of a new instance starting.

## 1. One-time setup (per operator machine)

1. Install the LiveKit CLI from the official instructions
   (<https://docs.livekit.io/reference/developer-tools/livekit-cli.md>). Use a
   package manager (for example Homebrew `livekit-cli` or winget
   `LiveKit.LiveKitCLI`) rather than piping a script into a shell. Deployments
   need CLI v2.19.0 or later. Record the version:

```bash
lk --version
```

2. Link each project and follow the browser prompt. Run it once for
   `matchwise-dev` and once for `matchwise-prod`:

```bash
lk cloud auth
```

3. Keep deploy files **outside the repository checkout**, never committed:

| File | Contents |
| --- | --- |
| `~/shortcoat-deploy/livekit.matchwise-dev.toml` | Written by `lk agent create` for the dev agent (`[project] subdomain`, `[agent] id`) |
| `~/shortcoat-deploy/livekit.matchwise-prod.toml` | Same, for production |
| `~/shortcoat-deploy/agent-secrets.matchwise-dev.env` | `KEY=value` lines for the dev agent (step 3) |
| `~/shortcoat-deploy/agent-secrets.matchwise-prod.env` | Same, for production |

`agent/livekit.toml.example` shows the shape with placeholders only.

## 2. Projects

`matchwise-dev` and `matchwise-prod` are separate LiveKit Cloud projects. For
`matchwise-prod`, in the dashboard or with the CLI's user authentication
(`lk cloud auth --user-auth`):

- Session data recording **off**: do not pass `--user-data-recording`; agent
  observability off in the project settings.
- Model training on session data **off**: do not pass `--user-data-training`.
- Explicit dispatch only: `--require-explicit-dispatch`.
- No Egress, no log drains.
- Data region chosen deliberately with `--user-data-region` (it cannot be changed).

Example (production, run once, by the project owner):

```bash
lk project create matchwise-prod --private --require-explicit-dispatch --user-data-region us --user-auth
```

Readback, recorded in the [pilot setup checklist](PILOT_SETUP_CHECKLIST.md)
step 6 (record the setting names and true/false, not keys):

```bash
lk project get PROJECT_ID --user-auth --json
```

## 3. Agent secrets file (never committed)

One `KEY=value` per line, in `~/shortcoat-deploy/agent-secrets.<project>.env`. Names
are listed in the [pilot setup checklist](PILOT_SETUP_CHECKLIST.md) step 3b. Do
**not** include `LIVEKIT_URL`, `LIVEKIT_API_KEY` or `LIVEKIT_API_SECRET`: LiveKit
Cloud provides them and the CLI skips them. `LIVEKIT_AGENT_DEPLOYMENT` is also set
by LiveKit Cloud (empty for the production deployment); do not set it.

If the hosted worker reports `LIVEKIT_URL: invalid_value`, set
`AGENT_LIVEKIT_WSS_URL` to the exact `wss://` project URL from the LiveKit Cloud
dashboard. The production worker validates that endpoint and uses the credentials
provided by LiveKit.

```text
APP_ENV=production
CONVERSATION_ENGINE=v2
MOCK_MODE=false
DEV_AUDIO_ENABLED=false
AVATAR_MODE=none
LIVEKIT_AGENT_NAME=matchwise-interviewer
AGENT_SHARED_SECRET=<generate per environment>
WEB_API_BASE_URL=https://<exact web origin>
SONIOX_API_KEY=<project key>
SONIOX_STT_MODEL=stt-rt-v6
SONIOX_TTS_MODEL=tts-rt-v2
SONIOX_TTS_VOICE=Adrian
ANTHROPIC_API_KEY=<workspace key>
LLM_LIVE_PROVIDER=anthropic
LLM_LIVE_MODEL=claude-haiku-5-5
LLM_REPORT_PROVIDER=anthropic
LLM_REPORT_MODEL=claude-sonnet-5-5
REPORT_DELIVERY_TIMEOUT_SECONDS=180
```

`AGENT_RUN_MODE=production` is fixed in the image. Set `CONVERSATION_ENGINE=v2`
for the accepted production release and `v1` for the isolated baseline or engine
rollback. The app and run modes select the hosted runtime in both environments.
Use the separate development project and its own secrets for synthetic acceptance.
Secret values can be at most
16 KB and cannot be read back; `lk agent secrets` lists names and dates only.
Updating secrets restarts the agent (rolling).

## 4. Stage the build context from the reviewed SHA

From a clean checkout of the reviewed SHA, with the pinned toolchain
(Python 3.12, uv 0.13.7):

```bash
git checkout --detach REVIEWED_SHA
```

```bash
uv sync --all-packages --locked
```

```bash
uv run --all-packages --locked python -B -m scripts.release.agent_image stage --sha REVIEWED_SHA --output "$HOME/shortcoat-deploy/agent-REVIEWED_SHA"
```

It refuses a dirty tree or a checkout other than the SHA. It prints the identity
(`git_sha`, `instruction_version`, `instruction_scope`, `context_bytes`,
`context_sha256`, `file_count`), writes it to `agent-build.json` next to the
context, and prints the deploy command with the identity attributes. Then check the
agent identity against the web release built from the same SHA:

```bash
python -B -m scripts.release.preflight --release WEB_RELEASE --expected-sha REVIEWED_SHA --agent-build "$HOME/shortcoat-deploy/agent-REVIEWED_SHA/agent-build.json"
```

Expected: `release: offline_integrity_and_compatibility_passed (not staging approval)`.

## 5. Create the agent (once per project)

Choose the region deliberately; it cannot be changed after creation. Pick one
close to the project's data region and to the Soniox and Anthropic endpoints in
use (US), and record it. `lk agent create` always deploys to the `production`
deployment.

```bash
lk --project matchwise-dev agent create --region us-east --config "$HOME/shortcoat-deploy/livekit.matchwise-dev.toml" --secrets-file "$HOME/shortcoat-deploy/agent-secrets.matchwise-dev.env" --no-default-attributes --attribute git_commit=REVIEWED_SHA --attribute instruction_version=INSTRUCTION_VERSION "$HOME/shortcoat-deploy/agent-REVIEWED_SHA/context"
```

Use the `git_commit` and `instruction_version` values printed by the stage step.
For production, repeat with `matchwise-prod`, its config file and its secrets file,
only after approval.

## 6. Deploy a new version

Stage the new reviewed SHA (step 4), then:

```bash
lk --project matchwise-dev agent deploy --config "$HOME/shortcoat-deploy/livekit.matchwise-dev.toml" --secrets CONVERSATION_ENGINE=v2 --no-default-attributes --attribute git_commit=REVIEWED_SHA --attribute instruction_version=INSTRUCTION_VERSION "$HOME/shortcoat-deploy/agent-REVIEWED_SHA/context"
```

For an existing production agent, use the recorded `git_sha` and
`instruction_version` from step 4. The two projects have independent credentials.
Pause and drain, then run the following only after #173, #175 and the release
checklist are accepted. Set the non-secret startup selectors on this deployment
and preserve the stored provider and service credentials.

```bash
reviewed_sha=REVIEWED_SHA
instruction_version=INSTRUCTION_VERSION
prod_config="$HOME/shortcoat-deploy/livekit.matchwise-prod.toml"
lk --project matchwise-prod --config "$prod_config" agent deploy \
  --deployment production \
  --secrets APP_ENV=production \
  --secrets AGENT_RUN_MODE=production \
  --secrets CONVERSATION_ENGINE=v2 \
  --no-default-attributes \
  --attribute "git_commit=$reviewed_sha" \
  --attribute "instruction_version=$instruction_version" \
  "$HOME/shortcoat-deploy/agent-$reviewed_sha/context"
lk --project matchwise-prod --config "$prod_config" agent versions \
  --attribute "git_commit=$reviewed_sha" --attribute "instruction_version=$instruction_version"
lk --project matchwise-prod --config "$prod_config" agent status
```

Check the `production` row. The command syntax was checked with LiveKit CLI
2.20.1. [LiveKit deploy CLI](https://docs.livekit.io/reference/developer-tools/livekit-cli/agent/deployment/#deploy).

Rolling deploy: new instances take new sessions once their health check passes
(up to 5 minutes); old instances drain active sessions for up to 1 hour. In
production, still follow decision D3: pause and drain before deploying.

## 7. Confirm the deployed build matches the reviewed SHA

```bash
lk --project matchwise-dev agent versions --config "$HOME/shortcoat-deploy/livekit.matchwise-dev.toml" --attribute git_commit=REVIEWED_SHA --attribute instruction_version=INSTRUCTION_VERSION
```

Expected: exactly one version row, marked Production and Active, status Deployed.
Record its version ID against the SHA in the
[release checklist](RELEASE_CHECKLIST.md) section A. If no row matches, the
deployed build is not the reviewed one: stop.

## 8. Status and logs

```bash
lk --project matchwise-dev agent status --config "$HOME/shortcoat-deploy/livekit.matchwise-dev.toml"
```

```bash
lk --project matchwise-dev agent logs --config "$HOME/shortcoat-deploy/livekit.matchwise-dev.toml" --log-type deploy
```

Use `--log-type build` for build logs. Logs show fixed codes only (for example
`unsupported_command`, `disabled`, `invalid_configuration`); never copy log lines
into issues or PRs beyond those codes.

## 9. Roll back

For an engine-only rollback on the same reviewed build, pause and drain, then
update just the selector on the existing production agent:

```bash
prod_config="$HOME/shortcoat-deploy/livekit.matchwise-prod.toml"
lk --project matchwise-prod --config "$prod_config" agent update-secrets \
  --secrets CONVERSATION_ENGINE=v1
lk --project matchwise-prod --config "$prod_config" agent status
```

The setting takes effect on newly started workers. Verify the existing engine
indicator reads `v1` in an approved new synthetic session. For a full rollback
to a prior V1 build, restore the selector to `v1` before switching versions.
[LiveKit secret updates](https://docs.livekit.io/deploy/agents/secrets/).

Instant rollback needs a paid plan (Ship or higher). On the Build plan, redeploy
the previous reviewed SHA with step 6 instead. Follow D3: pause, drain, roll back
the agent, then the web.

```bash
lk --project matchwise-prod agent versions --config "$HOME/shortcoat-deploy/livekit.matchwise-prod.toml"
```

```bash
lk --project matchwise-prod agent rollback --config "$HOME/shortcoat-deploy/livekit.matchwise-prod.toml" --version VERSION_ID
```

Pick the version ID whose `git_commit` attribute is the recorded rollback target.
Rollback drains like a deploy.

## 10. Things that are not settled by the documentation

Check these in `matchwise-dev` on the first deploy (they are also the "Live
verification for Taha" checks on PR #108):

- The worker registers and passes its health check with the platform-injected
  variables left untouched (`lk agent status` healthy; no fixed error code in
  `lk agent logs`).
- With `APP_ENV=production` and `LIVEKIT_AGENT_DEPLOYMENT=production`, the web
  sends an empty wire deployment to the reserved hosted worker. Verify that a
  synthetic web dispatch reaches that worker and consumes its bound ticket.
  [LiveKit dispatch API](https://docs.livekit.io/reference/agents/agent-dispatch-service-api/).
- A redeploy during a synthetic interview drains it instead of ending it.

Never pass `--record` or use console or simulation commands against these
projects.
