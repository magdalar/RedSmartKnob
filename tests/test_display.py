"""Display settings and content: screen rotation, the time page's weather and
indoor temperature, and the date and time formats."""

from __future__ import annotations

import math
from datetime import datetime

import pytest

from conftest import Device
from fake_ha import FakeMediaPlayer

pytestmark = pytest.mark.asyncio

CENTER = (180, 180)
PLAYLIST_1 = (180, 108)  # unrotated
WEATHER = "weather.not_set_yet"  # the defaults in RedSmartKnob/main.yaml
INDOOR = "sensor.indoor_temp_not_set_yet"

# The time page's date and clock change on their own.
DATE_BOX = (40, 22, 320, 64)
CLOCK_BOX = (30, 64, 330, 128)


def rotated(point: tuple[int, int], degrees: int) -> tuple[int, int]:
    """Where `point` ends up on screen with the UI rotated clockwise by `degrees`."""
    a = math.radians(degrees)
    dx, dy = point[0] - CENTER[0], point[1] - CENTER[1]
    return (round(CENTER[0] + dx * math.cos(a) - dy * math.sin(a)),
            round(CENTER[1] + dx * math.sin(a) + dy * math.cos(a)))


async def set_text(device: Device, object_id: str, value: str) -> None:
    device.client.text_command(device.entities[object_id].key, value)
    await device.wait_for_state(object_id, value)


@pytest.mark.parametrize("degrees", [90, 180, 270])
async def test_rotation(device: Device, check_screen, degrees: int) -> None:
    player = device.add_ha_entity(FakeMediaPlayer())
    await set_text(device, "playlist_1", "library://playlist/1")
    option = f"{degrees}°"
    device.client.select_command(device.entities["screen_rotation"].key, option)
    await device.wait_for_state("screen_rotation", option)
    await device.knob_to_page("playlists")
    await device.settle(1)
    check_screen(f"rotation_{degrees}")

    # Taps follow the rotation: playlist 1's button is where it's drawn.
    device.actions.clear()
    await device.tap(*rotated(PLAYLIST_1, degrees))
    await device.wait_for_action("music_assistant.play_media")
    assert player.playlists_played == ["library://playlist/1"]


async def test_rotation_survives_restart(device: Device) -> None:
    device.client.select_command(device.entities["screen_rotation"].key, "90°")
    await device.wait_for_state("screen_rotation", "90°")
    device.press_button("restart")
    await device.wait_for_restart()
    await device.wait_for_state("screen_rotation", "90°")
    await set_text(device, "playlist_1", "library://playlist/1")
    await device.knob_to_page("playlists")
    await device.settle(1)
    device.actions.clear()
    await device.tap(*rotated(PLAYLIST_1, 90))
    await device.wait_for_action("music_assistant.play_media")


@pytest.mark.parametrize(("unit", "outdoor", "indoor"), [
    ("°C", 21.5, "19.25"),
    ("°F", 70.7, "66.6"),
])
async def test_weather_and_indoor_temperature(device: Device, check_screen, unit: str,
                                              outdoor: float, indoor: str) -> None:
    await device.settle(1)
    device.set_ha_state(WEATHER, "sunny", temperature=outdoor, temperature_unit=unit)
    device.set_ha_state(INDOOR, indoor)
    await device.settle(1)
    check_screen(f"temperatures_{unit[-1]}", masks=(DATE_BOX, CLOCK_BOX))


async def shows_like_literal(device: Device, setting: str, fmt: str,
                             box: tuple[int, int, int, int]) -> bool:
    """Whether `fmt` draws the same as the text Python's strftime makes of it now.

    The knob's clock comes from the fake HA (aioesphomeapi answers with this
    machine's time and zone), so the two agree unless the minute turns over in
    between; then try again.
    """
    for _ in range(3):
        before = datetime.now().strftime(fmt)
        await set_text(device, setting, fmt)
        await device.settle(1.5)
        formatted = device.x.screenshot().crop(box)
        await set_text(device, setting, before)
        await device.settle(1.5)
        literal = device.x.screenshot().crop(box)
        if datetime.now().strftime(fmt) != before:
            continue  # it changed meanwhile
        return formatted == literal
    raise AssertionError(f"{fmt!r} kept changing")


@pytest.mark.parametrize(("setting", "fmt", "box"), [
    ("date_format", "%Y-%m-%d", DATE_BOX),
    ("date_format", "%A %d %B", DATE_BOX),
    ("time_format", "%H:%M", CLOCK_BOX),
    ("time_format", "%I:%M %p", CLOCK_BOX),
])
async def test_date_and_time_formats(device: Device, setting: str, fmt: str,
                                     box: tuple[int, int, int, int]) -> None:
    await device.settle(1)
    assert await shows_like_literal(device, setting, fmt, box)

