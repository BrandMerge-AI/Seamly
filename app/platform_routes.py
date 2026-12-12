"""Marketplace & platform routes: Partners directory, Influencer social stats (Instagram, Facebook,
TikTok, YouTube), Brand campaigns, Collaboration proposals (auto-spawning video `Project`s), and
dashboard analytics.
"""
import asyncio
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlmodel import Field, Session, SQLModel, select

from .auth import current_user_optional, to_public
from .db import (BrandProfile, Campaign, CampaignStatus, CollaborationProposal, EditJob, Message,
                 PartnerProfile, Project, ProposalStatus, SenderRole, SocialAccount, SocialPlatform,
                 User, UserPublic, VideoVersion, _now, get_session)
from .social_stats import (fetch_social_stats, parse_social_input, profile_url_for,
                           recompute_partner_aggregates)

router = APIRouter()


# ---- Schemas ----
class PartnerCard(SQLModel):
    user: UserPublic
    profile: PartnerProfile
    socials: list[SocialAccount]


class PartnerDetail(PartnerCard):
    platform_followers: dict[str, int]
    projects_count: int
    approved_videos_count: int


class PartnerProfileUpdate(BaseModel):
    niche: str | None = None
    location: str | None = None
    languages: list[str] | None = None
    categories: list[str] | None = None
    rate_per_video_usd: int | None = Field(default=None, ge=0)


class BrandCard(SQLModel):
    user: UserPublic
    profile: BrandProfile
    open_campaigns_count: int = 0


class BrandDetail(BrandCard):
    open_campaigns: list[Campaign] = []
    total_projects_count: int = 0


class BrandProfileUpdate(BaseModel):
    company_name: str | None = None
    industry: str | None = None
    headquarters: str | None = None
    company_size: str | None = None
    default_brand_guidelines: str | None = None
    typical_budget_usd: int | None = Field(default=None, ge=0)
    target_niches: list[str] | None = None
    preferred_platforms: list[str] | None = None
    brand_logo_png_url: str | None = None
    social_links: dict | None = None


class SocialConnectBody(BaseModel):
    platform: SocialPlatform | None = Field(
        default=None, description="Optional when `handle` or `url` is a full profile link (auto-detected)"
    )
    handle: str = Field(default="", description="Profile URL or @handle, e.g. 'https://instagram.com/nasa/?igsh=...'")
    url: str = Field(default="", description="Alias for `handle` so frontend forms can send `{url: '...'}`")
    # Optional manual overrides (e.g. when importing verified creator insights screenshots/OAuth)
    followers: int | None = Field(default=None, ge=0)
    avg_views: int | None = Field(default=None, ge=0)
    engagement_rate: float | None = Field(default=None, ge=0)


class SocialBulkLinksBody(BaseModel):
    links: list[str] = Field(min_length=1, description="List of pasted profile URLs (IG, FB, TikTok, YouTube)")


class CampaignCreate(BaseModel):
    brand_id: int | None = Field(default=None, description="Optional when authenticated as a brand")
    title: str = Field(min_length=1)
    description: str = ""
    brand_guidelines: str = ""
    niche: str = "General"
    budget_usd: int = Field(default=1000, ge=0)
    min_followers: int = Field(default=0, ge=0)
    target_platforms: list[str] = ["instagram", "tiktok"]
    product_name: str = ""
    product_png_url: str | None = None
    placement_mode: Literal["surface_object", "flat_signage", "apparel_logo", "background_store"] = "surface_object"
    product_real_height_cm: float | None = Field(default=None, gt=0)


class CampaignOut(SQLModel):
    campaign: Campaign
    brand: UserPublic | None
    proposals_count: int


class CampaignStatusBody(BaseModel):
    status: CampaignStatus


class ProposalCreate(BaseModel):
    campaign_id: int | None = None
    brand_id: int | None = None
    partner_id: int | None = None
    initiated_by: SenderRole | None = None
    pitch: str = ""
    proposed_rate_usd: int = Field(default=500, ge=0)


class ProposalOut(SQLModel):
    proposal: CollaborationProposal
    brand: UserPublic | None
    partner: UserPublic | None
    campaign_title: str | None


class ProposalAcceptOut(SQLModel):
    proposal: CollaborationProposal
    project: Project


class AnalyticsOverview(SQLModel):
    total_partners: int
    total_brands: int
    total_creator_reach: int
    avg_partner_engagement_rate: float
    followers_by_platform: dict[str, int]
    open_campaigns: int
    pending_proposals: int
    total_projects: int
    approved_projects: int


def _require_partner(s: Session, user_id: int) -> tuple[User, PartnerProfile]:
    u = s.get(User, user_id)
    if not u or u.role != SenderRole.PARTNER:
        raise HTTPException(404, "partner not found")
    prof = s.exec(select(PartnerProfile).where(PartnerProfile.user_id == user_id)).first()
    if not prof:
        prof = PartnerProfile(user_id=user_id)
        s.add(prof); s.commit(); s.refresh(prof)
    return u, prof


def _require_owner(actor: User | None, owner_id: int):
    """Only the logged-in owner may change an account's data (anonymous edits were possible before 2026-12-13)."""
    if actor is None:
        raise HTTPException(401, "authentication required (pass Authorization: Bearer <token>)")
    if actor.id != owner_id:
        raise HTTPException(403, "cannot modify another user's profile")


def _require_party(actor: User | None, *user_ids: int | None):
    if actor is None:
        raise HTTPException(401, "authentication required (pass Authorization: Bearer <token>)")
    if actor.id not in user_ids:
        raise HTTPException(403, "only the brand or creator involved can do this")


def _require_brand(s: Session, user_id: int) -> tuple[User, BrandProfile]:
    u = s.get(User, user_id)
    if not u or u.role != SenderRole.BRAND:
        raise HTTPException(404, "brand company not found")
    bprof = s.exec(select(BrandProfile).where(BrandProfile.user_id == user_id)).first()
    if not bprof:
        bprof = BrandProfile(user_id=user_id, company_name=u.handle_or_company or u.display_name)
        s.add(bprof); s.commit(); s.refresh(bprof)
    return u, bprof


# ---- Brands / Companies ----
@router.get("/brands", response_model=list[BrandCard], tags=["brands"],
            summary="Search & filter brand companies by industry, budget, platform, or name")
def list_brands(
    q: str | None = Query(None, description="Search company name, industry, headquarters, or bio"),
    industry: str | None = None,
    platform: str | None = None,
    min_budget: int = Query(0, ge=0),
    verified_only: bool = False,
    s: Session = Depends(get_session),
):
    users = s.exec(select(User).where(User.role == SenderRole.BRAND).order_by(User.id)).all()
    profiles = {p.user_id: p for p in s.exec(select(BrandProfile)).all()}
    open_camps = s.exec(select(Campaign).where(Campaign.status == CampaignStatus.OPEN)).all()
    camp_counts: dict[int, int] = {}
    for c in open_camps:
        camp_counts[c.brand_id] = camp_counts.get(c.brand_id, 0) + 1

    needle = q.strip().lower() if q else None
    out: list[BrandCard] = []
    for u in users:
        bprof = profiles.get(u.id) or BrandProfile(user_id=u.id, company_name=u.handle_or_company or u.display_name)
        if verified_only and not bprof.is_verified:
            continue
        if bprof.typical_budget_usd < min_budget:
            continue
        if industry and industry.lower() not in bprof.industry.lower():
            continue
        if platform and platform.lower() not in [p.lower() for p in (bprof.preferred_platforms or [])]:
            continue
        if needle:
            hay = " ".join([u.display_name, bprof.company_name, bprof.industry, bprof.headquarters,
                            u.bio, " ".join(bprof.target_niches or [])]).lower()
            if needle not in hay:
                continue
        out.append(BrandCard(user=to_public(u), profile=bprof, open_campaigns_count=camp_counts.get(u.id, 0)))
    return out


@router.get("/brands/{user_id}", response_model=BrandDetail, tags=["brands"],
            summary="Full company/brand profile card + open campaigns & active collaborations")
def get_brand(user_id: int, s: Session = Depends(get_session)):
    u, bprof = _require_brand(s, user_id)
    camps = s.exec(select(Campaign).where(
        Campaign.brand_id == user_id, Campaign.status == CampaignStatus.OPEN
    ).order_by(Campaign.id.desc())).all()
    projs = s.exec(select(Project).where(Project.brand_id == user_id)).all()
    return BrandDetail(
        user=to_public(u), profile=bprof, open_campaigns_count=len(camps),
        open_campaigns=camps, total_projects_count=len(projs),
    )


@router.put("/brands/{user_id}/profile", response_model=BrandCard, tags=["brands"],
            summary="Update company industry, headquarters, size, standing brand guidelines, budget, or social links")
def update_brand_profile(user_id: int, body: BrandProfileUpdate,
                         actor: User | None = Depends(current_user_optional),
                         s: Session = Depends(get_session)):
    _require_owner(actor, user_id)
    u, bprof = _require_brand(s, user_id)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(bprof, k, v)
    bprof.updated_at = _now()
    s.add(bprof); s.commit(); s.refresh(bprof)
    camps_count = len(s.exec(select(Campaign).where(
        Campaign.brand_id == user_id, Campaign.status == CampaignStatus.OPEN
    )).all())
    return BrandCard(user=to_public(u), profile=bprof, open_campaigns_count=camps_count)


# ---- Users ----
@router.get("/users", response_model=list[UserPublic], tags=["users"],
            summary="List registered users (optionally filter by role='brand' or 'partner')")
def list_users(role: SenderRole | None = None, s: Session = Depends(get_session)):
    q = select(User).order_by(User.id)
    if role:
        q = q.where(User.role == role)
    return [to_public(u) for u in s.exec(q).all()]


@router.get("/users/{user_id}", response_model=UserPublic, tags=["users"])
def get_user(user_id: int, s: Session = Depends(get_session)):
    if not (u := s.get(User, user_id)):
        raise HTTPException(404, "user not found")
    return to_public(u)


# ---- Partners & Influencer Social Stats ----
@router.get("/partners", response_model=list[PartnerCard], tags=["partners"],
            summary="Search & filter content partners (influencers) by niche, platform, followers, engagement, rate")
def list_partners(
    q: str | None = Query(None, description="Search name, handle, bio, or niche"),
    niche: str | None = None,
    platform: SocialPlatform | None = None,
    min_followers: int = Query(0, ge=0),
    max_followers: int | None = Query(None, ge=0),
    min_engagement: float = Query(0.0, ge=0),
    max_rate_usd: int | None = Query(None, ge=0),
    verified_only: bool = False,
    sort_by: Literal["followers", "engagement", "rating", "rate_asc"] = "followers",
    s: Session = Depends(get_session),
):
    users = s.exec(select(User).where(User.role == SenderRole.PARTNER)).all()
    profiles = {p.user_id: p for p in s.exec(select(PartnerProfile)).all()}
    all_socials = s.exec(select(SocialAccount)).all()
    socials_by_user: dict[int, list[SocialAccount]] = {}
    for acc in all_socials:
        socials_by_user.setdefault(acc.user_id, []).append(acc)

    needle = q.strip().lower() if q else None
    cards: list[PartnerCard] = []
    for u in users:
        prof = profiles.get(u.id) or PartnerProfile(user_id=u.id)
        accs = socials_by_user.get(u.id, [])
        if verified_only and not prof.is_verified:
            continue
        if prof.total_followers < min_followers:
            continue
        if max_followers is not None and prof.total_followers > max_followers:
            continue
        if prof.avg_engagement_rate < min_engagement:
            continue
        if max_rate_usd is not None and prof.rate_per_video_usd > max_rate_usd:
            continue
        if niche and niche.lower() not in prof.niche.lower():
            continue
        if platform and not any(a.platform == platform for a in accs):
            continue
        if needle:
            hay = " ".join([u.display_name, u.handle_or_company, u.bio, prof.niche, prof.location,
                            " ".join(prof.categories or [])]).lower()
            if needle not in hay:
                continue
        cards.append(PartnerCard(user=to_public(u), profile=prof, socials=accs))

    key_fn = {
        "followers": lambda c: -c.profile.total_followers,
        "engagement": lambda c: -c.profile.avg_engagement_rate,
        "rating": lambda c: (-c.profile.rating, -c.profile.total_followers),
        "rate_asc": lambda c: c.profile.rate_per_video_usd,
    }[sort_by]
    cards.sort(key=key_fn)
    return cards


@router.get("/partners/{user_id}", response_model=PartnerDetail, tags=["partners"],
            summary="Full influencer profile card + cross-platform Instagram/Facebook/TikTok/YouTube stats")
def get_partner(user_id: int, s: Session = Depends(get_session)):
    u, prof = _require_partner(s, user_id)
    accs = s.exec(select(SocialAccount).where(SocialAccount.user_id == user_id)).all()
    breakdown: dict[str, int] = {}
    for a in accs:
        breakdown[a.platform.value] = breakdown.get(a.platform.value, 0) + a.followers
    projs = s.exec(select(Project).where(Project.partner_id == user_id)).all()
    proj_ids = [p.id for p in projs if p.id is not None]
    approved = 0
    if proj_ids:
        approved = len(s.exec(select(VideoVersion).where(
            VideoVersion.project_id.in_(proj_ids), VideoVersion.is_approved == True  # noqa: E712
        )).all())
    return PartnerDetail(
        user=to_public(u), profile=prof, socials=accs, platform_followers=breakdown,
        projects_count=len(projs), approved_videos_count=approved,
    )


@router.put("/partners/{user_id}/profile", response_model=PartnerCard, tags=["partners"],
            summary="Update partner niche, location, categories, languages, or rate")
def update_partner_profile(user_id: int, body: PartnerProfileUpdate,
                           actor: User | None = Depends(current_user_optional),
                           s: Session = Depends(get_session)):
    _require_owner(actor, user_id)
    u, prof = _require_partner(s, user_id)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(prof, k, v)
    prof.updated_at = _now()
    s.add(prof); s.commit(); s.refresh(prof)
    accs = s.exec(select(SocialAccount).where(SocialAccount.user_id == user_id)).all()
    return PartnerCard(user=to_public(u), profile=prof, socials=accs)


@router.get("/socials/preview", tags=["partners"],
            summary="Preview stats for any pasted profile URL or @handle (platform auto-detected from URLs)")
async def preview_social_stats(
    handle: str = Query("", description="Full profile URL or @handle"),
    url: str = Query("", description="Alias for `handle`"),
    platform: SocialPlatform | None = None,
):
    raw = (handle or url).strip()
    if not raw:
        raise HTTPException(422, "handle or url query parameter is required")
    try:
        return await fetch_social_stats(platform, raw)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


async def _upsert_social(s: Session, user_id: int, raw_input: str, platform: SocialPlatform | None = None,
                         followers: int | None = None, avg_views: int | None = None,
                         engagement_rate: float | None = None):
    resolved_plat, clean = parse_social_input(raw_input, platform)
    if not resolved_plat:
        raise HTTPException(422, f"could not detect platform from '{raw_input}'; pass a full profile URL or platform")
    if not clean:
        raise HTTPException(422, "valid profile URL or handle required")

    stats = await fetch_social_stats(resolved_plat, raw_input)
    if followers is not None:
        stats["followers"] = followers
        stats["source"] = "manual_verified"
    if avg_views is not None:
        stats["avg_views"] = avg_views
    if engagement_rate is not None:
        stats["engagement_rate"] = engagement_rate

    existing = s.exec(select(SocialAccount).where(
        SocialAccount.user_id == user_id, SocialAccount.platform == resolved_plat
    )).first()
    if existing:
        for k, v in stats.items():
            setattr(existing, k, v)
        existing.last_synced_at = _now()
        s.add(existing)
    else:
        s.add(SocialAccount(user_id=user_id, **stats))


@router.post("/partners/{user_id}/socials", response_model=PartnerCard, tags=["partners"],
             summary="Connect or re-sync a partner's Instagram / Facebook / TikTok / YouTube link or @handle")
async def connect_or_sync_social(user_id: int, body: SocialConnectBody,
                                 actor: User | None = Depends(current_user_optional),
                                 s: Session = Depends(get_session)):
    _require_owner(actor, user_id)
    u, _ = _require_partner(s, user_id)
    raw = (body.url or body.handle).strip()
    await _upsert_social(s, user_id, raw, body.platform, body.followers, body.avg_views, body.engagement_rate)
    s.commit()
    prof = recompute_partner_aggregates(s, user_id)
    accs = s.exec(select(SocialAccount).where(SocialAccount.user_id == user_id)).all()
    return PartnerCard(user=to_public(u), profile=prof, socials=accs)


@router.post("/partners/{user_id}/socials/links", response_model=PartnerCard, tags=["partners"],
             summary="Paste multiple account links at once (fetches Instagram, Facebook, TikTok, YouTube concurrently)")
async def connect_social_links_bulk(user_id: int, body: SocialBulkLinksBody,
                                    actor: User | None = Depends(current_user_optional),
                                    s: Session = Depends(get_session)):
    _require_owner(actor, user_id)
    u, _ = _require_partner(s, user_id)
    links = [lnk.strip() for lnk in body.links if lnk.strip()]
    parsed = [parse_social_input(lnk) for lnk in links]
    for lnk, (plat, clean) in zip(links, parsed):
        if not plat or not clean:
            raise HTTPException(422, f"could not parse platform and handle from '{lnk}'")
    results = await asyncio.gather(*(fetch_social_stats(plat, lnk) for lnk, (plat, _) in zip(links, parsed)))
    for stats in results:
        existing = s.exec(select(SocialAccount).where(
            SocialAccount.user_id == user_id, SocialAccount.platform == stats["platform"]
        )).first()
        if existing:
            for k, v in stats.items():
                setattr(existing, k, v)
            existing.last_synced_at = _now()
            s.add(existing)
        else:
            s.add(SocialAccount(user_id=user_id, **stats))
    s.commit()
    prof = recompute_partner_aggregates(s, user_id)
    accs = s.exec(select(SocialAccount).where(SocialAccount.user_id == user_id)).all()
    return PartnerCard(user=to_public(u), profile=prof, socials=accs)


@router.post("/partners/{user_id}/socials/refresh", response_model=PartnerCard, tags=["partners"],
             summary="Refresh stats across all connected social platforms for a partner")
async def refresh_all_socials(user_id: int, actor: User | None = Depends(current_user_optional),
                              s: Session = Depends(get_session)):
    _require_owner(actor, user_id)
    u, _ = _require_partner(s, user_id)
    accs = s.exec(select(SocialAccount).where(SocialAccount.user_id == user_id)).all()
    for acc in accs:
        fresh = await fetch_social_stats(acc.platform, acc.handle)
        for k, v in fresh.items():
            setattr(acc, k, v)
        acc.last_synced_at = _now()
        s.add(acc)
    s.commit()
    prof = recompute_partner_aggregates(s, user_id)
    accs = s.exec(select(SocialAccount).where(SocialAccount.user_id == user_id)).all()
    return PartnerCard(user=to_public(u), profile=prof, socials=accs)


@router.delete("/partners/{user_id}/socials/{account_id}", response_model=PartnerCard, tags=["partners"],
               summary="Unlink a social account and recalculate partner totals")
def delete_social(user_id: int, account_id: int, actor: User | None = Depends(current_user_optional),
                  s: Session = Depends(get_session)):
    _require_owner(actor, user_id)
    u, _ = _require_partner(s, user_id)
    acc = s.get(SocialAccount, account_id)
    if not acc or acc.user_id != user_id:
        raise HTTPException(404, "social account not found")
    s.delete(acc); s.commit()
    prof = recompute_partner_aggregates(s, user_id)
    accs = s.exec(select(SocialAccount).where(SocialAccount.user_id == user_id)).all()
    return PartnerCard(user=to_public(u), profile=prof, socials=accs)


# ---- Campaigns & Collaboration Proposals ----
@router.get("/campaigns", response_model=list[CampaignOut], tags=["campaigns"],
            summary="List brand collaboration campaigns with filters")
def list_campaigns(
    niche: str | None = None,
    platform: str | None = None,
    min_budget: int = Query(0, ge=0),
    brand_id: int | None = None,
    status: CampaignStatus | None = CampaignStatus.OPEN,
    s: Session = Depends(get_session),
):
    q = select(Campaign).order_by(Campaign.id.desc())
    if status:
        q = q.where(Campaign.status == status)
    if brand_id:
        q = q.where(Campaign.brand_id == brand_id)
    if min_budget:
        q = q.where(Campaign.budget_usd >= min_budget)

    out: list[CampaignOut] = []
    for c in s.exec(q).all():
        if niche and niche.lower() not in c.niche.lower():
            continue
        if platform and platform.lower() not in [p.lower() for p in (c.target_platforms or [])]:
            continue
        brand = s.get(User, c.brand_id)
        pcount = len(s.exec(select(CollaborationProposal).where(CollaborationProposal.campaign_id == c.id)).all())
        out.append(CampaignOut(campaign=c, brand=to_public(brand) if brand else None, proposals_count=pcount))
    return out


@router.post("/campaigns", response_model=CampaignOut, status_code=201, tags=["campaigns"],
             summary="Create a new brand collaboration campaign")
def create_campaign(body: CampaignCreate, actor: User | None = Depends(current_user_optional),
                    s: Session = Depends(get_session)):
    bid = body.brand_id or (actor.id if actor and actor.role == SenderRole.BRAND else None)
    if not bid:
        raise HTTPException(422, "brand_id required (or authenticate as a brand user)")
    _require_owner(actor, bid)
    brand = s.get(User, bid)
    if not brand or brand.role != SenderRole.BRAND:
        raise HTTPException(404, "brand user not found")

    data = body.model_dump(exclude={"brand_id"})
    if not data.get("brand_guidelines"):
        bprof = s.exec(select(BrandProfile).where(BrandProfile.user_id == bid)).first()
        if bprof and bprof.default_brand_guidelines:
            data["brand_guidelines"] = bprof.default_brand_guidelines
    c = Campaign(brand_id=bid, **data)
    s.add(c); s.commit(); s.refresh(c)
    return CampaignOut(campaign=c, brand=to_public(brand), proposals_count=0)


@router.get("/campaigns/{campaign_id}", tags=["campaigns"], summary="Campaign detail + submitted proposals")
def get_campaign(campaign_id: int, s: Session = Depends(get_session)):
    if not (c := s.get(Campaign, campaign_id)):
        raise HTTPException(404, "campaign not found")
    brand = s.get(User, c.brand_id)
    props = s.exec(select(CollaborationProposal).where(CollaborationProposal.campaign_id == campaign_id)
                   .order_by(CollaborationProposal.id.desc())).all()
    return {
        "campaign": c,
        "brand": to_public(brand) if brand else None,
        "proposals": [
            ProposalOut(
                proposal=p,
                brand=to_public(brand) if brand else None,
                partner=to_public(pt) if (pt := s.get(User, p.partner_id)) else None,
                campaign_title=c.title,
            )
            for p in props
        ],
    }


@router.patch("/campaigns/{campaign_id}/status", response_model=Campaign, tags=["campaigns"])
def set_campaign_status(campaign_id: int, body: CampaignStatusBody,
                        actor: User | None = Depends(current_user_optional), s: Session = Depends(get_session)):
    if not (c := s.get(Campaign, campaign_id)):
        raise HTTPException(404, "campaign not found")
    _require_owner(actor, c.brand_id)
    c.status = body.status
    s.add(c); s.commit(); s.refresh(c)
    return c


@router.get("/proposals", response_model=list[ProposalOut], tags=["campaigns"],
            summary="List collaboration proposals / invites (filter by user_id, brand_id, partner_id, status)")
def list_proposals(
    user_id: int | None = None,
    brand_id: int | None = None,
    partner_id: int | None = None,
    campaign_id: int | None = None,
    status: ProposalStatus | None = None,
    actor: User | None = Depends(current_user_optional),
    s: Session = Depends(get_session),
):
    q = select(CollaborationProposal).order_by(CollaborationProposal.id.desc())
    uid = user_id or (actor.id if actor and not any((brand_id, partner_id, campaign_id)) else None)
    if uid:
        q = q.where((CollaborationProposal.brand_id == uid) | (CollaborationProposal.partner_id == uid))
    if brand_id:
        q = q.where(CollaborationProposal.brand_id == brand_id)
    if partner_id:
        q = q.where(CollaborationProposal.partner_id == partner_id)
    if campaign_id:
        q = q.where(CollaborationProposal.campaign_id == campaign_id)
    if status:
        q = q.where(CollaborationProposal.status == status)

    out: list[ProposalOut] = []
    for p in s.exec(q).all():
        b = s.get(User, p.brand_id)
        pt = s.get(User, p.partner_id)
        camp = s.get(Campaign, p.campaign_id) if p.campaign_id else None
        out.append(ProposalOut(
            proposal=p,
            brand=to_public(b) if b else None,
            partner=to_public(pt) if pt else None,
            campaign_title=camp.title if camp else None,
        ))
    return out


@router.post("/proposals", response_model=ProposalOut, status_code=201, tags=["campaigns"],
             summary="Apply to a brand campaign (as partner) or send a direct collaboration invite (as brand)")
def create_proposal(body: ProposalCreate, actor: User | None = Depends(current_user_optional),
                    s: Session = Depends(get_session)):
    camp = s.get(Campaign, body.campaign_id) if body.campaign_id else None
    if body.campaign_id and not camp:
        raise HTTPException(404, "campaign not found")

    bid = body.brand_id or (camp.brand_id if camp else None) or (
        actor.id if actor and actor.role == SenderRole.BRAND else None
    )
    pid = body.partner_id or (actor.id if actor and actor.role == SenderRole.PARTNER else None)
    if not bid or not pid:
        raise HTTPException(422, "brand_id and partner_id are required")
    _require_party(actor, bid, pid)

    brand, partner = s.get(User, bid), s.get(User, pid)
    if not brand or brand.role != SenderRole.BRAND:
        raise HTTPException(404, "brand user not found")
    if not partner or partner.role != SenderRole.PARTNER:
        raise HTTPException(404, "partner user not found")

    init_role = actor.role
    p = CollaborationProposal(
        campaign_id=body.campaign_id, brand_id=bid, partner_id=pid,
        initiated_by=init_role, pitch=body.pitch, proposed_rate_usd=body.proposed_rate_usd,
    )
    s.add(p); s.commit(); s.refresh(p)
    return ProposalOut(proposal=p, brand=to_public(brand), partner=to_public(partner),
                       campaign_title=camp.title if camp else None)


@router.post("/proposals/{proposal_id}/accept", response_model=ProposalAcceptOut, tags=["campaigns"],
             summary="Accept a proposal/invite and automatically create its linked AI Video Project")
def accept_proposal(proposal_id: int, actor: User | None = Depends(current_user_optional),
                    s: Session = Depends(get_session)):
    if not (p := s.get(CollaborationProposal, proposal_id)):
        raise HTTPException(404, "proposal not found")
    _require_party(actor, p.brand_id, p.partner_id)
    if actor.role == p.initiated_by:
        raise HTTPException(403, "the other side accepts a proposal")
    if p.project_id and (existing := s.get(Project, p.project_id)):
        p.status = ProposalStatus.ACCEPTED
        s.add(p); s.commit(); s.refresh(p)
        return ProposalAcceptOut(proposal=p, project=existing)

    brand = s.get(User, p.brand_id)
    partner = s.get(User, p.partner_id)
    camp = s.get(Campaign, p.campaign_id) if p.campaign_id else None
    title = (f"{camp.title} — {partner.display_name}" if camp and partner
             else f"{brand.display_name if brand else 'Brand'} x {partner.display_name if partner else 'Partner'}")
    guidelines = camp.brand_guidelines if camp else ""

    proj = Project(title=title, brand_guidelines=guidelines,
                   brand_id=p.brand_id, partner_id=p.partner_id, campaign_id=p.campaign_id)
    s.add(proj); s.commit(); s.refresh(proj)

    s.add(Message(
        project_id=proj.id,
        sender_role=SenderRole.BRAND,
        sender_user_id=p.brand_id,
        content=f"Collaboration started (${p.proposed_rate_usd}). Upload your source video (any length, up to 4K) to begin AI review.",
    ))
    p.status = ProposalStatus.ACCEPTED
    p.project_id = proj.id
    s.add(p); s.commit(); s.refresh(p); s.refresh(proj)
    return ProposalAcceptOut(proposal=p, project=proj)


@router.post("/proposals/{proposal_id}/decline", response_model=CollaborationProposal, tags=["campaigns"])
def decline_proposal(proposal_id: int, actor: User | None = Depends(current_user_optional),
                     s: Session = Depends(get_session)):
    if not (p := s.get(CollaborationProposal, proposal_id)):
        raise HTTPException(404, "proposal not found")
    _require_party(actor, p.brand_id, p.partner_id)
    p.status = ProposalStatus.DECLINED
    s.add(p); s.commit(); s.refresh(p)
    return p


# ---- Analytics Overview ----
@router.get("/analytics/overview", response_model=AnalyticsOverview, tags=["analytics"],
            summary="KPI summary cards for the platform / brand / creator dashboard")
def analytics_overview(user_id: int | None = None, s: Session = Depends(get_session)):
    partners = s.exec(select(PartnerProfile)).all()
    brands_count = len(s.exec(select(User).where(User.role == SenderRole.BRAND)).all())
    socials = s.exec(select(SocialAccount)).all()
    by_plat: dict[str, int] = {p.value: 0 for p in SocialPlatform}
    for a in socials:
        by_plat[a.platform.value] = by_plat.get(a.platform.value, 0) + a.followers

    total_reach = sum(p.total_followers for p in partners)
    avg_eng = round(sum(p.avg_engagement_rate for p in partners) / max(1, len(partners)), 2)

    proj_q = select(Project)
    prop_q = select(CollaborationProposal).where(CollaborationProposal.status == ProposalStatus.PENDING)
    camp_q = select(Campaign).where(Campaign.status == CampaignStatus.OPEN)
    if user_id:
        proj_q = proj_q.where((Project.brand_id == user_id) | (Project.partner_id == user_id))
        prop_q = prop_q.where((CollaborationProposal.brand_id == user_id) | (CollaborationProposal.partner_id == user_id))

    projs = s.exec(proj_q).all()
    proj_ids = [p.id for p in projs if p.id is not None]
    approved_pids = set()
    if proj_ids:
        for v in s.exec(select(VideoVersion).where(
            VideoVersion.project_id.in_(proj_ids), VideoVersion.is_approved == True  # noqa: E712
        )).all():
            approved_pids.add(v.project_id)

    return AnalyticsOverview(
        total_partners=len(partners),
        total_brands=brands_count,
        total_creator_reach=total_reach,
        avg_partner_engagement_rate=avg_eng,
        followers_by_platform=by_plat,
        open_campaigns=len(s.exec(camp_q).all()),
        pending_proposals=len(s.exec(prop_q).all()),
        total_projects=len(projs),
        approved_projects=len(approved_pids),
    )
