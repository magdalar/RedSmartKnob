"""Album art, served by the local image server (tests/image_server.py)."""

from __future__ import annotations

import pytest

from conftest import Device
from fake_ha import FakeMediaPlayer, Track
from image_server import NAMED_COLOURS, ImageServer

pytestmark = pytest.mark.asyncio

# Points on the cover's outer band (the art's main colour), clear of the
# lighter centre square and the info panel along the bottom.
COVER_POINTS = [(110, 180), (250, 120), (180, 60)]

# Longer than the 3 s the knob waits for new art before clearing the old one.
PLACEHOLDER_DELAY = 4


def close_to(pixel: tuple[int, int, int], colour: tuple[int, int, int], tolerance: int = 24) -> bool:
    """Allowing for JPEG and the display's 16-bit colour."""
    return all(abs(p - c) <= tolerance for p, c in zip(pixel, colour))


def track(name: str, picture: str | None) -> Track:
    return Track(f"{name} Song", "Artist", "Album", 200, f"library://track/{name}", picture=picture)


async def show_media_page(device: Device) -> None:
    await device.swipe((270, 180), (90, 180))
    await device.wait_for_state("current_page", "media")
    await device.wait_for_state("currently_active_popup", "none")  # the brief arc menu
    await device.settle(1.5)


def cover_is(device: Device, colour: str) -> bool:
    screen = device.x.screenshot()
    return all(close_to(screen.getpixel(xy), NAMED_COLOURS[colour]) for xy in COVER_POINTS)


def shows_no_art(device: Device) -> bool:
    screen = device.x.screenshot()
    return not any(close_to(screen.getpixel(xy), rgb)
                   for xy in COVER_POINTS for rgb in NAMED_COLOURS.values())


async def remote_skip(device: Device, player: FakeMediaPlayer) -> None:
    player.handle("media_player.media_next_track", {})
    device.publish(player)


async def test_cover_shows_on_media_page(device: Device, image_server: ImageServer) -> None:
    device.add_ha_entity(FakeMediaPlayer(tracks=[track("red", image_server.url("red"))],
                                         playing=True))
    await device.settle(2)
    assert image_server.requests == ["/art/red.jpg"]

    await show_media_page(device)
    assert cover_is(device, "red")
    screen = device.x.screenshot()
    assert not close_to(screen.getpixel((180, 180)), NAMED_COLOURS["red"])


async def test_cover_changes_with_track(device: Device, image_server: ImageServer) -> None:
    player = device.add_ha_entity(FakeMediaPlayer(
        tracks=[track("red", image_server.url("red")), track("blue", image_server.url("blue"))],
        playing=True))
    await show_media_page(device)
    assert cover_is(device, "red")

    await remote_skip(device, player)
    await device.settle(1.5)
    assert image_server.requests == ["/art/red.jpg", "/art/blue.jpg"]
    assert cover_is(device, "blue")


async def test_failed_download_shows_placeholder(device: Device,
                                                 image_server: ImageServer) -> None:
    # The firmware logs the 404 as errors; nothing else should be.
    device.expect_errors(r"\[http_request:\d+\]: HTTP Request failed; URL: \S+/gone/red\.jpg",
                         r"\[online_image:\d+\]: HTTP result: 404",
                         r"\[component:\d+\]: http_request (set|cleared) Error flag")
    player = device.add_ha_entity(FakeMediaPlayer(
        tracks=[track("red", image_server.url("red")),
                track("missing", image_server.url("red").replace("/art/", "/gone/"))],
        playing=True))
    await show_media_page(device)
    assert cover_is(device, "red")

    await remote_skip(device, player)
    await device.settle(1.5)
    assert image_server.requests[-1] == "/gone/red.jpg"
    assert shows_no_art(device)


async def test_relative_url_uses_base_uri(device: Device, image_server: ImageServer) -> None:
    # HA sends entity_picture as a path on HA, like /api/media_player_proxy/...
    base = image_server.url("x").split("/art/")[0]
    device.client.text_command(device.entities["homeassistant_base_uri"].key, base)
    await device.wait_for_state("homeassistant_base_uri", base)
    device.add_ha_entity(FakeMediaPlayer(tracks=[track("green", "/art/green.jpg")],
                                         playing=True))
    await show_media_page(device)
    assert image_server.requests == ["/art/green.jpg"]
    assert cover_is(device, "green")


async def test_display_album_art_off(device: Device, image_server: ImageServer) -> None:
    player = device.add_ha_entity(FakeMediaPlayer(
        tracks=[track("red", image_server.url("red")), track("blue", image_server.url("blue"))],
        playing=True))
    await show_media_page(device)
    assert cover_is(device, "red")

    # Turning it off clears the cover at once, and new tracks fetch nothing.
    device.client.switch_command(device.entities["display_album_art"].key, False)
    await device.wait_for_state("display_album_art", False)
    await device.settle(0.5)
    assert shows_no_art(device)
    await remote_skip(device, player)
    await device.settle(PLACEHOLDER_DELAY)
    assert image_server.requests == ["/art/red.jpg"]
    assert shows_no_art(device)

    # Turning it back on shows the current track's cover.
    device.client.switch_command(device.entities["display_album_art"].key, True)
    await device.wait_for_state("display_album_art", True)
    await device.settle(1.5)
    assert cover_is(device, "blue")


async def test_display_album_art_off_after_restart(device: Device,
                                                   image_server: ImageServer) -> None:
    device.client.switch_command(device.entities["display_album_art"].key, False)
    await device.wait_for_state("display_album_art", False)
    device.press_button("restart")
    await device.wait_for_restart()
    await device.wait_for_state("display_album_art", False)
    device.add_ha_entity(FakeMediaPlayer(tracks=[track("red", image_server.url("red"))],
                                         playing=True))
    await show_media_page(device)
    assert image_server.requests == []
    assert shows_no_art(device)
