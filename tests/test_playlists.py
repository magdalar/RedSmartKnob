"""The playlists page: three shortcut buttons and a shuffle toggle."""

from __future__ import annotations

import pytest

from conftest import Device
from fake_ha import DEFAULT_PLAYER
from fake_ha import FakeMediaPlayer

pytestmark = pytest.mark.asyncio

BUTTONS = {1: (180, 108), 2: (180, 190), 3: (180, 272)}
SHUFFLE_BUTTON = (180, 40)
SHUFFLE_ICON = (160, 22, 200, 58)

PLAYLIST = "library://playlist/42"
SCRIPT = "script.bedtime"


def is_true(value: str) -> bool:
    return value.lower() in ("true", "1", "on")


async def set_text(device: Device, object_id: str, value: str) -> None:
    device.client.text_command(device.entities[object_id].key, value)
    await device.wait_for_state(object_id, value)


async def open_playlists(device: Device, **settings: str) -> None:
    for object_id, value in settings.items():
        await set_text(device, object_id, value)
    await device.knob_to_page("playlists")
    await device.settle(1)


def action_names(device: Device) -> list[str]:
    return [a.service for a in device.actions]


async def test_media_id_plays_playlist(device: Device) -> None:
    player = device.add_ha_entity(FakeMediaPlayer())
    await open_playlists(device, playlist_1=PLAYLIST)
    device.actions.clear()
    await device.tap(*BUTTONS[1])

    call = await device.wait_for_action("music_assistant.play_media")
    assert call.data == {
        "entity_id": DEFAULT_PLAYER,
        "media_id": PLAYLIST,
        "media_type": "playlist",
        "enqueue": "replace",
    }
    # Shuffle is set first, from the setting (off by default).
    names = action_names(device)
    assert names.index("media_player.shuffle_set") < names.index(
        "music_assistant.play_media"
    )
    assert not is_true(
        device.actions_named("media_player.shuffle_set")[0].data["shuffle"]
    )
    assert player.playlists_played == [PLAYLIST]
    assert player.state == "playing"
    await device.wait_for_state("current_page", "time")  # back to the idle page


async def test_music_assistant_username(device: Device) -> None:
    device.add_ha_entity(FakeMediaPlayer())
    await open_playlists(
        device, playlist_1=PLAYLIST, music_assistant_username="aidan"
    )
    device.actions.clear()
    await device.tap(*BUTTONS[1])

    call = await device.wait_for_action("music_assistant.play_media")
    assert call.data == {
        "entity_id": DEFAULT_PLAYER,
        "media_id": PLAYLIST,
        "media_type": "playlist",
        "enqueue": "replace",
        "username": "aidan",
    }


async def test_script_entry_runs_script(device: Device) -> None:
    await open_playlists(device, playlist_2=SCRIPT)
    device.actions.clear()
    await device.tap(*BUTTONS[2])
    call = await device.wait_for_action(SCRIPT)
    assert call.data == {}
    await device.wait_for_state("current_page", "time")
    assert action_names(device) == [SCRIPT]


async def test_empty_slot_does_nothing(device: Device) -> None:
    await open_playlists(device)  # slot 3 is empty by default
    assert device.state_of("playlist_3") == ""
    device.actions.clear()
    await device.tap(*BUTTONS[3])
    await device.wait_for_state("current_page", "time")
    await device.settle(0.5)
    assert device.actions == []


async def test_labels_show_name_or_media_id(
    device: Device, check_screen
) -> None:
    # A name overrides the label; without one, the button shows the media id.
    await open_playlists(
        device,
        playlist_1=PLAYLIST,
        playlist_1_name="Chill Mix",
        playlist_2=SCRIPT,
    )
    check_screen("playlists_named")

    await set_text(device, "playlist_1_name", "")
    await device.settle(0.5)
    check_screen("playlists_unnamed")


async def test_shuffle_button(device: Device) -> None:
    player = device.add_ha_entity(FakeMediaPlayer())
    await open_playlists(device, playlist_1=PLAYLIST)
    icon_off = device.x.screenshot().crop(SHUFFLE_ICON)
    device.actions.clear()

    await device.tap(*SHUFFLE_BUTTON)
    await device.wait_for_state("playlist_shuffle", True)
    call = await device.wait_for_action("media_player.shuffle_set")
    assert call.data["entity_id"] == DEFAULT_PLAYER and is_true(
        call.data["shuffle"]
    )
    assert player.shuffle
    await device.settle(0.5)
    assert device.x.screenshot().crop(SHUFFLE_ICON) != icon_off
    # it doesn't leave the page
    assert device.state_of("current_page") == "playlists"

    # A playlist then plays shuffled.
    device.actions.clear()
    await device.tap(*BUTTONS[1])
    await device.wait_for_action("music_assistant.play_media")
    assert is_true(
        device.actions_named("media_player.shuffle_set")[0].data["shuffle"]
    )
    await device.wait_for_state("current_page", "time")

    # And the button turns it off again.
    await device.knob_to_page("playlists")
    await device.settle(1)
    device.actions.clear()
    await device.tap(*SHUFFLE_BUTTON)
    await device.wait_for_state("playlist_shuffle", False)
    call = await device.wait_for_action("media_player.shuffle_set")
    assert not is_true(call.data["shuffle"])
    await device.settle(0.5)
    assert device.x.screenshot().crop(SHUFFLE_ICON) == icon_off


async def test_shuffle_switch_from_ha(device: Device) -> None:
    device.add_ha_entity(FakeMediaPlayer())
    await open_playlists(device)
    icon_off = device.x.screenshot().crop(SHUFFLE_ICON)
    device.actions.clear()
    device.client.switch_command(device.entities["playlist_shuffle"].key, True)
    call = await device.wait_for_action("media_player.shuffle_set")
    assert is_true(call.data["shuffle"])
    await device.settle(0.5)
    assert device.x.screenshot().crop(SHUFFLE_ICON) != icon_off
