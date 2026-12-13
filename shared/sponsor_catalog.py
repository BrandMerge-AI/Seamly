"""
Festival, Location & Demographic Audience-Targeting Sponsor Engine
==================================================================

Supports the hackathon pitch:
1. Pre-filmed creator/festival videos with "nothing there" can dynamically receive
   new sponsors on demand.
2. Festival / multi-stage targeting:
   - Female-dominant stage (e.g. female_ratio >= 0.62 or beauty/fashion tags)
     -> Selects beauty/fashion activation (e.g. Victoria's Secret / Glam Beauty
        pop-up store in background + cosmetic product inclusion).
   - Male-dominant stage (e.g. male_ratio >= 0.62 or gaming/esports tags)
     -> Selects gaming brand activation (e.g. ROG / Razer Gaming pop-up store in
        background + illuminated gaming hardware).
   - Creator desk / podcast / vlog -> Beverage can on desk or brand logo on shirt.
3. Custom UI sponsors: Brands can register new products/logos dynamically via REST.
"""

from __future__ import annotations

import re

import dataclasses
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

from shared.schemas import AudienceContext, SponsorAsset


class SponsorCatalog:
    def __init__(self, assets_dir: Path):
        self.assets_dir = assets_dir
        self.assets_dir.mkdir(parents=True, exist_ok=True)
        self._sponsors: Dict[str, SponsorAsset] = {}
        self._seed_default_hackathon_sponsors()

    def _seed_default_hackathon_sponsors(self) -> None:
        """Create built-in demo brand reference PNGs & targeting profiles."""
        # 1. Female-Dominant Festival Stage -> Victoria's Secret / Glam Beauty Pop-Up Store
        vs_img = self._render_badge_png(
            filename="victoria_secret_glam_store.png",
            bg=(245, 196, 214),
            accent=(168, 24, 88),
            title="VICTORIA'S",
            subtitle="SECRET POP-UP",
        )
        self.register(
            SponsorAsset(
                sponsor_id="vs_festival_popup",
                brand_name="Victoria's Secret & Beauty Lounge",
                campaign_title="Festival Glam Pop-Up Storefront & Makeup Bar",
                category="beauty_fashion",
                placement_mode="background_store",
                prefer_pipeline="wan21_vace_3d",
                default_prompt=(
                    "A chic, illuminated blush-pink and gold Victoria's Secret beauty & makeup pop-up "
                    "boutique storefront seamlessly integrated into the festival background, soft warm "
                    "architectural lighting, sleek cosmetic displays, natural atmospheric perspective "
                    "and crowd occlusion, photorealistic 4k."
                ),
                grounding_target_hint="background festival tent, stage backdrop, or building facade",
                target_segments=["female_dominant"],
                interest_tags=["beauty", "makeup", "fashion", "pop", "festival", "lifestyle"],
                reference_image_path=str(vs_img),
            )
        )

        # 2. Male-Dominant Festival Stage -> Republic of Gamers / Pro Gaming Arena Store
        gaming_img = self._render_badge_png(
            filename="nexus_gaming_store.png",
            bg=(18, 22, 34),
            accent=(0, 230, 180),
            title="NEXUS PRO",
            subtitle="GAMING STORE",
        )
        self.register(
            SponsorAsset(
                sponsor_id="nexus_gaming_store",
                brand_name="Nexus Pro Gaming & Esports Store",
                campaign_title="Festival RGB Gaming Pop-Up Booth",
                category="gaming_tech",
                placement_mode="background_store",
                prefer_pipeline="wan21_vace_3d",
                default_prompt=(
                    "A sleek futuristic dark-metal gaming brand pop-up store booth in the background "
                    "with subtle cyan and magenta RGB edge lighting, esports monitors, and illuminated "
                    "NEXUS GAMING signage blended naturally into the festival venue perspective and "
                    "ambient lighting, photorealistic 4k."
                ),
                grounding_target_hint="background festival tent, stage backdrop, or building wall",
                target_segments=["male_dominant"],
                interest_tags=["gaming", "esports", "tech", "edm", "hardware", "festival"],
                reference_image_path=str(gaming_img),
            )
        )

        # 3. Creator Desk / Studio -> Frosty Citrus Soda Can (3D Surface Object via Wan 2.1 VACE)
        can_img = self._render_can_png("citrus_spark_can.png")
        self.register(
            SponsorAsset(
                sponsor_id="citrus_spark_soda",
                brand_name="CitrusSpark Zero",
                campaign_title="Creator Desk Beverage Placement",
                category="beverage",
                placement_mode="surface_object",
                prefer_pipeline="wan21_vace_3d",
                default_prompt=(
                    "A frosty crimson-and-gold aluminum can of CitrusSpark sparkling soda with realistic "
                    "condensation water droplets resting naturally on the desk surface, casting a soft "
                    "contact shadow matching the studio key light, photorealistic 4k."
                ),
                grounding_target_hint="the empty side of the wooden desk or table surface",
                target_segments=["balanced_general", "male_dominant", "female_dominant"],
                interest_tags=["podcast", "tech", "creator", "talk", "lifestyle", "beverage"],
                reference_image_path=str(can_img),
                real_height_cm=12.0,
            )
        )

        # 3b. Outdoor / Street / Cafe -> 25 cl Glass Bottle (3D Surface Object, 20 cm tall)
        bottle_img = self._render_bottle_png("classic_cola_25cl_bottle.png")
        self.register(
            SponsorAsset(
                sponsor_id="classic_cola_25cl",
                brand_name="Classic Cola 25cl",
                campaign_title="25 cl Glass Bottle Surface Placement",
                category="beverage",
                placement_mode="surface_object",
                prefer_pipeline="wan21_vace_3d",
                default_prompt=(
                    "A 25 cl glass cola bottle standing naturally upright on a near flat ledge or table "
                    "surface, matching ambient daylight and casting a crisp contact shadow, photorealistic 4k."
                ),
                grounding_target_hint="a near flat stone ledge, parapet, table, or counter surface",
                target_segments=["balanced_general", "male_dominant", "female_dominant"],
                interest_tags=["street", "outdoor", "campus", "bottle", "cafe"],
                reference_image_path=str(bottle_img),
                real_height_cm=20.0,
            )
        )

        # 4. Apparel / Flat Wall Logo -> Fast 2D CoTracker3 / Apparel Placement
        logo_img = self._render_badge_png(
            filename="aura_brand_logo.png",
            bg=(28, 32, 46),
            accent=(255, 200, 55),
            title="AURA",
            subtitle="ATHLETICS",
        )
        self.register(
            SponsorAsset(
                sponsor_id="aura_shirt_logo",
                brand_name="Aura Athletics",
                campaign_title="Creator Apparel & Flat Surface Brand Mark",
                category="apparel",
                placement_mode="apparel_logo",
                prefer_pipeline="cotracker_2d_fast",
                default_prompt=(
                    "Clean minimalist gold-and-white Aura Athletics geometric emblem printed naturally "
                    "onto the speaker's shirt chest, following subtle fabric folds and studio shadows."
                ),
                grounding_target_hint="the speaker's shirt chest or flat background screen",
                target_segments=["balanced_general", "female_dominant", "male_dominant"],
                interest_tags=["fitness", "sports", "apparel", "creator", "vlog"],
                reference_image_path=str(logo_img),
            )
        )

    def _render_badge_png(
        self,
        filename: str,
        bg: Tuple[int, int, int],
        accent: Tuple[int, int, int],
        title: str,
        subtitle: str,
    ) -> Path:
        out = self.assets_dir / filename
        if out.exists():
            return out
        im = Image.new("RGBA", (360, 220), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle([8, 8, 352, 212], radius=26, fill=(*bg, 245), outline=(*accent, 255), width=6)
        d.rounded_rectangle([24, 24, 336, 196], radius=18, outline=(*accent, 130), width=2)
        font = ImageFont.load_default()
        d.text((115, 82), title, fill=(*accent, 255) if sum(bg) > 380 else (255, 255, 255, 255), font=font)
        d.text((105, 114), subtitle, fill=(*accent, 255), font=font)
        im.save(out, format="PNG")
        return out

    def _render_can_png(self, filename: str) -> Path:
        out = self.assets_dir / filename
        if out.exists():
            return out
        im = Image.new("RGBA", (220, 340), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle([52, 34, 168, 312], radius=22, fill=(214, 28, 42, 255), outline=(140, 16, 24, 255), width=3)
        d.rounded_rectangle([64, 44, 84, 300], radius=8, fill=(255, 140, 145, 130))
        d.rectangle([54, 136, 166, 206], fill=(250, 186, 28, 255))
        d.ellipse([52, 22, 168, 48], fill=(220, 226, 234, 255), outline=(150, 156, 165, 255), width=2)
        font = ImageFont.load_default()
        d.text((74, 165), "CITRUS SPARK", fill=(160, 18, 24, 255), font=font)
        im.save(out, format="PNG")
        return out

    def _render_bottle_png(self, filename: str) -> Path:
        out = self.assets_dir / filename
        if out.exists():
            return out
        im = Image.new("RGBA", (180, 420), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        # Cap and neck
        d.rectangle([76, 18, 104, 34], fill=(205, 32, 38, 255))
        d.polygon([(78, 34), (102, 34), (118, 145), (62, 145)], fill=(52, 24, 14, 245))
        # Bottle body
        d.rounded_rectangle([54, 140, 126, 396], radius=18, fill=(44, 18, 10, 250), outline=(95, 55, 35, 255), width=2)
        # Red label band
        d.rectangle([56, 200, 124, 270], fill=(205, 24, 32, 255))
        font = ImageFont.load_default()
        d.text((70, 228), "COLA", fill=(255, 255, 255, 255), font=font)
        im.save(out, format="PNG")
        return out

    def register(self, sponsor: SponsorAsset) -> SponsorAsset:
        self._sponsors[sponsor.sponsor_id] = sponsor
        return sponsor

    def list_all(self) -> List[Dict]:
        return [dataclasses.asdict(s) for s in self._sponsors.values()]

    def get(self, sponsor_id: str) -> Optional[SponsorAsset]:
        return self._sponsors.get(sponsor_id)

    def match_for_audience(
        self,
        audience: AudienceContext,
        explicit_sponsor_id: str = "",
        custom_brand_request: str = "",
        custom_brand_name: str = "",
        custom_image_path: str = "",
        custom_real_height_cm: Optional[float] = None,
    ) -> Tuple[SponsorAsset, str]:
        """
        Resolve which sponsor & visual prompt to apply:
          1. Custom ad-hoc brand request from UI/CLI -> builds a dynamic SponsorAsset
          2. Explicit sponsor_id chosen in UI -> uses that sponsor
          3. Festival / Audience algorithmic match -> scores demographics + location/interests!
        """
        if custom_brand_request and not explicit_sponsor_id:
            low = custom_brand_request.lower()
            real_h = custom_real_height_cm
            has = lambda *ws: any(re.search(rf"\b{w}s?\b", low) for w in ws)  # noqa: E731
            # Product type first: "a can on the table in the background" is a surface object, not a store backdrop.
            if has("shirt", "t-shirt", "hoodie", "jacket", "cap", "hat"):
                mode, pipe, hint = "apparel_logo", "wan21_vace_3d", "the speaker's shirt chest"
            elif has("can", "bottle", "cup", "mug", "glass", "box", "pack", "jar"):
                mode, pipe, hint = "surface_object", "wan21_vace_3d", "wooden desk, table, or flat ledge surface"
                if real_h is None:
                    real_h = 20.0 if has("bottle") else 12.0 if has("can") else 10.0 if has("cup", "mug", "glass") else 15.0
            elif has("logo", "screen", "banner", "billboard", "poster", "sign"):
                mode, pipe, hint = "flat_signage", "cotracker_2d_fast", "flat wall or screen surface"
            elif has("store", "booth", "shop", "tent", "backdrop", "facade", "storefront"):
                mode = "background_store"
                pipe = "wan21_vace_3d"
                hint = "background area, stage backdrop, or building facade"
            else:
                mode = "surface_object"
                pipe = "wan21_vace_3d"
                hint = "wooden desk, table, or flat ledge surface"
                real_h = 15.0 if real_h is None else real_h

            asset = SponsorAsset(
                sponsor_id="custom_brand_request",
                brand_name=custom_brand_name or "Custom Brand Partner",
                campaign_title="Custom Dynamic Placement",
                category="custom",
                placement_mode=mode,
                prefer_pipeline=pipe,
                default_prompt=custom_brand_request,
                grounding_target_hint=hint,
                reference_image_path=custom_image_path,
                real_height_cm=real_h,
            )
            return asset, f"Custom brand brief provided directly ('{custom_brand_request}')."

        if explicit_sponsor_id and explicit_sponsor_id in self._sponsors:
            sp = self._sponsors[explicit_sponsor_id]
            return sp, f"Explicitly selected sponsor '{sp.brand_name}' ({sp.sponsor_id})."

        # Algorithmic Audience & Location/Stage Targeting
        seg = audience.dominant_segment()
        user_tags = {t.lower().strip() for t in audience.interests}
        venue_low = f"{audience.event_or_venue} {audience.location_city}".lower()
        is_festival = any(k in venue_low for k in ("festival", "stage", "arena", "concert", "untold", "outdoor"))

        best_sp: Optional[SponsorAsset] = None
        best_score = -999.0
        best_reason = ""

        for sp in self._sponsors.values():
            score = 0.0
            reasons: List[str] = []

            if seg in sp.target_segments:
                bonus = 45.0 if len(sp.target_segments) == 1 else 18.0
                score += bonus
                reasons.append(f"matches {seg} audience ({int(audience.female_ratio*100)}%F / {int(audience.male_ratio*100)}%M)")

            overlap = user_tags.intersection({t.lower() for t in sp.interest_tags})
            if overlap:
                score += 15.0 * len(overlap)
                reasons.append(f"interest match ({', '.join(sorted(overlap))})")

            if is_festival and sp.placement_mode == "background_store":
                score += 25.0
                reasons.append("festival background storefront activation")
            elif not is_festival and sp.placement_mode in ("surface_object", "apparel_logo"):
                score += 20.0
                reasons.append("indoor creator/studio placement fit")

            if score > best_score:
                best_score = score
                best_sp = sp
                best_reason = "; ".join(reasons) or "default general audience match"

        assert best_sp is not None
        explanation = (
            f"Audience algorithm selected '{best_sp.brand_name}' ({best_sp.campaign_title}) "
            f"for venue='{audience.event_or_venue or 'General'}' [{best_reason}]."
        )
        return best_sp, explanation
