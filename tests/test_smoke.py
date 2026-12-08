"""Smoke test.

The firmware boots on the host platform, talks to HA, draws, and restarts.
"""

from __future__ import annotations

import pytest

from conftest import Device

PLAYER = "media_player.not_set_yet"  # the default `mediaplayer` substitution

# The time page shows the wall clock; ignore the date and digits.
CLOCK = ((30, 20, 330, 135),)

pytestmark = pytest.mark.asyncio


async def test_boots_and_connects(device: Device) -> None:
    call = await device.wait_for_action("homeassistant.update_entity")
    assert call.data["entity_id"] == PLAYER
    assert (PLAYER, None) in device.subscriptions
    assert device.state_of("current_page") == "time"


async def test_idle_screen(device: Device, check_screen) -> None:
    await device.settle(2)
    check_screen("idle", masks=CLOCK)


async def test_restart(device: Device) -> None:
    # The path a settings change takes: the firmware restarts itself, keeps its
    # saved settings, and reconnects.
    await device.wait_for_action("homeassistant.update_entity")
    device.press_button("restart")
    await device.wait_for_restart()
    assert device.boots == 2
    await device.wait_for_action("homeassistant.update_entity")
