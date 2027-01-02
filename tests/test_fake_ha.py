"""The fake HA entities (tests/fake_ha.py).

Their behaviour, and the loop through the firmware.
"""

from __future__ import annotations

import json
import re

import pytest

from conftest import Device
from conftest import wait_for
from fake_ha import DEFAULT_PLAYER
from fake_ha import FAKE_MA_CONFIG_ENTRY
from fake_ha import FakeFan
from fake_ha import FakeLight
from fake_ha import FakeMediaPlayer
from fake_ha import FakeMusicLibrary
from fake_ha import ha_format
from fake_ha import LibraryItem
from fake_ha import MA_BROWSE_LIMIT
from fake_ha import render_template
from fake_ha import sample_library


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
    player.handle(
        "music_assistant.play_media", {"media_id": "library://playlist/7"}
    )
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


@pytest.mark.parametrize(
    ("speed_count", "requested", "reported"),
    [
        (3, 10, 33),
        (3, 40, 66),
        (3, 67, 100),
        (3, 100, 100),
        (10, 1, 10),
        (10, 45, 50),
        (10, 100, 100),
    ],
)
def test_fan_snaps_to_its_speeds(
    speed_count: int, requested: int, reported: int
) -> None:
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
    await device.swipe((180, 270), (180, 90))  # swipe up: the controls
    await device.wait_for_state("currently_active_popup", "media_controls")
    await device.settle(0.5)
    await device.tap(180, 198)  # play/pause
    await device.wait_for_action("media_player.media_play_pause")
    assert player.state == "paused"
    # The new state reached the firmware.
    await device.settle(0.5)
    assert "Music state changed to: paused" in device.log()


# ----------------------------------------------------------- action responses


def test_render_template_parses_literals_as_ha_does() -> None:
    assert render_template("{{ 20 + 5 }}", {}) == 25
    assert render_template("{{ {'a': [1, 2]} }}", {}) == {"a": [1, 2]}
    assert render_template("hello {{ name }}", {"name": "knob"}) == "hello knob"
    # JSON with true/false/null isn't a Python literal: it stays text.
    assert render_template("{{ {'ok': true} | to_json }}", {}) == '{"ok": true}'
    assert (
        render_template('{{ config_entry_id("media_player.x") }}', {})
        == FAKE_MA_CONFIG_ENTRY
    )


def test_render_template_strict_and_sandboxed() -> None:
    assert render_template("{{ missing }}", {}) == ""
    with pytest.raises(Exception, match="missing"):
        render_template("{{ missing }}", {}, strict=True)
    with pytest.raises(Exception):  # HA's sandbox can't change a list
        render_template("{{ items.append(1) }}", {"items": []})


def test_library_browse_levels() -> None:
    library = FakeMusicLibrary(sample_library(audiobooks=2, albums=1))
    root = library.browse()
    assert [c["media_content_id"] for c in root["children"]][:3] == [
        "artists",
        "albums",
        "tracks",
    ]
    books = library.browse("audiobooks", "music_assistant")
    assert [c["title"] for c in books["children"]] == [
        "Audiobook 1",
        "Audiobook 2",
    ]
    assert (
        books["children"][0]["can_play"]
        and not books["children"][0]["can_expand"]
    )
    assert library.browse("albums", "music_assistant")["children"][0][
        "can_expand"
    ]
    with pytest.raises(LookupError, match="Media not found"):
        library.browse("nonsense", "music_assistant")


def test_library_browse_stops_at_500_items() -> None:
    items = [
        LibraryItem(f"Track {n}", "track", f"library://track/{n}")
        for n in range(600)
    ]
    level = FakeMusicLibrary(items).browse("tracks", "music_assistant")
    assert len(level["children"]) == MA_BROWSE_LIMIT


def test_library_get_library_pages() -> None:
    library = FakeMusicLibrary(sample_library(audiobooks=5))
    data = {"config_entry_id": FAKE_MA_CONFIG_ENTRY, "media_type": "audiobook"}
    page = library.get_library({**data, "offset": 3, "limit": 10})
    assert [i["name"] for i in page["items"]] == ["Audiobook 4", "Audiobook 5"]
    assert page["items"][0]["artists"][0]["name"] == "Author 4"
    with pytest.raises(ValueError, match="numbers"):
        library.get_library({**data, "offset": "0", "limit": "10"})
    with pytest.raises(ValueError, match="config entry"):
        library.get_library({**data, "config_entry_id": "other"})


async def action_response(
    device: Device, action: str, limit: int = 30, response_template: str = ""
) -> str:
    """Have the firmware call `action`; return what it logged.

    Uses the test_ha_action_response hook.
    """
    before = len(device.log())
    await device.call(
        "test_ha_action_response",
        ha_action=action,
        entity_id=DEFAULT_PLAYER,
        limit=limit,
        response_template=response_template,
    )

    def logged() -> str | None:
        m = re.search(r"Action (response|failed): (.*)", device.log()[before:])
        return m and m.group(0)

    line = await wait_for(logged, 10, f"the response to {action}")
    log = device.log()[before:]
    # The knob says what it called before any answer comes back.
    assert (
        -1
        < log.find(f"Calling HA action {action} for {DEFAULT_PLAYER}")
        < log.find(line)
    ), log
    return line


@pytest.mark.asyncio
async def test_firmware_gets_entity_action_response(device: Device) -> None:
    device.add_ha_entity(FakeMediaPlayer(library=FakeMusicLibrary()))
    line = await action_response(device, "media_player.browse_media")
    # The log cuts long lines, so check the start of it.
    assert line.startswith(
        'Action response: {"response":{"%s":{"title":"Music Assistant"'
        % DEFAULT_PLAYER
    ), line
    call = device.actions_named("media_player.browse_media")[-1]
    assert call.data["entity_id"] == DEFAULT_PLAYER


@pytest.mark.asyncio
async def test_firmware_gets_templated_response(device: Device) -> None:
    library = FakeMusicLibrary(sample_library(audiobooks=5))
    device.ha_responders["music_assistant.get_library"] = (
        lambda data: library.get_library(
            {**data, "media_type": "audiobook", "offset": 1}
        )
    )
    # Data templates turn the limit into a number and fill in the config entry;
    # the response template trims the result, and its JSON arrives as text.
    line = await action_response(
        device,
        "music_assistant.get_library",
        limit=2,
        response_template=(
            "{{ {'names': response['items'] | map(attribute='name') | list,"
            " 'more': true} | to_json }}"
        ),
    )
    response = json.loads(line.removeprefix("Action response: "))["response"]
    assert isinstance(response, str), response
    assert json.loads(response) == {
        "names": ["Audiobook 2", "Audiobook 3"],
        "more": True,
    }
    call = device.actions_named("music_assistant.get_library")[-1]
    assert call.data_template["limit"] == "{{ 2 }}"


@pytest.mark.asyncio
async def test_firmware_gets_action_error(device: Device) -> None:
    line = await action_response(device, "music_assistant.get_library")
    assert line == "Action failed: nothing answers music_assistant.get_library"


LETTER_INDEX = [
    {"letter": "#", "offset": 0},
    {"letter": "A", "offset": 30},
    {"letter": "B", "offset": 129},
]


@pytest.mark.asyncio
async def test_ma_command_through_mass_queue(device: Device) -> None:
    """test_ma_command (issue #79): an MA command via mass_queue."""
    sent = []

    def send_command(data: dict) -> dict:
        sent.append(data)
        return {"result": LETTER_INDEX}

    device.ha_responders["mass_queue.send_command"] = send_command
    before = len(device.log())
    await device.call(
        "test_ma_command",
        config_entry_id="mq123",
        command="music/albums/letter_index",
        data="{{ {'sort_field': 'sort_name', 'user': 'aidan'} }}",
        response_template=(
            "{{ response['result'] | map(attribute='offset') | list"
            " | to_json }}"
        ),
    )

    def logged() -> str | None:
        m = re.search(r"MA command part 0: (.*)", device.log()[before:])
        return m and m.group(1)

    part = await wait_for(logged, 10, "the MA command's response")
    # HA parses the rendered list, so it arrives as a list.
    assert json.loads(part)["response"] == [0, 30, 129]
    assert re.search(r"MA command response: \d+ bytes in \d+ ms", device.log())
    # HA renders the data template into the command's arguments.
    assert sent == [
        {
            "config_entry_id": "mq123",
            "command": "music/albums/letter_index",
            "data": {"sort_field": "sort_name", "user": "aidan"},
        }
    ]
