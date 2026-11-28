"""UI regression tests: the RedSmartKnob app on the host platform, driven by a fake HA."""

from __future__ import annotations

import pytest

from conftest import Device

PLAYER = "media_player.not_set_yet"  # the default `mediaplayer` substitution

# The time page shows the wall clock; ignore the date and digits.
CLOCK = ((60, 25, 300, 130),)
# While playing, the position label ("01:03 / 04:05") ticks every second.
PROGRESS = ((100, 318, 260, 342),)

NOW_PLAYING = dict(
    media_title="Test Track",
    media_artist="Test Artist",
    media_album_name="Test Album",
    media_content_id="library://track/1",
    media_duration=245,
    media_position=61,
    volume_level=0.4,
    is_volume_muted="False",
)

pytestmark = pytest.mark.asyncio


async def test_boots_without_errors(device: Device) -> None:
    await device.settle(2)
    assert device.errors() == []
    assert device.state_of("current_page") == "time"


async def test_subscribes_to_media_player(device: Device) -> None:
    await device.settle(2)
    for attribute in (None, "media_title", "media_artist", "media_album_name",
                      "media_position", "media_duration", "volume_level"):
        assert (PLAYER, attribute) in device.subscriptions


async def test_requests_entity_update_on_connect(device: Device) -> None:
    call = await device.wait_for_action("homeassistant.update_entity")
    assert call.data["entity_id"] == PLAYER


async def test_idle_screen(device: Device, check_screen) -> None:
    await device.settle(2)
    check_screen("idle", masks=CLOCK)


async def test_now_playing(device: Device, check_screen) -> None:
    await device.settle(1)
    device.set_ha_state(PLAYER, "playing", **NOW_PLAYING)
    await device.settle(2)
    assert device.errors() == []
    check_screen("now_playing", masks=CLOCK + PROGRESS)


async def test_paused(device: Device, check_screen) -> None:
    # Known quirk, kept in the golden image: in controls mode the position label
    # is only refreshed by the 1s tick while playing (mediaplayer.yaml), so a
    # knob that connects while the player is paused shows 00:00 / 99:99.
    await device.settle(1)
    device.set_ha_state(PLAYER, "paused", **NOW_PLAYING)
    await device.settle(2)
    check_screen("paused", masks=CLOCK)


@pytest.mark.parametrize("page", ["media", "playlists", "light_fan"])
async def test_page_renders(device: Device, check_screen, page: str) -> None:
    await device.settle(1)
    device.set_ha_state(PLAYER, "playing", **NOW_PLAYING)
    await device.call("test_navigate_to", page=page)
    await device.wait_for_state("current_page", page)
    await device.settle(1.5)
    assert device.errors() == []
    check_screen(f"page_{page}", masks=CLOCK + PROGRESS)


async def test_knob_cycles_pages(device: Device) -> None:
    # navigate_left steps forward through ui_pages, navigate_right back. The
    # light/fan page is off by default.
    await device.settle(1)
    for page in ["media", "playlists", "time"]:
        await device.call("test_knob_left")
        await device.wait_for_state("current_page", page)
    await device.call("test_knob_right")
    await device.wait_for_state("current_page", "playlists")


async def test_tap_opens_media_controls(device: Device, check_screen) -> None:
    await device.settle(1)
    device.set_ha_state(PLAYER, "paused", **NOW_PLAYING)
    await device.settle(1)
    await device.tap(180, 180)
    await device.wait_for_state("currently_active_popup", "media_controls")
    await device.settle(1)
    check_screen("media_controls")


async def test_swipe_changes_page(device: Device) -> None:
    # Keep clear of the volume arc along the media page's left edge: a drag
    # that starts on it adjusts the volume instead.
    await device.settle(1)
    await device.swipe((270, 180), (90, 180))
    await device.wait_for_state("current_page", "media")
    await device.settle(1)
    await device.swipe((90, 180), (270, 180))
    await device.wait_for_state("current_page", "time")


async def test_swipe_up_opens_media_controls(device: Device) -> None:
    await device.settle(1)
    await device.swipe((180, 270), (180, 90))
    await device.wait_for_state("currently_active_popup", "media_controls")


async def open_media_controls(device: Device) -> None:
    await device.settle(1)
    device.set_ha_state(PLAYER, "paused", **NOW_PLAYING)
    await device.settle(0.5)
    await device.tap(180, 180)
    await device.wait_for_state("currently_active_popup", "media_controls")
    await device.settle(0.5)


@pytest.mark.parametrize(("x", "action"), [
    (75, "media_player.media_previous_track"),
    (180, "media_player.media_play_pause"),
    (285, "media_player.media_next_track"),
])
async def test_media_control_buttons(device: Device, x: int, action: str) -> None:
    await open_media_controls(device)
    await device.tap(x, 198)
    call = await device.wait_for_action(action)
    assert call.data["entity_id"] == PLAYER


async def test_play_pause_closes_popup(device: Device) -> None:
    await open_media_controls(device)
    await device.tap(180, 198)
    await device.wait_for_state("currently_active_popup", "none")


async def test_close_button(device: Device) -> None:
    await open_media_controls(device)
    await device.tap(180, 28)
    await device.wait_for_state("currently_active_popup", "none")
    assert not device.actions_named("media_player.media_play_pause")


async def test_volume_slider(device: Device) -> None:
    # The slider spans x 72..288 (60% of 360, centred); 252 is about 83%.
    await open_media_controls(device)
    await device.tap(252, 268)
    call = await device.wait_for_action("media_player.volume_set")
    assert call.data["entity_id"] == PLAYER
    assert 0.75 < float(call.data["volume_level"]) < 0.9
