from datetime import datetime, timedelta, timezone

import pytest

from conftest import const, energy_model, models

TZ = timezone(timedelta(hours=1))
DAY = datetime(2026, 6, 15, tzinfo=TZ)


def at(hour: float) -> datetime:
    return DAY + timedelta(hours=hour)


def make_data(**overrides) -> models.EnergyData:
    values = dict(
        soc=50.0,
        pv_power=4000.0,
        pv_remaining=30.0,
        house_power=500.0,
        price=10.0,
        max_power=6000.0,
        battery_capacity=10.0,
        min_soc=10.0,
        target_soc=100.0,
        charge_efficiency=100.0,
        discharge_efficiency=100.0,
        strategy=const.STRATEGY_EEG,
        min_discharge_power=3000.0,
        evening_target_soc=85.0,
        evening_target_hours=2.0,
        pv_day_factor=1.5,
        discharge_buffer_power=500.0,
        sunset_time=at(21),
        now=at(9),
        estimated_house_power_remaining=500.0,
        solar_noon=at(13.5),
    )
    values.update(overrides)
    return models.EnergyData(**values)


def recommend(**overrides) -> dict:
    return energy_model.EnergyModel(make_data(**overrides)).recommendation()


def hourly_forecast(wh_per_hour: float, start: float = 6, end: float = 21):
    return [
        models.ForecastInterval(at(h), at(h + 1), wh_per_hour)
        for h in range(int(start), int(end))
    ]


def negative_slots(start: float, end: float, value: float = -1.0):
    slots = []
    t = start
    while t < end:
        slots.append(models.PriceSlot(at(t), at(t + 0.25), value))
        t += 0.25
    return slots


# ---------------------------------------------------------------- P1-Fehler


@pytest.mark.parametrize(
    "strategy",
    [
        const.STRATEGY_EEG,
        const.STRATEGY_GRID_FRIENDLY,
        const.STRATEGY_SELF_CONSUMPTION,
        const.STRATEGY_DYNAMIC_PRICES,
    ],
)
def test_discharge_floor_for_all_strategies_without_surplus(strategy):
    # Abends, Akku voll, keine PV: Entladung muss moeglich bleiben.
    result = recommend(
        strategy=strategy,
        soc=100.0,
        pv_power=0.0,
        house_power=800.0,
        pv_remaining=0.0,
        now=at(22),
        sunset_time=at(21 + 24),
    )
    assert result["recommended_power"] >= 3000.0


def test_forecast_check_not_used_at_night():
    result = recommend(
        soc=60.0, pv_power=0.0, pv_remaining=0.0, now=at(22), sunset_time=at(45)
    )
    assert result["reason"] == "evening_discharge_phase"
    assert result["recommended_power"] == 3000.0


def test_forecast_check_used_during_day():
    result = recommend(soc=30.0, pv_remaining=1.0, now=at(11))
    assert result["reason"] == "forecast_insufficient_standard_charge"
    assert result["recommended_power"] == 6000.0


def test_missing_sensors_give_safe_value():
    result = recommend(missing_sensors=["soc"], soc=0.0)
    assert result["reason"] == const.REASON_SENSORS_UNAVAILABLE
    assert result["recommended_power"] == 3000.0


def test_grid_friendly_window_centred_on_solar_noon():
    # 50 % von 10 kWh = 5 kWh bei 5 kW Ueberschuss -> 1 h, Fenster ab 13:00
    common = dict(
        strategy=const.STRATEGY_GRID_FRIENDLY,
        pv_power=5500.0,
        house_power=500.0,
        solar_noon=at(13.5),
    )
    before = recommend(now=at(12.9), **common)
    inside = recommend(now=at(13.05), **common)
    assert before["reason"] == "grid_friendly_wait_for_dynamic_peak"
    assert before["recommended_power"] == 0.0  # PV-Ueberschuss deckt das Haus
    assert inside["reason"] == "grid_friendly_dynamic_peak_shaving"


def test_grid_friendly_without_pv_protects_discharge():
    result = recommend(
        strategy=const.STRATEGY_GRID_FRIENDLY, pv_power=0.0, now=at(6)
    )
    assert result["recommended_power"] == 3000.0


def test_round_power_rounds_up_to_steps():
    model = energy_model.EnergyModel(make_data())
    assert model._round_power(1100) == 1500
    assert model._round_power(1500) == 1500
    assert model._round_power(9000) == 6000


# ---------------------------------------------------------- Solarspitzen


def test_hold_before_negative_prices():
    # 12-15 Uhr negativ, 4 kWh/h PV, 0,5 kW Haus -> 3,5 kWh/h * 3 h = 10,5 kWh
    # * 0,8 = 8,4 kWh = 84 % -> geplanter SOC 16 %
    data = dict(
        solar_peak_rules=True,
        price_slots=negative_slots(12, 15),
        pv_forecast=hourly_forecast(4000),
        soc=50.0,
        now=at(9),
    )
    model = energy_model.EnergyModel(make_data(**data))
    plan = model.negative_price_plan()
    assert plan is not None
    assert plan.window_start == at(12)
    assert plan.soc_cap == pytest.approx(16.0)
    result = model.recommendation()
    assert result["reason"] == "solar_peak_hold_for_negative_prices"
    assert result["recommended_power"] == 0.0


def test_charge_up_to_planned_soc_before_window():
    # Nur 1 h negativ -> Reserve 28 %, geplanter SOC 72 %
    result = recommend(
        solar_peak_rules=True,
        price_slots=negative_slots(12, 13),
        pv_forecast=hourly_forecast(4000),
        soc=50.0,
        now=at(9),
    )
    assert result["reason"] == "solar_peak_charge_until_negative"
    # 2,2 kWh in 3 h -> 733 W, aufgerundet auf 1000 W
    assert result["recommended_power"] == 1000.0


def test_charge_to_full_during_negative_price():
    result = recommend(solar_peak_rules=True, price=-0.5, soc=90.0, now=at(13))
    assert result["reason"] == "negative_price_max_charge"
    assert result["recommended_power"] == 6000.0


def test_without_rules_negative_price_stops_at_evening_target():
    result = recommend(solar_peak_rules=False, price=-0.5, soc=90.0, now=at(13))
    assert result["reason"] == "battery_target_reached"


def test_without_rules_no_hold():
    result = recommend(
        solar_peak_rules=False,
        price_slots=negative_slots(12, 15),
        pv_forecast=hourly_forecast(4000),
        soc=50.0,
        now=at(9),
    )
    assert result["reason"] == "evening_target_charge"


def test_without_hourly_forecast_no_hold():
    result = recommend(
        solar_peak_rules=True,
        price_slots=negative_slots(12, 15),
        pv_forecast=[],
        soc=50.0,
        now=at(9),
    )
    assert result["reason"] == "evening_target_charge"


def test_next_negative_price_start():
    model = energy_model.EnergyModel(
        make_data(price_slots=negative_slots(12, 13) + negative_slots(36, 37))
    )
    assert model.next_negative_price_start() == at(12)
    model = energy_model.EnergyModel(
        make_data(price_slots=negative_slots(12, 13) + negative_slots(36, 37), now=at(14))
    )
    assert model.next_negative_price_start() == at(36)
