from __future__ import annotations

from datetime import time

import pytest

from rules import (
    EntryWindow,
    HARD_STOP_PT,
    MIN_30MIN_RANGE_PT,
    TrendClass,
    classify_time_window,
    classify_trend,
    hard_stop_price,
    near_profit_reference,
    position_size_multiplier,
    time_stop_triggered,
    time_window_allows_entry,
    volatility_allows_entry,
)


@pytest.mark.parametrize(
    "t, expected",
    [
        (time(8, 44), EntryWindow.NEUTRAL),
        (time(8, 45), EntryWindow.PREFERRED),
        (time(10, 0), EntryWindow.PREFERRED),
        (time(10, 59), EntryWindow.PREFERRED),
        (time(11, 0), EntryWindow.NEUTRAL),
        (time(12, 59), EntryWindow.NEUTRAL),
        (time(13, 0), EntryWindow.REDUCED),
        (time(13, 59), EntryWindow.REDUCED),
        (time(14, 0), EntryWindow.NEUTRAL),
        (time(15, 30), EntryWindow.NEUTRAL),
    ],
)
def test_classify_time_window(t, expected):
    assert classify_time_window(t) is expected


def test_reduced_window_blocked_by_default():
    assert time_window_allows_entry(EntryWindow.REDUCED) is False
    assert time_window_allows_entry(EntryWindow.REDUCED, skip_reduced_window=False) is True


def test_preferred_and_neutral_windows_always_allowed():
    assert time_window_allows_entry(EntryWindow.PREFERRED) is True
    assert time_window_allows_entry(EntryWindow.NEUTRAL) is True


def test_position_size_multiplier_zeroes_the_reduced_window():
    assert position_size_multiplier(EntryWindow.REDUCED) == 0.0
    assert position_size_multiplier(EntryWindow.PREFERRED) == 1.0
    assert position_size_multiplier(EntryWindow.NEUTRAL) == 1.0


def test_volatility_filter_uses_8pt_default():
    assert MIN_30MIN_RANGE_PT == 8.0
    assert volatility_allows_entry(high_30min=110.0, low_30min=102.0) is True
    assert volatility_allows_entry(high_30min=110.0, low_30min=103.0) is False


def test_volatility_filter_custom_threshold():
    assert volatility_allows_entry(high_30min=105.0, low_30min=100.0, min_range_pt=4.0) is True


@pytest.mark.parametrize(
    "slope, expected",
    [
        (1.0, TrendClass.WITH_TREND),
        (0.06, TrendClass.WITH_TREND),
        (0.05, TrendClass.SIDEWAYS),
        (0.0, TrendClass.SIDEWAYS),
        (-0.05, TrendClass.SIDEWAYS),
        (-0.06, TrendClass.AGAINST_TREND),
        (-1.0, TrendClass.AGAINST_TREND),
    ],
)
def test_classify_trend(slope, expected):
    assert classify_trend(slope) is expected


def test_time_stop_not_triggered_before_check_minute():
    assert time_stop_triggered(minutes_since_entry=9.9, unrealized_pt=-5.0) is False


def test_time_stop_triggered_at_or_after_check_minute_when_losing():
    assert time_stop_triggered(minutes_since_entry=10.0, unrealized_pt=0.0) is True
    assert time_stop_triggered(minutes_since_entry=15.0, unrealized_pt=-0.5) is True


def test_time_stop_not_triggered_when_profitable():
    assert time_stop_triggered(minutes_since_entry=10.0, unrealized_pt=0.01) is False


def test_hard_stop_price_long_and_short():
    assert hard_stop_price(100.0, "매수") == 100.0 - HARD_STOP_PT
    assert hard_stop_price(100.0, "매도") == 100.0 + HARD_STOP_PT


def test_hard_stop_price_rejects_unknown_direction():
    with pytest.raises(ValueError):
        hard_stop_price(100.0, "LONG")


def test_near_profit_reference():
    assert near_profit_reference(3.9) is False
    assert near_profit_reference(4.0) is True
    assert near_profit_reference(5.5) is True
