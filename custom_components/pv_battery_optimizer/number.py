"""Zahl-Einstellungen (Mindest-SOC, Ziel-SOC, Abend-Ziel …)."""

from homeassistant.components.number import NumberEntity, NumberMode

from .const import DOMAIN
from .entity import SettingEntity
from .settings import NUMBER_SETTINGS, NumberSetting


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        PVBatteryOptimizerNumber(coordinator, setting) for setting in NUMBER_SETTINGS
    )


class PVBatteryOptimizerNumber(SettingEntity, NumberEntity):
    """Eine Zahl-Einstellung mit denselben Grenzen wie im Options-Flow."""

    def __init__(self, coordinator, setting: NumberSetting) -> None:
        super().__init__(coordinator, setting.key)
        self._attr_native_min_value = setting.min_value
        self._attr_native_max_value = setting.max_value
        self._attr_native_step = setting.step
        self._attr_native_unit_of_measurement = setting.unit
        self._attr_mode = NumberMode.SLIDER if setting.slider else NumberMode.BOX
        if setting.icon:
            self._attr_icon = setting.icon

    @property
    def native_value(self) -> float:
        return self._value

    async def async_set_native_value(self, value: float) -> None:
        await self._async_store(value)
