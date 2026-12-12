from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
import math

from .const import (
    REASON_SENSORS_UNAVAILABLE,
    SOLAR_PEAK_RESERVE_FACTOR,
    STRATEGY_DYNAMIC_PRICES,
    STRATEGY_EEG,
    STRATEGY_GRID_FRIENDLY,
    STRATEGY_SELF_CONSUMPTION,
)
from .models import EnergyData

_LOGGER = logging.getLogger(__name__)

# PV gilt als aktiv ab dieser Schwelle in Watt
PV_ACTIVE_THRESHOLD_W = 200
# Rasterung der empfohlenen Leistung in der EEG-Strategie
POWER_STEP_W = 500.0
# Untergrenze fuer die angenommene Ladeleistung im netzdienlichen Fenster
GRID_FRIENDLY_MIN_POWER_W = 500.0


@dataclass(frozen=True)
class NegativePricePlan:
    """Planung fuer ein kommendes Fenster mit negativen Preisen."""

    window_start: datetime
    expected_surplus_kwh: float
    reserve_percent: float
    soc_cap: float


def _result(
    action: str, source: str, reason: str, power: float
) -> dict:
    return {
        "action": action,
        "source": source,
        "reason": reason,
        "recommended_power": power,
        "should_charge_from_grid": False,
    }


class EnergyModel:
    """Berechnet Energiebedarf und Ladeempfehlungen."""

    def __init__(self, data: EnergyData) -> None:
        self.data = data

    @property
    def now(self) -> datetime:
        return self.data.now

    # ------------------------------------------------------------------
    # Gemeinsame Hilfsmethoden
    # ------------------------------------------------------------------

    def missing_energy(self) -> float:
        """Energie in kWh, die bis Ziel-SOC fehlt (inkl. Ladeverlust)."""
        missing_percent = max(0.0, self.data.target_soc - self.data.soc)
        needed = missing_percent / 100 * self.data.battery_capacity
        return needed / (self.data.charge_efficiency / 100)

    def pv_surplus(self) -> float:
        """Aktueller PV-Ueberschuss in Watt."""
        return max(0.0, self.data.pv_power - self.data.house_power)

    def remaining_pv_energy(self) -> float:
        """
        Nach Ladeverlusten nutzbare PV-Restenergie in kWh,
        abzueglich des geschaetzten Hausverbrauchs fuer die verbleibende Zeit.
        """
        raw_remaining = self.data.pv_remaining
        hours_left = self.hours_until_sunset()
        if hours_left:
            house_consumption_kwh = (
                self.data.estimated_house_power_remaining * hours_left / 1000.0
            )
            raw_remaining = max(0.0, raw_remaining - house_consumption_kwh)

        return raw_remaining * (self.data.charge_efficiency / 100)

    def possible_soc_today(self) -> float:
        """Erreichbarer SOC aus der verbleibenden PV-Prognose."""
        added_soc = (
            self.remaining_pv_energy() / self.data.battery_capacity * 100
        )
        return min(self.data.target_soc, self.data.soc + added_soc)

    def can_reach_full(self) -> bool:
        """True wenn Ziel-SOC mit Rest-PV noch erreichbar ist."""
        return self.possible_soc_today() >= self.data.target_soc - 0.5

    def hours_until_sunset(self) -> float | None:
        """Stunden bis Sonnenuntergang, oder None wenn nicht bekannt."""
        if self.data.sunset_time is None:
            return None
        delta = (self.data.sunset_time - self.now).total_seconds()
        return max(0.0, delta / 3600)

    def pv_is_active(self) -> bool:
        """True wenn nennenswerte PV-Produktion vorhanden ist."""
        return self.data.pv_power >= PV_ACTIVE_THRESHOLD_W

    def pv_day_mode_active(self) -> bool:
        """
        True wenn PV den Hausverbrauch um den konfigurierten Faktor
        ueberschreitet. Erst dann wechseln wir in den Tagesmodus.
        """
        if self.data.house_power <= 0:
            return self.data.pv_power >= PV_ACTIVE_THRESHOLD_W
        return self.data.pv_power >= self.data.house_power * self.data.pv_day_factor

    def _is_evening_phase(self) -> bool:
        """
        True wenn keine PV aktiv ist und es nach 12 Uhr ist
        (Abend/Nacht nach Sonnenuntergang). Ab Mitternacht gilt Morgenphase.
        """
        if self.pv_is_active():
            return False
        return self.now.hour >= 12

    def _discharge_floor(self) -> float:
        """
        Sungrow wendet das Leistungslimit auch aufs Entladen an.
        Mit PV-Ueberschuss deckt die PV das Haus, ein niedriges Limit ist ok.
        Ohne Ueberschuss muss der Akku mindestens min_discharge_power liefern koennen.
        """
        if self.pv_surplus() > 0:
            return 0.0
        return self.data.min_discharge_power

    def _round_power(self, power: float) -> float:
        """Rundet auf 500-W-Schritte auf und begrenzt auf [Floor, max_power]."""
        rounded = math.ceil(max(0.0, power) / POWER_STEP_W - 1e-9) * POWER_STEP_W
        clamped = min(self.data.max_power, rounded)
        return max(clamped, self._discharge_floor())

    # ------------------------------------------------------------------
    # Boersenpreise und stuendliche Prognose
    # ------------------------------------------------------------------

    def pv_energy_between(self, start: datetime, end: datetime) -> float:
        """Erwartete PV-Energie in Wh im Zeitraum [start, end)."""
        total = 0.0
        for interval in self.data.pv_forecast:
            overlap = (
                min(end, interval.end) - max(start, interval.start)
            ).total_seconds()
            length = (interval.end - interval.start).total_seconds()
            if overlap > 0 and length > 0:
                total += interval.wh * overlap / length
        return total

    def next_negative_price_start(self) -> datetime | None:
        """Beginn des naechsten kommenden Slots mit negativem Preis."""
        upcoming = [
            slot.start
            for slot in self.data.price_slots
            if slot.value < 0 and slot.start > self.now
        ]
        return min(upcoming) if upcoming else None

    def negative_price_plan(self) -> NegativePricePlan | None:
        """
        Plant, wie viel Platz der Akku vor den heutigen negativen Preisen
        frei lassen soll (Solarspitzengesetz). None, wenn keine Planung noetig
        oder moeglich ist.
        """
        data = self.data
        if not data.solar_peak_rules or not data.pv_forecast:
            return None
        if data.sunset_time is None:
            return None

        slots = [
            slot
            for slot in data.price_slots
            if slot.value < 0
            and slot.start > self.now
            and slot.start < data.sunset_time
            and slot.start.date() == self.now.date()
        ]
        if not slots:
            return None

        surplus_wh = 0.0
        for slot in slots:
            hours = (slot.end - slot.start).total_seconds() / 3600
            pv_wh = self.pv_energy_between(slot.start, slot.end)
            house_wh = data.estimated_house_power_remaining * hours
            surplus_wh += min(max(0.0, pv_wh - house_wh), data.max_power * hours)

        surplus_kwh = surplus_wh / 1000
        reserve_percent = (
            surplus_kwh
            * (data.charge_efficiency / 100)
            * SOLAR_PEAK_RESERVE_FACTOR
            / data.battery_capacity
            * 100
        )
        if reserve_percent < 1.0:
            return None

        soc_cap = min(
            data.target_soc,
            max(data.min_soc, data.target_soc - reserve_percent),
        )
        return NegativePricePlan(
            window_start=min(slot.start for slot in slots),
            expected_surplus_kwh=round(surplus_kwh, 2),
            reserve_percent=round(reserve_percent, 1),
            soc_cap=round(soc_cap, 1),
        )

    # ------------------------------------------------------------------
    # Strategie: EEG-Verguetung optimieren (+ Solarspitzen)
    # ------------------------------------------------------------------

    def _eeg_recommendation(self) -> dict:
        result = self._eeg_recommendation_raw()
        exact = result["recommended_power"]
        result["recommended_power_exact"] = exact
        result["recommended_power"] = self._round_power(exact)
        return result

    def _eeg_recommendation_raw(self) -> dict:
        data = self.data
        hours_left = self.hours_until_sunset()

        # 0. Negativer Boersenpreis jetzt
        if data.price is not None and data.price < 0:
            # Mit Solarspitzen-Regeln gibt es keine Verguetung: bis Ziel-SOC laden.
            limit = data.target_soc if data.solar_peak_rules else data.evening_target_soc
            if data.soc >= limit:
                return _result("wait", "none", "battery_target_reached", self._discharge_floor())
            power = (
                data.max_power
                if data.solar_peak_rules
                else min(self.pv_surplus(), data.max_power)
            )
            return _result("charge", "pv", "negative_price_max_charge", power)

        # Sunset unbekannt
        if hours_left is None:
            return _result("wait", "none", "sunset_unknown", data.min_discharge_power)

        # 0b. Solarspitzen: Platz fuer kommende negative Preise lassen
        plan = self.negative_price_plan()
        if plan is not None and self.pv_is_active():
            if data.soc >= plan.soc_cap - 0.5:
                return _result(
                    "wait", "none", "solar_peak_hold_for_negative_prices", 0.0
                )
            missing_kwh = (
                (plan.soc_cap - data.soc) / 100
                * data.battery_capacity
                / (data.charge_efficiency / 100)
            )
            hours_to_window = max(
                0.25, (plan.window_start - self.now).total_seconds() / 3600
            )
            return _result(
                "charge",
                "pv",
                "solar_peak_charge_until_negative",
                missing_kwh * 1000 / hours_to_window,
            )

        # 1. Abendfenster: bis Ziel-SOC laden
        if hours_left <= data.evening_target_hours:
            if data.soc >= data.target_soc:
                return _result("wait", "none", "battery_target_reached", self._discharge_floor())
            return _result("charge", "pv", "evening_final_charge_to_full", data.max_power)

        # 2. Vor dem Abendfenster: Planung auf das Abendziel
        if data.soc < data.evening_target_soc and self.pv_is_active():
            missing_kwh = (
                (data.evening_target_soc - data.soc) / 100
                * data.battery_capacity
                / (data.charge_efficiency / 100)
            )
            time_to_window = max(0.25, hours_left - data.evening_target_hours)
            charge_power = (missing_kwh * 1000) / time_to_window
            return _result(
                "charge",
                "pv",
                "evening_target_charge",
                max(charge_power, self._discharge_floor()),
            )

        # 3. Kein PV -> Abend- oder Morgenphase
        if not self.pv_is_active():
            reason = (
                "evening_discharge_phase"
                if self._is_evening_phase()
                else "no_pv_discharge_protection"
            )
            return _result("wait", "none", reason, data.min_discharge_power)

        # 4. Morgenphase / Tagesmodus Standard
        if not self.pv_day_mode_active():
            if data.pv_power < data.house_power:
                protection = data.house_power + data.discharge_buffer_power
                return _result(
                    "wait",
                    "none",
                    "pv_below_house_power",
                    max(protection, data.min_discharge_power),
                )
            return _result(
                "wait", "none", "morning_discharge_phase", data.min_discharge_power
            )

        # Fallback Tagesmodus
        return _result("wait", "none", "battery_target_reached", self._discharge_floor())

    # ------------------------------------------------------------------
    # Strategie: Netzdienlichkeit mit Ladefenster um den Sonnenhoechststand
    # ------------------------------------------------------------------

    def _solar_noon(self) -> datetime:
        if self.data.solar_noon is not None:
            return self.data.solar_noon
        return self.now.replace(hour=12, minute=30, second=0, microsecond=0)

    def _grid_friendly_recommendation(self) -> dict:
        """Strategie: Netzdienliche Ladung um den Sonnenhoechststand."""
        missing_kwh = self.missing_energy()
        if missing_kwh <= 0:
            return _result("wait", "none", "battery_target_reached", 0.0)

        if not self.pv_is_active():
            return _result(
                "wait", "none", "no_pv_discharge_protection", self.data.min_discharge_power
            )

        power_w = min(
            self.data.max_power, max(self.pv_surplus(), GRID_FRIENDLY_MIN_POWER_W)
        )
        hours_needed = missing_kwh / (power_w / 1000.0)
        charge_start = self._solar_noon() - timedelta(hours=hours_needed / 2.0)

        if self.now < charge_start:
            return _result("wait", "none", "grid_friendly_wait_for_dynamic_peak", 0.0)

        return _result(
            "charge", "pv", "grid_friendly_dynamic_peak_shaving", self.data.max_power
        )

    # ------------------------------------------------------------------
    # Strategie-Platzhalter
    # ------------------------------------------------------------------

    def _self_consumption_recommendation(self) -> dict:
        surplus = self.pv_surplus()
        return _result(
            "charge" if surplus > 0 else "wait",
            "pv",
            "strategy_not_implemented",
            surplus,
        )

    def _dynamic_prices_recommendation(self) -> dict:
        return _result("wait", "none", "strategy_not_implemented", 0.0)

    # ------------------------------------------------------------------
    # Dispatcher
    # ------------------------------------------------------------------

    def _apply_discharge_floor(self, result: dict) -> dict:
        """Zentraler Entladeschutz fuer alle Strategien."""
        result.setdefault("recommended_power_exact", result["recommended_power"])
        floor = self._discharge_floor()
        if result["recommended_power"] < floor:
            result["recommended_power"] = floor
        return result

    def _strategy_recommendation(self) -> dict:
        data = self.data

        if data.missing_sensors:
            return _result(
                "wait", "none", REASON_SENSORS_UNAVAILABLE, data.min_discharge_power
            )

        if data.soc <= data.min_soc:
            power = min(self.pv_surplus(), data.max_power)
            return _result("charge", "pv", "minimum_soc_protection", power)

        # Globaler Prognose-Check nur tagsueber: nachts ist die Rest-PV immer 0.
        if self.pv_is_active() and not self.can_reach_full():
            surplus = self.pv_surplus()
            return _result(
                "charge" if surplus > 0 else "wait",
                "pv",
                "forecast_insufficient_standard_charge",
                data.max_power if surplus > 0 else 0.0,
            )

        strategy = data.strategy
        if strategy == STRATEGY_EEG:
            return self._eeg_recommendation()
        if strategy == STRATEGY_GRID_FRIENDLY:
            return self._grid_friendly_recommendation()
        if strategy == STRATEGY_SELF_CONSUMPTION:
            return self._self_consumption_recommendation()
        if strategy == STRATEGY_DYNAMIC_PRICES:
            return self._dynamic_prices_recommendation()

        _LOGGER.warning(
            "Unbekannte Strategie '%s' – EEG wird als Fallback verwendet", strategy
        )
        return self._eeg_recommendation()

    def recommendation(self) -> dict:
        """Ladeempfehlung der konfigurierten Strategie inkl. Entladeschutz."""
        return self._apply_discharge_floor(self._strategy_recommendation())
