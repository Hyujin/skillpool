# SkillPool frontend

Workforce skills management and AI-assisted project staffing platform.

React + TypeScript + Vite. Routes: `/login`, `/dashboard`, and the protected
`/manager` workspace. Project sections preserve drafts, optimistic concurrency,
and stale-response protections.

For local development, run `npm ci` and `npm run dev` from `frontend`. Before requesting commit or publication approval, use a clean candidate checkout and the [workflow](../.github/workflows/frontend-tests.yml) Node version (currently 22). Run these commands in order from `frontend`.

```sh
npm ci
npm run lint
npm run test:ci
npm run build
```

Require zero lint errors and warnings. Record each result separately, including test totals, TypeScript and Vite. A successful build cannot substitute for ESLint. Check the full output for failures and run affected authenticated browser journeys against isolated fixtures.

The local API is `http://127.0.0.1:8000`. Sessions use `skillpool_access_token`;
legacy sessions migrate on access. Logout clears both keys.

For visual review, see [the screenshot runner](scripts/screenshots/README.md).
Run `npm run screenshots` with the local frontend/backend available, or
`npm run screenshots -- --fixtures-only` for fictional fixture capture.

Independent, non-commercial portfolio project. See the [main README](../README.md)
and [compatibility inventory](../REBRAND.md).
