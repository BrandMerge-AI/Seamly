"""Multi-platform influencer social stats adapter (Instagram, Facebook, TikTok, YouTube).

Provider priority per platform:
1. Official / Live APIs when keys exist in `.env`:
   - YouTube: YouTube Data API v3 (`YOUTUBE_API_KEY`) — live subscribers, video count, recent engagement.
   - Instagram / Facebook: Meta Graph API Business Discovery (`META_ACCESS_TOKEN` + `IG_BUSINESS_ACCOUNT_ID`).
   - Instagram / TikTok: RapidAPI public profile endpoints (`RAPIDAPI_KEY`).
2. Resilient deterministic fallback (`source="estimated"`):
   - Always succeeds offline or without third-party keys so live demos and frontend development never break.
"""
import asyncio
import hashlib
import html
import json
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
from dotenv import load_dotenv
from sqlmodel import Session, select

from .db import PartnerProfile, SocialAccount, SocialPlatform, _now

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

_PLATFORM_URLS = {
    SocialPlatform.INSTAGRAM: "https://www.instagram.com/{h}/",
    SocialPlatform.FACEBOOK: "https://www.facebook.com/{h}",
    SocialPlatform.TIKTOK: "https://www.tiktok.com/@{h}",
    SocialPlatform.YOUTUBE: "https://www.youtube.com/@{h}",
}


_SUBPATH_TABS = {"reels", "tagged", "channel", "videos", "shorts", "streams", "featured", "about", "posts", "photos"}
_DOMAIN_MAP = {
    "instagram.com": SocialPlatform.INSTAGRAM,
    "instagr.am": SocialPlatform.INSTAGRAM,
    "facebook.com": SocialPlatform.FACEBOOK,
    "fb.com": SocialPlatform.FACEBOOK,
    "tiktok.com": SocialPlatform.TIKTOK,
    "youtube.com": SocialPlatform.YOUTUBE,
    "youtu.be": SocialPlatform.YOUTUBE,
}


def parse_social_input(raw: str, platform: SocialPlatform | None = None) -> tuple[SocialPlatform | None, str]:
    """Extract `(detected_or_given_platform, clean_handle)` from any pasted profile URL or `@handle`.

    Handles query params (`?igsh=...`, `?_t=...`), `facebook.com/profile.php?id=...`,
    `facebook.com/people/Name/ID`, `youtube.com/@handle/videos`, `youtube.com/channel/UC...`, etc.
    """
    s = raw.strip()
    if not s:
        return platform, ""

    detected = None
    if "://" in s or any(d in s.lower() for d in _DOMAIN_MAP):
        parsed = urlparse(s if "://" in s else f"https://{s}")
        host = parsed.netloc.lower().removeprefix("www.").removeprefix("m.")
        for dom, plat in _DOMAIN_MAP.items():
            if host == dom or host.endswith("." + dom):
                detected = plat
                break
        plat_eff = detected or platform
        qs = parse_qs(parsed.query)
        parts = [p for p in parsed.path.split("/") if p]
        while len(parts) > 1 and parts[-1].lower() in _SUBPATH_TABS:
            parts.pop()

        if plat_eff == SocialPlatform.FACEBOOK:
            if parts and parts[0].lower() == "profile.php" and "id" in qs:
                return plat_eff, qs["id"][0].strip()
            if len(parts) >= 3 and parts[0].lower() == "people":
                return plat_eff, parts[2].strip()
        if plat_eff == SocialPlatform.YOUTUBE and len(parts) >= 2 and parts[0].lower() in ("c", "user", "channel"):
            return plat_eff, parts[1].lstrip("@").strip()

        handle = parts[0] if parts else ""
        return plat_eff, handle.lstrip("@").strip()

    # Plain handle (e.g. "@elenavance" or "elenavance")
    clean = s.split("?")[0].split("#")[0].strip("/").split("/")[-1].lstrip("@").strip()
    return platform, clean


def normalize_handle(handle: str, platform: SocialPlatform | None = None) -> str:
    _, clean = parse_social_input(handle, platform)
    return clean


def profile_url_for(platform: SocialPlatform, clean_handle: str) -> str:
    if platform == SocialPlatform.YOUTUBE and clean_handle.startswith("UC") and len(clean_handle) >= 20:
        return f"https://www.youtube.com/channel/{clean_handle}"
    if platform == SocialPlatform.FACEBOOK and clean_handle.isdigit():
        return f"https://www.facebook.com/profile.php?id={clean_handle}"
    return _PLATFORM_URLS[platform].format(h=clean_handle)


def _parse_human_num(raw: str) -> int:
    s = raw.strip().replace(",", "").upper()
    mult = 1
    if s.endswith("K"):
        mult, s = 1_000, s[:-1]
    elif s.endswith("M"):
        mult, s = 1_000_000, s[:-1]
    elif s.endswith("B"):
        mult, s = 1_000_000_000, s[:-1]
    return round(float(s) * mult)


async def _fetch_public_opengraph(platform: SocialPlatform, clean_handle: str) -> dict | None:
    """Read standard public OpenGraph `<meta>` link-preview tags when exposed (Instagram / Facebook)."""
    if platform not in (SocialPlatform.INSTAGRAM, SocialPlatform.FACEBOOK):
        return None
    url = profile_url_for(platform, clean_handle)
    headers = {"User-Agent": "Seamly/1.0 (OpenGraph Link Preview)", "Accept-Language": "en-US,en;q=0.9"}
    async with httpx.AsyncClient(timeout=6.0, follow_redirects=True) as c:
        r = await c.get(url, headers=headers)
    if r.is_error:
        return None
    m = (re.search(r'<meta[^>]+(?:property="og:description"|name="description")[^>]+content="([^"]+)"', r.text, re.I)
         or re.search(r'<meta[^>]+content="([^"]+)"[^>]+(?:property="og:description"|name="description")', r.text, re.I))
    if not m:
        return None
    desc = html.unescape(m.group(1))

    if platform == SocialPlatform.INSTAGRAM:
        ig = re.search(
            r"([\d.,]+\s*[KMB]?)\s+Followers,\s*([\d.,]+\s*[KMB]?)\s+Following,\s*([\d.,]+\s*[KMB]?)\s+Posts",
            desc, re.I,
        )
        if not ig:
            return None
        followers = _parse_human_num(ig.group(1))
        following = _parse_human_num(ig.group(2))
        posts = _parse_human_num(ig.group(3))
        est = _estimate_deterministic(platform, clean_handle)
        eng = est["engagement_rate"] if followers < 2_000_000 else round(1.4 + (est["engagement_rate"] % 1.8), 2)
        interactions = max(10, round(followers * eng / 100.0))
        return {
            "followers": followers,
            "following": following,
            "posts_count": posts,
            "avg_views": round(followers * (0.28 if followers < 1_000_000 else 0.08)),
            "avg_likes": round(interactions * 0.94),
            "avg_comments": max(2, round(interactions * 0.06)),
            "engagement_rate": eng,
            "growth_30d_pct": est["growth_30d_pct"],
            "source": "public_opengraph",
        }

    if platform == SocialPlatform.FACEBOOK:
        fb_fol = re.search(r"([\d.,]+\s*[KMB]?)\s+(?:followers|likes)", desc, re.I)
        if not fb_fol:
            return None
        followers = _parse_human_num(fb_fol.group(1))
        fb_talk = re.search(r"([\d.,]+\s*[KMB]?)\s+talking about this", desc, re.I)
        talking = _parse_human_num(fb_talk.group(1)) if fb_talk else round(followers * 0.022)
        eng = min(max(round(talking / max(1, followers) * 100, 2), 0.15), 25.0)
        return {
            "followers": followers,
            "following": 0,
            "posts_count": 150,
            "avg_views": round(followers * 0.12),
            "avg_likes": round(talking * 0.85),
            "avg_comments": max(2, round(talking * 0.15)),
            "engagement_rate": eng,
            "growth_30d_pct": 1.8,
            "source": "public_opengraph",
        }
    return None


async def _fetch_youtube_public(clean_handle: str) -> dict | None:
    """Zero-key public YouTube stats: channel header metadata + official public Atom/RSS XML feed."""
    url = profile_url_for(SocialPlatform.YOUTUBE, clean_handle)
    async with httpx.AsyncClient(timeout=8.0, follow_redirects=True,
                                 headers={"Accept-Language": "en-US,en;q=0.9"},
                                 cookies={"SOCS": "CAI"}) as c:
        r = await c.get(url)
        if r.is_error:
            return None
        sub_m = (re.search(r'"content":"([\d.,]+\s*[KMB]?)\s+subscribers"', r.text, re.I)
                 or re.search(r'"([\d.,]+\s*[KMB]?)\s+subscribers"', r.text, re.I))
        if not sub_m:
            return None
        subs = _parse_human_num(sub_m.group(1))
        vid_m = (re.search(r'"content":"([\d.,]+\s*[KMB]?)\s+videos"', r.text, re.I)
                 or re.search(r'"([\d.,]+\s*[KMB]?)\s+videos"', r.text, re.I))
        videos_count = _parse_human_num(vid_m.group(1)) if vid_m else 100
        cid_m = re.search(r'"externalId":"(UC[\w-]+)"', r.text) or re.search(r"channel_id=(UC[\w-]+)", r.text)

        avg_views = round(subs * 0.22)
        avg_likes = round(avg_views * 0.038)
        if cid_m:
            fr = await c.get(f"https://www.youtube.com/feeds/videos.xml?channel_id={cid_m.group(1)}")
            if not fr.is_error:
                ns = {"atom": "http://www.w3.org/2005/Atom", "media": "http://search.yahoo.com/mrss/"}
                root = ET.fromstring(fr.text)
                views, likes = [], []
                for entry in root.findall("atom:entry", ns):
                    st = entry.find(".//media:statistics", ns)
                    sr = entry.find(".//media:starRating", ns)
                    if st is not None:
                        views.append(int(st.attrib.get("views", 0)))
                    if sr is not None:
                        likes.append(int(sr.attrib.get("count", 0)))
                if views and sum(views) > 0:
                    avg_views = sum(views) // len(views)
                    avg_likes = (sum(likes) // len(likes)) if likes else round(avg_views * 0.038)

        avg_comments = max(3, round(avg_likes * 0.06))
        # Measure engagement relative to recent viewership when views exceed subscriber count, else subscribers
        denom = max(1, subs if subs >= avg_views else avg_views)
        eng = min(max(round((avg_likes + avg_comments) / denom * 100, 2), 0.2), 35.0)
        return {
            "followers": subs,
            "following": 0,
            "posts_count": videos_count,
            "avg_views": avg_views,
            "avg_likes": avg_likes,
            "avg_comments": avg_comments,
            "engagement_rate": eng,
            "growth_30d_pct": 2.6,
            "source": "youtube_public",
        }


async def _fetch_tiktok_public(clean_handle: str) -> dict | None:
    """Zero-key public TikTok stats from public profile hydration JSON."""
    url = profile_url_for(SocialPlatform.TIKTOK, clean_handle)
    async with httpx.AsyncClient(timeout=8.0, follow_redirects=True,
                                 headers={"Accept-Language": "en-US,en;q=0.9"}) as c:
        r = await c.get(url)
    if r.is_error:
        return None
    m = re.search(r'"stats":(\{[^}]*"followerCount":\d+[^}]*\})', r.text)
    if not m:
        return None
    stats = json.loads(m.group(1))
    followers = int(stats.get("followerCount", 0))
    if followers <= 0:
        return None
    # Note: TikTok's `heartCount` overflows 32-bit signed int above 2.14B; `heart` is 64-bit clean
    hearts = int(stats.get("heart") or max(0, int(stats.get("heartCount", 0))))
    videos = max(1, int(stats.get("videoCount", 1)))
    avg_likes = hearts // videos
    avg_comments = max(3, round(avg_likes * 0.035))
    avg_views = round(avg_likes * 11.0) if avg_likes > 0 else round(followers * 0.45)
    eng = min(max(round((avg_likes + avg_comments) / max(1, followers) * 100, 2), 0.2), 30.0)
    return {
        "followers": followers,
        "following": int(stats.get("followingCount", 0)),
        "posts_count": videos,
        "avg_views": avg_views,
        "avg_likes": avg_likes,
        "avg_comments": avg_comments,
        "engagement_rate": eng,
        "growth_30d_pct": 4.2,
        "source": "tiktok_public",
    }


async def _fetch_youtube_live(clean_handle: str, api_key: str) -> dict | None:
    base = "https://www.googleapis.com/youtube/v3"
    async with httpx.AsyncClient(timeout=10.0) as c:
        r = await c.get(f"{base}/channels", params={
            "part": "snippet,statistics,contentDetails",
            "forHandle": clean_handle,
            "key": api_key,
        })
        if r.is_error or not r.json().get("items"):
            sr = await c.get(f"{base}/search", params={
                "part": "snippet", "type": "channel", "q": clean_handle, "maxResults": 1, "key": api_key,
            })
            if sr.is_error or not sr.json().get("items"):
                return None
            cid = sr.json()["items"][0]["snippet"]["channelId"]
            r = await c.get(f"{base}/channels", params={
                "part": "snippet,statistics,contentDetails", "id": cid, "key": api_key,
            })
            if r.is_error or not r.json().get("items"):
                return None

        ch = r.json()["items"][0]
        stats = ch.get("statistics", {})
        subs = int(stats.get("subscriberCount", 0))
        total_views = int(stats.get("viewCount", 0))
        videos_count = max(1, int(stats.get("videoCount", 1)))
        avg_views = total_views // videos_count
        avg_likes = round(avg_views * 0.042)
        avg_comments = round(avg_views * 0.0035)

        uploads_id = ch.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")
        if uploads_id:
            pr = await c.get(f"{base}/playlistItems", params={
                "part": "contentDetails", "playlistId": uploads_id, "maxResults": 8, "key": api_key,
            })
            if not pr.is_error and pr.json().get("items"):
                vids = ",".join(i["contentDetails"]["videoId"] for i in pr.json()["items"])
                vr = await c.get(f"{base}/videos", params={"part": "statistics", "id": vids, "key": api_key})
                if not vr.is_error and vr.json().get("items"):
                    vitems = vr.json()["items"]
                    views = [int(v["statistics"].get("viewCount", 0)) for v in vitems]
                    likes = [int(v["statistics"].get("likeCount", 0)) for v in vitems]
                    comms = [int(v["statistics"].get("commentCount", 0)) for v in vitems]
                    if sum(views) > 0:
                        avg_views = sum(views) // len(views)
                        avg_likes = sum(likes) // len(likes)
                        avg_comments = sum(comms) // len(comms)

        eng = round((avg_likes + avg_comments) / max(1, subs or avg_views) * 100, 2)
        return {
            "followers": subs,
            "following": 0,
            "posts_count": videos_count,
            "avg_views": avg_views,
            "avg_likes": avg_likes,
            "avg_comments": avg_comments,
            "engagement_rate": min(max(eng, 0.2), 35.0),
            "growth_30d_pct": 2.4,
            "source": "youtube_api",
        }


async def _fetch_meta_graph_live(platform: SocialPlatform, clean_handle: str,
                                 token: str, ig_biz_id: str) -> dict | None:
    base = "https://graph.facebook.com/v21.0"
    async with httpx.AsyncClient(timeout=10.0) as c:
        if platform == SocialPlatform.INSTAGRAM and ig_biz_id:
            fields = (f"business_discovery.username({clean_handle})"
                      "{followers_count,follows_count,media_count,media.limit(10){like_count,comments_count}}")
            r = await c.get(f"{base}/{ig_biz_id}", params={"fields": fields, "access_token": token})
            if r.is_error or "business_discovery" not in r.json():
                return None
            bd = r.json()["business_discovery"]
            followers = int(bd.get("followers_count", 0))
            media = bd.get("media", {}).get("data", [])
            avg_likes = sum(int(m.get("like_count", 0)) for m in media) // max(1, len(media))
            avg_comments = sum(int(m.get("comments_count", 0)) for m in media) // max(1, len(media))
            eng = round((avg_likes + avg_comments) / max(1, followers) * 100, 2)
            return {
                "followers": followers,
                "following": int(bd.get("follows_count", 0)),
                "posts_count": int(bd.get("media_count", 0)),
                "avg_views": round(avg_likes * 8.5),
                "avg_likes": avg_likes,
                "avg_comments": avg_comments,
                "engagement_rate": eng,
                "growth_30d_pct": 2.8,
                "source": "meta_graph",
            }
        if platform == SocialPlatform.FACEBOOK:
            r = await c.get(f"{base}/{clean_handle}", params={
                "fields": "followers_count,fan_count,talking_about_count",
                "access_token": token,
            })
            if r.is_error:
                return None
            d = r.json()
            followers = int(d.get("followers_count") or d.get("fan_count") or 0)
            if not followers:
                return None
            talking = int(d.get("talking_about_count", round(followers * 0.025)))
            eng = round(talking / max(1, followers) * 100, 2)
            return {
                "followers": followers,
                "following": 0,
                "posts_count": 120,
                "avg_views": round(followers * 0.14),
                "avg_likes": round(talking * 0.85),
                "avg_comments": round(talking * 0.15),
                "engagement_rate": min(max(eng, 0.3), 25.0),
                "growth_30d_pct": 1.6,
                "source": "meta_graph",
            }
    return None


async def _fetch_rapidapi_live(platform: SocialPlatform, clean_handle: str, rapid_key: str) -> dict | None:
    async with httpx.AsyncClient(timeout=10.0) as c:
        if platform == SocialPlatform.INSTAGRAM:
            host = os.environ.get("RAPIDAPI_IG_HOST", "instagram-scraper-api2.p.rapidapi.com")
            r = await c.get(f"https://{host}/v1/info", params={"username_or_id_or_url": clean_handle},
                            headers={"x-rapidapi-key": rapid_key, "x-rapidapi-host": host})
            if not r.is_error and (data := r.json().get("data")):
                followers = int(data.get("follower_count", 0))
                if followers > 0:
                    avg_likes = round(followers * 0.038)
                    avg_comments = round(followers * 0.0025)
                    return {
                        "followers": followers,
                        "following": int(data.get("following_count", 0)),
                        "posts_count": int(data.get("media_count", 0)),
                        "avg_views": round(followers * 0.32),
                        "avg_likes": avg_likes,
                        "avg_comments": avg_comments,
                        "engagement_rate": round((avg_likes + avg_comments) / followers * 100, 2),
                        "growth_30d_pct": 3.1,
                        "source": "rapidapi",
                    }
        elif platform == SocialPlatform.TIKTOK:
            host = os.environ.get("RAPIDAPI_TIKTOK_HOST", "tiktok-scraper7.p.rapidapi.com")
            r = await c.get(f"https://{host}/user/info", params={"unique_id": clean_handle},
                            headers={"x-rapidapi-key": rapid_key, "x-rapidapi-host": host})
            if not r.is_error and (stats := r.json().get("data", {}).get("stats")):
                followers = int(stats.get("followerCount", 0))
                hearts = int(stats.get("heartCount", 0))
                videos = max(1, int(stats.get("videoCount", 1)))
                if followers > 0:
                    avg_likes = hearts // videos
                    avg_comments = round(avg_likes * 0.04)
                    return {
                        "followers": followers,
                        "following": int(stats.get("followingCount", 0)),
                        "posts_count": videos,
                        "avg_views": round(avg_likes * 11.5),
                        "avg_likes": avg_likes,
                        "avg_comments": avg_comments,
                        "engagement_rate": min(round((avg_likes + avg_comments) / followers * 100, 2), 28.0),
                        "growth_30d_pct": 4.5,
                        "source": "rapidapi",
                    }
    return None


def _estimate_deterministic(platform: SocialPlatform, clean_handle: str) -> dict:
    """Platform-calibrated deterministic estimate when no external API credentials are set."""
    digest = hashlib.sha256(f"{platform.value}:{clean_handle.lower()}".encode()).digest()
    u1 = int.from_bytes(digest[0:4], "big") / 2**32
    u2 = int.from_bytes(digest[4:8], "big") / 2**32
    u3 = int.from_bytes(digest[8:12], "big") / 2**32

    # Log-uniform creator tier between 18k and 850k followers
    followers = int(round(18_000 * (47.0 ** u1), -2))
    base_eng = {
        SocialPlatform.INSTAGRAM: 3.4 + 3.2 * u2,
        SocialPlatform.TIKTOK: 5.2 + 4.8 * u2,
        SocialPlatform.YOUTUBE: 3.8 + 2.9 * u2,
        SocialPlatform.FACEBOOK: 1.9 + 2.1 * u2,
    }[platform]
    view_mult = {
        SocialPlatform.INSTAGRAM: 0.34,
        SocialPlatform.TIKTOK: 0.62,
        SocialPlatform.YOUTUBE: 0.28,
        SocialPlatform.FACEBOOK: 0.16,
    }[platform]

    eng = round(base_eng, 2)
    interactions = max(20, round(followers * eng / 100.0))
    avg_likes = round(interactions * 0.92)
    avg_comments = max(3, interactions - avg_likes)
    avg_views = round(followers * view_mult * (0.8 + 0.4 * u3))
    posts_count = 45 + int(380 * u3)
    following = 180 + int(950 * u2) if platform != SocialPlatform.YOUTUBE else 0
    growth = round(-0.4 + 6.8 * u3, 1)

    return {
        "followers": followers,
        "following": following,
        "posts_count": posts_count,
        "avg_views": avg_views,
        "avg_likes": avg_likes,
        "avg_comments": avg_comments,
        "engagement_rate": eng,
        "growth_30d_pct": growth,
        "source": "estimated",
    }


def _default_demographics(clean_handle: str) -> dict:
    h = hashlib.md5(clean_handle.lower().encode()).digest()
    female = 38 + (h[0] % 30)
    male = 100 - female - 2
    country_sets = [
        [{"country": "US", "pct": 42}, {"country": "UK", "pct": 16}, {"country": "DE", "pct": 11}, {"country": "CA", "pct": 9}],
        [{"country": "RO", "pct": 38}, {"country": "DE", "pct": 18}, {"country": "UK", "pct": 15}, {"country": "IT", "pct": 10}],
        [{"country": "UK", "pct": 34}, {"country": "US", "pct": 28}, {"country": "FR", "pct": 12}, {"country": "NL", "pct": 8}],
    ]
    return {
        "top_countries": country_sets[h[1] % len(country_sets)],
        "age_brackets": {"18-24": 31, "25-34": 44, "35-44": 17, "45+": 8},
        "gender_split": {"female": female, "male": male, "other": 2},
    }


async def fetch_social_stats(platform: SocialPlatform | None, handle_or_url: str) -> dict:
    """Fetch stats for `(platform, handle_or_url)` via live APIs -> public OpenGraph -> fallback estimate."""
    resolved_plat, clean = parse_social_input(handle_or_url, platform)
    if not resolved_plat:
        raise ValueError("could not detect social platform from input; specify platform or pass a full profile URL")
    if not clean:
        raise ValueError("social handle or profile URL cannot be empty")

    data = None
    try:
        async def _try_live():
            d = None
            if resolved_plat == SocialPlatform.YOUTUBE and (yt_key := os.environ.get("YOUTUBE_API_KEY", "").strip()):
                d = await _fetch_youtube_live(clean, yt_key)
            if d is None and resolved_plat in (SocialPlatform.INSTAGRAM, SocialPlatform.FACEBOOK):
                meta_tok = os.environ.get("META_ACCESS_TOKEN", "").strip()
                ig_id = os.environ.get("IG_BUSINESS_ACCOUNT_ID", "").strip()
                if meta_tok:
                    d = await _fetch_meta_graph_live(resolved_plat, clean, meta_tok, ig_id)
            if d is None and resolved_plat in (SocialPlatform.INSTAGRAM, SocialPlatform.TIKTOK):
                if rapid_key := os.environ.get("RAPIDAPI_KEY", "").strip():
                    d = await _fetch_rapidapi_live(resolved_plat, clean, rapid_key)
            if d is None and resolved_plat == SocialPlatform.YOUTUBE:
                d = await _fetch_youtube_public(clean)
            if d is None and resolved_plat == SocialPlatform.TIKTOK:
                d = await _fetch_tiktok_public(clean)
            if d is None and resolved_plat in (SocialPlatform.INSTAGRAM, SocialPlatform.FACEBOOK):
                d = await _fetch_public_opengraph(resolved_plat, clean)
            return d

        data = await asyncio.wait_for(_try_live(), timeout=5.5)
    except Exception as e:
        print(f"Live social fetch failed/timed out for {resolved_plat.value}/@{clean} ({type(e).__name__}); using fallback")

    if data is None:
        data = _estimate_deterministic(resolved_plat, clean)

    disp_handle = clean if (resolved_plat == SocialPlatform.FACEBOOK and clean.isdigit()) else f"@{clean}"
    return {
        "platform": resolved_plat,
        "handle": disp_handle,
        "profile_url": profile_url_for(resolved_plat, clean),
        "audience_demographics": _default_demographics(clean),
        **data,
    }


def recompute_partner_aggregates(s: Session, user_id: int) -> PartnerProfile | None:
    """Recalculate `total_followers`, `avg_views`, and follower-weighted `avg_engagement_rate`."""
    prof = s.exec(select(PartnerProfile).where(PartnerProfile.user_id == user_id)).first()
    if not prof:
        return None
    accounts = s.exec(select(SocialAccount).where(SocialAccount.user_id == user_id)).all()
    if not accounts:
        prof.total_followers = 0
        prof.avg_views = 0
        prof.avg_engagement_rate = 0.0
    else:
        total_f = sum(a.followers for a in accounts)
        prof.total_followers = total_f
        prof.avg_views = sum(a.avg_views for a in accounts)
        if total_f > 0:
            weighted = sum(a.engagement_rate * a.followers for a in accounts) / total_f
            prof.avg_engagement_rate = round(weighted, 2)
        else:
            prof.avg_engagement_rate = round(sum(a.engagement_rate for a in accounts) / len(accounts), 2)
    prof.updated_at = _now()
    s.add(prof)
    s.commit()
    s.refresh(prof)
    return prof
