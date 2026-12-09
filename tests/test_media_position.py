"""The track position the knob counts, and how it follows HA's."""

from __future__ import annotations

import asyncio
import datetime
import re
import time

import pytest

from conftest import Device
from fake_ha import DEFAULT_PLAYER
from fake_ha import FakeMediaPlayer

pytestmark = pytest.mark.asyncio


def positions(device: Device) -> list[float]:
    """Each "Position now" the knob logged, oldest first."""
    return [
        float(m)
        for m in re.findall(r"Position now: (-?[0-9.]+)", device.log())
    ]


async def synced_position(device: Device, after: int = 0) -> float:
    """The position the knob synced to HA's last, once it logged more than
    `after` of them and HA's update has had time to land."""
    deadline = time.monotonic() + 5
    while len(positions(device)) <= after:
        assert time.monotonic() < deadline, "timed out waiting for a position"
        await asyncio.sleep(0.05)
    await device.settle(0.5)  # the rest of HA's attributes
    return positions(device)[-1]


def utc_ago(seconds: float) -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(
        seconds=seconds
    )


async def test_update_time_comes_after_position(device: Device) -> None:
    # When both change, HA sends them in subscription order: the sync on
    # media_position_updated_at then sees the new media_position too.
    device.add_ha_entity(FakeMediaPlayer(playing=True))
    await synced_position(device)
    subs = device.subscriptions
    assert subs.index((DEFAULT_PLAYER, "media_position")) < subs.index(
        (DEFAULT_PLAYER, "media_position_updated_at")
    )


async def test_next_track_starts_at_zero(device: Device) -> None:
    # Both tracks start at 0, so HA doesn't send media_position again, only a
    # new media_position_updated_at. The count starts over all the same.
    player = device.add_ha_entity(FakeMediaPlayer(playing=True))
    await synced_position(device)
    await device.settle(3)  # the knob counts on: 3s into track 1
    seen = len(positions(device))
    player.handle("media_player.media_next_track", {})
    device.publish(player)
    assert await synced_position(device, seen) < 1


async def test_position_counts_time_since_update(device: Device) -> None:
    # Connecting to a player that's been playing for 30s since HA's report.
    device.set_ha_state(
        DEFAULT_PLAYER,
        "playing",
        media_title="Started Earlier",
        media_duration=300,
        media_position=10,
        media_position_updated_at=utc_ago(30),
    )
    assert 39 <= await synced_position(device) <= 41


async def test_paused_position_ignores_update_time(device: Device) -> None:
    device.set_ha_state(
        DEFAULT_PLAYER,
        "paused",
        media_title="Paused Earlier",
        media_duration=300,
        media_position=10,
        media_position_updated_at=utc_ago(30),
    )
    assert await synced_position(device) == 10


@pytest.mark.parametrize(
    "updated_at",
    ["", "garbage", "2026-13-40 99:00:00", "3000-01-01 00:00:00+00:00"],
)
async def test_odd_update_time_keeps_ha_position(
    device: Device, updated_at: str
) -> None:
    device.set_ha_state(
        DEFAULT_PLAYER,
        "playing",
        media_title="Odd Time",
        media_duration=300,
        media_position=10,
        media_position_updated_at=updated_at,
    )
    assert await synced_position(device) == 10


async def test_position_stops_at_duration(device: Device) -> None:
    # HA is late with the next track: the knob shows the end, not past it.
    device.set_ha_state(
        DEFAULT_PLAYER,
        "playing",
        media_title="Short",
        media_duration=10,
        media_position=8,
        media_position_updated_at=utc_ago(0),
    )
    await device.settle(4)
    assert "Position: 10.0/10.0" in device.log()
    assert not re.search(r"Position: 1[1-9]\.0/10\.0", device.log())
