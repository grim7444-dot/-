"""오늘의 오전 신호 리포트.

기존 신호(갭·ORB·VWAP, 1분봉)와 매도 전용 신호(갭 하락 + 첫 1시간 하락, 1시간봉)를
따로 보여주고, 직전 거래일 신호의 결과도 함께 적는다.

  python3 -m morning_signal.today

데이터: Yahoo `^KS200`(코스피200 지수). KRX 시세는 Yahoo에서 약 20분 지연되므로
10:00 판단 신호는 10:20 이후에 실행해야 완성된다.
"""
from __future__ import annotations

import argparse
from datetime import time

import pandas as pd

from .fetch_yahoo import fetch
from .signal import SignalConfig, compute_signals, hourly_config

DIR_EMOJI = {"상승": "▲", "하락": "▼", "중립": "－"}
SIG = {1: "+", 0: "0", -1: "-"}


def build_report(min_bars: pd.DataFrame, hour_bars: pd.DataFrame, today: pd.Timestamp) -> str:
    today = pd.Timestamp(today).normalize()
    main_cfg = SignalConfig(session_open=time(9, 0))
    short_cfg = hourly_config()
    main = compute_signals(min_bars, main_cfg)
    short = compute_signals(hour_bars, short_cfg)
    cutoff_ts = today + pd.Timedelta(hours=10)
    lines = [f"[오전 신호] {today:%Y-%m-%d} (코스피200 지수, 10:00 기준)"]

    if today not in main.index or min_bars.loc[today:cutoff_ts].index.max() < cutoff_ts:
        have = min_bars.loc[today:].index.max() if len(min_bars.loc[today:]) else None
        lines.append("오늘 10:00까지의 데이터가 아직 없습니다" + (f" (마지막 봉 {have:%H:%M})." if have is not None else " (휴장일일 수 있음)."))
    else:
        m = main.loc[today]
        lines += [
            "",
            f"1) 기존 신호: {DIR_EMOJI[m['direction']]} {m['direction']} (점수 {m['score']:+.0f})",
            f"   갭 {SIG[m['sig_gap']]} · ORB {SIG[m['sig_orb']]} · VWAP {SIG[m['sig_vwap']]}"
            f" | 참고 EMA9/21 {SIG[m['sig_ema']]} (미반영)",
            f"   10:00 가격 {m['price']:.2f}, VWAP {m['vwap']:.2f}, 시초 15분 범위 {m['orb_low']:.2f} ~ {m['orb_high']:.2f}",
        ]
        if m["direction"] != "중립":
            stop = m["orb_low"] if m["direction"] == "상승" else m["orb_high"]
            lines.append(f"   ORB 손절가 {stop:.2f}")
        if today in short.index:
            s = short.loc[today]
            if s["direction"] == "하락":
                lines += ["", f"2) 매도 전용 신호: ▼ 매도 발생",
                          f"   갭 하락(미충전) + 첫 1시간 하락. 10:00 가격 {s['price']:.2f}, ORB 손절가(첫 1시간 고가) {s['orb_high']:.2f}"]
            else:
                lines += ["", f"2) 매도 전용 신호: 없음 (갭 {SIG[s['sig_gap']]}, 첫 1시간 {SIG[s['sig_open_dir']]})"]
        else:
            lines += ["", "2) 매도 전용 신호: 1시간봉 데이터가 아직 없습니다."]

    # 직전 거래일 결과
    prev = main.loc[:today - pd.Timedelta(days=1)].dropna(subset=["after_return"])
    if len(prev):
        d = prev.index[-1]; p = prev.iloc[-1]
        res = [f"기존 {p['direction']}"]
        if p["direction"] != "중립":
            side = 1 if p["direction"] == "상승" else -1
            res[0] += f" → 10시 이후 {side * p['after_return'] * 100:+.2f}% ({'적중' if side * p['after_return'] > 0 else '실패'})"
        if d in short.index and short.loc[d, "direction"] == "하락":
            r = -short.loc[d, "after_return"]
            res.append(f"매도 전용 → {r * 100:+.2f}% ({'적중' if r > 0 else '실패'})")
        else:
            res.append("매도 전용 신호 없음")
        lines += ["", f"직전 거래일 {d:%m-%d}: " + ", ".join(res) + " (15:00 기준, 손절 미반영)"]
    lines += ["", "※ 지수 기준 참고용. 매도 전용 신호는 2년 백테스트에서 고른 가설로 아직 검증 중입니다."]
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser(description="오늘의 오전 신호 리포트")
    p.add_argument("--symbol", default="^KS200")
    p.add_argument("--date", default=None, help="YYYY-MM-DD (기본 오늘, 한국시간)")
    a = p.parse_args()
    today = pd.Timestamp(a.date) if a.date else pd.Timestamp.now(tz="Asia/Seoul").tz_localize(None).normalize()
    min_bars = fetch(a.symbol, "1m", 7)
    hour_bars = fetch(a.symbol, "60m", 60)
    print(build_report(min_bars, hour_bars, today))


if __name__ == "__main__":
    main()
