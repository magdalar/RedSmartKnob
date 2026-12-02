"""The media browser spike (RedSmartKnob/debug_browse_spike.yaml, issue #41).

Checks the plumbing the spike relies on, against the fake HA's Music Assistant
library: action responses, response templates rendered "in HA", data
templates for numbers, failed actions, and fetching a thumbnail. What a real
library sends is what the spike is for; these only keep it working.
"""

from __future__ import annotations

import pytest

from conftest import Device, wait_for
from fake_ha import FakeMediaPlayer, FakeMusicLibrary, sample_library
from image_server import ImageServer

pytestmark = pytest.mark.asyncio


def entity_key(device: Device, name: str) -> int:
    return next(e.key for e in device.entities.values() if e.name == name)


async def press(device: Device, name: str) -> str:
    """Press a spike button; return the summary it publishes once the call ends."""
    result = device.entities["browse_spike_result"].key
    device.states.pop(result, None)
    device.client.button_command(entity_key(device, f"Browse Spike: {name}"))

    def done() -> str | None:
        state = getattr(device.states.get(result), "state", "")
        return None if not state or state.startswith("waiting") else state

    return await wait_for(done, 10, f"the spike's {name} result")


async def configure(device: Device, content_id: str = "", content_type: str = "",
                    offset: int | None = None, limit: int | None = None,
                    library_type: str | None = None) -> None:
    client = device.client
    client.text_command(entity_key(device, "Browse Spike Content ID"), content_id)
    client.text_command(entity_key(device, "Browse Spike Content Type"), content_type)
    if offset is not None:
        client.number_command(entity_key(device, "Browse Spike Offset"), offset)
    if limit is not None:
        client.number_command(entity_key(device, "Browse Spike Limit"), limit)
    if library_type is not None:
        client.select_command(entity_key(device, "Browse Spike Library Type"), library_type)
    await device.settle(0.3)


def with_library(device: Device, library: FakeMusicLibrary | None = None) -> FakeMusicLibrary:
    library = library or FakeMusicLibrary()
    device.add_ha_entity(FakeMediaPlayer(library=library))
    device.ha_responders["music_assistant.get_library"] = library.get_library
    return library


async def test_raw_browse_of_the_root(device: Device) -> None:
    with_library(device)
    summary = await press(device, "Browse (raw)")
    assert summary.startswith("raw: 'Music Assistant', 7 children"), summary
    call = device.actions_named("media_player.browse_media")[-1]
    assert not call.response_template and "media_content_id" not in call.data
    log = device.log()
    assert "[0] Artists | class=directory" in log
    assert "[6] Audiobooks" in log


async def test_paged_browse_trims_in_ha(device: Device) -> None:
    with_library(device)
    await configure(device, "audiobooks", "music_assistant", offset=1, limit=1)
    summary = await press(device, "Browse (paged)")
    assert summary.startswith("paged: 'Audiobooks', 1 of 3 items"), summary
    log = device.log()
    # The template renders JSON with true/false, which HA can't read as a
    # Python literal, so it arrives as text.
    assert "Response arrived as JSON text; parsed it" in log
    assert "[1] Audiobook 2 | class=audiobook type=audiobook play=true expand=false" in log
    assert "id=library://audiobook/2" in log
    assert "Audiobook 1 |" not in log and "Audiobook 3 |" not in log


async def test_library_page(device: Device) -> None:
    with_library(device, FakeMusicLibrary(sample_library(audiobooks=5)))
    await configure(device, offset=1, limit=2, library_type="audiobook")
    summary = await press(device, "Library")
    assert summary.startswith("library: 2 items from offset 1"), summary
    call = device.actions_named("music_assistant.get_library")[-1]
    assert call.data["media_type"] == "audiobook"
    assert call.data_template["limit"] == "{{ 2 }}"
    log = device.log()
    assert "[1] Audiobook 2 | Author 2 | audiobook" in log
    assert "[2] Audiobook 3 | Author 3 | audiobook" in log
    assert "First item's keys: [\"media_type\",\"uri\",\"name\"" in log


async def test_failed_action_is_reported(device: Device) -> None:
    with_library(device)
    await configure(device, "nonsense", "music_assistant")
    summary = await press(device, "Browse (paged)")
    assert summary.startswith("error: Media not found: music_assistant / nonsense"), summary


async def test_fetch_thumbnail(device: Device, image_server: ImageServer) -> None:
    with_library(device, FakeMusicLibrary(sample_library(image=image_server.url)))
    assert (await press(device, "Fetch Thumbnail")) == "no thumbnail URL yet"
    await configure(device, library_type="audiobook")
    await press(device, "Library")
    summary = await press(device, "Fetch Thumbnail")
    assert summary.startswith("thumbnail: HTTP 200"), summary
    assert "/art/audiobook1.jpg" in image_server.requests
