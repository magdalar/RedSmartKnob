"""Fake Home Assistant entities that react to the actions the knob calls.

Add one to a test's device with `device.add_ha_entity(...)`. When the firmware
calls an action naming that entity (`media_player.volume_set`, `light.toggle`,
...), the entity updates its state and attributes the way HA (and Music
Assistant, for the player) would, and the device fixture pushes the new state
to the firmware. That closes the loop a test needs: tap, action, HA state, UI.

The models are deliberately small: just the behaviour the firmware relies on.
Actions an entity doesn't know are recorded by the device but change nothing.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass

DEFAULT_PLAYER = "media_player.not_set_yet"  # the default `mediaplayer` substitution
DEFAULT_LIGHT = "light.not_set_yet"
DEFAULT_FAN = "fan.not_set_yet"


def ha_format(value: object) -> str | None:
    """Format an attribute value as HA's ESPHome integration sends it.

    Booleans become "on"/"off", sequences HA's tuple text "(255, 0, 0)", and a
    missing (None) attribute isn't sent at all.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, (list, tuple)):
        return str(tuple(value))
    return str(value)


def _as_bool(value: object) -> bool:
    return str(value).strip().lower() in ("true", "on", "1", "yes")


class FakeEntity:
    """An HA entity: a state, attributes, and the actions it handles."""

    def __init__(self, entity_id: str) -> None:
        self.entity_id = entity_id

    @property
    def domain(self) -> str:
        return self.entity_id.split(".", 1)[0]

    @property
    def state(self) -> str:
        raise NotImplementedError

    @property
    def attributes(self) -> dict[str, object]:
        return {}

    def handle(self, action: str, data: Mapping[str, str]) -> bool:
        """Apply `action` ("domain.service"); return whether the state may have changed."""
        return False


# ------------------------------------------------------------------ media player


@dataclass
class Track:
    title: str
    artist: str
    album: str
    duration: int  # seconds
    content_id: str
    picture: str | None = None  # entity_picture: a path on HA, like "/api/media_player_proxy/..."


def sample_tracks(prefix: str = "library://track") -> list[Track]:
    return [
        Track(f"Track {n}", f"Artist {n}", f"Album {n}", 180 + 15 * n, f"{prefix}/{n}")
        for n in range(1, 4)
    ]


class FakeMediaPlayer(FakeEntity):
    """A Music Assistant player with a queue of tracks.

    Like MA, it reports `media_position` only when playback starts, pauses,
    changes track or seeks; between those the firmware counts on its own.
    `clock` (seconds, monotonic) can be replaced to make positions predictable.
    """

    def __init__(self, entity_id: str = DEFAULT_PLAYER, tracks: list[Track] | None = None,
                 playing: bool = False, volume: float = 0.5, muted: bool = False,
                 position: float = 0.0, clock: Callable[[], float] = time.monotonic) -> None:
        super().__init__(entity_id)
        self.queue = tracks if tracks is not None else sample_tracks()
        self.index = 0
        self.playing = playing
        self.volume = volume
        self.muted = muted
        self.shuffle = False
        self.clock = clock
        self._position = position
        self._since = clock()  # when _position was last reported
        self.playlists_played: list[str] = []

    @property
    def track(self) -> Track | None:
        return self.queue[self.index] if self.queue else None

    @property
    def position(self) -> float:
        """Where playback is now, counting time spent playing since the last report."""
        if self.playing:
            return self._position + (self.clock() - self._since)
        return self._position

    def _report_position(self, position: float | None = None) -> None:
        self._position = self.position if position is None else position
        self._since = self.clock()

    @property
    def state(self) -> str:
        if self.track is None:
            return "idle"
        return "playing" if self.playing else "paused"

    @property
    def attributes(self) -> dict[str, object]:
        attrs: dict[str, object] = {
            "volume_level": self.volume,
            "is_volume_muted": self.muted,
            "shuffle": self.shuffle,
        }
        if (track := self.track) is not None:
            attrs.update(
                media_content_id=track.content_id,
                media_title=track.title,
                media_artist=track.artist,
                media_album_name=track.album,
                media_duration=track.duration,
                media_position=round(self._position),
                entity_picture=track.picture,
            )
        return attrs

    def _go_to(self, index: int) -> None:
        self.index = max(0, min(index, len(self.queue) - 1))
        self._report_position(0.0)

    def handle(self, action: str, data: Mapping[str, str]) -> bool:
        if action == "media_player.media_play":
            self._report_position()
            self.playing = True
        elif action == "media_player.media_pause":
            self._report_position()
            self.playing = False
        elif action == "media_player.media_play_pause":
            self._report_position()
            self.playing = not self.playing
        elif action == "media_player.media_next_track":
            self._go_to(self.index + 1)
        elif action == "media_player.media_previous_track":
            self._go_to(self.index - 1)
        elif action == "media_player.volume_set":
            self.volume = min(1.0, max(0.0, float(data["volume_level"])))
        elif action == "media_player.volume_mute":
            self.muted = _as_bool(data["is_volume_muted"])
        elif action == "media_player.shuffle_set":
            self.shuffle = _as_bool(data["shuffle"])
        elif action == "music_assistant.play_media":
            self.playlists_played.append(data["media_id"])
            self._go_to(0)
            self.playing = True
        else:
            return False
        return True


# ------------------------------------------------------------------ light and fan


class FakeLight(FakeEntity):
    """A dimmable light; `brightness` is 0-255 as in HA."""

    def __init__(self, entity_id: str = DEFAULT_LIGHT, on: bool = False, brightness: int = 255,
                 rgb_color: tuple[int, int, int] | None = None) -> None:
        super().__init__(entity_id)
        self.on = on
        self.brightness = brightness
        self.rgb_color = rgb_color

    @property
    def state(self) -> str:
        return "on" if self.on else "off"

    @property
    def attributes(self) -> dict[str, object]:
        # HA drops brightness and colour while the light is off.
        if not self.on:
            return {"brightness": None, "rgb_color": None}
        return {"brightness": self.brightness, "rgb_color": self.rgb_color}

    def handle(self, action: str, data: Mapping[str, str]) -> bool:
        if action == "light.toggle":
            self.on = not self.on
        elif action == "light.turn_off":
            self.on = False
        elif action == "light.turn_on":
            self.on = True
            if "brightness_pct" in data:
                self.brightness = round(float(data["brightness_pct"]) * 255 / 100)
            elif "brightness" in data:
                self.brightness = int(float(data["brightness"]))
        else:
            return False
        return True


class FakeFan(FakeEntity):
    """A fan with a fixed number of speeds, like most HA fans.

    `speed_count=3` is off/low/medium/high (reported as 0, 33, 66, 100%), and
    `speed_count=10` is 10% steps. As HA fan integrations do, `fan.turn_on`
    rounds the requested percentage up to the next speed and reports that
    speed's percentage, so a 3-speed fan asked for 40% runs at medium and
    reports 66. A percentage of 0 turns it off. `percentage_step` is reported
    as HA does (100 / speed_count).
    """

    def __init__(self, entity_id: str = DEFAULT_FAN, on: bool = False,
                 speed_count: int = 3, speed: int | None = None) -> None:
        super().__init__(entity_id)
        self.on = on
        self.speed_count = speed_count
        self.speed = speed if speed is not None else speed_count  # 1..speed_count

    @property
    def percentage(self) -> int:
        """The current speed as HA reports it (0 while off)."""
        return self.speed * 100 // self.speed_count if self.on else 0

    @property
    def state(self) -> str:
        return "on" if self.on else "off"

    @property
    def attributes(self) -> dict[str, object]:
        return {"percentage": self.percentage, "percentage_step": 100 / self.speed_count}

    def handle(self, action: str, data: Mapping[str, str]) -> bool:
        if action == "fan.toggle":
            self.on = not self.on
        elif action == "fan.turn_off":
            self.on = False
        elif action == "fan.turn_on":
            if "percentage" in data:
                requested = float(data["percentage"])
                if requested <= 0:
                    self.on = False
                    return True
                self.speed = min(self.speed_count,
                                 max(1, math.ceil(requested * self.speed_count / 100)))
            self.on = True
        else:
            return False
        return True
