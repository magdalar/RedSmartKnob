"""Robustness: odd HA states and attributes, awkward metadata, and load.

Every test also relies on the device fixture's checks: the firmware must still
be running at the end and must not have logged an error.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
import time

import pytest

from conftest import Device
from fake_ha import DEFAULT_PLAYER
from fake_ha import FakeMediaPlayer
from fake_ha import Track
from image_server import ImageServer

pytestmark = pytest.mark.asyncio

# The time page's date and clock change on their own.
TIME_MASKS = ((30, 20, 330, 135),)


async def wait_for_log(device: Device, text: str, timeout: float = 5) -> None:
    deadline = time.monotonic() + timeout
    while text not in device.log():
        assert (
            time.monotonic() < deadline
        ), f"timed out waiting for log line {text!r}"
        await asyncio.sleep(0.05)


async def still_responsive(device: Device) -> None:
    """The UI still reacts: a swipe up on the time page opens the popup."""
    await device.knob_to_page("time")
    await device.settle(0.6)
    await device.swipe((180, 270), (180, 90))  # swipe up: the controls
    await device.wait_for_state("currently_active_popup", "media_controls")


# ---------------------------------------------------------------- odd HA states


@pytest.mark.parametrize("state", ["unavailable", "unknown", "off", "idle"])
async def test_player_in_odd_state_then_back(
    device: Device, state: str
) -> None:
    player = device.add_ha_entity(FakeMediaPlayer(playing=True))
    await wait_for_log(device, "Music track: Track 1")
    # HA drops a player's media attributes when it goes unavailable.
    device.set_ha_state(
        DEFAULT_PLAYER,
        state,
        media_title=None,
        media_artist=None,
        media_album_name=None,
        media_duration=None,
        media_position=None,
        media_content_id=None,
        entity_picture=None,
    )
    await device.settle(2)
    await still_responsive(device)

    # Back to playing: the UI catches up.
    device.publish(player)
    await wait_for_log(device, "Music state changed to: playing")


async def test_missing_and_empty_attributes(
    device: Device, check_screen
) -> None:
    # A player that reports a title and nothing else, then empty strings.
    device.set_ha_state(DEFAULT_PLAYER, "playing", media_title="Only a Title")
    await wait_for_log(device, "Music track: Only a Title")
    await device.settle(1)
    check_screen("odd_title_only", masks=TIME_MASKS + ((110, 310, 250, 340),))
    device.set_ha_state(
        DEFAULT_PLAYER,
        "playing",
        media_title="",
        media_artist="",
        media_album_name="",
    )
    await device.settle(1.5)
    await still_responsive(device)


@pytest.mark.parametrize(
    ("duration", "position"),
    [
        ("abc", "xyz"),
        ("", ""),
        ("-5", "-3"),
        ("nan", "inf"),
        ("1e12", "5"),
    ],
)
async def test_non_numeric_duration_and_position(
    device: Device, duration: str, position: str
) -> None:
    device.set_ha_state(
        DEFAULT_PLAYER,
        "playing",
        media_title="Odd Numbers",
        media_content_id="library://track/1",
        media_duration=duration,
        media_position=position,
    )
    await wait_for_log(device, "Music track: Odd Numbers")
    await device.settle(2.5)  # a few rounds of the position counter
    await still_responsive(device)


async def test_player_entity_that_does_not_exist(device: Device) -> None:
    # Nothing in HA answers for the configured player: the knob shows nothing
    # playing, and its controls still send actions without trouble.
    await device.settle(1)
    await device.swipe((180, 270), (180, 90))  # swipe up: the controls
    await device.wait_for_state("currently_active_popup", "media_controls")
    await device.settle(0.6)
    await device.tap(180, 198)  # play/pause
    call = await device.wait_for_action("media_player.media_play_pause")
    assert call.data["entity_id"] == DEFAULT_PLAYER


# ---------------------------------------------------------------- metadata


@pytest.mark.parametrize(
    "title",
    [
        "A" * 200,  # far over the 80-byte cut
        "a" * 79 + "é" + "tail",  # the cut lands inside a two-byte character
        "a" * 78 + "東" + "tail",  # ... and inside a three-byte one
        "🎵" * 30,  # four-byte characters the font lacks
    ],
    ids=["200_ascii", "cut_in_2_byte", "cut_in_3_byte", "emoji"],
)
async def test_long_titles(device: Device, title: str) -> None:
    device.add_ha_entity(
        FakeMediaPlayer(
            tracks=[Track(title, "Artist", "Album", 200, "library://track/1")],
            playing=True,
        )
    )
    await wait_for_log(device, "Music track: ")
    await device.settle(3)  # the labels scroll
    await still_responsive(device)


async def test_non_latin_metadata(device: Device, check_screen) -> None:
    # Short enough not to scroll. Glyphs the font lacks must not break the rest.
    track = Track("Привет", "東京の夜", "Ελληνικά", 200, "library://track/1")
    player = device.add_ha_entity(FakeMediaPlayer(tracks=[track], playing=True))
    await wait_for_log(device, "Music track: Привет")
    player.handle("media_player.media_pause", {})
    device.publish(player)
    await device.settle(1.5)
    check_screen("odd_non_latin", masks=TIME_MASKS + ((110, 310, 250, 340),))


async def test_track_over_an_hour(device: Device, check_screen) -> None:
    # Positions over an hour show as h:mm:ss. Paused, so the time holds still.
    now = [1000.0]
    track = Track(
        "Long Mix", "DJ", "Live", 2 * 3600 + 2 * 60 + 2, "library://track/1"
    )
    player = device.add_ha_entity(
        FakeMediaPlayer(
            tracks=[track], playing=True, position=3725, clock=lambda: now[0]
        )
    )
    await wait_for_log(device, "Music track: Long Mix")
    await device.settle(1)
    player.handle("media_player.media_pause", {})
    device.publish(player)
    await device.settle(1.5)
    check_screen("odd_over_an_hour", masks=TIME_MASKS)


BOOK_TITLE = (
    "The Extraordinarily Long and Winding Chronicles, Book Three: The Return"
)
BOOK_DESCRIPTION = (
    "Book Three.\n\nOur heroes return to the city of their birth, "
    "where nothing is as they left it.\r\n"
    "\tNarrated by Someone Famous. Unabridged.\n" * 40
)


async def test_audiobook_title_and_description(
    device: Device, check_screen
) -> None:
    # Music Assistant sends an audiobook's full title as the track and its
    # description (paragraphs, line breaks and all) as the album. Both scroll
    # on one line each; nothing may spill over the rest of the page.
    now = [1000.0]
    book = Track(
        BOOK_TITLE,
        "An Author",
        BOOK_DESCRIPTION,
        36000,
        "library://audiobook/7",
    )
    player = device.add_ha_entity(
        FakeMediaPlayer(
            tracks=[book], playing=True, position=754, clock=lambda: now[0]
        )
    )
    await device.wait_for_state("current_media_type", "audiobook")
    await device.settle(1)
    player.handle("media_player.media_pause", {})  # hold the position still
    device.publish(player)
    await device.settle(1.5)
    # Masked: the date and clock, and the two scrolling rows.
    check_screen(
        "odd_audiobook_time",
        masks=TIME_MASKS + ((0, 264, 360, 294), (0, 295, 360, 313)),
    )
    await device.swipe((180, 270), (180, 90))  # swipe up: the controls
    await device.wait_for_state("currently_active_popup", "media_controls")
    await device.settle(1)
    check_screen(
        "odd_audiobook_popup", masks=((0, 82, 360, 113), (0, 114, 360, 131))
    )


# ---------------------------------------------------------------- load


async def test_fast_knob_spins(device: Device) -> None:
    # 40 steps forward as fast as the API takes them: time, media, playlists,
    # ...
    await device.settle(1)
    for _ in range(40):
        await device.call("test_knob_left")
    await device.settle(2)
    assert device.state_of("current_page") == "media"  # 40 % 3 == 1
    await still_responsive(device)


@pytest.mark.long
async def test_burst_of_updates(device: Device) -> None:
    tracks = [
        Track(
            f"Burst {n}",
            f"Artist {n}",
            f"Album {n}",
            200 + n,
            f"library://track/{n}",
        )
        for n in range(200)
    ]
    player = device.add_ha_entity(FakeMediaPlayer(tracks=tracks, playing=True))
    await device.settle(1)
    for _ in range(199):
        player.handle("media_player.media_next_track", {})
        device.publish(player)
        if _ % 20 == 0:
            await asyncio.sleep(0)  # let the API send what's queued
    await wait_for_log(device, "Music track: Burst 199", timeout=15)
    await still_responsive(device)


def rss_kb(pid: int) -> int:
    for line in (
        Path(f"/proc/{pid}/status").read_text(encoding="utf-8").splitlines()
    ):
        if line.startswith("VmRSS:"):
            return int(line.split()[1])
    raise AssertionError("no VmRSS")


SOAK_SECONDS = 45


@pytest.mark.long
@pytest.mark.host_only("image server, and the firmware process's memory")
async def test_track_and_art_soak(
    device: Device, image_server: ImageServer
) -> None:
    # Track and cover changes every half second; the firmware's memory must
    # level off rather than grow with every change.
    colours = [
        "red",
        "green",
        "blue",
        "yellow",
        "ff8800",
        "8800ff",
        "00ffff",
        "777777",
    ]
    tracks = [
        Track(
            f"Soak {n}",
            f"Artist {n % 7}",
            f"Album {n % 5}",
            180 + n,
            f"library://track/{n}",
            picture=image_server.url(colours[n % len(colours)]),
        )
        for n in range(len(colours) * 3)
    ]
    player = device.add_ha_entity(FakeMediaPlayer(tracks=tracks, playing=True))
    await device.knob_to_page("media")
    pid = device.proc.pid

    samples = []
    start = time.monotonic()
    step = 0
    while time.monotonic() - start < SOAK_SECONDS:
        player.handle("media_player.media_next_track", {})
        if player.index == len(tracks) - 1:
            player.index = 0
        device.publish(player)
        step += 1
        await asyncio.sleep(0.5)
        samples.append(rss_kb(pid))

    # Compare the second half with the first, after a warm-up.
    warm = samples[len(samples) // 4 :]
    first, second = warm[: len(warm) // 2], warm[len(warm) // 2 :]
    growth_kb = max(second) - max(first)
    print(
        f"soak: {step} changes, {len(image_server.requests)} covers fetched, "
        f"RSS {samples[0] // 1024}..{max(samples) // 1024} MB,"
        f" growth {growth_kb} kB"
    )
    assert len(image_server.requests) >= step // 2
    assert (
        growth_kb < 2048
    ), f"memory grew {growth_kb} kB over the second half of the soak"
    await still_responsive(device)
