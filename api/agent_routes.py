"""Agent AI: the placement-brief assistant, answered by a small model running on this machine.

The model runs in LM Studio's local server (OpenAI-compatible, 127.0.0.1:1234) - default Qwen3 4B Instruct 2507,
loaded as `seamly-agent`. Nothing leaves the laptop. The browser never talks to LM Studio directly: it goes through
this route, which needs a login and fixes the system prompt.
"""
import json

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from api.auth import current_user_required
from api.db import User
from shared.local_llm import LLM_LABEL, LLM_MODEL, LLM_URL

router = APIRouter(prefix="/agent", tags=["agent"])

SYSTEM = """Ești asistentul Seamly. Seamly inserează produsul unui sponsor direct într-un video deja filmat de un \
creator (fără refilmare, fără editor): produsul stă fix pe o suprafață reală din cadru, cu lumina scenei, iar \
sunetul original rămâne neatins. Ajuți utilizatorul ({role}) să facă un brief de plasare.
Un brief are nevoie de: produsul și locul din cadru (obligatorii); momentul, publicul și regulile de brand safety \
(opționale). Ce s-a înțeles până acum din conversație:
{brief}
Reguli: răspunzi doar în română, scurt (cel mult 120 de cuvinte), cu markdown simplu. Întrebi doar ce lipsește, \
câte un lucru sau două odată. Nu inventa detalii despre video, prețuri sau rezultate. Când produsul și locul sunt \
cunoscute, spune că brief-ul e gata și că utilizatorul poate apăsa «Trimite brief-ul în Studio». Nu discuta alte \
subiecte decât plasarea produselor în video."""


class Turn(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=4000)


class AgentChat(BaseModel):
    messages: list[Turn] = Field(min_length=1, max_length=40)
    role: str = Field("creator", max_length=20)
    brief: dict[str, str | None] = {}


@router.get("/status", summary="Which local model answers the agent, and whether it is up")
def status():
    try:
        ids = [m["id"] for m in httpx.get(LLM_URL + "/models", timeout=2).json()["data"]]
    except (httpx.HTTPError, KeyError, ValueError):
        return {"online": False, "model": LLM_LABEL}
    return {"online": LLM_MODEL in ids, "model": LLM_LABEL}


@router.post("/chat", summary="Stream the agent's reply (plain text) from the local model")
def chat(body: AgentChat, _: User = Depends(current_user_required)):
    known = "\n".join(f"- {k}: {v or 'lipsește'}" for k, v in body.brief.items() if len(k) < 20) or "- nimic încă"
    msgs = [{"role": "system", "content": SYSTEM.format(role=body.role[:20], brief=known[:1500])},
            *[t.model_dump() for t in body.messages[-20:]]]
    if body.brief.get("produs") and body.brief.get("loc în cadru"):  # same rule as the web app's Studio button
        # last, right before the answer: a 4B model follows a late, short instruction far better than one in the prompt
        msgs.append({"role": "system", "content": (
            "Brief-ul ESTE GATA (produsul și locul sunt cunoscute). Confirmă-l în 2-4 rânduri, fără ❌ și fără să spui "
            "că lipsește ceva sau că nu e gata. Spune să apese «Trimite brief-ul în Studio». Poți sugera, opțional, "
            "un singur detaliu în plus.")})
    try:  # open the stream first so an offline model is a clean 503, not a broken stream
        client = httpx.Client(timeout=httpx.Timeout(60, connect=3))
        resp = client.send(client.build_request("POST", LLM_URL + "/chat/completions", json={
            "model": LLM_MODEL, "messages": msgs, "stream": True, "temperature": 0.4, "max_tokens": 400}), stream=True)
    except httpx.HTTPError:
        raise HTTPException(503, "the local model is not running (start LM Studio's server and load seamly-agent)")
    if resp.status_code != 200:
        resp.close(); client.close()
        raise HTTPException(503, "the local model refused the request")

    def tokens():
        try:
            for line in resp.iter_lines():
                if line.startswith("data: ") and line != "data: [DONE]":
                    delta = json.loads(line[6:])["choices"][0]["delta"].get("content")
                    if delta:
                        yield delta
        finally:
            resp.close(); client.close()
    return StreamingResponse(tokens(), media_type="text/plain; charset=utf-8")
