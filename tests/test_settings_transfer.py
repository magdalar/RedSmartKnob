"""Settings import/export (RedSmartKnob/include/settings_transfer.h).

On the devices it is served at http://<knob>/settings; the host build has no
HTTP server, so these tests call the same code through API test hooks
(test_export_settings / test_import_settings in tests/host/controls.yaml).
With --device they go to the knob's /settings.json instead (real_device.py).
"""

from __future__ import annotations

import json

from aioesphomeapi import EntityCategory
import pytest

from conftest import Device
from test_entities import command
from test_entities import SAVED_SETTINGS
from test_entities import THEME_COLOUR
from test_entities import theme_colour

pytestmark = pytest.mark.asyncio


async def export(device: Device) -> dict:
    return await device.call_for_response("test_export_settings")


async def import_(device: Device, document: object) -> dict:
    text = document if isinstance(document, str) else json.dumps(document)
    return await device.call_for_response("test_import_settings", settings=text)


def esphome_object_id(name: str) -> str:
    """The knob's own object id for an entity name (ESPHome's str_sanitize of
    str_snake_case), which the settings file uses. It differs from the test
    client's: "Light⁄Fan Page: Enabled" is light___fan_page__enabled, one "_"
    per byte of "⁄"."""
    return "".join(
        c
        if c.isascii() and (c.isalnum() or c in "-_")
        else "_" * len(c.encode())
        for c in name.lower().replace(" ", "_")
    )


# The test client's object ids of SAVED_SETTINGS, as the settings file has them.
def file_ids(device: Device, object_ids: object) -> set[str]:
    return {esphome_object_id(device.entities[o].name) for o in object_ids}


def settings_file(**settings: object) -> dict:
    return {
        "format": "red-smart-knob-settings",
        "version": 1,
        "settings": settings,
    }


async def test_export_covers_exactly_the_config_entities(
    device: Device,
) -> None:
    # Every entity HA lists under Configuration is in the file, and nothing else.
    await device.settle(1)
    exported = await export(device)
    assert exported["format"] == "red-smart-knob-settings"
    assert exported["version"] == 1
    assert exported["device"]  # the knob's name, with its MAC suffix
    config = {
        object_id: esphome_object_id(e.name)
        for object_id, e in device.entities.items()
        if e.entity_category == EntityCategory.CONFIG
    }
    assert set(exported["settings"]) == set(config.values())
    for object_id, key in config.items():
        if not isinstance(
            exported["settings"][key], dict
        ):  # lights are checked elsewhere
            assert exported["settings"][key] == device.state_of(
                object_id
            ), object_id


async def test_import_restores_settings(device: Device) -> None:
    await device.settle(1)
    defaults = await export(device)

    for object_id, value in SAVED_SETTINGS:
        command(device, object_id, value)
        await device.wait_for_state(object_id, value)
    device.client.light_command(
        device.entities["theme_accent_color"].key, state=True, rgb=THEME_COLOUR
    )
    await device.settle(1)
    changed = await export(device)
    assert changed["settings"] != defaults["settings"]

    # Back to the defaults: everything SAVED_SETTINGS touched changes back.
    result = await import_(device, defaults)
    assert result["ok"], result
    assert result["unknown"] == [] and result["invalid"] == []
    assert result["missing"] == [] and result["renamed"] == []
    assert set(result["changed"]) == file_ids(
        device, [o for o, _ in SAVED_SETTINGS] + ["theme_accent_color"]
    )
    await device.settle(1)
    assert (await export(device))["settings"] == defaults["settings"]

    # And forward again, kept across a restart.
    result = await import_(device, changed)
    assert result["ok"], result
    await device.settle(1)
    device.press_button("restart")
    await device.wait_for_restart()
    await device.settle(1)
    for object_id, value in SAVED_SETTINGS:
        assert device.state_of(object_id) == value, object_id
    assert theme_colour(device) == THEME_COLOUR

    # Importing the same file again changes nothing.
    result = await import_(device, changed)
    assert result["changed"] == []


async def test_import_skips_unknown_and_invalid_settings(
    device: Device,
) -> None:
    await device.settle(1)
    result = await import_(
        device,
        settings_file(
            not_on_this_knob=1,
            screen_timeout_delay="soon",  # not a number
            idle_timeout_delay=10_000,  # out of range
            screen_rotation="45°",  # not an option
            display_album_art="yes",  # not a bool
            theme_accent_color={"rgb": [2, 0, 0]},
            playlist_shuffle=True,
        ),
    )
    assert result["ok"], result
    assert result["unknown"] == ["not_on_this_knob"]
    assert sorted(result["invalid"]) == sorted(
        [
            "screen_timeout_delay",
            "idle_timeout_delay",
            "screen_rotation",
            "display_album_art",
            "theme_accent_color",
        ]
    )
    assert result["changed"] == ["playlist_shuffle"]
    await device.wait_for_state("playlist_shuffle", True)


@pytest.mark.parametrize(
    "document",
    [
        "not json",
        settings_file(screen_timeout_delay=120) | {"format": "something-else"},
        settings_file(screen_timeout_delay=120) | {"version": 99},
        {"format": "red-smart-knob-settings", "version": 1},
    ],
)
async def test_import_rejects_other_files(
    device: Device, document: object
) -> None:
    device.expect_errors(
        r"\[json"
    )  # the JSON parser's own error, for "not json"
    await device.settle(1)
    before = device.state_of("screen_timeout_delay")
    result = await import_(device, document)
    assert not result["ok"]
    assert result["error"]
    assert result["changed"] == []
    assert device.state_of("screen_timeout_delay") == before


async def test_imported_entity_setting_reboots_and_is_used(
    device: Device,
) -> None:
    # Entity settings ask for a reboot when changed, imported ones too.
    await device.wait_for_action("homeassistant.update_entity")
    result = await import_(
        device,
        settings_file(
            music_assistant_media_player_entity="media_player.kitchen"
        ),
    )
    assert result["changed"] == ["music_assistant_media_player_entity"]
    await device.wait_for_restart(timeout=10)
    await device.wait_for_state(
        "music_assistant_media_player_entity", "media_player.kitchen"
    )
    call = await device.wait_for_action("homeassistant.update_entity")
    assert call.data["entity_id"] == "media_player.kitchen"


async def test_import_lists_settings_the_file_lacks(device: Device) -> None:
    # A setting added since the file was made keeps its value, and is listed.
    await device.settle(1)
    everything = set((await export(device))["settings"])
    result = await import_(device, settings_file(playlist_shuffle=True))
    assert result["changed"] == ["playlist_shuffle"]
    assert set(result["missing"]) == everything - {"playlist_shuffle"}


@pytest.mark.host_only("the renames are added by tests/host/controls.yaml")
async def test_import_follows_renamed_settings_and_options(
    device: Device,
) -> None:
    # tests/host/controls.yaml adds the renames: older_shuffle -> old_shuffle ->
    # playlist_shuffle, and the idle page option old_playlists -> playlists.
    await device.settle(1)
    result = await import_(
        device,
        settings_file(older_shuffle=True, idle_page_preference="old_playlists"),
    )
    assert result["ok"], result
    assert sorted(result["changed"]) == [
        "idle_page_preference",
        "playlist_shuffle",
    ]
    assert result["renamed"] == ["older_shuffle -> playlist_shuffle"]
    assert result["unknown"] == [] and result["invalid"] == []
    assert "playlist_shuffle" not in result["missing"]
    await device.wait_for_state("playlist_shuffle", True)
    await device.wait_for_state("idle_page_preference", "playlists")


@pytest.mark.host_only("the renames are added by tests/host/controls.yaml")
async def test_import_prefers_the_current_name(device: Device) -> None:
    # A file with both the old and the current name uses the current one.
    await device.settle(1)
    result = await import_(
        device, settings_file(old_shuffle=False, playlist_shuffle=True)
    )
    assert result["changed"] == ["playlist_shuffle"]
    assert result["renamed"] == []
    await device.wait_for_state("playlist_shuffle", True)
