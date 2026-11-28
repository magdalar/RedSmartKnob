# Host UI regression tests

These tests run the real RedSmartKnob firmware with no hardware. ESPHome
builds [`host/controls.yaml`](host/controls.yaml) for its `host` platform: the
same `RedSmartKnob/main.yaml` app as the devices, compiled as a Linux program,
with an SDL window as the 360x360 display and the mouse as the touchscreen.
Wi-Fi is switched off (`enable_wifi: false`) because `host` has none.

For each test, [`conftest.py`](conftest.py) starts:

- **Xvfb**, a virtual X server the size of the screen, which the firmware draws
  into. Taps and swipes are sent to it as XTEST mouse events, and screenshots
  are read back from it.
- **the firmware**, with its preferences in a fresh temp dir (`ESPHOME_PREFDIR`).
- **a fake Home Assistant**: an `aioesphomeapi` client that connects to the
  firmware's API, serves the entity states the firmware subscribes to
  (`Device.set_ha_state`), records the HA actions it calls (`Device.actions`),
  and reads its entities (`Device.state_of("current_page")`).

`host/controls.yaml` also defines test-only API actions: `test_knob_left` and
`test_knob_right` run the scripts the rotary encoder runs, and
`test_navigate_to` jumps to a page.

Any test fails if the firmware exits or logs an error (`[E]`).

## Running

Needs a C++ compiler, SDL2 headers and Xvfb (`apt install build-essential
libsdl2-dev xvfb`), uv, and a venv with `requirements.txt`. From the repo root:

```bash
python3 -m venv .venv && .venv/bin/pip install -r tests/requirements.txt
scripts/test.sh                      # validate configs, build host firmware, run tests
scripts/test.sh -- -k swipe -x       # arguments after -- go to pytest
.venv/bin/python -m pytest tests     # tests only, with the firmware already built
```

The first host build takes ~3 minutes; a full run then takes about a minute.
Firmware logs from the last run are in `tests/output/<test>.log`.

## Screenshots

`check_screen("name")` compares the screen with `golden/name.png`. A pixel
counts as changed when a channel differs by more than 24, and the check fails
when more than 0.2% of pixels changed. On failure it writes
`output/name.actual.png` and `output/name.diff.png` (golden dimmed, changes in
red). Pass `masks=` for regions that change on their own: `CLOCK` (the time
page's date and clock) and `PROGRESS` (the position label while playing).

When a change to the UI is intended, regenerate and review the images before
committing them:

```bash
scripts/test.sh -- --update-golden
```

A test whose golden image doesn't exist yet writes it and fails, so a new image
is always looked at once.

## Writing tests

```python
async def test_something(device: Device, check_screen) -> None:
    await device.settle(1)                                   # let boot finish
    device.set_ha_state(PLAYER, "playing", **NOW_PLAYING)    # HA pushes a state
    await device.tap(180, 180)                               # touch the screen
    await device.wait_for_state("currently_active_popup", "media_controls")
    call = await device.wait_for_action("media_player.media_play_pause")
    check_screen("my_screen")
```

Things worth knowing:

- HA sends one state change to the device as separate (entity, attribute)
  updates, in the order the device subscribed. `set_ha_state` does the same.
  The order matters: a new `media_content_id` clears the track metadata.
- `navigate_left` moves forward through the pages (time, media, playlists, and
  light/fan when enabled); `navigate_right` moves back.
- Swipes need continuous motion and must start clear of arcs and sliders,
  which take the drag instead (the media page's volume arc runs along its left
  edge). The SDL touchscreen polls every 16ms, like the devices' interrupt-driven
  CST816; at ESPHome's default of 50ms, LVGL never sees a swipe.
- Only controls mode is covered: ESPHome's sendspin components are ESP32-only.
  `scripts/test.sh --devices` still compiles sendspin mode for each device.
