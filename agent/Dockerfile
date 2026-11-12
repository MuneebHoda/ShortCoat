# syntax=docker/dockerfile:1
#
# ShortCoat interview agent for LiveKit Cloud (decision D1). Never build this file
# from the repository root directly: `python -B -m scripts.release.agent_image stage`
# assembles a clean build context that holds only core/, agent/, instruction-sets/
# and the lock manifests, copies this file to the context root and fills in the two
# identity defaults below from the reviewed commit. LiveKit's `lk agent deploy`
# builds from that directory. See docs/LIVEKIT_DEPLOY.md.
#
# LiveKit Cloud requirements (docs.livekit.io/deploy/agents/builds, read 2026-11-12):
# glibc base, system CA bundle, unprivileged user, explicit WORKDIR, locked
# dependencies, no secrets or LIVEKIT_URL/API_KEY/API_SECRET in the image, and a
# fixed command that launches the agent with `start`.

ARG PYTHON_IMAGE=python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.7@sha256:96f40d3904aad8d0bd010539001d36c8e2188b981e1334471a90c4a1d93bb490

FROM ${UV_IMAGE} AS uv

FROM ${PYTHON_IMAGE} AS build
# Filled in by the staging step; the build fails while either is still "unset".
ARG SHORTCOAT_GIT_SHA=unset
ARG SHORTCOAT_INSTRUCTION_VERSION=unset
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
# Manifests first for layer caching. web/pyproject.toml is a workspace manifest
# only; no web code is in the build context.
COPY pyproject.toml uv.lock ./
COPY core/pyproject.toml core/pyproject.toml
COPY agent/pyproject.toml agent/pyproject.toml
COPY web/pyproject.toml web/pyproject.toml
COPY core/matchwise_core core/matchwise_core
COPY agent/matchwise_agent agent/matchwise_agent
# Locked, non-development install of the agent package and its workspace deps.
RUN uv sync --locked --no-dev --package matchwise-agent --no-editable \
    --python /usr/local/bin/python3.12
COPY instruction-sets instruction-sets
# Refuse an unstaged build, and refuse packs whose computed version differs from
# the reviewed commit's recorded instruction version.
RUN test "$SHORTCOAT_GIT_SHA" != unset \
    && test "$SHORTCOAT_INSTRUCTION_VERSION" != unset \
    && /app/.venv/bin/python -B -c "import sys; from pathlib import Path; \
from matchwise_core.instructions import PRODUCTION_SPECIALTIES, load_instruction_sets; \
v = load_instruction_sets(Path('instruction-sets'), enabled_specialties=PRODUCTION_SPECIALTIES).instruction_version; \
sys.exit(0 if v == sys.argv[1] else 'instruction_version_mismatch')" "$SHORTCOAT_INSTRUCTION_VERSION"

FROM ${PYTHON_IMAGE}
ARG SHORTCOAT_GIT_SHA=unset
ARG SHORTCOAT_INSTRUCTION_VERSION=unset
LABEL org.opencontainers.image.revision="${SHORTCOAT_GIT_SHA}" \
      org.opencontainers.image.title="shortcoat-interview-agent" \
      io.shortcoat.instruction-version="${SHORTCOAT_INSTRUCTION_VERSION}"
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:${PATH}" \
    AGENT_RUN_MODE=production \
    SHORTCOAT_GIT_SHA="${SHORTCOAT_GIT_SHA}" \
    SHORTCOAT_INSTRUCTION_VERSION="${SHORTCOAT_INSTRUCTION_VERSION}"
ARG UID=10001
RUN adduser --disabled-password --gecos "" --home /app --shell /sbin/nologin \
    --uid "${UID}" appuser
WORKDIR /app
# Only the installed environment and the server-side packs; no uv, sources,
# manifests or tests. The worker loads instruction-sets/ relative to /app.
COPY --from=build --chown=appuser:appuser /app/.venv /app/.venv
COPY --from=build --chown=appuser:appuser /app/instruction-sets /app/instruction-sets
USER appuser
CMD ["python", "-m", "matchwise_agent.main", "start"]
