"""Authentication, password hashing (PBKDF2-HMAC-SHA256), and RFC-7519 HS256 JWT tokens.

Uses Python stdlib crypto only (zero C-extension / passlib compatibility issues on Windows) while
emitting standard 3-part HS256 JWTs that frontend libraries (`jwt-decode`) and Swagger's Authorize
padlock (`/auth/token`) understand natively.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

from dotenv import load_dotenv
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel
from sqlmodel import Field, Session, SQLModel, select

from .db import BrandProfile, PartnerProfile, SenderRole, SocialAccount, User, UserPublic, _now, get_session

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
_SECRET_FILE = Path(__file__).resolve().parents[1] / ".seamly_secret"  # git-ignored; created on first start


def _secret() -> bytes:
    """Token signing key: SEAMLY_SECRET_KEY, else a random key kept on this machine (never a value from the repo)."""
    if env := os.environ.get("SEAMLY_SECRET_KEY", "").strip():
        return env.encode("utf-8")
    if not _SECRET_FILE.exists():
        _SECRET_FILE.write_text(secrets.token_urlsafe(48), "ascii")
    return _SECRET_FILE.read_text("ascii").strip().encode("ascii")


SECRET_KEY = _secret()
TOKEN_TTL_SEC = 60 * 60 * 24 * 7  # 7 days
PBKDF2_ITERS = 200_000

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token", auto_error=False)
router = APIRouter(prefix="/auth", tags=["auth"])


# ---- Crypto helpers ----
def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), PBKDF2_ITERS)
    return f"pbkdf2_sha256${PBKDF2_ITERS}${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt, hex_hash = stored.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), int(iters))
        return hmac.compare_digest(dk.hex(), hex_hash)
    except Exception:
        return False


def create_access_token(user: User, ttl_sec: int = TOKEN_TTL_SEC) -> str:
    now = int(time.time())
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64url_encode(json.dumps({
        "sub": str(user.id),
        "email": user.email,
        "role": user.role.value,
        "name": user.display_name,
        "iat": now,
        "exp": now + ttl_sec,
    }, separators=(",", ":")).encode())
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = _b64url_encode(hmac.new(SECRET_KEY, signing_input, hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"


def decode_access_token(token: str) -> dict:
    try:
        header_b64, payload_b64, sig_b64 = token.split(".")
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected = hmac.new(SECRET_KEY, signing_input, hashlib.sha256).digest()
        if not hmac.compare_digest(_b64url_decode(sig_b64), expected):
            raise ValueError("bad signature")
        payload = json.loads(_b64url_decode(payload_b64))
        if int(payload.get("exp", 0)) < int(time.time()):
            raise ValueError("token expired")
        return payload
    except Exception as e:
        raise HTTPException(401, f"invalid or expired token: {e}") from e


# ---- FastAPI dependencies ----
def current_user_optional(token: str | None = Depends(oauth2_scheme),
                          s: Session = Depends(get_session)) -> User | None:
    if not token:
        return None
    payload = decode_access_token(token)
    return s.get(User, int(payload["sub"]))


def current_user_required(user: User | None = Depends(current_user_optional)) -> User:
    if not user:
        raise HTTPException(401, "authentication required (pass Authorization: Bearer <token>)")
    return user


def to_public(user: User, self_view: bool = False) -> UserPublic:
    """Public view of a user; the email is only included for the account owner (`self_view`)."""
    pub = UserPublic.model_validate(user)
    pub.unclaimed = user.password_hash == "!unclaimed"
    if not self_view:
        pub.email = ""
    return pub


# ---- Login throttling ----
# shortcut: in-memory, per process; enough for one server laptop, move to the DB/Redis if the API ever scales out
MAX_FAILURES, FAILURE_WINDOW_SEC = 5, 15 * 60
_failures: dict[str, list[float]] = {}


def _check_throttle(email: str) -> None:
    now = time.time()
    recent = [t for t in _failures.get(email, []) if now - t < FAILURE_WINDOW_SEC]
    _failures[email] = recent
    if len(recent) >= MAX_FAILURES:
        raise HTTPException(429, "too many failed logins; try again in 15 minutes")


def _authenticate(s: Session, email: str, password: str, upgrade_to: str | None = None) -> User:
    """Check a login. `upgrade_to`: the browser's password-derived login key; an account created before the browser
    started deriving it (stored hash of the raw password) is moved over to it on its first successful login."""
    email = email.strip().lower()
    _check_throttle(email)
    user = s.exec(select(User).where(User.email == email)).first()
    if not user or not verify_password(password, user.password_hash):
        _failures.setdefault(email, []).append(time.time())
        raise HTTPException(401, "invalid email or password")
    _failures.pop(email, None)
    if upgrade_to:
        user.password_hash = hash_password(upgrade_to)
        s.add(user); s.commit(); s.refresh(user)
    return user


# ---- Request / Response schemas ----
class RegisterBody(BaseModel):
    email: str = Field(min_length=3)
    password: str = Field(min_length=6)
    role: SenderRole
    display_name: str = Field(min_length=1)
    handle_or_company: str = ""
    avatar_url: str = ""
    bio: str = ""
    website: str = ""
    # Optional initial partner profile fields when role == "partner"
    niche: str = "Lifestyle & Content"
    location: str = ""
    rate_per_video_usd: int = Field(default=500, ge=0)
    # Optional initial company/brand profile fields when role == "brand"
    industry: str = "Consumer Brand"
    headquarters: str = ""
    company_size: str = "11-50"
    default_brand_guidelines: str = ""
    typical_budget_usd: int = Field(default=1000, ge=0)


class LoginBody(BaseModel):
    email: str
    password: str
    upgrade_to: str | None = Field(default=None, min_length=20,
                                   description="one-time move of an old account to the browser-derived login key")


class KeysBody(BaseModel):
    public_key: str = Field(min_length=40, max_length=1000)
    encrypted_private_key: str = Field(min_length=40, max_length=4000)


class AuthResponse(SQLModel):
    access_token: str
    token_type: str = "bearer"
    user: UserPublic


class MeResponse(SQLModel):
    user: UserPublic
    encrypted_private_key: str = Field(default="", description="your own wrapped chat key (only the browser can open it)")
    partner_profile: PartnerProfile | None = None
    brand_profile: BrandProfile | None = None
    socials: list[SocialAccount] = []


class UpdateMeBody(BaseModel):
    display_name: str | None = None
    handle_or_company: str | None = None
    avatar_url: str | None = None
    bio: str | None = None
    website: str | None = None
    # Partner fields
    niche: str | None = None
    location: str | None = None
    rate_per_video_usd: int | None = Field(default=None, ge=0)
    # Company / Brand fields
    company_name: str | None = None
    industry: str | None = None
    headquarters: str | None = None
    company_size: str | None = None
    default_brand_guidelines: str | None = None
    typical_budget_usd: int | None = Field(default=None, ge=0)


class DemoAccountInfo(BaseModel):
    id: int
    email: str
    demo_password: str
    role: SenderRole
    display_name: str
    handle_or_company: str


# ---- Routes ----
@router.post("/register", response_model=AuthResponse, status_code=201,
             summary="Register a new brand or content-partner account")
def register(body: RegisterBody, s: Session = Depends(get_session)):
    email = body.email.strip().lower()
    if "@" not in email:
        raise HTTPException(422, "valid email required")
    if s.exec(select(User).where(User.email == email)).first():
        raise HTTPException(409, "an account with this email already exists")

    user = User(
        email=email,
        password_hash=hash_password(body.password),
        role=body.role,
        display_name=body.display_name.strip(),
        handle_or_company=body.handle_or_company.strip() or (
            f"@{body.display_name.lower().replace(' ', '')}" if body.role == SenderRole.PARTNER else body.display_name.strip()
        ),
        avatar_url=body.avatar_url,
        bio=body.bio,
        website=body.website,
    )
    s.add(user); s.commit(); s.refresh(user)

    if user.role == SenderRole.PARTNER:
        prof = PartnerProfile(
            user_id=user.id,
            niche=body.niche,
            location=body.location,
            rate_per_video_usd=body.rate_per_video_usd,
        )
        s.add(prof); s.commit()
    else:
        bprof = BrandProfile(
            user_id=user.id,
            company_name=user.handle_or_company or user.display_name,
            industry=body.industry,
            headquarters=body.headquarters or body.location,
            company_size=body.company_size,
            default_brand_guidelines=body.default_brand_guidelines,
            typical_budget_usd=body.typical_budget_usd,
        )
        s.add(bprof); s.commit()

    return AuthResponse(access_token=create_access_token(user), user=to_public(user, self_view=True))


@router.post("/login", response_model=AuthResponse, summary="Log in with JSON {email, password}",
             description="The website sends a key derived from the password in the browser, never the password. "
                         "5 failed attempts lock the email for 15 minutes.")
def login(body: LoginBody, s: Session = Depends(get_session)):
    user = _authenticate(s, body.email, body.password, body.upgrade_to)
    return AuthResponse(access_token=create_access_token(user), user=to_public(user, self_view=True))


@router.post("/token", response_model=AuthResponse,
             summary="OAuth2 form login (powers Swagger UI's Authorize button; username = email)")
def login_oauth2(form: OAuth2PasswordRequestForm = Depends(), s: Session = Depends(get_session)):
    user = _authenticate(s, form.username, form.password)
    return AuthResponse(access_token=create_access_token(user), user=to_public(user, self_view=True))


@router.get("/me", response_model=MeResponse, summary="Current authenticated user + partner/brand profile")
def get_me(user: User = Depends(current_user_required), s: Session = Depends(get_session)):
    prof = s.exec(select(PartnerProfile).where(PartnerProfile.user_id == user.id)).first()
    bprof = s.exec(select(BrandProfile).where(BrandProfile.user_id == user.id)).first()
    socials = s.exec(select(SocialAccount).where(SocialAccount.user_id == user.id)).all()
    return MeResponse(user=to_public(user, self_view=True), encrypted_private_key=user.encrypted_private_key,
                      partner_profile=prof, brand_profile=bprof, socials=socials)


@router.put("/keys", response_model=MeResponse, summary="Store your chat encryption keys (made in the browser)",
            description="Set once. Re-sending the same public key (re-wrapped private key) is allowed; replacing it "
                        "is refused, because messages encrypted to the old key would become unreadable.")
def set_keys(body: KeysBody, user: User = Depends(current_user_required), s: Session = Depends(get_session)):
    if user.public_key and user.public_key != body.public_key:
        raise HTTPException(409, "encryption keys already set for this account")
    user.public_key, user.encrypted_private_key = body.public_key, body.encrypted_private_key
    s.add(user); s.commit(); s.refresh(user)
    return get_me(user, s)


@router.patch("/me", response_model=MeResponse, summary="Update current user's profile fields")
def update_me(body: UpdateMeBody, user: User = Depends(current_user_required), s: Session = Depends(get_session)):
    for field in ("display_name", "handle_or_company", "avatar_url", "bio", "website"):
        if (val := getattr(body, field)) is not None:
            setattr(user, field, val)
    s.add(user)

    prof = s.exec(select(PartnerProfile).where(PartnerProfile.user_id == user.id)).first()
    if prof:
        for field in ("niche", "location", "rate_per_video_usd"):
            if (val := getattr(body, field)) is not None:
                setattr(prof, field, val)
        prof.updated_at = _now()
        s.add(prof)

    bprof = s.exec(select(BrandProfile).where(BrandProfile.user_id == user.id)).first()
    if bprof:
        for field in ("company_name", "industry", "headquarters", "company_size",
                      "default_brand_guidelines", "typical_budget_usd"):
            if (val := getattr(body, field)) is not None:
                setattr(bprof, field, val)
        bprof.updated_at = _now()
        s.add(bprof)

    s.commit(); s.refresh(user)
    if prof:
        s.refresh(prof)
    if bprof:
        s.refresh(bprof)
    socials = s.exec(select(SocialAccount).where(SocialAccount.user_id == user.id)).all()
    return MeResponse(user=to_public(user, self_view=True), encrypted_private_key=user.encrypted_private_key,
                      partner_profile=prof, brand_profile=bprof, socials=socials)


@router.get("/demo-accounts", response_model=list[DemoAccountInfo],
            summary="Pre-seeded Brand & Partner accounts for 1-click frontend demo login")
def list_demo_accounts(s: Session = Depends(get_session)):
    users = s.exec(select(User).where(User.email.like("%.demo")).order_by(User.id)).all()
    return [DemoAccountInfo(id=u.id, email=u.email, demo_password="seamly123", role=u.role,
                            display_name=u.display_name, handle_or_company=u.handle_or_company)
            for u in users]
