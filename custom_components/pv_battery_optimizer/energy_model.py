from datetime import datetime
import logging

from .const import (
    STRATEGY_DYNAMIC_PRICES,
    STRATEGY_EEG,
    STRATEGY_GRID_FRIENDLY,
    STRATEGY_SELF_CONSUMPTION,
)
from .sensor_reader import EnergyData

_LOGGER = logging.getLogger(__name__)

# PV gilt als aktiv ab dieser Schwelle in Watt
PV_ACTIVE_THRESHOLD_W = 200


class EnergyModel:
    """Berechnet Energiebedarf und Ladeempfehlungen."""

    def __init__(self, data: EnergyData) -> None:
        self.data = data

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
        abzüglich des geschätzten Hausverbrauchs für die verbleibende Zeit.
        """
        raw_remaining = self.data.pv_remaining
        hours_left = self.hours_until_sunset()
        if hours_left and hours_left > 0 and hasattr(self.data, "estimated_house_power_remaining"):
            house_consumption_kwh = (self.data.estimated_house_power_remaining * hours_left) / 1000.0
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
        delta = (self.data.sunset_time - datetime.now()).total_seconds()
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
        True wenn Sonnenuntergang vorbei ist und wir noch vor Mitternacht sind
        (Stunde >= 12 ohne PV -> Abend/Nacht nach Sonnenuntergang).
        Ab Mitternacht (Stunde < 12) gilt wieder Morgenphase.
        """
        if self.pv_is_active():
            return False
        return datetime.now().hour >= 12

    # ------------------------------------------------------------------
    # Strategie: EEG-Verguetung optimieren
    # ------------------------------------------------------------------

    def _eeg_safe_power(self) -> float:
        """Mindestleistung zum Schutz der Entladefaehigkeit."""
        return self.data.min_discharge_power

    def _eeg_floor(self) -> float:
        """
        Floor fuer den Tagesmodus.
        Mit PV-Ueberschuss laed die Batterie – kein Entladeschutz noetig.
        Ohne PV-Ueberschuss muss der Wechselrichter entladen koennen.
        """
        if self.pv_surplus() > 0:
            return 0.0
        return self.data.min_discharge_power

    def _round_power(self, power: float, exact_power: float = 0.0) -> float:
        """
        Rundet auf 500-W-Schritte, stellt aber sicher, dass berechnete 
        Mindestleistungen nicht unter den Schwellenwert durchs Raster fallen.
        """
        step = 500.0
        rounded = round(power / step) * step
        
        if exact_power > rounded and exact_power <= rounded + 250:
            rounded = round((rounded + step) / step) * step

        clamped = max(0.0, min(self.data.max_power, rounded))
        floor = self._eeg_floor()
        if floor > 0 and clamped < floor:
            return floor
        return clamped

    def _eeg_recommendation(self) -> dict:
        result = self._eeg_recommendation_raw()
        exact = result["recommended_power"]
        result["recommended_power_exact"] = exact
        result["recommended_power"] = self._round_power(exact, exact_power=exact)
        return result

    def _eeg_recommendation_raw(self) -> dict:
        hours_left = self.hours_until_sunset()

        # 0. Negativer Boersenpreis: laden bis evening_target_soc
        if self.data.price is not None and self.data.price < 0:
            if self.data.soc >= self.data.evening_target_soc:
                return {
                    "action": "wait",
                    "source": "none",
                    "reason": "battery_target_reached",
                    "recommended_power": self._eeg_floor(),
                    "should_charge_from_grid": False,
                }
            return {
                "action": "charge",
                "source": "pv",
                "reason": "negative_price_max_charge",
                "recommended_power": min(self.pv_surplus(), self.data.max_power),
                "should_charge_from_grid": False,
            }

        # Sunset unbekannt
        if hours_left is None:
            return {
                "action": "wait",
                "source": "none",
                "reason": "sunset_unknown",
                "recommended_power": self._eeg_safe_power(),
                "should_charge_from_grid": False,
            }

        # 1. ABENDPLANUNG VORAB PRIORISIEREN
        if hours_left <= self.data.evening_target_hours:
            if self.data.soc >= self.data.target_soc:
                return {
                    "action": "wait",
                    "source": "none",
                    "reason": "battery_target_reached",
                    "recommended_power": self._eeg_floor(),
                    "should_charge_from_grid": False,
                }
            
            return {
                "action": "charge",
                "source": "pv",
                "reason": "evening_final_charge_to_full",
                "recommended_power": max(self.data.max_power, self.pv_surplus()),
                "should_charge_from_grid": False,
            }

        # 2. VOR DEM ABENDFENSTER: Planung auf das Abendziel (evening_target_soc)
        if self.data.soc < self.data.evening_target_soc and self.pv_is_active():
            missing_percent = self.data.evening_target_soc - self.data.soc
            missing_kwh = (
                missing_percent / 100
                * self.data.battery_capacity
                / (self.data.charge_efficiency / 100)
            )
            time_to_window = max(0.25, hours_left - self.data.evening_target_hours)
            charge_power = (missing_kwh * 1000) / time_to_window
            
            return {
                "action": "charge",
                "source": "pv",
                "reason": "evening_target_charge",
                "recommended_power": max(charge_power, self._eeg_floor()),
                "should_charge_from_grid": False,
            }

        # 3. Kein PV -> Abend- oder Morgenphase
        if not self.pv_is_active():
            if self._is_evening_phase():
                return {
                    "action": "wait",
                    "source": "none",
                    "reason": "evening_discharge_phase",
                    "recommended_power": self._eeg_safe_power(),
                    "should_charge_from_grid": False,
                }
            return {
                "action": "wait",
                "source": "none",
                "reason": "no_pv_discharge_protection",
                "recommended_power": self._eeg_safe_power(),
                "should_charge_from_grid": False,
            }

        # 4. Morgenphase / Tagesmodus Standard
        if not self.pv_day_mode_active():
            if self.data.pv_power < self.data.house_power:
                protection = self.data.house_power + self.data.discharge_buffer_power
                return {
                    "action": "wait",
                    "source": "none",
                    "reason": "pv_below_house_power",
                    "recommended_power": max(protection, self._eeg_safe_power()),
                    "should_charge_from_grid": False,
                }
            return {
                "action": "wait",
                "source": "none",
                "reason": "morning_discharge_phase",
                "recommended_power": self._eeg_safe_power(),
                "should_charge_from_grid": False,
            }

        # Fallback Tagesmodus
        return {
            "action": "wait",
            "source": "none",
            "reason": "battery_target_reached",
            "recommended_power": self._eeg_floor(),
            "should_charge_from_grid": False,
        }

    # ------------------------------------------------------------------
    # Strategie: Netzdienlichkeit (Grid-Friendly) mit dynamischem Peak
    # ------------------------------------------------------------------

    def _grid_friendly_recommendation(self) -> dict:
        """Strategie: Netzdienliche Ladung mit dynamischer Peak-Ermittlung."""
        now = datetime.now()
        current_decimal_hour = now.hour + (now.minute / 60.0)

        missing_kwh = self.missing_energy()
        if missing_kwh <= 0:
            return {
                "action": "wait",
                "source": "none",
                "reason": "battery_target_reached",
                "recommended_power": 0.0,
                "should_charge_from_grid": False,
            }

        max_power_kw = max(1.0, self.data.max_power / 1000.0)
        hours_needed = missing_kwh / max_power_kw

        peak_center_hour = 12.5  # 12:30 Uhr
        half_window = hours_needed / 2.0

        charge_start_hour = peak_center_hour - half_window

        if current_decimal_hour < charge_start_hour:
            return {
                "action": "wait",
                "source": "none",
                "reason": "grid_friendly_wait_for_dynamic_peak",
                "recommended_power": 0.0,
                "should_charge_from_grid": False,
            }

        return {
            "action": "charge",
            "source": "pv",
            "reason": "grid_friendly_dynamic_peak_shaving",
            "recommended_power": self.data.max_power,
            "should_charge_from_grid": False,
        }

    # ------------------------------------------------------------------
    # Strategie-Platzhalter
    # ------------------------------------------------------------------

    def _self_consumption_recommendation(self) -> dict:
        surplus = self.pv_surplus()
        return {
            "action": "charge" if surplus > 0 else "wait",
            "source": "pv",
            "reason": "strategy_not_implemented",
            "recommended_power": surplus,
            "should_charge_from_grid": False,
        }

    def _dynamic_prices_recommendation(self) -> dict:
        return {
            "action": "wait",
            "source": "none",
            "reason": "strategy_not_implemented",
            "recommended_power": 0.0,
            "should_charge_from_grid": False,
        }

    # ------------------------------------------------------------------
    # Dispatcher (mit globalem Prognose-Check)
    # ------------------------------------------------------------------

    def recommendation(self) -> dict:
        """Ladeempfehlung der konfigurierten Strategie."""
        
        if self.data.soc <= self.data.min_soc:
            power = min(self.pv_surplus(), self.data.max_power)
            return {
                "action": "charge",
                "source": "pv",
                "reason": "minimum_soc_protection",
                "recommended_power": max(power, self._eeg_floor()),
                "should_charge_from_grid": False,
            }

        # 2. GLOBALER PROGNOSE-CHECK FÜR ALLE OPTIMIERUNGS-STRATEGIEN:
        if not self.can_reach_full():
            surplus = self.pv_surplus()
            return {
                "action": "charge" if surplus > 0 else "wait",
                "source": "pv",
                "reason": "forecast_insufficient_standard_charge",
                "recommended_power": self.data.max_power if surplus > 0 else self._eeg_floor(),
                "should_charge_from_grid": False,
            }

        strategy = self.data.strategy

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