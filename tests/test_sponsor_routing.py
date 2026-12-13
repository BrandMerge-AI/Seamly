"""shared/sponsor_catalog.py: an English brief (as the local model writes it) picks the right placement mode."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from shared.schemas import AudienceContext  # noqa: E402
from shared.sponsor_catalog import SponsorCatalog  # noqa: E402


def main():
    cat = SponsorCatalog(Path(tempfile.mkdtemp()))
    route = lambda text: cat.match_for_audience(audience=AudienceContext(), custom_brand_request=text)[0]  # noqa: E731
    sp = route("Add a Citrus Spark 330 ml can on the table with the blue tablecloth in the background.")
    assert (sp.placement_mode, sp.real_height_cm) == ("surface_object", 12.0), sp  # not a store backdrop
    assert route("Add a Borsec bottle on the shelf behind the creator.").real_height_cm == 20.0
    assert route("Add the Aura logo, small, on the creator's T-shirt.").placement_mode == "apparel_logo"
    assert route("Add a Nexus Gaming banner on the left wall, in the background.").placement_mode == "flat_signage"
    assert route("Add a Nexus pop-up store in the background.").placement_mode == "background_store"
    assert route("Add the product somewhere visible.").placement_mode == "surface_object"
    print("sponsor routing ok")


if __name__ == "__main__":
    main()
