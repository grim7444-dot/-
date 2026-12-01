from __future__ import annotations

from contracts import ESTIMATED_MARGIN_PER_CONTRACT_KRW, POINT_VALUE_KRW


def test_point_value_is_positive():
    assert POINT_VALUE_KRW > 0


def test_estimated_margin_is_positive_placeholder():
    """이 값은 placeholder다 (contracts.py 모듈 docstring 참고) --
    0보다 크기만 하면 되고, 실거래 전 반드시 실제 증거금으로 다시
    맞춰야 한다는 사실은 코드로 강제할 수 없다."""
    assert ESTIMATED_MARGIN_PER_CONTRACT_KRW > 0
