"""Timers.

The host build shortens some (tests/host/controls.yaml): the reboot after an
entity setting changes takes 3s instead of 60s, and a sleep-timer minute 1s.
"""

from __future__ import annotations

import time

import pytest

from conftest import Device
from fake_ha import FakeMediaPlayer
from fake_ha import Track

pytestmark = pytest.mark.asyncio

REBOOT_DELAY = 3.0  # reboot_request_delay
SLEEP_TIMER_MINUTE = 1.0  # sleep_timer_minute_ms


async def test_setting_change_reboots_after_delay(device: Device) -> None:
    await device.wait_for_action("homeassistant.update_entity")
    device.client.text_command(
        device.entities["music_assistant_media_player_entity"].key,
        "media_player.kitchen",
    )
    start = time.monotonic()
    await device.wait_for_restart(timeout=REBOOT_DELAY + 12)
    # Loose at the top: a loaded machine can add seconds, and it only needs to
    # be far from the 60 s the devices wait.
    assert REBOOT_DELAY <= time.monotonic() - start < REBOOT_DELAY + 10


async def test_music_sleep_timer_pauses_playback(device: Device) -> None:
    player = device.add_ha_entity(FakeMediaPlayer(playing=True))
    await device.settle(1)
    device.client.number_command(
        device.entities["sleep_timer__music_auto-pause_after"].key, 1
    )
    start = time.monotonic()
    await device.wait_for_action(
        "media_player.media_pause", timeout=SLEEP_TIMER_MINUTE + 4
    )
    assert (
        SLEEP_TIMER_MINUTE <= time.monotonic() - start < SLEEP_TIMER_MINUTE + 2
    )
    assert player.state == "paused"


# The screen and idle timeouts are real-time; the host build lowers the
# shortest screen timeout to 2 s (screen_timeout_secs_min, 10 s on the devices).
SCREEN_TIMEOUT = 3


async def set_number(device: Device, object_id: str, value: float) -> None:
    device.client.number_command(device.entities[object_id].key, value)
    await device.wait_for_state(object_id, value)


@pytest.mark.parametrize("idle_timeout", [2, 4])
async def test_idle_timeout_returns_to_idle_page(
    device: Device, idle_timeout: int
) -> None:
    await set_number(device, "idle_timeout_delay", idle_timeout)
    await device.knob_to_page("playlists")
    start = time.monotonic()  # the last knob step restarted the idle timer
    await device.wait_for_state(
        "current_page", "time", timeout=idle_timeout + 4
    )
    assert idle_timeout - 0.5 <= time.monotonic() - start < idle_timeout + 3


async def test_idle_timeout_closes_popup(device: Device) -> None:
    await set_number(device, "idle_timeout_delay", 2)
    await device.knob_to_page("media")
    await device.double_tap(180, 180)
    await device.wait_for_state("currently_active_popup", "media_controls")
    await device.wait_for_state("currently_active_popup", "none", timeout=6)
    await device.wait_for_state("current_page", "time")


async def screen_times_out(device: Device) -> None:
    await set_number(device, "screen_timeout_delay", SCREEN_TIMEOUT)
    start = time.monotonic()
    await device.wait_for_state(
        "display_backlight", False, timeout=SCREEN_TIMEOUT + 5
    )
    assert SCREEN_TIMEOUT - 0.5 <= time.monotonic() - start < SCREEN_TIMEOUT + 4


async def test_screen_timeout_and_touch_wake(device: Device) -> None:
    await device.settle(1)
    assert device.state_of("display_backlight") is True
    await device.knob_to_page("media")
    await screen_times_out(device)

    # A tap wakes the screen, and doesn't press what it landed on: on the
    # media page, a double tap opens the controls popup. (The first tap only
    # wakes it; the second alone is a single tap.)
    await device.double_tap(180, 180)
    await device.wait_for_state("display_backlight", True)
    await device.settle(1)
    assert device.state_of("currently_active_popup") == "none"

    # Once awake, taps work as usual.
    await device.double_tap(180, 180)
    await device.wait_for_state("currently_active_popup", "media_controls")


async def test_knob_wakes_screen(device: Device) -> None:
    # The first turn only wakes the screen; the next one changes page.
    await device.settle(1)
    await screen_times_out(device)
    await device.call("test_knob_left")
    await device.wait_for_state("display_backlight", True)
    await device.settle(1)
    assert device.state_of("current_page") == "time"
    await device.call("test_knob_left")
    await device.wait_for_state("current_page", "media")


async def test_audiobook_sleep_timer_pauses_playback(device: Device) -> None:
    book = Track("Chapter 1", "Author", "Book", 3600, "library://audiobook/7")
    player = device.add_ha_entity(FakeMediaPlayer(tracks=[book], playing=True))
    await device.wait_for_state("current_media_type", "audiobook")
    await set_number(device, "sleep_timer__music_auto-pause_after", 0)
    await set_number(device, "sleep_timer__audibook_auto-pause_after", 1)
    await device.wait_for_action(
        "media_player.media_pause", timeout=SLEEP_TIMER_MINUTE + 4
    )
    assert player.state == "paused"


async def test_music_sleep_timer_leaves_audiobooks_alone(
    device: Device,
) -> None:
    book = Track("Chapter 1", "Author", "Book", 3600, "library://audiobook/7")
    player = device.add_ha_entity(FakeMediaPlayer(tracks=[book], playing=True))
    await device.wait_for_state("current_media_type", "audiobook")
    await set_number(device, "sleep_timer__music_auto-pause_after", 1)
    await device.settle(SLEEP_TIMER_MINUTE + 2)
    assert device.actions_named("media_player.media_pause") == []
    assert player.state == "playing"


async def test_pausing_cancels_sleep_timer(device: Device) -> None:
    player = device.add_ha_entity(FakeMediaPlayer(playing=True))
    await device.settle(1)
    await set_number(device, "sleep_timer__music_auto-pause_after", 3)
    await device.settle(1)
    player.handle("media_player.media_pause", {})  # paused from another app
    device.publish(player)
    await device.settle(3 * SLEEP_TIMER_MINUTE + 1)
    assert device.actions_named("media_player.media_pause") == []


async def test_changes_while_screen_off_show_on_wake(
    device: Device, check_screen
) -> None:
    # LVGL is paused while the screen is off; what changed meanwhile must be
    # drawn once it wakes. Same view and masks as test_media's skip test.
    player = device.add_ha_entity(FakeMediaPlayer(playing=True))
    await device.settle(1)
    await screen_times_out(device)
    player.handle("media_player.media_next_track", {})
    device.publish(player)
    await device.settle(1)
    await device.tap(180, 180)
    await device.wait_for_state("display_backlight", True)
    await device.settle(1)
    assert device.state_of("current_page") == "time"
    check_screen(
        "media_track2_time", masks=((30, 20, 330, 135), (138, 318, 250, 338))
    )


async def test_backlight_switched_from_ha(device: Device) -> None:
    # The backlight's own on/off pauses and resumes the UI, however it's
    # switched.
    await device.settle(1)
    key = device.entities["display_backlight"].key
    device.client.light_command(key, state=False)
    await device.wait_for_state("display_backlight", False)
    await device.settle(0.5)
    device.client.light_command(key, state=True)
    await device.wait_for_state("display_backlight", True)
    await device.settle(0.5)
    # The UI runs again: a swipe up opens the popup.
    await device.swipe((180, 270), (180, 90))
    await device.wait_for_state("currently_active_popup", "media_controls")
