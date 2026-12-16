"""Running the tests against a real knob, flashed with a *.dev.yaml config.

`pytest --device <address>` (see tests/README.md) swaps the host firmware for
a knob on the network. The tests stay the same: `Device` is the same class
with its firmware-process parts replaced, and `device.x` (the Xvfb screen on
the host) becomes `RemoteScreen`, which takes screenshots from the knob's
/screenshot.bmp and touches it through the dev-only test_touch_* actions
(RedSmartKnob/dev_tools.yaml).

What's different on a knob:

- Each test starts from a restart, with the settings the host build has on a
  fresh boot, imported through /settings.json. Settings that only the device
  has (the backlight, say) are left alone.
- The log comes from the API (a second connection, besides the fake HA).
- `power_cycle()` can only restart it: tests that need power pulled, the host
  process, or the test machine's image server are marked `host_only`.
- The run holds the knob (test_hold, RedSmartKnob/include/dev/test_run.h):
  the knob saves its settings and keeps Home Assistant out, which the fake HA
  here would be fighting. At the end, test_recover puts the settings back and
  lets HA in. A run that dies leaves the knob held: the next run, or
  http://<knob>/test, recovers it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import io
import json
from pathlib import Path
import re

from aioesphomeapi import APIClient
from aioesphomeapi import LogLevel
from PIL import Image
import pytest
import requests

from conftest import Device
from conftest import SCREEN
from conftest import TEST_CLIENT
from conftest import wait_for

# How long a knob takes to come back after a restart, on the network.
BOOT_TIMEOUT = 60


def http(method: str, url: str, **kwargs: object) -> requests.Response:
    """A request to the knob, tried again if it fails on the way.

    A proxy (the egress proxy here) may reuse a kept-alive connection the knob
    has since closed, which comes back as 502.
    """
    for attempt in range(4):
        try:
            r = requests.request(method, url, timeout=30, **kwargs)
            if r.status_code not in (502, 503, 504):
                r.raise_for_status()
                return r
        except requests.ConnectionError:
            if attempt == 3:
                raise
    r.raise_for_status()
    return r


class RemoteScreen:
    """`device.x` on a real knob: the parts of XServer the tests use."""

    def __init__(self, device: RealDevice) -> None:
        self.device = device

    def screenshot(self) -> Image.Image:
        r = http("GET", f"{self.device.http}/screenshot.bmp")
        image = Image.open(io.BytesIO(r.content)).convert("RGB")
        # LVGL's picture is before the display's rotation; the host's is after.
        # From the knob itself: the fake HA may not be connected (no_ha).
        rotation = str(
            self.device.export_settings()["settings"].get(
                "screen_rotation", "0"
            )
        ).rstrip("°")
        if rotation in ("90", "180", "270"):
            image = image.rotate(-int(rotation), expand=True)
        assert image.size == SCREEN, image.size
        return image

    # The host's are synchronous; these send the action and return, in order.
    def _send(self, action: str, **data: object) -> None:
        client = self.device.client or self.device.log_client
        asyncio.get_running_loop().create_task(
            client.execute_service(self.device.services_any[action], data)
        )

    def move(self, x: int, y: int) -> None:
        self._send("test_touch_move", x=x, y=y)

    def press(self, x: int, y: int) -> None:
        self._send("test_touch_press", x=x, y=y)

    def release(self) -> None:
        self._send("test_touch_release")

    def tap(self, x: int, y: int, hold_ms: int) -> None:
        self._send("test_touch_tap", x=x, y=y, hold_ms=hold_ms)

    def swipe(
        self,
        start: tuple[int, int],
        end: tuple[int, int],
        duration_ms: int,
        hold_ms: int = 60,
    ) -> None:
        self._send(
            "test_touch_swipe",
            x0=start[0],
            y0=start[1],
            x1=end[0],
            y1=end[1],
            duration_ms=duration_ms,
            hold_ms=hold_ms,
        )


class _Running:
    """`device.proc` for a knob: running while its API answers."""

    def __init__(self, device: RealDevice) -> None:
        self.device = device
        self.returncode = None

    def poll(self) -> int | None:
        return None if self.device.log_client is not None else 0


class RealDevice(Device):
    """A knob flashed with a dev config, driven over the network like Device."""

    # A screenshot takes a second or two over Wi-Fi, so 5s fits few of them.
    SCREEN_WAIT = 20.0

    def __init__(
        self,
        http_url: str,
        api_host: str,
        api_port: int,
        key: str,
        defaults: dict,
        log_path: Path,
    ) -> None:
        super().__init__(None, None, None, log_path)
        self.x = RemoteScreen(self)
        self.http = http_url.rstrip("/")
        self.api_host, self.api_port, self.key = api_host, api_port, key
        self.defaults = defaults
        self.log_client: APIClient | None = None
        self.services_any: dict = {}  # the actions, from the log connection
        self.proc = _Running(self)
        self._restarted = asyncio.Event()

    async def tap(self, x: int, y: int, hold: float = 0.15) -> None:
        """Tap on the knob itself (test_touch_tap).

        Over the network a hold can stretch past LVGL's long-press time, and a
        long press doesn't click; so the knob times the hold.
        """
        await self._on_knob(lambda: self.x.tap(x, y, round(hold * 1000)), "tap")

    async def swipe(
        self,
        start: tuple[int, int],
        end: tuple[int, int],
        duration: float = 0.3,
        steps: int = 60,
        hold: float = 0,
        flick: bool = False,
    ) -> None:
        """Swipe on the knob itself (test_touch_swipe).

        Moves sent one by one over the network arrive in bursts, and LVGL drops
        a gesture when one of its reads sees no movement; so the knob times the
        steps. `steps` is the host's and is ignored here. The finger holds
        still at least 60 ms before lifting, so LVGL reads where it ended,
        unless it is a `flick`.
        """
        del steps
        hold_ms = 0 if flick else max(60, round(hold * 1000))
        await self._on_knob(
            lambda: self.x.swipe(start, end, round(duration * 1000), hold_ms),
            "swipe",
        )

    async def _on_knob(self, send: Callable[[], None], what: str) -> None:
        """Send a gesture the knob times itself, and wait until it's done."""
        await self.caught_up()
        pressed = self._log_count("Touch at (")
        released = self._log_count("Touch released")
        send()
        await wait_for(
            lambda: self._log_count("Touch at (") > pressed
            and self._log_count("Touch released") > released,
            10,
            f"the knob to finish the {what}",
        )

    def _api_client(self) -> APIClient:
        return APIClient(
            self.api_host,
            self.api_port,
            None,
            noise_psk=self.key,
            client_info=TEST_CLIENT,
        )

    # -- the log connection, which also tells us when the knob restarts

    async def _connect_log(self) -> None:
        deadline = asyncio.get_running_loop().time() + BOOT_TIMEOUT
        while True:
            client = self._api_client()
            try:
                await client.connect(on_stop=self._on_log_stop, login=True)
                break
            except Exception:  # pylint: disable=broad-exception-caught
                if asyncio.get_running_loop().time() > deadline:
                    raise
                await asyncio.sleep(1)
        _, services = await client.list_entities_services()
        self.services_any = {s.name: s for s in services}
        self.log_client = client
        self._restarted.clear()
        log = self.log_path.open("a")

        def on_log(msg: object) -> None:
            text = (
                msg.message.decode(errors="replace")
                if isinstance(msg.message, bytes)
                else msg.message
            )
            log.write(re.sub(r"\x1b\[[0-9;]*m", "", text) + "\n")
            log.flush()

        client.subscribe_logs(on_log, log_level=LogLevel.LOG_LEVEL_DEBUG)

    async def _on_log_stop(self, expected: bool) -> None:
        del expected  # Unused.
        self.log_client = None
        self._restarted.set()

    # -- power

    async def boot(self, connect: bool = True) -> None:
        """Connect to the knob, and the fake HA unless `connect` is False.

        The knob boots by itself.
        """
        self._reset_connection()
        self.boots += 1
        with self.log_path.open("a") as log:
            log.write(f"===== boot {self.boots} =====\n")
        if self.log_client is None:
            await self._connect_log()
        if connect:
            await self.connect_ha()

    async def start(self, connect: bool) -> None:
        """Start a test: the host build's fresh-boot settings and a restart."""
        await self._connect_log()
        result = self.import_settings(self.defaults)
        assert result["ok"] and not result["invalid"], result
        await self.restart()
        self.boots = 0
        await self.boot(connect)
        if connect:
            await self._close_first_boot_help()

    async def _close_first_boot_help(self) -> None:
        """Close the gesture guide, if the knob shows it.

        A knob shows it at each boot until someone closes it (help_seen in
        RedSmartKnob/ui_loop.yaml); after that it never does again.
        """
        await wait_for(
            lambda: "currently_active_popup" in self.entities
            and self.state_of("currently_active_popup") is not None,
            10,
            "the knob's popup state",
        )
        if self.state_of("currently_active_popup") == "help":
            await self.tap(180, 180)
            await self.wait_for_state("currently_active_popup", "none")

    async def restart(self) -> None:
        """Press Restart and wait for the knob to go and come back.

        Don't connect to it again.
        """
        await self.shutdown_ha()
        if self.log_client is None:
            await self._connect_log()
        entities, _ = await self.log_client.list_entities_services()
        restart = next(e for e in entities if e.object_id == "restart")
        self.log_client.button_command(restart.key)
        await asyncio.wait_for(self._restarted.wait(), 20)
        await self._connect_log()

    async def shutdown_ha(self) -> None:
        if self.client is not None:
            try:
                await self.client.disconnect()
            except Exception:  # pylint: disable=broad-exception-caught
                pass
            self.client = None

    async def shutdown(self) -> None:
        await self.shutdown_ha()
        if self.log_client is not None:
            try:
                self.x.release()
                await self.log_client.disconnect()
            except Exception:  # pylint: disable=broad-exception-caught
                pass
            self.log_client = None

    async def power_cycle(self) -> None:
        """The closest a knob on the network gets: a restart.

        Nothing unsaved is lost.
        """
        await self.restart()
        await self.boot()

    async def wait_for_restart(self, timeout: float = 10) -> None:
        """Wait for the knob to restart itself, then connect again."""
        await wait_for(self._restarted.is_set, timeout, "the knob to restart")
        await self.shutdown_ha()
        self.log_client = None
        await self._connect_log()
        await self.boot()

    # -- settings, over HTTP

    async def call_for_response(self, action: str, **data: object) -> object:
        """The host build's settings hooks, as the knob's /settings.json."""
        if action == "test_export_settings":
            return self.export_settings()
        if action == "test_import_settings":
            return http(
                "POST",
                f"{self.http}/settings.json",
                data=data["settings"].encode(),
                headers={"Content-Type": "application/json"},
            ).json()
        return await super().call_for_response(action, **data)

    def export_settings(self) -> dict:
        return http("GET", f"{self.http}/settings.json").json()

    def import_settings(self, document: dict) -> dict:
        return http(
            "POST",
            f"{self.http}/settings.json",
            data=json.dumps(document),
            headers={"Content-Type": "application/json"},
        ).json()


async def knob_action(
    api_host: str, api_port: int, key: str, name: str
) -> object:
    """Call one of the knob's dev actions that respond; return its JSON, if any.

    test_hold, test_recover or test_state, on a connection of its own.
    """
    client = APIClient(
        api_host, api_port, None, noise_psk=key, client_info=TEST_CLIENT
    )
    await client.connect(login=True)
    try:
        _, services = await client.list_entities_services()
        action = next((s for s in services if s.name == name), None)
        if action is None:
            raise pytest.UsageError(
                f"the knob has no {name} action: flash a *.dev.yaml build"
            )
        response = await client.execute_service(
            action, {}, return_response=True
        )
        assert response is not None and response.success, response
        return (
            json.loads(response.response_data)
            if response.response_data
            else None
        )
    finally:
        await client.disconnect()


def read_api_key(secrets: Path) -> str:
    """api_encryption_key from a secrets.yaml, without showing it."""
    for line in secrets.read_text().splitlines():
        if line.startswith("api_encryption_key:"):
            return line.split(":", 1)[1].strip().strip("'\"")
    raise pytest.UsageError(f"no api_encryption_key in {secrets}")
