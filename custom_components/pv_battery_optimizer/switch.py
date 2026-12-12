"""Schalter "Steuerung aktiv" (Ladeleistung auf den Wechselrichter schreiben)."""

from homeassistant.components.switch import SwitchEntity

from .const import CONF_WRITE_TO_SENSOR, DOMAIN
from .entity import SettingEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([PVBatteryOptimizerControlSwitch(coordinator)])


class PVBatteryOptimizerControlSwitch(SettingEntity, SwitchEntity):
    """Schaltet das automatische Schreiben der Ladeleistung ein und aus."""

    _attr_icon = "mdi:auto-mode"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, CONF_WRITE_TO_SENSOR)

    @property
    def is_on(self) -> bool:
        return self._value

    async def async_turn_on(self, **kwargs) -> None:
        await self._async_store(True)

    async def async_turn_off(self, **kwargs) -> None:
        was_on = self.is_on
        await self._async_store(False)
        if was_on:
            await self.coordinator.async_release_control()
