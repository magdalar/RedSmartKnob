"""The arc menu popup: swipe down on a page, pick a page with the knob or a tap.

Turning the knob or swiping sideways on a page also brings it up briefly
(menu_peek_ms: 700ms on the devices, 500ms in the host build). The waits
allow for either, so the tests also run on a knob.
"""

from __future__ import annotations

import math

import pytest

from conftest import Device
from test_navigation import enable_light_fan_page
from test_navigation import go_to
from test_navigation import SWIPE_DOWN
from test_navigation import SWIPE_LEFT
from test_navigation import SWIPE_RIGHT
from test_navigation import SWIPE_UP

pytestmark = pytest.mark.asyncio

CENTER = (180, 180)
RING_RADIUS = 150  # centre line of the ring: 352px across, 52px wide
PAGES = ["time", "media", "playlists", "browse"]  # light/fan is off by default


def segment_point(index: int, count: int) -> tuple[int, int]:
    """The middle of segment `index` of `count`: 0 at the top, clockwise."""
    angle = math.radians(-90 + index * 360 / count)
    return (
        round(CENTER[0] + RING_RADIUS * math.cos(angle)),
        round(CENTER[1] + RING_RADIUS * math.sin(angle)),
    )


async def open_menu(device: Device) -> None:
    await device.swipe(*SWIPE_DOWN)
    await device.wait_for_state("currently_active_popup", "menu")
    await device.settle(0.6)


# Not on the browse page, where a swipe down scrolls the list.
@pytest.mark.parametrize(
    "page", [p for p in PAGES if p != "browse"] + ["light_fan"]
)
async def test_swipe_down_opens_menu_at_current_page(
    device: Device, page: str
) -> None:
    await device.settle(1)
    if page == "light_fan":
        await enable_light_fan_page(device)
    await go_to(device, page)
    await device.settle(0.6)
    await open_menu(device)
    assert device.state_of("menu_selection") == page
    assert device.state_of("current_page") == page


async def test_knob_moves_selection_and_wraps(device: Device) -> None:
    await device.settle(1)
    await open_menu(device)
    # In a menu a swipe down opened, the knob reaches every page, browse too.
    for page in ("media", "playlists", "browse", "time"):
        await device.call("test_knob_left")
        await device.wait_for_state("menu_selection", page)
    await device.call("test_knob_right")
    await device.wait_for_state("menu_selection", "browse")
    # Turning the knob in the menu doesn't change the page or close the menu.
    assert device.state_of("current_page") == "time"
    assert device.state_of("currently_active_popup") == "menu"


async def test_menu_offers_light_fan_page_when_enabled(device: Device) -> None:
    await device.settle(1)
    await enable_light_fan_page(device)
    await open_menu(device)
    for page in ("media", "playlists", "browse", "light_fan", "time"):
        await device.call("test_knob_left")
        await device.wait_for_state("menu_selection", page)


async def test_tap_centre_opens_selected_page(device: Device) -> None:
    await device.settle(1)
    await open_menu(device)
    await device.call("test_knob_left")
    await device.call("test_knob_left")
    await device.wait_for_state("menu_selection", "playlists")
    await device.tap(*CENTER)
    await device.wait_for_state("currently_active_popup", "none")
    assert device.state_of("current_page") == "playlists"


@pytest.mark.parametrize("index", range(len(PAGES)))
async def test_tap_segment_opens_its_page(device: Device, index: int) -> None:
    await device.settle(1)
    await go_to(device, "media")
    await device.settle(0.6)
    await open_menu(device)
    await device.tap(*segment_point(index, len(PAGES)))
    await device.wait_for_state("currently_active_popup", "none")
    await device.wait_for_state("current_page", PAGES[index])


async def test_tap_light_fan_segment(device: Device) -> None:
    await device.settle(1)
    await enable_light_fan_page(device)
    await open_menu(device)
    await device.tap(*segment_point(4, 5))  # upper left
    await device.wait_for_state("current_page", "light_fan")


async def test_tap_bottom_segment_at_the_edge(device: Device) -> None:
    # The status icons sit at the bottom edge, over the four-item ring's
    # bottom segment (Playlists); they must not take the tap.
    await device.settle(1)
    await open_menu(device)
    await device.tap(180, 348)
    await device.wait_for_state("current_page", "playlists")


@pytest.mark.parametrize("swipe", ["up", "down", "left", "right"])
async def test_swipe_closes_menu(device: Device, swipe: str) -> None:
    await device.settle(1)
    await go_to(device, "media")
    await device.settle(0.6)
    await open_menu(device)
    await device.call(
        "test_knob_left"
    )  # select another page; closing mustn't go there
    await device.wait_for_state("menu_selection", "playlists")
    await device.swipe(
        *{
            "up": SWIPE_UP,
            "down": SWIPE_DOWN,
            "left": SWIPE_LEFT,
            "right": SWIPE_RIGHT,
        }[swipe]
    )
    await device.wait_for_state("currently_active_popup", "none")
    await device.settle(0.6)
    assert device.state_of("current_page") == "media"


async def test_menu_closes_when_idle(device: Device) -> None:
    await device.settle(1)
    device.client.number_command(device.entities["idle_timeout_delay"].key, 2)
    await device.wait_for_state("idle_timeout_delay", 2.0)
    await open_menu(device)
    await device.wait_for_state("currently_active_popup", "none", timeout=6)
    assert device.state_of("current_page") == "time"


async def test_knob_brings_menu_up_briefly(device: Device) -> None:
    await device.settle(1)
    await device.call("test_knob_left")
    await device.wait_for_state("currently_active_popup", "menu")
    assert device.state_of("menu_selection") == "media"
    assert (
        device.state_of("current_page") == "media"
    )  # the page changes at once
    await device.wait_for_state("currently_active_popup", "none", timeout=2)
    assert device.state_of("current_page") == "media"


async def test_knob_keeps_turning_while_menu_is_up(device: Device) -> None:
    await device.settle(1)
    turns = [
        ("test_knob_left", "media"),
        ("test_knob_left", "playlists"),
        ("test_knob_left", "time"),
        ("test_knob_right", "playlists"),
    ]
    for turn, page in turns:
        await device.call(turn)
        await device.wait_for_state("menu_selection", page)
        assert device.state_of("currently_active_popup") == "menu"
        assert device.state_of("current_page") == page
    await device.wait_for_state("currently_active_popup", "none", timeout=2)
    assert device.state_of("current_page") == "playlists"


@pytest.mark.parametrize("close", ["swipe", "tap"])
async def test_closing_knob_menu_keeps_new_page(
    device: Device, close: str
) -> None:
    await device.settle(1)
    await device.call("test_knob_left")
    await device.wait_for_state("currently_active_popup", "menu")
    if close == "swipe":
        # Quick, so it lands within menu_peek_ms on a knob too, where the
        # state and the swipe take a network round trip each.
        await device.swipe(*SWIPE_UP, duration=0.15)
    else:
        await device.tap(*CENTER)
    await device.wait_for_state("currently_active_popup", "none")
    assert device.state_of("current_page") == "media"


async def test_side_swipe_brings_menu_up_briefly(device: Device) -> None:
    await device.settle(1)
    await device.swipe(*SWIPE_LEFT)
    # It may already be gone by the time a knob's state arrives: wait for
    # what it showed.
    await device.wait_for_state("menu_selection", "media")
    assert device.state_of("current_page") == "media"
    await device.wait_for_state("currently_active_popup", "none", timeout=2)
    assert device.state_of("current_page") == "media"


async def test_side_swipes_step_on_while_menu_is_up(device: Device) -> None:
    await device.settle(1)
    # Further swipes while it's up step on, as the knob does. Quick ones, timed
    # by the firmware, to land within menu_peek_swipe_ms.
    await device.swipes([SWIPE_LEFT, SWIPE_LEFT, SWIPE_RIGHT])
    await device.wait_for_state("currently_active_popup", "none", timeout=3)
    assert device.state_of("current_page") == "media"
    assert device.states_seen("current_page") == [
        "time",
        "media",
        "playlists",
        "media",
    ]


@pytest.mark.host_only(
    "on silverpuck the brief menu closes and opens again between quick side"
    " swipes (2026-12-10); the page still steps"
)
async def test_menu_stays_up_between_side_swipes(device: Device) -> None:
    await device.settle(1)
    await device.swipes([SWIPE_LEFT, SWIPE_LEFT, SWIPE_RIGHT])
    await device.wait_for_state("currently_active_popup", "none", timeout=3)
    assert device.states_seen("currently_active_popup") == [
        "none",
        "menu",
        "none",
    ]


async def test_swiped_menu_stays_up_while_knob_turns(device: Device) -> None:
    # Only the knob's own menu closes by itself; one opened by a swipe waits.
    await device.settle(1)
    await open_menu(device)
    await device.call("test_knob_left")
    await device.wait_for_state("menu_selection", "media")
    await device.settle(1.5)
    assert device.state_of("currently_active_popup") == "menu"
    assert device.state_of("current_page") == "time"


async def test_menu_screen(device: Device, check_screen) -> None:
    await device.settle(1)
    await go_to(device, "media")
    await device.settle(0.6)
    await open_menu(device)
    check_screen("menu_media")


async def test_menu_screen_with_light_fan(device: Device, check_screen) -> None:
    await device.settle(1)
    await enable_light_fan_page(device)
    await open_menu(device)
    for _ in range(4):
        await device.call("test_knob_right")
    await device.wait_for_state("menu_selection", "media")
    await device.settle(0.3)
    check_screen("menu_five_items")
