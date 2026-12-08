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


@pytest.mark.host_only("can't pull a knob's power")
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


@pytest.mark.parametrize(("setting", "value"), REBOOT_SETTINGS)
async def test_setting_is_used_after_reboot(device: Device, setting: str, value: str) -> None:
    await device.wait_for_action("homeassistant.update_entity")
    old = device.state_of(setting)
    assert any(entity == old for entity, _ in device.subscriptions)
    device.client.text_command(device.entities[setting].key, value)
    await device.wait_for_restart(timeout=10)  # the reboot the setting asks for
    await device.wait_for_state(setting, value)
    await device.settle(1)
    subscribed = {entity for entity, _ in device.subscriptions}
    assert value in subscribed
    assert old not in subscribed
    if setting == "music_assistant_media_player_entity":
        call = await device.wait_for_action("homeassistant.update_entity")
        assert call.data["entity_id"] == value


@pytest.mark.parametrize(("setting", "value"), REBOOT_SETTINGS)
async def test_rejected_setting_is_not_saved(device: Device, setting: str, value: str) -> None:
    # An entity of the wrong kind is rejected. It must not come back after the
    # next save and reboot, here caused by changing another setting.
    await device.wait_for_action("homeassistant.update_entity")
    old = device.state_of(setting)
    device.client.text_command(device.entities[setting].key, "bogus")
    await device.settle(0.5)
    assert device.state_of(setting) == old
    other, other_value = next(s for s in REBOOT_SETTINGS if s[0] != setting)
    device.client.text_command(device.entities[other].key, other_value)
    await device.wait_for_restart(timeout=10)
    await device.wait_for_state(other, other_value)
    await device.wait_for_state(setting, old)  # not "bogus"
