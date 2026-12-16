"""Losing and regaining the Home Assistant connection."""

from __future__ import annotations

from PIL import Image
from PIL import ImageChops
import pytest

from conftest import Device
from conftest import wait_for
from fake_ha import FakeMediaPlayer

pytestmark = pytest.mark.asyncio

STATUS_ICON = (168, 338, 192, 357)  # bottom centre: wifi when HA is connected


def status_icon(device: Device) -> Image.Image:
    return device.x.screenshot().crop(STATUS_ICON)


def same(a: Image.Image, b: Image.Image) -> bool:
    return (
        ImageChops.difference(a, b)
        .convert("L")
        .point(lambda v: 255 if v > 24 else 0)
        .histogram()[255]
        == 0
    )


async def wait_for_log(device: Device, text: str, timeout: float = 5) -> None:
    await wait_for(lambda: text in device.log(), timeout, f"log line {text!r}")


async def test_ha_disconnect_and_reconnect(device: Device) -> None:
    player = device.add_ha_entity(FakeMediaPlayer(playing=True))
    await device.wait_for_action("homeassistant.update_entity")
    await device.settle(1)
    connected_icon = status_icon(device)

    await device.disconnect_ha()
    await wait_for_log(device, "Home Assistant disconnected.")
    await device.settle(0.5)
    assert not same(
        status_icon(device), connected_icon
    ), "the status icon didn't change"

    # The controls still work offline, and don't try to reach HA.
    await device.swipe((180, 270), (180, 90))  # swipe up: the controls
    # Offline, the API can't say when the popup is up; allow for a slow redraw.
    await device.settle(2)
    await device.tap(180, 198)  # play/pause in the controls popup
    await device.settle(0.5)
    assert "set_media_play_pause triggered." in device.log()
    # not even tried
    assert "'media_player.media_play_pause' dropped" not in device.log()
    assert player.state == "playing"

    # Meanwhile another remote skips a track. HA has the new state; nothing
    # reaches the knob until it's connected again.
    player.handle("media_player.media_next_track", {})
    device.publish(player)

    await device.connect_ha()
    await wait_for_log(device, "Home Assistant connected.")
    call = await device.wait_for_action("homeassistant.update_entity")
    assert call.data["entity_id"] == player.entity_id
    await wait_for_log(device, "Music track: Track 2")  # caught up with HA
    await device.settle(1)
    assert same(status_icon(device), connected_icon)


@pytest.mark.no_ha
async def test_boots_without_ha(device: Device) -> None:
    await device.settle(3)
    assert device.proc.poll() is None
    assert "Home Assistant connected." not in device.log()
    offline_icon = status_icon(device)

    device.add_ha_entity(FakeMediaPlayer(playing=True))
    await device.connect_ha()
    await device.wait_for_action("homeassistant.update_entity")
    await wait_for_log(device, "Music track: Track 1")
    await device.settle(1)
    assert not same(status_icon(device), offline_icon)


@pytest.mark.no_ha
async def test_now_playing_says_when_ha_is_missing(device: Device) -> None:
    """Without a track, Now Playing says what the knob waits for."""
    await wait_for_log(
        device, "Now playing:  | Not connected | Waiting for Home Assistant"
    )

    # Connected, but no player has named a track.
    await device.connect_ha()
    await wait_for_log(device, "Now playing:  | Nothing playing | ")

    device.add_ha_entity(FakeMediaPlayer(playing=True))
    await wait_for_log(device, "Music track: Track 1")
    await wait_for_log(device, "| Track 1 |")

    # A known track stays while HA is away.
    await device.disconnect_ha()
    await wait_for_log(device, "Home Assistant disconnected.")
    await device.settle(0.5)
    assert device.log().count("Waiting for Home Assistant") == 1


@pytest.mark.no_ha
async def test_play_pause_icon_waits_for_a_track(device: Device) -> None:
    """The small play/pause icons by the track time show only with a track."""
    await device.connect_ha()
    await wait_for_log(device, "Now playing:  | Nothing playing | ")
    await device.settle(0.5)
    assert "Play/pause icon shown" not in device.log()

    device.add_ha_entity(FakeMediaPlayer(playing=True))
    await wait_for_log(device, "Play/pause icon shown")
