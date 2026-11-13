# HTTP security boundary

Issue #37 hardens the existing FastAPI application's HTTP surface. It implements
[Technical Specification](TECHNICAL_SPEC.md) §16.1 (CSP, body limits,
same-origin only) and the logging rule in §10.2 at the HTTP layer. It does not
change authentication methods, authorization semantics, persistence, retention
or deployment configuration. The code lives in `web/matchwise_web/http_security.py`.
Tests are in `web/tests/test_http_security.py`.

## Request boundary

Every route that reads a body already has a bounded reader with its own fixed
error. A pure-ASGI middleware adds a uniform backstop in front of all routes:

| Path | Limit (existing bound reused) |
| --- | --- |
| `/api/cv/parse` | `MAX_REQUEST_BYTES`: two 5 MiB files + 512 KiB text + 64 KiB framing |
| other `/api/cv/*` | `MAX_OPERATION_BYTES`, 64 KiB |
| `/api/auth/*` | `AUTH_BODY_BYTES`, 2 KiB |
| `/api/interview/*`, `/internal/*` | `INTERVIEW_BODY_BYTES`, 16 KiB |
| `/api/dev/audio/start` | `DEVELOPMENT_AUDIO_BODY_BYTES`, 64 B |
| anything else | no body |

- **Framing** is validated before any route runs. Requests are rejected if they
  have more than one `Content-Length`, a `Content-Length` that isn't 1–20 decimal
  digits, `Transfer-Encoding` together with `Content-Length`, a `Transfer-Encoding`
  other than `chunked`, or a repeated `Transfer-Encoding`.
- **Actual bytes** are counted for chunked and streamed bodies, not just the
  declared length. The read that crosses the limit is delivered once so a bounded
  route rejects it with its documented error. For example, sign-in stays `400`
  and CV review stays `422 resource_limit`. Any further read fails, and a non-4xx
  outcome for such a request is replaced with the fixed `413`. A body that disagrees
  with its declared `Content-Length` cannot succeed (fixed `400`).
- **Read time.** The whole body must arrive within the existing 15 s document
  ingestion bound (`INGEST_TIMEOUT_SECONDS`). The timer starts at the first read,
  so a route's own timer (CV ingestion) answers first. Otherwise a stalled
  (incomplete) body gets a fixed `408`.
- The application never buffers a body a route doesn't read: Starlette reads
  only on request, and uvicorn pauses its socket reads under flow control.

Fixed boundary replies are content-free JSON with `Cache-Control: no-store` and
`Connection: close`:

| Status | `code` |
| --- | --- |
| 400 | `invalid_request` |
| 408 | `request_timeout` |
| 413 | `request_too_large` |
| 500 | `unavailable` (unhandled failure) |

## Response headers

Headers are computed once at startup from validated settings and added to every
HTTP response. Before startup completes, responses get the strictest variant.

| Header | Value | Why |
| --- | --- | --- |
| `Content-Security-Policy` | see below | §16.1 |
| `Permissions-Policy` | `camera=(self)` only when `EYE_TRACKING_ENABLED`, otherwise `camera=()`; `microphone=(self)`; `display-capture`, `geolocation`, `payment`, `usb` disabled | The student publishes only the microphone; the camera is local and optional. |
| `X-Content-Type-Options` | `nosniff` | |
| `Referrer-Policy` | `same-origin` | No app paths are sent to LiveKit. Same-origin `fetch` still sends the real `Origin`. |
| `X-Frame-Options` / `frame-ancestors` | `DENY` / `'none'` | No embedding. |
| `Cross-Origin-Opener-Policy` | `same-origin` | |
| `Cross-Origin-Resource-Policy` | `same-origin` | |
| `Strict-Transport-Security` | `max-age=31536000` (production only) | No `includeSubDomains` or `preload`. |

Content-Security-Policy:

```text
default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self';
font-src 'self'; connect-src 'self' <LiveKit wss origin> <LiveKit https origin>;
base-uri 'none'; form-action 'self'; frame-ancestors 'none'; object-src 'none'
```

This matches the application's actual behavior:

- The Vite production build emits external hashed module scripts and
  stylesheets only. `spa.py` already refuses an `index.html` with inline or
  non-`/assets/` scripts.
- React `style` props, including the `--sculpture-angle` custom property, use
  the CSSOM, which `style-src` doesn't restrict.
- Three.js renders to WebGL with no loaders, textures or workers.
- Microphone, remote LiveKit audio (`track.attach()`) and the local camera
  preview use `srcObject`, which `media-src` doesn't govern. No media URL is
  loaded, so `media-src` stays `'none'`.
- The LiveKit origins come only from `LIVEKIT_URL`. For example,
  `wss://project.livekit.cloud` yields `wss://project.livekit.cloud` and
  `https://project.livekit.cloud`; the path is dropped and default ports are
  omitted. An unusual host fails startup instead of injecting policy syntax.
  WebRTC media and TURN aren't governed by CSP.
- No `*`, `'unsafe-inline'`, `'unsafe-eval'`, nonce, `data:` or `blob:` source
  is allowed.

**Camera worker (#42, approved 2026-11-12):** self-hosted MediaPipe runs only in
the dedicated `camera.worker-<hash>.js` build worker. Exactly like the PDF worker
(#97), only a successful response for that validated, existing build asset gets
`script-src 'self' 'wasm-unsafe-eval'`; pages, ordinary scripts, missing assets
and API responses keep the policy above. The worker loads its runtime
(`vision_wasm_module_internal-<hash>.js` and `.wasm`) and model
(`face_landmarker-<hash>.task`) from `'self'`; `spa.py` serves `.wasm` as
`application/wasm` and `.task` as `application/octet-stream`, only under hashed
names. No `worker-src` change is needed: workers are same-origin build assets.

## Trusted origin and reverse proxies

`PUBLIC_ORIGIN` is the browser-visible origin, for example
`https://shortcoat.example.replit.app`. It is stored canonically
(lowercase host, no default port, no path). When set, the same-origin check
compares a request's `Origin` against it, not against the request's scheme and
`Host`. Forwarded headers (`Forwarded`, `X-Forwarded-*`) are never read by
application code, so they can't select a trusted origin. Uvicorn's proxy-header
trust then only affects the client address shown in logs, and the scheme, which
is ignored in production.

- **Production:** `PUBLIC_ORIGIN` is required and must be `https`. Otherwise
  startup fails (`PUBLIC_ORIGIN: missing_required` or `unsafe_mode`).
- **Development:** when unset, the existing request-derived comparison applies
  unchanged.

The Host header isn't pinned, so an unknown proxy rewrite can't block health
checks. DNS rebinding can't use the `__Host-` cookies because they are host-only.

## Internal API

`/internal/*` still requires exactly `Authorization: Bearer AGENT_SHARED_SECRET`,
compared in constant time. It now also rejects:

- a repeated `Authorization` header;
- any request carrying browser context (`Origin` or any `Sec-Fetch-*` header).

Browsers always attach Fetch Metadata, so a page cannot use a leaked secret.
Session cookies never authorize internal routes. The agent's client sends only
`Authorization` and `Content-Type`.

## Failures and logs

Logs keep code-defined metadata and never values a user sent. Allowed: the
allowlisted HTTP method, the matched route template (for example
`/api/interview/{interview_id}/client-end`), protocol version, status code and
a statically defined exception class name. Never logged: the requested path,
query string, client address, headers, bodies or exception messages.

- Unhandled exceptions before any reply starts return the fixed `500`. They are
  logged as `request_failed error_type=<class> route=<template>` and not
  re-raised, so server traceback logging can't record exception text.
- A failure after the reply has started can't be answered. It is logged as
  `response_delivery_failed error_type=<class> route=<template>`, then
  propagates as a fixed, cause-free
  `ResponseDeliveryError("response_delivery_failed")` so the server sees the
  failed delivery. Route cleanup still runs before this outer boundary
  sanitizes the exception. Cancellation remains cancellation, with the fixed
  `request_cancelled` message and no private exception chain.
- `error_type` names a class only if it is defined in an allowlisted package
  (`matchwise_*`, the standard library's `builtins`/`asyncio`/`concurrent`/`ssl`/`json`,
  and the framework, database, HTTP and provider SDK packages the app depends
  on) and is the attribute its module and qualified name resolve to. Classes
  built at runtime, nested in functions or defined elsewhere log `[unlisted]`,
  because such a name could be constructed from request content.
- FastAPI's default `422` echoes rejected input. It is replaced with a fixed
  `invalid_request` reply.
- `AccessLogMiddleware`, the outermost middleware, writes one record per
  response to the `uvicorn.access` logger in uvicorn's own format:
  `- - "GET /api/setup/{setup_id} HTTP/1.1" 200`. The client-address slot is a
  fixed `-`; methods outside the standard set log as `OTHER`; requests that
  match no route, including boundary rejections before routing, log
  `[unrouted]`. While the app runs, a filter on `uvicorn.access` drops uvicorn's
  own records, which carry the raw path, query and client address.
- The app is constructed with `debug=False`, and the docs/OpenAPI routes are
  disabled.

## Production fails closed

Production startup fails if any of these hold:

- `MOCK_MODE=true` or `DEV_AUDIO_ENABLED=true` (existing check);
- a required database, authentication, LiveKit, agent or provider secret is
  missing (existing check);
- `PUBLIC_ORIGIN` is missing or not `https`;
- `LIVEKIT_URL` is not `wss` (existing check) or its host isn't a DNS name or IP
  literal.

The development audio route answers `404` in production before reading a body.

## Rate limits

| Endpoint | Status |
| --- | --- |
| `POST /api/auth/code` | Implemented in #9 ([Authentication](AUTHENTICATION.md)): 5 attempts per 15 minutes per signed visitor proof and per keyed email hash, using durable PostgreSQL counters. Forwarded/IP headers are never used. |
| `POST /api/cv/parse` | **Not implemented: needs an owner decision.** §16.1 requires a limit but no approved document sets the threshold, window or key. Existing bounds still apply: authentication, two concurrent uploads, eight retained setups and a 96 MiB private-memory cap. |
| `POST /api/interview/start` | **Not implemented: needs an owner decision**, as above. Existing bounds still apply: one active interview per user, the 30-day allowance and a global cap of five concurrent interviews. |

No Redis or other new infrastructure is introduced.

## Deployment notes

These are for the separate deployment issue (#48); nothing here was performed.

- Set `PUBLIC_ORIGIN` to the exact public `https` origin.
- Choose whether to keep `--no-access-log` (the current release runner's
  setting, which also disables the application's access records) or enable the
  application's route-template access records. Proxy and hosting access logs
  are separate controls that need verification before release; the application
  filter does not govern them.
- Verify the CSP in a real browser against the production LiveKit project. Its
  region-failover hosts (other `*.livekit.cloud` names) are not in
  `connect-src`, so failover beyond the configured project URL is blocked by
  design until approved.
- Verify that Replit's proxy forwards the browser's `Origin` header unchanged.
