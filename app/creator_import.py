"""Find creators (and the brands they promote) starting from seed YouTube channels, then import them as
*unclaimed* partner profiles.

    python -m app.creator_import Selly 5GANG                  # 500 RO + 250 intl creators, 200 RO + 150 intl companies
    python -m app.creator_import Selly --ro-creators 20 --intl-creators 5 --ro-companies 5 --intl-companies 5 --dry-run

Discovery (4 workers, ~1 request/s each, items found from Romanian channels first) until every target is met:
  1. each channel's /about page: the channels it features + its Instagram / TikTok / Facebook links;
  2. each creator's advertisers: @mentions -> their YouTube channel, links -> the company's website;
  3. when that runs dry, YouTube search for hashtags shared by 2+ creators (+ #reclama / #ad for sponsored videos).
Companies get a field (industry) from their name / bio / website text; they count only when a creator promotes or
features them, so hashtag searches cannot fill the company lists with unrelated big channels.
Per creator, from the bio and the latest 15 videos (public RSS feed, full descriptions):
  - niche tags + top hashtags;
  - advertisers: @mentions in titles and @mentions / links on sponsor lines ("#ad", "cod de reducere", ...),
    "regular" = seen in 2+ videos;
  - main audience age group: ESTIMATED from the niche. Real demographics are private analytics (YouTube Studio,
    Instagram Insights) that only the creator, or an API they authorise, can read.
Follower stats per platform come from `social_stats.fetch_social_stats` (API keys in .env, else public pages).

Imported people did not sign up: they get an `@unclaimed.seamly` address and an unusable password hash (no login),
and only real fetched stats are stored, never the adapter's estimated fallback. Re-running updates them.
Output: data/creators/{ro,intl}_{creators,companies}.json; companies list the creators that promote them.
"""
import argparse
import asyncio
import html
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote, unquote

import httpx
from sqlmodel import Session, select

from .db import BrandProfile, PartnerProfile, SenderRole, SocialAccount, SocialPlatform, User, _now, engine, init_db
from .social_stats import fetch_social_stats, recompute_partner_aggregates

UNCLAIMED_DOMAIN = "unclaimed.seamly"
OUT = Path(__file__).resolve().parents[1] / "data" / "creators"

# Topic tags: a tag is added when any of its words appears in the bio, video titles or hashtags (RO + EN).
# A trailing * matches as a prefix (amuzant* = amuzant, amuzanti, amuzante).
TOPICS = {
    "gaming": ["gaming", "minecraft", "fortnite", "gta", "roblox", "cs2", "fifa", "joc", "jocuri", "gameplay", "let's play"],
    "vlog": ["vlog", "vlogs", "daily", "o zi", "viata mea", "my life"],
    "comedy": ["comedy", "funny", "amuzant*", "glum*", "fars*", "prank*", "challenge", "provocar*", "poligraf",
               "detectorul de minciuni"],
    "reality": ["reality", "fugiti de acasa", "concurs*", "competiti*", "sezonul"],
    "music": ["music", "muzic*", "melodi*", "song", "videoclip", "official video", "album", "rap", "hip-hop", "trap",
              "concert*", "manel*"],
    "festival": ["festival*", "beach please", "nibiru", "untold", "neversea"],
    "podcast": ["podcast", "interviu", "interview", "show"],
    "beauty": ["beauty", "makeup", "machiaj", "skincare", "nails", "grwm"],
    "fashion": ["fashion", "outfit", "haine", "style", "streetwear", "merch"],
    "food": ["food", "mancare", "recipe", "reteta", "restaurant", "mukbang", "gatit"],
    "travel": ["travel", "vacanta", "calatorie", "trip", "dubai", "hotel"],
    "sports": ["football", "fotbal", "fitness", "gym", "sala", "box", "mma", "sport"],
    "tech": ["tech", "iphone", "telefon", "pc", "setup", "unboxing", "review", "keyboard"],
    "cars": ["masina", "masini", "car", "cars", "bmw", "audi", "mercedes", "lamborghini", "drift"],
    "family": ["family", "familie", "copii", "bebe", "baby", "parinti", "dogmom"],
}
# Estimated main audience age per niche (typical for Romanian YouTube / TikTok audiences of that genre).
AGE_BY_TOPIC = {"gaming": "13-17", "vlog": "13-24", "comedy": "18-24", "reality": "18-34", "music": "18-24",
                "festival": "18-24", "podcast": "25-34", "beauty": "18-34", "fashion": "18-34", "food": "25-44",
                "travel": "25-44", "sports": "18-34", "tech": "18-34", "cars": "18-34", "family": "25-44"}
# Hashtags that say nothing about a niche: not used as tags or for discovery.
GENERIC_TAGS = {"shorts", "short", "ad", "romania", "viral", "fyp", "foryou", "trending", "youtube", "tiktok",
                "subscribe", "funny", "video", "new", "reels", "explore", "love", "fy", "foryoupage"}
SPONSOR_LINE = re.compile(r"sponsor|in colaborare|partener|#ad\b|#reclama|#publicitate|#sponsored|cod(ul)? de|"
                          r"reducere|discount|promo|descarc|download|aplicati|foloseste|paid partnership|"
                          r"powered by|comand|oferta|link in", re.I)
NOT_BRANDS = {"youtube.com", "youtu.be", "instagram.com", "tiktok.com", "facebook.com", "fb.com", "twitter.com",
              "x.com", "linktr.ee", "bit.ly", "discord.gg", "twitch.tv", "spotify.com", "apple.com", "goo.gl",
              "threads.net", "snapchat.com", "t.me", "wa.me", "google.com", "gmail.com", "soundcloud.com", "ncs.io",
              "patreon.com", "paypal.me", "streamlabs.com"} | {"onelink.me", "adjust.com", "go-ga.me", "app.link",
              "apple.co", "play.google.com", "apps.apple.com", "smart.link", "kine.to", "sng.link"}
# Install / tracking links: a channel that keeps posting them is an app or game brand, not a creator.
APP_LINK = re.compile(r"onelink\.me|adjust\.com|go-ga\.me|app\.link|apps\.apple\.com|play\.google\.com|sng\.link", re.I)
# Common Romanian words: decides the language when a channel does not state its country.
RO_WORDS = re.compile(r"(?<!\w)(pentru|foarte|acum|despre|sunt|este|vreau|noastr[aă]|nostru|aceasta|mult[uţț]umesc|abonea[zţ]|canalul|clipul)(?!\w)", re.I)
RO_LETTERS = re.compile(r"[ăâîșşțţ]")
# Company channels: label / media / retail / bank words in the NAME, or company wording in the bio.
# (Not "links its own website": artists have websites too.)
COMPANY_NAME = re.compile(r"\b(records|productions?|music|label|studios?|media|tv|radio|news|stiri|sport|group|bank|banca|"
                          r"app|store|shop|magazin|festival|official store|tvr)\b|®|romania$", re.I)
COMPANY_BIO = re.compile(r"\bs\.?r\.?l\b|magazin online|online store|download the app|descarc[aă] aplica|"
                         r"official app|festival|brand oficial|canalul oficial al (companiei|brandului|magazinului)",
                         re.I)
BOT_PAGE = re.compile(r"security verification|just a moment|attention required|access denied|captcha", re.I)
HASHTAG = re.compile(r"#([\wÀ-ɏ]{2,40})")
MENTION = re.compile(r"(?<![\w.])@([A-Za-z0-9_][A-Za-z0-9_.]{2,29})")
URL = re.compile(r"https?://(?:www\.)?([a-z0-9-]+(?:\.[a-z0-9-]+)+)", re.I)
_YT = {"Accept-Language": "en-US,en;q=0.9"}


def _fold(text: str) -> str:
    """Lowercase without diacritics, so 'muzică' matches 'muzica'."""
    return unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()


def tags_for(texts: list[str]) -> tuple[list[str], list[str]]:
    """(topic tags ranked by mentions, top non-generic hashtags) for a creator's bio + post texts."""
    blob = _fold(" ".join(texts))
    hashtags = Counter(h.lower() for t in texts for h in HASHTAG.findall(t) if h.lower() not in GENERIC_TAGS)
    scores = {topic: sum(len(re.findall(rf"(?<!\w){re.escape(w.rstrip('*'))}" + ("" if w.endswith("*") else r"(?!\w)"),
                                        blob)) for w in words)
              for topic, words in TOPICS.items()}
    topics = [t for t, n in sorted(scores.items(), key=lambda kv: -kv[1]) if n > 0]
    return topics, [h for h, _ in hashtags.most_common(10)]


def _domain(host: str) -> str:
    parts = host.lower().split(".")
    return ".".join(parts[-3:] if len(parts) > 2 and parts[-2] in ("co", "com") else parts[-2:])


def advertisers_for(posts: list[str], own: set[str]) -> Counter:
    """Brands per video: @mentions in the title + @mentions / links on sponsor lines. Counted once per video."""
    found = Counter()
    for post in posts:
        title, _, desc = post.partition("\n")
        brands = {m.lower() for m in MENTION.findall(title)}
        for line in desc.splitlines():
            if SPONSOR_LINE.search(line):
                brands |= {m.lower() for m in MENTION.findall(line)}
                brands |= {_domain(h) for h in URL.findall(line)}
        found.update(b for b in brands if b not in own and b not in NOT_BRANDS and not b.endswith("youtube.com"))
    return found


def age_estimate(topics: list[str]) -> str:
    return AGE_BY_TOPIC.get(topics[0], "18-34") if topics else "18-34"


def _num(raw: str) -> int:
    s = raw.replace(",", "").upper()
    mult = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}.get(s[-1:], 1)
    return round(float(s.rstrip("KMB")) * mult)


async def _get(c: httpx.AsyncClient, url: str) -> httpx.Response | None:
    for wait in (0, 20, 60):  # back off when YouTube rate-limits
        await asyncio.sleep(wait)
        r = await c.get(url)
        if r.status_code != 429:
            return None if r.is_error else r
    print(f"  rate-limited, giving up on {url}")
    return None


async def youtube_channel(c: httpx.AsyncClient, path: str) -> dict | None:
    """Public YouTube channel: name, bio, own subscriber count, featured channels, social links, latest videos."""
    r = await _get(c, f"https://www.youtube.com/{path}/about")
    if r is None:
        return None
    t = r.text
    cid = re.search(r'"externalId":"(UC[\w-]+)"', t)
    name = re.search(r'<meta property="og:title" content="([^"]*)"', t)
    if not cid or not name:
        return None
    bio = re.search(r'<meta property="og:description" content="([^"]*)"', t)
    subs = re.search(r'"subscriberCountText":"([\d.,]+\s*[KMB]?) subscribers"', t)  # this channel's own count
    handle = re.search(r'"canonicalBaseUrl":"/(@[^"]+)"', t)
    own = handle.group(1) if handle else f"channel/{cid.group(1)}"
    featured = {p for p in re.findall(r'"canonicalBaseUrl":"/((?:@|channel/UC)[^"]+)"', t)}
    links: dict[str, str] = {}
    for dom, val in re.findall(r"q=https?%3A%2F%2F(?:www\.)?(instagram|tiktok|facebook)\.com%2F([^&\"\\]+)", t):
        links.setdefault(dom, unquote(val).strip("/").lstrip("@").split("/")[0].split("?")[0])
    posts: list[str] = []
    country = re.search(r'"country":"([^"]+)"', t)
    feed = await _get(c, f"https://www.youtube.com/feeds/videos.xml?channel_id={cid.group(1)}")
    if feed is not None:
        ns = {"a": "http://www.w3.org/2005/Atom", "m": "http://search.yahoo.com/mrss/"}
        for e in ET.fromstring(feed.text).findall("a:entry", ns)[:15]:
            posts.append(e.findtext("a:title", "", ns) + "\n" + (e.findtext(".//m:description", "", ns) or ""))
    return {
        "name": html.unescape(name.group(1)), "bio": html.unescape(bio.group(1)) if bio else "",
        "subscribers": _num(subs.group(1)) if subs else 0, "youtube": own, "channel_id": cid.group(1),
        "featured": sorted(p for p in featured if p.lower() not in (own.lower(), f"channel/{cid.group(1)}".lower())),
        "links": links, "recent_posts": posts, "country": country.group(1) if country else "",
    }


async def search_channels(c: httpx.AsyncClient, query: str) -> list[str]:
    """Channels whose videos come up in a YouTube search."""
    r = await _get(c, f"https://www.youtube.com/results?search_query={quote(query)}")
    return list(dict.fromkeys(re.findall(r'"canonicalBaseUrl":"/(@[^"]+)"', r.text))) if r else []


# Industry of a company: first field whose words appear in its name / bio / website description.
INDUSTRIES = {
    "Banking & Finance": ["bank", "banca", "credit", "card", "fintech", "plati", "payments", "invest", "crypto",
                          "asigurar*", "insurance", "revolut", "pariuri", "betting", "casino"],
    "Telecom": ["telecom", "mobile network", "abonament", "5g", "internet", "orange", "vodafone", "digi"],
    "Food & Drinks": ["food", "mancare", "drink", "bautur*", "snack*", "restaurant", "pizza", "burger", "cafea",
                      "coffee", "energy drink", "suc", "ciocolat*", "delivery", "glovo", "tazz"],
    "Fashion & Beauty": ["fashion", "haine", "imbracaminte", "clothing", "shoes", "pantofi", "beauty", "cosmetic*",
                         "makeup", "parfum*", "skincare"],
    "Gaming & Apps": ["game", "gaming", "joc", "app", "aplicati*", "play", "mobile game", "esports"],
    "Tech & Electronics": ["tech", "electronic*", "laptop", "telefon*", "smartphone", "gadget*", "software", "ai",
                           "vpn", "hosting"],
    "Retail & E-commerce": ["shop", "magazin*", "store", "retail", "online", "marketplace", "ecommerce", "comand*"],
    "Automotive & Mobility": ["auto", "car", "masin*", "ride", "taxi", "scooter", "dealer", "anvelope"],
    "Travel & Hospitality": ["travel", "hotel", "vacant*", "zbor*", "flight", "booking", "turism"],
    "Entertainment & Media": ["festival", "music", "muzic*", "record*", "film", "streaming", "media", "tv",
                              "radio", "concert*", "events", "bilete", "tickets"],
    "Health & Fitness": ["health", "sanatate", "fitness", "gym", "sala", "supliment*", "protein*", "farmac*", "clinic*"],
    "Education": ["education", "curs*", "course*", "learn", "invat*", "scoala", "university", "academy"],
    "Energy & Utilities": ["energy", "energie", "fuel", "carburant", "benzin*", "solar", "gaz"],
}


def industry_for(text: str) -> str:
    blob = _fold(text)
    scores = {ind: sum(len(re.findall(rf"(?<!\w){re.escape(w.rstrip('*'))}" + ("" if w.endswith("*") else r"(?!\w)"),
                                      blob)) for w in words) for ind, words in INDUSTRIES.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] else "Other"


def _analyse(ch: dict) -> None:
    own = {ch["youtube"].lstrip("@").lower(), *[v.lower() for v in ch["links"].values()]}
    ch["tags"], ch["hashtags"] = tags_for([ch["bio"], *ch["recent_posts"]])
    ads = Counter({b: n for b, n in advertisers_for(ch["recent_posts"], own).items() if not is_competitor(b)})
    ch["advertisers"] = [{"brand": b, "videos": n} for b, n in ads.most_common(15)]
    ch["regular_advertisers"] = [b for b, n in ads.most_common() if n >= 2]
    ch["audience_age_estimate"] = age_estimate(ch["tags"])
    app_links = sum(bool(APP_LINK.search(post)) for post in ch["recent_posts"]) >= 3
    name = re.sub(r"([a-z])([A-Z])", r"\1 \2", ch["name"])  # McDonaldsRomania -> McDonalds Romania
    ch["kind"] = "brand" if app_links or COMPANY_NAME.search(name) or COMPANY_BIO.search(ch["bio"]) else "creator"
    text = " ".join([ch["bio"], *ch["recent_posts"]])
    ch["romanian"] = ch["country"] == "Romania" or bool(re.search(r"rom[aâ]nia\b", ch["name"], re.I)) or (
                     not ch["country"] and len(RO_WORDS.findall(text)) >= 5
                                                     and len(RO_LETTERS.findall(text)) >= 10)
    if ch["kind"] == "brand":
        ch["industry"] = industry_for(f"{ch['name']} {ch['bio']} {' '.join(ch['recent_posts'][:5])}")


async def company_site(c: httpx.AsyncClient, domain: str) -> dict | None:
    """A company from its website: name, description, social links, country (.ro or lang="ro" = Romania)."""
    try:
        r = await c.get(f"https://{domain}", headers={"User-Agent": "Mozilla/5.0 (compatible; SeamlyBot/1.0)"})
    except httpx.HTTPError:
        return None
    if r.is_error or "html" not in r.headers.get("content-type", ""):
        return None
    t = r.text[:400_000]
    meta = lambda *names: next((html.unescape(m.group(1)).strip() for n in names for m in [re.search(  # noqa: E731
        rf'<meta[^>]+(?:property|name)="{n}"[^>]+content="([^"]*)"', t, re.I)] if m and m.group(1).strip()), "")
    title = re.search(r"<title[^>]*>([^<]{2,120})</title>", t, re.I)
    name = SELLY_COMPANIES.get(domain) or meta("og:site_name") or (html.unescape(title.group(1)).split("|")[0].split(" - ")[0].strip() if title else "")
    if not name or BOT_PAGE.search(name):
        return None
    links = {}
    for dom, val in re.findall(r"https?://(?:www\.)?(instagram|tiktok|facebook|youtube)\.com/(@?[\w.\-]+)", t):
        if val.lower() not in ("p", "share", "sharer", "watch", "channel", "user", "embed", "tr", "plugins"):
            links.setdefault(dom, val.lstrip("@"))
    lang = re.search(r'<html[^>]+lang="([a-z]{2})', t, re.I)
    ro = domain.endswith(".ro") or (lang is not None and lang.group(1).lower() == "ro")
    desc = meta("og:description", "description")
    return {"name": name[:80], "bio": desc[:500], "website": f"https://{domain}", "links": links,
            "romanian": ro, "country": "Romania" if ro else "", "industry": industry_for(f"{name} {desc}")}


# Searches used when hashtags run out: Romanian creator scenes, then sponsored content (-> advertisers).
RO_QUERIES = ["vlog romania", "youtuber roman", "podcast romania", "comedie romania", "gaming romania",
              "muzica noua romania", "machiaj romania", "fitness romania", "retete romanesti", "masini romania",
              "calatorii romania", "tech romania", "#reclama", "#sponsorizat", "#colaborare", "cod de reducere",
              "in colaborare cu", "unboxing romania", "challenge romania", "familie vlog romania"]
# Ad searches by field: their results are mostly the brands' own ad uploads, so companies found here are kept.
RO_COMPANY_QUERIES = [f"reclama {f} romania" for f in (
    "banca", "telefonie mobila", "supermarket", "fast food", "cosmetice", "haine", "electronice", "masini",
    "asigurari", "aplicatie", "energie", "farmacie", "magazin online", "livrare mancare", "imobiliare", "cursuri",
    "agentie de turism", "bauturi racoritoare", "dulciuri", "detergent", "pariuri", "operator internet", "mobila",
    "bricolaj", "ochelari", "clinica", "jucarii", "pet shop", "carburant", "curierat")]
INTL_COMPANY_QUERIES = [f"{f} commercial" for f in (
    "bank", "smartphone", "energy drink", "sneakers", "skincare", "car", "airline", "food delivery", "streaming",
    "mobile game", "laptop", "fast food", "insurance", "hotel", "fitness app", "vpn", "headphones", "beer-free soda",
    "furniture", "toy")]
# Companies tied to Selly directly: his own businesses and the Beach, Please! partners (beach-please.ro/partners).
# Selly's own businesses, partners and sponsors, with their real names (some sites answer bots with a challenge page).
SELLY_COMPANIES = {"beach-please.ro": "Beach, Please!", "nibiru.ro": "Nibiru", "globalrecords.com": "Global Records",
                   "vidraproductions.ro": "Vidra Productions", "emag.ro": "eMAG", "fashiondays.ro": "Fashion Days",
                   "lidl.ro": "Lidl România", "orange.ro": "Orange", "oppo.com": "OPPO", "essence.eu": "essence",
                   "takis.ro": "Takis", "coca-cola.ro": "Coca-Cola", "oldspice.com": "Old Spice",
                   "bancatransilvania.ro": "Banca Transilvania", "matchmasters.com": "Match Masters"}
INTL_QUERIES = ["#ad", "#sponsored", "#paidpartnership", "use code", "sponsored by", "vlog", "podcast",
                "beauty routine", "tech review", "gaming"]

# Competitors of Selly's businesses (Beach, Please!, Nibiru, Global Records, his ticketing platform), researched
# 2026-12-13 (zilesinopti.ro festival guide, IQ Magazine Romania ticketing report, romania-insider.com): never
# listed, followed or shown as anyone's advertiser. The presentation jury may include these organisers' partners.
COMPETITOR = re.compile(
    # Romanian festivals + their organisers / promoters
    r"untold|neversea|kapital festival|electric ?castle|summer ?well|saga festival|\bsaga\b|sunwaves|afterhills|"
    r"rockstadt|dichis.?n.?blues|jazz in the park|awake festival|dreamland|bogdan buta|best ?music|"
    # European hip-hop / big festivals competing for the same artists and audience
    r"hip ?hop kemp|hype festival|rolling ?loud|wireless festival|openair frauenfeld|splash!? festival|sziget|"
    r"tomorrowland|outbreak europe|"
    # ticketing platforms (Selly's Event Platform Systems)
    r"iabilet|eventim|entertix|myticket|bilete\.ro|"
    # record labels competing with Global Records (Beach, Please! partner)
    r"cat ?music|mediapro ?music|\broton|universal music|sony music|warner music|hahaha ?production|kazi ?ploae|"
    # Mamaia clubs competing with Nibiru
    r"kudos beach|\bnuba\b|fratelli|"
    r"festival|\bfest\b", re.I)
SELLY_OWN = re.compile(r"beach,? ?please|nibiru|selly", re.I)


def is_competitor(*texts: str) -> bool:
    blob = " ".join(texts)
    return bool(COMPETITOR.search(blob)) and not SELLY_OWN.search(blob)


TARGET_KEYS = ("ro_creators", "intl_creators", "ro_companies", "intl_companies")


def _bucket(kind: str, romanian: bool) -> str:
    return f"{'ro' if romanian else 'intl'}_{'creators' if kind == 'creator' else 'companies'}"


async def discover(seeds: list[str], targets: dict[str, int], min_subs: int, workers: int = 4,
                   delay: float = 1.0) -> dict[str, list]:
    """Crawl until every target is met (or nothing is left to follow).

    Work items: YouTube channels (seeds, featured channels, @mentions in sponsor lines, hashtag search results)
    and advertiser websites. Items found from Romanian channels are handled first.
    """
    queue: asyncio.PriorityQueue = asyncio.PriorityQueue()
    order = iter(range(10**9))
    pending = Counter()  # queued items per priority (0 = found from a Romanian channel)
    refill_lock = asyncio.Lock()

    def put(prio, kind, ref, via):
        pending[prio] += 1
        queue.put_nowait((prio, next(order), kind, ref, via))
    for s in seeds:
        put(0, "yt", s if s.startswith(("@", "channel/")) else f"@{s}", "seed")
    for d in SELLY_COMPANIES:  # dict: iterates the domains
        put(0, "site", d, "Selly / Beach, Please! partner")
    seen: set[str] = set()
    found: dict[str, list] = {k: [] for k in TARGET_KEYS}
    promoted_by: dict[str, list[str]] = defaultdict(list)  # advertiser key -> creators naming it
    used_tags: set[str] = set()
    full = lambda b: len(found[b]) >= targets[b]  # noqa: E731
    done = lambda: all(full(b) for b in TARGET_KEYS)  # noqa: E731

    def accept(item: dict, bucket: str) -> bool:
        if full(bucket):
            return False
        found[bucket].append(item)
        counts = " ".join(f"{len(found[b])}/{targets[b]}" for b in TARGET_KEYS)
        print(f"  [{counts}] {bucket:14} {item['name'][:32]:32} {item.get('industry') or ','.join(item.get('tags', [])[:3])}"
              f"  via {item['found_via']}")
        return True

    async def handle_channel(c, path, via, prio):
        ch = await youtube_channel(c, path)
        if not ch or ch["channel_id"] in seen:
            return
        seen.add(ch["channel_id"])
        if is_competitor(ch["name"], ch["youtube"], ch["bio"] if ch["bio"] and len(ch["bio"]) < 200 else ""):
            print(f"  excluded (competitor): {ch['name']}")
            return
        if ch["name"].endswith(" - Topic"):  # YouTube's auto-generated artist channels: not a person or a company
            return
        _analyse(ch)
        ch["found_via"] = via
        if ch["kind"] == "creator" and via != "seed" and ch["subscribers"] < min_subs:
            return
        if ch["kind"] == "brand" and via.startswith("#"):  # a company counts only if a creator promotes/features it
            return                                       # (or it came up in an ad search, see *_COMPANY_QUERIES)
        if via.startswith("featured by @") and ch["kind"] == "creator":  # "Ana 2.0", "Ana Clips": same person
            first = (_fold(ch["name"]).split() or [""])[0]  # Cyrillic/emoji names fold to ""
            if len(first) >= 3 and first in _fold(via):
                for p in ch["featured"]:
                    put(0 if ch["romanian"] else 1, "yt", p, f"featured by {ch['youtube']}")
                return
        if not accept(ch, _bucket(ch["kind"], ch["romanian"])) and ch["kind"] == "brand":
            return
        next_prio = 0 if ch["romanian"] else 1
        media = ch["kind"] == "brand" and ch.get("industry") == "Entertainment & Media"
        for p in [] if media else ch["featured"]:  # TV / media featured lists are their own sub-channels
            put(next_prio, "yt", p, f"featured by {ch['youtube']}")
        if ch["kind"] == "creator":
            for a in ch["advertisers"]:
                if is_competitor(a["brand"]):
                    continue
                promoted_by[a["brand"]].append(ch["name"])
                put(next_prio, "site" if "." in a["brand"] else "yt",
                    a["brand"] if "." in a["brand"] else f"@{a['brand']}", f"advertiser of {ch['youtube']}")

    async def handle_site(c, domain, via):
        if is_competitor(domain):
            return
        co = await company_site(c, domain)
        if co and is_competitor(co["name"], domain):
            print(f"  excluded (competitor): {co['name']}")
        elif co:
            co.update(found_via=via, key=domain)
            accept(co, _bucket("brand", co["romanian"]))

    async def refill(c, want_ro: bool) -> bool:
        """One YouTube search: a hashtag shared by 2+ creators of the open side, then niche / sponsor queries."""
        pool = found["ro_creators"] if want_ro else found["intl_creators"] or found["ro_creators"]
        counts = Counter(h for ch in pool for h in set(ch["hashtags"]))
        queries = [f"#{h}" + (" romania" if want_ro else "") for h, n in counts.most_common() if n >= 2]
        queries += [f"#{t} romania" if want_ro else f"#{t}" for t, _ in
                    Counter(t for ch in pool for t in ch["tags"][:2]).most_common()]
        queries += RO_QUERIES if want_ro else INTL_QUERIES
        cr, co = ("ro_creators", "ro_companies") if want_ro else ("intl_creators", "intl_companies")
        ads = [f"ads: {q}" for q in (RO_COMPANY_QUERIES if want_ro else INTL_COMPANY_QUERIES)]
        if not full(co) and len(found[co]) / targets[co] <= len(found[cr]) / max(1, targets[cr]):
            queries = ads + queries  # companies are behind: ad searches first
        else:
            queries += ads
        for q in queries:
            if q in used_tags or is_competitor(q):
                continue
            used_tags.add(q)
            paths = await search_channels(c, q.removeprefix("ads: "))
            for p in paths:
                put(0 if want_ro else 1, "yt", p, q if q.startswith(("#", "ads: ")) else f"#search: {q}")
            print(f"  search {q!r}: {len(paths)} channels to check")
            return True
        return False

    ro_open = lambda: not full("ro_creators") or not full("ro_companies")  # noqa: E731
    intl_open = lambda: not full("intl_creators") or not full("intl_companies")  # noqa: E731

    async def worker(c):
        idle = 0
        while not done():
            if ro_open() and pending[0] == 0 and not refill_lock.locked():  # keep Romanian work in the queue
                async with refill_lock:
                    await refill(c, want_ro=True)
            try:
                prio, _, kind, ref, via = await asyncio.wait_for(queue.get(), timeout=3)
            except asyncio.TimeoutError:
                idle += 1
                if not await refill(c, want_ro=ro_open()) and idle > 3:
                    return
                continue
            idle = 0
            pending[prio] -= 1
            if prio == 1 and not intl_open():  # international leads only feed the international lists
                continue
            key = f"{kind}:{ref.lower()}"
            if key in seen:
                continue
            seen.add(key)
            try:
                if kind == "yt":
                    await handle_channel(c, ref, via, prio)
                else:
                    await handle_site(c, ref, via)
            except Exception as e:  # one odd page must not end an hour-long crawl
                print(f"  skip {ref}: {type(e).__name__}: {e}")
            await asyncio.sleep(delay)  # per-worker pause; _get backs off by itself on HTTP 429

    limits = httpx.Limits(max_connections=workers * 2, max_keepalive_connections=workers * 2)
    async with httpx.AsyncClient(timeout=15, follow_redirects=True, cookies={"SOCS": "CAI"}, headers=_YT,
                                 limits=limits) as c:
        await asyncio.gather(*(worker(c) for _ in range(workers)))
    for b in ("ro_companies", "intl_companies"):
        for co in found[b]:
            key = co.get("key") or co["youtube"].lstrip("@").lower()
            co["promoted_by"] = sorted(set(promoted_by.get(key, [])))
    return found


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", _fold(text)).strip("-") or "creator"


def _email(item: dict) -> str:
    key = item.get("key") or f"{item['youtube'].lstrip('@')}-{item['channel_id'][-6:]}"
    return f"{_slug(key)}@{UNCLAIMED_DOMAIN}"


async def fetch_accounts(item: dict) -> list[dict]:
    """Real stats for every platform the profile links (YouTube + Instagram/TikTok/Facebook); estimates dropped."""
    handles = {SocialPlatform(k): v for k, v in item["links"].items()}
    if item.get("channel_id"):
        handles[SocialPlatform.YOUTUBE] = item["youtube"].lstrip("@") if item["youtube"].startswith("@") \
            else item["channel_id"]
    stats = await asyncio.gather(*(fetch_social_stats(p, h) for p, h in handles.items()), return_exceptions=True)
    real = [s for s in stats if isinstance(s, dict) and s["source"] != "estimated"]  # never invent numbers
    if item.get("subscribers") and not any(s["platform"] == SocialPlatform.YOUTUBE for s in real):
        # live lookup timed out: keep the count read from the channel page during the crawl
        real.append({"platform": SocialPlatform.YOUTUBE, "handle": item["youtube"], "followers": item["subscribers"],
                     "profile_url": f"https://www.youtube.com/{item['youtube']}", "following": 0, "posts_count": 0,
                     "avg_views": 0, "avg_likes": 0, "avg_comments": 0, "engagement_rate": 0.0,
                     "source": "youtube_about_page"})
    return real


def _user(s: Session, item: dict, role: SenderRole) -> User:
    email = _email(item)
    user = s.exec(select(User).where(User.email == email)).first() or User(
        email=email, password_hash="!unclaimed", role=role, display_name=item["name"])
    user.display_name, user.bio = item["name"], item["bio"][:1000]
    user.handle_or_company = item.get("youtube") or item["name"]
    user.website = item.get("website", "")
    s.add(user); s.commit(); s.refresh(user)
    return user


def upsert_creator(s: Session, ch: dict, accounts: list[dict]) -> User:
    """Create or update the unclaimed user, partner profile and social accounts for one creator."""
    user = _user(s, ch, SenderRole.PARTNER)
    prof = s.exec(select(PartnerProfile).where(PartnerProfile.user_id == user.id)).first() or PartnerProfile(user_id=user.id)
    prof.niche = ch["tags"][0].capitalize() if ch["tags"] else "General"
    prof.categories = ch["tags"] + [f"#{h}" for h in ch["hashtags"]]
    prof.location = ch["country"] or ("Romania" if ch["romanian"] else "")
    prof.languages, prof.is_verified, prof.updated_at = (["ro"] if ch["romanian"] else ["en"]), False, _now()
    prof.insights = {"source": "creator_import", "claimed": False, "found_via": ch["found_via"],
                     "audience_age_estimate": ch["audience_age_estimate"], "audience_age_basis": "estimated from niche",
                     "regular_advertisers": ch["regular_advertisers"], "advertisers": ch["advertisers"],
                     "hashtags": ch["hashtags"], "links": ch["links"], "synced_at": _now().isoformat()}
    s.add(prof); s.commit()
    for st in accounts:
        acc = s.exec(select(SocialAccount).where(SocialAccount.user_id == user.id,
                                                 SocialAccount.platform == st["platform"])).first() or SocialAccount(
            user_id=user.id, platform=st["platform"], handle=st["handle"])
        for k in ("handle", "profile_url", "followers", "following", "posts_count", "avg_views", "avg_likes",
                  "avg_comments", "engagement_rate", "source"):
            setattr(acc, k, st[k])
        acc.last_synced_at = _now()
        s.add(acc); s.commit()
    recompute_partner_aggregates(s, user.id)
    return user


def upsert_company(s: Session, co: dict, niches: list[str]) -> User:
    """Create or update an unclaimed brand user + brand profile for one company."""
    user = _user(s, co, SenderRole.BRAND)
    prof = s.exec(select(BrandProfile).where(BrandProfile.user_id == user.id)).first() or BrandProfile(user_id=user.id)
    prof.company_name, prof.industry = co["name"], co["industry"]
    prof.headquarters = co["country"] or ("Romania" if co["romanian"] else "")
    prof.target_niches = niches
    prof.social_links = {**{k: v for k, v in co["links"].items()},
                         **({"youtube": co["youtube"]} if co.get("youtube") else {}),
                         **({"website": co["website"]} if co.get("website") else {})}
    prof.is_verified, prof.updated_at = False, _now()
    s.add(prof); s.commit()
    return user


def prune_competitors() -> int:
    """Remove imported (unclaimed) profiles that match COMPETITOR and strip competitors from advertiser lists."""
    removed = 0
    with Session(engine) as s:
        for u in s.exec(select(User).where(User.email.endswith(f"@{UNCLAIMED_DOMAIN}"))).all():
            bp = s.exec(select(BrandProfile).where(BrandProfile.user_id == u.id)).first()
            pp = s.exec(select(PartnerProfile).where(PartnerProfile.user_id == u.id)).first()
            if is_competitor(u.display_name, u.handle_or_company, u.website, bp.company_name if bp else ""):
                for row in [*s.exec(select(SocialAccount).where(SocialAccount.user_id == u.id)).all(), bp, pp, u]:
                    if row is not None:
                        s.delete(row)
                removed += 1
                print(f"  pruned {u.display_name}")
            elif pp and pp.insights:
                ins = dict(pp.insights)
                ins["advertisers"] = [a for a in ins.get("advertisers", []) if not is_competitor(a["brand"])]
                ins["regular_advertisers"] = [b for b in ins.get("regular_advertisers", []) if not is_competitor(b)]
                pp.insights = ins
                s.add(pp)
        s.commit()
    for f in OUT.glob("*_c*.json"):  # the four list files
        items = json.loads(f.read_text("utf-8"))
        keep = [it for it in items if not is_competitor(it["name"], it.get("youtube", ""), it.get("website", ""))]
        for it in keep:
            it["advertisers"] = [a for a in it.get("advertisers", []) if not is_competitor(a["brand"])]
            it["regular_advertisers"] = [b for b in it.get("regular_advertisers", []) if not is_competitor(b)]
        f.write_text(json.dumps(keep, ensure_ascii=False, indent=2), "utf-8")
    return removed


async def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("seeds", nargs="*", help="YouTube handles or channel/UC… paths to start from")
    p.add_argument("--ro-creators", type=int, default=500)
    p.add_argument("--intl-creators", type=int, default=250)
    p.add_argument("--ro-companies", type=int, default=200)
    p.add_argument("--intl-companies", type=int, default=150)
    p.add_argument("--min-subs", type=int, default=10_000, help="skip discovered creators below this")
    p.add_argument("--workers", type=int, default=4, help="parallel crawlers")
    p.add_argument("--delay", type=float, default=1.0, help="seconds each crawler waits between requests")
    p.add_argument("--dry-run", action="store_true", help="crawl and write the JSON, do not touch the database")
    p.add_argument("--from-lists", action="store_true",
                   help="skip the crawl: import the lists saved in data/creators/ again (e.g. to refresh stats)")
    p.add_argument("--prune-competitors", action="store_true",
                   help="only remove competitors (COMPETITOR) from the database and the JSON lists, then exit")
    a = p.parse_args()
    if a.prune_competitors:
        print(f"pruned {prune_competitors()} profiles")
        return
    targets = {k: getattr(a, k) for k in TARGET_KEYS}

    if a.from_lists:
        found = {b: json.loads((OUT / f"{b}.json").read_text("utf-8")) for b in TARGET_KEYS}
    else:
        found = await discover(a.seeds, targets, a.min_subs, a.workers, a.delay)
        OUT.mkdir(parents=True, exist_ok=True)
        for b, items in found.items():
            (OUT / f"{b}.json").write_text(json.dumps([{k: v for k, v in it.items() if k != "recent_posts"}
                                                       for it in items], ensure_ascii=False, indent=2), "utf-8")
    print("found " + ", ".join(f"{len(v)} {b}" for b, v in found.items()) + f" -> {OUT}")
    if a.dry_run:
        return
    init_db()
    sem = asyncio.Semaphore(a.workers)

    async def stats(it):
        async with sem:
            return await fetch_accounts(it)
    creators = found["ro_creators"] + found["intl_creators"]
    all_accounts = await asyncio.gather(*(stats(ch) for ch in creators))
    niche_of = {ch["name"]: ch["tags"][0] for ch in creators if ch["tags"]}
    with Session(engine) as s:
        for ch, accounts in zip(creators, all_accounts):
            upsert_creator(s, ch, accounts)
        for co in found["ro_companies"] + found["intl_companies"]:
            upsert_company(s, co, sorted({niche_of[n] for n in co.get("promoted_by", []) if n in niche_of}))
    print(f"imported {len(creators)} creators and "
          f"{len(found['ro_companies']) + len(found['intl_companies'])} companies into seamly.db")


if __name__ == "__main__":
    asyncio.run(main())
