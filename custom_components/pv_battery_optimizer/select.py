"""Auswahl der Ladestrategie."""

from homeassistant.components.select import SelectEntity

from .const import CONF_STRATEGY, DOMAIN
from .entity import SettingEntity
from .settings import STRATEGY_OPTIONS


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([PVBatteryOptimizerStrategySelect(coordinator)])


class PVBatteryOptimizerStrategySelect(SettingEntity, SelectEntity):
    """Ladestrategie direkt im Dashboard umschalten."""

    _attr_options = STRATEGY_OPTIONS
    _attr_icon = "mdi:tune-variant"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, CONF_STRATEGY)

    @property
    def current_option(self) -> str:
        return self._value

    async def async_select_option(self, option: str) -> None:
        await self._async_store(option)
