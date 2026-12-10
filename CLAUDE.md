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
  `include/` holds C++ helpers for the lambdas, pulled in with `esphome:
  includes:` relative to the YAML that uses them (needs ESPHome ≥ 2026.9.0).
  `dev_tools.yaml` and `include/dev/` (screenshots, touch and knob actions,
  test-run hooks) are for the `*.dev.yaml` configs and the host test build
  only; published configs must never include them.
- `devices/<vendor-model>/`: one directory per supported device.
  `device/*.yaml` is the hardware (display, audio, knob, ...), pulled together by
  `device/packages.yaml`. The top-level `<name>.{sendspin,controls}.yaml` are the
  published configs; `<name>.*.dev.yaml` are for local builds.
- `scripts/`: CI helpers. `.github/workflows/publish-firmware.yaml` runs
  `scripts/test.sh`, then builds and publishes the web installer to GitHub
  Pages; a failed run opens a GitHub issue.

## Building and checking changes

- Run ESPHome as `scripts/esphome.sh <args>` (from any directory): it uses the
  version pinned in `.esphome-version`, through `uvx`, and the shared build cache
  below. `ESPHOME_VERSION=<version>` tries another release.
- Always validate and build the `*.dev.yaml` configs. The non-dev configs fetch
  packages from `github.com/magdalar/RedSmartKnob` `main`, so they ignore local
  edits. A dev config needs `secrets.yaml` next to it (copy
  `secrets.yaml.example`; `api_encryption_key` must be valid base64, e.g.
  `openssl rand -base64 32`). `secrets.yaml` and `.esphome/` are gitignored.
- For each device a change touches, run `scripts/esphome.sh config <dev.yaml>`
  (seconds), then `scripts/esphome.sh compile <dev.yaml>` for both modes (sendspin and controls),
  since `enable_sendspin` switches which files are included. A change in
  `RedSmartKnob/` affects every device.
- A cold compile takes ~5 minutes; incremental builds are much faster. The
  toolchain is in `~/.cache/esphome`, and builds (~1 GB per device config) in
  `~/.cache/red-smart-knob/esphome/<version>/`, shared by every worktree and
  session, so don't delete them when done. One lock per version makes
  concurrent builds take turns. Running the pinned version removes caches of
  older versions (set `ESPHOME_KEEP_CACHES=1` when bisecting or comparing
  versions); caches of newer, trial versions stay until you delete them.
- There's no hardware here: flashing (`esphome run`) and on-device testing are
  the user's. Say which builds you ran and what still needs testing on a device.

## Conventions

- Commit messages: one plain sentence in the imperative, no prefix
  (`Update to esphome 2026.10.2`, `Increase default brightness to 80%`).
- ESPHome upgrades change the pinned version in `.esphome-version` (and
  `min_version` in `RedSmartKnob/esphome.yaml` if new features need it). When
  an upstream PR pulled in via `external_components` lands in a release, drop
  the override in the same or a following commit and say which release it
  landed in.
- `prepare-ci.sh` rewrites configs in place for CI; never commit its output.
- Code follows Google's style guides: C++ (in `include/` and in the YAML
  lambdas), Python and shell. Run `scripts/style.sh` before committing: it
  formats with clang-format, pyink, isort and shfmt, and lints with pylint
  (Google's `.pylintrc`) and shellcheck. `scripts/test.sh` fails when
  `scripts/style.sh --check` does. Keep a mechanical reformat in its own
  commit.
- Exceptions to Google's guides: C++ names follow ESPHome's conventions
  (snake_case functions and variables, UPPER_CASE constants), not CamelCase
  and `kName`, as the lambdas sit on ESPHome's API; and the tests import names
  from their helper modules (`from conftest import Device`), not only modules.
- C++ helpers in `RedSmartKnob/include/` go in `namespace redsmartknob` (a
  group can nest its own, like `redsmartknob::settings_transfer`); YAML
  lambdas call them fully qualified.
- Gitea is the source of truth and push-mirrors to GitHub, where the workflow
  runs. The flash links in the READMEs point at the GitHub Pages site; keep them.
- HA entities are for state tracking, debugging and reaching settings, not
  dashboards; the device is the interface. Adding or renaming entities and
  options is fine: update `tests/golden/entities.json` and say so in the PR.
