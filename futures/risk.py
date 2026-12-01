"""자금 관리 -- '매매규칙안' 시트의 '자금' 항목 2개를 코드로.

중요: 원본 시트의 계산은 "-5pt x 3계약 = 75만원(계좌 2.5%)"라고
적혀 있는데, 역산하면 계좌를 약 3,000만원으로 가정한 것이다
(750,000 / 0.025). 지금 실제 주식봇 계좌(약 28만원, 이 레포의 다른
부분에서 계속 다루는 그 계좌)와는 자릿수가 다르다 -- 선물용으로
완전히 별도의, 훨씬 큰 계좌를 쓸 계획인지, 아니면 이 숫자가
아직 확정 전 가정치인지 다시 확인이 필요하다. 이 모듈은 어느 쪽이든
그대로 쓸 수 있도록 equity_krw를 인자로 받는 형태로 짰다 -- 숫자를
하드코딩하지 않았다.
"""

from __future__ import annotations

import math

from contracts import POINT_VALUE_KRW

#: 1회 손실 한도를 계좌 대비 이 비율로 지키려면 몇 계약까지 가능한지
#: 역산하는 데 쓰는 기본값. 매매규칙안 원문: "1% 규칙을 지키려면
#: 2계약(50만원, 1.7%)까지 축소 검토 -- 현재 설정 1회 손실한도
#: 1%(30만원)와 충돌".
DEFAULT_RISK_PCT_PER_TRADE = 0.01

#: 당일 누적 손실이 계좌 대비 이 비율에 도달하면 그날 매매 종료
#: (10/23 한도 초과 후 추가 진입 발생 -- 매매규칙안).
DAILY_LOSS_LIMIT_PCT = 0.03


def contracts_for_risk(
    equity_krw: float,
    stop_pt: float,
    *,
    risk_pct: float = DEFAULT_RISK_PCT_PER_TRADE,
    point_value_krw: float = POINT_VALUE_KRW,
) -> int:
    """risk_pct를 지키는 선에서 최대 몇 계약을 실을 수 있는지.

    risk_amount = equity * risk_pct, 1계약의 손절폭 손실 = stop_pt *
    point_value_krw. floor(risk_amount / per_contract_loss), 최소 0 --
    계좌가 1계약의 손절 손실조차 감당 못 하면 0을 반환하지 올림하지
    않는다 (여기서 억지로 1을 반환하면 risk_pct 약속이 깨진다).
    """
    if equity_krw <= 0 or stop_pt <= 0 or point_value_krw <= 0:
        return 0
    risk_amount = equity_krw * risk_pct
    per_contract_loss = stop_pt * point_value_krw
    return max(0, math.floor(risk_amount / per_contract_loss))


def daily_loss_limit_breached(
    daily_pnl_krw: float,
    equity_krw: float,
    *,
    limit_pct: float = DAILY_LOSS_LIMIT_PCT,
) -> bool:
    """당일 누적 손익이 -limit_pct를 넘으면 True -- 그날 신규 진입을
    멈추라는 신호. 기존 포지션을 강제로 어떻게 하라는 규칙은 원본
    시트에 없으므로 여기서도 다루지 않는다 (신규 진입 차단에 한정)."""
    if equity_krw <= 0:
        return False
    return daily_pnl_krw <= -(equity_krw * limit_pct)
