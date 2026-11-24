# UI screenshot review

Run from `frontend` with Vite and the backend already running:

```powershell
npm run screenshots:check
npm run screenshots
```

Open `frontend/screenshots/index.html`. It filters screenshots by application
area, viewport, and live/fixture source. Every run has its own timestamped folder
with full-page PNGs, `index.html`, and `manifest.json`. Earlier runs are preserved.
Screenshots are ignored by Git; tooling stays outside production `src`.

## Runtime and credentials

- Frontend defaults to `http://127.0.0.1:5173`; use `SCREENSHOT_BASE_URL` for another
  HTTP loopback frontend origin. The application API remains explicitly
  `http://127.0.0.1:8000`.
- Uses the installed Chrome browser through Playwright. Set
  `SCREENSHOT_BROWSER_CHANNEL=msedge` to use installed Edge, or `chromium` if a
  Playwright Chromium installation already exists. This script does not install
  browsers or change application runtimes.
- Authenticates `demo.employee001@example.com` using Windows Credential Manager
  target `SkillPool/shared-demo-login`, with the existing
  `TeyvatCore/teyvatcore-demo-v1/shared-login` target retained as a compatibility fallback. The Python helper defaults
  to the existing backend virtual environment. `SCREENSHOT_PYTHON` can point to
  another Python 3 interpreter; no Python dependencies are needed.
- On other platforms, provide `SCREENSHOT_DEMO_PASSWORD` through a secure
  environment/secret manager. Never put a password in command arguments, source,
  a shared terminal transcript, or shell history. Do not run `demo-login.py`
  directly: it returns a token through a private subprocess pipe to the runner.
- The login endpoint was inspected: it checks a password and returns a JWT
  without updating records. Tokens stay in memory/ephemeral browser contexts;
  no saved authentication state, HAR, traces, videos, or persistent profiles.

For fully offline API fixtures (Vite must still be running):

```powershell
npm run screenshots -- --fixtures-only
```

Live captures are explicitly marked skipped in that mode. If real demo login or
preflight reads fail, the runner still captures fixtures, records the failure,
and exits nonzero. A real demo login cannot be claimed from fixture results.

## Coverage and safety

The app has `/login`, `/manager`, and `/dashboard`; Manager tabs are local state,
not individual project routes. Capture coverage includes the project list,
Overview, Requirements, Staffing, AI Analyst, creation/editing forms, comparison
results, near matches, missing evidence, expanded candidate disclosures,
certification filters, collapsed Staffing, employee profile/skills/certifications/
experience, employee add/edit dialogs, employee-only authorization redirect,
loading, empty, error, stale, and AI unavailable states.

All states run at 1440x1000, 768x1024, and 390x844 with full-page capture, fixed
locale/timezone/time, reduced motion, hidden carets, disabled screenshot
animations, explicit ready markers, loaded images, and `document.fonts.ready`.
Transient states use gated mock responses released after capture, not arbitrary
sleep delays.

The only real requests are the verified demo login and six exact GET endpoints:
`/auth/me`, `/manager/projects`, `/skills`, `/skills/me`, `/certifications/me`,
and `/projects/me`. Redirects are rejected. Only `[DEMO:v1]` projects and known
demo certifications enter live screenshots. Identity, project free text, roles,
milestone labels, certification credentials, and experience descriptions are
pseudonymized or removed. Avatar/file APIs are mocked empty. Salary, private HR
fields, contacts, raw responses, passwords, and tokens are never saved.

Live captures consume the sanitized, read-only preflight snapshot. Recommendations
and AI results are **fictional fixtures**, including populated/near-match states;
the runner never invokes live matching or Gemma. This is visual coverage, not a
backend integration or AI-quality test. Every mutation, unrecognized API request,
and external HTTP resource is blocked. Dialogs are opened but never submitted.

The manifest lists every captured, skipped, or failed state, actual PNG dimensions,
and horizontal overflow. A full-page PNG may be wider than its requested viewport
when the existing application overflows; this is flagged in the gallery rather
than cropped or silently corrected by screenshot-only CSS. An inaccessible
state does not silently disappear. Failures or unexpected blocked requests cause
a nonzero exit. Browser processes/contexts are closed on completion.

Limitations: Chrome-only by default; screenshots do not prove accessibility,
business-rule correctness, or support for unenumerated future UI states. Add new
routes/states to the scenario list when the application grows. No delete/upload
dialogs or actual save completion is exercised against the live API.
