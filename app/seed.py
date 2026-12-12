"""Idempotent demo seeder for Seamly's LinkedIn-style Brand x Partner marketplace.

Populates realistic Brands, Content Partners (with Instagram / Facebook / TikTok / YouTube analytics),
open Campaigns, and sample Proposals on first startup (only when `users` is empty).
All demo accounts share password `seamly123` (see `GET /auth/demo-accounts`).
"""
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from sqlmodel import Session, select

from .auth import hash_password
from .db import (ROOT, BrandProfile, Campaign, CampaignStatus, CollaborationProposal, PartnerProfile, Project,
                 ProposalStatus, SenderRole, SocialAccount, SocialPlatform, User, engine)
from .social_stats import _default_demographics, profile_url_for, recompute_partner_aggregates

DEMO_PASSWORD = "seamly123"


def _backfill_brand_profiles(s: Session):
    meta = {
        "brand@pepsi.demo": dict(
            company_name="PepsiCo Global", industry="Food & Beverage", headquarters="Purchase, NY",
            company_size="10,000+", typical_budget_usd=1500, is_verified=True,
            default_brand_guidelines="Show Pepsi branding clearly in warm natural light. No alcohol or competitor soda brands.",
            target_niches=["Lifestyle & Travel", "Food & Beverage", "Gaming & Setup"],
            preferred_platforms=["instagram", "tiktok", "youtube"],
            social_links={"website": "https://www.pepsico.com", "instagram": "https://www.instagram.com/pepsi/"},
        ),
        "brand@technova.demo": dict(
            company_name="TechNova Audio", industry="Consumer Electronics", headquarters="London, UK",
            company_size="201-500", typical_budget_usd=2000, is_verified=True,
            default_brand_guidelines="Clean desk aesthetic; no competing audio brand logos visible.",
            target_niches=["Tech & Gadgets", "Gaming & Setup"],
            preferred_platforms=["youtube", "instagram", "facebook"],
            social_links={"website": "https://technova.example.com"},
        ),
        "brand@aura.demo": dict(
            company_name="Aura Athletics", industry="Sportswear & Fitness", headquarters="Amsterdam, NL",
            company_size="51-200", typical_budget_usd=1100, is_verified=True,
            default_brand_guidelines="Bright outdoor or gym lighting; family-friendly audio only.",
            target_niches=["Fitness & Sport", "Lifestyle & Travel"],
            preferred_platforms=["instagram", "tiktok"],
            social_links={"website": "https://aura-athletics.example.com"},
        ),
        "brand@beachplease.demo": dict(
            company_name="Beach, Please! Festival", industry="Festival de muzică", headquarters="Costinești, RO",
            company_size="51-200", typical_budget_usd=2000, is_verified=True,
            default_brand_guidelines="Logo-ul și brățara festivalului vizibile natural; fără alcool în cadru pentru creatorii minori.",
            target_niches=["Lifestyle & Travel", "Music & Festivals"],
            preferred_platforms=["instagram", "tiktok", "youtube"],
            social_links={"website": "https://beach-please.ro"},
        ),
    }
    for u in s.exec(select(User).where(User.role == SenderRole.BRAND)).all():
        if not s.exec(select(BrandProfile).where(BrandProfile.user_id == u.id)).first():
            defaults = meta.get(u.email, dict(company_name=u.handle_or_company or u.display_name))
            s.add(BrandProfile(user_id=u.id, **defaults))
    s.commit()


def _ensure_festival_brand(s: Session, pw_hash: str):
    """The Beach, Please! presentation account, added to databases seeded before it existed."""
    if s.exec(select(User).where(User.email == FESTIVAL_BRAND[0])).first():
        return
    email, name, company, bio, site = FESTIVAL_BRAND
    s.add(User(email=email, password_hash=pw_hash, role=SenderRole.BRAND,
               display_name=name, handle_or_company=company, bio=bio, website=site))
    s.commit()


FESTIVAL_BRAND = ("brand@beachplease.demo", "Beach, Please! Festival", "Beach, Please! Festival",
                  "Cel mai mare festival de hip-hop din Europa, pe plaja din Costinești. Căutăm creatori care "
                  "filmează culise, concerte și roadtrip-uri, pentru noi și pentru sponsorii festivalului.",
                  "https://beach-please.ro")


def _ensure_demo_assets():
    """Ensure transparent brand PNG presets exist in storage/demo_assets/ for fresh clones."""
    out_dir = ROOT / "storage" / "demo_assets"
    out_dir.mkdir(parents=True, exist_ok=True)
    can_path = out_dir / "pulse_can.png"
    sign_path = out_dir / "technova_sign.png"
    if not can_path.exists():
        W, H = 360, 680
        arr = np.zeros((H, W, 4), dtype=np.uint8)
        xs = np.linspace(-1.0, 1.0, W)[None, :]
        ys = np.linspace(0.0, 1.0, H)[:, None]
        mask = ((np.abs(xs) < 0.72) & (ys > 0.08) & (ys < 0.95))
        nx = np.clip(xs / 0.72, -1.0, 1.0)
        nz = np.sqrt(np.maximum(0.0, 1.0 - nx ** 2))
        shade = np.clip(0.30 + 0.72 * nz + np.exp(-((nx + 0.32) / 0.16) ** 2) * 0.50, 0.18, 1.4)
        is_rim = (ys < 0.11) | (ys > 0.92)
        stripe = (ys > 0.43 + 0.08 * nx) & (ys < 0.56 + 0.08 * nx) & (~is_rim)
        r = np.where(is_rim, 205, np.where(stripe, 230, 16))
        g = np.where(is_rim, 212, np.where(stripe, 36, 68))
        b = np.where(is_rim, 224, np.where(stripe, 62, 195))
        arr[..., 0] = np.clip(r * shade, 0, 255).astype(np.uint8)
        arr[..., 1] = np.clip(g * shade, 0, 255).astype(np.uint8)
        arr[..., 2] = np.clip(b * shade, 0, 255).astype(np.uint8)
        arr[..., 3] = (mask * 255).astype(np.uint8)
        im = Image.fromarray(arr, "RGBA")
        d = ImageDraw.Draw(im)
        f = ImageFont.load_default()
        d.text((W // 2, int(H * 0.28)), "PULSE", fill=(245, 250, 255, 245), font=f, anchor="mm")
        im.save(can_path)
    if not sign_path.exists():
        badge = Image.new("RGBA", (640, 320), (0, 0, 0, 0))
        bd = ImageDraw.Draw(badge)
        bd.rounded_rectangle([24, 24, 616, 296], radius=38, fill=(14, 20, 36, 225), outline=(56, 189, 248, 255), width=8)
        bd.text((320, 160), "TECHNOVA", fill=(248, 250, 252, 255), font=ImageFont.load_default(), anchor="mm")
        badge.save(sign_path)


def seed_demo_data():
    _ensure_demo_assets()
    with Session(engine) as s:
        if s.exec(select(User).limit(1)).first() is not None:
            _ensure_festival_brand(s, hash_password(DEMO_PASSWORD))
            _backfill_brand_profiles(s)
            return

        pw_hash = hash_password(DEMO_PASSWORD)

        # ---- 1. Brands ----
        brands_spec = [
            ("brand@pepsi.demo", "PepsiCo Global", "PepsiCo",
             "Global beverage & refreshment brand looking for energetic 4K lifestyle & food creators.",
             "https://www.pepsico.com"),
            ("brand@technova.demo", "TechNova Audio", "TechNova",
             "Next-gen wireless ANC headphones & studio gear partnering with tech reviewers.",
             "https://technova.example.com"),
            ("brand@aura.demo", "Aura Athletics", "Aura Athletics",
             "Performance activewear and hydration gear collaborating with fitness creators.",
             "https://aura-athletics.example.com"),
            FESTIVAL_BRAND,
        ]
        brands: list[User] = []
        for email, name, company, bio, site in brands_spec:
            u = User(email=email, password_hash=pw_hash, role=SenderRole.BRAND,
                     display_name=name, handle_or_company=company, bio=bio, website=site)
            s.add(u)
            brands.append(u)
        s.commit()
        for b in brands:
            s.refresh(b)

        # ---- 2. Content Partners (Influencers) + Multi-platform Social Accounts ----
        partners_spec = [
            {
                "email": "elena@creator.demo",
                "name": "Elena Vance",
                "handle": "@elenavance",
                "bio": "4K travel, sunset cinematography & daily lifestyle vlogs.",
                "niche": "Lifestyle & Travel",
                "location": "Bucharest, RO",
                "languages": ["en", "ro"],
                "categories": ["4K Cinematography", "Lifestyle Vlog", "Product Placement"],
                "rate": 1200,
                "deals": 18,
                "rating": 4.95,
                "verified": True,
                "socials": [
                    (SocialPlatform.INSTAGRAM, "elenavance", 245_000, 82_000, 11_800, 340, 4.96, 4.2),
                    (SocialPlatform.TIKTOK, "elenavance", 410_000, 195_000, 26_400, 610, 6.59, 7.8),
                    (SocialPlatform.YOUTUBE, "elenavance4k", 128_000, 54_000, 3_900, 285, 3.27, 3.1),
                ],
            },
            {
                "email": "marcus@creator.demo",
                "name": "Marcus Chen",
                "handle": "@marcustech",
                "bio": "Desk setups, camera gear & honest 4K60 gadget reviews.",
                "niche": "Tech & Gadgets",
                "location": "London, UK",
                "languages": ["en"],
                "categories": ["Tech Review", "Desk Setup", "Screen & Logo Integration"],
                "rate": 1800,
                "deals": 27,
                "rating": 4.9,
                "verified": True,
                "socials": [
                    (SocialPlatform.YOUTUBE, "marcustech", 520_000, 168_000, 14_200, 920, 2.91, 2.9),
                    (SocialPlatform.INSTAGRAM, "marcustech", 185_000, 61_000, 7_900, 210, 4.38, 3.5),
                    (SocialPlatform.FACEBOOK, "marcustechreviews", 94_000, 22_000, 2_100, 145, 2.39, 1.4),
                ],
            },
            {
                "email": "sofia@creator.demo",
                "name": "Sofia Morales",
                "handle": "@sofiafit",
                "bio": "Hybrid athlete, marathon prep & healthy recovery routines.",
                "niche": "Fitness & Sport",
                "location": "Madrid, ES",
                "languages": ["en", "es"],
                "categories": ["Fitness", "Outdoor Run", "Beverage & Nutrition"],
                "rate": 950,
                "deals": 11,
                "rating": 4.85,
                "verified": True,
                "socials": [
                    (SocialPlatform.INSTAGRAM, "sofiafit", 310_000, 112_000, 16_900, 480, 5.61, 5.4),
                    (SocialPlatform.TIKTOK, "sofiafit", 275_000, 154_000, 21_000, 390, 7.78, 6.1),
                    (SocialPlatform.FACEBOOK, "sofiamoralesfit", 68_000, 15_000, 1_650, 95, 2.57, 1.8),
                ],
            },
            {
                "email": "david@creator.demo",
                "name": "David Kim",
                "handle": "@davidbites",
                "bio": "Street food, home café recipes & crisp tabletop B-roll.",
                "niche": "Food & Beverage",
                "location": "Los Angeles, US",
                "languages": ["en", "ko"],
                "categories": ["Food & Drink", "Tabletop 4K", "Recipe Shorts"],
                "rate": 1400,
                "deals": 22,
                "rating": 4.92,
                "verified": True,
                "socials": [
                    (SocialPlatform.INSTAGRAM, "davidbites", 390_000, 145_000, 20_400, 530, 5.37, 4.7),
                    (SocialPlatform.YOUTUBE, "davidbites", 215_000, 88_000, 6_800, 410, 3.35, 3.9),
                    (SocialPlatform.FACEBOOK, "davidbiteskitchen", 140_000, 39_000, 3_600, 260, 2.76, 2.2),
                ],
            },
            {
                "email": "alex@creator.demo",
                "name": "Alex Novak",
                "handle": "@novakplays",
                "bio": "Esports highlights, RGB room tours & streaming hardware.",
                "niche": "Gaming & Setup",
                "location": "Cluj-Napoca, RO",
                "languages": ["en", "ro"],
                "categories": ["Gaming", "Room Tour", "Energy & Beverage"],
                "rate": 650,
                "deals": 7,
                "rating": 4.8,
                "verified": False,
                "socials": [
                    (SocialPlatform.TIKTOK, "novakplays", 165_000, 98_000, 13_200, 310, 8.19, 8.4),
                    (SocialPlatform.YOUTUBE, "novakplays", 74_000, 31_000, 2_400, 190, 3.50, 4.0),
                ],
            },
        ]

        partners: list[User] = []
        for p in partners_spec:
            u = User(email=p["email"], password_hash=pw_hash, role=SenderRole.PARTNER,
                     display_name=p["name"], handle_or_company=p["handle"], bio=p["bio"])
            s.add(u); s.commit(); s.refresh(u)
            partners.append(u)

            prof = PartnerProfile(
                user_id=u.id, niche=p["niche"], location=p["location"], languages=p["languages"],
                categories=p["categories"], rate_per_video_usd=p["rate"], completed_deals=p["deals"],
                rating=p["rating"], is_verified=p["verified"],
            )
            s.add(prof); s.commit()

            for plat, h, fol, views, likes, comms, eng, growth in p["socials"]:
                s.add(SocialAccount(
                    user_id=u.id, platform=plat, handle=f"@{h}", profile_url=profile_url_for(plat, h),
                    followers=fol, following=420 if plat != SocialPlatform.YOUTUBE else 0,
                    posts_count=185, avg_views=views, avg_likes=likes, avg_comments=comms,
                    engagement_rate=eng, growth_30d_pct=growth,
                    audience_demographics=_default_demographics(h), source="seeded",
                ))
            s.commit()
            recompute_partner_aggregates(s, u.id)

        # ---- 3. Campaigns ----
        c1 = Campaign(
            brand_id=brands[0].id,
            title="Summer Golden-Hour Refreshment 4K Integration",
            description="Looking for lifestyle, food & travel creators to integrate Pepsi cans or signage seamlessly into <=40s 4K clips.",
            brand_guidelines="Show Pepsi branding clearly in warm natural light. No alcohol or competitor soda brands.",
            niche="Lifestyle & Travel",
            budget_usd=1500,
            min_followers=100_000,
            target_platforms=["instagram", "tiktok", "youtube"],
            product_name="Pepsi Classic Can",
            status=CampaignStatus.OPEN,
        )
        c2 = Campaign(
            brand_id=brands[1].id,
            title="Desk Setup & Studio ANC Headphone Placement",
            description="Integrate TechNova Pro headphones or monitor wallpaper branding into 4K desk tour B-roll.",
            brand_guidelines="Clean desk aesthetic; no competing audio brand logos visible.",
            niche="Tech & Gadgets",
            budget_usd=2000,
            min_followers=150_000,
            target_platforms=["youtube", "instagram", "facebook"],
            product_name="TechNova Studio Pro",
            status=CampaignStatus.OPEN,
        )
        c3 = Campaign(
            brand_id=brands[2].id,
            title="Outdoor Run & Hydration Bottle Swap",
            description="Seamless AI bottle placement in outdoor running and workout reels.",
            brand_guidelines="Bright outdoor or gym lighting; family-friendly audio only.",
            niche="Fitness & Sport",
            budget_usd=1100,
            min_followers=80_000,
            target_platforms=["instagram", "tiktok"],
            product_name="Aura HydroFlask",
            status=CampaignStatus.OPEN,
        )
        s.add_all([c1, c2, c3]); s.commit()
        for c in (c1, c2, c3):
            s.refresh(c)

        # Link Project 11 ("4K Nature Test") if present so the demo has an active linked collaboration
        p11 = s.get(Project, 11)
        if p11 and p11.brand_id is None:
            p11.brand_id = brands[0].id
            p11.partner_id = partners[0].id
            p11.campaign_id = c1.id
            if not p11.brand_guidelines:
                p11.brand_guidelines = c1.brand_guidelines
            s.add(p11); s.commit()

        s.add(CollaborationProposal(
            campaign_id=c1.id, brand_id=brands[0].id, partner_id=partners[0].id,
            initiated_by=SenderRole.BRAND,
            pitch="Loved your 4K sunset reels — let's collaborate on our Golden-Hour campaign!",
            proposed_rate_usd=1350,
            status=ProposalStatus.ACCEPTED if p11 else ProposalStatus.PENDING,
            project_id=p11.id if p11 else None,
        ))
        s.add(CollaborationProposal(
            campaign_id=c2.id, brand_id=brands[1].id, partner_id=partners[1].id,
            initiated_by=SenderRole.PARTNER,
            pitch="Shooting a 4K60 minimal desk tour this week with clean tabletop & monitor shots ready for AI placement.",
            proposed_rate_usd=1800,
            status=ProposalStatus.PENDING,
        ))
        s.commit()
        _backfill_brand_profiles(s)
