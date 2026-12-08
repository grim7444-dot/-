from datetime import date

import pytest

from kis_mini_futures.client import parse_position
from kis_mini_futures.contract import (Position, expiry_date, front_month, notional_krw,
                                       pnl_krw, round_to_tick)
from kis_mini_futures.strategy import (orders_to_reach, restrict_entries, stop_hit,
                                       target_position)


def test_contract_math():
    assert notional_krw(400.0) == 20_000_000
    assert pnl_krw(400.0, 401.0, 1) == 50_000
    assert pnl_krw(400.0, 401.0, -2) == -100_000
    assert pnl_krw(400.0, 400.02, 1) == pytest.approx(1_000)  # 1틱
    assert round_to_tick(400.013) == pytest.approx(400.02)
    assert round_to_tick(400.009) == pytest.approx(400.00)


def test_expiry_and_front_month():
    assert expiry_date(2026, 12) == date(2026, 12, 10)
    assert expiry_date(2027, 1) == date(2027, 1, 14)
    assert front_month(date(2026, 12, 10)) == (2026, 12)
    assert front_month(date(2026, 12, 11)) == (2027, 1)


def test_target_position():
    up = [float(i) for i in range(30)]
    down = list(reversed(up))
    assert target_position(up, 5, 20, 1, True) == 1
    assert target_position(down, 5, 20, 1, True) == -1
    assert target_position(down, 5, 20, 1, False) == 0
    with pytest.raises(ValueError):
        target_position(up[:10], 5, 20, 1, True)


def test_orders_to_reach():
    assert orders_to_reach(0, 1, 2) == [("buy", 1)]
    assert orders_to_reach(1, -1, 2) == [("sell", 2)]
    assert orders_to_reach(-1, 0, 2) == [("buy", 1)]
    assert orders_to_reach(0, 5, 2) == [("buy", 2)]
    assert orders_to_reach(1, 1, 2) == []


def test_restrict_entries():
    assert restrict_entries(0, 1) == 0
    assert restrict_entries(1, -1) == 0
    assert restrict_entries(2, 1) == 1
    assert restrict_entries(1, 2) == 1
    assert restrict_entries(-2, -1) == -1


def test_stop():
    assert stop_hit(Position(1, 400.0), 397.0, 3.0)
    assert not stop_hit(Position(1, 400.0), 397.5, 3.0)
    assert stop_hit(Position(-1, 400.0), 403.0, 3.0)
    assert not stop_hit(Position(-1, 400.0), 395.0, 3.0)
    assert not stop_hit(Position(), 300.0, 3.0)


def test_parse_position():
    rows = [
        {"shtn_pdno": "XXX", "cblc_qty": "2", "sll_buy_dvsn_cd": "02", "excc_unpr": "400.00"},
        {"shtn_pdno": "OTHER", "cblc_qty": "5", "sll_buy_dvsn_cd": "02", "excc_unpr": "1"},
    ]
    assert parse_position(rows, "XXX") == Position(2, 400.0)
    short = [{"pdno": "XXX", "cblc_qty": "1", "sll_buy_dvsn_name": "매도", "excc_unpr": "410"}]
    assert parse_position(short, "XXX") == Position(-1, 410.0)
    assert parse_position([], "XXX") == Position()
