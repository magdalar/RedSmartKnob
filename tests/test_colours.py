"""Theme colours: every view follows the "Theme Accent Color", and text stays readable.

A bright accent (perceived luminance over 0.6) gives a light theme, anything
else a dark one (compute_and_apply_theme in RedSmartKnob/lvgl.yaml). The
goldens show each view in both, so a widget that doesn't follow shows up in
review; the contrast check holds every label to WCAG's 3:1 for large text,
and the volume slider's filled part to 3:1 against the page and the track.
"""

from __future__ import annotations

import pytest

from conftest import Device
from contrast import AA_LARGE, slider_contrast, text_contrast
from fake_ha import FakeFan, FakeLight, FakeMediaPlayer

pytestmark = pytest.mark.asyncio

THEMES = {
    "light": (1.0, 0.9, 0.5),  # a pale yellow
    "dark": (0.2, 0.3, 0.9),   # a deep blue
}

# Regions that change on their own: the date, clock and weather row; the
# position digits; the media page's progress dot.
MASKS = {
    "time": ((30, 20, 330, 135), (138, 318, 250, 338)),
    "media": ((138, 318, 250, 338), (0, 120, 50, 320)),
    "playlists": (),
    "light_fan": (),
    "popup": ((138, 137, 250, 155),),
}

# Boxes that fit each label snugly (left, top, right, bottom).
LABELS = {
    "time": {"date": (100, 30, 260, 60), "artist": (140, 244, 222, 263),
             "title": (128, 264, 232, 294), "album": (148, 295, 212, 312),
             "position": (135, 316, 225, 334)},
    "media": {"artist": (140, 244, 222, 263), "title": (128, 264, 232, 294),
              "album": (148, 295, 212, 312), "position": (135, 316, 225, 334)},
    "playlists": {"playlist 1": (95, 96, 265, 122)},
    "light_fan": {},
    "popup": {"artist": (142, 62, 218, 82), "title": (128, 82, 232, 113),
              "album": (150, 114, 210, 130), "position": (135, 136, 225, 152),
              "volume": (136, 286, 222, 306)},
}


@pytest.mark.parametrize("theme", THEMES)
async def test_theme(device: Device, check_screen, theme: str) -> None:
    device.add_ha_entity(FakeMediaPlayer(playing=True))
    device.add_ha_entity(FakeLight(on=True, brightness=128))
    device.add_ha_entity(FakeFan(on=True))
    device.client.switch_command(device.entities["light_fan_page__enabled"].key, True)
    device.client.text_command(device.entities["playlist_1"].key, "library://playlist/1")
    device.client.light_command(device.entities["theme_accent_color"].key, state=True,
                                rgb=THEMES[theme], brightness=1.0, color_brightness=1.0)
    await device.wait_for_state("light_fan_page__enabled", True)
    await device.settle(2)

    low = []
    for view in ("time", "media", "playlists", "light_fan", "popup"):
        if view == "popup":
            await device.knob_to_page("time")
            await device.settle(1)
            await device.tap(180, 180)
            await device.wait_for_state("currently_active_popup", "media_controls")
        else:
            await device.knob_to_page(view)
        await device.settle(1)
        check_screen(f"theme_{theme}_{view}", masks=MASKS[view])
        screen = device.x.screenshot()
        for name, box in LABELS[view].items():
            ratio = text_contrast(screen, box)
            if ratio < AA_LARGE:
                low.append(f"{view} {name}: {ratio:.1f}")
        if view == "popup":
            for name, ratio in zip(("slider vs page", "slider vs track"), slider_contrast(screen)):
                if ratio < AA_LARGE:
                    low.append(f"popup {name}: {ratio:.1f}")
    assert not low, f"text below {AA_LARGE}:1 in the {theme} theme: {', '.join(low)}"
