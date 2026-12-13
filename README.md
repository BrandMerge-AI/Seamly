<div align="center">

<img src="web/public/favicon.svg" width="64" alt="Seamly logo">

# Seamly

**Sponsor products placed into videos that are already filmed. No reshoot, no editor.**

A marketplace where brands and creators meet, agree on a brief in an end-to-end encrypted chat,
and get the product placed into the creator's existing clip, on a real surface, with the original sound.

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React 19](https://img.shields.io/badge/React_19-20232A?logo=react&logoColor=61DAFB)
![Vite](https://img.shields.io/badge/Vite-646CFF?logo=vite&logoColor=white)
![FFmpeg](https://img.shields.io/badge/FFmpeg-007808?logo=ffmpeg&logoColor=white)
![Local LLM](https://img.shields.io/badge/agent-Qwen3_4B_(local)-e7239c)
![E2E chat](https://img.shields.io/badge/chat-end--to--end_encrypted-23e76e)

<img src="docs/media/before-after.gif" width="440" alt="Before and after: the Seamly logo appears on the presenter's shirt">

<sub>Left: the clip as filmed at the hackathon. Right: with the sponsor's logo on the shirt. It follows the motion and the folds; the rest of the frame and the sound are untouched.</sub>

</div>

---

## What it does

| | |
|---|---|
| 🔎 **Discover** | 750+ real Romanian and international creators and companies, with reach and engagement, filterable by niche, zone and audience. |
| 💬 **Agree on a brief** | Sponsor ↔ creator chat, **end-to-end encrypted** (ECDH P-256 + AES-GCM in the browser; the server only stores ciphertext). The Studio panel holds the brief: product photos, placement, rules, the creator's clip. |
| 🤖 **Write the brief with an agent** | The Agent AI turns a rough idea into a placement brief. It runs **Qwen3 4B on our own GPU**; nothing leaves the machine. |
| 🎬 **Place the product** | One click in the chat (or the Studio page): the pipeline finds the spot, inserts the product, keeps the original audio, runs a QA check, and the finished video lands back in the conversation. |

## See it

<table>
<tr>
<td width="50%"><img src="docs/media/home.jpg" alt="Home page"><br><sub><b>Home</b>: interactive before/after slider</sub></td>
<td width="50%"><img src="docs/media/studio-result.jpg" alt="Studio result"><br><sub><b>Studio</b>: upload, brief, live progress, frame-locked compare</sub></td>
</tr>
<tr>
<td><img src="docs/media/chat-studio.jpg" alt="Chat with a generated placement"><br><sub><b>Chat + Studio panel</b>: the placement generated from the brief, with an honest QA note</sub></td>
<td><img src="docs/media/agent.jpg" alt="Agent AI"><br><sub><b>Agent AI</b>: local Qwen3 4B drafts the brief; rules decide when it is ready</sub></td>
</tr>
<tr>
<td colspan="2"><img src="docs/media/creators.jpg" alt="Discover creators"><br><sub><b>Discover</b>: real creators and companies, imported from public profiles</sub></td>
</tr>
</table>

<details>
<summary><b>▶ Try the demos yourself</b> (no GPU, no API key)</summary>

1. Start the website (see [Quick start](#quick-start)); only `web/` is needed.
2. **Home** → drag the before/after slider.
3. **Studio** → **Vezi demo**: a full simulated run, from upload to the frame-locked result player.
4. With the API running too: log in with a demo account (`GET /auth/demo-accounts`), open **Agent AI**, and type a
   brief in Romanian; then **Descoperă** to browse creators and message one.

</details>

## How it works

```mermaid
flowchart LR
  subgraph Browser
    W["Website<br/>React 19 + Vite"]
  end
  subgraph Local["Our machine"]
    API["Platform API · FastAPI<br/>accounts · discover · E2E chat"]
    LLM["Qwen3 4B<br/>LM Studio (local GPU)"]
    GW["Placement gateway<br/>scene and speech analysis · chunking<br/>conform · splice · original audio"]
    ENG["engine/<br/>FFmpeg · CoTracker3 · SAM 2<br/>Real-ESRGAN · RIFE"]
    HN["Heavy node (16 GB GPU)<br/>Qwen3-VL planner · Wan 2.1 VACE"]
  end
  subgraph Cloud["Gemini API (optional)"]
    G["planner/QA · Nano Banana 3 keyframes · Omni video"]
  end
  W --> API
  W --> GW
  API -->|agent replies| LLM
  API -->|Generează plasarea| GW
  GW -->|brief → English prompt| LLM
  GW --> ENG
  GW -->|local route| HN
  GW -.->|cloud route| G
```

### What runs on our own hardware

| Step | Where |
|---|---|
| Accounts, marketplace, creator import, encrypted chat, notifications | **local**: FastAPI + SQLite, Web Crypto in the browser |
| Agent AI, and turning a Romanian brief into an English editor prompt | **local**: Qwen3 4B in LM Studio |
| Scene cuts, speech/silence map, chunking, sponsor ↔ audience match | **local**: FFmpeg, NumPy |
| Surface tracking, masks, occlusion, upscaling, frame interpolation | **local**: CoTracker3, SAM 2, Real-ESRGAN, RIFE (`engine/`) |
| Placement planning, generative inpainting, QA (local route) | **local**: Qwen3-VL + Wan 2.1 VACE on the 16 GB heavy node |
| Placement planning, keyframe edit and motion, QA (cloud route) | Gemini API: Neon, Nano Banana 3, Omni 1.2 Flash |
| Matching the generated clip to the source's frames, fps and colour; splicing; **original audio kept** | **local**: FFmpeg |

The cloud route is used when a `GEMINI_API_KEY` is set (about $0.07 per output second at 720p); without it
everything runs on our own GPUs. Details and limits : [docs/GEMINI_CLOUD.md](docs/GEMINI_CLOUD.md).

## Quick start

Needs **Python 3.12**, **Node 20+**, **FFmpeg** (`winget install Gyan.FFmpeg`).

```powershell
uv venv .venv; uv pip install --python .venv -r requirements.txt   # platform API
cd web; npm install; cd ..
Copy-Item .env.example .env                                         # keys are optional
```

<details>
<summary><b>Run everything</b> (one terminal each)</summary>

```powershell
# Website: http://localhost:5173 (proxies /api -> :8002 and /gateway -> :8000)
cd web; npm run dev

# Platform API: http://127.0.0.1:8002/docs
.\.venv\Scripts\python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8002

# Placement gateway (keep it on 127.0.0.1: it reads local file paths)
.\.venv\Scripts\python.exe gateway\gateway_server.py --host 127.0.0.1 --port 8000

# Local model for the Agent AI and brief translation
lms server start; lms load qwen/qwen3-4b-2507 --identifier seamly-agent -c 8192 --gpu max -y
```

Local GPU route instead of the cloud: [docs/HEAVY_NODE.md](docs/HEAVY_NODE.md), [docs/CONNECT.md](docs/CONNECT.md)
(two laptops over an SSH tunnel), `scripts/setup_models.ps1` for the vision workers.

</details>

## Repository map

```
api/            platform API: auth, discover, E2E chat + Studio brief, agent, /projects pipeline
gateway/        placement gateway the website uses (local route + Gemini cloud route)
heavy_node/     16 GB GPU server: Qwen3-VL planner/QA, Wan 2.1 VACE inpainting
engine/         video engine: frame-exact slicer/splicer, tier 1 planar, tier 2 composite, tier 3 object, GPU workers
shared/         contracts between them (schemas, sponsor catalog, scene analyzer, local LLM client)
web/            the website (React 19, Vite, Tailwind 4)
presentation/   the pitch video, rendered with Remotion from the live site
tools/          3D "lathe" product from one photo, tracked placement of round products
tests/          gateway, heavy-node and shared tests
data/creators/  the imported creator and company lists
docs/           design docs (index below)
scripts/        heavy-node setup, SSH tunnel, model download
```

## Tests

```powershell
.\.venv\Scripts\python.exe -m api.test_chat            # chat, E2E rules, generation, agent
.\.venv\Scripts\python.exe -m api.test_platform        # accounts, marketplace, campaigns -> projects
.\.venv\Scripts\python.exe -m api.test_creator_import
Get-ChildItem tests\*.py | ForEach-Object { .\.venv\Scripts\python.exe $_ }
.\.venv\Scripts\python.exe engine\test_tier1.py; .\.venv\Scripts\python.exe engine\test_e2e.py
cd web; npx tsc -b; npx vitest run
```

## Docs

| | |
|---|---|
| [GEMINI_CLOUD](docs/GEMINI_CLOUD.md) | the cloud placement route, costs, what stays local, known limits |
| [AGENT](docs/AGENT.md) | the local Qwen3 4B agent and brief translation |
| [CHAT](docs/CHAT.md) | encrypted chat, Studio brief, in-chat generation |
| [PIPELINE](docs/PIPELINE.md) | end-to-end data flow and the gateway ↔ heavy-node wire contract |
| [HEAVY_NODE](docs/HEAVY_NODE.md) · [ARCHITECTURE](docs/ARCHITECTURE.md) · [CONNECT](docs/CONNECT.md) | the local GPU route on two laptops |
| [API](docs/API.md) | platform API reference and the `/projects` pipeline |
| [CREATOR_IMPORT](docs/CREATOR_IMPORT.md) | how the creator and company lists were built |
| [STATUS](docs/STATUS.md) | what is verified, what is left |
