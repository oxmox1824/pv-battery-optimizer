import pytest

from conftest import const, settings


BASE = {
    const.CONF_MIN_SOC: 10.0,
    const.CONF_TARGET_SOC: 100.0,
    const.CONF_EVENING_TARGET_SOC: 85.0,
}


def test_live_keys_cover_dashboard_settings():
    assert settings.LIVE_KEYS == {
        const.CONF_STRATEGY,
        const.CONF_WRITE_TO_SENSOR,
        const.CONF_MIN_SOC,
        const.CONF_TARGET_SOC,
        const.CONF_EVENING_TARGET_SOC,
        const.CONF_EVENING_TARGET_HOURS,
        const.CONF_MIN_DISCHARGE_POWER,
    }


def test_number_rounded_to_step():
    setting = settings.number_setting(const.CONF_EVENING_TARGET_HOURS)
    assert settings.validate_number(setting, 1.3) == 1.5
    setting = settings.number_setting(const.CONF_MIN_DISCHARGE_POWER)
    assert settings.validate_number(setting, 2549) == 2500


@pytest.mark.parametrize(
    "key,value",
    [
        (const.CONF_MIN_SOC, -1),
        (const.CONF_TARGET_SOC, 101),
        (const.CONF_MIN_DISCHARGE_POWER, 7000),
        (const.CONF_MIN_SOC, "abc"),
    ],
)
def test_number_out_of_range(key, value):
    with pytest.raises(settings.SettingError):
        settings.validate_setting(BASE, key, value)


@pytest.mark.parametrize(
    "key,value",
    [
        (const.CONF_MIN_SOC, 90),            # ueber Abend-Ziel
        (const.CONF_TARGET_SOC, 80),         # unter Abend-Ziel
        (const.CONF_EVENING_TARGET_SOC, 10),  # nicht ueber Mindest-SOC
    ],
)
def test_soc_consistency(key, value):
    with pytest.raises(settings.SettingError):
        settings.validate_setting(BASE, key, value)


def test_valid_soc_change():
    assert settings.validate_setting(BASE, const.CONF_EVENING_TARGET_SOC, 90) == 90


def test_strategy_and_switch():
    assert settings.validate_setting(BASE, const.CONF_STRATEGY, const.STRATEGY_GRID_FRIENDLY)
    with pytest.raises(settings.SettingError):
        settings.validate_setting(BASE, const.CONF_STRATEGY, "unknown")
    assert settings.validate_setting(BASE, const.CONF_WRITE_TO_SENSOR, 1) is True


def test_current_value_defaults():
    assert settings.current_value({}, const.CONF_STRATEGY) == const.DEFAULT_STRATEGY
    assert settings.current_value({const.CONF_STRATEGY: "old"}, const.CONF_STRATEGY) == (
        const.DEFAULT_STRATEGY
    )
    assert settings.current_value({}, const.CONF_WRITE_TO_SENSOR) is False
    assert settings.current_value({}, const.CONF_MIN_SOC) == const.DEFAULT_MIN_SOC
    assert settings.current_value({const.CONF_MIN_SOC: "15"}, const.CONF_MIN_SOC) == 15.0


def test_options_with_uses_data_after_reconfigure():
    data = {"battery_soc": "sensor.soc", const.CONF_MIN_SOC: 10}
    assert settings.options_with(data, {}, const.CONF_MIN_SOC, 20) == {
        "battery_soc": "sensor.soc",
        const.CONF_MIN_SOC: 20,
    }
    options = {const.CONF_MIN_SOC: 10, const.CONF_STRATEGY: "x"}
    result = settings.options_with(data, options, const.CONF_MIN_SOC, 20)
    assert result == {const.CONF_MIN_SOC: 20, const.CONF_STRATEGY: "x"}
    assert options[const.CONF_MIN_SOC] == 10  # Original unveraendert


def test_only_live_changes():
    old = {"battery_soc": "sensor.a", const.CONF_MIN_SOC: 10}
    assert settings.only_live_changes(old, dict(old))
    assert settings.only_live_changes(old, {**old, const.CONF_MIN_SOC: 20})
    assert settings.only_live_changes(old, {**old, const.CONF_STRATEGY: "x"})
    assert not settings.only_live_changes(old, {**old, "battery_soc": "sensor.b"})
    assert not settings.only_live_changes(old, {**old, const.CONF_BATTERY_CAPACITY: 5})
