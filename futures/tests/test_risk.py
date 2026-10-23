from __future__ import annotations

from contracts import POINT_VALUE_KRW
from risk import contracts_for_risk, daily_loss_limit_breached


def test_contracts_for_risk_matches_the_worked_example_from_the_sheet():
    """매매규칙안: "1% 규칙을 지키려면 2계약(50만원, 1.7%)까지 축소
    검토 -- 현재 설정 1회 손실한도 1%(30만원)와 충돌". 역산하면 계좌가
    약 3,000만원이라는 뜻이다. 주목할 점: 시트 본문이 이미 2계약=1.7%
    라고 적어 뒀다 -- 즉 2계약은 "진짜 1% 룰"이 아니라 1.7%짜리
    타협안이라는 뜻이고, 이 함수에 risk_pct=0.01을 엄격히 넣으면
    1계약까지만 허용돼야 맞다 (2계약을 반환하면 그게 오히려 1% 룰을
    깨는 버그다). risk_pct를 실제로 쓴 1.7%로 주면 2계약이 나오는
    것으로 그 숫자 자체는 교차 확인한다."""
    equity = 29_411_765  # 500,000 / 0.017 -- 시트의 "1.7%" 메모를 역산
    assert contracts_for_risk(equity, stop_pt=5.0, risk_pct=0.01) == 1
    assert contracts_for_risk(equity, stop_pt=5.0, risk_pct=0.017) == 2


def test_contracts_for_risk_zero_when_equity_too_small_for_one_contract():
    """지금 실제 주식봇 계좌(약 28만원)로는 미니코스피200선물 1계약의
    손절 손실(5pt x 50,000원 = 25만원)조차 1% 룰 안에서 감당이 안
    된다 -- 0계약이 나와야 "계좌가 너무 작다"는 신호가 된다."""
    assert contracts_for_risk(280_000, stop_pt=5.0, risk_pct=0.01) == 0


def test_contracts_for_risk_floors_not_rounds():
    # risk_amount = 1,000,000 * 0.01 = 10,000; per-contract loss = 5*50,000=250,000
    # 10,000 / 250,000 = 0.04 -> floor to 0, not rounded up to 1.
    assert contracts_for_risk(1_000_000, stop_pt=5.0, risk_pct=0.01) == 0
    # Large enough equity for exactly 4 contracts with a bit left over.
    equity = 4 * 5.0 * POINT_VALUE_KRW / 0.01 + 50_000
    assert contracts_for_risk(equity, stop_pt=5.0, risk_pct=0.01) == 4


def test_contracts_for_risk_non_positive_inputs_return_zero():
    assert contracts_for_risk(0, stop_pt=5.0) == 0
    assert contracts_for_risk(-1, stop_pt=5.0) == 0
    assert contracts_for_risk(1_000_000, stop_pt=0) == 0


def test_daily_loss_limit_breach():
    equity = 10_000_000.0
    assert daily_loss_limit_breached(-300_000, equity) is True  # exactly -3%
    assert daily_loss_limit_breached(-299_999, equity) is False
    assert daily_loss_limit_breached(500_000, equity) is False  # profit, never breached


def test_daily_loss_limit_zero_equity_never_breaches():
    assert daily_loss_limit_breached(-1_000_000, 0) is False
