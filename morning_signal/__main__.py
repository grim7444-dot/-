import argparse
from datetime import time

from .signal import Costs, SignalConfig, hourly_config, backtest, compute_signals, load_csv, simulate_trades, summarize_trades


def _t(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def main() -> None:
    p = argparse.ArgumentParser(description="미니 코스피200 선물 오전 방향성 신호")
    p.add_argument("csv", help="분봉 CSV (datetime,open,high,low,close,volume)")
    p.add_argument("--open", default="08:45", help="장 시작 (선물 08:45, 지수 09:00)")
    p.add_argument("--cutoff", default="10:00", help="판단 시점 (기본 10:00)")
    p.add_argument("--orb", type=int, default=15, help="시초가 범위(분)")
    p.add_argument("--ema-fast", type=int, default=9)
    p.add_argument("--ema-slow", type=int, default=21)
    p.add_argument("--ema-tf", default="5min", help="EMA 봉 주기 (예: 1min, 5min)")
    p.add_argument("--stop", default="orb",
                   help="손절: orb(시초가 범위 반대편, 기본), 퍼센트(예: 1.5 = 1.5%%), none(손절 없음)")
    p.add_argument("--fee", type=float, default=0.003, help="편도 수수료 %% (기본 0.003)")
    p.add_argument("--slip", type=float, default=1, help="진입·청산 슬리피지 틱 (기본 1)")
    p.add_argument("--stop-slip", type=float, default=2, help="손절 슬리피지 틱 (기본 2)")
    p.add_argument("--tick", type=float, default=0.02, help="호가 단위 포인트 (미니 코스피 0.02)")
    p.add_argument("--no-costs", action="store_true", help="수수료·슬리피지 없이 계산")
    p.add_argument("--ema-weight", type=float, default=0.0, help="EMA 가중치 (기본 0 = 신호에 미반영)")
    p.add_argument("--short-only", action="store_true", help="매도 신호만 매매(검증 중인 가설)")
    p.add_argument("--hourly", action="store_true", help="1시간봉 데이터용 설정(첫 1시간 방향 + 갭 + 1시간봉 EMA)")
    p.add_argument("--last", type=int, default=10, help="최근 며칠 신호를 출력할지")
    a = p.parse_args()

    if a.hourly:
        cfg = hourly_config(ema_fast=a.ema_fast, ema_slow=a.ema_slow)
    else:
        cfg = SignalConfig(session_open=_t(a.open), cutoff=_t(a.cutoff), orb_minutes=a.orb, ema_fast=a.ema_fast,
                           ema_slow=a.ema_slow, ema_timeframe=a.ema_tf)
    cfg.weights["ema"] = a.ema_weight
    bars = load_csv(a.csv)
    sig = compute_signals(bars, cfg)
    if sig.empty:
        print("신호를 계산할 데이터가 없습니다.")
        return
    cols = ["price", "sig_gap", "sig_orb", "sig_vwap", "sig_open_dir", "sig_ema", "ema_fast", "ema_slow", "score", "direction"]
    print(sig[cols].tail(a.last).round(2).to_string())
    print()
    for k, v in backtest(sig).items():
        print(f"{k:>15}: {v:.3f}" if isinstance(v, float) else f"{k:>15}: {v}")

    stops = [None] if a.stop.lower() == "none" else [None, a.stop.lower()]
    costs = None if a.no_costs else Costs(a.fee / 100, a.tick, a.slip, a.stop_slip)
    print("\n매매 시뮬레이션 (신호 시점 진입, 손절 또는 마감 청산"
          + (", 매도 신호만" if a.short_only else "")
          + (", 비용 없음)" if costs is None else f", 수수료 편도 {a.fee}%, 슬리피지 {a.slip}틱/손절 {a.stop_slip}틱)"))
    for st in stops:
        stop = None if st is None else ("orb" if st == "orb" else float(st) / 100)
        sides = ("하락",) if a.short_only else ("상승", "하락")
        res = summarize_trades(simulate_trades(bars, sig, cfg, stop, costs, sides))
        label = "손절 없음" if st is None else ("ORB 반대편" if st == "orb" else f"손절 {st}%")
        print(f"  [{label}] " + ", ".join(f"{k} {v:.3f}" if isinstance(v, float) else f"{k} {v}" for k, v in res.items()))


if __name__ == "__main__":
    main()

