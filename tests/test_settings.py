"""Entity settings changed from HA: saved, and used after the knob restarts."""

from __future__ import annotations

import pytest

from conftest import Device

pytestmark = pytest.mark.asyncio

# The settings that ask for a reboot when changed: (object id, a valid new value).
REBOOT_SETTINGS = [
    ("music_assistant_media_player_entity", "media_player.kitchen"),
    ("weather_entity", "weather.home"),
    ("indoor_temperature_entity", "sensor.living_room_temperature"),
    ("light_fan_page__light_entity", "light.desk"),
    ("light_fan_page__fan_entity", "fan.ceiling"),
]


@pytest.mark.parametrize(("setting", "value"), REBOOT_SETTINGS)
async def test_setting_survives_power_loss_before_reboot(device: Device, setting: str,
                                                         value: str) -> None:
    # A changed setting asks for a reboot a minute later. Pulling the plug
    # before then must not lose it.
    await device.wait_for_action("homeassistant.update_entity")
    device.client.text_command(device.entities[setting].key, value)
    await device.wait_for_state(setting, value)
    await device.settle(1)
    await device.power_cycle()
    await device.wait_for_state(setting, value)
