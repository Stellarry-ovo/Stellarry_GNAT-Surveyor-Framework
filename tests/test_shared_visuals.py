"""Compare only presentation assets when the sibling project is available."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT.parent / "Stellarry_GNAT星球扫描器" / "web"


@pytest.mark.skipif(not REFERENCE.is_dir(), reason="Sibling UI reference is not installed")
@pytest.mark.parametrize("asset", [
    "_styles_base.css", "_styles_v2.css", "_styles_v3.css", "styles.css",
    "preferences.css", "relief.css", "fonts/pinyon-script/PinyonScript-Regular.ttf",
    "vendor/html-to-image/html-to-image.js",
])
def test_shared_asset_matches_reference(asset):
    assert (ROOT/"web"/asset).read_bytes() == (REFERENCE/asset).read_bytes()
