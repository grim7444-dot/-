"""simulate.py가 원본 분석 엑셀의 '손절익절시뮬레이션' 시트 숫자를
그대로 재현하는지 확인한다. 숫자가 하나라도 어긋나면 이 도구가 뭔가
다른 걸 계산하고 있다는 뜻이다."""

from __future__ import annotations

from pathlib import Path

import pytest

from simulate import load_trades, simulate_combined, simulate_stop_only, simulate_time_stop_only

DATA = Path(__file__).resolve().parent.parent / "data" / "trades_2026-10-19_2026-10-23.csv"


@pytest.fixture
def trades():
    return load_trades(DATA)


def test_loads_all_41_trades(trades):
    assert len(trades) == 41


def test_23_trades_have_minute_data(trades):
    assert sum(1 for t in trades if t.eval_10min_pt is not None) == 23


@pytest.mark.parametrize(
    "stop_pt, total_pt, win_count, max_loss_pt, trimmed_winners",
    [
        (2, -4.64, 8, -2, 7),
        (3, 2.24, 10, -3, 5),
        (4, 12.41, 12, -4, 3),
        (5, 27.19, 14, -5, 1),
    ],
)
def test_stop_only_matches_the_original_sheet(
    trades, stop_pt, total_pt, win_count, max_loss_pt, trimmed_winners
):
    result = simulate_stop_only(trades, stop_pt)
    assert result.trades_used == 23
    assert result.total_pt == pytest.approx(total_pt, abs=0.01)
    assert result.win_count == win_count
    assert result.max_loss_pt == pytest.approx(max_loss_pt, abs=0.01)
    assert result.trimmed_winners == trimmed_winners
    assert result.exact is True


def test_time_stop_only_matches_the_original_sheet(trades):
    result = simulate_time_stop_only(trades)
    assert result.trades_used == 23
    assert result.total_pt == pytest.approx(31.11, abs=0.01)
    assert result.win_count == 13
    assert result.max_loss_pt == pytest.approx(-9.97, abs=0.01)
    assert result.exact is True


def test_combined_approximation_is_flagged_inexact_without_a_real_path(trades):
    """이 조합(손절+시간손절)은 매매규칙안의 최종 추천이지만, 분봉
    요약치만으로는 정확히 재현할 수 없다는 게 핵심 포인트 -- exact
    플래그가 False로 뜨는지 확인한다 (simulate.py 모듈 docstring 참고)."""
    result = simulate_combined(trades, stop_pt=5)
    assert result.exact is False


def test_combined_is_exact_when_given_the_real_minute_path(trades):
    """경로를 주면 정확해진다는 계약을 확인 -- 모든 분봉-23건 거래에
    경로를 채워주면 exact=True가 돼야 한다."""
    path_by_trade_id = {
        t.trade_id: [(0.0, 0.0), (20.0, t.actual_pt)]
        for t in trades
        if t.eval_10min_pt is not None
    }
    result = simulate_combined(trades, stop_pt=5, path_by_trade_id=path_by_trade_id)
    assert result.exact is True


def test_stop_only_skips_trades_without_minute_data(trades):
    result = simulate_stop_only(trades, stop_pt=5)
    assert result.trades_skipped_no_data == 41 - 23
