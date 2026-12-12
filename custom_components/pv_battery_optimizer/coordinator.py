from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)

from .const import (
    CONF_POWER_LIMIT,
    CONF_PV_REMAINING,
    CONF_WRITE_TO_SENSOR,
    DEFAULT_MAX_POWER_FALLBACK,
    DEFAULT_WRITE_TO_SENSOR,
    REASON_SENSORS_UNAVAILABLE,
    SENSOR_CAN_REACH_FULL,
    SENSOR_CHARGE_SOURCE,
    SENSOR_HOUSE_POWER,
    SENSOR_MAX_POWER,
    SENSOR_MISSING_ENERGY,
    SENSOR_NEG_PRICE_HOURS_TODAY,
    SENSOR_NEG_PRICE_HOURS_TOMORROW,
    SENSOR_NEXT_NEGATIVE_PRICE,
    SENSOR_POSSIBLE_SOC,
    SENSOR_PRICE,
    SENSOR_PV_POWER,
    SENSOR_PV_REMAINING,
    SENSOR_PV_SURPLUS,
    SENSOR_RECOMMENDATION,
    SENSOR_RECOMMENDATION_REASON,
    SENSOR_RECOMMENDED_CHARGE_POWER,
    SENSOR_RECOMMENDED_CHARGE_POWER_EXACT,
    SENSOR_SOC,
    SENSOR_SOLAR_PEAK_SOC_CAP,
)
from .energy_model import EnergyModel
from .forecast import async_get_pv_forecast
from .sensor_reader import SensorReader

_LOGGER = logging.getLogger(__name__)

UPDATE_INTERVAL = timedelta(seconds=60)
# Abweichung in W, ab der neu auf den Wechselrichter geschrieben wird
WRITE_TOLERANCE_W = 1.0


class PVBatteryOptimizerCoordinator(DataUpdateCoordinator):
    """Koordiniert das Einlesen und Berechnen der PV-Batteriedaten."""

    def __init__(
        self, hass: HomeAssistant, config_entry: ConfigEntry, config: dict
    ) -> None:
        self.config = config
        self.reader = SensorReader(hass, config)

        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name="PV Battery Optimizer",
            update_interval=UPDATE_INTERVAL,
            always_update=True,
        )

    async def _async_update_data(self) -> dict:
        """Lese Sensorwerte und berechne Optimierungsdaten."""
        remaining = self.config.get(CONF_PV_REMAINING, [])
        if isinstance(remaining, str):
            remaining = [remaining]
        try:
            pv_forecast = await async_get_pv_forecast(self.hass, remaining)
        except Exception:  # noqa: BLE001 - Prognose ist optional
            _LOGGER.debug("Stuendliche PV-Prognose nicht verfuegbar", exc_info=True)
            pv_forecast = []

        try:
            energy_data = self.reader.read(pv_forecast)
            model = EnergyModel(energy_data)
            recommendation = model.recommendation()
            plan = model.negative_price_plan()

            result = {
                SENSOR_SOC: energy_data.soc,
                SENSOR_PV_POWER: energy_data.pv_power,
                SENSOR_PV_REMAINING: energy_data.pv_remaining,
                SENSOR_HOUSE_POWER: energy_data.house_power,
                SENSOR_PRICE: energy_data.price,
                SENSOR_MAX_POWER: energy_data.max_power,
                SENSOR_MISSING_ENERGY: round(model.missing_energy(), 2),
                SENSOR_PV_SURPLUS: round(model.pv_surplus(), 0),
                SENSOR_POSSIBLE_SOC: round(model.possible_soc_today(), 1),
                SENSOR_CAN_REACH_FULL: model.can_reach_full(),
                SENSOR_RECOMMENDATION: recommendation["action"],
                SENSOR_CHARGE_SOURCE: recommendation["source"],
                SENSOR_RECOMMENDATION_REASON: recommendation["reason"],
                SENSOR_RECOMMENDED_CHARGE_POWER: recommendation["recommended_power"],
                SENSOR_RECOMMENDED_CHARGE_POWER_EXACT: recommendation.get(
                    "recommended_power_exact", recommendation["recommended_power"]
                ),
                SENSOR_NEG_PRICE_HOURS_TODAY: (
                    self.reader.negative_price_hours("today")
                ),
                SENSOR_NEG_PRICE_HOURS_TOMORROW: (
                    self.reader.negative_price_hours("tomorrow")
                ),
                SENSOR_SOLAR_PEAK_SOC_CAP: plan.soc_cap if plan else None,
                SENSOR_NEXT_NEGATIVE_PRICE: model.next_negative_price_start(),
            }

        except Exception as err:
            _LOGGER.exception("Fehler beim Aktualisieren des PV Battery Optimizers")
            raise UpdateFailed(
                f"Sensorwerte konnten nicht verarbeitet werden: {err}"
            ) from err

        if recommendation["reason"] == REASON_SENSORS_UNAVAILABLE:
            _LOGGER.debug(
                "Pflicht-Sensoren nicht verfuegbar (%s) – es wird nichts geschrieben",
                ", ".join(energy_data.missing_sensors),
            )
        else:
            await self._async_write_power_to_device(
                result[SENSOR_RECOMMENDED_CHARGE_POWER]
            )

        return result

    async def _async_write_power_to_device(self, power_value: float) -> None:
        """Schreibt die empfohlene Leistung auf den Wechselrichter, falls aktiviert."""
        if not self.config.get(CONF_WRITE_TO_SENSOR, DEFAULT_WRITE_TO_SENSOR):
            return

        power_entity = self.config.get(CONF_POWER_LIMIT)
        if not power_entity or power_value is None:
            return

        state = self.hass.states.get(power_entity)
        if state is None or state.state in ("unknown", "unavailable"):
            _LOGGER.debug("%s nicht verfuegbar – es wird nichts geschrieben", power_entity)
            return

        if power_value == 0:
            try:
                power_value = float(state.attributes.get("min", 0))
            except (ValueError, TypeError):
                pass

        # Nur schreiben, wenn sich der Wert aendert (schont Modbus/Wechselrichter)
        try:
            if abs(float(state.state) - power_value) < WRITE_TOLERANCE_W:
                return
        except (ValueError, TypeError):
            pass

        try:
            await self.hass.services.async_call(
                "number",
                "set_value",
                {"entity_id": power_entity, "value": power_value},
                blocking=True,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning(
                "Fehler beim Schreiben der Ladeleistung auf %s: %s",
                power_entity,
                err,
            )

    async def async_release_control(self) -> None:
        """Gibt den Wechselrichter frei, wenn die Steuerung ausgeschaltet wird.

        Bei Sungrow begrenzt die Ladeleistung auch das Entladen. Bliebe der
        zuletzt geschriebene Wert (z. B. 0 W) stehen, koennte der Akku nicht
        mehr entladen. Daher wird die maximale Leistung (max-Attribut) gesetzt.
        """
        power_entity = self.config.get(CONF_POWER_LIMIT)
        if not power_entity:
            return
        state = self.hass.states.get(power_entity)
        if state is None or state.state in ("unknown", "unavailable"):
            _LOGGER.warning(
                "%s nicht verfuegbar – Maximalleistung konnte nicht gesetzt werden",
                power_entity,
            )
            return
        try:
            max_power = float(state.attributes.get("max", DEFAULT_MAX_POWER_FALLBACK))
        except (ValueError, TypeError):
            max_power = DEFAULT_MAX_POWER_FALLBACK
        try:
            if abs(float(state.state) - max_power) < WRITE_TOLERANCE_W:
                return
        except (ValueError, TypeError):
            pass
        try:
            await self.hass.services.async_call(
                "number",
                "set_value",
                {"entity_id": power_entity, "value": max_power},
                blocking=True,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning(
                "Fehler beim Setzen der Maximalleistung auf %s: %s",
                power_entity,
                err,
            )
