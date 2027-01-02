"""The media browser's data layer (RedSmartKnob/media_browser.yaml).

Driven through the test_media_browser hooks (dev_tools.yaml), against the fake
Music Assistant library (fake_ha.FakeMusicLibrary).
"""

from __future__ import annotations

import asyncio
import time

import pytest

from conftest import Device
from conftest import wait_for
from fake_ha import FakeMediaPlayer
from fake_ha import FakeMusicLibrary
from fake_ha import LibraryItem
from fake_ha import sample_library
from test_navigation import enable_library_page
from test_navigation import go_to
from test_playlists import set_text

pytestmark = pytest.mark.asyncio

GET_LIBRARY = "music_assistant.get_library"
BROWSE_MEDIA = "media_player.browse_media"
ROOT_FOLDERS = [
    "artists",
    "albums",
    "tracks",
    "playlists",
    "radio",
]


def add_library(device: Device, items: list[LibraryItem]) -> FakeMusicLibrary:
    library = FakeMusicLibrary(items)
    device.add_ha_entity(FakeMediaPlayer(library=library))
    device.ha_responders[GET_LIBRARY] = library.get_library
    return library


async def command(
    device: Device, name: str, index: int = 0, enqueue: str = ""
) -> None:
    await device.call(
        "test_media_browser", command=name, index=index, enqueue=enqueue
    )


async def state(device: Device) -> dict:
    """The browser's state, with all of the current level's items.

    The hook gives 8 items at a time.
    """
    result = await device.call_for_response("test_media_browser_state", start=0)
    assert isinstance(result, dict), result
    while len(result.get("items", [])) < result.get("count", 0):
        more = await device.call_for_response(
            "test_media_browser_state", start=len(result["items"])
        )
        assert isinstance(more, dict) and more["items"], more
        result["items"] += more["items"]
    return result


async def settled(device: Device, timeout: float = 5) -> dict:
    """The browser's state once nothing is loading."""
    deadline = time.monotonic() + timeout
    while True:
        current = await state(device)
        if not current["loading"]:
            return current
        if time.monotonic() > deadline:
            raise AssertionError(f"still loading after {timeout}s: {current}")
        await asyncio.sleep(0.05)


async def open_item(device: Device, title: str) -> dict:
    """Open the current level's item called `title`; return the new state."""
    titles = [i["title"] for i in (await state(device))["items"]]
    await command(device, "open", titles.index(title))
    return await settled(device)


def ids(current: dict) -> list[str]:
    return [i["id"] for i in current["items"]]


def track_items(count: int) -> list[LibraryItem]:
    return [
        LibraryItem(f"Track {n}", "track", f"library://track/{n}")
        for n in range(1, count + 1)
    ]


def albums(count: int, parent: str | None = None) -> list[LibraryItem]:
    return [
        LibraryItem(
            f"Album {n:02}",
            "album",
            f"library://album/{n}",
            artists=[f"Artist {n}"],
            parent=parent,
        )
        for n in range(count)
    ]


async def test_root_lists_library_folders(device: Device) -> None:
    add_library(device, sample_library())
    await command(device, "open_root")
    root = await settled(device)
    # No podcasts (MA lists none), and none of HA's own media sources.
    assert ids(root) == ROOT_FOLDERS
    assert root["path"] == ["Library"]
    assert root["complete"] and root["error"] == ""
    assert all(i["can_expand"] for i in root["items"])
    call = device.actions_named(BROWSE_MEDIA)[-1]
    assert "media_content_id" not in call.data
    # The level comes cut to a page by a template HA renders.
    assert "kids[0:30]" in call.response_template


async def test_folder_pages_through_get_library(device: Device) -> None:
    add_library(device, albums(70))
    await command(device, "open_root")
    await settled(device)
    level = await open_item(device, "Albums")
    assert level["path"] == ["Library", "Albums"]
    assert level["source"] == "library"
    assert len(level["items"]) == 30 and not level["complete"]
    first = level["items"][0]
    assert first["title"] == "Album 00" and first["subtitle"] == "Artist 0"
    assert first["can_play"] and first["can_expand"]
    assert first["type"] == "album"
    for loaded in (60, 70):
        await command(device, "more")
        level = await settled(device)
        assert len(level["items"]) == loaded
    assert level["complete"]
    assert ids(level) == [f"library://album/{n}" for n in range(70)]
    # All loaded: no more calls.
    await command(device, "more")
    await asyncio.sleep(0.3)
    # Pages, and once the first is in, the letter index.
    calls = device.actions_named(GET_LIBRARY)
    index = [c for c in calls if c.data_template["limit"] == "{{ 1000 }}"]
    assert [c.data_template["offset"] for c in index] == ["{{ 0 }}"]
    pages = [c for c in calls if c not in index]
    assert [c.data_template["offset"] for c in pages] == [
        "{{ 0 }}",
        "{{ 30 }}",
        "{{ 60 }}",
    ]
    assert {c.data_template["limit"] for c in pages} == {"{{ 30 }}"}
    assert {c.data["media_type"] for c in calls} == {"album"}
    # No Music Assistant user set: no username.
    assert not any("username" in c.data for c in calls)


async def test_browse_into_artist_and_back(device: Device) -> None:
    artist = LibraryItem("Artist", "artist", "library://artist/1")
    add_library(device, [artist] + albums(40, parent=artist.uri))
    await command(device, "open_root")
    await settled(device)
    await open_item(device, "Artists")
    level = await open_item(device, "Artist")
    assert level["path"] == ["Library", "Artists", "Artist"]
    # An artist's albums come from browse_media, a page at a time.
    assert level["source"] == "browse"
    assert len(level["items"]) == 30 and not level["complete"]
    await command(device, "more")
    level = await settled(device)
    assert len(level["items"]) == 40 and level["complete"]
    call = device.actions_named(BROWSE_MEDIA)[-1]
    assert call.data["media_content_id"] == artist.uri
    assert call.data["media_content_type"] == "artist"
    assert "kids[30:60]" in call.response_template
    # Back keeps what the level above had loaded.
    await command(device, "back")
    level = await state(device)
    assert level["path"] == ["Library", "Artists"]
    assert ids(level) == [artist.uri]
    await command(device, "back")
    await command(device, "back")  # stays at the root
    assert ids(await state(device)) == ROOT_FOLDERS


async def test_play_item(device: Device) -> None:
    add_library(device, albums(3))
    await command(device, "open_root")
    await settled(device)
    # A root folder doesn't play.
    await command(device, "play", 0, "play")
    await open_item(device, "Albums")
    await command(device, "play", 2, "next")
    call = await device.wait_for_action("music_assistant.play_media")
    assert call.data["media_id"] == "library://album/2"
    assert call.data["media_type"] == "album"
    assert call.data["enqueue"] == "next"
    assert "username" not in call.data
    assert len(device.actions_named("music_assistant.play_media")) == 1


async def test_music_assistant_username(device: Device) -> None:
    """The username setting goes with every get_library and play_media."""
    add_library(device, albums(40))
    await set_text(device, "music_assistant_username", "aidan")
    await command(device, "open_root")
    await settled(device)
    await open_item(device, "Albums")
    await command(device, "more")
    await settled(device)
    await command(device, "play", 2, "play")
    play = await device.wait_for_action("music_assistant.play_media")
    assert play.data["username"] == "aidan"
    assert play.data["media_id"] == "library://album/2"
    assert play.data["enqueue"] == "play"
    calls = device.actions_named(GET_LIBRARY)
    # Pages and the letter index alike.
    assert len(calls) >= 3
    assert {c.data.get("username") for c in calls} == {"aidan"}
    assert {c.data["media_type"] for c in calls} == {"album"}

    # Cleared, it's left out again.
    await set_text(device, "music_assistant_username", "")
    device.actions.clear()
    await command(device, "back")
    await open_item(device, "Albums")
    await command(device, "play", 1, "add")
    play = await device.wait_for_action("music_assistant.play_media")
    assert "username" not in play.data
    calls = device.actions_named(GET_LIBRARY)
    assert calls and not any("username" in c.data for c in calls)


async def test_failed_call(device: Device) -> None:
    add_library(device, albums(3))
    del device.ha_responders[GET_LIBRARY]
    await command(device, "open_root")
    await settled(device)
    level = await open_item(device, "Albums")
    assert level["error"] == f"nothing answers {GET_LIBRARY}"
    assert level["items"] == []
    # Trying again works once HA answers.
    device.ha_responders[GET_LIBRARY] = FakeMusicLibrary(albums(3)).get_library
    await command(device, "more")
    level = await settled(device)
    assert len(level["items"]) == 3 and level["error"] == ""


@pytest.mark.host_only("times out after the host build's 2s")
async def test_late_reply_is_dropped(device: Device) -> None:
    add_library(device, albums(3) + track_items(2))
    await command(device, "open_root")
    await settled(device)
    device.held_actions.add(GET_LIBRARY)
    level = await open_item(device, "Albums")
    assert level["error"] == "No reply from Home Assistant"
    await command(device, "back")
    device.held_actions.clear()  # answer new calls, still holding the old one
    level = await open_item(device, "Tracks")
    assert len(level["items"]) == 2
    # The albums' reply comes now, long after its timeout.
    before = len(device.log())
    assert device.release_held_actions() == 1
    await asyncio.sleep(0.5)
    assert "late reply, dropped" in device.log()[before:]
    level = await state(device)
    assert level["path"] == ["Library", "Tracks"]
    assert [i["title"] for i in level["items"]] == [
        "Track 1",
        "Track 2",
    ]


async def test_reply_for_a_level_left_is_dropped(device: Device) -> None:
    add_library(device, albums(3) + track_items(2))
    await command(device, "open_root")
    await settled(device)
    device.held_actions.add(GET_LIBRARY)
    titles = [i["title"] for i in (await state(device))["items"]]
    await command(device, "open", titles.index("Albums"))
    await command(device, "back")
    # Waits its turn: the albums' call is still in flight.
    await command(device, "open", titles.index("Tracks"))
    await asyncio.sleep(0.3)
    assert len(device.actions_named(GET_LIBRARY)) == 1
    assert (await state(device))["loading"]
    device.release_held_actions()
    level = await settled(device)
    assert level["path"] == ["Library", "Tracks"]
    assert [i["type"] for i in level["items"]] == ["track", "track"]
    assert [
        c.data["media_type"] for c in device.actions_named(GET_LIBRARY)
    ] == [
        "album",
        "track",
    ]
    assert "level left, reply dropped" in device.log()


# -- the browse page (lvgl_page_media_browser.yaml)

MIDDLE_ROW = (180, 195)
BACK = (94, 52)
EXIT = (266, 52)
SWIPE_UP = ((180, 270), (180, 90))
ROW_HEIGHT = 46  # px dragged per row
SWIPE_RIGHT = ((90, 180), (270, 180))
SWIPE_DOWN = ((180, 90), (180, 270))


def drag_rows(rows: int, x: int = 180) -> tuple[tuple[int, int], ...]:
    """A drag that moves the selection `rows` down the list (up if < 0)."""
    middle = 195
    half = rows * ROW_HEIGHT // 2
    return ((x, middle + half), (x, middle - half))


async def open_browse_page(device: Device) -> None:
    """Open the browse page from the arc menu (the only way there)."""
    await device.settle(1)
    await go_to(device, "browse")


async def selected(device: Device, index: int) -> None:
    deadline = time.monotonic() + 5
    while (await state(device)).get("selected") != index:
        if time.monotonic() > deadline:
            raise AssertionError(f"selection never reached {index}")
        await asyncio.sleep(0.05)


async def test_browse_page(device: Device, check_screen) -> None:
    items = albums(12)
    # A long title stays on one line, cut at the row's edge.
    items[8].name = "Album 08: The Very Long Deluxe Anniversary Edition"
    add_library(device, items)
    await open_browse_page(device)
    root = await settled(device)
    assert root["path"] == ["Library"]
    assert ids(root) == ROOT_FOLDERS
    # On this page the knob moves through the list (right goes down), and the
    # page stays.
    await device.call("test_knob_right")
    await selected(device, 1)
    assert device.state_of("current_page") == "browse"
    assert device.state_of("currently_active_popup") == "none"
    # Tap the selected row (in the middle) to open it.
    await device.tap(*MIDDLE_ROW)
    level = await settled(device)
    assert level["path"] == ["Library", "Albums"]
    for _ in range(3):
        await device.call("test_knob_right")
    await selected(device, 3)
    await device.call("test_knob_left")
    await selected(device, 2)
    # A drag moves the selection a row per row dragged; held still before
    # lifting, it stops there.
    await device.swipe(*drag_rows(5), duration=1.5, hold=0.3)
    await selected(device, 7)
    await device.settle(0.3)
    assert (await state(device))["selected"] == 7
    await device.settle(0.6)
    check_screen("media_browser_albums")
    # (A long press plays an album; the host build has no long press.)
    await device.tap(*MIDDLE_ROW)
    level = await settled(device)
    assert level["path"] == ["Library", "Albums", "Album 07"]
    assert level["items"] == []
    # Back, with the button or a swipe to the right, to where you were.
    await device.tap(*BACK)
    level = await state(device)
    assert level["path"] == ["Library", "Albums"]
    assert level["selected"] == 7
    await device.swipe(*SWIPE_RIGHT)
    await device.wait_for_state("currently_active_popup", "none")
    root = await state(device)
    assert root["path"] == ["Library"]
    assert root["selected"] == 1
    assert device.state_of("current_page") == "browse"
    # At the top, a swipe right stays put; X leaves.
    await device.swipe(*SWIPE_RIGHT)
    await device.settle(0.5)
    assert device.state_of("current_page") == "browse"
    await device.tap(*EXIT)
    await device.wait_for_state("current_page", "time")


def artists(names: list[str]) -> list[LibraryItem]:
    return [
        LibraryItem(name, "artist", f"library://artist/{n}")
        for n, name in enumerate(names)
    ]


async def open_folder_on_page(device: Device, folder: int) -> dict:
    """Open the root's `folder`th folder on the page, by knob and tap."""
    await open_browse_page(device)
    await settled(device)
    for _ in range(folder):
        await device.call("test_knob_right")
    await selected(device, folder)
    await device.tap(*MIDDLE_ROW)
    return await settled(device)


async def test_drag_is_not_a_tap(device: Device) -> None:
    add_library(device, albums(12))
    level = await open_folder_on_page(device, 1)
    assert level["path"] == ["Library", "Albums"]
    # A drag that ends back where it started opens nothing.
    await device.swipe((180, 195), (180, 120), duration=0.6)
    await device.swipe((180, 120), (180, 195), duration=0.6, hold=0.3)
    await device.settle(0.8)
    level = await state(device)
    assert level["path"] == ["Library", "Albums"]


async def test_flick_lifted_moving_coasts(device: Device) -> None:
    add_library(device, albums(40))
    await open_folder_on_page(device, 1)
    await device.swipe(*drag_rows(3), duration=0.15, flick=True)
    await wait_for(
        lambda: device.log().count("Drag ends at") > 0, 5, "the drag to end"
    )
    # How fast the host reads it varies with its load: check the coasting
    # itself with "flick" below.
    line = device.log()[device.log().rindex("Drag ends at") :].split("\n")[0]
    speed = float(line.split("Drag ends at ")[1].split()[0])  # rows/s
    assert "coasting" in line or abs(speed) < 5.5, line


async def flick(device: Device, speed: int) -> int:
    """A flick at `speed` rows/s (+ down the list); where it stops."""
    await command(device, "flick", index=speed)
    deadline = time.monotonic() + 5
    last = -1
    while True:
        await asyncio.sleep(0.5)
        current = await settled(device)
        if current["selected"] == last:
            return last
        if time.monotonic() > deadline:
            raise AssertionError(f"still coasting: {current}")
        last = current["selected"]


async def test_flick_coasts_on(device: Device) -> None:
    add_library(device, albums(40))
    await open_folder_on_page(device, 1)
    # About speed x 350 ms: 13 rows/s is 4-5 rows; it slows to a stop.
    assert 3 <= await flick(device, 13) <= 6
    # Faster goes further.
    start = (await state(device))["selected"]
    assert await flick(device, 26) - start >= 7
    # Up the list.
    start = (await state(device))["selected"]
    assert start - await flick(device, -13) >= 3


async def test_fast_flick_jumps_by_letter(device: Device) -> None:
    names = [
        f"{letter} Artist {n}" for letter in "ABCDEFGHIJ" for n in range(3)
    ]
    add_library(device, artists(names))
    level = await open_folder_on_page(device, 0)
    assert level["path"] == ["Library", "Artists"]
    assert level["count"] == 30
    # Fast: it lands on the first artist of a letter, further on than rows
    # would go.
    stop = await flick(device, 54)
    assert stop % 3 == 0 and stop >= 9, stop
    # Back up, a letter at a time too.
    assert (await flick(device, -33)) % 3 == 0


async def letters_loaded(device: Device) -> dict:
    deadline = time.monotonic() + 5
    while (current := await state(device))["total"] < 0:
        if time.monotonic() > deadline:
            raise AssertionError(f"no letter index: {current}")
        await asyncio.sleep(0.1)
    return current


async def test_letter_index(device: Device) -> None:
    names = (
        ["(What's the Story)", "2Pac", "Abba", "The Beatles", "Bjork"]
        + ["Émilie Simon", "Elbow"]
        + [f"Kino {n:03}" for n in range(40)]
        + ["Queen"]
    )
    add_library(device, artists(names))
    await command(device, "open_root")
    await settled(device)
    await open_item(device, "Artists")
    current = await letters_loaded(device)
    # In the fake's order (by lower-case name: "(what's...", "2pac",
    # "abba", "bjork", "elbow", "kino ...", "queen", "the beatles", "émilie
    # simon"), each takes the first letter it could sort under that doesn't
    # go back ("(What's" as is under #, "The Beatles" under T after Q). The
    # last, "Émilie", is out of place, and left out.
    assert current["letters"] == [
        ["#", 0],
        ["A", 2],
        ["B", 3],
        ["E", 4],
        ["K", 5],
        ["Q", 45],
        ["T", 46],
    ]
    assert current["total"] == 48
    call = device.actions_named(GET_LIBRARY)[-1]
    assert call.data_template["offset"] == "{{ 0 }}"
    assert call.data_template["limit"] == "{{ 1000 }}"


SEND_COMMAND = "mass_queue.send_command"
MASS_QUEUE_ENTRY = "01KJR2K4AZEW44AZG3GHXE7SA4"


def lettered(media_type: str, per_letter: int = 30) -> list[LibraryItem]:
    return [
        LibraryItem(
            f"{letter} {media_type} {n:02}",
            media_type,
            f"library://{media_type}/{letter}{n}",
        )
        for letter in "ABCD"
        for n in range(per_letter)
    ]


def index_calls(device: Device) -> list:
    """get_library calls for the letter index from names (1000 a time)."""
    return [
        c
        for c in device.actions_named(GET_LIBRARY)
        if c.data_template["limit"] == "{{ 1000 }}"
    ]


async def wait_for_letters(device: Device) -> dict:
    deadline = time.monotonic() + 5
    while not (current := await state(device))["letters"]:
        if time.monotonic() > deadline:
            raise AssertionError(f"no letter index: {current}")
        await asyncio.sleep(0.1)
    return current


async def open_with_ma_index(
    device: Device, items: list[LibraryItem], folder: str, username: str = ""
) -> dict:
    library = add_library(device, items)
    device.ha_responders[SEND_COMMAND] = library.send_command
    await set_text(
        device, "music_assistant_queue_actions_entry_id", MASS_QUEUE_ENTRY
    )
    if username:
        await set_text(device, "music_assistant_username", username)
    await command(device, "open_root")
    await settled(device)
    await open_item(device, folder)
    return await wait_for_letters(device)


async def test_letter_index_from_music_assistant(device: Device) -> None:
    current = await open_with_ma_index(device, lettered("album"), "Albums")
    assert current["letters"] == [["A", 0], ["B", 30], ["C", 60], ["D", 90]]
    # MA's index has no item count.
    assert current["total"] == -1
    call = await device.wait_for_action(SEND_COMMAND)
    assert call.data["config_entry_id"] == MASS_QUEUE_ENTRY
    assert call.data["command"] == "music/albums/letter_index"
    # No username set: no user.
    assert call.data_template["data"] == "{{ {'sort_field': 'sort_name'} }}"
    assert len(device.actions_named(SEND_COMMAND)) == 1
    assert not index_calls(device)


async def test_letter_index_from_music_assistant_for_the_user(
    device: Device,
) -> None:
    await open_with_ma_index(device, lettered("track"), "Tracks", "aidan")
    call = await device.wait_for_action(SEND_COMMAND)
    assert call.data["command"] == "music/tracks/letter_index"
    assert call.data_template["data"] == (
        "{{ {'sort_field': 'sort_name', 'user': 'aidan'} }}"
    )


async def test_letter_index_falls_back_to_names(device: Device) -> None:
    library = add_library(device, lettered("artist"))
    # mass_queue isn't installed: nothing answers send_command.
    await set_text(
        device, "music_assistant_queue_actions_entry_id", MASS_QUEUE_ENTRY
    )
    await command(device, "open_root")
    await settled(device)
    await open_item(device, "Artists")
    current = await letters_loaded(device)
    assert current["letters"] == [["A", 0], ["B", 30], ["C", 60], ["D", 90]]
    assert current["total"] == 120
    assert len(device.actions_named(SEND_COMMAND)) == 1
    assert len(index_calls(device)) == 1
    assert "failed" in device.log() and "using names" in device.log()
    del library


async def test_letter_index_from_names_without_the_setting(
    device: Device,
) -> None:
    library = add_library(device, lettered("album"))
    device.ha_responders[SEND_COMMAND] = library.send_command
    await command(device, "open_root")
    await settled(device)
    await open_item(device, "Albums")
    current = await letters_loaded(device)
    assert current["letters"][1] == ["B", 30]
    assert not device.actions_named(SEND_COMMAND)


async def test_playlists_letter_index_from_names(device: Device) -> None:
    # MA has no letter_index for playlists.
    library = add_library(device, lettered("playlist"))
    device.ha_responders[SEND_COMMAND] = library.send_command
    await set_text(
        device, "music_assistant_queue_actions_entry_id", MASS_QUEUE_ENTRY
    )
    await command(device, "open_root")
    await settled(device)
    await open_item(device, "Playlists")
    current = await letters_loaded(device)
    assert current["letters"][1] == ["B", 30]
    assert not device.actions_named(SEND_COMMAND)


async def test_fast_flick_jumps_past_what_is_loaded(device: Device) -> None:
    names = [
        f"{letter} Artist {n:02}" for letter in "ABCDEFGHIJ" for n in range(30)
    ]
    add_library(device, artists(names))
    await open_folder_on_page(device, 0)
    await letters_loaded(device)
    await flick(device, 54)
    current = await settled(device)
    # On a letter's first artist, past the first page, and loaded there.
    assert current["selected"] % 30 == 0, current["selected"]
    assert current["selected"] >= 60, current["selected"]
    assert current["base"] <= current["selected"] - 2
    first = current["selected"] - current["base"]
    assert current["items"][first]["title"] == names[current["selected"]]


async def test_album_tracks_show_their_artist(device: Device) -> None:
    album = LibraryItem(
        "Album", "album", "library://album/1", artists=["The Band"]
    )
    tracks = [
        LibraryItem(
            f"The Band - Song {n}",
            "track",
            f"library://track/{n}",
            parent=album.uri,
        )
        for n in range(3)
    ]
    add_library(device, [album] + tracks)
    await command(device, "open_root")
    await settled(device)
    await open_item(device, "Albums")
    level = await open_item(device, "Album")
    assert [(i["title"], i["subtitle"]) for i in level["items"]] == [
        (f"Song {n}", "The Band") for n in range(3)
    ]


async def test_tap_a_track_plays_it_and_shows_now_playing(
    device: Device,
) -> None:
    tracks = [
        LibraryItem(f"Track {n}", "track", f"library://track/{n}")
        for n in range(3)
    ]
    add_library(device, tracks)
    await open_browse_page(device)
    await settled(device)
    await device.call("test_knob_right")
    await device.call("test_knob_right")
    await selected(device, 2)
    await device.tap(*MIDDLE_ROW)
    level = await settled(device)
    assert level["path"] == ["Library", "Tracks"]
    # The row below the middle one: the second track.
    await device.tap(180, 241)
    call = await device.wait_for_action("music_assistant.play_media")
    assert call.data["media_id"] == "library://track/1"
    assert call.data["media_type"] == "track"
    await device.wait_for_state("current_page", "media")


async def test_two_line_title(device: Device, check_screen) -> None:
    # A long title takes two lines, centred on the buttons, clear of the list.
    stations = [
        LibraryItem(f"Station {n}", "radio", f"library://radio/{n}")
        for n in range(6)
    ]
    add_library(device, stations)
    await open_browse_page(device)
    await settled(device)
    check_screen("media_browser_root")
    await device.tap(*MIDDLE_ROW)  # Artists, selected; back to the root
    await settled(device)
    await device.tap(*BACK)
    for _ in range(4):
        await device.call("test_knob_right")
    await selected(device, 4)
    await device.tap(*MIDDLE_ROW)
    level = await settled(device)
    assert level["path"] == ["Library", "Radio stations"]
    await device.settle(0.6)
    check_screen("media_browser_two_line_title")


async def menu_pages(device: Device) -> list[str]:
    """The pages the arc menu offers, turning the knob once round it."""
    await device.swipe(*SWIPE_DOWN)
    await device.wait_for_state("currently_active_popup", "menu")
    pages = [device.state_of("menu_selection")]
    while True:
        await device.call("test_knob_left")
        await device.settle(0.3)
        page = device.state_of("menu_selection")
        if page == pages[0]:
            return pages
        pages.append(page)


async def test_library_is_off_by_default(device: Device) -> None:
    await device.settle(1)
    assert device.state_of("library_page__enabled") is False
    assert "browse" not in await menu_pages(device)


async def test_menu_offers_library_when_enabled(device: Device) -> None:
    await device.settle(1)
    await enable_library_page(device)
    assert await menu_pages(device) == ["time", "media", "playlists", "browse"]


async def test_turning_library_off_leaves_it(device: Device) -> None:
    add_library(device, albums(3))
    await open_browse_page(device)
    await enable_library_page(device, False)
    await wait_for(
        lambda: device.state_of("current_page") != "browse",
        5,
        "the knob to leave the Library page",
    )
