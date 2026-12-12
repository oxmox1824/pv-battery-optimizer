"""Datenmodelle ohne Home-Assistant-Abhaengigkeit (dadurch testbar)."""

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class PriceSlot:
    """Ein Preisintervall der Boerse (z. B. eine Viertelstunde)."""

    start: datetime
    end: datetime
    value: float


@dataclass(frozen=True)
class ForecastInterval:
    """Erwartete PV-Energie in Wh fuer das Intervall [start, end)."""

    start: datetime
    end: datetime
    wh: float


@dataclass
class EnergyData:
    """Alle Eingangswerte fuer eine Berechnung."""

    soc: float
    pv_power: float
    pv_remaining: float
    house_power: float
    price: float | None
    max_power: float
    battery_capacity: float
    min_soc: float
    target_soc: float
    charge_efficiency: float
    discharge_efficiency: float
    strategy: str
    min_discharge_power: float
    evening_target_soc: float
    evening_target_hours: float
    pv_day_factor: float
    discharge_buffer_power: float
    sunset_time: datetime | None
    # Aktuelle Zeit (zeitzonenbehaftet, HA-Zeitzone)
    now: datetime
    estimated_house_power_remaining: float = 0.0
    # Heutiger Sonnenhoechststand
    solar_noon: datetime | None = None
    # Pflicht-Sensoren, die gerade keinen gueltigen Wert liefern
    missing_sensors: list[str] = field(default_factory=list)
    # Boersenpreise heute und morgen
    price_slots: list[PriceSlot] = field(default_factory=list)
    # Stuendliche PV-Prognose (alle Dachflaechen zusammen)
    pv_forecast: list[ForecastInterval] = field(default_factory=list)
    # Solarspitzengesetz: keine Verguetung bei negativen Preisen
    solar_peak_rules: bool = False
