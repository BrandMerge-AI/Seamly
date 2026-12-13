# Seamly web

The site: landing page, **Studio** (upload a video → sponsor & audience → live pipeline progress → before/after),
**Agent AI** (chat that builds a placement brief and sends it to Studio), discover brands/creators (real profiles from the platform API on :8002, see `docs/CREATOR_IMPORT.md`), profile, login, **Mesaje** (end-to-end encrypted sponsor↔creator chat with a Studio brief, see `docs/CHAT.md`; the browser crypto needs `localhost` or HTTPS).
Merged from two iterations (the React agent app + the static site, whose look won). No payments, budgets or prices.

## Run

```
npm ci
npm run dev        # http://localhost:5173
npm run build      # dist/
npx vitest run     # 13 tests
```

- **Gateway:** Studio talks only to the gateway (`gateway/gateway_server.py`, port 8000).
  Set `VITE_GATEWAY_URL` or change it in Studio → "Setări" (saved in the browser). Default `http://127.0.0.1:8000`.
- **Demo mode:** if the gateway is offline, or with "Vezi demo", Studio simulates the stages and shows the demo
  result. Demo files in `public/demo/` (git-ignored, copy them in before a demo):
  - `compare.mp4`: 15 s, 1440×1280, 24 fps; left half = original, right half = AI result (Seamly logo on the
    presenter's sweater). Both before/after players draw from this ONE file onto a canvas, so the two sides come from
    the same decoded frame and cannot drift (two `<video>` elements did). Built with:
    `ffmpeg -i original.mp4 -i ai.mp4 -filter_complex "[0:v]trim=0:15,setpts=PTS-STARTPTS,fps=24,scale=720:1280,setsar=1[b];[1:v]trim=0:15,setpts=PTS-STARTPTS,fps=24,setsar=1[a];[b][a]hstack" -t 15 compare.mp4`
  - `original.mp4`, `customized.mp4` (15 s each, the download), `poster.jpg`.
  - Real gateway results come as two files, so they use two synced `<video>` elements (re-synced every frame).
- **Login is real:** it uses the platform API in `api/` (JWT, PBKDF2-hashed passwords, SQLite `seamly.db`).
  Run it on port 8002, because the video gateway already uses 8000:
  `.venv/Scripts/python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8002`
  (other address: `VITE_API_URL`). Login, signup, profile edits (`PATCH /auth/me`) and logout all go through it;
  the token and user are kept in localStorage (`seamly_token`, `seamly_session`) and re-checked with `/auth/me`
  on every page load. Seeded demo accounts use password `seamly123`: `brand@beachplease.demo` (Beach, Please!, the
  presentation account; `api/seed.py` adds it to existing databases too), `brand@pepsi.demo`, `elena@creator.demo`
  (`GET /auth/demo-accounts`). The API calls creators `partner`. If the API is down the form says so.

## Layout

| Path | What |
|---|---|
| `src/pages/` | one file per route (`App.tsx` lists the routes) |
| `src/components/home/` | landing sections, before/after slider |
| `src/components/studio/` | Studio steps, gateway bar |
| `src/components/agent/`, `src/services/`, `src/hooks/` | Agent AI chat (local Qwen3 4B, scripted fallback), persistence, brief extraction |
| `src/pages/MessagesPage.tsx`, `src/components/chat/`, `src/lib/chatApi.ts`, `src/lib/e2e.ts` | Sponsor↔creator chat, Studio brief panel, chat API client, end-to-end encryption |
| `src/lib/` | gateway client + types (`gateway.ts`, `api_types.ts`), chat API, E2E crypto, notifications |
| `src/index.css` | design tokens (`--pink`, `--green`, `--grad`, …) and shared classes (`.glass`, `.btn`, `.card`, …) |
