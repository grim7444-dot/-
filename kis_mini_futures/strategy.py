"""이동평균 교차 전략: 목표 포지션(계약 수)을 계산한다."""
from __future__ import annotations

from .contract import Position


def sma(values: list[float], n: int) -> float:
    if len(values) < n:
        raise ValueError(f"데이터 부족: {len(values)} < {n}")
    return sum(values[-n:]) / n


def target_position(closes: list[float], fast: int, slow: int, contracts: int,
                    allow_short: bool) -> int:
    """단기 MA > 장기 MA 면 +contracts(롱), 반대면 -contracts(숏) 또는 0."""
    f, s = sma(closes, fast), sma(closes, slow)
    if f > s:
        return contracts
    if f < s:
        return -contracts if allow_short else 0
    return 0


def stop_hit(pos: Position, price: float, stop_points: float) -> bool:
    """보유 포지션 손실이 stop_points 이상이면 True."""
    if stop_points <= 0 or pos.qty == 0:
        return False
    return pos.unrealized_points(price) <= -stop_points


def orders_to_reach(current: int, target: int, max_contracts: int) -> list[tuple[str, int]]:
    """현재 → 목표 포지션으로 가기 위한 주문 [(side, qty)]. side 는 'buy'/'sell'.

    목표는 ±max_contracts 로 제한한다. 롱→숏 전환은 청산과 신규를 한 번에 낸다
    (선물은 반대매매가 곧 청산이므로 순수량 하나로 충분).
    """
    target = max(-max_contracts, min(max_contracts, target))
    diff = target - current
    if diff > 0:
        return [("buy", diff)]
    if diff < 0:
        return [("sell", -diff)]
    return []


def restrict_entries(current: int, target: int) -> int:
    """신규·확대 진입을 막고 청산·축소만 허용한 목표 포지션."""
    if current == 0 or target * current <= 0:
        return 0
    sign = 1 if current > 0 else -1
    return sign * min(abs(target), abs(current))
