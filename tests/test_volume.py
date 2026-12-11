"""Volume and mute.

The controls popup has the knob's only volume control, a slider; mute has no
control on the knob, so it only comes from HA.
"""

from __future__ import annotations

import pytest

from conftest import Device
from conftest import wait_for
from fake_ha import FakeMediaPlayer
from fake_ha import Track

pytestmark = pytest.mark.asyncio

SLIDER_Y = 268
SLIDER_LEFT, SLIDER_RIGHT = 72, 288  # 60% of the screen, centred
POPUP_PROGRESS = ((138, 137, 250, 155),)  # position digits, which tick


def slider_x(percent: float) -> int:
    return round(SLIDER_LEFT + (SLIDER_RIGHT - SLIDER_LEFT) * percent / 100)


async def open_popup(device: Device) -> None:
    await device.swipe((180, 270), (180, 90))  # swipe up: the controls
    await device.wait_for_state("currently_active_popup", "media_controls")
    await device.settle(0.8)


async def wait_for_log(device: Device, text: str, timeout: float = 5) -> None:
    await wait_for(lambda: text in device.log(), timeout, f"log line {text!r}")


@pytest.mark.parametrize("gesture", ["tap", "drag"])
async def test_slider_sets_volume(device: Device, gesture: str) -> None:
    player = device.add_ha_entity(FakeMediaPlayer(playing=True, volume=0.5))
    await device.settle(1)
    await open_popup(device)
    if gesture == "tap":
        await device.tap(slider_x(83), SLIDER_Y)
    else:  # press the knob at 50% and drag it to about 20%
        await device.swipe(
            (slider_x(50), SLIDER_Y), (slider_x(20), SLIDER_Y), duration=0.5
        )
    call = await device.wait_for_action("media_player.volume_set")
    level = float(call.data["volume_level"])
    assert level == pytest.approx(0.83 if gesture == "tap" else 0.20, abs=0.05)
    assert player.volume == level
    # HA's reply
    await wait_for_log(device, f"Current volume: {level * 100:.1f}%")


async def test_remote_volume_change(device: Device, check_screen) -> None:
    player = device.add_ha_entity(FakeMediaPlayer(playing=True, volume=0.5))
    await device.settle(1)
    await open_popup(device)
    player.volume = 0.25
    device.publish(player)
    await wait_for_log(device, "Current volume: 25.0%")
    await device.settle(0.5)
    # slider at 25%, "Vol: 25%"
    check_screen("volume_25_popup", masks=POPUP_PROGRESS)


async def test_remote_mute_and_unmute(device: Device, check_screen) -> None:
    player = device.add_ha_entity(FakeMediaPlayer(playing=True, volume=0.25))
    await device.settle(1)
    await open_popup(device)
    player.muted = True
    device.publish(player)
    await wait_for_log(device, "Muted.")
    await device.settle(0.5)
    # slider at 0, "Mute"
    check_screen("volume_muted_popup", masks=POPUP_PROGRESS)
    assert player.state == "playing"  # music keeps playing when muted

    player.muted = False
    device.publish(player)
    await wait_for_log(device, "Unmuted.")
    await device.settle(0.5)
    check_screen("volume_25_popup", masks=POPUP_PROGRESS)  # back to 25%


async def test_mute_pauses_audiobook(device: Device) -> None:
    book = Track("Chapter 1", "Author", "Book", 1800, "abook-1://audiobook/1")
    player = device.add_ha_entity(FakeMediaPlayer(tracks=[book], playing=True))
    await device.wait_for_state("current_media_type", "audiobook")
    await device.settle(0.5)
    player.muted = True
    device.publish(player)
    await device.wait_for_action("media_player.media_pause")
    assert player.state == "paused"
