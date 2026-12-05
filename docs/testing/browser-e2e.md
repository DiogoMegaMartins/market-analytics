# Browser end-to-end testing

The browser acceptance suite uses Playwright against the production-mode Next.js server. It validates browser-visible behaviour rather than only checking HTTP responses.

## Coverage

- Overview page headings, workspace links, and primary navigation.
- Login form required-field validation.
- Visible authentication error when the API rejects credentials.
- Successful login flow, CSRF token storage, and navigation to the thesis workspace.
- Redirect from the protected thesis route to login when no CSRF session marker exists.

The login API is intercepted in browser tests. Tests use synthetic credentials and a synthetic CSRF token; they do not call a live API, Neon, or production services.

## Run locally

From the repository root:

```bash
cd frontend
npm install --no-audit --no-fund
npm install --no-save --no-audit --no-fund @playwright/test@1.58.2
npx playwright install chromium
NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000/api/v1 npm run build
npx playwright test
```

Playwright starts the production frontend server on `127.0.0.1:3000`. Set `PLAYWRIGHT_BASE_URL` to override the browser base URL; the server configuration must be adjusted if using a different port.

## CI

The `Market Analytics Browser E2E` workflow runs on pull requests targeting `main` or `develop`, pushes to `main`, and manual dispatch. It installs Chromium, builds the frontend, runs the browser suite, and retains HTML reports and traces for seven days.

A passing browser suite complements, but does not replace, authenticated backend acceptance, PostgreSQL integration tests, security scans, or operational recovery/load exercises.
