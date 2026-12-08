"""미니코스피200 선물 상품 명세와 손익 계산."""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

MULTIPLIER_KRW = 50_000  # 거래승수: 1포인트당 5만원
TICK_SIZE = Decimal("0.02")  # 호가단위 0.02pt
TICK_VALUE_KRW = 1_000  # 1틱 = 0.02 x 50,000원


def round_to_tick(price: float) -> float:
    """가격을 가장 가까운 호가단위(0.02pt)로 맞춘다."""
    p = Decimal(str(price))
    ticks = (p / TICK_SIZE).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return float(ticks * TICK_SIZE)


def notional_krw(price: float, contracts: int = 1) -> float:
    """명목 계약금액(원)."""
    return price * MULTIPLIER_KRW * abs(contracts)


def pnl_krw(entry: float, exit_: float, contracts: int) -> float:
    """손익(원). contracts > 0 매수(롱), < 0 매도(숏)."""
    return (exit_ - entry) * MULTIPLIER_KRW * contracts


def expiry_date(year: int, month: int) -> date:
    """최종거래일: 해당 월 두 번째 목요일 (휴장일 조정은 하지 않음)."""
    cal = calendar.Calendar()
    thursdays = [d for d in cal.itermonthdates(year, month)
                 if d.month == month and d.weekday() == calendar.THURSDAY]
    return thursdays[1]


def front_month(today: date) -> tuple[int, int]:
    """오늘 기준 근월물의 (연, 월). 미니선물은 매월 결제월이 있다.

    만기일 당일까지는 해당 월이 근월물, 그 다음 날부터 다음 달로 넘어간다.
    """
    if today <= expiry_date(today.year, today.month):
        return today.year, today.month
    if today.month == 12:
        return today.year + 1, 1
    return today.year, today.month + 1


@dataclass(frozen=True)
class Position:
    """순포지션. qty > 0 롱, < 0 숏."""
    qty: int = 0
    avg_price: float = 0.0

    def unrealized_points(self, price: float) -> float:
        if self.qty == 0:
            return 0.0
        return (price - self.avg_price) * (1 if self.qty > 0 else -1)
