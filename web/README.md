# Seamly web

The site: landing page, **Studio** (upload a video → sponsor & audience → live pipeline progress → before/after),
**Agent AI** (chat that builds a placement brief and sends it to Studio), discover brands/creators, profile, login.
Merged from two iterations (the React agent app + the static site, whose look won). No payments, budgets or prices.

## Run

```
npm ci
npm run dev        # http://localhost:5173
npm run build      # dist/
npx vitest run     # 13 tests
```

- **Gateway:** Studio talks only to the gateway (`raul_gateway_8gb/gateway_server.py`, port 8000).
  Set `VITE_GATEWAY_URL` or change it in Studio → "Setări" (saved in the browser). Default `http://127.0.0.1:8000`.
- **Demo mode:** if the gateway is offline, or with "Vezi demo", Studio simulates the stages and shows
  `public/demo/original.mp4` → `public/demo/customized.mp4` (the Coca-Cola bottle on the ledge). The `.mp4` files are
  git-ignored: copy them in from the shared drive / the render output before a demo.
- **Login is a demo:** the session lives in localStorage; nothing is sent anywhere.

## Layout

| Path | What |
|---|---|
| `src/pages/` | one file per route (`App.tsx` lists the routes) |
| `src/components/home/` | landing sections, before/after slider |
| `src/components/studio/` | Studio steps, gateway bar |
| `src/components/agent/`, `src/services/`, `src/hooks/` | Agent AI chat, mock stream, persistence, brief extraction |
| `src/lib/` | gateway client + types (copies of `../frontend_contract/`, with fixes) |
| `src/index.css` | design tokens (`--pink`, `--green`, `--grad`, …) and shared classes (`.glass`, `.btn`, `.card`, …) |
