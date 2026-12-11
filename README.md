# RedSmartKnob

This repository provides an ESPHome based firmware for an ESP32 based media
player, either controlling a Music Assistant Media Player via Home Assistant,
and optionally also having this device _be_ the sendspin media player via local
audio AUX output. This was inspired heavily by
https://github.com/RealDeco/sendspin-guition.

## Screenshots

| <img src="./devices/guition-redknob-jc3636k518c/device.jpg" width="250" alt="Red Smart Knob"> | <img src="./devices/guition-silverpuck-jc3636w518c/device.jpg" width="250" alt="Silver Puck"> |
|:---:|:---:|
| *Red Smart Knob, the repo's namesake.* | *Silver Puck, running off a QI charger.* |

## Expectations

This firmware expects use of ESPHome, Home Assistant and Music Assistant. Note
that any configuration requesting an HA Media Player should provide the entity
id pointing to the Music Assistant variant of that media player for best
results.

## How to use this

This firmware comes in two modes:

  - Sendspin mode: the device _is_ the media player (e.g. use the AUX out)
  - Controls mode: the device controls a remote Music Assistant Media Player

There each device also provides `*.dev.yaml` files for local development, or to assign passwords and encryption via `secrets.yaml`.

Once flashed, be sure to:

  - Add the device in Home Assistant
  - Enable "Allow the device to perform Home Assistant actions" from the ESPHome integration overview. [Screenshot](screenshots/homeassistant-perform-actions.png)
  - Configure the device in Home Assistant, to set the relevant entity ids. The device will reboot to enact the changes.

### Gestures

Swipe down for the menu, swipe up for the media controls, and swipe sideways
(or turn the knob) to change page. A tap on the now-playing details at the
bottom of the time and now-playing pages opens the media controls too, and so
do a double tap on the now-playing page and a tap on its big pause icon. A new knob shows this as a gesture guide when
it boots, until you close it with a tap, a swipe or a knob turn (the idle
timeout leaves it up, though the screen still turns off). The "Show
Gesture Guide" button in Home Assistant brings it back.

### Saving and restoring settings

Open `http://<device address>/settings` in a browser on the same network to
download every setting (everything under Configuration in Home Assistant) as one
JSON file, or to import such a file. Use it to keep a backup, to copy settings to
another knob, or to keep them when switching between published and locally
built firmware. Importing changes only the settings in the file that differ. It
lists what it skipped: settings this firmware doesn't have, values that no longer
fit (say, a select option that's gone), and settings the file doesn't have, which
keep their current values. Settings renamed since the file was made are still
imported. A changed entity setting reboots the knob, as when you change it in
Home Assistant.

The page has no password: anyone on your network can change the settings. The
knob refuses requests made by other web sites, so a page you visit can't.

NOTE: If using TTS announcements, remember to use the Music Assistant `media_player` entity within Home Assistant, rather than the device directly. MA will handle the audio stream format mismatches much more gracefully.

## Supported Devices

Follow the Flash links to install.

<table>
  <thead>
    <tr>
        <th>Device model</th>
        <th>Image</th>
        <th>Description</th>
        <th>Details</th>
        <th>Flash It!</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td><ul>
        <li>Guition JC3636K518C</li>
        <li>WaveShare ESP32-S3-Knob-Touch-LCD-1.8</li>
      </ul></td>
      <td><img src="./devices/guition-redknob-jc3636k518c/device.jpg" width="100" alt="Red Smart Knob"></td>
      <td>1.8" ESP32-S3 Rotary Knob (Red, Blue or Black)</td>
      <td><a href="devices/guition-redknob-jc3636k518c/README.md">Details</a></td>
      <td><a href="https://magdalar.github.io/RedSmartKnob/redknob.sendspin/"><img src="https://img.shields.io/badge/FLASH-Sendspin-brightgreen?style=for-the-badge" alt="Open Installer for Sendspin mode"></a><br><a href="https://magdalar.github.io/RedSmartKnob/redknob.controls/"><img src="https://img.shields.io/badge/FLASH-Controls-blue?style=for-the-badge" alt="Open Installer for Controls mode"></a>
    </tr>
    <tr>
      <td><ul>
        <li>Guition JC3636W518C</li>
      </ul></td>
      <td><img src="./devices/guition-silverpuck-jc3636w518c/device.jpg" width="100" alt="Silver Puck"></td>
      <td>1.8" ESP32-S3 Silver Puck</td>
      <td><a href="devices/guition-silverpuck-jc3636w518c/README.md">Details</a></td>
      <td><a href="https://magdalar.github.io/RedSmartKnob/silverpuck.sendspin/"><img src="https://img.shields.io/badge/FLASH-Sendspin-brightgreen?style=for-the-badge" alt="Open Installer for Sendspin mode"></a><br><a href="https://magdalar.github.io/RedSmartKnob/silverpuck.controls/"><img src="https://img.shields.io/badge/FLASH-Controls-blue?style=for-the-badge" alt="Open Installer for Controls mode"></a>
    </tr>
  </tbody>
</table>

## Development

### Tools

  - [uv](https://docs.astral.sh/uv/) (provides `uvx`, used to install ESPHome and run `ewt-gen`)
  - ESPHome, at the version pinned in [`.esphome-version`](.esphome-version),
    which CI and `scripts/` use (the configs require at least the `min_version`
    in [`RedSmartKnob/esphome.yaml`](RedSmartKnob/esphome.yaml)).
    `scripts/esphome.sh` runs it through `uvx`; to install it instead:
    `uv tool install "esphome==$(cat .esphome-version)"`
  - `git` and GNU `patch` (the Opus codec pulled in by sendspin patches its
    sources at build time and fails with "'patch' command not found" without it)
  - `esptool` (bundled with ESPHome) and USB access to the device, for flashing
  - For the tests: a C++ compiler, CMake, SDL2 and Xvfb (on Debian/Ubuntu:
    `apt install build-essential cmake libsdl2-dev xvfb`), and a Python venv with
    `tests/requirements.txt`

ESPHome downloads the ESP-IDF toolchain on first build (about 2 GB in
`~/.cache/esphome`). A cold build takes several minutes; later builds are
incremental. [`scripts/esphome.sh`](scripts/esphome.sh) runs the ESPHome version in
`.esphome-version` and keeps builds (about 1 GB per device config) in
`~/.cache/red-smart-knob/esphome/<version>/`, shared by every checkout and
worktree; plain `esphome` puts them in each config's `.esphome/` instead.
Running the pinned version removes the caches of older versions
(`ESPHOME_KEEP_CACHES=1` keeps them, e.g. while bisecting); a newer one tried
with `ESPHOME_VERSION=<version> scripts/esphome.sh ...` is kept.

### Building locally

Use the `*.dev.yaml` configs. The plain `*.sendspin.yaml` / `*.controls.yaml`
configs pull their packages from the `main` branch on GitHub, so they build
what is published, not your local edits. The dev configs include the local
`device/packages.yaml` and `RedSmartKnob/` instead, and read Wi-Fi and API
credentials from `secrets.yaml`.

```bash
cd devices/guition-redknob-jc3636k518c
cp secrets.yaml.example secrets.yaml     # then edit it
openssl rand -base64 32                  # a valid api_encryption_key

../../scripts/esphome.sh config  redknob.sendspin.dev.yaml   # validate (seconds)
../../scripts/esphome.sh compile redknob.sendspin.dev.yaml   # build
../../scripts/esphome.sh run     redknob.sendspin.dev.yaml   # build + flash over USB or OTA, then show logs
```

For the Red Smart Knob, flash the ESP32-S3 (it shows up as `/dev/ttyACM0`);
see the [device notes](devices/guition-redknob-jc3636k518c/README.md#device-notes)
about its two chips.

### Code style

The code follows Google's style guides: the
[C++ guide](https://google.github.io/styleguide/cppguide.html) (also in the
YAML lambdas), the
[Python guide](https://google.github.io/styleguide/pyguide.html) and the
[shell guide](https://google.github.io/styleguide/shellguide.html).
[`scripts/style.sh`](scripts/style.sh) formats everything (clang-format,
pyink and isort, shfmt) and lints it (pylint with Google's `.pylintrc`,
shellcheck), using pinned versions through `uvx`; `--check` changes nothing
and fails if anything is off, as `scripts/test.sh` runs it.

```bash
scripts/style.sh           # format in place, then lint
scripts/style.sh --check   # what scripts/test.sh runs
```

### Tests

`scripts/test.sh` checks a change without hardware: it checks the code style,
validates every dev config, then builds the app for ESPHome's `host` platform (a Linux program
drawing the 360x360 UI into an SDL window) and runs the tests in `tests/`
against it. A fake Home Assistant talks to the device over the native API,
tests can tap, swipe and restart it, and screenshots are compared with
`tests/golden/`. `--devices` also compiles every device's dev configs.
[`tests/README.md`](tests/README.md) has the details.

```bash
python3 -m venv .venv && .venv/bin/pip install -r tests/requirements.txt
scripts/test.sh                                   # under a minute once built
ESPHOME_VERSION=2026.12.0 scripts/test.sh --devices  # try a new ESPHome release
```

### Dev builds

The `*.dev.yaml` configs include
[`RedSmartKnob/dev_tools.yaml`](RedSmartKnob/dev_tools.yaml), which published
firmware doesn't (its C++ is in `RedSmartKnob/include/dev/`, apart from the
helpers every build uses):

- `http://<device address>/screenshot.bmp` returns what's on the screen as a
  BMP: the active page with the top layer over it, as LVGL draws them. It
  doesn't show the panel's rotation, colour order or backlight.
- HA actions that work the knob as a hand would (Developer tools > Actions,
  or the tests):
  - `test_knob_left` and `test_knob_right` turn the knob one step, as the
    rotary encoder does.
  - `test_touch_press` (`x`, `y`), `test_touch_move` (`x`, `y`) and
    `test_touch_release` touch the screen, in its coordinates (0 to 359), as
    the touchscreen reports a finger: the `on_touch` / `on_release` actions
    run and LVGL sees it. A tap is a press and a release at one point; a swipe
    is a press, a series of moves and a release, a few milliseconds apart.
- `test_ha_action_response` has the knob call an HA action that returns data
  (as the media browser will) and log the answer, or the error.
- A test run can hold the knob: `test_hold` saves its settings on the knob and
  keeps Home Assistant out (only HA; other clients can still connect), until
  `test_recover` puts the settings back and lets HA in again. Both last across
  restarts. `test_state` reports the hold. If a run dies while holding the
  knob, `http://<device address>/test` shows it and has a Recover button.
```bash
curl -o screen.bmp http://<device address>/screenshot.bmp
```

### Settings files

The settings file (see "Saving and restoring settings") covers every entity
with `entity_category: config`, so a new setting needs nothing more. When you
rename a setting or a select option, add the old and new names to
`renamed_settings()` or `renamed_options()` in
[`settings_transfer.h`](RedSmartKnob/include/settings_transfer.h), so files saved
before the rename still import.

Change the file's `version` sparingly. Firmware refuses files with a higher
version, so raising it cuts off every older firmware. Raise it only for a
semantic incompatibility that older firmware would get wrong, such as a value
whose type or units change under the same name. Adding or removing a setting,
renaming one (with the tables above), or changing a select's options or a
number's range doesn't need a new version: import already reports those.

### Firmware site (CI)

Once a day (10:23 UTC), the GitHub workflow checks whether `scripts/`,
`RedSmartKnob/`, `devices/` or the workflow itself changed since its last
successful run, and if so runs `scripts/test.sh` (see [Tests](#tests)), then
builds every non-dev config and publishes the ESP Web Tools installer pages to
GitHub Pages. Nothing is published if the tests fail; the run's `test-output`
artifact has the firmware logs and screenshot diffs. A failed run opens a
"Firmware build failed" issue on GitHub that mentions the repo owner (later
failures comment on it), and the next successful publish closes it. To publish right away, run it by
hand from the repository's Actions tab on GitHub ("Run workflow"). To reproduce it locally (note
`prepare-ci.sh` rewrites the configs in place, so run it on a scratch copy or
`git checkout -- RedSmartKnob devices` afterwards):

```bash
./scripts/prepare-ci.sh -f 2026.11.28.0
./scripts/build-firmware.sh -f 2026.11.28.0 -o site
```

To move to a new ESPHome release, run
`ESPHOME_VERSION=<new> scripts/test.sh --devices`, then change the version in
`.esphome-version` and commit with a message like `Update to esphome 2026.11.1`.

## Known issues

  - Controls mode: a knob that connects while the player is paused shows
    `00:00 / 99:99` until playback resumes. The position label is only
    refreshed by the 1-second tick while playing (`RedSmartKnob/mediaplayer.yaml`).

## References and Inspirations

  - https://github.com/RealDeco/sendspin-guition
  - https://github.com/KrX3D/WaveShare-Knob-ESp32S3 - esphome setup w/ display, HA media player.
