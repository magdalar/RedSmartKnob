"""The device's own entities, as HA sees them, and their saved values."""

from __future__ import annotations

import json

import pytest

from conftest import Device
from conftest import GOLDEN_DIR

pytestmark = pytest.mark.asyncio

# Every saved setting except the entity settings (tests/test_settings.py), with
# a value other than its default: (object id, value).
SAVED_SETTINGS = [
    ("date_format", "%d/%m"),
    ("time_format", "%H:%M"),
    ("homeassistant_base_uri", "http://ha.example:8123"),
    ("playlist_1", "library://playlist/1"),
    ("playlist_1_name", "Morning"),
    ("playlist_2", "script.evening_music"),
    ("playlist_2_name", "Evening"),
    ("playlist_3", "library://playlist/3"),
    ("playlist_3_name", "Focus"),
    ("light_fan_page__light_name__optional_", "Desk"),
    ("light_fan_page__fan_label__optional_", "Ceiling"),
    ("screen_timeout_delay", 120.0),
    ("idle_timeout_delay", 30.0),
    ("sleep_timer__audibook_auto-pause_after", 45.0),
    ("sleep_timer__music_auto-pause_after", 15.0),
    ("idle_page_preference", "playlists"),
    ("screen_rotation", "180°"),
    ("light_fan_page__enabled", True),
    ("library_page__enabled", True),
    ("playlist_shuffle", True),
    ("display_album_art", False),
]
THEME_COLOUR = (1.0, 0.0, 0.5)  # theme_accent_color, an RGB light


def command(device: Device, object_id: str, value: object) -> None:
    entity = device.entities[object_id]
    kind = type(entity).__name__
    if kind == "TextInfo":
        device.client.text_command(entity.key, value)
    elif kind == "NumberInfo":
        device.client.number_command(entity.key, value)
    elif kind == "SelectInfo":
        device.client.select_command(entity.key, value)
    elif kind == "SwitchInfo":
        device.client.switch_command(entity.key, value)
    else:
        raise TypeError(f"{object_id}: {kind}")


def theme_colour(device: Device) -> tuple[float, float, float]:
    state = device.states[device.entities["theme_accent_color"].key]
    return round(state.red, 2), round(state.green, 2), round(state.blue, 2)


async def test_saved_settings_survive_restart(device: Device) -> None:
    await device.settle(1)
    for object_id, value in SAVED_SETTINGS:
        assert (
            device.state_of(object_id) != value
        ), f"{object_id} already has the test value"
        command(device, object_id, value)
        await device.wait_for_state(object_id, value)
    device.client.light_command(
        device.entities["theme_accent_color"].key, state=True, rgb=THEME_COLOUR
    )
    await device.settle(1)
    assert theme_colour(device) == THEME_COLOUR

    device.press_button("restart")
    await device.wait_for_restart()
    await device.settle(1)
    lost = {
        object_id: (value, device.state_of(object_id))
        for object_id, value in SAVED_SETTINGS
        if device.state_of(object_id) != value
    }
    assert lost == {}, "settings lost in the restart (wanted, got)"
    assert theme_colour(device) == THEME_COLOUR


# What HA sees of an entity, beyond its type and name. Text max_length is left
# out because tests/host/controls.yaml shortens it.
DESCRIBED = (
    "entity_category",
    "icon",
    "unit_of_measurement",
    "device_class",
    "state_class",
    "disabled_by_default",
    "options",
    "min_value",
    "max_value",
    "step",
    "mode",
    "supported_color_modes",
)


def describe(entity: object) -> dict[str, object]:
    out: dict[str, object] = {
        "type": type(entity).__name__.removesuffix("Info"),
        "name": entity.name,
    }
    for attr in DESCRIBED:
        value = getattr(entity, attr, None)
        if value is None or value == "" or value == []:
            continue
        if hasattr(value, "name"):  # enums
            value = value.name
        elif isinstance(value, list):
            value = [v.name if hasattr(v, "name") else v for v in value]
        out[attr] = value
    return out


@pytest.mark.host_only("the devices have their own hardware entities")
async def test_entities_match_snapshot(
    device: Device, request: pytest.FixtureRequest
) -> None:
    # Changes to the entities are fine, but should be deliberate: they show up
    # here for review. After an intended change: scripts/test.sh --
    # --update-golden, check the diff, and say so in the PR.
    actual = {
        object_id: describe(e)
        for object_id, e in sorted(device.entities.items())
    }
    path = GOLDEN_DIR / "entities.json"
    text = (
        json.dumps(actual, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    )
    if request.config.getoption("--update-golden") or not path.exists():
        path.write_text(text)
        if not request.config.getoption("--update-golden"):
            pytest.fail(f"no snapshot yet; wrote {path}, check it and rerun")
        return
    expected = json.loads(path.read_text())
    added = sorted(set(actual) - set(expected))
    removed = sorted(set(expected) - set(actual))
    changed = {
        k: {"was": expected[k], "now": actual[k]}
        for k in sorted(set(actual) & set(expected))
        if actual[k] != expected[k]
    }
    assert not (added or removed or changed), json.dumps(
        {"added": added, "removed": removed, "changed": changed},
        indent=2,
        ensure_ascii=False,
    )
