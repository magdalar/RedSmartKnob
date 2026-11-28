"""Fixtures for the host UI regression tests.

Each test gets a fresh firmware process (tests/host/*.yaml built for ESPHome's
`host` platform) drawing into its own Xvfb display, and a native API client
that plays the part of Home Assistant: it answers the device's entity state
subscriptions, records the HA actions the device calls, and can call the
test-only API actions defined in tests/host/controls.yaml.

See tests/README.md for how to build the firmware and run the tests.
"""

from __future__ import annotations

import asyncio
import os
import re
import socket
import subprocess
import time
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
import pytest_asyncio
from aioesphomeapi import APIClient, HomeassistantServiceCall, UserService
from PIL import Image, ImageChops
from Xlib import X, display as xdisplay
from Xlib.ext import xtest

TESTS_DIR = Path(__file__).parent
GOLDEN_DIR = TESTS_DIR / "golden"
OUTPUT_DIR = TESTS_DIR / "output"
SCREEN = (360, 360)
API_PORT = 6053

# A pixel counts as changed when any channel differs by more than this, and a
# screenshot fails when more than this fraction of unmasked pixels changed.
PIXEL_THRESHOLD = 24
MAX_CHANGED_FRACTION = 0.002


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--firmware",
        default=str(TESTS_DIR / "host/.esphome/build/knob-host/.pioenvs/knob-host/program"),
        help="host firmware binary built from tests/host/controls.yaml",
    )
    parser.addoption(
        "--update-golden",
        action="store_true",
        help="write screenshots to tests/golden/ instead of comparing against them",
    )


# --------------------------------------------------------------------------- X


class XServer:
    """An Xvfb server the size of the device's screen."""

    def __init__(self) -> None:
        read_fd, write_fd = os.pipe()
        self.proc = subprocess.Popen(
            ["Xvfb", "-displayfd", str(write_fd), "-screen", "0", f"{SCREEN[0]}x{SCREEN[1]}x24",
             "-nolisten", "tcp"],
            pass_fds=[write_fd],
            stderr=subprocess.DEVNULL,
        )
        os.close(write_fd)
        with os.fdopen(read_fd) as f:
            number = f.readline().strip()
        if not number:
            raise RuntimeError("Xvfb did not start")
        self.name = f":{number}"
        self.conn = xdisplay.Display(self.name)

    def screenshot(self) -> Image.Image:
        root = self.conn.screen().root
        raw = root.get_image(0, 0, SCREEN[0], SCREEN[1], X.ZPixmap, 0xFFFFFFFF)
        return Image.frombytes("RGB", SCREEN, raw.data, "raw", "BGRX")

    def _move(self, x: int, y: int) -> None:
        xtest.fake_input(self.conn, X.MotionNotify, x=x, y=y)
        self.conn.sync()

    def press(self, x: int, y: int) -> None:
        self._move(x, y)
        xtest.fake_input(self.conn, X.ButtonPress, 1)
        self.conn.sync()

    def release(self) -> None:
        xtest.fake_input(self.conn, X.ButtonRelease, 1)
        self.conn.sync()

    def close(self) -> None:
        self.conn.close()
        self.proc.terminate()
        self.proc.wait(timeout=10)


# ---------------------------------------------------------------------- device


@dataclass
class Device:
    """A running host firmware plus the fake Home Assistant connected to it."""

    x: XServer
    proc: subprocess.Popen
    log_path: Path
    client: APIClient
    # Entity state the fake HA serves: {(entity_id, attribute or None): state}.
    ha_states: dict[tuple[str, str | None], str] = field(default_factory=dict)
    # In the order the device subscribed, which is the order HA sends updates in.
    subscriptions: list[tuple[str, str | None]] = field(default_factory=list)
    actions: list[HomeassistantServiceCall] = field(default_factory=list)
    services: dict[str, UserService] = field(default_factory=dict)
    entity_keys: dict[str, int] = field(default_factory=dict)
    states: dict[int, object] = field(default_factory=dict)

    # -- logs

    def log(self) -> str:
        return re.sub(r"\x1b\[[0-9;]*m", "", self.log_path.read_text(errors="replace"))

    def errors(self) -> list[str]:
        return [line for line in self.log().splitlines() if "[E][" in line]

    # -- Home Assistant side

    def set_ha_state(self, entity_id: str, state: str, **attributes: object) -> None:
        """Set an entity's state and attributes, as HA would, and push any the device follows."""
        self.ha_states[(entity_id, None)] = state
        for name, value in attributes.items():
            self.ha_states[(entity_id, name)] = str(value)
        # HA's ESPHome integration tracks each (entity, attribute) subscription
        # separately, so one state change reaches the device in subscription order.
        changed = {(entity_id, None), *((entity_id, name) for name in attributes)}
        for key in self.subscriptions:
            if key in changed:
                self.client.send_home_assistant_state(key[0], key[1], self.ha_states[key])

    def actions_named(self, name: str) -> list[HomeassistantServiceCall]:
        return [a for a in self.actions if a.service == name]

    async def wait_for_action(self, name: str, timeout: float = 5) -> HomeassistantServiceCall:
        return await wait_for(lambda: next(iter(self.actions_named(name)), None), timeout,
                              f"HA action {name}")

    # -- device side

    async def call(self, action: str, **data: object) -> None:
        await self.client.execute_service(self.services[action], data)

    def state_of(self, object_id: str) -> object:
        state = self.states.get(self.entity_keys[object_id])
        return getattr(state, "state", None)

    async def wait_for_state(self, object_id: str, value: object, timeout: float = 5) -> None:
        await wait_for(lambda: self.state_of(object_id) == value, timeout,
                       f"{object_id} == {value!r} (is {self.state_of(object_id)!r})")

    # -- screen

    async def tap(self, x: int, y: int, hold: float = 0.15) -> None:
        self.x.press(x, y)
        await asyncio.sleep(hold)
        self.x.release()

    async def swipe(self, start: tuple[int, int], end: tuple[int, int],
                    duration: float = 0.3, steps: int = 60) -> None:
        self.x.press(*start)
        for i in range(1, steps + 1):
            await asyncio.sleep(duration / steps)
            self.x._move(start[0] + (end[0] - start[0]) * i // steps,
                         start[1] + (end[1] - start[1]) * i // steps)
        self.x.release()

    async def settle(self, seconds: float = 1.0) -> None:
        """Let LVGL finish animations and redraw."""
        await asyncio.sleep(seconds)


async def wait_for(predicate: Callable[[], object], timeout: float, what: str) -> object:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := predicate():
            return result
        await asyncio.sleep(0.05)
    raise AssertionError(f"timed out after {timeout}s waiting for {what}")


def _port_open(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


@pytest.fixture(scope="session")
def firmware(request: pytest.FixtureRequest) -> Path:
    path = Path(request.config.getoption("--firmware"))
    if not path.exists():
        pytest.skip(f"host firmware not built: {path} (see tests/README.md)")
    return path


@pytest.fixture
def xserver() -> Iterator[XServer]:
    x = XServer()
    yield x
    x.close()


@pytest_asyncio.fixture
async def device(firmware: Path, xserver: XServer, tmp_path: Path,
                 request: pytest.FixtureRequest) -> AsyncIterator[Device]:
    if _port_open(API_PORT):
        pytest.fail(f"port {API_PORT} is in use: is another firmware instance running?")

    OUTPUT_DIR.mkdir(exist_ok=True)
    log_path = OUTPUT_DIR / f"{request.node.name}.log"
    env = dict(os.environ, DISPLAY=xserver.name, ESPHOME_PREFDIR=str(tmp_path / "prefs"),
               SDL_AUDIODRIVER="dummy")
    with log_path.open("w") as log:
        proc = subprocess.Popen([str(firmware)], stdout=log, stderr=subprocess.STDOUT, env=env)

    try:
        await wait_for(lambda: proc.poll() is not None or _port_open(API_PORT), 15,
                       "the firmware's API port")
        if proc.poll() is not None:
            pytest.fail(f"firmware exited with {proc.returncode}; see {log_path}")

        client = APIClient("127.0.0.1", API_PORT, None)
        await client.connect(login=True)
        dev = Device(xserver, proc, log_path, client)

        entities, services = await client.list_entities_services()
        dev.entity_keys = {e.object_id: e.key for e in entities}
        dev.services = {s.name: s for s in services}
        client.subscribe_states(lambda s: dev.states.__setitem__(s.key, s))

        def on_state_sub(entity_id: str, attribute: str | None) -> None:
            key = (entity_id, attribute or None)
            if key not in dev.subscriptions:
                dev.subscriptions.append(key)
            if key in dev.ha_states:
                client.send_home_assistant_state(entity_id, attribute, dev.ha_states[key])

        client.subscribe_service_calls(dev.actions.append)
        client.subscribe_home_assistant_states(on_state_sub, on_state_sub)

        yield dev

        await client.disconnect()
        assert proc.poll() is None, f"firmware exited with {proc.returncode}; see {log_path}"
        assert dev.errors() == [], f"firmware logged errors; see {log_path}"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


# ------------------------------------------------------------------- golden


Box = tuple[int, int, int, int]  # left, top, right, bottom


@pytest.fixture
def check_screen(device: Device, request: pytest.FixtureRequest) -> Callable[..., None]:
    """Compare the screen against tests/golden/<name>.png, ignoring `masks` boxes."""
    update = request.config.getoption("--update-golden")

    def check(name: str, masks: tuple[Box, ...] = ()) -> None:
        actual = device.x.screenshot()
        golden_path = GOLDEN_DIR / f"{name}.png"
        if update or not golden_path.exists():
            GOLDEN_DIR.mkdir(exist_ok=True)
            actual.save(golden_path)
            if not update:
                pytest.fail(f"no golden image yet; wrote {golden_path}, check it and rerun")
            return

        golden = Image.open(golden_path).convert("RGB")
        diff = ImageChops.difference(actual, golden).convert("L")
        changed = diff.point(lambda v: 255 if v > PIXEL_THRESHOLD else 0)
        total = SCREEN[0] * SCREEN[1]
        for box in masks:
            changed.paste(0, box)
            total -= (box[2] - box[0]) * (box[3] - box[1])
        count = changed.histogram()[255]
        if count > MAX_CHANGED_FRACTION * total:
            actual.save(OUTPUT_DIR / f"{name}.actual.png")
            # Golden dimmed, changed pixels in red.
            overlay = Image.blend(golden, Image.new("RGB", SCREEN, "white"), 0.6)
            overlay.paste((255, 0, 0), mask=changed)
            overlay.save(OUTPUT_DIR / f"{name}.diff.png")
            pytest.fail(f"{name}: {count} of {total} pixels differ from {golden_path.name}; "
                        f"see tests/output/{name}.actual.png and .diff.png")

    return check
