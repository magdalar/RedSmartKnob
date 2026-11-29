"""Album art, served by the local image server (tests/image_server.py)."""

from __future__ import annotations

import pytest

from conftest import Device
from fake_ha import FakeMediaPlayer, Track
from image_server import NAMED_COLOURS, ImageServer

pytestmark = pytest.mark.asyncio


def close_to(pixel: tuple[int, int, int], colour: tuple[int, int, int], tolerance: int = 24) -> bool:
    """Allowing for JPEG and the display's 16-bit colour."""
    return all(abs(p - c) <= tolerance for p, c in zip(pixel, colour))


async def test_cover_shows_on_media_page(device: Device, image_server: ImageServer) -> None:
    track = Track("Red Song", "Artist", "Album", 200, "library://track/red",
                  picture=image_server.url("red"))
    device.add_ha_entity(FakeMediaPlayer(tracks=[track], playing=True))
    await device.settle(2)
    assert image_server.requests == ["/art/red.jpg"]

    await device.swipe((270, 180), (90, 180))
    await device.wait_for_state("current_page", "media")
    await device.settle(1.5)
    screen = device.x.screenshot()
    red = NAMED_COLOURS["red"]
    # The cover's red around its lighter centre square, above the info panel.
    for xy in [(110, 180), (250, 120), (180, 60)]:
        assert close_to(screen.getpixel(xy), red), (xy, screen.getpixel(xy))
    assert not close_to(screen.getpixel((180, 180)), red)
