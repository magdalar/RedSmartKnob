"""The contrast helper (tests/contrast.py), and a first check of the screens."""

from __future__ import annotations

from PIL import Image
from PIL import ImageDraw
from PIL import ImageFont
import pytest

from conftest import Device
from contrast import AA_LARGE
from contrast import contrast_ratio
from contrast import slider_contrast
from contrast import text_contrast
from fake_ha import FakeMediaPlayer


def label(
    text_colour: tuple[int, int, int],
    background: tuple[int, int, int],
    size: int = 24,
) -> tuple[Image.Image, tuple[int, int, int, int]]:
    """A rendered label and a snug box around it, as tests use on screens."""
    image = Image.new("RGB", (240, 60), background)
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=size)
    draw.text((10, 10), "Track 1 / Album", fill=text_colour, font=font)
    left, top, right, bottom = draw.textbbox(
        (10, 10), "Track 1 / Album", font=font
    )
    return image, (left - 2, top - 2, right + 2, bottom + 2)


def test_contrast_ratio_matches_wcag() -> None:
    assert contrast_ratio((0, 0, 0), (255, 255, 255)) == pytest.approx(21)
    assert contrast_ratio((255, 255, 255), (255, 255, 255)) == pytest.approx(1)
    assert contrast_ratio((118, 118, 118), (255, 255, 255)) == pytest.approx(
        4.54, abs=0.01
    )


@pytest.mark.parametrize(
    ("text", "background"),
    [
        ((0, 0, 0), (255, 255, 255)),
        ((255, 255, 255), (30, 30, 30)),
        ((90, 89, 90), (189, 190, 189)),  # the knob's grey labels
        ((140, 140, 140), (160, 160, 160)),  # hard to read
    ],
)
@pytest.mark.parametrize("size", [14, 24])
def test_text_contrast_finds_text_and_background(
    text: tuple[int, int, int], background: tuple[int, int, int], size: int
) -> None:
    measured = text_contrast(*label(text, background, size))
    assert measured == pytest.approx(contrast_ratio(text, background), rel=0.1)


@pytest.mark.asyncio
async def test_track_titles_are_readable(device: Device) -> None:
    device.add_ha_entity(FakeMediaPlayer())
    await device.settle(2)
    assert (
        text_contrast(device.x.screenshot(), (110, 265, 250, 292)) >= AA_LARGE
    )  # time page
    await device.swipe((180, 270), (180, 90))  # swipe up: the controls
    await device.wait_for_state("currently_active_popup", "media_controls")
    await device.settle(1)
    # controls popup
    assert text_contrast(device.x.screenshot(), (110, 85, 250, 112)) >= AA_LARGE
    # The volume slider, in the default theme (the colour tests cover others).
    assert min(slider_contrast(device.x.screenshot())) >= AA_LARGE
