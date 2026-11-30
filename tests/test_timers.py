"""Timers. The host build shortens some (tests/host/controls.yaml): the reboot after
an entity setting changes takes 3s instead of 60s, and a sleep-timer minute 1s."""

from __future__ import annotations

import time

import pytest

from conftest import Device
from fake_ha import FakeMediaPlayer

pytestmark = pytest.mark.asyncio

REBOOT_DELAY = 3.0  # reboot_request_delay
SLEEP_TIMER_MINUTE = 1.0  # sleep_timer_minute_ms


async def test_setting_change_reboots_after_delay(device: Device) -> None:
    await device.wait_for_action("homeassistant.update_entity")
    device.client.text_command(device.entities["music_assistant_media_player_entity"].key,
                               "media_player.kitchen")
    start = time.monotonic()
    await device.wait_for_restart(timeout=REBOOT_DELAY + 12)
    # Loose at the top: a loaded machine can add seconds, and it only needs to
    # be far from the 60 s the devices wait.
    assert REBOOT_DELAY <= time.monotonic() - start < REBOOT_DELAY + 10


async def test_music_sleep_timer_pauses_playback(device: Device) -> None:
    player = device.add_ha_entity(FakeMediaPlayer(playing=True))
    await device.settle(1)
    device.client.number_command(device.entities["sleep_timer__music_auto-pause_after"].key, 1)
    start = time.monotonic()
    await device.wait_for_action("media_player.media_pause", timeout=SLEEP_TIMER_MINUTE + 4)
    assert SLEEP_TIMER_MINUTE <= time.monotonic() - start < SLEEP_TIMER_MINUTE + 2
    assert player.state == "paused"
