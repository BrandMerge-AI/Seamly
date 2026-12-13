"""The small local model (LM Studio's OpenAI-compatible server on this machine; default Qwen3 4B Instruct 2507,
loaded as `seamly-agent`). Used by the Agent AI page (api/agent_routes.py) and by the gateway to turn a sponsor's
brief into an English placement instruction. Nothing here leaves the laptop. Setup: docs/AGENT.md.
"""
import os

import httpx

LLM_URL = os.environ.get("SEAMLY_LLM_URL", "http://127.0.0.1:1234/v1").rstrip("/")
LLM_MODEL = os.environ.get("SEAMLY_LLM_MODEL", "seamly-agent")
LLM_LABEL = os.environ.get("SEAMLY_LLM_LABEL", "Qwen3 4B")

_PROMPT_SYSTEM = """You turn a sponsor's product-placement brief into ONE instruction for an AI video editor.
The brief can be in any language (often Romanian); always answer in English.
Write 1-3 plain sentences, nothing else (no quotes, no preamble):
- what to add: the product with its brand name and type (bottle, can, logo on a shirt, banner...);
- where: the physical object or surface named in the brief (a table, a desk, the creator's shirt); never invent one;
- what to avoid, ONLY if the brief itself says to avoid something (fără, evită, nimic, nu...); otherwise write no avoid sentence;
- end with: Keep everything else in the video unchanged.
Keep every location word of the brief (in the background, behind, next to, on the left...).
Use only what the brief says; do not add colours, sizes or details it does not give.
Romanian words to get right: doză = can (never bottle), sticlă = bottle, cutie = box, pahar = glass, tricou = T-shirt,
hanorac = hoodie, șapcă = cap, masă = table, față de masă = tablecloth, birou = desk, raft = shelf, perete = wall,
din fundal = in the background, eticheta = the label."""


def english_placement_prompt(brand: str, brief: str, timeout: float = 30) -> str | None:
    """The brief as an English editor instruction, or None when the local model is off (caller keeps the original)."""
    is_local = any(h in LLM_URL for h in ("127.0.0.1", "localhost"))
    try:
        r = httpx.post(
            LLM_URL + "/chat/completions",
            timeout=httpx.Timeout(timeout, connect=2),
            trust_env=not is_local,
            json={
                "model": LLM_MODEL, "temperature": 0.1, "max_tokens": 200,
                "messages": [{"role": "system", "content": _PROMPT_SYSTEM},
                             {"role": "user", "content": f"Brand: {brand}\nBrief: {brief[:2000]}"}],
            },
        )
        text = r.json()["choices"][0]["message"]["content"].strip().strip('"').strip()
    except (httpx.HTTPError, KeyError, IndexError, ValueError):
        return None
    return text if r.status_code == 200 and 10 < len(text) < 1200 else None
