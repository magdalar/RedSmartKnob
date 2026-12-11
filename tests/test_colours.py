"""Theme colours: every view follows the accent, and text stays readable.

A bright accent (perceived luminance over 0.6) gives a light theme, anything
else a dark one (compute_and_apply_theme in RedSmartKnob/lvgl.yaml). Green is
the awkward case: bright to the eye (WCAG), but just short of a light theme
by the firmware's measure, so the dark theme's light text would be faint on
the accent (about 1.4:1); the arc menu's selected icon has to pick the dark
colour there. The
goldens show each view in both, so a widget that doesn't follow shows up in
review; the contrast check holds labels to WCAG's 4.5:1 (3:1 for the large
date and titles), and the volume slider's filled part to 3:1 against the page
and the track.
"""

from __future__ import annotations

import pytest

from conftest import Device
from contrast import AA_LARGE
from contrast import AA_NORMAL
from contrast import slider_contrast
from contrast import text_contrast
from fake_ha import FakeFan
from fake_ha import FakeLight
from fake_ha import FakeMediaPlayer

pytestmark = pytest.mark.asyncio

THEMES = {
    "light": (1.0, 0.9, 0.5),  # a pale yellow
    "dark": (0.2, 0.3, 0.9),  # a deep blue
    "green": (0.0, 1.0, 0.0),  # bright, in a dark theme
}

# Regions that change on their own: the date, clock and weather row; the
# position digits; the media page's progress dot.
MASKS = {
    "time": ((30, 20, 330, 135), (138, 318, 250, 338)),
    "media": ((138, 318, 250, 338), (0, 120, 50, 320)),
    "playlists": (),
    "light_fan": (),
    "popup": ((138, 137, 250, 155),),
    "menu": (),
    "help": (),
}

# Labels in large text, and icons, which WCAG holds to 3:1 rather than 4.5:1.
LARGE = {"date", "title", "selected icon"}

# Boxes that fit each label snugly (left, top, right, bottom).
LABELS = {
    "time": {
        "date": (100, 30, 260, 60),
        "artist": (140, 244, 222, 263),
        "title": (128, 264, 232, 294),
        "album": (148, 295, 212, 312),
        "position": (135, 316, 225, 334),
    },
    "media": {
        "artist": (140, 244, 222, 263),
        "title": (128, 264, 232, 294),
        "album": (148, 295, 212, 312),
        "position": (135, 316, 225, 334),
    },
    "playlists": {"playlist 1": (95, 96, 265, 122)},
    "light_fan": {},
    "popup": {
        "artist": (142, 62, 218, 82),
        "title": (128, 82, 232, 113),
        "album": (150, 114, 210, 130),
        "position": (135, 136, 225, 152),
        "volume": (136, 286, 222, 306),
    },
    # The menu opens on the time page: its icon, on the accent at the top.
    "menu": {"selected icon": (164, 12, 196, 44)},
    "help": {"title": (124, 46, 236, 76), "row": (102, 170, 238, 192)},
}


@pytest.mark.parametrize("theme", THEMES)
async def test_theme(device: Device, check_screen, theme: str) -> None:
    device.add_ha_entity(FakeMediaPlayer(playing=True))
    device.add_ha_entity(FakeLight(on=True, brightness=128))
    device.add_ha_entity(FakeFan(on=True))
    device.client.switch_command(
        device.entities["light_fan_page__enabled"].key, True
    )
    device.client.text_command(
        device.entities["playlist_1"].key, "library://playlist/1"
    )
    device.client.light_command(
        device.entities["theme_accent_color"].key,
        state=True,
        rgb=THEMES[theme],
        brightness=1.0,
        color_brightness=1.0,
    )
    await device.wait_for_state("light_fan_page__enabled", True)
    await device.settle(2)

    low = []
    views = ("time", "media", "playlists", "light_fan", "popup", "menu", "help")
    for view in views:
        if view == "help":
            device.press_button("show_gesture_guide")
            await device.wait_for_state("currently_active_popup", "help")
        elif view == "menu":
            # From the popup: the knob closes it, then swipe down on the page.
            await device.call("test_knob_left")
            await device.wait_for_state("currently_active_popup", "none")
            await device.settle(0.6)
            await device.swipe((180, 90), (180, 270))
            await device.wait_for_state("currently_active_popup", "menu")
        elif view == "popup":
            await device.knob_to_page("time")
            await device.settle(1)
            await device.swipe((180, 270), (180, 90))  # swipe up: the controls
            await device.wait_for_state(
                "currently_active_popup", "media_controls"
            )
        else:
            await device.knob_to_page(view)
        await device.settle(1)
        check_screen(f"theme_{theme}_{view}", masks=MASKS[view])
        screen = device.x.screenshot()
        for name, box in LABELS[view].items():
            ratio = text_contrast(screen, box)
            if ratio < (AA_LARGE if name in LARGE else AA_NORMAL):
                low.append(f"{view} {name}: {ratio:.1f}")
        if view == "popup":
            for name, ratio in zip(
                ("slider vs page", "slider vs track"), slider_contrast(screen)
            ):
                if ratio < AA_LARGE:
                    low.append(f"popup {name}: {ratio:.1f}")
    assert not low, f"low contrast in the {theme} theme: " + ", ".join(low)
