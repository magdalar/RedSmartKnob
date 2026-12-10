"""The light/fan page."""

from __future__ import annotations

from collections.abc import Callable
import math

from PIL import Image
import pytest

from conftest import Device
from conftest import wait_for
from fake_ha import DEFAULT_FAN
from fake_ha import DEFAULT_LIGHT
from fake_ha import FakeFan
from fake_ha import FakeLight

pytestmark = pytest.mark.asyncio

CENTER = (180, 180)
# centre line of the arcs as drawn (15px thick, inside their padding)
ARC_RADIUS = 146


# The toggle buttons' centres, and a point on each inside the button but
# clear of its icon.
BUTTONS = {"light": (115, 180), "fan": (245, 180)}
ARC_COLOURS = {"light": (0xFF, 0xA5, 0x00), "fan": (0x00, 0xBF, 0xFF)}


def arc_point(side: str, value: float) -> tuple[int, int]:
    """Where `value` (0-100) sits on an arc.

    LVGL angles: 0 = 3 o'clock, clockwise.

    The light arc runs up the left side, 0 at 135deg to 100 at 225deg; the fan
    arc, reversed, up the right side, 0 at 45deg to 100 at 315deg.
    """
    degrees = (
        135 + 90 * value / 100 if side == "light" else 45 - 90 * value / 100
    )
    angle = math.radians(degrees)
    return (
        round(CENTER[0] + ARC_RADIUS * math.cos(angle)),
        round(CENTER[1] + ARC_RADIUS * math.sin(angle)),
    )


def fan_arc_point(value: float) -> tuple[int, int]:
    return arc_point("fan", value)


async def drag_arc(
    device: Device, side: str, start: float, end: float, steps: int = 40
) -> None:
    """Press an arc's knob at `start` and drag it along the arc to `end`."""
    await device.press(*arc_point(side, start))
    await device.caught_up()
    for i in range(1, steps + 1):
        await device.settle(0.01)
        device.x.move(*arc_point(side, start + (end - start) * i / steps))
    await device.release()


async def drag_fan_arc(
    device: Device, start: float, end: float, steps: int = 40
) -> None:
    await drag_arc(device, "fan", start, end, steps)


def close_to(
    pixel: tuple[int, int, int],
    colour: tuple[int, int, int],
    tolerance: int = 24,
) -> bool:
    return all(abs(p - c) <= tolerance for p, c in zip(pixel, colour))


# The checks below look at one screenshot (device.x.screenshot()): on a knob
# each takes a second or so.


def arc_lit(screen: Image.Image, side: str, value: float) -> bool:
    """Whether the arc's indicator reaches past `value` (clear of the knob)."""
    return close_to(screen.getpixel(arc_point(side, value)), ARC_COLOURS[side])


def button_colour(screen: Image.Image, side: str) -> tuple[int, int, int]:
    x, y = BUTTONS[side]
    return screen.getpixel((x, y + 35))


def icon_has_colour(
    screen: Image.Image, side: str, colour: tuple[int, int, int]
) -> bool:
    x, y = BUTTONS[side]
    return (
        sum(
            close_to(screen.getpixel((i, j)), colour, 30)
            for i in range(x - 30, x + 30)
            for j in range(y - 30, y + 30)
        )
        > 40
    )


async def open_light_fan_page(device: Device) -> None:
    device.client.switch_command(
        device.entities["light_fan_page__enabled"].key, True
    )
    await device.wait_for_state("light_fan_page__enabled", True)
    await device.settle(0.5)
    for page in ("media", "playlists", "light_fan"):
        await device.swipe((270, 180), (90, 180))
        await device.wait_for_state("current_page", page)
        await device.wait_for_state(
            "currently_active_popup", "none"
        )  # the brief arc menu
        await device.settle(0.3)


# Drags land a couple of percent from the target, so targets keep clear of the
# points where the nearest speed changes.
@pytest.mark.parametrize(
    ("speed_count", "drag_to", "sent", "speed"),
    [
        (3, 40, 33, 1),  # nearest speed is low
        (3, 60, 66, 2),  # medium: 66, not 67, which HA would round up to high
        (3, 12, None, 0),  # nearest is off
        (10, 41, 40, 4),
        (10, 71, 70, 7),
    ],
)
async def test_fan_arc_snaps_to_fan_speeds(
    device: Device, speed_count: int, drag_to: int, sent: int | None, speed: int
) -> None:
    fan = device.add_ha_entity(
        FakeFan(DEFAULT_FAN, on=True, speed_count=speed_count)
    )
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


async def page_with(
    device: Device, light: FakeLight | None = None, fan: FakeFan | None = None
) -> dict[str, tuple[int, int, int]]:
    """Open the page with these entities in HA.

    The idle timeout goes to its longest first: these tests take screenshots
    as they go, which on a real knob take a second or so each, and the page
    mustn't time out back to the idle page meanwhile.

    Returns:
        Each button's colour while off.
    """
    device.client.number_command(device.entities["idle_timeout_delay"].key, 120)
    await device.wait_for_state("idle_timeout_delay", 120.0)
    for entity in (light, fan):
        if entity is not None:
            device.add_ha_entity(entity)
    await open_light_fan_page(device)
    screen = device.x.screenshot()
    return {side: button_colour(screen, side) for side in BUTTONS}


@pytest.mark.parametrize("side", ["light", "fan"])
async def test_toggle_button(device: Device, side: str) -> None:
    entity = (
        FakeLight(DEFAULT_LIGHT) if side == "light" else FakeFan(DEFAULT_FAN)
    )
    off = await page_with(device, **{side: entity})
    await device.tap(*BUTTONS[side])
    call = await device.wait_for_action(f"{side}.toggle")
    assert call.data["entity_id"] == entity.entity_id
    assert entity.state == "on"
    await device.settle(0.5)
    assert button_colour(device.x.screenshot(), side) != off[side]

    device.actions.clear()
    await device.tap(*BUTTONS[side])
    await device.wait_for_action(f"{side}.toggle")
    assert entity.state == "off"
    await device.settle(0.5)
    assert button_colour(device.x.screenshot(), side) == off[side]


@pytest.mark.parametrize("side", ["light", "fan"])
async def test_toggle_button_reverts_if_ha_ignores_it(
    device: Device, side: str
) -> None:
    # The button flips at once on a tap. If HA leaves the entity as it is (it's
    # unavailable, say), it goes back to HA's state after a few seconds.
    entity_id = DEFAULT_LIGHT if side == "light" else DEFAULT_FAN
    device.set_ha_state(entity_id, "off")
    off = await page_with(device)
    await device.tap(*BUTTONS[side])
    await device.wait_for_action(f"{side}.toggle")
    await device.settle(0.3)
    assert button_colour(device.x.screenshot(), side) != off[side]
    await device.settle(3.5)
    assert button_colour(device.x.screenshot(), side) == off[side]


async def test_light_arc_sets_brightness(device: Device) -> None:
    light = FakeLight(DEFAULT_LIGHT, on=True, brightness=255)
    await page_with(device, light=light)
    await drag_arc(device, "light", 100, 60)
    call = await device.wait_for_action("light.turn_on")
    assert call.data["entity_id"] == DEFAULT_LIGHT
    assert 55 <= int(call.data["brightness_pct"]) <= 65
    assert light.on and 140 <= light.brightness <= 166

    await drag_arc(device, "light", 60, -5)
    await device.wait_for_action("light.turn_off")
    assert not light.on


async def shows(
    device: Device, check: Callable[[Image.Image], bool], what: str
) -> None:
    """Wait for a screenshot to pass `check`.

    A state from HA takes a moment to arrive and draw, longer on a real knob
    than on the host, where a screenshot also takes a second or so.
    """
    await wait_for(
        lambda: check(device.x.screenshot()), device.SCREEN_WAIT, what
    )


async def test_light_follows_external_changes(device: Device) -> None:
    light = FakeLight(DEFAULT_LIGHT)
    off = await page_with(device, light=light)

    light.on, light.brightness = True, 64  # 25%
    device.publish(light)
    await shows(
        device,
        lambda s: button_colour(s, "light") != off["light"],
        "the light button on",
    )
    await shows(
        device,
        lambda s: arc_lit(s, "light", 10) and not arc_lit(s, "light", 50),
        "the light arc at 25%",
    )

    light.brightness = 204  # 80%
    device.publish(light)
    await shows(
        device,
        lambda s: arc_lit(s, "light", 60) and not arc_lit(s, "light", 95),
        "the light arc at 80%",
    )

    light.rgb_color = (255, 0, 0)
    device.publish(light)
    await shows(
        device,
        lambda s: icon_has_colour(s, "light", (255, 0, 0)),
        "a red light icon",
    )

    light.on = False
    device.publish(light)
    await shows(
        device,
        lambda s: button_colour(s, "light") == off["light"],
        "the light button off",
    )


async def test_fan_follows_external_changes(device: Device) -> None:
    fan = FakeFan(DEFAULT_FAN, speed_count=3)
    off = await page_with(device, fan=fan)
    assert not arc_lit(device.x.screenshot(), "fan", 20)

    fan.on, fan.speed = True, 1  # 33%
    device.publish(fan)
    await shows(
        device,
        lambda s: button_colour(s, "fan") != off["fan"],
        "the fan button on",
    )
    await shows(
        device,
        lambda s: arc_lit(s, "fan", 15) and not arc_lit(s, "fan", 60),
        "the fan arc at 33%",
    )

    fan.speed = 3  # 100%
    device.publish(fan)
    await shows(device, lambda s: arc_lit(s, "fan", 80), "the fan arc at 100%")

    fan.on = False
    device.publish(fan)
    await shows(
        device,
        lambda s: button_colour(s, "fan") == off["fan"]
        and not arc_lit(s, "fan", 20),
        "the fan off",
    )


@pytest.mark.parametrize(
    ("side", "end", "page"),
    [("fan", (146, 180), "time"), ("light", (214, 180), "playlists")],
)
async def test_side_swipe_starting_on_an_arc_changes_page(
    device: Device, side: str, end: tuple[int, int], page: str
) -> None:
    # The arcs run along the edges, where side swipes start: a swipe across
    # an arc changes page and leaves the light and fan alone.
    device.add_ha_entity(FakeLight(DEFAULT_LIGHT, on=False))
    device.add_ha_entity(FakeFan(DEFAULT_FAN, on=False))
    await open_light_fan_page(device)
    await device.swipe(arc_point(side, 50), end)
    await device.wait_for_state("current_page", page)
    await device.settle(0.5)
    called = [
        a.service
        for a in device.actions
        if a.service.startswith(("light.", "fan."))
    ]
    assert not called, called
