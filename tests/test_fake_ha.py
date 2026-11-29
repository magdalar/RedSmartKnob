"""The fake HA entities (tests/fake_ha.py): their behaviour, and the loop through the firmware."""

from __future__ import annotations

import pytest

from conftest import Device
from fake_ha import FakeFan, FakeLight, FakeMediaPlayer, ha_format


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_ha_format() -> None:
    assert ha_format(True) == "on"
    assert ha_format(False) == "off"
    assert ha_format(0.4) == "0.4"
    assert ha_format(245) == "245"
    assert ha_format([255, 128, 0]) == "(255, 128, 0)"
    assert ha_format(None) is None


def test_player_play_pause_reports_position() -> None:
    clock = Clock()
    player = FakeMediaPlayer(clock=clock)
    assert player.state == "paused"
    player.handle("media_player.media_play_pause", {})
    assert player.state == "playing"
    clock.now += 30
    # While playing, the reported position stays put; the firmware counts.
    assert player.attributes["media_position"] == 0
    player.handle("media_player.media_pause", {})
    assert player.state == "paused"
    assert player.attributes["media_position"] == 30


def test_player_tracks() -> None:
    player = FakeMediaPlayer(playing=True)
    first = player.attributes["media_title"]
    player.handle("media_player.media_next_track", {})
    assert player.attributes["media_title"] != first
    assert player.attributes["media_position"] == 0
    player.handle("media_player.media_previous_track", {})
    player.handle("media_player.media_previous_track", {})  # stays on the first
    assert player.attributes["media_title"] == first
    assert player.state == "playing"


def test_player_volume_mute_shuffle() -> None:
    player = FakeMediaPlayer()
    player.handle("media_player.volume_set", {"volume_level": "0.83"})
    player.handle("media_player.volume_mute", {"is_volume_muted": "true"})
    player.handle("media_player.shuffle_set", {"shuffle": "true"})
    assert player.attributes["volume_level"] == 0.83
    assert ha_format(player.attributes["is_volume_muted"]) == "on"
    assert player.shuffle


def test_player_play_media_starts_playlist() -> None:
    player = FakeMediaPlayer()
    player.handle("media_player.media_next_track", {})
    player.handle("music_assistant.play_media", {"media_id": "library://playlist/7"})
    assert player.playlists_played == ["library://playlist/7"]
    assert player.state == "playing"
    assert player.index == 0


def test_player_ignores_unknown_actions() -> None:
    assert not FakeMediaPlayer().handle("media_player.repeat_set", {})


def test_light() -> None:
    light = FakeLight(rgb_color=(255, 0, 0))
    assert light.state == "off"
    assert light.attributes["brightness"] is None  # HA drops it while off
    light.handle("light.turn_on", {"brightness_pct": "50"})
    assert light.state == "on"
    assert light.attributes == {"brightness": 128, "rgb_color": (255, 0, 0)}
    light.handle("light.toggle", {})
    assert light.state == "off"


@pytest.mark.parametrize(("speed_count", "requested", "reported"), [
    (3, 10, 33), (3, 40, 66), (3, 67, 100), (3, 100, 100),
    (10, 1, 10), (10, 45, 50), (10, 100, 100),
])
def test_fan_snaps_to_its_speeds(speed_count: int, requested: int, reported: int) -> None:
    fan = FakeFan(speed_count=speed_count)
    fan.handle("fan.turn_on", {"percentage": str(requested)})
    assert (fan.state, fan.attributes["percentage"]) == ("on", reported)
    assert fan.attributes["percentage_step"] == 100 / speed_count


def test_fan_on_off() -> None:
    fan = FakeFan(speed_count=3, speed=1)
    fan.handle("fan.turn_on", {})  # resumes its last speed
    assert fan.attributes["percentage"] == 33
    fan.handle("fan.turn_off", {})
    assert (fan.state, fan.attributes["percentage"]) == ("off", 0)
    fan.handle("fan.turn_on", {"percentage": "66"})
    fan.handle("fan.turn_on", {"percentage": "0"})  # 0% turns it off, as in HA
    assert fan.state == "off"
    fan.handle("fan.toggle", {})
    assert fan.attributes["percentage"] == 66


@pytest.mark.asyncio
async def test_firmware_action_updates_fake_entity(device: Device) -> None:
    player = device.add_ha_entity(FakeMediaPlayer(playing=True))
    await device.settle(1)
    await device.tap(180, 180)  # opens the media controls popup
    await device.wait_for_state("currently_active_popup", "media_controls")
    await device.settle(0.5)
    await device.tap(180, 198)  # play/pause
    await device.wait_for_action("media_player.media_play_pause")
    assert player.state == "paused"
    # The new state reached the firmware.
    await device.settle(0.5)
    assert "Music state changed to: paused" in device.log()
