# Host tests

These tests run the real RedSmartKnob firmware with no hardware. ESPHome
builds [`host/controls.yaml`](host/controls.yaml) for its `host` platform: the
same `RedSmartKnob/main.yaml` app as the devices, compiled as a Linux program,
with an SDL window as the 360x360 display and the mouse as the touchscreen.
Wi-Fi is switched off (`enable_wifi: false`) because `host` has none.

For each test, the `device` fixture in [`conftest.py`](conftest.py) starts:

- **Xvfb**, a virtual X server the size of the screen, which the firmware draws
  into. Taps and swipes are sent to it as XTEST mouse events, and screenshots
  are read back from it.
- **the firmware**, with its saved settings in a fresh temp dir
  (`ESPHOME_PREFDIR`).
- **a fake Home Assistant**: an `aioesphomeapi` client that connects to the
  firmware's API, serves the entity states the firmware subscribes to
  (`Device.set_ha_state`), records the HA actions it calls (`Device.actions`),
  and reads and controls its entities (`Device.state_of`, `Device.entities`,
  `Device.press_button`).

The fake HA can also hold entities that react to the actions the firmware
calls, from [`fake_ha.py`](fake_ha.py): `FakeMediaPlayer` (a Music Assistant
player with a queue of tracks), `FakeLight`, and `FakeFan` (with 3 speeds by
default, or any `speed_count`; requests snap to a speed as in HA). Add one with
`device.add_ha_entity(...)`; when the firmware calls an action on it (say
`media_player.media_play_pause`), it updates its state the way HA would and the
new state is pushed to the firmware. To change one "remotely", as another app
would, change it and call `device.publish(entity)`. They last across reboots,
like HA's states.

Actions the firmware calls with `on_success`/`on_error` get an answer, as from
HA's ESPHome integration: the fake HA renders `data_template` into the data
and `response_template` over the result (`fake_ha.render_template`: HA's
sandbox, `to_json`, `config_entry_id()`, and HA's parsing of the rendered text),
and sends `{"response": ...}`, or the error if the action failed. The result
comes from `device.ha_responders[action]` (a function of the action's data) or
from the entity's `respond()`. `FakeMusicLibrary` is Music Assistant's library
as `media_player.browse_media` (give it to a `FakeMediaPlayer` as `library=`)
and `music_assistant.get_library` (`device.ha_responders[...] =
library.get_library`) show it. `test_ha_action_response` (in
`RedSmartKnob/dev_tools.yaml`, so on a knob too) has the firmware call any such
action and log the answer; `tests/test_fake_ha.py` uses it.

The device can reboot within a test. On `host`, a restart (the Restart button,
or the reboot after a settings change) ends the process with exit code 0;
`Device.wait_for_restart()` waits for that and boots the firmware again,
keeping its saved settings and HA's entity states, as on a real device.
`Device.power_cycle()` stops it without warning and boots it again. The fake HA can
also come and go while the firmware keeps running: `Device.disconnect_ha()`
and `Device.connect_ha()`, as when HA restarts; mark a test
`@pytest.mark.no_ha` to boot the device with HA absent. The host build boots as if
the gesture guide (the help popup) had been seen; mark a test
`@pytest.mark.first_boot` to boot it as a new device, which shows the guide
until someone closes it. On a knob, each test closes the guide if it's up. The host build
stands in for a device with a knob; mark a test `@pytest.mark.no_knob` to boot
it as one without (silverpuck). Each boot
gets a fresh API connection, so `subscriptions`, `actions` and entity states
start empty; `Device.boots` counts boots. Mark a test that runs much longer than the rest
(like the memory soak in `test_robustness.py`) `@pytest.mark.long`: those run
first, so a parallel run doesn't end waiting on one.

`host/controls.yaml` shortens some waits so tests don't sit through them: the
reboot after an entity setting changes takes 3s (`reboot_request_delay`, 60s
on the devices), a sleep-timer minute lasts 1s (`sleep_timer_minute_ms`), the
"Screen timeout delay" setting goes down to 2s (`screen_timeout_secs_min`,
10s on the devices), and the arc menu that a knob turn or side swipe brings up
closes after 0.5s (`menu_peek_ms`, 0.7s on the devices). The screen and idle
timeouts themselves are as on the devices; set them low in a test that needs
them.

Tests can call API actions: `test_knob_left` and `test_knob_right`
(`device.call("test_knob_left")`) run the scripts the rotary encoder runs
(`knob_turn_left` / `knob_turn_right`). They come from
`RedSmartKnob/dev_tools.yaml`, which the devices' dev builds include too.
`host/controls.yaml` adds `test_export_settings` and
`test_import_settings` run the settings import/export behind the devices'
`/settings` page (the host build has no HTTP server); call them with
`device.call_for_response(...)`, which returns their JSON.

Any test fails if the firmware exits unexpectedly or logs an error (`[E]`).
A test that causes errors on purpose (a failed download, say) lists them with
`device.expect_errors(regex, ...)`; other errors still fail it.

For album art, the `image_server` fixture ([`image_server.py`](image_server.py))
serves JPEGs on 127.0.0.1, standing in for HA's media proxy:
`image_server.url("red")` is a red cover with a lighter square in the middle
(any name works; `rrggbb` picks the colour), made on request, and
`image_server.requests` lists what the knob fetched. Give it to a track as
`Track(..., picture=image_server.url("red"))`. The knob shows the cover on the
media page. Any path outside `/art/` is a 404.

## Running

Needs a C++ compiler, CMake, SDL2 headers and Xvfb (`apt install
build-essential cmake libsdl2-dev xvfb`), uv, and a venv with
`requirements.txt`. From the repo root:

```bash
python3 -m venv .venv && .venv/bin/pip install -r tests/requirements.txt
scripts/test.sh                      # validate configs, build host firmware, run tests
scripts/test.sh -- -k restart -x     # arguments after -- go to pytest
.venv/bin/python -m pytest tests -n 8   # tests only, with the firmware already built
```

The firmware is built in the shared cache (`scripts/esphome.sh`), and
`scripts/test.sh` copies it to `tests/host/.esphome/knob-host`, which the tests
run, so a build in another worktree can't change it under a running suite.

Tests run in parallel (pytest-xdist): `scripts/test.sh` uses twice the CPU
cores by default, since the tests mostly wait; `TEST_WORKERS=0` runs them one
at a time. Each firmware gets its own API port (the fixtures pick a free one
and the host build reads it from `KNOB_API_PORT`), so parallel runs, and runs
in different worktrees, don't collide. On 4 cores the suite takes about 45s
with 8 workers, against about 5 minutes one at a time.

At the end of a run, a "memory" section reports the peak memory of the whole
run (the summed PSS of every process it started: pytest workers, firmwares,
Xvfb servers, sampled twice a second) and each firmware's and X server's peak
resident memory; `tests/output/memory.json` has the numbers per test. One
firmware peaks around 120 MB and one X server around 65 MB; 8 workers peak
around 860 MB in all.

The first host build takes ~3 minutes. Firmware logs from the last run, every
boot of a test in one file, are in `tests/output/<test>.log`.

## On a real knob

The same tests run against a knob flashed with a `*.dev.yaml` config, which
includes `RedSmartKnob/dev_tools.yaml`: `/screenshot.bmp`, touch and knob
actions, and the test-run hold (see "Dev builds" in the top README). Use it when a change needs the certainty of real
hardware (timing, memory, the display driver); the host run stays the everyday
check. `pytest --device <address>` swaps the host firmware for the knob
([`real_device.py`](real_device.py)):

- each test starts from a restart, with the settings the host build has on a
  fresh boot (taken from the host firmware, so build it first), imported
  through `/settings.json`;
- the run holds the knob (`test_hold`): the knob saves its own settings (a
  copy goes to `output/knob-settings-before.json`) and keeps Home Assistant out,
  so HA can't push real states or act on the knob's HA actions. At the end
  `test_recover` puts the settings back and lets HA in, and the run fails if
  they didn't all come back. If a run dies, the knob stays held, with its
  settings saved, until the next run or `http://<knob>/test` recovers it;
- screenshots come from `/screenshot.bmp`, touches go through
  `test_touch_press`, `test_touch_move` and `test_touch_release`, and the log
  comes over the API;
- tests marked `@pytest.mark.host_only("why")` are skipped: pulling the power,
  the host's image server, the host firmware's process, host-only hooks.

Most tests are written for controls mode and the host build's short waits, so
flash a controls test build first:

```bash
scripts/esphome.sh -s reboot_request_delay 3s -s sleep_timer_minute_ms 1000 \
  -s screen_timeout_secs_min 2 run devices/<device>/<name>.controls.dev.yaml
.venv/bin/python -m pytest tests -p no:xdist --device <knob address> \
  --device-secrets devices/<device>/secrets.yaml
```

`--device-api HOST:PORT` points at the knob's API (port 6053) when it's
reached some other way than its address, through a tunnel say. Tests run one
at a time (one knob); the suite takes about 35 minutes. Flash the knob's usual
build again afterwards.

To keep a test working in both places, wait for what the screen or the log
shows (`wait_for`, `wait_for_state`) rather than for a fixed time, and keep a
page from timing out (`idle_timeout_delay`) when a test takes screenshots as it
goes: a knob's screenshot takes about a second.

## Screenshots

`check_screen("name")` compares the screen with `golden/name.png`. A pixel
counts as changed when a channel differs by more than 24, and the check fails
when more than 0.2% of pixels changed. On failure it writes
`output/name.actual.png` and `output/name.diff.png` (golden dimmed, changes in
red). Pass `masks=` boxes for regions that change on their own, like the time
page's clock (`CLOCK` in `test_smoke.py`).

When a change to the UI is intended, regenerate and review the images before
committing them:

```bash
scripts/test.sh -- --update-golden
```

A test whose golden image doesn't exist yet writes it and fails, so a new image
is always looked at once.

`golden/entities.json` works the same way for the device's own entities as HA
sees them (type, name, category, icon, unit, options, ranges), so adding,
renaming or removing one shows up in review: update the snapshot and say so in
the PR (see CLAUDE.md). It covers the app layer only: hardware entities a device adds (battery,
speaker switch, knob) aren't on the host build.

## Contrast

[`contrast.py`](contrast.py) estimates how readable a label is:
`text_contrast(screenshot, box)` returns the WCAG contrast ratio between the
text and its background inside `box`, which should fit the label snugly
(text must be a fair share of its pixels). Compare it with `AA_NORMAL` (4.5)
or `AA_LARGE` (3.0, for text about 18pt or 14pt bold and up).

## Writing tests

Put tests for one area in their own `test_<area>.py`.

```python
async def test_something(device: Device, check_screen) -> None:
    player = device.add_ha_entity(FakeMediaPlayer(playing=True))  # HA has a player
    await device.settle(1)                                   # let boot finish
    await device.tap(180, 180)                               # touch the screen
    await device.tap(180, 198)
    call = await device.wait_for_action("media_player.media_play_pause")
    assert player.state == "paused"                          # HA applied it
    player.handle("media_player.media_next_track", {})       # another remote skips
    device.publish(player)
    check_screen("my_screen")
```

Things worth knowing:

- HA sends one state change to the device as separate (entity, attribute)
  updates, in the order the device subscribed, and only those whose value
  changed: an attribute subscription is sent when its attribute or the entity's
  state changed, a state subscription when the state did. `set_ha_state` (and
  `publish`) do the same.
  The order matters: a new `media_content_id` clears the track metadata.
- HA formats attributes before sending them: booleans as `on`/`off`, lists as
  `(255, 0, 0)`, and an attribute that's missing isn't sent. `set_ha_state`
  does the same (`fake_ha.ha_format`).
- `test_knob_left` and a swipe left move forward through the pages (time,
  media, playlists, and light/fan when enabled); `test_knob_right` and a swipe
  right move back. Each also brings up the arc menu for `menu_peek_ms` (knob)
  or `menu_peek_swipe_ms` (swipe), so
  wait for `currently_active_popup` to be `none` before the next touch
  (`Device.knob_to_page()` does). While it's up, further turns and side swipes
  keep changing page.
- Swipes need continuous motion and must start clear of arcs and sliders,
  which take the drag instead (the media page's progress arc runs along its left
  edge). The SDL touchscreen polls every 16ms, like the devices' interrupt-driven
  CST816; at ESPHome's default of 50ms, LVGL never sees a swipe.
- The touchscreen only sees the pointer as it is when the firmware's main loop
  polls it, and under load one LVGL redraw can stall that loop for most of a
  second: a whole swipe could pass unseen, or a tap read as a long press. So
  `device.press()`, `device.release()`, `tap()` and `swipe()` wait for the
  firmware's log to show each touch and release (`Touch at`, `Touch released`;
  the release line is host-only), and hold still at each end until the loop has
  caught up (`device.caught_up()`, an API round trip). The host build sets
  LVGL's `long_press_time` to 10s; the app has no long-press actions. Wait for
  a state (`wait_for_state`, `knob_to_page()`) rather than a fixed time where
  the firmware reports one.
- Saved text settings longer than 254 bytes are lost on `host`: its preferences
  file stores each entry's length in one byte (ESPHome 2026.11.1), and a
  template text with the default `max_length: 255` needs 256, so
  `host/controls.yaml` shortens the entity settings that tests change. Add any
  other text setting a test needs to survive a restart there. The devices
  aren't affected.

## C++ unit tests

`tests/cpp/*_test.cpp` test the helpers in `RedSmartKnob/include/` on their
own, with [GoogleTest](https://google.github.io/googletest/) and gMock
matchers, where the host tests can't easily reach every case: the timestamp
parser in `media_position.h`, the label cap in `media_label_text.h`, odd and
malformed files for `settings_transfer.h`, and the hold, block list and
recovery in `dev/test_run.h`, and the touch sequence in
`dev/touch_inject.h`. The host tests cover the same code end to end
(`test_settings_transfer.py`, `test_dev_tools.py`).

`scripts/test.sh` builds them with CMake (`tests/cpp/CMakeLists.txt`) in
`tests/cpp/build/` and runs them with `ctest`. CMake fetches GoogleTest and
ArduinoJson on the first build, so it needs network access then. To run them
on their own:

```bash
cmake -S tests/cpp -B tests/cpp/build && cmake --build tests/cpp/build -j
ctest --test-dir tests/cpp/build --output-on-failure    # or run one binary:
tests/cpp/build/settings_transfer_test --gtest_filter='*Renamed*'
```

Each `<name>_test.cpp` becomes its own test program; a new file needs no
CMake change.

The helpers include ESPHome headers, which don't build outside ESPHome. The
tests compile against `tests/cpp/esphome_stubs/` instead: small stand-ins for
just the ESPHome classes the helpers use (entities, `App`, preferences, the
API server, the touchscreen), with the same names and signatures, which a test
fills in and inspects. ArduinoJson is the real library, at the version ESPHome
pins (update it in `CMakeLists.txt` when an ESPHome upgrade changes it).

- When a helper starts using more of ESPHome, add it to the stubs, matching
  ESPHome's signature; the host build checks the helper against the real
  thing.
- `settings_web.h`, `dev/main_loop.h`, `dev/screenshot_web.h` and
  `dev/test_run_web.h` have no unit tests: they're HTTP handlers and FreeRTOS
  hand-offs with little logic of their own, and stubbing the web server would
  test the stubs more than the code. The host build has no HTTP server, so
  only `--device` runs reach them (`real_device.py` uses `/settings.json`,
  `/screenshot.bmp` and `/test`).

## TODO

- Find a test harness for sendspin mode. ESPHome's sendspin components are
  ESP32-only, so only controls mode runs here; `scripts/test.sh --devices`
  still compiles sendspin mode for each device.
- Run the tests in Gitea too, on pull requests and branch pushes, so a failure
  shows before merging (GitHub only runs them daily on `main`): a
  `.gitea/workflows/` job with the same steps as the workflow's `test` job,
  made a required check on `main`. Needs an `act_runner` and Actions enabled
  for the repo.
