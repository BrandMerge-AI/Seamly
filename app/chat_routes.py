"""Creator <-> sponsor chat. One conversation = one Project between a brand and a partner, so a chat that turns
into a collaboration already has its project. Inside it, the Studio brief: the sponsor's requirements and product
photos, and the creator's source video. No AI generation yet: the brief is what an image/video model will get later.

Every route needs a logged-in user, and only the two people in a conversation can see it (others get 404).

Security model:
- Chat text is end-to-end encrypted in the browser (web/src/lib/e2e.ts, ECDH P-256 + AES-GCM). The server stores
  and relays only ciphertext ("e2e1:<iv>:<data>") and refuses plaintext text messages.
- The Studio brief (requirements, product photos, the creator's video) is NOT end-to-end encrypted: the platform's
  AI step has to read it. Its files live outside the public /storage folder and are served only through links
  signed for one conversation that expire after a few hours.
"""
import hashlib
import hmac
import os
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, SQLModel, func, select

from .auth import SECRET_KEY, current_user_required, to_public
from .db import ROOT, Message, Project, SenderRole, User, UserPublic, _now, get_session

router = APIRouter(prefix="/chat", tags=["chat"])
FILES = ROOT / "chat_files"  # git-ignored, NOT under the publicly mounted /storage
LINK_TTL_SEC = 6 * 3600
E2E_PREFIX = "e2e1:"
# The placement pipeline (raul_gateway_8gb/gateway_server.py). It reads the brief's files straight from disk, so it
# must run on this machine, bound to 127.0.0.1: it accepts any local path.
GATEWAY_URL = os.environ.get("SEAMLY_GATEWAY_URL", "http://127.0.0.1:8000").rstrip("/")
_finish_lock = threading.Lock()  # shortcut: one API process; several workers would need a DB-level guard

IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
VIDEO_TYPES = {"video/mp4": ".mp4", "video/quicktime": ".mov", "video/webm": ".webm"}
MAX_IMAGE_BYTES = 15 * 1024 ** 2
MAX_VIDEO_BYTES = 4 * 1024 ** 3  # 4K source clips are big; the laptop disk is the limit
MAX_ASSETS = 12


class ConversationOut(SQLModel):
    id: int
    other: UserPublic = Field(description="other.public_key encrypts messages to them; other.unclaimed = nobody "
                                          "has claimed the imported profile yet, so nobody can read messages")
    my_role: SenderRole
    my_public_key: str = Field(description="for the safety code both sides compare")
    brief: dict
    last_message: Message | None
    unread: int
    updated_at: datetime


class StartBody(BaseModel):
    user_id: int


class TextBody(BaseModel):
    content: str = Field(min_length=1, max_length=12000, description="ciphertext from the browser: e2e1:<iv>:<data>")


class BriefBody(BaseModel):
    requirements: str | None = Field(default=None, max_length=4000)
    product: str | None = Field(default=None, max_length=200)
    placement: str | None = Field(default=None, max_length=200)


def _is_brand(p: Project, me: User) -> bool:
    return p.brand_id == me.id


def _conv(s: Session, cid: int, me: User) -> Project:
    p = s.get(Project, cid)
    if not p or me.id not in (p.brand_id, p.partner_id):
        raise HTTPException(404, "conversation not found")
    return p


def _sign(url: str | None) -> str | None:
    """Add an expiring signature to a stored /chat/files/... path, so <img>/<video> can load it without a header."""
    if not url:
        return url
    exp = (int(time.time()) // 3600 + 1) * 3600 + LINK_TTL_SEC  # whole hours: same link for an hour, browser caches it
    sig = hmac.new(SECRET_KEY, f"{url}|{exp}".encode(), hashlib.sha256).hexdigest()[:40]
    return f"{url}?exp={exp}&sig={sig}"


def _signed_brief(brief: dict | None) -> dict:
    b = dict(brief or {})
    if b.get("assets"):
        b["assets"] = [{**a, "url": _sign(a["url"])} for a in b["assets"]]
    if b.get("video"):
        b["video"] = {**b["video"], "url": _sign(b["video"]["url"])}
    if b.get("result"):
        b["result"] = {**b["result"], "url": _sign(b["result"]["url"])}
    return b


def _signed_msg(m: Message) -> dict:
    d = m.model_dump()
    d["attachment_url"] = _sign(d["attachment_url"])
    return d


def _out(s: Session, p: Project, me: User) -> ConversationOut:
    other = s.get(User, p.partner_id if _is_brand(p, me) else p.brand_id)
    read = p.brand_read_id if _is_brand(p, me) else p.partner_read_id
    last = s.exec(select(Message).where(Message.project_id == p.id).order_by(Message.id.desc())).first()
    unread = s.exec(select(func.count()).select_from(Message).where(
        Message.project_id == p.id, Message.id > read, Message.sender_user_id != me.id)).one()
    return ConversationOut(id=p.id, other=to_public(other), my_role=me.role, my_public_key=me.public_key,
                           brief=_signed_brief(p.brief),
                           last_message=last, unread=unread,
                           updated_at=last.created_at if last else p.created_at)


def _post(s: Session, p: Project, me: User, content: str, kind: str = "text", url: str | None = None) -> Message:
    m = Message(project_id=p.id, sender_role=me.role, sender_user_id=me.id, content=content, kind=kind,
                attachment_url=url)
    s.add(m); s.commit(); s.refresh(m)
    return m


async def _save(upload: UploadFile, types: dict[str, str], limit: int, folder: Path) -> tuple[str, str]:
    """Stream an upload to `folder` under a random name; returns (url, original file name)."""
    ext = types.get(upload.content_type or "")
    if not ext:
        raise HTTPException(415, f"unsupported file type {upload.content_type}; allowed: {', '.join(types)}")
    folder.mkdir(parents=True, exist_ok=True)  # under FILES
    dest = folder / f"{uuid.uuid4().hex}{ext}"
    size = 0
    with dest.open("wb") as f:
        while chunk := await upload.read(1 << 20):
            size += len(chunk)
            if size > limit:
                f.close(); dest.unlink()
                raise HTTPException(413, f"file larger than {limit // 1024 ** 2} MB")
            f.write(chunk)
    if not size:
        dest.unlink()
        raise HTTPException(422, "empty file")
    name = Path(upload.filename or "fisier").name[:120]
    return "/chat/files/" + dest.relative_to(FILES).as_posix(), name


@router.get("/conversations", response_model=list[ConversationOut], summary="My conversations, latest activity first")
def list_conversations(me: User = Depends(current_user_required), s: Session = Depends(get_session)):
    projects = s.exec(select(Project).where((Project.brand_id == me.id) | (Project.partner_id == me.id),
                                            Project.brand_id.is_not(None), Project.partner_id.is_not(None))).all()
    return sorted((_out(s, p, me) for p in projects), key=lambda c: c.updated_at, reverse=True)


@router.post("/conversations", response_model=ConversationOut,
             summary="Open (or reopen) the conversation with a creator / sponsor")
def start_conversation(body: StartBody, me: User = Depends(current_user_required), s: Session = Depends(get_session)):
    other = s.get(User, body.user_id)
    if not other:
        raise HTTPException(404, "user not found")
    if other.role == me.role:
        raise HTTPException(422, "a conversation is between a sponsor (brand) and a creator (partner)")
    brand, partner = (me, other) if me.role == SenderRole.BRAND else (other, me)
    pair = select(Project).where(Project.brand_id == brand.id, Project.partner_id == partner.id).order_by(Project.id)
    if not (p := s.exec(pair).first()):
        mine = Project(title=f"{brand.display_name} × {partner.display_name}", brand_id=brand.id,
                       partner_id=partner.id, brief={})
        s.add(mine); s.commit()
        # two requests at once can both create one: everyone keeps the oldest, the extra one is removed
        if (p := s.exec(pair).first()).id != mine.id:
            s.delete(mine); s.commit()
    return _out(s, p, me)


@router.get("/conversations/{cid}", response_model=ConversationOut)
def get_conversation(cid: int, me: User = Depends(current_user_required), s: Session = Depends(get_session)):
    return _out(s, _conv(s, cid, me), me)


@router.get("/conversations/{cid}/messages", response_model=list[Message],
            summary="Messages after `after` (0 = all); marks them read")
def list_messages(cid: int, after: int = 0, me: User = Depends(current_user_required),
                  s: Session = Depends(get_session)):
    p = _conv(s, cid, me)
    msgs = s.exec(select(Message).where(Message.project_id == cid, Message.id > after).order_by(Message.id)).all()
    out = [_signed_msg(m) for m in msgs]  # before the commit below expires the loaded rows
    if msgs:
        field = "brand_read_id" if _is_brand(p, me) else "partner_read_id"
        setattr(p, field, max(getattr(p, field), msgs[-1].id))
        s.add(p); s.commit()
    return out


@router.post("/conversations/{cid}/messages", response_model=Message, status_code=201)
def send_message(cid: int, body: TextBody, me: User = Depends(current_user_required),
                 s: Session = Depends(get_session)):
    p = _conv(s, cid, me)
    if not body.content.startswith(E2E_PREFIX) or body.content.count(":") != 2:
        raise HTTPException(422, "messages must be end-to-end encrypted in the browser (e2e1:<iv>:<data>)")
    if not s.get(User, p.partner_id if _is_brand(p, me) else p.brand_id).public_key:
        raise HTTPException(409, "the other side has no encryption key yet (they have to log in once)")
    return _post(s, p, me, body.content)


@router.put("/conversations/{cid}/brief", response_model=ConversationOut,
            summary="Sponsor only: requirements, product and placement for the Studio brief")
def update_brief(cid: int, body: BriefBody, me: User = Depends(current_user_required),
                 s: Session = Depends(get_session)):
    p = _conv(s, cid, me)
    if not _is_brand(p, me):
        raise HTTPException(403, "only the sponsor edits the brief")
    p.brief = {**(p.brief or {}), **body.model_dump(exclude_none=True)}
    s.add(p); s.commit()
    _post(s, p, me, "A actualizat brief-ul pentru Studio.", kind="brief")
    return _out(s, p, me)


@router.post("/conversations/{cid}/assets", response_model=ConversationOut,
             summary="Sponsor only: add product photos / logos (JPG, PNG, WebP) to the brief")
async def add_assets(cid: int, files: list[UploadFile] = File(...), me: User = Depends(current_user_required),
                     s: Session = Depends(get_session)):
    p = _conv(s, cid, me)
    if not _is_brand(p, me):
        raise HTTPException(403, "only the sponsor adds brief photos")
    assets = list((p.brief or {}).get("assets", []))
    if len(assets) + len(files) > MAX_ASSETS:
        raise HTTPException(422, f"at most {MAX_ASSETS} photos per brief")
    for f in files:
        url, name = await _save(f, IMAGE_TYPES, MAX_IMAGE_BYTES, FILES / str(cid) / "brief")
        assets.append({"url": url, "name": name})
        _post(s, p, me, name, kind="asset", url=url)
    p.brief = {**(p.brief or {}), "assets": assets}
    s.add(p); s.commit()
    return _out(s, p, me)


@router.delete("/conversations/{cid}/assets", response_model=ConversationOut,
               summary="Sponsor only: remove one brief photo by its url")
def remove_asset(cid: int, url: str, me: User = Depends(current_user_required), s: Session = Depends(get_session)):
    p = _conv(s, cid, me)
    if not _is_brand(p, me):
        raise HTTPException(403, "only the sponsor edits the brief")
    url = url.split("?")[0]  # the client sends the signed link it was given
    assets = (p.brief or {}).get("assets", [])
    if url not in [a["url"] for a in assets]:
        raise HTTPException(404, "photo not in this brief")
    p.brief = {**p.brief, "assets": [a for a in assets if a["url"] != url]}  # file kept: the chat still links it
    s.add(p); s.commit()
    return _out(s, p, me)


@router.post("/conversations/{cid}/video", response_model=ConversationOut,
             summary="Creator only: upload the source video (MP4, MOV, WebM) for the brief")
async def upload_video(cid: int, file: UploadFile = File(...), me: User = Depends(current_user_required),
                       s: Session = Depends(get_session)):
    p = _conv(s, cid, me)
    if _is_brand(p, me):
        raise HTTPException(403, "the creator uploads the video")
    url, name = await _save(file, VIDEO_TYPES, MAX_VIDEO_BYTES, FILES / str(cid) / "source")
    p.brief = {**(p.brief or {}), "video": {"url": url, "name": name, "uploaded_at": _now().isoformat()}}
    s.add(p); s.commit()
    _post(s, p, me, name, kind="video", url=url)
    return _out(s, p, me)


@router.get("/files/{cid}/{folder}/{name}", include_in_schema=False)
def get_file(cid: int, folder: str, name: str, exp: int, sig: str):
    """Brief photos and videos, only through a signed link from a conversation response (supports video seeking)."""
    url = f"/chat/files/{cid}/{folder}/{name}"
    good = hmac.new(SECRET_KEY, f"{url}|{exp}".encode(), hashlib.sha256).hexdigest()[:40]
    if exp < time.time() or not hmac.compare_digest(sig, good):
        raise HTTPException(403, "link expired or invalid")
    path = (FILES / str(cid) / folder / name).resolve()
    if not path.is_relative_to(FILES.resolve()) or not path.is_file():
        raise HTTPException(404, "file not found")
    return FileResponse(path)


# ---- Studio: generate the placement from the brief (Nano Banana 3 + Omni via the gateway pipeline) ----

def _disk(url: str) -> Path:
    return FILES / url.removeprefix("/chat/files/")


def _gateway(method: str, path: str, **kw):
    import httpx
    try:
        r = httpx.request(method, GATEWAY_URL + path, timeout=30, **kw)
    except httpx.HTTPError:
        raise HTTPException(503, "the placement pipeline (gateway) is not running")
    return r


@router.post("/conversations/{cid}/generate", response_model=ConversationOut,
             summary="Sponsor only: start the AI placement from the brief (needs the creator's video and a photo)")
def start_generation(cid: int, me: User = Depends(current_user_required), s: Session = Depends(get_session)):
    p = _conv(s, cid, me)
    if not _is_brand(p, me):
        raise HTTPException(403, "only the sponsor starts the generation (it is billed to the sponsor)")
    b = dict(p.brief or {})
    if not b.get("video") or not b.get("assets"):
        raise HTTPException(422, "the brief needs the creator's video and at least one product photo")
    if (b.get("generation") or {}).get("status") == "running":
        raise HTTPException(409, "a generation is already running")
    request = " ".join(x for x in (b.get("product"), f"Placement: {b['placement']}." if b.get("placement") else "",
                                   b.get("requirements")) if x)
    r = _gateway("POST", "/api/jobs", json={
        "video_path": str(_disk(b["video"]["url"]).resolve()),
        "brand_image_path": str(_disk(b["assets"][0]["url"]).resolve()),
        "brand_name": me.handle_or_company or me.display_name,
        "brand_request": request or f"{me.handle_or_company or me.display_name} product placed naturally in the scene",
    })
    if r.status_code >= 300:
        raise HTTPException(502, f"the placement pipeline refused the job: {r.text[:200]}")
    b["generation"] = {"job_id": r.json()["job_id"], "status": "running", "percent": 0,
                       "message": "Pornește...", "started_at": _now().isoformat()}
    p.brief = b
    s.add(p); s.commit()
    _post(s, p, me, "A pornit generarea plasării în Studio.", kind="generation")
    return _out(s, p, me)


@router.get("/conversations/{cid}/generation", response_model=ConversationOut,
            summary="Progress of the placement; when it finishes, the video is saved into the conversation")
def generation_status(cid: int, me: User = Depends(current_user_required), s: Session = Depends(get_session)):
    p = _conv(s, cid, me)
    gen = (p.brief or {}).get("generation") or {}
    if gen.get("status") != "running":
        return _out(s, p, me)
    r = _gateway("GET", f"/api/jobs/{gen['job_id']}")
    job = r.json() if r.status_code == 200 else {"status": "failed",
                                                 "error": "the pipeline restarted and lost this job; start it again"}
    with _finish_lock:
        s.refresh(p)
        b = dict(p.brief or {})
        if (b.get("generation") or {}).get("job_id") != gen["job_id"] or b["generation"].get("status") != "running":
            return _out(s, p, me)  # another request already finished it
        g = {**b["generation"], "percent": int(job.get("percent") or 0), "message": str(job.get("message") or "")[:300]}
        if job.get("status") == "completed":
            folder = FILES / str(cid) / "result"
            folder.mkdir(parents=True, exist_ok=True)
            name = uuid.uuid4().hex
            got = _gateway("GET", f"/api/jobs/{gen['job_id']}/video/customized")
            if got.status_code == 200:
                (folder / (name + ".mp4")).write_bytes(got.content)
            if not (folder / (name + ".mp4")).exists():
                g.update(status="failed", error="the finished video could not be downloaded from the pipeline")
            else:
                qa = job.get("final_qa") or {}
                b["result"] = {"url": f"/chat/files/{cid}/result/{name}.mp4", "created_at": _now().isoformat(), "engines": job.get("engines_used") or {},
                               "qa_passed": bool(qa.get("qa_passed")), "qa_notes": str(qa.get("temporal_seam_notes") or "")}
                g.update(status="done", percent=100)
        elif job.get("status") in ("failed", "error"):
            g.update(status="failed", error=str(job.get("error") or job.get("message") or "failed")[:400])
        b["generation"] = g
        p.brief = b
        s.add(p); s.commit()
        if g["status"] in ("done", "failed"):  # from no one, so both sides get notified
            done = g["status"] == "done"
            s.add(Message(project_id=p.id, sender_role=SenderRole.BRAND, sender_user_id=None, kind="result",
                          content="Plasarea generată e gata." if done else f"Generarea a eșuat: {g['error'][:200]}",
                          attachment_url=b["result"]["url"] if done else None))
            s.commit()
    return _out(s, p, me)
