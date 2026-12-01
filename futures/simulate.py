"""과거 매매에 가상의 청산 규칙을 적용해보는 재현 도구 -- 업로드된
분석 엑셀의 '손절익절시뮬레이션' 시트를 코드로 옮기고, 앞으로 쌓일
매매에 계속 재사용할 수 있게 만든 것.

정확도에 대한 중요한 제약: 원본 시트는 분봉(1분봉) 전체 경로를 보고
"그 봉에서 손절선과 익절선 중 뭐가 먼저 닿았는지"까지 반영했다. 이
모듈이 읽는 trades.csv는 그 전체 경로가 아니라 요약 지표
(MFE/MAE/10분 후 평가손익)만 담고 있어서, 손절선 "하나만" 걸리는
규칙이나 10분 시간손절 "하나만" 걸리는 규칙은 요약 지표만으로 정확히
재현되지만 (아래 simulate_stop_only / simulate_time_stop_only로 검증
완료, tests/test_simulate.py가 원본 시트 숫자와 정확히 일치하는지
확인한다), 손절과 시간손절을 "같이" 걸었을 때 둘 중 뭐가 먼저
일어났는지는 요약 지표만으로 항상 판단할 수 있는 게 아니다 (실제로
원본 시트의 두 조합 행을 서로 비교하면 같은 거래에서도 어느 쪽이
이기는지가 달랐다 -- see simulate_combined's docstring). 분봉 경로를
직접 줄 수 있으면 그걸로 정확히 계산하고, 없으면 근사치이며 결과에
``exact=False``가 붙는다.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Trade:
    trade_id: str
    date: str
    direction: str
    result: str
    actual_pt: float
    pnl_krw: float
    hold_minutes: float | None
    mfe_pt: float | None
    mae_pt: float | None
    eval_10min_pt: float | None  # None이면 분봉 데이터 없는 거래 (10/20 일부, 10/21 일부)


def _to_float(value: str) -> float | None:
    value = (value or "").strip()
    if not value:
        return None
    return float(value)


def load_trades(csv_path: str | Path) -> list[Trade]:
    trades = []
    with open(csv_path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            trades.append(
                Trade(
                    trade_id=row["trade_id"],
                    date=row["date"],
                    direction=row["direction"],
                    result=row["result"],
                    actual_pt=float(row["pnl_pt"]),
                    pnl_krw=float(row["pnl_krw"]),
                    hold_minutes=_to_float(row["hold_minutes"]),
                    mfe_pt=_to_float(row["mfe_pt"]),
                    mae_pt=_to_float(row["mae_pt"]),
                    eval_10min_pt=_to_float(row["eval_10min_pt"]),
                )
            )
    return trades


@dataclass(frozen=True)
class SimResult:
    rule_name: str
    trades_used: int
    trades_skipped_no_data: int
    total_pt: float
    win_count: int
    max_loss_pt: float
    trimmed_winners: int  # 실제로는 이겼는데 규칙 때문에 잘린 거래 수
    exact: bool  # 이 결과가 분봉 데이터 없이도 보장되는 정확한 계산인지


def _has_minute_data(t: Trade) -> bool:
    """원본 시트가 "분봉 23건"이라고 부르는 바로 그 기준. mfe_pt/mae_pt는
    분봉 없는 16건에도 일부 들어있어서(아마 별도 방식으로 추정한 값)
    그 둘로는 23건 기준을 못 가른다 -- eval_10min_pt는 오직 분봉이
    있던 23건에서만 계산됐으므로 이게 유일하게 정확한 게이트다. 모든
    시뮬레이션 함수가 같은 기준으로 같은 23건을 보게 하려고 손절만
    보는 규칙에도 이 게이트를 똑같이 쓴다."""
    return t.eval_10min_pt is not None


def simulate_stop_only(trades: list[Trade], stop_pt: float) -> SimResult:
    """하드 손절 하나만 (청산은 그 외엔 실제 그대로). mae_pt >= stop_pt면
    그 지점에서 -stop_pt로 잘렸을 것이고, 아니면 가격이 손절선에 전혀
    안 닿았다는 뜻이라 실제 결과가 그대로 유지된다 -- 분봉 23건 안에서는
    정확하다."""
    return _simulate(
        trades,
        rule_name=f"손절 -{stop_pt}pt",
        outcome_fn=lambda t: -stop_pt if (t.mae_pt is not None and t.mae_pt >= stop_pt) else t.actual_pt,
    )


def simulate_time_stop_only(trades: list[Trade]) -> SimResult:
    """10분 시간손절 하나만. 분봉 23건 안에서는 정확하다.

    eval_10min_pt는 보유 시간과 무관하게 "진입 10분 후 시장가"로
    계산돼 있다 -- 실제 포지션이 10분을 채우기 전에 이미 청산됐으면
    (hold_minutes < 10) 그 수치는 "만약 계속 들고 있었다면"이라는
    가상의 값일 뿐, 실제로는 10분 체크 자체가 일어날 수 없다. 이
    가드가 없으면 2.1분 만에 끝난 거래(10-19-121349)처럼 실제로는
    10분 체크 근처에도 못 간 거래까지 시간손절이 걸린 걸로 잘못
    계산돼서, 원본 시트 합계(31.11pt)보다 낮게 나온다 (실측: 이
    가드 없이 26.63pt -- tests/test_simulate.py가 이 차이를 고정해
    둔다)."""
    from rules import TIME_STOP_MINUTES, TIME_STOP_THRESHOLD_PT

    def outcome(t: Trade) -> float:
        still_open_at_check = t.hold_minutes is not None and t.hold_minutes >= TIME_STOP_MINUTES
        if still_open_at_check and t.eval_10min_pt is not None and t.eval_10min_pt <= TIME_STOP_THRESHOLD_PT:
            return t.eval_10min_pt
        return t.actual_pt

    return _simulate(trades, rule_name="10분 시간손절", outcome_fn=outcome)


def simulate_combined(
    trades: list[Trade], stop_pt: float, *, path_by_trade_id: dict[str, list[tuple[float, float]]] | None = None
) -> SimResult:
    """손절 + 10분 시간손절 동시 적용 -- 매매규칙안의 최종 추천 조합.

    path_by_trade_id에 거래ID별 (경과분, 평가손익pt) 분봉 경로를 주면
    그 경로를 그대로 따라가며 둘 중 먼저 닿는 쪽으로 정확히 계산한다
    (exact=True). 안 주면 mae_pt/eval_10min_pt 요약치로 근사한다
    (exact=False) -- "10분 체크 시점에 이미 손실 쪽이면 10분손절이
    이긴다"는 가정인데, 원본 시트의 두 조합 행(-5pt/-4pt + 10분)을
    대조해보면 어떤 거래는 이 가정이 맞고(예: 10-19-094553) 어떤
    거래는 틀렸다(10-19-110634는 반대로 손절이 먼저 닿았다) -- 요약
    지표만으로는 어느 쪽인지 원천적으로 구분이 안 된다는 뜻이다.
    과거 23건에 대한 참고용 근사치로만 쓰고, 실제 의사결정에는 분봉
    경로가 쌓인 뒤 path_by_trade_id로 정확히 계산할 것.
    """
    from rules import TIME_STOP_THRESHOLD_PT

    path_by_trade_id = path_by_trade_id or {}

    def outcome(t: Trade) -> float | None:
        path = path_by_trade_id.get(t.trade_id)
        if path is not None:
            for minute, pt in sorted(path, key=lambda p: p[0]):
                if pt <= -stop_pt:
                    return -stop_pt
                if minute >= 10.0 and pt <= TIME_STOP_THRESHOLD_PT:
                    return pt
            return t.actual_pt
        # 근사: 10분 체크를 먼저 본다 (위 docstring의 가정 -- 검증되지 않음).
        # simulate_time_stop_only와 같은 이유로, 실제 보유시간이 10분을
        # 못 채웠으면 10분 체크 자체가 일어날 수 없었다.
        still_open_at_check = t.hold_minutes is not None and t.hold_minutes >= 10.0
        if still_open_at_check and t.eval_10min_pt is not None and t.eval_10min_pt <= TIME_STOP_THRESHOLD_PT:
            return t.eval_10min_pt
        if t.mae_pt is not None and t.mae_pt >= stop_pt:
            return -stop_pt
        return t.actual_pt

    exact = bool(path_by_trade_id) and all(
        t.trade_id in path_by_trade_id for t in trades if _has_minute_data(t)
    )
    return _simulate(
        trades,
        rule_name=f"손절 -{stop_pt}pt + 10분 시간손절",
        outcome_fn=outcome,
        exact_override=exact,
    )


def _simulate(
    trades: list[Trade],
    *,
    rule_name: str,
    outcome_fn,
    exact_override: bool | None = None,
) -> SimResult:
    used = []
    skipped = 0
    for t in trades:
        if not _has_minute_data(t):
            skipped += 1
            continue
        used.append(t)

    outcomes = [outcome_fn(t) for t in used]
    wins = sum(1 for pt in outcomes if pt > 0)
    trimmed = sum(
        1 for t, pt in zip(used, outcomes) if t.actual_pt > 0 and pt < t.actual_pt
    )
    return SimResult(
        rule_name=rule_name,
        trades_used=len(used),
        trades_skipped_no_data=skipped,
        total_pt=round(sum(outcomes), 4),
        win_count=wins,
        max_loss_pt=round(min(outcomes), 4) if outcomes else 0.0,
        trimmed_winners=trimmed,
        exact=exact_override if exact_override is not None else True,
    )
