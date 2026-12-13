# Agent AI (`/agent`): a small local model

The placement-brief assistant answers with **Qwen3 4B Instruct 2507**, running on the laptop GPU in LM Studio.
No API, nothing leaves the machine.

- **Browser** `web/src/services/agentService.ts` sends the conversation and what the brief extractor
  (`briefService.ts`, rules, not AI) already found, and streams the reply.
- **API** `api/agent_routes.py`: `POST /agent/chat` (login required) fixes the system prompt, caps the history
  (20 turns, 4000 chars each) and streams from LM Studio. `GET /agent/status` → `{online, model}`, shown in the
  agent header ("Qwen3 4B, local").
- **Model** LM Studio server on `127.0.0.1:1234`, model loaded under the identifier `seamly-agent`:

```
lms server start
lms load qwen/qwen3-4b-2507 --identifier seamly-agent -c 8192 --gpu max -y
```

  ~2.3 GB VRAM, first token in < 1 s. Override with `SEAMLY_LLM_URL`, `SEAMLY_LLM_MODEL`, `SEAMLY_LLM_LABEL`.

The "Trimite brief-ul în Studio" button is still decided by the rule-based extractor, not by the model, so a model
mistake cannot send an incomplete brief. When the model is off, the API returns 503 and the page falls back to the
scripted guide (header says "ghid scriptat").

Why 4B and not 8B: Qwen3 8B thinks out loud by default (slower, extra tokens); the 4B 2507 Instruct answers
directly, in decent Romanian, in well under a second. Tests: `api/test_chat.py::test_agent_offline`,
`web/src/__tests__/agent.test.tsx`.

## Brief → English prompt (gateway)

Sponsors write briefs in Romanian. Before planning, the gateway asks the same local model to rewrite the brief as
one English editor instruction (`shared/local_llm.english_placement_prompt`, a glossary pins words a 4B model gets
wrong: *doză* = can, not bottle). The job keeps both texts under `brief_prompt` (`original`, `english`, `by`).
This also feeds the sponsor catalog's routing (`shared/sponsor_catalog.match_for_audience`), which reads English
keywords: product type first (can/bottle → surface object with a real height), then apparel, then signage, then
store backdrops. Before, a Romanian brief never matched any keyword and always fell to the default.
Tests: `tests/test_local_llm.py`, `tests/test_sponsor_routing.py`.
