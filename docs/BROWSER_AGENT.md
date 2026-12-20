# Browser & Computer Use Agent (Phase 10.1)

Foundation for letting ChatGenius AI interact with websites instead of only
explaining them. The existing React + Vite + Tailwind, Flask, MySQL, Ollama and
Gemini architecture is unchanged.

## Components

`backend/app/services/browser/`

| Module | Responsibility |
|---|---|
| `session_manager.py` | Owner-scoped, expiring, bounded in-process sessions (`BrowserSession`, `BrowserSessionManager`) with action history |
| `driver.py` | `BrowserDriver` abstraction, `PageSnapshot`, `HttpBrowserDriver` (static, read-only) and `PlaywrightBrowserDriver` (interactive, Edge/Chrome) |
| `action_policy.py` | Action validation, SSRF/domain restrictions via `BrowserService`, sensitivity classification |
| `agent_service.py` | Executes action lists with approval gates, stops on failure, records history |

API (`backend/app/routes/browser_routes.py`, JWT + rate limits +
ownership):

| Method | Endpoint |
|---|---|
| POST | `/api/browser/sessions` |
| GET | `/api/browser/sessions` |
| GET | `/api/browser/sessions/<id>` |
| DELETE | `/api/browser/sessions/<id>` |
| POST | `/api/browser/sessions/<id>/actions` |
| GET | `/api/browser/sessions/<id>/history` |

## Actions

`navigate`, `inspect`, `click`, `type`, `scroll`, `screenshot`, `download`.

- **Isolation / domain restrictions**: every navigation runs through
  `BrowserService.validate_url` (http/https only, no credentials, public
  addresses only, allow/block lists).
- **Approval for sensitive interactions**: typing into password/card/OTP
  fields, clicking submit/login/pay/delete-style controls and downloads are
  classified as `sensitive`. The API blocks on the existing approval registry
  (`/api/agent/approvals`) and proceeds only after an explicit approval.
- **No JavaScript in the static driver**: clicks/typing require the Playwright
  driver.

## Drivers

- `HttpBrowserDriver` (always available): navigation, article text, tables,
  links, forms and an accessibility outline through `BrowserService`.
- `PlaywrightBrowserDriver` (when the Python `playwright` package is
  installed): real Edge/Chrome navigation, DOM text, tables, forms, ARIA
  snapshot, click, type, scroll and screenshots. A live probe confirmed Edge
  launch and navigation; the automated suite covers the architecture with the
  static driver and a fake interactive driver.

## Architecture constraints (accepted)

| Area | Behavior | Classification |
|---|---|---|
| Session recovery | Recreates a browser session; never restores the previous one | Accepted limitation |
| In-page state | Never persisted (no cookies, storage, form entries) | Intentional security/privacy decision |
| Browser isolation | Interactive driver runs in the user's own browser without OS-level sandboxing | Security limitation |
| Browser support | Microsoft Edge and Google Chrome channels only | Supported-platform limitation |

After a restart: the persisted agent run is restored, a **fresh** browser
session is created, the context is reinitialized, the starting URL is
reopened, the task is reconstructed from the persisted execution context, and
the user is asked to authenticate again when necessary. Previous tabs, form
entries, page state and authenticated sessions are explicitly **not**
restored.

## Security model

Because interactive execution is not OS-sandboxed, web content is treated as
untrusted:

- URL/domain validation and SSRF protection (public addresses only; no
  localhost, private, link-local or metadata ranges) before every navigation.
- Downloads are approval-gated, extension-allowlisted, size-capped and stored
  in a user-scoped directory.
- Actions are permission-checked; sensitive actions (password fields,
  submit/login/pay/delete clicks, downloads) require human approval.
- Page text is sanitized and, before reaching a model, wrapped as
  `<untrusted_content origin="...">` with an explicit never-follow-instructions
  notice (`content_security.py`). Injection-looking phrases are detected and
  surfaced in the snapshot/UI.
- Page content can never choose or trigger an action: only the supervisor/agent
  decides, and the tool registry remains the authority.
- No filesystem or shell access is exposed to the browser layer.
- For production, run the browser worker in a dedicated isolated
  container/VM.

A browser capability abstraction (`BrowserCapabilities`) describes each driver
(interactive, JavaScript, screenshots, downloads, supported channels), so new
browsers do not require rewriting agents. Both `msedge` and `chrome` channels
are exercised by the interactive test suite, and an unavailable channel
reports a clear error.

## Production isolation release gate (mandatory)

Interactive browsing of arbitrary websites or by untrusted users **must not
ship** until browser execution runs in an isolated worker. The local
Playwright driver is a development convenience, not a security boundary.

| Path | When | Isolation |
|---|---|---|
| Local Playwright driver | Controlled development / trusted testing | None (user's own browser) |
| Isolated browser worker | Production | Container + hardening |

Configuration:

```
BROWSER_WORKER_URL=            # empty = no worker
BROWSER_WORKER_TIMEOUT=120
BROWSER_ALLOW_LOCAL_DRIVER=true # development only
```

When `BROWSER_WORKER_URL` is set, sessions use `RemoteBrowserDriver` and the
API never launches a browser. When it is unset and `BROWSER_ALLOW_LOCAL_DRIVER`
is false, session creation returns `503` ("An isolated browser worker is
required").

Target architecture:

```
React + Vite Frontend
        |
Flask API + Supervisor        (authentication, approvals, permissions)
        |
Browser Job / Session API
        |
Dedicated Isolated Browser Worker   (container, Playwright, Edge/Chrome)
        |
Restricted network + temporary storage
        |
MySQL + controlled file storage    (run records, audit, download metadata)
```

Required isolation controls (reference deployment):

1. Non-root worker user (the Dockerfile uses uid 10001).
2. CPU, memory, `pids_limit` and execution-time limits.
3. Restricted network; private/internal ranges blocked by the URL policy.
4. Temporary, per-run browser profiles (no persisted profile).
5. Read-only filesystem with `tmpfs` for `/tmp` and the browser home.
6. No host credentials or secrets in the worker environment.
7. Downloads validated (type allowlist, size cap) before storage.
8. Worker/session resources destroyed after completion.

Illustrative compose hardening:

```yaml
browser-worker:
  build:
    context: .
    dockerfile: backend/browser_worker/Dockerfile
  user: "10001:10001"
  read_only: true
  tmpfs:
    - /tmp
    - /home/worker
  cap_drop: [ALL]
  security_opt:
    - no-new-privileges:true
  pids_limit: 256
  mem_limit: 2g
  cpus: 2
  networks: [browser_worker_net]
```

A Docker container alone is not a complete security guarantee: combine
container hardening, network policies, least privilege and browser
sandboxing.

Verification status: the worker HTTP API, the remote driver and the
isolation gate are unit-tested (`tests/test_browser_worker.py`). The container
image in `backend/browser_worker/Dockerfile` is a reference deployment and has
**not** been built or verified in this workspace (Docker is not installed).

## Status: implementation vs. production certification

**Phase 10 implementation status** (this workspace):

| Component | Status |
|---|---|
| Worker API | Unit-tested |
| Remote browser driver | Unit-tested |
| Security gate logic | Unit-tested |
| Shared URL policy | Implemented |
| Private/internal IP blocking | Applied to every browser request (initial URL, redirects, subresources and the post-redirect destination) |
| Cooperative worker cancellation | Implemented |
| Docker worker image | Not built |
| Container deployment | Not verified |
| Container penetration testing | Not performed |

**Production isolation certification: NOT SATISFIED (0 / 8 verified)**

```
[ ] Build Docker worker image
[ ] Run worker container successfully
[ ] Verify non-root execution and filesystem isolation
[ ] Verify network and SSRF restrictions, including redirects
[ ] Verify CPU, memory and timeout limits
[ ] Test cancellation and worker cleanup
[ ] Perform penetration testing
[ ] Document deployment and security results
```

Only check an item after verifying it in a Docker-enabled environment. Do not
expose the browser worker to arbitrary websites or untrusted users before
this gate passes.

## Registry integration

The Phase 9 Browser Agent now declares `dom_inspection`, `form_interaction`
and `screenshot_capture` capabilities and the `browser_session` tool, so the
Supervisor can select it for browser tasks.

## Reliability (Phase 10.1)

- **Persistent session metadata**: `browser_sessions` stores the session id,
  owner, conversation, driver, status, current URL, timestamps and
  non-sensitive state. Cookies, passwords and browser storage are never
  persisted.
- **Explicit recovery**: the browser process cannot be resurrected, so
  `BrowserSessionManager.recoverable(user_id)` lists persisted sessions and
  `recover(session_id, user_id)` starts a new driver and re-opens the recorded
  URL for the same session id. `purge()` expires stale rows and deletes closed
  ones past retention.
- **Real interactive tests**: `tests/test_browser_interactive.py` drives a
  real Playwright Edge browser against a controlled local site: navigation,
  clicking links/buttons, filling and submitting a form, waiting for dynamic
  content, screenshots, timeout then recovery, default domain policy blocking
  localhost, and a stored download.
- **Secure download execution**: downloads are approval-gated, restricted to
  an extension allowlist and 10 MB, saved under
  `UPLOAD_FOLDER/<user_id>/browser_downloads/` with random names, and recorded
  as an owned `UploadedFile` row. The static driver returns permitted text
  inline instead of writing files.
- **Cancellation**: `POST /api/browser/sessions/<id>/cancel` signals the active
  action task; the executor stops between actions.

## Honest limits

- Recovered sessions are recreated, not restored: page JavaScript state,
  cookies and in-page form data are lost by design (they are never stored).
- The Playwright driver is not sandboxed beyond the URL/domain policy and runs
  as the user's own browser.
- Only the first browser channel available (Edge, then Chrome) is used.
