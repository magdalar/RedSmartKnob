"""Moving between pages with the knob and swipes, and the media controls popup.

The arc menu popup (swipe down) is in test_menu.py.
"""

from __future__ import annotations

import pytest

from conftest import Device
from conftest import wait_for
from fake_ha import FakeMediaPlayer

pytestmark = pytest.mark.asyncio

# next page; clear of the media page's progress arc
SWIPE_LEFT = ((270, 180), (90, 180))
SWIPE_RIGHT = ((90, 180), (270, 180))  # previous page
SWIPE_UP = ((180, 270), (180, 90))
SWIPE_DOWN = ((180, 90), (180, 270))
CLOSE_BUTTON = (180, 28)  # the popup's X


async def enable_light_fan_page(device: Device) -> None:
    device.client.switch_command(
        device.entities["light_fan_page__enabled"].key, True
    )
    await device.wait_for_state("light_fan_page__enabled", True)
    await device.settle(0.3)


async def enable_library_page(device: Device, on: bool = True) -> None:
    device.client.switch_command(
        device.entities["library_page__enabled"].key, on
    )
    await device.wait_for_state("library_page__enabled", on)
    await device.settle(0.3)


async def go_to(device: Device, page: str) -> None:
    if page == "browse":
        # Only the arc menu opens the browse page, once it's turned on: swipe
        # down, turn to it, tap the middle.
        if not device.state_of("library_page__enabled"):
            await enable_library_page(device)
        await device.swipe(*SWIPE_DOWN)
        await device.wait_for_state("currently_active_popup", "menu")
        for _ in range(6):
            current = device.state_of("menu_selection")
            if current == "browse":
                break
            await device.call("test_knob_left")
            await wait_for(
                lambda was=current: device.state_of("menu_selection") != was,
                5,
                "the menu selection to move",
            )
        await device.settle(0.3)
        await device.tap(180, 180)
        await device.wait_for_state("current_page", "browse")
        await device.wait_for_state("currently_active_popup", "none")
        await device.settle(0.3)
        return
    await device.knob_to_page(page)


async def test_knob_cycles_through_pages(device: Device) -> None:
    # Turning left steps forward, right steps back. Light/fan is off by default.
    # (Each turn also brings up the arc menu briefly; see test_menu.py.)
    await device.settle(1)
    for page in ("media", "playlists", "time"):
        await device.call("test_knob_left")
        await device.wait_for_state("current_page", page)
    await device.call("test_knob_right")
    await device.wait_for_state("current_page", "playlists")


async def test_knob_includes_light_fan_page_when_enabled(
    device: Device,
) -> None:
    await device.settle(1)
    await enable_light_fan_page(device)
    for page in ("media", "playlists", "light_fan", "time"):
        await device.call("test_knob_left")
        await device.wait_for_state("current_page", page)
    await device.call("test_knob_right")
    await device.wait_for_state("current_page", "light_fan")


async def test_swipes_change_page(device: Device) -> None:
    await device.settle(1)
    await device.swipe(*SWIPE_LEFT)
    await device.wait_for_state("current_page", "media")
    await device.settle(0.6)
    await device.swipe(*SWIPE_RIGHT)
    await device.wait_for_state("current_page", "time")


@pytest.mark.parametrize(
    ("page", "opener"),
    [
        ("time", "swipe_up"),
        ("media", "double_tap"),
        ("media", "swipe_up"),
        ("playlists", "swipe_up"),
        ("light_fan", "swipe_up"),
    ],
)
async def test_popup_opens_from_page(
    device: Device, page: str, opener: str
) -> None:
    await device.settle(1)
    if page == "light_fan":
        await enable_light_fan_page(device)
    await go_to(device, page)
    await device.settle(0.6)
    if opener == "double_tap":
        await device.double_tap(180, 180)
    else:
        await device.swipe(*SWIPE_UP)
    await device.wait_for_state("currently_active_popup", "media_controls")
    assert device.state_of("current_page") == page


@pytest.mark.parametrize("page", ["time", "media"])
async def test_single_tap_leaves_the_page_alone(
    device: Device, page: str
) -> None:
    # A single tap above the now-playing band doesn't open the controls.
    await device.settle(1)
    await go_to(device, page)
    await device.settle(0.6)
    await device.tap(180, 180)
    await device.settle(1)
    assert device.state_of("currently_active_popup") == "none"


@pytest.mark.parametrize("page", ["time", "media"])
async def test_slow_drag_down_from_the_top_isnt_a_tap(
    device: Device, page: str
) -> None:
    # Too slow or short for LVGL to take as a swipe, it still ends in a click:
    # that mustn't open the controls (it used to, for a swipe down meant for
    # the menu).
    await device.settle(1)
    await go_to(device, page)
    await device.settle(0.6)
    await device.swipe((180, 4), (180, 40), duration=1.0)
    await device.settle(1)
    assert device.state_of("currently_active_popup") == "none"


async def test_double_tap_leaves_the_time_page_alone(device: Device) -> None:
    # On the time page only a swipe up opens the controls.
    await device.settle(1)
    await device.double_tap(180, 180)
    await device.settle(1)
    assert device.state_of("currently_active_popup") == "none"


async def test_tap_on_the_pause_icon_opens_controls(device: Device) -> None:
    # While paused, the media page shows a big pause icon: a single tap on it
    # opens the controls.
    device.add_ha_entity(FakeMediaPlayer(playing=False))
    await device.settle(1)
    await go_to(device, "media")
    await device.settle(0.6)
    await device.tap(180, 165)
    await device.wait_for_state("currently_active_popup", "media_controls")


async def test_tap_on_the_status_icons_reaches_the_page(device: Device) -> None:
    # The status icons sit above every page at the bottom edge; a tap there
    # belongs to the page under them (here: the now-playing band, which opens
    # the popup).
    await device.settle(1)
    await device.tap(180, 350)
    await device.wait_for_state("currently_active_popup", "media_controls")


@pytest.mark.parametrize("page", ["time", "media"])
@pytest.mark.parametrize("where", [(180, 265), (180, 300), (100, 280)])
async def test_tap_on_now_playing_band_opens_controls(
    device: Device, page: str, where: tuple[int, int]
) -> None:
    # The band at the bottom with the artist, title and album.
    await device.settle(1)
    await go_to(device, page)
    await device.settle(0.6)
    await device.tap(*where)
    await device.wait_for_state("currently_active_popup", "media_controls")


@pytest.mark.parametrize("page", ["time", "media", "playlists"])
@pytest.mark.parametrize("dismiss", ["close_button", "swipe_down", "knob"])
async def test_dismissing_popup_returns_to_page(
    device: Device, page: str, dismiss: str
) -> None:
    await device.settle(1)
    await go_to(device, page)
    await device.settle(0.6)
    await device.swipe(*SWIPE_UP)
    await device.wait_for_state("currently_active_popup", "media_controls")
    await device.settle(0.6)
    if dismiss == "close_button":
        await device.tap(*CLOSE_BUTTON)
    elif dismiss == "swipe_down":
        await device.swipe(*SWIPE_DOWN)
    else:
        await device.call("test_knob_left")
    await device.wait_for_state("currently_active_popup", "none")
    await device.settle(0.6)
    assert device.state_of("current_page") == page


@pytest.mark.parametrize(
    ("preference", "playing", "expected"),
    [
        ("time", False, "time"),
        ("media", False, "media"),
        ("playlists", False, "playlists"),
        ("light_fan", False, "light_fan"),
        ("time_or_media", True, "media"),
        ("time_or_media", False, "time"),
    ],
)
async def test_idle_returns_to_preferred_page(
    device: Device, preference: str, playing: bool, expected: str
) -> None:
    device.add_ha_entity(FakeMediaPlayer(playing=playing))
    await device.settle(1)
    await enable_light_fan_page(device)
    device.client.select_command(
        device.entities["idle_page_preference"].key, preference
    )
    device.client.number_command(device.entities["idle_timeout_delay"].key, 2)
    await device.wait_for_state("idle_timeout_delay", 2.0)
    # Leave for a page other than the expected one, then wait without touching.
    away = "playlists" if expected != "playlists" else "media"
    await go_to(device, away)
    await device.wait_for_state("current_page", expected, timeout=6)
