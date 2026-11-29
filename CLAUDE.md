# red-smart-knob

ESPHome firmware (YAML + inline C++ lambdas, LVGL UI) for ESP32-S3 round-display
media knobs. README.md covers what it does, the tools, and how to build.

## Layout

- `RedSmartKnob/`: device-independent firmware. `main.yaml` wires the pieces;
  `lvgl_page_*.yaml` are UI pages, `actions_*.yaml` the HA actions behind them,
  `themes/<colour>/` the theme images and colours. `enable_sendspin` picks
  `sendspin.yaml` + `album_art_sendspin.yaml` or `mediaplayer.yaml` +
  `album_art_url.yaml`, filling the unused slots with `disabled.yaml`.
  `script_stubs.yaml` holds empty scripts that devices `!extend` for their
  hardware. `repo_base_uri` says where images come from (GitHub `main` unless
  a config overrides it, as the dev configs do).
- `devices/<vendor-model>/`: one directory per supported device.
  `device/*.yaml` is the hardware (display, audio, knob, ...), pulled together by
  `device/packages.yaml`. The top-level `<name>.{sendspin,controls}.yaml` are the
  published configs; `<name>.*.dev.yaml` are for local builds.
- `scripts/`: CI helpers. `.github/workflows/publish-firmware.yaml` runs
  `scripts/test.sh`, then builds and publishes the web installer to GitHub
  Pages; a failed run opens a GitHub issue.

## Building and checking changes

- Use the ESPHome version pinned in the workflow:
  `uv tool install esphome==<version>`. Check what's installed with
  `esphome version` before building.
- Always validate and build the `*.dev.yaml` configs. The non-dev configs fetch
  packages from `github.com/magdalar/RedSmartKnob` `main`, so they ignore local
  edits. A dev config needs `secrets.yaml` next to it (copy
  `secrets.yaml.example`; `api_encryption_key` must be valid base64, e.g.
  `openssl rand -base64 32`). `secrets.yaml` and `.esphome/` are gitignored.
- For each device a change touches, run `esphome config <dev.yaml>` (seconds),
  then `esphome compile <dev.yaml>` for both modes (sendspin and controls),
  since `enable_sendspin` switches which files are included. A change in
  `RedSmartKnob/` affects every device.
- A cold compile takes ~5 minutes and ~3.5 GB (toolchain in `~/.cache/esphome`,
  build in the device's `.esphome/`); incremental builds are much faster.
  `rm -rf devices/*/.esphome` when done to reclaim space.
- There's no hardware here: flashing (`esphome run`) and on-device testing are
  the user's. Say which builds you ran and what still needs testing on a device.

## Conventions

- Commit messages: one plain sentence in the imperative, no prefix
  (`Update to esphome 2026.10.2`, `Increase default brightness to 80%`).
- ESPHome upgrades change the pinned version in the workflow (and
  `min_version` in `RedSmartKnob/esphome.yaml` if new features need it). When
  an upstream PR pulled in via `external_components` lands in a release, drop
  the override in the same or a following commit and say which release it
  landed in.
- `prepare-ci.sh` rewrites configs in place for CI; never commit its output.
- Gitea is the source of truth and push-mirrors to GitHub, where the workflow
  runs. The flash links in the READMEs point at the GitHub Pages site; keep them.
- HA entities are for state tracking, debugging and reaching settings, not
  dashboards; the device is the interface. Adding or renaming entities and
  options is fine: update `tests/golden/entities.json` and say so in the PR.
