"""Media state reaching all three views.

The time page's panel, the media page and the controls popup.
"""

from __future__ import annotations

import pytest

from conftest import Device
from fake_ha import FakeMediaPlayer
from fake_ha import Track

pytestmark = pytest.mark.asyncio

VIEWS = ["time", "media", "popup"]

# Regions that change on their own: the clock, the position digits (the play/
# pause icon left of them stays visible), and the media page's progress dot.
MASKS = {
    "time": ((30, 20, 330, 135), (138, 318, 250, 338)),
    "media": ((138, 318, 250, 338), (0, 120, 50, 320)),
    "popup": ((138, 137, 250, 155),),
}


async def show(device: Device, view: str) -> None:
    """Bring up `view`, closing the popup first if it's open."""
    if device.state_of("currently_active_popup") != "none":
        await device.tap(180, 28)  # the popup's X
        await device.wait_for_state("currently_active_popup", "none")
        await device.settle(0.6)
    page = "time" if view in ("time", "popup") else "media"
    await device.knob_to_page(page)
    if view == "popup":
        await device.swipe((180, 270), (180, 90))  # swipe up: the controls
        await device.wait_for_state("currently_active_popup", "media_controls")
    await device.settle(1)


async def play_pause(
    device: Device, player: FakeMediaPlayer, source: str
) -> None:
    if source == "remote":  # another app, or HA itself
        player.handle("media_player.media_play_pause", {})
        device.publish(player)
    else:  # the knob's own play/pause button, in the popup
        await show(device, "popup")
        await device.tap(180, 198)
        await device.wait_for_state("currently_active_popup", "none")
    await device.settle(0.5)


@pytest.mark.parametrize("view", VIEWS)
@pytest.mark.parametrize("source", ["local", "remote"])
async def test_play_pause_reaches_view(
    device: Device, check_screen, view: str, source: str
) -> None:
    player = device.add_ha_entity(FakeMediaPlayer(playing=True))
    await device.settle(1)
    await show(device, view)
    check_screen(f"media_playing_{view}", masks=MASKS[view])

    await play_pause(device, player, source)
    assert player.state == "paused"
    await show(device, view)
    check_screen(f"media_paused_{view}", masks=MASKS[view])

    await play_pause(device, player, source)
    assert player.state == "playing"
    await show(device, view)
    check_screen(f"media_playing_{view}", masks=MASKS[view])


@pytest.mark.parametrize("view", VIEWS)
async def test_skip_by_another_remote_reaches_view(
    device: Device, check_screen, view: str
) -> None:
    player = device.add_ha_entity(FakeMediaPlayer(playing=True))
    await device.settle(1)
    await show(device, view)
    player.handle("media_player.media_next_track", {})
    device.publish(player)
    await device.settle(1)
    check_screen(f"media_track2_{view}", masks=MASKS[view])
    player.handle("media_player.media_previous_track", {})
    device.publish(player)
    await device.settle(1)
    check_screen(f"media_playing_{view}", masks=MASKS[view])


@pytest.mark.parametrize(
    ("content_id", "media_type"),
    [
        ("library://track/1", "music"),
        ("library://radio/7", "music"),
        ("library://playlist/3", "music"),
        ("abook-1a2b://audiobook/42", "audiobook"),
        ("library://podcast_episode/9", "podcast"),
        ("spotify://show/5", "other"),
        ("no-scheme", "none"),
    ],
)
async def test_media_type_follows_content_id(
    device: Device, content_id: str, media_type: str
) -> None:
    # The knob shows no media type on screen; HA sees it as "Current Media
    # Type", and it picks the sleep timer and whether mute pauses (audiobooks).
    track = Track("Title", "Artist", "Album", 600, content_id)
    device.add_ha_entity(FakeMediaPlayer(tracks=[track], playing=True))
    await device.wait_for_state("current_media_type", media_type)


async def test_paused_on_connect_shows_position(
    device: Device, check_screen
) -> None:
    # Connecting to a paused player shows where it's paused, not 00:00 / 99:99.
    device.add_ha_entity(FakeMediaPlayer(playing=False, position=42))
    await device.settle(1.5)
    check_screen("media_paused_on_connect_time", masks=MASKS["time"][:1])
