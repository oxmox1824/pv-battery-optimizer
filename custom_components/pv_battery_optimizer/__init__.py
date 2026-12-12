from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_WRITE_TO_SENSOR, DOMAIN
from .coordinator import PVBatteryOptimizerCoordinator
from .settings import LIVE_KEYS, only_live_changes

PLATFORMS = [
    "number",
    "select",
    "sensor",
    "switch",
]


def _flatten_config(data: dict) -> dict:
    """
    Sections im Config Flow liefern verschachtelte Dicts.
    Diese Funktion flacht eine Ebene tief ab, sodass der Coordinator
    alle Schlüssel direkt ansprechen kann.
    """
    result = {}
    for key, value in data.items():
        if isinstance(value, dict):
            result.update(value)
        else:
            result[key] = value
    return result


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
) -> bool:
    """Richte den PV Battery Optimizer ein."""
    config = _flatten_config({
        **entry.data,
        **entry.options,
    })

    coordinator = PVBatteryOptimizerCoordinator(
        hass,
        entry,
        config,
    )

    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(
        DOMAIN,
        {},
    )

    hass.data[DOMAIN][entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(
        entry,
        PLATFORMS,
    )

    entry.async_on_unload(
        entry.add_update_listener(_async_update_listener)
    )

    return True


async def _async_update_listener(
    hass: HomeAssistant,
    entry: ConfigEntry,
) -> None:
    """Uebernimmt geaenderte Optionen.

    Aenderungen aus dem Dashboard (Zahl, Auswahl, Schalter) oder ein
    Options-Flow, der nur solche Werte aendert, werden ohne Neuladen
    uebernommen. Alles andere (z. B. Sensor-Zuordnungen) laedt neu.
    """
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    new_config = _flatten_config({**entry.data, **entry.options})

    # Steuerung im Options-Flow ausgeschaltet: Wechselrichter freigeben
    if (
        coordinator is not None
        and coordinator.config.get(CONF_WRITE_TO_SENSOR)
        and not new_config.get(CONF_WRITE_TO_SENSOR)
    ):
        await coordinator.async_release_control()

    if coordinator is not None and only_live_changes(coordinator.config, new_config):
        if new_config != coordinator.config:
            for key in LIVE_KEYS:
                if key in new_config:
                    coordinator.config[key] = new_config[key]
                else:
                    coordinator.config.pop(key, None)
            coordinator.async_update_listeners()
            await coordinator.async_request_refresh()
        return

    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
) -> bool:
    """Entferne den PV Battery Optimizer sauber."""
    unload_ok = await hass.config_entries.async_unload_platforms(
        entry,
        PLATFORMS,
    )

    if unload_ok:
        hass.data[DOMAIN].pop(
            entry.entry_id,
            None,
        )

    return unload_ok