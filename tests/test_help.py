"""The help popup: the gesture guide.

A new device shows it at each boot until someone closes it; the "Show Gesture
Guide" button (and later the Settings page) opens it any time. The host build
boots as if it had been seen, unless a test is marked first_boot
(tests/host/controls.yaml).
"""

from __future__ import annotations

import pytest

from conftest import Device
from test_navigation import SWIPE_DOWN
from test_navigation import SWIPE_LEFT
from test_navigation import SWIPE_RIGHT
from test_navigation import SWIPE_UP

pytestmark = pytest.mark.asyncio

CENTER = (180, 180)


async def open_help(device: Device) -> None:
    device.press_button("show_gesture_guide")
    await device.wait_for_state("currently_active_popup", "help")
    await device.settle(0.6)


@pytest.mark.first_boot
@pytest.mark.host_only("a knob boots as a new device only once")
async def test_first_boot_shows_help_until_closed(device: Device) -> None:
    await device.wait_for_state("currently_active_popup", "help")
    await device.settle(0.6)
    await device.tap(*CENTER)
    await device.wait_for_state("currently_active_popup", "none")
    assert device.state_of("current_page") == "time"

    await device.power_cycle()
    await device.wait_for_state("current_page", "time")
    await device.settle(1)
    assert device.state_of("currently_active_popup") == "none"


@pytest.mark.first_boot
@pytest.mark.host_only("a knob boots as a new device only once")
async def test_help_comes_back_if_only_the_idle_timeout_closed_it(
    device: Device,
) -> None:
    # Nobody may have been looking: the next boot shows it again.
    await device.wait_for_state("currently_active_popup", "help")
    device.client.number_command(device.entities["idle_timeout_delay"].key, 2)
    await device.wait_for_state("idle_timeout_delay", 2.0)
    await device.wait_for_state("currently_active_popup", "none", timeout=6)

    await device.power_cycle()
    await device.wait_for_state("currently_active_popup", "help")


async def test_boots_to_a_page_once_help_was_seen(device: Device) -> None:
    await device.settle(2)
    assert device.state_of("currently_active_popup") == "none"


@pytest.mark.parametrize("swipe", ["up", "down", "left", "right"])
async def test_swipe_closes_help(device: Device, swipe: str) -> None:
    await device.settle(1)
    await device.knob_to_page("media")
    await open_help(device)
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
    # Closing it doesn't move on: the page under it is still there.
    assert device.state_of("current_page") == "media"
    assert device.state_of("currently_active_popup") == "none"


async def test_knob_closes_help(device: Device) -> None:
    await device.settle(1)
    await open_help(device)
    await device.call("test_knob_left")
    await device.wait_for_state("currently_active_popup", "none")
    assert device.state_of("current_page") == "time"


async def test_help_closes_when_idle(device: Device) -> None:
    await device.settle(1)
    device.client.number_command(device.entities["idle_timeout_delay"].key, 2)
    await device.wait_for_state("idle_timeout_delay", 2.0)
    await open_help(device)
    await device.wait_for_state("currently_active_popup", "none", timeout=6)


async def test_help_screen(device: Device, check_screen) -> None:
    await device.settle(1)
    await open_help(device)
    check_screen("help")
