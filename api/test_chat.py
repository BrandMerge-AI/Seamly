"""Chat, Studio brief and account security on a throwaway database.  Run: .venv\\Scripts\\python.exe -m api.test_chat"""
import os
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="seamly-chat-test-"))
os.environ["SEAMLY_DB"] = str(TMP / "test.db")  # before app.db creates its engine

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api import agent_routes, chat_routes  # noqa: E402
from api.auth import router as auth_router  # noqa: E402
from api.db import init_db  # noqa: E402
from api.platform_routes import router as platform_router  # noqa: E402

chat_routes.FILES = TMP / "chat_files"
app = FastAPI()
app.include_router(auth_router)
app.include_router(platform_router)
app.include_router(chat_routes.router)
app.include_router(agent_routes.router)
init_db()
c = TestClient(app)


def account(role: str, name: str) -> dict:
    r = c.post("/auth/register", json={"email": f"{name}@test.ro", "password": "parola123", "role": role,
                                       "display_name": name})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}", "id": r.json()["user"]["id"]}


def h(acc: dict) -> dict:
    return {"Authorization": acc["Authorization"]}


def keys(acc: dict, n: str = "1") -> None:
    r = c.put("/auth/keys", json={"public_key": "P" * 60 + n, "encrypted_private_key": "W" * 60}, headers=h(acc))
    assert r.status_code == 200, r.text


E2E = "e2e1:aXZpdml2aXZpdml2:Y2lwaGVydGV4dA=="


def test_chat_and_brief():
    brand, creator, other = account("brand", "brand"), account("partner", "creator"), account("partner", "intrus")
    assert c.get("/chat/conversations").status_code == 401
    keys(brand)
    # two "open chat" requests at the same moment (React dev mode does this) must give one conversation
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(4) as pool:
        ids = set(pool.map(lambda _: c.post("/chat/conversations", json={"user_id": creator["id"]},
                                            headers=h(brand)).json()["id"], range(4)))
    assert len(ids) == 1 and len(c.get("/chat/conversations", headers=h(brand)).json()) == 1, ids

    conv = c.post("/chat/conversations", json={"user_id": creator["id"]}, headers=h(brand)).json()
    again = c.post("/chat/conversations", json={"user_id": brand["id"]}, headers=h(creator)).json()
    assert conv["id"] == again["id"] and conv["my_role"] == "brand" and again["my_role"] == "partner"
    assert c.post("/chat/conversations", json={"user_id": other["id"]}, headers=h(creator)).status_code == 422
    cid = conv["id"]
    assert c.get(f"/chat/conversations/{cid}/messages", headers=h(other)).status_code == 404  # not a participant

    assert conv["other"]["email"] == "" and conv["other"]["public_key"] == ""  # no one else's email, ever
    say = lambda acc, text: c.post(f"/chat/conversations/{cid}/messages", json={"content": text}, headers=h(acc))  # noqa: E731
    assert say(brand, E2E).status_code == 409  # creator has no key yet: nothing could decrypt it
    keys(creator)
    assert say(brand, "Salut in clar").status_code == 422  # plaintext is refused
    assert say(brand, E2E).status_code == 201
    [mine] = c.get("/chat/conversations", headers=h(creator)).json()
    assert mine["unread"] == 1 and mine["last_message"]["content"] == E2E and mine["other"]["public_key"]
    msgs = c.get(f"/chat/conversations/{cid}/messages", headers=h(creator)).json()
    assert [m["content"] for m in msgs] == [E2E]
    assert c.get("/chat/conversations", headers=h(creator)).json()[0]["unread"] == 0  # read now
    assert c.get(f"/chat/conversations/{cid}/messages?after={msgs[0]['id']}", headers=h(creator)).json() == []

    # brief: sponsor writes requirements and adds photos, creator uploads the video
    assert c.put(f"/chat/conversations/{cid}/brief", json={"requirements": "x"}, headers=h(creator)).status_code == 403
    b = c.put(f"/chat/conversations/{cid}/brief", json={"requirements": "Sticla în mână", "product": "Cola"},
              headers=h(brand)).json()["brief"]
    assert b == {"requirements": "Sticla în mână", "product": "Cola"}
    png = ("sticla.png", b"\x89PNG fake", "image/png")
    assert c.post(f"/chat/conversations/{cid}/assets", files=[("files", png)], headers=h(creator)).status_code == 403
    assert c.post(f"/chat/conversations/{cid}/assets", files=[("files", ("a.exe", b"MZ", "application/x-msdownload"))],
                  headers=h(brand)).status_code == 415
    b = c.post(f"/chat/conversations/{cid}/assets", files=[("files", png)], headers=h(brand)).json()["brief"]
    [asset] = b["assets"]
    assert asset["name"] == "sticla.png" and asset["url"].startswith("/chat/files/")
    assert c.get(asset["url"]).content == b"\x89PNG fake"  # signed link works without a login header
    assert c.get(asset["url"].split("?")[0]).status_code == 422  # unsigned: refused
    assert c.get(asset["url"][:-4] + "0000").status_code == 403  # tampered signature
    assert c.get(f"/chat/files/{cid}/brief/..%2F..%2Ftest.db?exp=9999999999&sig=x").status_code in (403, 404)
    assert c.post(f"/chat/conversations/{cid}/video", files={"file": ("v.mp4", b"\0\0\0 ftypmp4", "video/mp4")},
                  headers=h(brand)).status_code == 403
    assert c.post(f"/chat/conversations/{cid}/video", files={"file": png}, headers=h(creator)).status_code == 415
    b = c.post(f"/chat/conversations/{cid}/video", files={"file": ("clip.mp4", b"\0\0\0 ftypmp4", "video/mp4")},
               headers=h(creator)).json()["brief"]
    assert b["video"]["name"] == "clip.mp4" and b["requirements"] == "Sticla în mână" and len(b["assets"]) == 1
    kinds = [m["kind"] for m in c.get(f"/chat/conversations/{cid}/messages", headers=h(brand)).json()]
    assert kinds == ["text", "brief", "asset", "video"]
    b = c.delete(f"/chat/conversations/{cid}/assets", params={"url": asset["url"]}, headers=h(brand)).json()["brief"]
    assert b["assets"] == []



def test_accounts():
    me = account("partner", "legacy")
    other = account("brand", "altbrand")
    # anonymous / foreign profile edits are refused
    assert c.put(f"/partners/{me['id']}/profile", json={"niche": "x"}).status_code == 401
    assert c.put(f"/partners/{me['id']}/profile", json={"niche": "x"}, headers=h(other)).status_code == 403
    assert c.put(f"/partners/{me['id']}/profile", json={"niche": "Tech"}, headers=h(me)).status_code == 200
    assert all(u["email"] == "" for u in c.get("/users").json())  # directory never shows emails
    assert c.get("/auth/me", headers=h(me)).json()["user"]["email"] == "legacy@test.ro"  # your own: yes
    # keys: set once, not replaceable
    keys(me, "A")
    assert c.put("/auth/keys", json={"public_key": "P" * 60 + "B", "encrypted_private_key": "W" * 60},
                 headers=h(me)).status_code == 409
    # an account made with a raw password moves to the browser-derived login key on its first login
    login = lambda pw, up=None: c.post("/auth/login", json={"email": "legacy@test.ro", "password": pw,  # noqa: E731
                                                            **({"upgrade_to": up} if up else {})})
    derived = "d" * 44
    assert login("parola123", derived).status_code == 200
    assert login(derived).status_code == 200 and login("parola123").status_code == 401
    # throttling: 5 failures lock the email, even for the right key
    for _ in range(4):
        assert login("gresit").status_code == 401
    assert login(derived).status_code == 429


def test_generation():
    """Generate button -> gateway job -> finished video saved into the conversation (gateway faked: no API cost)."""
    brand, creator = account("brand", "genbrand"), account("partner", "gencreator")
    keys(brand, "G"); keys(creator, "H")
    cid = c.post("/chat/conversations", json={"user_id": creator["id"]}, headers=h(brand)).json()["id"]
    gen = lambda acc: c.post(f"/chat/conversations/{cid}/generate", headers=h(acc))  # noqa: E731
    assert gen(creator).status_code == 403  # billed to the sponsor
    assert gen(brand).status_code == 422  # no video / photo yet
    c.post(f"/chat/conversations/{cid}/assets", files=[("files", ("p.png", b"\x89PNG x", "image/png"))], headers=h(brand))
    c.post(f"/chat/conversations/{cid}/video", files={"file": ("v.mp4", b"\0\0\0 ftypmp4", "video/mp4")}, headers=h(creator))

    class R:  # minimal httpx.Response stand-in
        def __init__(self, code, body=None, content=b""):
            self.status_code, self._body, self.content, self.text = code, body, content, str(body)

        def json(self):
            return self._body

    sent, state = {}, {"status": "running", "percent": 40, "message": "Nano Banana 3...", "final_qa": None}

    def fake(method, path, **kw):
        if method == "POST":
            sent.update(kw["json"])
            return R(200, {"job_id": "abc123"})
        if path.endswith("video/customized"):
            return R(200, content=b"MP4DATA")
        return R(200, state)
    chat_routes._gateway = fake

    b = gen(brand).json()["brief"]
    assert b["generation"]["status"] == "running" and Path(sent["video_path"]).is_file() and Path(sent["brand_image_path"]).is_file()
    assert gen(brand).status_code == 409  # no double billing
    poll = lambda acc: c.get(f"/chat/conversations/{cid}/generation", headers=h(acc)).json()["brief"]  # noqa: E731
    assert poll(creator)["generation"]["percent"] == 40
    state.update(status="completed", percent=100, final_qa={"qa_passed": False, "temporal_seam_notes": "lighting"})
    done = poll(creator)
    assert done["generation"]["status"] == "done" and done["result"]["qa_notes"] == "lighting"
    assert c.get(done["result"]["url"]).content == b"MP4DATA"  # signed link to the saved video
    poll(brand)  # polling again must not post the result twice
    kinds = [m["kind"] for m in c.get(f"/chat/conversations/{cid}/messages", headers=h(brand)).json()]
    assert kinds.count("result") == 1 and kinds.count("generation") == 1, kinds
    [res] = [m for m in c.get(f"/chat/conversations/{cid}/messages", headers=h(brand)).json() if m["kind"] == "result"]
    assert res["sender_user_id"] is None and res["attachment_url"].startswith("/chat/files/")  # system: both notified
    # a restarted gateway forgets jobs: the chat says so instead of spinning forever
    gen(brand)
    chat_routes._gateway = lambda m, p, **kw: R(404, {"error": "not found"}) if m == "GET" else fake(m, p, **kw)
    assert poll(brand)["generation"]["status"] == "failed"


def test_agent_offline():
    """The agent route needs a login and says 503 (web app falls back to the scripted guide) when the model is down."""
    agent_routes.LLM_URL = "http://127.0.0.1:9"  # nothing listens there (module-level name the routes read)
    body = {"messages": [{"role": "user", "content": "salut"}]}
    assert c.post("/agent/chat", json=body).status_code == 401
    assert c.post("/agent/chat", json=body, headers=h(account("brand", "agentuser"))).status_code == 503
    assert c.get("/agent/status").json()["online"] is False


if __name__ == "__main__":
    test_chat_and_brief()
    test_accounts()
    test_generation()
    test_agent_offline()
    print("ok")
