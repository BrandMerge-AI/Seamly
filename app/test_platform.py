"""End-to-end HTTP test for Seamly's platform layer:
Auth/JWT -> Users -> Influencer Social Stats (IG/FB/TikTok/YouTube) -> Partner Search ->
Brand Campaigns -> Proposals -> Auto-spawned Video Project -> Dashboard Analytics.

Run from repo root:  python app/test_platform.py
"""
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
API = "http://127.0.0.1:8002"  # the platform API's dev port; 8000 is the placement gateway


def ensure_api():
    try:
        r = httpx.get(f"{API}/openapi.json", timeout=1)
        if "/auth/login" in r.text:
            return None
    except httpx.TransportError:
        pass
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", "8002"], cwd=ROOT)
    for _ in range(100):
        try:
            httpx.get(f"{API}/openapi.json", timeout=1)
            return proc
        except httpx.TransportError:
            time.sleep(0.2)
    proc.kill()
    raise RuntimeError("API did not start")


def main():
    proc = ensure_api()
    tag = uuid.uuid4().hex[:6]
    try:
        with httpx.Client(base_url=API, timeout=30) as c:
            # 1. Demo accounts & login (JSON + Swagger OAuth2 form)
            demos = c.get("/auth/demo-accounts").raise_for_status().json()
            assert len(demos) >= 8, f"expected >=8 seeded demo accounts, got {len(demos)}"
            pepsi_demo = next(d for d in demos if d["email"] == "brand@pepsi.demo")
            login_res = c.post("/auth/login", json={"email": pepsi_demo["email"], "password": "seamly123"}).raise_for_status().json()
            assert login_res["access_token"].count(".") == 2 and login_res["user"]["role"] == "brand"

            # (pepsi, not a creator: a demo account used in the web chat logs in with its E2E-derived key afterwards)
            oauth_res = c.post("/auth/token", data={"username": pepsi_demo["email"], "password": "seamly123"}).raise_for_status().json()
            assert oauth_res["user"]["role"] == "brand"
            assert c.post("/auth/login", json={"email": pepsi_demo["email"], "password": "wrong"}).status_code == 401
            assert c.get("/auth/me", headers={"Authorization": "Bearer bad.jwt.token"}).status_code == 401

            # 2. Register fresh Partner + Brand
            p_reg = c.post("/auth/register", json={
                "email": f"partner_{tag}@test.local",
                "password": "password123",
                "role": "partner",
                "display_name": f"Creator {tag}",
                "niche": "Tech & Lifestyle",
                "location": "Bucharest, RO",
                "rate_per_video_usd": 850,
            }).raise_for_status().json()
            p_tok, p_id = p_reg["access_token"], p_reg["user"]["id"]
            p_hdr = {"Authorization": f"Bearer {p_tok}"}

            # Duplicate email rejected with 409
            assert c.post("/auth/register", json={
                "email": f"partner_{tag}@test.local", "password": "password123",
                "role": "partner", "display_name": "Dup",
            }).status_code == 409

            b_reg = c.post("/auth/register", json={
                "email": f"brand_{tag}@test.local",
                "password": "password123",
                "role": "brand",
                "display_name": f"Brand {tag}",
                "handle_or_company": f"BrandCo {tag}",
                "industry": "Consumer Tech",
                "headquarters": "Cluj-Napoca, RO",
                "default_brand_guidelines": "Default standing brand rule.",
            }).raise_for_status().json()
            b_tok, b_id = b_reg["access_token"], b_reg["user"]["id"]
            b_hdr = {"Authorization": f"Bearer {b_tok}"}

            # Verify company/brand profile symmetry (/auth/me, /brands, /brands/{id}, PUT /brands/{id}/profile)
            b_me = c.get("/auth/me", headers=b_hdr).raise_for_status().json()
            assert b_me["brand_profile"]["industry"] == "Consumer Tech"
            c.put(f"/brands/{b_id}/profile", headers=b_hdr,
                  json={"company_size": "51-200", "typical_budget_usd": 2500}).raise_for_status()
            b_list = c.get("/brands", params={"industry": "Consumer Tech"}).raise_for_status().json()
            assert any(x["user"]["id"] == b_id and x["profile"]["typical_budget_usd"] == 2500 for x in b_list)
            assert c.get(f"/brands/{b_id}").raise_for_status().json()["profile"]["company_size"] == "51-200"

            # 3. Connect all 4 social platforms (Instagram URL, Facebook, TikTok, YouTube) & test aggregation
            prev = c.get("/socials/preview", params={"platform": "instagram", "handle": "@creator_preview"}).raise_for_status().json()
            assert prev["followers"] > 0 and prev["handle"] == "@creator_preview"

            for plat, h in [
                ("instagram", f"https://www.instagram.com/creator_{tag}/"),
                ("facebook", f"creatorfb_{tag}"),
                ("tiktok", f"@creatortt_{tag}"),
                ("youtube", f"@creatoryt_{tag}"),
            ]:
                card = c.post(f"/partners/{p_id}/socials", headers=p_hdr,
                              json={"platform": plat, "handle": h}).raise_for_status().json()
            assert len(card["socials"]) == 4
            expected_total = sum(s["followers"] for s in card["socials"])
            assert card["profile"]["total_followers"] == expected_total and expected_total > 50_000

            # Ownership guard: Brand user cannot overwrite Partner's socials
            assert c.post(f"/partners/{p_id}/socials", headers=b_hdr,
                          json={"platform": "instagram", "handle": "hijack"}).status_code == 403

            # Refresh & unlink one account
            refreshed = c.post(f"/partners/{p_id}/socials/refresh", headers=p_hdr).raise_for_status().json()
            assert refreshed["profile"]["total_followers"] == expected_total
            fb_acc_id = next(s["id"] for s in refreshed["socials"] if s["platform"] == "facebook")
            after_del = c.delete(f"/partners/{p_id}/socials/{fb_acc_id}", headers=p_hdr).raise_for_status().json()
            assert len(after_del["socials"]) == 3
            assert after_del["profile"]["total_followers"] == sum(s["followers"] for s in after_del["socials"])

            # 4. Partner search & detail
            found = c.get("/partners", params={"q": tag, "platform": "instagram", "sort_by": "engagement"}).raise_for_status().json()
            assert any(item["user"]["id"] == p_id for item in found)
            det = c.get(f"/partners/{p_id}").raise_for_status().json()
            assert set(det["platform_followers"].keys()) == {"instagram", "tiktok", "youtube"}

            # 5. Campaign -> Partner Proposal -> Brand Accept -> Auto-spawned Video Project + Authenticated Chat
            camp = c.post("/campaigns", headers=b_hdr, json={
                "title": f"4K Launch {tag}",
                "description": "Showcase our flagship bottle on desk.",
                "brand_guidelines": "No competitor cans; bright key light.",
                "niche": "Tech & Lifestyle",
                "budget_usd": 1200,
                "min_followers": 10_000,
                "target_platforms": ["instagram", "youtube"],
                "product_name": "Spark Bottle",
                "placement_mode": "flat_signage",
                "product_real_height_cm": 22,
            }).raise_for_status().json()["campaign"]
            assert camp["placement_mode"] == "flat_signage" and camp["product_real_height_cm"] == 22

            prop = c.post("/proposals", headers=p_hdr, json={
                "campaign_id": camp["id"],
                "pitch": "Ready to shoot in 4K30 today!",
                "proposed_rate_usd": 1100,
            }).raise_for_status().json()["proposal"]
            assert prop["status"] == "pending" and prop["brand_id"] == b_id and prop["partner_id"] == p_id

            acc = c.post(f"/proposals/{prop['id']}/accept", headers=b_hdr).raise_for_status().json()
            proj = acc["project"]
            assert acc["proposal"]["status"] == "accepted"
            assert proj["brand_id"] == b_id and proj["partner_id"] == p_id
            assert proj["brand_guidelines"] == "No competitor cans; bright key light."

            # docs/PIPELINE.md §6: campaign + partner -> the heavy node's SponsorAsset / AudienceContext
            sys.path[:0] = [str(ROOT), str(ROOT / "video-engine")]
            from sqlmodel import Session
            from app.db import Project, engine
            from app.pipeline import sponsor_and_audience
            with Session(engine) as s:
                sp, au, _ = sponsor_and_audience(s, s.get(Project, proj["id"]))
            assert (sp.placement_mode, sp.prefer_pipeline, sp.real_height_cm) == ("flat_signage", "cotracker_2d_fast", 22)
            assert sp.brand_guidelines == proj["brand_guidelines"] and sp.default_prompt.startswith("Spark Bottle: ")
            assert sp.sponsor_id == f"campaign-{camp['id']}" and sp.campaign_title == camp["title"]
            assert 0 < au.female_ratio < 1 and 0.9 < au.female_ratio + au.male_ratio <= 1.0, au  # 2% "other"
            assert au.age_bracket == "25-34" and "Tech & Lifestyle" in au.interests, au

            # Authenticated message without needing explicit sender_role
            msg = c.post(f"/projects/{proj['id']}/messages", headers=p_hdr,
                         json={"content": "Uploading my 4K cut shortly!"}).raise_for_status().json()
            assert msg["sender_role"] == "partner" and msg["sender_user_id"] == p_id

            mine = c.get("/projects", headers=p_hdr, params={"mine": True}).raise_for_status().json()
            assert any(pr["id"] == proj["id"] and pr["brand"]["id"] == b_id for pr in mine)

            # 6. Dashboard analytics overview
            ov = c.get("/analytics/overview").raise_for_status().json()
            assert ov["total_partners"] >= 6 and ov["total_brands"] >= 4 and ov["total_creator_reach"] > 1_000_000

            print(f"OK - {len(demos)} demo accounts, {ov['total_partners']} partners "
                  f"({ov['total_creator_reach']:,} total reach), campaign->{proj['id']} project bridge verified.")
    finally:
        import sqlite3
        con = sqlite3.connect(ROOT / "seamly.db")
        uids = [r[0] for r in con.execute("SELECT id FROM users WHERE email LIKE '%@test.local'").fetchall()]
        if uids:
            ph = ",".join("?" * len(uids))
            pids = [r[0] for r in con.execute(
                f"SELECT id FROM projects WHERE brand_id IN ({ph}) OR partner_id IN ({ph})", uids * 2
            ).fetchall()]
            if pids:
                pph = ",".join("?" * len(pids))
                con.execute(f"DELETE FROM messages WHERE project_id IN ({pph})", pids)
                con.execute(f"DELETE FROM projects WHERE id IN ({pph})", pids)
            con.execute(f"DELETE FROM proposals WHERE brand_id IN ({ph}) OR partner_id IN ({ph})", uids * 2)
            con.execute(f"DELETE FROM campaigns WHERE brand_id IN ({ph})", uids)
            con.execute(f"DELETE FROM social_accounts WHERE user_id IN ({ph})", uids)
            con.execute(f"DELETE FROM partner_profiles WHERE user_id IN ({ph})", uids)
            con.execute(f"DELETE FROM brand_profiles WHERE user_id IN ({ph})", uids)
            con.execute(f"DELETE FROM users WHERE id IN ({ph})", uids)
            con.commit()
        con.close()
        if proc:
            proc.kill()


if __name__ == "__main__":
    main()
