from homeassistant import config_entries
from homeassistant.helpers import selector
import voluptuous as vol

from .const import (
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_SOC,
    CONF_CHARGE_EFFICIENCY,
    CONF_COMMISSIONING_DATE,
    CONF_DISCHARGE_BUFFER_POWER,
    CONF_DISCHARGE_EFFICIENCY,
    CONF_EVENING_TARGET_HOURS,
    CONF_EVENING_TARGET_SOC,
    CONF_FEED_IN_TARIFF,
    CONF_GRID_PRICE,
    CONF_HOUSE_POWER,
    CONF_LANGUAGE,
    CONF_MIN_DISCHARGE_POWER,
    CONF_MIN_SOC,
    CONF_NORDPOOL,
    CONF_POWER_LIMIT,
    CONF_PV_DAY_FACTOR,
    CONF_PV_POWER,
    CONF_PV_REMAINING,
    CONF_STRATEGY,
    CONF_TARGET_SOC,
    CONF_TARIFF_TYPE,
    CONF_WRITE_TO_SENSOR,
    DEFAULT_BATTERY_CAPACITY,
    DEFAULT_CHARGE_EFFICIENCY,
    DEFAULT_DISCHARGE_BUFFER_POWER,
    DEFAULT_DISCHARGE_EFFICIENCY,
    DEFAULT_EVENING_TARGET_HOURS,
    DEFAULT_EVENING_TARGET_SOC,
    DEFAULT_LANGUAGE,
    DEFAULT_MIN_DISCHARGE_POWER,
    DEFAULT_MIN_SOC,
    DEFAULT_PV_DAY_FACTOR,
    DEFAULT_STRATEGY,
    DEFAULT_TARGET_SOC,
    DEFAULT_TARIFF_TYPE,
    DEFAULT_WRITE_TO_SENSOR,
    DOMAIN,
    STRATEGY_DYNAMIC_PRICES,
    STRATEGY_EEG,
    STRATEGY_GRID_FRIENDLY,
    STRATEGY_SELF_CONSUMPTION,
    TARIFF_DYNAMIC,
    TARIFF_FIXED,
)

_OPTIONAL_PLANT_KEYS = (CONF_COMMISSIONING_DATE, CONF_GRID_PRICE, CONF_FEED_IN_TARIFF)


# ── Schema-Factories (eine pro Schritt) ──────────────────────────────────────

def _schema_step1(defaults: dict) -> vol.Schema:
    """Schritt 1: Sprache, Strategie und alle Sensor-Zuordnungen."""
    return vol.Schema(
        {
            vol.Required(
                CONF_LANGUAGE,
                default=defaults.get(CONF_LANGUAGE, DEFAULT_LANGUAGE),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": "de", "label": "Deutsch"},
                        {"value": "en", "label": "English"},
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(
                CONF_STRATEGY,
                default=defaults.get(CONF_STRATEGY, DEFAULT_STRATEGY),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": STRATEGY_EEG,
                         "label": "EEG-Vergütung optimieren"},
                        {"value": STRATEGY_SELF_CONSUMPTION,
                         "label": "Eigenverbrauch maximieren"},
                        {"value": STRATEGY_DYNAMIC_PRICES,
                         "label": "Dynamische Preise nutzen"},
                        {"value": STRATEGY_GRID_FRIENDLY,
                         "label": "Netzdienliches Verhalten"},
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(
                CONF_BATTERY_SOC,
                default=defaults.get(CONF_BATTERY_SOC),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Required(
                CONF_HOUSE_POWER,
                default=defaults.get(CONF_HOUSE_POWER),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Required(
                CONF_NORDPOOL,
                default=defaults.get(CONF_NORDPOOL),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Required(
                CONF_POWER_LIMIT,
                default=defaults.get(CONF_POWER_LIMIT),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="number")
            ),
            vol.Required(
                CONF_PV_POWER,
                default=defaults.get(CONF_PV_POWER),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Required(
                CONF_PV_REMAINING,
                default=defaults.get(CONF_PV_REMAINING, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", multiple=True)
            ),
            vol.Required(
                CONF_WRITE_TO_SENSOR,
                default=defaults.get(CONF_WRITE_TO_SENSOR, DEFAULT_WRITE_TO_SENSOR),
            ): selector.BooleanSelector(),
        }
    )


def _schema_step2(defaults: dict) -> vol.Schema:
    """Schritt 2: Batterie-Parameter."""
    return vol.Schema(
        {
            vol.Required(
                CONF_BATTERY_CAPACITY,
                default=defaults.get(CONF_BATTERY_CAPACITY, DEFAULT_BATTERY_CAPACITY),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=100, step=0.1,
                    unit_of_measurement="kWh",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_MIN_SOC,
                default=defaults.get(CONF_MIN_SOC, DEFAULT_MIN_SOC),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=100, step=1,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_TARGET_SOC,
                default=defaults.get(CONF_TARGET_SOC, DEFAULT_TARGET_SOC),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=50, max=100, step=1,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_CHARGE_EFFICIENCY,
                default=defaults.get(CONF_CHARGE_EFFICIENCY, DEFAULT_CHARGE_EFFICIENCY),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=50, max=100, step=1,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_DISCHARGE_EFFICIENCY,
                default=defaults.get(CONF_DISCHARGE_EFFICIENCY, DEFAULT_DISCHARGE_EFFICIENCY),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=50, max=100, step=1,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
        }
    )


def _schema_step3(defaults: dict) -> vol.Schema:
    """Schritt 3: Strategie-Parameter."""
    return vol.Schema(
        {
            vol.Required(
                CONF_MIN_DISCHARGE_POWER,
                default=defaults.get(CONF_MIN_DISCHARGE_POWER, DEFAULT_MIN_DISCHARGE_POWER),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=6000, step=100,
                    unit_of_measurement="W",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_EVENING_TARGET_SOC,
                default=defaults.get(CONF_EVENING_TARGET_SOC, DEFAULT_EVENING_TARGET_SOC),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=50, max=100, step=1,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_EVENING_TARGET_HOURS,
                default=defaults.get(CONF_EVENING_TARGET_HOURS, DEFAULT_EVENING_TARGET_HOURS),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0.5, max=6.0, step=0.5,
                    unit_of_measurement="h",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_PV_DAY_FACTOR,
                default=defaults.get(CONF_PV_DAY_FACTOR, DEFAULT_PV_DAY_FACTOR),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1.0, max=5.0, step=0.1,
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_DISCHARGE_BUFFER_POWER,
                default=defaults.get(CONF_DISCHARGE_BUFFER_POWER, DEFAULT_DISCHARGE_BUFFER_POWER),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=3000, step=100,
                    unit_of_measurement="W",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
        }
    )


def _optional(key: str, defaults: dict) -> vol.Optional:
    """Optionales Feld, das einen vorhandenen Wert vorschlaegt."""
    value = defaults.get(key)
    if value in (None, ""):
        return vol.Optional(key)
    return vol.Optional(key, description={"suggested_value": value})


def _price_selector() -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=0, max=100, step=0.01,
            unit_of_measurement="ct/kWh",
            mode=selector.NumberSelectorMode.BOX,
        )
    )


def _schema_step4(defaults: dict) -> vol.Schema:
    """Schritt 4: Anlage & Tarif."""
    return vol.Schema(
        {
            _optional(CONF_COMMISSIONING_DATE, defaults): selector.DateSelector(),
            vol.Required(
                CONF_TARIFF_TYPE,
                default=defaults.get(CONF_TARIFF_TYPE, DEFAULT_TARIFF_TYPE),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[TARIFF_FIXED, TARIFF_DYNAMIC],
                    translation_key="tariff_type",
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            _optional(CONF_GRID_PRICE, defaults): _price_selector(),
            _optional(CONF_FEED_IN_TARIFF, defaults): _price_selector(),
        }
    )


def _merge_plant_input(data: dict, user_input: dict) -> None:
    """Uebernimmt Schritt 4; geleerte optionale Felder werden entfernt."""
    for key in _OPTIONAL_PLANT_KEYS:
        if key not in user_input:
            data.pop(key, None)
    data.update(user_input)


# ── Ersteinrichtungs-Flow ─────────────────────────────────────────────────────

class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Vierstufiger Konfigurationsablauf."""

    VERSION = 2

    def __init__(self) -> None:
        self._data: dict = {}

    async def async_step_user(self, user_input=None):
        """Schritt 1: Sensoren & Strategie."""
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_battery()

        return self.async_show_form(
            step_id="user",
            data_schema=_schema_step1(self._data),
        )

    async def async_step_battery(self, user_input=None):
        """Schritt 2: Batterie-Parameter."""
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_strategy()

        return self.async_show_form(
            step_id="battery",
            data_schema=_schema_step2(self._data),
        )

    async def async_step_strategy(self, user_input=None):
        """Schritt 3: Strategie-Parameter."""
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_plant()

        return self.async_show_form(
            step_id="strategy",
            data_schema=_schema_step3(self._data),
        )

    async def async_step_plant(self, user_input=None):
        """Schritt 4: Anlage & Tarif – Entry anlegen."""
        if user_input is not None:
            _merge_plant_input(self._data, user_input)
            return self.async_create_entry(
                title="PV Battery Optimizer",
                data=self._data,
            )

        return self.async_show_form(
            step_id="plant",
            data_schema=_schema_step4(self._data),
        )

    async def async_step_reconfigure(self, user_input=None):
        """Neukonfiguration Schritt 1."""
        if user_input is None:
            entry = self._get_reconfigure_entry()
            self._data = {**entry.data, **entry.options}

        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_reconfigure_battery()

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_schema_step1(self._data),
        )

    async def async_step_reconfigure_battery(self, user_input=None):
        """Neukonfiguration Schritt 2."""
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_reconfigure_strategy()

        return self.async_show_form(
            step_id="reconfigure_battery",
            data_schema=_schema_step2(self._data),
        )

    async def async_step_reconfigure_strategy(self, user_input=None):
        """Neukonfiguration Schritt 3."""
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_reconfigure_plant()

        return self.async_show_form(
            step_id="reconfigure_strategy",
            data_schema=_schema_step3(self._data),
        )

    async def async_step_reconfigure_plant(self, user_input=None):
        """Neukonfiguration Schritt 4 – Entry aktualisieren."""
        if user_input is not None:
            _merge_plant_input(self._data, user_input)
            return self.async_update_reload_and_abort(
                self._get_reconfigure_entry(),
                data=self._data,
                options={},
                reason="reconfigure_successful",
            )

        return self.async_show_form(
            step_id="reconfigure_plant",
            data_schema=_schema_step4(self._data),
        )

    @staticmethod
    def async_get_options_flow(config_entry):
        return OptionsFlow()


# ── Options-Flow ──────────────────────────────────────────────────────────────

class OptionsFlow(config_entries.OptionsFlow):
    """Vierstufiger Options-Flow."""

    def __init__(self) -> None:
        self._data: dict = {}

    def _defaults(self) -> dict:
        return {
            **self.config_entry.data,
            **self.config_entry.options,
        }

    async def async_step_init(self, user_input=None):
        """Schritt 1: Sensoren & Strategie."""
        if user_input is None:
            self._data = self._defaults()

        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_battery()

        return self.async_show_form(
            step_id="init",
            data_schema=_schema_step1(self._data),
        )

    async def async_step_battery(self, user_input=None):
        """Schritt 2: Batterie-Parameter."""
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_strategy()

        return self.async_show_form(
            step_id="battery",
            data_schema=_schema_step2(self._data),
        )

    async def async_step_strategy(self, user_input=None):
        """Schritt 3: Strategie-Parameter."""
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_plant()

        return self.async_show_form(
            step_id="strategy",
            data_schema=_schema_step3(self._data),
        )

    async def async_step_plant(self, user_input=None):
        """Schritt 4: Anlage & Tarif – speichern."""
        if user_input is not None:
            _merge_plant_input(self._data, user_input)
            return self.async_create_entry(title="", data=self._data)

        return self.async_show_form(
            step_id="plant",
            data_schema=_schema_step4(self._data),
        )
