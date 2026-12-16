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
from collections.abc import AsyncIterator, Callable, Iterator
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import time

from aioesphomeapi import APIClient
from aioesphomeapi import EntityInfo
from aioesphomeapi import EntityState
from aioesphomeapi import HomeassistantServiceCall
from aioesphomeapi import UserService
from PIL import Image
from PIL import ImageChops
import pytest
import pytest_asyncio
from Xlib import display as xdisplay
from Xlib import X
from Xlib.ext import xtest

from fake_ha import FakeEntity
from fake_ha import ha_format
from fake_ha import render_template
from image_server import ImageServer

pytest_plugins = ["memory_report"]

TESTS_DIR = Path(__file__).parent
GOLDEN_DIR = TESTS_DIR / "golden"
OUTPUT_DIR = TESTS_DIR / "output"
SCREEN = (360, 360)
TEST_CLIENT = "red-smart-knob tests"  # RedSmartKnob/include/dev/test_run.h


# A pixel counts as changed when any channel differs by more than this, and a
# screenshot fails when more than this fraction of unmasked pixels changed.
PIXEL_THRESHOLD = 24
MAX_CHANGED_FRACTION = 0.002


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--firmware",
        default=str(TESTS_DIR / "host/.esphome/knob-host"),
        help=(
            "host firmware built from tests/host/controls.yaml"
            " (scripts/test.sh copies it here)"
        ),
    )
    parser.addoption(
        "--device",
        metavar="ADDRESS",
        help=(
            "run on a knob flashed with a *.dev.yaml config, at this address"
            " (HTTP, port 80), instead of the host firmware;"
            " see tests/README.md"
        ),
    )
    parser.addoption(
        "--device-api",
        metavar="HOST:PORT",
        help=(
            "where the knob's native API answers"
            " (default: the --device address, port 6053)"
        ),
    )
    parser.addoption(
        "--device-secrets",
        metavar="SECRETS_YAML",
        help=(
            "the secrets.yaml the knob was built with,"
            " for its api_encryption_key"
        ),
    )
    parser.addoption(
        "--update-golden",
        action="store_true",
        help=(
            "write screenshots to tests/golden/"
            " instead of comparing against them"
        ),
    )


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Order and skip tests.

    Run @pytest.mark.long tests first: started last, they'd hold up the end of
    a run. With --device, skip the @pytest.mark.host_only tests.
    """
    items.sort(key=lambda item: item.get_closest_marker("long") is None)
    if config.getoption("--device"):
        for item in items:
            if marker := item.get_closest_marker("host_only"):
                item.add_marker(
                    pytest.mark.skip(
                        reason="host only: "
                        + (
                            marker.args[0]
                            if marker.args
                            else "needs the host build"
                        )
                    )
                )


# --------------------------------------------------------------------------- X


class XServer:
    """An Xvfb server the size of the device's screen."""

    def __init__(self) -> None:
        read_fd, write_fd = os.pipe()
        self.proc = subprocess.Popen(
            # -noreset: by default Xvfb resets when its last client leaves,
            # and a SIGTERM that lands during that reset can go unheard.
            [
                "Xvfb",
                "-displayfd",
                str(write_fd),
                "-screen",
                "0",
                f"{SCREEN[0]}x{SCREEN[1]}x24",
                "-nolisten",
                "tcp",
                "-noreset",
            ],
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

    def move(self, x: int, y: int) -> None:
        xtest.fake_input(self.conn, X.MotionNotify, x=x, y=y)
        self.conn.sync()

    def press(self, x: int, y: int) -> None:
        self.move(x, y)
        xtest.fake_input(self.conn, X.ButtonPress, 1)
        self.conn.sync()

    def release(self) -> None:
        xtest.fake_input(self.conn, X.ButtonRelease, 1)
        self.conn.sync()

    def close(self) -> None:
        self.conn.close()
        self.proc.terminate()
        try:
            self.proc.wait(timeout=5)
        # a slow display shouldn't fail a passed test
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=5)


# ---------------------------------------------------------------------- device


class Device:
    """The host firmware and a fake Home Assistant connected to it.

    Like a real device and a real HA, the firmware's saved settings (its
    ESPHOME_PREFDIR) and HA's entity states last for the whole test. What the
    API connection collects (subscriptions, HA actions, the device's entities
    and their states) starts afresh at each boot. `boots` counts boots, and the
    log of every boot goes to tests/output/<test>.log.
    """

    # How long to wait for the screen to show a change, taking screenshots.
    SCREEN_WAIT = 5.0

    def __init__(
        self, firmware: Path, x: XServer, prefdir: Path, log_path: Path
    ) -> None:
        self.firmware = firmware
        self.x = x
        self.prefdir = prefdir
        self.log_path = log_path
        self.proc: subprocess.Popen | None = None
        self.client: APIClient | None = None
        self.boots = 0
        # The API port, chosen per device so tests can run in parallel; the
        # firmware reads it from KNOB_API_PORT (tests/host/controls.yaml).
        self.port = free_port()
        # Boot as a new device does, showing the gesture guide until someone
        # closes it (@pytest.mark.first_boot; tests/host/controls.yaml).
        self.first_boot = False
        # Boot as a device without a knob, as far as the firmware's
        # device_has_knob goes (@pytest.mark.no_knob).
        self.no_knob = False
        # the firmware's peak resident memory, over all boots
        self.peak_rss_kb = 0
        # Regexes for error lines a test expects (expect_errors), which errors()
        # skips.
        self.expected_errors: list[re.Pattern[str]] = []
        # Entity state the fake HA serves: {(entity_id, attribute or None):
        # state}.
        self.ha_states: dict[tuple[str, str | None], str] = {}
        # Fake HA entities that react to actions (tests/fake_ha.py), by entity
        # id.
        self.ha_entities: dict[str, FakeEntity] = {}
        # Responses to actions not aimed at an entity
        # (music_assistant.get_library): {action: function of the action's
        # data}. Raise in it to fail the action.
        self.ha_responders: dict[str, Callable[[dict[str, object]], object]] = (
            {}
        )
        # Actions whose answers the fake HA holds back, as from a slow or lost
        # reply, until release_held_actions().
        self.held_actions: set[str] = set()
        self._held: list[tuple[HomeassistantServiceCall, FakeEntity | None]] = (
            []
        )
        self._reset_connection()

    def _reset_connection(self) -> None:
        # In the order the device subscribed, which is the order HA sends
        # updates in.
        self.subscriptions: list[tuple[str, str | None]] = []
        self.actions: list[HomeassistantServiceCall] = []
        self.services: dict[str, UserService] = {}
        self.entities: dict[str, EntityInfo] = {}
        self.states: dict[int, EntityState] = {}
        # Every state as it arrived, in order (states_seen).
        self.state_history: list[EntityState] = []

    # -- power

    async def boot(self, connect: bool = True) -> None:
        """Start the firmware; connect the fake HA unless `connect` is False."""
        if _port_open(self.port):
            pytest.fail(f"port {self.port} is in use")
        self._reset_connection()
        self.boots += 1
        env = dict(
            os.environ,
            DISPLAY=self.x.name,
            ESPHOME_PREFDIR=str(self.prefdir),
            SDL_AUDIODRIVER="dummy",
            KNOB_API_PORT=str(self.port),
        )
        if self.first_boot:
            env["KNOB_FIRST_BOOT_HELP"] = "1"
        if self.no_knob:
            env["KNOB_NO_KNOB"] = "1"
        with self.log_path.open("a") as log:
            log.write(f"===== boot {self.boots} =====\n")
            log.flush()
            self.proc = subprocess.Popen(
                [str(self.firmware)],
                stdout=log,
                stderr=subprocess.STDOUT,
                env=env,
            )
        proc = self.proc
        await wait_for(
            lambda: proc.poll() is not None or _port_open(self.port),
            15,
            "the firmware's API port",
        )
        if proc.poll() is not None:
            pytest.fail(
                f"firmware exited with {proc.returncode}; see {self.log_path}"
            )
        if connect:
            await self.connect_ha()

    def _api_client(self) -> APIClient:
        # The name dev builds let in while a test run holds the knob
        # (test_hold).
        return APIClient("127.0.0.1", self.port, None, client_info=TEST_CLIENT)

    async def connect_ha(self) -> None:
        """Connect the fake HA, as HA does when it starts or sees the device."""
        assert self.client is None, "the fake HA is already connected"
        self._reset_connection()
        client = self.client = self._api_client()
        await client.connect(login=True)
        entities, services = await client.list_entities_services()
        self.entities = {e.object_id: e for e in entities}
        self.services = {s.name: s for s in services}

        def on_state(state: EntityState) -> None:
            self.states[state.key] = state
            self.state_history.append(state)

        client.subscribe_states(on_state)

        def on_state_sub(entity_id: str, attribute: str | None) -> None:
            key = (entity_id, attribute or None)
            if key not in self.subscriptions:
                self.subscriptions.append(key)
            if key in self.ha_states:
                client.send_home_assistant_state(
                    entity_id, attribute, self.ha_states[key]
                )

        client.subscribe_service_calls(self._on_action)
        client.subscribe_home_assistant_states(on_state_sub, on_state_sub)

    async def disconnect_ha(self) -> None:
        """Disconnect the fake HA, as when HA restarts.

        The firmware keeps running.
        """
        assert self.client is not None, "the fake HA isn't connected"
        await self.client.disconnect()
        self.client = None

    def _note_peak(self) -> None:
        if self.proc is not None:
            self.peak_rss_kb = max(self.peak_rss_kb, peak_rss_kb(self.proc.pid))

    async def shutdown(self) -> None:
        """Disconnect and stop the firmware, if it's running."""
        self._note_peak()
        if self.client is not None:
            gone = self.proc is None or self.proc.poll() is not None
            try:
                await self.client.disconnect(force=gone)
            # The firmware may have gone mid-request.
            except Exception:  # pylint: disable=broad-exception-caught
                pass
            self.client = None
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    async def power_cycle(self) -> None:
        """Pull the plug and boot again.

        Whatever the firmware hasn't saved yet is lost.
        """
        self._note_peak()
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=10)
        await self.shutdown()
        await self.boot()

    async def wait_for_restart(self, timeout: float = 10) -> None:
        """Wait for the firmware to restart itself, then boot it again.

        On the host platform a restart (button, OTA, a settings change) ends the
        process with exit code 0; this boots it again, as the bootloader would.
        """
        proc = self.proc
        await wait_for(
            lambda: proc.poll() is not None, timeout, "the firmware to restart"
        )
        assert (
            proc.returncode == 0
        ), f"firmware exited with {proc.returncode}; see {self.log_path}"
        await self.shutdown()
        await self.boot()

    # -- logs

    def log(self) -> str:
        return re.sub(
            r"\x1b\[[0-9;]*m", "", self.log_path.read_text(errors="replace")
        )

    def errors(self) -> list[str]:
        """Error lines in the log, apart from those the test expects."""
        return [
            line
            for line in self.log().splitlines()
            if "[E][" in line
            and not any(p.search(line) for p in self.expected_errors)
        ]

    def expect_errors(self, *patterns: str) -> None:
        """Let error lines matching these regexes past the end-of-test check."""
        self.expected_errors += [re.compile(p) for p in patterns]

    # -- Home Assistant side

    def set_ha_state(
        self, entity_id: str, state: str, **attributes: object
    ) -> None:
        """Set an entity's state and attributes, as HA would.

        Push what the device follows. Like HA's ESPHome integration, a
        subscription is only sent an update when something it cares about
        changed: the state, for a state subscription; for an attribute
        subscription, the state or that attribute. Attribute values are
        formatted as HA formats them (`fake_ha.ha_format`); a None attribute is
        removed and not sent.
        """
        state_changed = self.ha_states.get((entity_id, None)) != state
        self.ha_states[(entity_id, None)] = state
        changed = {(entity_id, None)} if state_changed else set()
        for name, value in attributes.items():
            key = (entity_id, name)
            if (text := ha_format(value)) is None:
                self.ha_states.pop(key, None)
                continue
            if state_changed or self.ha_states.get(key) != text:
                changed.add(key)
            self.ha_states[key] = text
        # Each (entity, attribute) subscription is tracked separately, so one
        # state change reaches the device in subscription order.
        if self.client is None:
            return
        for key in self.subscriptions:
            if key in changed:
                self.client.send_home_assistant_state(
                    key[0], key[1], self.ha_states[key]
                )

    def add_ha_entity(self, entity: FakeEntity) -> FakeEntity:
        """Have the fake HA serve `entity` and apply the device's actions."""
        self.ha_entities[entity.entity_id] = entity
        self.publish(entity)
        return entity

    def publish(self, entity: FakeEntity) -> None:
        """Push an entity's current state, e.g.

        after a test changed it "remotely".
        """
        self.set_ha_state(entity.entity_id, entity.state, **entity.attributes)

    def _on_action(self, call: HomeassistantServiceCall) -> None:
        self.actions.append(call)
        entity = self.ha_entities.get(call.data.get("entity_id", ""))
        if entity is not None and entity.handle(call.service, call.data):
            self.publish(entity)
        if call.call_id:  # the device waits to hear how it went
            if call.service in self.held_actions:
                self._held.append((call, entity))
            else:
                self._respond(call, entity)

    def release_held_actions(self) -> int:
        """Answer the held actions now; return how many there were."""
        held, self._held = self._held, []
        self.held_actions.clear()
        for call, entity in held:
            self._respond(call, entity)
        return len(held)

    def _respond(
        self, call: HomeassistantServiceCall, entity: FakeEntity | None
    ) -> None:
        """Answer an action as HA's ESPHome integration does.

        For an action called with `on_success`/`on_error`, HA renders
        `data_template` into the data, calls the action, renders
        `response_template` (strictly) with the result as `response`, and sends
        {"response": ...} as JSON; a failure sends its message instead.
        """
        try:
            data: dict[str, object] = dict(call.data)
            data.update(
                {
                    key: render_template(value, call.variables)
                    for key, value in call.data_template.items()
                }
            )
            payload = b""
            if call.wants_response:
                if call.service in self.ha_responders:
                    result = self.ha_responders[call.service](data)
                elif entity is not None:
                    result = entity.respond(call.service, data)
                else:
                    raise LookupError(f"nothing answers {call.service}")
                if call.response_template:
                    result = render_template(
                        call.response_template,
                        {"response": result},
                        strict=True,
                    )
                payload = json.dumps({"response": result}).encode()
        # Any failure goes back to the device.
        except Exception as ex:  # pylint: disable=broad-exception-caught
            self.client.send_homeassistant_action_response(
                call.call_id, False, str(ex)
            )
            return
        self.client.send_homeassistant_action_response(
            call.call_id, True, "", payload
        )

    def actions_named(self, name: str) -> list[HomeassistantServiceCall]:
        return [a for a in self.actions if a.service == name]

    async def wait_for_action(
        self, name: str, timeout: float = 5
    ) -> HomeassistantServiceCall:
        return await wait_for(
            lambda: next(iter(self.actions_named(name)), None),
            timeout,
            f"HA action {name}",
        )

    # -- device side

    async def call(self, action: str, **data: object) -> None:
        """Call an API action (the test hooks in tests/host/controls.yaml)."""
        await self.client.execute_service(self.services[action], data)

    async def call_for_response(self, action: str, **data: object) -> object:
        """Call an API action that responds; return its JSON, or None."""
        response = await self.client.execute_service(
            self.services[action], data, return_response=True
        )
        assert response is not None and response.success, response
        return (
            json.loads(response.response_data)
            if response.response_data
            else None
        )

    def press_button(self, object_id: str) -> None:
        self.client.button_command(self.entities[object_id].key)

    def states_seen(self, object_id: str) -> list[object]:
        """An entity's states since it connected, repeats dropped.

        For a state that changes and changes back faster than a test can look.
        """
        key = self.entities[object_id].key
        seen: list[object] = []
        for state in self.state_history:
            if state.key == key and (not seen or seen[-1] != state.state):
                seen.append(state.state)
        return seen

    def state_of(self, object_id: str) -> object:
        state = self.states.get(self.entities[object_id].key)
        return getattr(state, "state", None)

    async def wait_for_state(
        self, object_id: str, value: object, timeout: float = 5
    ) -> None:
        await wait_for(
            lambda: self.state_of(object_id) == value,
            timeout,
            lambda: (
                f"{object_id} == {value!r}"
                f" (is {self.state_of(object_id)!r})"
            ),
        )

    async def knob_to_page(self, page: str) -> None:
        """Turn the knob forward, a step at a time, until `page` is shown.

        Each step waits for the page to change rather than for a set time: under
        load a change can take longer, and a second step would overshoot. Then
        it waits for the arc menu that turning the knob brings up to close
        (`menu_peek_ms`), so the page itself takes the next touch.
        """
        for _ in range(6):
            current = self.state_of("current_page")
            if current == page:
                break
            await self.call("test_knob_left")
            await wait_for(
                lambda was=current: self.state_of("current_page") != was,
                5,
                lambda was=current: f"the page to change from {was}",
            )
        await self.wait_for_state("current_page", page)
        await self.wait_for_state("currently_active_popup", "none")

    # -- screen

    async def caught_up(self) -> None:
        """Wait until the firmware's main loop has run a little past now.

        Each round trip to the API is answered from the main loop, which also
        polls the touchscreen (16 ms) and runs LVGL's input reads (30 ms). Under
        load one LVGL redraw can stall that loop for most of a second.
        """
        if self.client is None:  # no API connection to sync with
            await asyncio.sleep(0.1)
            return
        for _ in range(2):
            await asyncio.sleep(0.04)
            await self.client.device_info()

    def _log_count(self, text: str) -> int:
        return self.log().count(text)

    async def press(self, x: int, y: int) -> None:
        """Touch the screen and wait until the firmware has read the touch.

        The host touchscreen only sees the pointer as it is when the main loop
        polls it. If the loop stalls (one LVGL redraw under load can take most
        of a second), a press, a whole swipe or a release can come and go
        unseen; so each step waits for the firmware's log to show it.
        """
        seen = self._log_count("Touch at (")
        self.x.press(x, y)
        await wait_for(
            lambda: self._log_count("Touch at (") > seen,
            10,
            f"the firmware to see the touch at ({x}, {y})",
        )

    async def release(self) -> None:
        """Lift the finger once LVGL has read it; wait for the firmware."""
        await self.caught_up()
        seen = self._log_count("Touch released")
        self.x.release()
        await wait_for(
            lambda: self._log_count("Touch released") > seen,
            10,
            "the firmware to see the release",
        )

    async def tap(self, x: int, y: int, hold: float = 0.15) -> None:
        """A tap.

        The host build has no long press (tests/host/controls.yaml), so a hold
        that a stalled loop stretches still clicks.
        """
        await self.press(x, y)
        await asyncio.sleep(hold)
        await self.release()

    async def swipe(
        self,
        start: tuple[int, int],
        end: tuple[int, int],
        duration: float = 0.3,
        steps: int = 60,
        hold: float = 0,
        flick: bool = False,
    ) -> None:
        """Drag with continuous motion, then hold still `hold` seconds.

        LVGL drops a gesture if a read sees no movement. A hold before lifting
        ends a drag without a flick. Lifting otherwise waits for the firmware
        to read the last move, which holds the finger still a moment too.

        A `flick` lifts it at once, still moving. Under load the loop reads
        the finger seldom, and the speed it reads is rough; tests that need a
        flick of a given speed have the firmware start one (the media
        browser's "flick").
        """
        await self.press(*start)
        await self.caught_up()
        for i in range(1, steps + 1):
            await asyncio.sleep(duration / steps)
            self.x.move(
                start[0] + (end[0] - start[0]) * i // steps,
                start[1] + (end[1] - start[1]) * i // steps,
            )
        if hold:
            await asyncio.sleep(hold)
        if flick:
            seen = self._log_count("Touch released")
            self.x.release()
            await wait_for(
                lambda: self._log_count("Touch released") > seen,
                10,
                "the firmware to see the release",
            )
        else:
            await self.release()

    async def swipes(
        self,
        moves: list[tuple[tuple[int, int], tuple[int, int]]],
        duration: float = 0.1,
        gap: float = 0.1,
    ) -> None:
        """Several swipes, (start, end) each, `gap` seconds apart.

        The firmware times them itself (test_touch_swipes, a dev action), on
        the host as on a knob: sent one by one, the next would follow the last
        only after a round trip or two, too late to land within
        menu_peek_swipe_ms.
        """
        await self.caught_up()
        pressed = self._log_count("Touch at (")
        released = self._log_count("Touch released")
        await self.call(
            "test_touch_swipes",
            x0=[start[0] for start, _ in moves],
            y0=[start[1] for start, _ in moves],
            x1=[end[0] for _, end in moves],
            y1=[end[1] for _, end in moves],
            duration_ms=round(duration * 1000),
            gap_ms=round(gap * 1000),
        )
        await wait_for(
            lambda: self._log_count("Touch at (") >= pressed + len(moves)
            and self._log_count("Touch released") >= released + len(moves),
            10,
            "the firmware to finish the swipes",
        )

    async def double_tap(self, x: int, y: int) -> None:
        """Two quick taps, within LVGL's double-click time (400 ms).

        The firmware times them (test_touch_swipes, standing still): sent one
        by one, the second would come too late on a knob. Without the API
        (HA disconnected), on the host they're mouse clicks.
        """
        if self.client is None:
            for _ in range(2):
                self.x.press(x, y)
                await asyncio.sleep(0.08)
                self.x.release()
                await asyncio.sleep(0.1)
            return
        await self.swipes([((x, y), (x, y))] * 2, duration=0.08, gap=0.1)

    async def settle(self, seconds: float = 1.0) -> None:
        """Let LVGL finish animations and redraw."""
        await asyncio.sleep(seconds)


async def wait_for(
    predicate: Callable[[], object],
    timeout: float,
    what: str | Callable[[], str],
) -> object:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := predicate():
            return result
        await asyncio.sleep(0.05)
    raise AssertionError(
        f"timed out after {timeout}s waiting for"
        f" {what() if callable(what) else what}"
    )


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def peak_rss_kb(pid: int) -> int:
    """A process's peak resident memory (VmHWM), or 0 once it's gone."""
    try:
        for line in (
            Path(f"/proc/{pid}/status").read_text(encoding="utf-8").splitlines()
        ):
            if line.startswith("VmHWM:"):
                return int(line.split()[1])
    except OSError:
        pass
    return 0


def _port_open(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


@pytest.fixture(name="firmware", scope="session")
def fixture_firmware(request: pytest.FixtureRequest) -> Path:
    path = Path(request.config.getoption("--firmware"))
    if not path.exists():
        pytest.skip(f"host firmware not built: {path} (see tests/README.md)")
    return path


@pytest.fixture
def image_server() -> Iterator[ImageServer]:
    """Album art over HTTP on 127.0.0.1 (tests/image_server.py)."""
    server = ImageServer()
    yield server
    server.close()


@pytest.fixture
def xserver(request: pytest.FixtureRequest) -> Iterator[XServer]:
    x = XServer()
    yield x
    request.node.user_properties.append(
        ("xvfb_peak_kb", peak_rss_kb(x.proc.pid))
    )
    x.close()


@pytest_asyncio.fixture(name="knob", loop_scope="session", scope="session")
async def fixture_knob(
    request: pytest.FixtureRequest,
    firmware: Path,
    tmp_path_factory: pytest.TempPathFactory,
) -> AsyncIterator[dict | None]:
    """With --device: the knob's connection details and starting settings.

    The settings each test starts from are the host build's fresh-boot
    settings. The run holds the knob
    (test_hold): it saves its own settings (a copy goes to
    tests/output/knob-settings-before.json) and keeps Home Assistant out. At
    the end, test_recover puts the settings back and lets HA in, and the run
    fails if they didn't all come back. None without --device."""
    address = request.config.getoption("--device")
    if not address:
        yield None
        return
    # real_device imports this module.
    # pylint: disable-next=import-outside-toplevel
    from real_device import read_api_key

    secrets = request.config.getoption("--device-secrets")
    if not secrets:
        raise pytest.UsageError(
            "--device needs --device-secrets (for the API key)"
        )
    api = request.config.getoption("--device-api") or f"{address}:6053"
    api_host, _, api_port = api.rpartition(":")
    http = address if "://" in address else f"http://{address}"

    # The host build's settings on a fresh boot.
    x = XServer()
    tmp = tmp_path_factory.mktemp("defaults")
    host = Device(firmware, x, tmp / "prefs", tmp / "host.log")
    try:
        await host.boot()
        await host.settle(1)
        defaults = await host.call_for_response("test_export_settings")
    finally:
        await host.shutdown()
        x.close()

    # pylint: disable=import-outside-toplevel
    from real_device import http as knob_http
    from real_device import knob_action

    # pylint: enable=import-outside-toplevel

    key = read_api_key(Path(secrets))
    api_port = int(api_port)
    held = await knob_action(api_host, api_port, key, "test_state")
    if held["holding"]:
        # A run that died left it held: its saved settings are the knob's own.
        print(
            "the knob was still held by an earlier run;"
            " recovering from it at the end"
        )
    await knob_action(api_host, api_port, key, "test_hold")
    saved = (await knob_action(api_host, api_port, key, "test_state"))[
        "saved_settings"
    ]
    OUTPUT_DIR.mkdir(exist_ok=True)
    (OUTPUT_DIR / "knob-settings-before.json").write_text(
        json.dumps(saved, indent=1, ensure_ascii=False)
    )
    try:
        yield {
            "http": http,
            "api_host": api_host,
            "api_port": api_port,
            "key": key,
            "defaults": defaults,
        }
    finally:
        # Put the knob's settings back, and check they are: a run must never
        # leave someone's knob set up differently.
        result = await knob_action(api_host, api_port, key, "test_recover")
        now = knob_http("GET", f"{http}/settings.json").json()["settings"]
        if not result["ok"] or now != saved["settings"]:
            differ = {
                k: (saved["settings"].get(k), now.get(k))
                for k in set(saved["settings"]) | set(now)
                if saved["settings"].get(k) != now.get(k)
            }
            pytest.fail(
                f"the knob's settings weren't all put back"
                f" ({result}; was, is: {differ}); "
                f"they're in {OUTPUT_DIR / "knob-settings-before.json"}"
            )


@pytest_asyncio.fixture(name="device")
async def fixture_device(
    firmware: Path,
    knob: dict | None,
    tmp_path: Path,
    request: pytest.FixtureRequest,
) -> AsyncIterator[Device]:
    """A booted device; fails the test if the firmware died or logged errors."""
    OUTPUT_DIR.mkdir(exist_ok=True)
    # Test ids can hold "/" (parameters like "library://track/1").
    log_path = OUTPUT_DIR / (
        re.sub(r"[^\w.\-\[\]=]+", "_", request.node.name) + ".log"
    )
    log_path.unlink(missing_ok=True)
    connect = request.node.get_closest_marker("no_ha") is None
    first_boot = request.node.get_closest_marker("first_boot") is not None
    if knob is not None:
        # pylint: disable-next=import-outside-toplevel
        from real_device import RealDevice

        dev: Device = RealDevice(
            knob["http"],
            knob["api_host"],
            knob["api_port"],
            knob["key"],
            knob["defaults"],
            log_path,
        )
    else:
        dev = Device(
            firmware,
            request.getfixturevalue("xserver"),
            tmp_path / "prefs",
            log_path,
        )
        dev.first_boot = first_boot
        dev.no_knob = request.node.get_closest_marker("no_knob") is not None
    try:
        # @pytest.mark.no_ha boots without the fake HA; the test calls
        # connect_ha().
        if knob is not None:
            await dev.start(connect)
        else:
            await dev.boot(connect=connect)
        yield dev
        proc = dev.proc
        assert (
            proc.poll() is None
        ), f"firmware exited with {proc.returncode}; see {log_path}"
        assert dev.errors() == [], f"firmware logged errors; see {log_path}"
    finally:
        await dev.shutdown()
        request.node.user_properties.append(
            ("firmware_peak_kb", dev.peak_rss_kb)
        )


# ------------------------------------------------------------------- golden


Box = tuple[int, int, int, int]  # left, top, right, bottom


@pytest.fixture
def check_screen(
    device: Device, request: pytest.FixtureRequest
) -> Callable[..., None]:
    """Compare the screen with tests/golden/<name>.png, ignoring `masks`."""
    update = request.config.getoption("--update-golden")

    def check(name: str, masks: tuple[Box, ...] = ()) -> None:
        actual = device.x.screenshot()
        golden_path = GOLDEN_DIR / f"{name}.png"
        if update or not golden_path.exists():
            GOLDEN_DIR.mkdir(exist_ok=True)
            actual.save(golden_path)
            if not update:
                pytest.fail(
                    f"no golden image yet; wrote {golden_path},"
                    " check it and rerun"
                )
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
            overlay = Image.blend(
                golden, Image.new("RGB", SCREEN, "white"), 0.6
            )
            overlay.paste((255, 0, 0), mask=changed)
            overlay.save(OUTPUT_DIR / f"{name}.diff.png")
            pytest.fail(
                f"{name}: {count} of {total} pixels differ"
                f" from {golden_path.name}; "
                f"see tests/output/{name}.actual.png and .diff.png"
            )

    return check
