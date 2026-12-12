from collections import deque
from datetime import date, datetime, timedelta
import logging
from math import isfinite

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import (
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_SOC,
    CONF_CHARGE_EFFICIENCY,
    CONF_COMMISSIONING_DATE,
    CONF_DISCHARGE_BUFFER_POWER,
    CONF_DISCHARGE_EFFICIENCY,
    CONF_EVENING_TARGET_HOURS,
    CONF_EVENING_TARGET_SOC,
    CONF_HOUSE_POWER,
    CONF_MIN_DISCHARGE_POWER,
    CONF_MIN_SOC,
    CONF_NORDPOOL,
    CONF_POWER_LIMIT,
    CONF_PV_DAY_FACTOR,
    CONF_PV_POWER,
    CONF_PV_REMAINING,
    CONF_STRATEGY,
    CONF_TARGET_SOC,
    DEFAULT_DISCHARGE_BUFFER_POWER,
    DEFAULT_EVENING_TARGET_HOURS,
    DEFAULT_EVENING_TARGET_SOC,
    DEFAULT_MAX_POWER_FALLBACK,
    DEFAULT_MIN_DISCHARGE_POWER,
    DEFAULT_PV_DAY_FACTOR,
    DEFAULT_STRATEGY,
    HOUSE_POWER_SAMPLES,
    SOLAR_PEAK_LAW_START,
)
from .models import EnergyData, ForecastInterval, PriceSlot

_LOGGER = logging.getLogger(__name__)

_INVALID_STATES = ("unknown", "unavailable", "none", "")


def solar_peak_rules_apply(commissioning_date: str | date | None) -> bool:
    """True, wenn die Anlage unter das Solarspitzengesetz faellt."""
    if not commissioning_date:
        return False
    try:
        if isinstance(commissioning_date, str):
            commissioning_date = date.fromisoformat(commissioning_date[:10])
    except ValueError:
        _LOGGER.warning("Ungueltiges Inbetriebnahmedatum: %s", commissioning_date)
        return False
    return commissioning_date >= date.fromisoformat(SOLAR_PEAK_LAW_START)


def _to_datetime(value) -> datetime | None:
    """Wandelt einen Attributwert (datetime oder ISO-String) in lokale Zeit um."""
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        dt = dt_util.parse_datetime(value)
    else:
        return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=dt_util.get_default_time_zone())
    return dt_util.as_local(dt)


class SensorReader:
    """Liest alle Eingangswerte aus Home Assistant."""

    def __init__(
        self,
        hass: HomeAssistant,
        config: dict,
    ) -> None:
        self.hass = hass
        self.config = config
        self._house_power_samples: deque[float] = deque(
            maxlen=HOUSE_POWER_SAMPLES
        )

    # ------------------------------------------------------------------
    # Einzelwerte
    # ------------------------------------------------------------------

    def _read_float(self, entity_id: str | None) -> float | None:
        """Liest einen Zahlenwert oder None, wenn keiner verfuegbar ist."""
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or str(state.state).lower() in _INVALID_STATES:
            return None
        try:
            value = float(state.state)
        except (ValueError, TypeError):
            _LOGGER.warning("Ungueltiger Wert: %s = %s", entity_id, state.state)
            return None
        return value if isfinite(value) else None

    def get_value(
        self,
        entity_id: str | None,
        default: float = 0.0,
    ) -> float:
        value = self._read_float(entity_id)
        return default if value is None else value

    def _estimate_house_power(self, house_power: float | None) -> float:
        """
        Schaetzt den Hausverbrauch fuer den Rest des Tages in Watt.
        Nutzt den Mittelwert der letzten Messwerte, damit kurze Lastspitzen
        (z.B. Wasserkocher) die Prognose nicht kippen lassen. Ausfaelle des
        Sensors werden nicht als 0 W mitgezaehlt.
        """
        if house_power is not None:
            self._house_power_samples.append(max(0.0, house_power))
        if not self._house_power_samples:
            return 0.0
        return sum(self._house_power_samples) / len(self._house_power_samples)

    def _read_sunset(self) -> datetime | None:
        """Liest den naechsten Sonnenuntergang aus sun.sun."""
        sun_state = self.hass.states.get("sun.sun")
        if sun_state is None:
            return None
        return _to_datetime(sun_state.attributes.get("next_setting"))

    def _read_solar_noon(self, now: datetime) -> datetime | None:
        """Liest den heutigen Sonnenhoechststand aus sun.sun."""
        sun_state = self.hass.states.get("sun.sun")
        if sun_state is None:
            return None
        noon = _to_datetime(sun_state.attributes.get("next_noon"))
        if noon is None:
            return None
        # Nach dem Mittag zeigt next_noon auf morgen.
        if noon.date() > now.date():
            noon -= timedelta(days=1)
        return noon

    def _read_price(self) -> float | None:
        """
        Liest den aktuellen Strompreis. Gibt None zurueck wenn der Sensor
        unavailable oder unknown ist (z.B. waehrend des taeglichen Updates),
        damit 0.0 ct/kWh von einem fehlenden Wert unterschieden wird.
        """
        return self._read_float(self.config.get(CONF_NORDPOOL))

    def read_price_slots(self, now: datetime | None = None) -> list[PriceSlot]:
        """
        Boersenpreise heute und morgen als Intervalle.
        Bevorzugt raw_today/raw_tomorrow (mit Start/Ende), sonst die
        einfachen Listen today/tomorrow gleichmaessig auf den Tag verteilt.
        """
        entity_id = self.config.get(CONF_NORDPOOL)
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is None:
            return []

        now = now or dt_util.now()
        slots: list[PriceSlot] = []
        for offset, day_key in ((0, "today"), (1, "tomorrow")):
            raw = state.attributes.get(f"raw_{day_key}")
            if isinstance(raw, list) and raw:
                for item in raw:
                    if not isinstance(item, dict):
                        continue
                    start = _to_datetime(item.get("start"))
                    end = _to_datetime(item.get("end"))
                    value = item.get("value")
                    if start and end and isinstance(value, (int, float)):
                        slots.append(PriceSlot(start, end, float(value)))
                continue

            values = state.attributes.get(day_key)
            if not isinstance(values, list) or not values:
                continue
            day_start = dt_util.start_of_local_day(now) + timedelta(days=offset)
            length = timedelta(days=1) / len(values)
            for index, value in enumerate(values):
                if isinstance(value, (int, float)):
                    start = day_start + index * length
                    slots.append(PriceSlot(start, start + length, float(value)))
        return slots

    def negative_price_hours(self, day_key: str) -> float:
        """Stunden mit negativem Boersenpreis fuer 'today' oder 'tomorrow'."""
        now = dt_util.now()
        day = now.date() + timedelta(days=1 if day_key == "tomorrow" else 0)
        seconds = sum(
            (slot.end - slot.start).total_seconds()
            for slot in self.read_price_slots(now)
            if slot.value < 0 and slot.start.date() == day
        )
        return round(seconds / 3600, 2)

    def _read_max_power(self) -> float:
        """
        Liest die maximale Ladeleistung aus dem max-Attribut der number-Entitaet.
        Damit wird der Kreislauf vermieden, bei dem die Integration ihren eigenen
        zuvor geschriebenen Wert als Obergrenze liest.
        Fallback: DEFAULT_MAX_POWER_FALLBACK wenn Entitaet nicht verfuegbar.
        """
        entity_id = self.config.get(CONF_POWER_LIMIT)
        if not entity_id:
            return DEFAULT_MAX_POWER_FALLBACK

        state = self.hass.states.get(entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            return DEFAULT_MAX_POWER_FALLBACK

        # max-Attribut bevorzugen (Hardware-Grenze, unveraenderlich)
        max_attr = state.attributes.get("max")
        if max_attr is not None:
            try:
                return float(max_attr)
            except (ValueError, TypeError):
                pass

        # Fallback auf aktuellen Zustand wenn kein max-Attribut vorhanden
        try:
            return float(state.state)
        except (ValueError, TypeError):
            return DEFAULT_MAX_POWER_FALLBACK

    # ------------------------------------------------------------------
    # Gesamtes Einlesen
    # ------------------------------------------------------------------

    def read(self, pv_forecast: list[ForecastInterval] | None = None) -> EnergyData:
        now = dt_util.now()

        soc = self._read_float(self.config.get(CONF_BATTERY_SOC))
        pv_power = self._read_float(self.config.get(CONF_PV_POWER))
        house_power = self._read_float(self.config.get(CONF_HOUSE_POWER))

        missing = [
            name
            for name, value in (
                ("soc", soc),
                ("pv_power", pv_power),
                ("house_power", house_power),
            )
            if value is None
        ]

        remaining_sensors = self.config.get(CONF_PV_REMAINING, [])
        if isinstance(remaining_sensors, str):
            remaining_sensors = [remaining_sensors]
        pv_remaining = sum(self.get_value(sensor) for sensor in remaining_sensors)

        cfg = self.config
        return EnergyData(
            soc=soc if soc is not None else 0.0,
            pv_power=pv_power if pv_power is not None else 0.0,
            pv_remaining=pv_remaining,
            house_power=house_power if house_power is not None else 0.0,
            estimated_house_power_remaining=self._estimate_house_power(house_power),
            price=self._read_price(),
            max_power=self._read_max_power(),
            battery_capacity=float(cfg.get(CONF_BATTERY_CAPACITY, 10.0)),
            min_soc=float(cfg.get(CONF_MIN_SOC, 10.0)),
            target_soc=float(cfg.get(CONF_TARGET_SOC, 100.0)),
            charge_efficiency=float(cfg.get(CONF_CHARGE_EFFICIENCY, 95.0)),
            discharge_efficiency=float(cfg.get(CONF_DISCHARGE_EFFICIENCY, 95.0)),
            strategy=str(cfg.get(CONF_STRATEGY, DEFAULT_STRATEGY)),
            min_discharge_power=float(
                cfg.get(CONF_MIN_DISCHARGE_POWER, DEFAULT_MIN_DISCHARGE_POWER)
            ),
            evening_target_soc=float(
                cfg.get(CONF_EVENING_TARGET_SOC, DEFAULT_EVENING_TARGET_SOC)
            ),
            evening_target_hours=float(
                cfg.get(CONF_EVENING_TARGET_HOURS, DEFAULT_EVENING_TARGET_HOURS)
            ),
            pv_day_factor=float(cfg.get(CONF_PV_DAY_FACTOR, DEFAULT_PV_DAY_FACTOR)),
            discharge_buffer_power=float(
                cfg.get(CONF_DISCHARGE_BUFFER_POWER, DEFAULT_DISCHARGE_BUFFER_POWER)
            ),
            sunset_time=self._read_sunset(),
            now=now,
            solar_noon=self._read_solar_noon(now),
            missing_sensors=missing,
            price_slots=self.read_price_slots(now),
            pv_forecast=pv_forecast or [],
            solar_peak_rules=solar_peak_rules_apply(cfg.get(CONF_COMMISSIONING_DATE)),
        )
