# Balagh web application

Run in this directory with Node 24 and npm. React Router serves the bilingual public site, personal tracking at /track and staff workspace at /staff. Choose the language in the header. Only the language preference persists in local storage. The bundled fonts are IBM Plex Sans Arabic and Inter. Vite includes the Tailwind plugin specified by SRS §7.5.

```sh
npm ci
npm run dev -- --host 127.0.0.1
```

## Verification

```sh
npm run lint
npm run typecheck
npm run build
```

Vite writes the static build to the ignored `dist/` directory. Staff and tracking share same-origin API helpers. Keep private responses out of persistent browser storage. The only browser setting is `VITE_API_BASE_URL`. Browser route guards support navigation. The backend enforces access on every privileged request.
