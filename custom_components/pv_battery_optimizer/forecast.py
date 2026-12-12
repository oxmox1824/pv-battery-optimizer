"""Stuendliche PV-Prognose ueber die Energie-Schnittstelle der Prognose-Integration."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from .models import ForecastInterval

_LOGGER = logging.getLogger(__name__)

# Forecast.Solar liefert die Energie einer Periode unter dem Zeitstempel
# ihres ENDES. Andere Integrationen (z. B. Solcast) verwenden den Beginn.
_PERIOD_END_DOMAINS = {"forecast_solar"}


def intervals_from_wh_hours(
    wh_hours: dict[str, float], keyed_by_period_end: bool
) -> list[ForecastInterval]:
    """Wandelt {"ISO-Zeit": Wh} in Intervalle mit Start und Ende um."""
    points: list[tuple[datetime, float]] = []
    for key, value in wh_hours.items():
        dt = dt_util.parse_datetime(key) if isinstance(key, str) else key
        if dt is None or not isinstance(value, (int, float)):
            continue
        points.append((dt_util.as_local(dt), float(value)))
    points.sort()

    intervals: list[ForecastInterval] = []
    previous: datetime | None = None
    for timestamp, wh in points:
        if keyed_by_period_end:
            # Erste Periode des Tages (oder nach einer Luecke): hoechstens 1 h
            start = timestamp - timedelta(hours=1)
            if previous is not None and timestamp - previous <= timedelta(hours=1):
                start = previous
            intervals.append(ForecastInterval(start, timestamp, wh))
        else:
            intervals.append(
                ForecastInterval(timestamp, timestamp + timedelta(hours=1), wh)
            )
        previous = timestamp
    return intervals


async def async_get_pv_forecast(
    hass: HomeAssistant, forecast_entities: list[str]
) -> list[ForecastInterval]:
    """
    Sammelt die stuendlichen Prognosen aller Integrationen, zu denen die
    konfigurierten PV-Restenergie-Sensoren gehoeren. Fehler fuehren zu einer
    leeren Liste (dann wird ohne stuendliche Prognose gerechnet).
    """
    registry = er.async_get(hass)
    entry_ids: list[str] = []
    for entity_id in forecast_entities:
        entity = registry.async_get(entity_id)
        if entity and entity.config_entry_id and entity.config_entry_id not in entry_ids:
            entry_ids.append(entity.config_entry_id)

    intervals: list[ForecastInterval] = []
    for entry_id in entry_ids:
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None:
            continue
        try:
            integration = await async_get_integration(hass, entry.domain)
            platform = await integration.async_get_platform("energy")
            get_forecast = getattr(platform, "async_get_solar_forecast", None)
            if get_forecast is None:
                continue
            result = await get_forecast(hass, entry_id)
        except Exception as err:  # noqa: BLE001 - Prognose ist optional
            _LOGGER.debug("Keine stuendliche Prognose von %s: %s", entry.domain, err)
            continue
        if not result or not isinstance(result.get("wh_hours"), dict):
            continue
        intervals.extend(
            intervals_from_wh_hours(
                result["wh_hours"], entry.domain in _PERIOD_END_DOMAINS
            )
        )
    return intervals
