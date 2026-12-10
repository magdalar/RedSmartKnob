"""The dev builds' test hooks (RedSmartKnob/dev_tools.yaml).

tests/real_device.py uses them to drive a real knob: injected touches, and
holding the knob for a test run.
"""

from __future__ import annotations

import asyncio

from aioesphomeapi import APIClient
import pytest

from conftest import Device
from conftest import wait_for

pytestmark = pytest.mark.asyncio


async def injected_tap(device: Device, x: int, y: int) -> None:
    await device.call("test_touch_press", x=x, y=y)
    await device.caught_up()
    await asyncio.sleep(0.08)
    await device.call("test_touch_release")
    await device.caught_up()


async def test_injected_taps_open_popup(device: Device) -> None:
    # A double tap on the media page opens the controls popup.
    await device.settle(1)
    await device.knob_to_page("media")
    await injected_tap(device, 180, 180)
    await injected_tap(device, 180, 180)
    await device.wait_for_state("currently_active_popup", "media_controls")
    # the touchscreen's on_touch ran
    assert "Touch at (180, 180)" in device.log()


async def test_injected_swipe_changes_page(device: Device) -> None:
    await device.settle(1)
    await device.call("test_touch_press", x=270, y=180)
    await device.caught_up()
    for i in range(1, 31):
        await asyncio.sleep(0.01)
        await device.call("test_touch_move", x=270 - 6 * i, y=180)
    await device.caught_up()
    await device.call("test_touch_release")
    await device.wait_for_state("current_page", "media")


async def test_injected_swipes_land_within_the_menu(device: Device) -> None:
    # test_touch_swipes times them on the device: each one steps the page.
    await device.settle(1)
    await device.call(
        "test_touch_swipes",
        x0=[270, 270],
        y0=[180, 180],
        x1=[90, 90],
        y1=[180, 180],
        duration_ms=150,
        gap_ms=100,
    )
    await device.wait_for_state("current_page", "playlists")
    await device.wait_for_state("currently_active_popup", "none", timeout=3)
    assert device.states_seen("current_page") == ["time", "media", "playlists"]


async def stays_connected(client: APIClient) -> bool:
    try:
        await client.device_info()
        await asyncio.sleep(0.5)
        await client.device_info()
        return True
    except Exception:  # pylint: disable=broad-exception-caught
        return False


@pytest.mark.host_only(
    "connects clients from other addresses to the host firmware"
)
async def test_hold_keeps_home_assistant_out_and_recover_lets_it_in(
    device: Device,
) -> None:
    # The tests and "Home Assistant" both connect from 127.0.0.1 (aioesphomeapi
    # can't choose its address), so HA is told apart by its hello; another tool
    # connects from 127.0.0.3. tests/real_device.py runs it where HA has an
    # address of its own, which is then kept out before its hello.
    await device.settle(1)
    await device.call_for_response("test_hold")
    state = await device.call_for_response("test_state")
    assert (
        state["holding"]
        and state["saved_settings"]["settings"]["screen_rotation"] == "0°"
    )

    async def ha_is_kept_out() -> None:
        seen = device.log().count(
            "closing API connection from 127.0.0.1 (Home Assistant"
        )
        ha = APIClient(
            "127.0.0.1",
            device.port,
            None,
            client_info="Home Assistant 2026.12.0",
        )
        try:
            await ha.connect(login=True)
            assert not await stays_connected(ha)
        except Exception:  # pylint: disable=broad-exception-caught
            pass
        await wait_for(
            lambda: device.log().count(
                "closing API connection from 127.0.0.1 (Home Assistant"
            )
            > seen,
            5,
            "HA to be closed",
        )

    await ha_is_kept_out()
    assert (await device.call_for_response("test_state"))["blocked"] == [
        "127.0.0.1"
    ]

    # Only HA: another tool, from another address, may connect and stay.
    reader, writer = await asyncio.open_connection(
        "127.0.0.1", device.port, local_addr=("127.0.0.3", 0)
    )
    with pytest.raises(asyncio.TimeoutError):
        # still open, waiting for a hello
        await asyncio.wait_for(reader.read(), 1)
    writer.close()

    # A test changes a setting; the hold and the saved settings survive a
    # restart.
    device.client.select_command(device.entities["screen_rotation"].key, "180°")
    await device.wait_for_state("screen_rotation", "180°")
    device.press_button("restart")
    await device.wait_for_restart()
    await ha_is_kept_out()

    # Recover: the settings go back, and HA may connect again.
    result = await device.call_for_response("test_recover")
    assert result["ok"] and result["changed"] == ["screen_rotation"]
    await device.wait_for_state("screen_rotation", "0°")
    assert not (await device.call_for_response("test_state"))["holding"]
    ha = APIClient(
        "127.0.0.1", device.port, None, client_info="Home Assistant 2026.12.0"
    )
    await ha.connect(login=True)
    assert await stays_connected(ha)
    await ha.disconnect()

    # Nothing to recover any more.
    assert not (await device.call_for_response("test_recover"))["ok"]


@pytest.mark.host_only("restarts the host firmware with a hold left over")
async def test_hold_on_a_held_knob_keeps_the_first_settings(
    device: Device,
) -> None:
    # A run that died left the knob held; the next run's hold must not save the
    # test settings over the knob's own.
    await device.settle(1)
    await device.call_for_response("test_hold")
    device.client.select_command(device.entities["screen_rotation"].key, "90°")
    await device.wait_for_state("screen_rotation", "90°")
    await device.call_for_response("test_hold")
    state = await device.call_for_response("test_state")
    assert state["saved_settings"]["settings"]["screen_rotation"] == "0°"
    await device.call_for_response("test_recover")
    await device.wait_for_state("screen_rotation", "0°")
