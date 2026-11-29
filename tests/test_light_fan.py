"""The light/fan page."""

from __future__ import annotations

import math

import pytest

from conftest import Device
from fake_ha import DEFAULT_FAN, FakeFan

pytestmark = pytest.mark.asyncio

CENTER = (180, 180)
ARC_RADIUS = 161  # centre line of the 94%-wide arcs, 15px thick


def fan_arc_point(value: float) -> tuple[int, int]:
    """Where `value` (0-100) sits on the fan arc: reversed, 0 at 45deg, 100 at 315deg."""
    angle = math.radians(45 - 90 * value / 100)  # LVGL angles: 0 = 3 o'clock, clockwise
    return (round(CENTER[0] + ARC_RADIUS * math.cos(angle)),
            round(CENTER[1] + ARC_RADIUS * math.sin(angle)))


async def drag_fan_arc(device: Device, start: float, end: float, steps: int = 40) -> None:
    """Press the arc's knob at `start` and drag it along the arc to `end`."""
    device.x.press(*fan_arc_point(start))
    for i in range(1, steps + 1):
        await device.settle(0.01)
        device.x.move(*fan_arc_point(start + (end - start) * i / steps))
    await device.settle(0.1)
    device.x.release()


async def open_light_fan_page(device: Device) -> None:
    device.client.switch_command(device.entities["light_fan_page__enabled"].key, True)
    await device.wait_for_state("light_fan_page__enabled", True)
    await device.settle(0.5)
    for page in ("media", "playlists", "light_fan"):
        await device.swipe((270, 180), (90, 180))
        await device.wait_for_state("current_page", page)
        await device.settle(0.6)


# Drags land a couple of percent from the target, so targets keep clear of the
# points where the nearest speed changes.
@pytest.mark.parametrize(("speed_count", "drag_to", "sent", "speed"), [
    (3, 40, 33, 1),    # nearest speed is low
    (3, 60, 66, 2),    # medium: 66, not 67, which HA would round up to high
    (3, 12, None, 0),  # nearest is off
    (10, 41, 40, 4),
    (10, 71, 70, 7),
])
async def test_fan_arc_snaps_to_fan_speeds(device: Device, speed_count: int, drag_to: int,
                                           sent: int | None, speed: int) -> None:
    fan = device.add_ha_entity(FakeFan(DEFAULT_FAN, on=True, speed_count=speed_count))
    await open_light_fan_page(device)
    await drag_fan_arc(device, 100, drag_to)
    if sent is None:
        await device.wait_for_action("fan.turn_off")
        assert fan.state == "off"
    else:
        call = await device.wait_for_action("fan.turn_on")
        assert int(call.data["percentage"]) == sent
        assert (fan.state, fan.speed) == ("on", speed)


async def test_fan_arc_without_speed_steps(device: Device) -> None:
    # A fan that doesn't report percentage_step gets the arc's value as is.
    device.set_ha_state(DEFAULT_FAN, "on", percentage=100)
    await open_light_fan_page(device)
    await drag_fan_arc(device, 100, 60)
    call = await device.wait_for_action("fan.turn_on")
    assert 55 <= int(call.data["percentage"]) <= 65
