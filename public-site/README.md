# ShortCoat public pages

Build from the repository root with Python 3.12. The output path must be new.
No client build, runtime, credentials or third-party packages are needed.

```sh
python -m scripts.build_public_site dist-public
python -m pytest -q tests/test_public_site.py
```

The default build explains invitation access and has no interview link. For a
local test of the link, use two fictional origins.

```sh
python -m scripts.build_public_site dist-example \
  --public-origin https://www.example.test \
  --app-origin https://pilot.example.test
```

Both inputs must be distinct bare HTTPS origins using lowercase ASCII DNS
names. Omit ports, trailing slashes, internationalized names, paths, query
strings, fragments and credentials. The public origin is used only to check
separation. The link goes straight to the protected root. To withdraw the
link, rebuild without either option and retire cached copies.

The generator takes the marked text from the [approved notice](../docs/PRIVACY_NOTICE.md).
Its acknowledgement line is read-only. Acknowledgement happens in the application.

## Pages inside a web release

The coordinated builder runs `python -m scripts.build_public_site --for-app
client/dist/public-site` inside its archived checkout before the final privacy
scans and manifest creation. This variant accepts no origin options. It links
to the existing `/sign-in` and `/admin` routes. The packaged server serves the
homepage at `/` and the read-only notice at `/privacy.html`. The application
keeps its interactive `/privacy` acknowledgement, other client routes and APIs.
In-app navigation can still show the existing interactive practice overview.
Direct access to `/index.html` and the build directory is denied.

These pages issue no cookies or script requests. Browsers can still send
existing host-wide cookies to this server. This integration provides no
separate origin or new access control. It does not qualify a public deployment
for the private pilot. Keep the existing launch checks, recovery procedure
and owner review for the full application.

## Before publishing the standalone site

Building these pages cannot verify a host or grant access. Follow the
[access design](../docs/PUBLIC_SITE_ACCESS_DESIGN.md). Obtain separate owner
approval for the domains, access controls, logging and rollout. Verify the
private host denies anonymous access, including via aliases, and prove
authorized browser, worker and release checks before adding a real link.

- Serve only the fresh output, never the templates, source tree or interview
  bundle. Allow GET and HEAD only on `/` (index), `/index.html`, `/privacy.html`,
  `/site.css`, `/practice.svg` and `/favicon.svg`. Return 404 on other paths.
  Disable directory listings, proxying, fallback routes and host-injected scripts.
- Use a fresh public host with no shared cookies, trackers or visitor logging.
  Set `Referrer-Policy: no-referrer`, `X-Content-Type-Options: nosniff` and
  an HTTP `Content-Security-Policy` that repeats the page policy and adds
  `frame-ancestors 'none'`. The meta policy cannot prevent framing.
- Test the deployed allowlist, headers, cache behavior and cookie isolation
  independently. A successful local build provides no evidence of these controls.
