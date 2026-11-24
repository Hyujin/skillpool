# SkillPool frontend

Workforce skills management and AI-assisted project staffing platform.

React + TypeScript + Vite. Routes: `/login`, `/dashboard`, and the protected
`/manager` workspace. Project sections preserve drafts, optimistic concurrency,
and stale-response protections.

```sh
npm ci
npm run dev
npm test
npm run lint
npm run build
```

The local API is `http://127.0.0.1:8000`. Sessions use `skillpool_access_token`;
legacy sessions migrate on access. Logout clears both keys.

For visual review, see [the screenshot runner](scripts/screenshots/README.md).
Run `npm run screenshots` with the local frontend/backend available, or
`npm run screenshots -- --fixtures-only` for fictional fixture capture.

Independent, non-commercial portfolio project. See the [main README](../README.md)
and [compatibility inventory](../REBRAND.md).
