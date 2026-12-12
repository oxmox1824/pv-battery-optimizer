"""Tests fuer die Umrechnung der stuendlichen Prognose (benoetigt homeassistant)."""

from datetime import datetime
import importlib

import pytest

pytest.importorskip("homeassistant")

from conftest import PACKAGE  # noqa: E402

forecast = importlib.import_module(f"{PACKAGE}.forecast")


def test_forecast_solar_keys_are_period_end():
    intervals = forecast.intervals_from_wh_hours(
        {
            "2026-06-15T05:12:00+02:00": 0,
            "2026-06-15T06:00:00+02:00": 120,
            "2026-06-15T07:00:00+02:00": 600,
        },
        keyed_by_period_end=True,
    )
    def t(value):
        return datetime.fromisoformat(value)

    assert [(i.start, i.end, i.wh) for i in intervals] == [
        (t("2026-06-15T04:12:00+02:00"), t("2026-06-15T05:12:00+02:00"), 0.0),
        (t("2026-06-15T05:12:00+02:00"), t("2026-06-15T06:00:00+02:00"), 120.0),
        (t("2026-06-15T06:00:00+02:00"), t("2026-06-15T07:00:00+02:00"), 600.0),
    ]


def test_other_providers_keys_are_period_start():
    intervals = forecast.intervals_from_wh_hours(
        {"2026-06-15T06:00:00+02:00": 500}, keyed_by_period_end=False
    )
    assert intervals[0].start == datetime.fromisoformat("2026-06-15T06:00:00+02:00")
    assert intervals[0].end == datetime.fromisoformat("2026-06-15T07:00:00+02:00")
