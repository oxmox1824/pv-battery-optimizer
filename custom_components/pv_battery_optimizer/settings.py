"""Einstellungen, die als Entitaeten im Dashboard aenderbar sind.

Ohne Home-Assistant-Abhaengigkeit, damit die Logik testbar bleibt.

Eine Quelle der Wahrheit: die Optionen des Config-Entries. Die Entitaeten
lesen ihren Wert aus der Konfiguration des Coordinators und schreiben
Aenderungen in die Entry-Optionen zurueck. Dadurch zeigt der Options-Flow
immer dieselben Werte wie das Dashboard, und die Werte ueberstehen Neustarts.
"""

from dataclasses import dataclass

from .const import (
    CONF_EVENING_TARGET_HOURS,
    CONF_EVENING_TARGET_SOC,
    CONF_MIN_DISCHARGE_POWER,
    CONF_MIN_SOC,
    CONF_STRATEGY,
    CONF_TARGET_SOC,
    CONF_WRITE_TO_SENSOR,
    DEFAULT_EVENING_TARGET_HOURS,
    DEFAULT_EVENING_TARGET_SOC,
    DEFAULT_MIN_DISCHARGE_POWER,
    DEFAULT_MIN_SOC,
    DEFAULT_STRATEGY,
    DEFAULT_TARGET_SOC,
    DEFAULT_WRITE_TO_SENSOR,
    STRATEGY_DYNAMIC_PRICES,
    STRATEGY_EEG,
    STRATEGY_GRID_FRIENDLY,
    STRATEGY_SELF_CONSUMPTION,
)

STRATEGY_OPTIONS = [
    STRATEGY_EEG,
    STRATEGY_SELF_CONSUMPTION,
    STRATEGY_DYNAMIC_PRICES,
    STRATEGY_GRID_FRIENDLY,
]


@dataclass(frozen=True)
class NumberSetting:
    """Beschreibt eine Zahl-Einstellung (Grenzen wie im Options-Flow)."""

    key: str
    default: float
    min_value: float
    max_value: float
    step: float
    unit: str
    slider: bool = True
    icon: str | None = None


NUMBER_SETTINGS: tuple[NumberSetting, ...] = (
    NumberSetting(CONF_MIN_SOC, DEFAULT_MIN_SOC, 0, 100, 1, "%",
                  icon="mdi:battery-lock"),
    NumberSetting(CONF_TARGET_SOC, DEFAULT_TARGET_SOC, 50, 100, 1, "%",
                  icon="mdi:battery-charging-100"),
    NumberSetting(CONF_EVENING_TARGET_SOC, DEFAULT_EVENING_TARGET_SOC, 50, 100, 1, "%",
                  icon="mdi:weather-sunset-down"),
    NumberSetting(CONF_EVENING_TARGET_HOURS, DEFAULT_EVENING_TARGET_HOURS, 0.5, 6.0, 0.5, "h",
                  icon="mdi:clock-end"),
    NumberSetting(CONF_MIN_DISCHARGE_POWER, DEFAULT_MIN_DISCHARGE_POWER, 0, 6000, 100, "W",
                  slider=False, icon="mdi:home-battery"),
)

SELECT_DEFAULTS = {CONF_STRATEGY: DEFAULT_STRATEGY}
SWITCH_DEFAULTS = {CONF_WRITE_TO_SENSOR: DEFAULT_WRITE_TO_SENSOR}

# Alle Schluessel, die ohne Neuladen der Integration geaendert werden koennen
LIVE_KEYS: frozenset[str] = frozenset(
    {s.key for s in NUMBER_SETTINGS} | set(SELECT_DEFAULTS) | set(SWITCH_DEFAULTS)
)


class SettingError(ValueError):
    """Ungueltiger Wert fuer eine Einstellung."""


def number_setting(key: str) -> NumberSetting:
    for setting in NUMBER_SETTINGS:
        if setting.key == key:
            return setting
    raise KeyError(key)


def validate_number(setting: NumberSetting, value: float) -> float:
    """Prueft die Grenzen und rundet auf die Schrittweite."""
    try:
        value = float(value)
    except (TypeError, ValueError) as err:
        raise SettingError(f"{setting.key}: keine Zahl") from err
    if not setting.min_value <= value <= setting.max_value:
        raise SettingError(
            f"{setting.key}: {value} ausserhalb {setting.min_value}–{setting.max_value}"
        )
    steps = round((value - setting.min_value) / setting.step)
    return round(setting.min_value + steps * setting.step, 4)


def validate_setting(config: dict, key: str, value):
    """Validiert einen neuen Wert im Zusammenhang mit der uebrigen Konfiguration."""
    if key in SELECT_DEFAULTS:
        if value not in STRATEGY_OPTIONS:
            raise SettingError(f"{key}: unbekannte Strategie {value!r}")
        return value
    if key in SWITCH_DEFAULTS:
        return bool(value)

    value = validate_number(number_setting(key), value)
    new = {**config, key: value}
    min_soc = float(new.get(CONF_MIN_SOC, DEFAULT_MIN_SOC))
    target_soc = float(new.get(CONF_TARGET_SOC, DEFAULT_TARGET_SOC))
    evening = float(new.get(CONF_EVENING_TARGET_SOC, DEFAULT_EVENING_TARGET_SOC))
    if min_soc >= target_soc:
        raise SettingError("Mindest-SOC muss kleiner als der Ziel-SOC sein")
    if evening > target_soc:
        raise SettingError("Abend-Ziel-SOC darf nicht über dem Ziel-SOC liegen")
    if evening <= min_soc:
        raise SettingError("Abend-Ziel-SOC muss größer als der Mindest-SOC sein")
    return value


def current_value(config: dict, key: str):
    """Aktueller Wert einer Einstellung (mit Standardwert)."""
    if key in SELECT_DEFAULTS:
        value = config.get(key, SELECT_DEFAULTS[key])
        return value if value in STRATEGY_OPTIONS else SELECT_DEFAULTS[key]
    if key in SWITCH_DEFAULTS:
        return bool(config.get(key, SWITCH_DEFAULTS[key]))
    try:
        return float(config.get(key, number_setting(key).default))
    except (TypeError, ValueError):
        return number_setting(key).default


def options_with(data: dict, options: dict, key: str, value) -> dict:
    """Neue Entry-Optionen mit geaendertem Wert.

    Nach einer Neukonfiguration sind die Optionen leer; dann werden die
    Entry-Daten als Grundlage genommen, damit der Options-Flow vollstaendig
    bleibt (Optionen ueberschreiben Daten beim Zusammenfuehren).
    """
    base = dict(options) if options else dict(data)
    base[key] = value
    return base


def only_live_changes(old: dict, new: dict) -> bool:
    """True, wenn sich zwischen zwei Konfigurationen nur Live-Werte unterscheiden."""
    keys = set(old) | set(new)
    changed = {k for k in keys if old.get(k) != new.get(k)}
    return changed <= LIVE_KEYS
