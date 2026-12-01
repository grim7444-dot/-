"""코스피200 미니선물 매매규칙 -- 2026-10-19~23 모의투자 41건(분봉 있는
23건) 분석을 바탕으로 한 데이터 기반 규칙안 (원본: 업로드된 분석
엑셀의 '매매규칙안' 시트).

이 모듈은 규칙 그 자체만 담는다. 실시간 시세나 주문 집행과는 분리돼
있다 -- 키움 선물옵션 API 연결 여부와 무관하게 과거 데이터로 규칙을
검증(simulate.py)하거나, 나중에 시세만 연결됐을 때 "지금 조건 맞음"
알림을 만드는 데 그대로 재사용하기 위해서다.

각 함수의 숫자 근거는 '매매규칙안' 시트 그대로이고, docstring에
표로 옮겨 뒀다. 표본이 5거래일(41건, 분봉 있는 건 23건)뿐이라는 점은
변하지 않는다 -- 이 규칙은 "확정된 전략"이 아니라 "지금까지 데이터가
가리키는 방향"이다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from enum import Enum


# ---------------------------------------------------------------------------
# 진입 -- 시간대
# ---------------------------------------------------------------------------


class EntryWindow(str, Enum):
    PREFERRED = "preferred"  # 08:45-11:00: 15건, 승률 73%, +53.3pt
    REDUCED = "reduced"      # 13:00-14:00: 7건, 승률 29%, -10.7pt
    NEUTRAL = "neutral"      # 그 외 시간대 -- 매매규칙안이 명시적으로 다루지 않음


@dataclass(frozen=True)
class SessionWindows:
    preferred_start: time = time(8, 45)
    preferred_end: time = time(11, 0)
    reduced_start: time = time(13, 0)
    reduced_end: time = time(14, 0)


def classify_time_window(entry_time: time, windows: SessionWindows = SessionWindows()) -> EntryWindow:
    if windows.preferred_start <= entry_time < windows.preferred_end:
        return EntryWindow.PREFERRED
    if windows.reduced_start <= entry_time < windows.reduced_end:
        return EntryWindow.REDUCED
    return EntryWindow.NEUTRAL


def time_window_allows_entry(window: EntryWindow, *, skip_reduced_window: bool = True) -> bool:
    """매매규칙안 원문은 "13:00~14:00은 쉬거나 1계약만" -- 두 가지 정책 중
    하나를 고르는 스위치. 기본값은 "쉬기"다: 조건별성적 시트에서 이
    시간대가 7건 중 승률 29%, 손익 합계 -10.7pt로 가장 나쁜 구간이라,
    "1계약으로 축소"보다 더 보수적인 선택지를 기본으로 둔다. 1계약
    정책을 쓰려면 이 함수가 아니라 position_size_multiplier를 보고
    직접 조합할 것.
    """
    if window is EntryWindow.REDUCED and skip_reduced_window:
        return False
    return True


def position_size_multiplier(window: EntryWindow) -> float:
    """"1계약만" 정책을 쓸 때의 축소 비율. PREFERRED/NEUTRAL은 평소
    계약 수 그대로(1.0), REDUCED는 1계약으로 강제 축소하고 싶을 때
    이 배율을 기준 계약수에 곱해 쓰는 쪽은 호출자 몫이다 (예:
    ``max(1, round(base_contracts * multiplier))``).
    """
    return 0.0 if window is EntryWindow.REDUCED else 1.0


# ---------------------------------------------------------------------------
# 진입 -- 변동성
# ---------------------------------------------------------------------------

#: 직전 30분 고저폭 8pt 이상일 때만 진입 (8pt 이상 10건 9승 +31.2pt,
#: 8pt 미만 13건 승률 46% +2.4pt -- 조건별성적 시트).
MIN_30MIN_RANGE_PT = 8.0


def volatility_allows_entry(
    high_30min: float, low_30min: float, min_range_pt: float = MIN_30MIN_RANGE_PT
) -> bool:
    return (high_30min - low_30min) >= min_range_pt


# ---------------------------------------------------------------------------
# 진입 -- 추세
# ---------------------------------------------------------------------------


class TrendClass(str, Enum):
    WITH_TREND = "순추세"      # 11건, 승률 73%, 평균 +3.13pt
    AGAINST_TREND = "역추세"   # 11건, 승률 55%, 평균 +1.52pt
    SIDEWAYS = "횡보"          # 17건, 승률 53%, 평균 +0.31pt


def classify_trend(
    ma60_slope_aligned: float, *, sideways_epsilon: float = 0.05
) -> TrendClass:
    """ma60_slope_aligned: 60이평 기울기를 진입 방향 기준으로 부호를 맞춘
    값 (원본 시트의 "+/- 는 진입 방향 기준" 관례 그대로). sideways_epsilon은
    원본 분석에 명시된 경계값이 아니라, "거의 0에 가까운 기울기 =
    횡보"라는 라벨을 재현하기 위해 이 모듈에서 임의로 정한 값이다 --
    원본 raw 데이터로 더 정확한 경계를 다시 추정할 수 있으면 교체할 것.
    """
    if ma60_slope_aligned > sideways_epsilon:
        return TrendClass.WITH_TREND
    if ma60_slope_aligned < -sideways_epsilon:
        return TrendClass.AGAINST_TREND
    return TrendClass.SIDEWAYS


#: classify_trend 결과별 "진입을 선호할 근거" 가중치 참고용 (조건별성적
#: 시트의 평균 pt). 하드 필터가 아니라 "순추세 우선"이라는 원문 그대로
#: 참고용 신호다 -- 역추세/횡보도 평균적으로는 플러스였다.
TREND_PREFERENCE_AVG_PT = {
    TrendClass.WITH_TREND: 3.13,
    TrendClass.AGAINST_TREND: 1.52,
    TrendClass.SIDEWAYS: 0.31,
}


# ---------------------------------------------------------------------------
# 청산 -- 10분 체크 (시간손절)
# ---------------------------------------------------------------------------

#: 진입 10분 후 평가손익이 이 값 이하면 즉시 청산 (10분 후 플러스였던
#: 13건 중 12승 / 0 이하였던 10건 중 3승 -- 승패비교/매매규칙안 시트).
TIME_STOP_MINUTES = 10.0
TIME_STOP_THRESHOLD_PT = 0.0


def time_stop_triggered(
    minutes_since_entry: float,
    unrealized_pt: float,
    *,
    check_minutes: float = TIME_STOP_MINUTES,
    threshold_pt: float = TIME_STOP_THRESHOLD_PT,
) -> bool:
    return minutes_since_entry >= check_minutes and unrealized_pt <= threshold_pt


# ---------------------------------------------------------------------------
# 청산 -- 하드 손절
# ---------------------------------------------------------------------------

#: -2pt 손절이면 수익매매 15건 중 7건이 잘려 합계가 -4.6pt로 역전됨.
#: -5pt + 10분 시간손절 조합이 실제 매매(+33.57pt)를 거의 유지하면서
#: (+32.61pt) 최대 손실을 -9.97 -> -5pt로 절반 이하로 줄임 -- 매매규칙안.
HARD_STOP_PT = 5.0


def hard_stop_price(entry_price: float, direction: str, stop_pt: float = HARD_STOP_PT) -> float:
    """direction은 "매수"(롱) 또는 "매도"(숏). 포인트 단위 가격이라고
    가정 -- 실제 호가 단위(0.05pt 등)로 반올림하는 건 호출자 책임이다."""
    if direction == "매수":
        return entry_price - stop_pt
    if direction == "매도":
        return entry_price + stop_pt
    raise ValueError(f"direction must be '매수' or '매도', got {direction!r}")


# ---------------------------------------------------------------------------
# 청산 -- 익절은 재량 (자동 청산 아님)
# ---------------------------------------------------------------------------

#: 자동 익절이 아니라 "지금 근처니까 판단하라"는 알림 기준선. 고정
#: 익절(+4pt/+5pt)로 자동화하면 실제 재량 청산보다 성적이 낮았다
#: (수익매매 MFE 중앙값 5.16pt, 재량 청산의 포착률 80%) -- 매매규칙안.
PROFIT_REFERENCE_PT_LOW = 4.0
PROFIT_REFERENCE_PT_HIGH = 5.0


def near_profit_reference(unrealized_pt: float) -> bool:
    """자동 청산 트리거가 아니라, 알림을 보낼 타이밍을 판단하는 용도."""
    return unrealized_pt >= PROFIT_REFERENCE_PT_LOW
