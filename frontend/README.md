# Balagh web application

Run in this directory with Node 24 and npm. The React/TypeScript entry renders one Arabic, right-to-left placeholder with the Balagh name. Vite includes the Tailwind plugin specified by SRS §7.5.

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

Vite writes the static build to the ignored `dist/` directory. Future features should group UI by feature and centralize FastAPI calls in a service layer. The only browser setting is `VITE_API_BASE_URL`. Browser route guards support navigation. The backend enforces access on every privileged request.
