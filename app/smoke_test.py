"""Smoke test over real HTTP: create project -> upload 4K -> analyze -> chat -> tier2 + tier1 edits
-> poll -> ready -> Range request -> approve. Uses the heavy node in preview mode (no Wan, no LM Studio needed:
the planner falls back to its heuristic plan).

Run from repo root:  python app/smoke_test.py
Starts the heavy node (:8001, preview) and the API (:8000) if they aren't already running.
Writes to the real seamly.db / storage/ (dev data).
"""
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "video-engine")]

import httpx  # noqa: E402
import numpy as np  # noqa: E402

from slicer import probe  # noqa: E402
from shared.schemas import BBox  # noqa: E402
from test_e2e import ensure_server, frame_at, make_test_media, psnr  # noqa: E402
from tier2_composite import plan_crop  # noqa: E402

API = "http://127.0.0.1:8000"


def ensure_api():
    try:
        httpx.get(f"{API}/openapi.json", timeout=1)
        print("using the API already running on :8000 (its own USE_REAL_WORKERS setting applies)")
        return None
    except httpx.TransportError:
        pass
    # explicit, so a USE_REAL_WORKERS=true in .env doesn't slow the default smoke run down
    env = {**os.environ, "USE_REAL_WORKERS": os.environ.get("USE_REAL_WORKERS", "false")}
    print(f"starting API with USE_REAL_WORKERS={env['USE_REAL_WORKERS']}")
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", "8000"], cwd=ROOT, env=env)
    for _ in range(100):
        try:
            httpx.get(f"{API}/openapi.json", timeout=1)
            return proc
        except httpx.TransportError:
            time.sleep(0.2)
    proc.kill()
    raise RuntimeError("API did not start")


def poll(c: httpx.Client, job_id: int, timeout=600) -> dict:
    seen, t0 = [], time.time()
    while time.time() - t0 < timeout:
        job = c.get(f"/jobs/{job_id}").raise_for_status().json()
        if not seen or seen[-1] != job["status"]:
            seen.append(job["status"])
        if job["status"] in ("ready", "failed"):
            print(f"  job {job_id}: {' -> '.join(seen)} ({time.time() - t0:.1f}s)")
            assert job["status"] == "ready", job["error"]
            return job
        time.sleep(0.5)
    raise TimeoutError(f"job {job_id} stuck in {seen[-1]}")


def main():
    tmp = ROOT / ".e2e_out"
    tmp.mkdir(exist_ok=True)
    src, png = make_test_media(tmp)
    procs = [p for p in (ensure_server(), ensure_api()) if p]
    try:
        with httpx.Client(base_url=API, timeout=60) as c:
            pid = c.post("/projects", json={"title": "Smoke test", "brand_guidelines": "No alcohol."}).raise_for_status().json()["id"]

            print("upload -> proxy -> analyze")
            with open(src, "rb") as f:
                job = c.post(f"/projects/{pid}/upload", files={"video": ("clip.mp4", f, "video/mp4")}).raise_for_status().json()
            poll(c, job["id"])
            v1 = c.get(f"/projects/{pid}").json()["versions"][0]
            assert v1["proxy_url"] and v1["analysis"]["segments"], v1
            plan = v1["analysis"]["plan"]  # raw EditPlanJSON from the heavy node, mapped per R1/R2
            print(f"  plan: {plan['routing_pipeline']} {plan['adspot_start_sec']}-{plan['adspot_end_sec']}s "
                  f"bbox_norm={plan['mask_bbox_norm']} safety={plan['compliance']['brand_safety_score']}")

            c.post(f"/projects/{pid}/messages", json={"sender_role": "brand", "content": "Can we put our can on the table at 0:02?",
                                                      "timestamp_ref": 2.0}).raise_for_status()

            print("validation")
            with open(png, "rb") as f:
                r = c.post(f"/projects/{pid}/edits", files={"product": f},
                           data={"start_sec": 1, "prompt": "x", "tier": "tier2_inpaint"})
            assert r.status_code == 422 and "both" in r.text, r.text
            r = c.post(f"/projects/{pid}/edits", files={"product": ("p.png", b"not an image")},
                       data={"start_sec": 1, "end_sec": 3, "prompt": "x", "tier": "tier2_inpaint"})
            assert r.status_code == 422, r.text
            with open(png, "rb") as f:
                r = c.post(f"/projects/{pid}/edits", files={"product": f},
                           data={"start_sec": 1, "end_sec": 3, "prompt": "x", "tier": "tier1_planar",
                                 "bbox_x": 0, "bbox_y": 0, "bbox_w": 1, "bbox_h": 1})
            assert r.status_code == 422 and "too small" in r.text, r.text

            print("tier2 edit (interval, tier and bbox all picked by the AI analysis)")
            with open(png, "rb") as f:
                job = c.post(f"/projects/{pid}/edits", files={"product": f},
                             data={"prompt": "soda can on the table"}).raise_for_status().json()
            seg = v1["analysis"]["segments"][0]
            assert (job["start_sec"], job["end_sec"], job["tier"]) == (seg["start_sec"], seg["end_sec"], "tier2_inpaint"), job
            j2 = poll(c, job["id"])
            v2_id = j2["output_version_id"]
            print(f"  driver_used={j2['driver_used']}  qa={j2['qa']['recommended_action']}")
            assert j2["driver_used"] and j2["qa"] and "qa_passed" in j2["qa"], j2

            print("tier1 edit (explicit bbox, 8s span)")
            with open(png, "rb") as f:
                job = c.post(f"/projects/{pid}/edits", files={"product": f},
                             data={"start_sec": 1, "end_sec": 9, "prompt": "logo on wall", "tier": "tier1_planar",
                                   "bbox_x": 100, "bbox_y": 400, "bbox_w": 200, "bbox_h": 150}).raise_for_status().json()
            v3_id = poll(c, job["id"])["output_version_id"]

            d = c.get(f"/projects/{pid}").json()
            vs = {v["id"]: v for v in d["versions"]}
            assert [v["version_num"] for v in d["versions"]] == [1, 2, 3] and v2_id in vs and v3_id in vs
            assert not d["active_jobs"], d["active_jobs"]

            r = c.get(vs[v3_id]["file_url"], headers={"Range": "bytes=0-99"})
            assert r.status_code == 206 and len(r.content) == 100, (r.status_code, len(r.content))

            a, b = probe(src), probe(str(ROOT / vs[v3_id]["file_url"].lstrip("/")))
            for k in ("width", "height", "fps", "nb_frames", "codec", "pix_fmt", "audio_codec"):
                assert a[k] == b[k], f"{k}: {a[k]} != {b[k]}"
            out = str(ROOT / vs[v3_id]["file_url"].lstrip("/"))
            fa, fb = frame_at(src, a, 240), frame_at(out, b, 240)  # t=8s
            # "rest" = 150 px clear of the tier1 box and of the tier2 crop the AI picked: feathers and tier1 tracking
            # on the moving test pattern spread ~100 px past the boxes
            m, keep = 150, np.ones(fa.shape[:2], bool)
            keep[1200 - m:1650 + m, 300 - m:900 + m] = False
            if seg["start_sec"] <= 8 < seg["end_sec"]:
                an = v1["analysis"]
                _, (cx, cy, cw, ch) = plan_crop(BBox(**seg["bbox"]), (an["proxy_width"], an["proxy_height"]),
                                                (a["width"], a["height"]))
                keep[max(cy - m, 0):cy + ch + m, max(cx - m, 0):cx + cw + m] = False
            logo, rest = psnr(fa[1200:1650, 300:900], fb[1200:1650, 300:900]), psnr(fa[keep], fb[keep])
            print(f"  t=8s PSNR  tier1 box: {logo:.1f}dB  rest: {rest:.1f}dB")
            assert logo < 20 and rest > 38, "tier1 logo missing or frame damaged"

            v = c.post(f"/versions/{v3_id}/approve", json={"sender_role": "brand"}).raise_for_status().json()
            assert v["is_approved"]
            d = c.get(f"/projects/{pid}").json()
            assert [x["is_approved"] for x in d["versions"]] == [False, False, True]

            r = c.post(f"/versions/{v2_id}/reject", json={"sender_role": "brand", "reason": "logo too small"})
            assert r.raise_for_status().json()["is_rejected"]
            row = next(p for p in c.get("/projects").raise_for_status().json() if p["id"] == pid)
            assert row["review_status"] == "approved" and row["latest_version"]["id"] == v3_id, row
            d = c.get(f"/projects/{pid}").json()
            print(f"chat log ({len(d['messages'])} messages):")
            for m in d["messages"]:
                print(f"  [{m['sender_role']}] {m['content']}")
            print(f"OK - project {pid}: {API}/projects/{pid}   final: {API}{vs[v3_id]['file_url']}")
    finally:
        for p in procs:
            p.kill()


if __name__ == "__main__":
    main()
