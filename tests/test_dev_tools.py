"""The dev builds' test hooks (RedSmartKnob/dev_tools.yaml), which tests/real_device.py
uses to drive a real knob: injected touches, and holding the knob for a test run."""

from __future__ import annotations

import asyncio

import pytest
from aioesphomeapi import APIClient

from conftest import Device, wait_for

pytestmark = pytest.mark.asyncio


async def injected_tap(device: Device, x: int, y: int) -> None:
    await device.call("test_touch_press", x=x, y=y)
    await device.caught_up()
    await asyncio.sleep(0.15)
    await device.call("test_touch_release")
    await device.caught_up()


async def test_injected_tap_opens_popup(device: Device) -> None:
    await device.settle(1)
    await injected_tap(device, 180, 180)
    await device.wait_for_state("currently_active_popup", "media_controls")
    assert "Touch at (180, 180)" in device.log()  # the touchscreen's on_touch ran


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


@pytest.mark.host_only("checks connections from other addresses to the host firmware")
async def test_exclusive_keeps_other_addresses_out(device: Device) -> None:
    await device.settle(1)
    # The test client is on 127.0.0.1; "Home Assistant" connects from 127.0.0.2.
    await device.call("test_exclusive", exclusive=True)
    await wait_for(lambda: "Test run holds the knob" in device.log(), 5, "the hold")
    reader, writer = await asyncio.open_connection("127.0.0.1", device.port, local_addr=("127.0.0.2", 0))
    await wait_for(lambda: "closing API connection from 127.0.0.2" in device.log(), 5,
                   "the other address to be closed")
    assert await reader.read() == b""  # closed before any hello
    writer.close()

    # Kept out across a restart; the tests aren't.
    device.press_button("restart")
    await device.wait_for_restart()
    seen = device.log().count("closing API connection from 127.0.0.2")
    reader, writer = await asyncio.open_connection("127.0.0.1", device.port, local_addr=("127.0.0.2", 0))
    await wait_for(lambda: device.log().count("closing API connection from 127.0.0.2") > seen, 5,
                   "the other address to be closed after the restart")
    writer.close()
    assert device.state_of("current_page") is not None  # the test client still works

    # Let go: another address can connect and stay.
    await device.call("test_exclusive", exclusive=False)
    await device.caught_up()
    other = APIClient("127.0.0.2", device.port, None, client_info="Home Assistant 2026.12.0")
    # (it connects to 127.0.0.2, so its source address is 127.0.0.2 too)
    await other.connect(login=True)
    await other.device_info()
    await asyncio.sleep(0.5)
    await other.device_info()
    await other.disconnect()
