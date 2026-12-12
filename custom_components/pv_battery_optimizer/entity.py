"""Gemeinsame Basis fuer die Einstellungs-Entitaeten."""

import logging

from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .settings import SettingError, current_value, options_with, validate_setting

_LOGGER = logging.getLogger(__name__)


def device_info(entry_id: str) -> DeviceInfo:
    """Ein Geraet pro Config-Entry, damit alle Entitaeten zusammen erscheinen."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry_id)},
        name="PV Battery Optimizer",
        manufacturer="PV Battery Optimizer",
        model="Sungrow Optimizer",
        entry_type=DeviceEntryType.SERVICE,
    )


class SettingEntity(CoordinatorEntity):
    """Eine Einstellung, die in den Entry-Optionen gespeichert wird."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._key = key
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_setting_{key}"
        self._attr_device_info = device_info(entry.entry_id)

    @property
    def available(self) -> bool:
        # Einstellungen sind auch dann aenderbar, wenn ein Sensor ausfaellt
        return True

    @property
    def _value(self):
        return current_value(self.coordinator.config, self._key)

    async def _async_store(self, value) -> None:
        """Validiert, uebernimmt sofort und speichert in den Entry-Optionen."""
        try:
            value = validate_setting(self.coordinator.config, self._key, value)
        except SettingError as err:
            raise ServiceValidationError(str(err)) from err

        entry = self.coordinator.config_entry
        # Zuerst die Live-Konfiguration aendern: der Update-Listener erkennt
        # daran, dass kein Neuladen noetig ist.
        self.coordinator.config[self._key] = value
        self.hass.config_entries.async_update_entry(
            entry,
            options=options_with(entry.data, entry.options, self._key, value),
        )
        _LOGGER.debug("Einstellung %s auf %s gesetzt", self._key, value)
        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()
