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

import ast
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from dataclasses import field
import datetime
import json
import math
import re
import time

from jinja2 import StrictUndefined
from jinja2 import Undefined
from jinja2.sandbox import ImmutableSandboxedEnvironment

# the default `mediaplayer` substitution
DEFAULT_PLAYER = "media_player.not_set_yet"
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


def _utc_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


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
        """Apply `action` ("domain.service").

        Returns:
            Whether the state may have changed.
        """
        del action, data  # Unused.
        return False

    def respond(self, action: str, data: Mapping[str, object]) -> object:
        """The response of an action that returns one.

        Like media_player.browse_media. Raise to make the action fail, as HA
        does: the device gets the message.
        """
        raise LookupError(f"{self.entity_id} has no response for {action}")


# ---------------------------------------------------------------- media player


@dataclass
class Track:
    title: str
    artist: str
    album: str
    duration: int  # seconds
    content_id: str
    # entity_picture: a path on HA, like "/api/media_player_proxy/..."
    picture: str | None = None


def sample_tracks(prefix: str = "library://track") -> list[Track]:
    return [
        Track(
            f"Track {n}",
            f"Artist {n}",
            f"Album {n}",
            180 + 15 * n,
            f"{prefix}/{n}",
        )
        for n in range(1, 4)
    ]


class FakeMediaPlayer(FakeEntity):
    """A Music Assistant player with a queue of tracks.

    Like MA, it reports `media_position` only when playback starts, pauses,
    changes track or seeks, each time with a new `media_position_updated_at`
    (wall-clock UTC, a datetime as in HA); between those the firmware counts on
    its own.
    `clock` (seconds, monotonic) can be replaced to make positions predictable.
    """

    def __init__(
        self,
        entity_id: str = DEFAULT_PLAYER,
        tracks: list[Track] | None = None,
        playing: bool = False,
        volume: float = 0.5,
        muted: bool = False,
        position: float = 0.0,
        clock: Callable[[], float] = time.monotonic,
        library: FakeMusicLibrary | None = None,
    ) -> None:
        super().__init__(entity_id)
        self.library = library  # what media_player.browse_media shows
        self.queue = tracks if tracks is not None else sample_tracks()
        self.index = 0
        self.playing = playing
        self.volume = volume
        self.muted = muted
        self.shuffle = False
        self.clock = clock
        self._position = position
        self._since = clock()  # when _position was last reported
        self.updated_at = _utc_now()  # the same, as HA shows it
        self.playlists_played: list[str] = []

    @property
    def track(self) -> Track | None:
        return self.queue[self.index] if self.queue else None

    @property
    def position(self) -> float:
        """Where playback is now, counting time played since the last report."""
        if self.playing:
            return self._position + (self.clock() - self._since)
        return self._position

    def _report_position(self, position: float | None = None) -> None:
        self._position = self.position if position is None else position
        self._since = self.clock()
        self.updated_at = _utc_now()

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
                media_position_updated_at=self.updated_at,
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

    def respond(self, action: str, data: Mapping[str, object]) -> object:
        if action == "media_player.browse_media" and self.library is not None:
            # An entity action's response is keyed by entity.
            return {
                self.entity_id: self.library.browse(
                    data.get("media_content_id"), data.get("media_content_type")
                )
            }
        return super().respond(action, data)


# --------------------------------------------------------------- light and fan


class FakeLight(FakeEntity):
    """A dimmable light; `brightness` is 0-255 as in HA."""

    def __init__(
        self,
        entity_id: str = DEFAULT_LIGHT,
        on: bool = False,
        brightness: int = 255,
        rgb_color: tuple[int, int, int] | None = None,
    ) -> None:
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
                self.brightness = round(
                    float(data["brightness_pct"]) * 255 / 100
                )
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

    def __init__(
        self,
        entity_id: str = DEFAULT_FAN,
        on: bool = False,
        speed_count: int = 3,
        speed: int | None = None,
    ) -> None:
        super().__init__(entity_id)
        self.on = on
        self.speed_count = speed_count
        # 1..speed_count
        self.speed = speed if speed is not None else speed_count

    @property
    def percentage(self) -> int:
        """The current speed as HA reports it (0 while off)."""
        return self.speed * 100 // self.speed_count if self.on else 0

    @property
    def state(self) -> str:
        return "on" if self.on else "off"

    @property
    def attributes(self) -> dict[str, object]:
        return {
            "percentage": self.percentage,
            "percentage_step": 100 / self.speed_count,
        }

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
                self.speed = min(
                    self.speed_count,
                    max(1, math.ceil(requested * self.speed_count / 100)),
                )
            self.on = True
        else:
            return False
        return True


# ------------------------------------------------------------ action responses

FAKE_MA_CONFIG_ENTRY = "fake_music_assistant_entry"


def _to_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def render_template(
    template: str, variables: Mapping[str, object], *, strict: bool = False
) -> object:
    """Render a template roughly as HA does.

    For data templates and response templates: HA's sandbox (no mutating lists
    or dicts), its `to_json` filter and `config_entry_id()` (every entity
    belongs to FAKE_MA_CONFIG_ENTRY), strict undefined variables when HA
    renders strictly (response templates), and the result parsed as a Python
    literal where it is one: "25" becomes 25, a rendered dict becomes a dict,
    while JSON with true/false/null stays text.
    """
    env = ImmutableSandboxedEnvironment(
        undefined=StrictUndefined if strict else Undefined
    )
    env.filters["to_json"] = _to_json
    env.globals["config_entry_id"] = lambda entity_id: FAKE_MA_CONFIG_ENTRY
    text = env.from_string(template).render(**variables)
    try:
        result = ast.literal_eval(text)
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return text
    return (
        result
        if isinstance(result, (dict, list, tuple, int, float, bool))
        else text
    )


@dataclass
class LibraryItem:
    """A Music Assistant library item: an audiobook, album, artist, ..."""

    name: str
    # MA's: audiobook, podcast, album, artist, playlist, track, radio
    media_type: str
    uri: str
    image: str | None = None
    artists: list[str] = field(default_factory=list)
    # The artist, album or playlist (its URI) that browse_media lists it under.
    parent: str | None = None


# MA's browse root: (content id, title, media type of the items listed there).
LIBRARY_DIRECTORIES = [
    ("artists", "Artists", "artist"),
    ("albums", "Albums", "album"),
    ("tracks", "Tracks", "track"),
    ("playlists", "Playlists", "playlist"),
    ("radio", "Radio stations", "radio"),
    ("podcasts", "Podcasts", "podcast"),
    ("audiobooks", "Audiobooks", "audiobook"),
]
# MA's browse listings show the first 500 items, no paging
MA_BROWSE_LIMIT = 500
# What can be opened in MA's browse tree.
EXPANDABLE_TYPES = ("artist", "album", "playlist")
# HA lists its own media sources after MA's folders.
HA_MEDIA_SOURCES = [("media-source://radio_browser", "Radio Browser")]


def sample_library(
    audiobooks: int = 3,
    albums: int = 2,
    image: Callable[[str], str] | None = None,
) -> list[LibraryItem]:
    items = [
        LibraryItem(
            f"Audiobook {n}",
            "audiobook",
            f"library://audiobook/{n}",
            image(f"audiobook{n}") if image else None,
            [f"Author {n}"],
        )
        for n in range(1, audiobooks + 1)
    ]
    items += [
        LibraryItem(
            f"Album {n}",
            "album",
            f"library://album/{n}",
            image(f"album{n}") if image else None,
            [f"Artist {n}"],
        )
        for n in range(1, albums + 1)
    ]
    return items


class FakeMusicLibrary:
    """Music Assistant's library, as its HA actions show it.

    `browse` answers media_player.browse_media on a FakeMediaPlayer that has the
    library (BrowseMedia as a dict); `get_library` answers
    music_assistant.get_library (Device.ha_responders). Just the shapes and
    limits the firmware depends on.
    """

    def __init__(self, items: list[LibraryItem] | None = None) -> None:
        self.items = items if items is not None else sample_library()

    @staticmethod
    def _node(
        title: str,
        media_class: str,
        content_id: str,
        content_type: str,
        can_play: bool,
        can_expand: bool,
        thumbnail: str | None = None,
    ) -> dict[str, object]:
        return {
            "title": title,
            "media_class": media_class,
            "media_content_type": content_type,
            "media_content_id": content_id,
            "children_media_class": None,
            "can_play": can_play,
            "can_expand": can_expand,
            "can_search": False,
            "search_media_classes": None,
            "thumbnail": thumbnail,
        }

    def _children(
        self, items: Iterable[LibraryItem]
    ) -> list[dict[str, object]]:
        return [
            self._node(
                i.name,
                i.media_type,
                i.uri,
                i.media_type,
                True,
                i.media_type in EXPANDABLE_TYPES,
                i.image,
            )
            for i in items
        ][:MA_BROWSE_LIMIT]

    def browse(
        self, content_id: object = None, content_type: object = None
    ) -> dict[str, object]:
        if content_id is None:
            root = self._node(
                "Music Assistant",
                "directory",
                "",
                "music_assistant",
                False,
                True,
            )
            root["children"] = [
                self._node(
                    title, "directory", cid, "music_assistant", False, True
                )
                for cid, title, _ in LIBRARY_DIRECTORIES
            ] + [
                self._node(
                    title,
                    "directory",
                    cid,
                    "app",
                    False,
                    True,
                    "/api/brands/integration/radio_browser/logo.png",
                )
                for cid, title in HA_MEDIA_SOURCES
            ]
            return root
        for cid, title, media_type in LIBRARY_DIRECTORIES:
            if content_id == cid:
                level = self._node(
                    title, "directory", cid, "music_assistant", False, True
                )
                level["children"] = self._children(
                    i for i in self.items if i.media_type == media_type
                )
                return level
        for item in self.items:
            if item.uri == content_id and item.media_type in EXPANDABLE_TYPES:
                level = self._node(
                    item.name,
                    item.media_type,
                    item.uri,
                    item.media_type,
                    True,
                    True,
                    item.image,
                )
                level["children"] = self._children(
                    i for i in self.items if i.parent == item.uri
                )
                return level
        raise LookupError(f"Media not found: {content_type} / {content_id}")

    def send_command(self, data: Mapping[str, object]) -> dict[str, object]:
        """mass_queue.send_command, for MA's music/<type>s/letter_index.

        Where each first letter starts in get_library's order, as
        {"result": [{"letter", "offset"}, ...]}. Other commands fail.
        """
        if not data.get("config_entry_id"):
            raise ValueError("No config entry ID received in service call!")
        m = re.fullmatch(r"music/(\w+)s/letter_index", str(data["command"]))
        if not m:
            raise ValueError(f"unknown command: {data["command"]!r}")
        args = data.get("data") or {}
        if not isinstance(args, dict):
            raise ValueError(f"Expected dict for data, received {args!r}")
        names = sorted(
            (i.name for i in self.items if i.media_type == m.group(1)),
            key=str.lower,
        )
        result, last = [], None
        for offset, name in enumerate(names):
            letter = name[:1].upper() if name[:1].isalpha() else "#"
            if letter != last:
                result.append({"letter": letter, "offset": offset})
                last = letter
        return {"result": result}

    def get_library(self, data: Mapping[str, object]) -> dict[str, object]:
        if data.get("config_entry_id") != FAKE_MA_CONFIG_ENTRY:
            raise ValueError(
                f"unknown config entry: {data.get("config_entry_id")!r}"
            )
        limit, offset = data.get("limit", 25), data.get("offset", 0)
        # HA's schema takes numbers, not text: the device has to send a
        # template.
        if not isinstance(limit, int) or not isinstance(offset, int):
            raise ValueError(
                f"limit and offset must be numbers: {limit!r}, {offset!r}"
            )
        items = [i for i in self.items if i.media_type == data["media_type"]]
        if data.get("order_by") in ("sort_name", "name"):
            items.sort(key=lambda i: i.name.lower())
        return {
            "items": [
                {
                    "media_type": i.media_type,
                    "uri": i.uri,
                    "name": i.name,
                    "version": "",
                    "image": i.image,
                    "favorite": False,
                    "explicit": None,
                    "artists": [
                        {
                            "media_type": "artist",
                            "uri": f"library://artist/{a}",
                            "name": a,
                            "version": "",
                            "image": None,
                        }
                        for a in i.artists
                    ],
                }
                for i in items[offset : offset + limit]
            ],
            "limit": limit,
            "offset": offset,
            "order_by": data.get("order_by"),
            "media_type": data["media_type"],
        }
