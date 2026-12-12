import pytest
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.pv_battery_optimizer.const import DOMAIN

DATA = {
    "language": "de",
    "strategy": "eeg_optimization",
    "battery_soc": "sensor.soc",
    "house_power": "sensor.house",
    "nordpool": "sensor.price",
    "power_limit": "number.limit",
    "pv_power": "sensor.pv",
    "pv_remaining": ["sensor.rest"],
    "write_to_sensor": False,
    "battery_capacity": 10.24,
    "min_soc": 10.0,
    "target_soc": 100.0,
    "charge_efficiency": 95.0,
    "discharge_efficiency": 95.0,
    "min_discharge_power": 3000.0,
    "evening_target_soc": 85.0,
    "evening_target_hours": 2.0,
    "pv_day_factor": 1.5,
    "discharge_buffer_power": 500.0,
    "tariff_type": "fixed",
}


@pytest.fixture
async def entry(hass):
    for entity_id, value in (
        ("sensor.soc", "50"),
        ("sensor.house", "400"),
        ("sensor.price", "10"),
        ("sensor.pv", "2000"),
        ("sensor.rest", "12"),
    ):
        hass.states.async_set(entity_id, value)
    hass.states.async_set("number.limit", "3000", {"min": 0, "max": 6000})
    entry = MockConfigEntry(domain=DOMAIN, data=dict(DATA), version=2)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _entity_id(hass, entry, platform, key):
    registry = er.async_get(hass)
    return registry.async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_setting_{key}")


async def test_entities_created(hass, entry):
    for platform, key, state in (
        ("number", "min_soc", "10.0"),
        ("number", "evening_target_soc", "85.0"),
        ("select", "strategy", "eeg_optimization"),
        ("switch", "write_to_sensor", "off"),
    ):
        entity_id = _entity_id(hass, entry, platform, key)
        assert entity_id, key
        assert hass.states.get(entity_id).state == state
    registry = er.async_get(hass)
    sensor = registry.async_get_entity_id("sensor", DOMAIN, "pv_battery_optimizer_soc")
    assert registry.async_get(sensor).device_id is not None


async def test_number_change_saved_without_reload(hass, entry):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    entity_id = _entity_id(hass, entry, "number", "evening_target_soc")
    await hass.services.async_call(
        "number", "set_value", {"entity_id": entity_id, "value": 90}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.data[DOMAIN][entry.entry_id] is coordinator  # kein Neuladen
    assert coordinator.config["evening_target_soc"] == 90
    assert entry.options["evening_target_soc"] == 90
    assert entry.options["battery_soc"] == "sensor.soc"  # Optionen vollstaendig
    assert hass.states.get(entity_id).state == "90.0"


async def test_invalid_value_rejected(hass, entry):
    entity_id = _entity_id(hass, entry, "number", "min_soc")
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "number", "set_value", {"entity_id": entity_id, "value": 90}, blocking=True
        )
    assert "min_soc" not in entry.options


async def test_select_and_switch(hass, entry):
    select_id = _entity_id(hass, entry, "select", "strategy")
    switch_id = _entity_id(hass, entry, "switch", "write_to_sensor")
    await hass.services.async_call(
        "select", "select_option",
        {"entity_id": select_id, "option": "grid_friendly"}, blocking=True,
    )
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": switch_id}, blocking=True
    )
    await hass.async_block_till_done()
    assert entry.options["strategy"] == "grid_friendly"
    assert entry.options["write_to_sensor"] is True
    assert hass.states.get(select_id).state == "grid_friendly"
    assert hass.states.get(switch_id).state == "on"


async def test_options_live_change_updates_entities(hass, entry):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    hass.config_entries.async_update_entry(entry, options={**DATA, "min_soc": 20.0})
    await hass.async_block_till_done()
    assert hass.data[DOMAIN][entry.entry_id] is coordinator
    assert hass.states.get(_entity_id(hass, entry, "number", "min_soc")).state == "20.0"


async def test_options_sensor_change_reloads(hass, entry):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    hass.states.async_set("sensor.soc2", "60")
    hass.config_entries.async_update_entry(
        entry, options={**DATA, "battery_soc": "sensor.soc2"}
    )
    await hass.async_block_till_done()
    assert hass.data[DOMAIN][entry.entry_id] is not coordinator


async def _enable_control(hass, entry):
    switch_id = _entity_id(hass, entry, "switch", "write_to_sensor")
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": switch_id}, blocking=True
    )
    await hass.async_block_till_done()
    return switch_id


async def test_switch_off_sets_max_power(hass, entry):
    switch_id = await _enable_control(hass, entry)
    hass.states.async_set("number.limit", "0", {"min": 0, "max": 6000})
    calls = async_mock_service(hass, "number", "set_value")
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": switch_id}, blocking=True
    )
    await hass.async_block_till_done()
    assert [c.data for c in calls] == [{"entity_id": "number.limit", "value": 6000.0}]
    assert entry.options["write_to_sensor"] is False

    # Erneutes Ausschalten schreibt nichts
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": switch_id}, blocking=True
    )
    await hass.async_block_till_done()
    assert len(calls) == 1


async def test_options_disable_control_sets_max_power(hass, entry):
    await _enable_control(hass, entry)
    hass.states.async_set("number.limit", "0", {"min": 0, "max": 5000})
    calls = async_mock_service(hass, "number", "set_value")
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "write_to_sensor": False}
    )
    await hass.async_block_till_done()
    assert [c.data["value"] for c in calls] == [5000.0]
