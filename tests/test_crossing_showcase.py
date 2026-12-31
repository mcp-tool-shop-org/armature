"""The landing page publishes a fixed shot and keeps motion opt-in."""

from hashlib import sha256
from pathlib import Path


SITE = Path(__file__).resolve().parents[1] / "site"


def test_crossing_assets_and_camera():
    movie = (SITE / "public" / "crossing.mp4").read_bytes()
    # Pin the reviewed fixed-camera take. The tracking take has a different cut.
    assert sha256(movie).hexdigest() == (
        "140dd496fa44b811f2194d7645a75c5c064a8e2c7ea31ffd2f9c78b29a969d16"
    )
    poster = (SITE / "public" / "crossing.png").read_bytes()
    assert poster[:8] == b"\x89PNG\r\n\x1a\n"
    assert int.from_bytes(poster[16:20], "big") == 1512
    assert int.from_bytes(poster[20:24], "big") == 846


def test_crossing_player_and_guide():
    page = (SITE / "src/pages/index.astro").read_text(encoding="utf-8")
    assert "<Crossing " in page
    component = (SITE / "src/components/Crossing.astro").read_text(encoding="utf-8")
    assert "crossing.mp4" in component and "crossing.png" in component
    attrs = component.split("<video", 1)[1].split(">", 1)[0]
    assert "controls" in attrs and "playsinline" in attrs and "autoplay" not in attrs
    guide = SITE / "src/content/docs/handbook/crossing.md"
    assert "192" in guide.read_text(encoding="utf-8")
