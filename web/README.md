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
- **Demo mode:** if the gateway is offline, or with "Vezi demo", Studio simulates the stages and shows the demo
  result. Demo files in `public/demo/` (git-ignored, copy them in before a demo):
  - `compare.mp4`: 15 s, 1440×1280, 24 fps; left half = original, right half = AI result (Seamly logo on the
    presenter's sweater). Both before/after players draw from this ONE file onto a canvas, so the two sides come from
    the same decoded frame and cannot drift (two `<video>` elements did). Built with:
    `ffmpeg -i original.mp4 -i ai.mp4 -filter_complex "[0:v]trim=0:15,setpts=PTS-STARTPTS,fps=24,scale=720:1280,setsar=1[b];[1:v]trim=0:15,setpts=PTS-STARTPTS,fps=24,setsar=1[a];[b][a]hstack" -t 15 compare.mp4`
  - `original.mp4`, `customized.mp4` (15 s each, the download), `poster.jpg`.
  - Real gateway results come as two files, so they use two synced `<video>` elements (re-synced every frame).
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
