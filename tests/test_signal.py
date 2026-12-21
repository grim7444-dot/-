from datetime import time

import numpy as np
import pandas as pd

from morning_signal import SignalConfig, backtest, compute_signals


def make_day(date, start_px, drift, n=421, noise=0.0, seed=0):
    """08:45~15:45 1분봉 생성. drift는 분당 변화량."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range(f"{date} 08:45", periods=n, freq="1min")
    close = start_px + drift * np.arange(1, n + 1) + rng.normal(0, noise, n)
    open_ = np.r_[start_px, close[:-1]]
    return pd.DataFrame({
        "open": open_, "high": np.maximum(open_, close) + 0.05,
        "low": np.minimum(open_, close) - 0.05, "close": close, "volume": 100.0,
    }, index=idx)


def series(days):
    return pd.concat(days)


def test_uptrend_gives_up_signal():
    bars = series([make_day("2026-12-14", 350, 0.02), make_day("2026-12-15", 360, 0.03)])
    sig = compute_signals(bars)
    last = sig.iloc[-1]
    assert last["sig_ema"] == 1
    assert last["sig_orb"] == 1
    assert last["sig_vwap"] == 1
    assert last["sig_gap"] == 1          # 갭 상승 후 미충전
    assert last["direction"] == "상승"


def test_downtrend_gives_down_signal():
    bars = series([make_day("2026-12-14", 360, -0.02), make_day("2026-12-15", 345, -0.03)])
    last = compute_signals(bars).iloc[-1]
    assert last["sig_ema"] == -1
    assert last["direction"] == "하락"


def test_ema_needs_warmup():
    # 첫날 오전만으로는 5분봉 21개(105분)가 안 되므로 EMA는 중립
    bars = make_day("2026-12-15", 350, 0.03)
    first = compute_signals(bars).iloc[0]
    assert first["sig_ema"] == 0
    assert np.isnan(first["ema_slow"])


def test_no_lookahead():
    a = series([make_day("2026-12-14", 350, 0.02), make_day("2026-12-15", 360, 0.03)])
    b = a.copy()
    after = b.index > pd.Timestamp("2026-12-15 10:00")
    b.loc[after, ["open", "high", "low", "close"]] -= 50  # 오후 폭락
    cols = ["sig_gap", "sig_orb", "sig_vwap", "sig_ema", "score", "direction"]
    pd.testing.assert_frame_equal(compute_signals(a)[cols], compute_signals(b)[cols])


def test_backtest_counts_hits():
    bars = series([make_day(f"2026-12-{d}", 350 + d, 0.02, seed=d) for d in range(14, 19)])
    sig = compute_signals(bars, SignalConfig())
    res = backtest(sig)
    assert res["days"] == 5
    assert res["signal_days"] >= 1
    assert res["hit_rate"] == 1.0


def test_parse_yahoo_chart_converts_to_kst():
    from morning_signal.fetch_yahoo import parse_chart
    ts = int(pd.Timestamp("2026-12-15 00:00", tz="UTC").timestamp())  # = 09:00 KST
    payload = {"chart": {"result": [{"timestamp": [ts, ts + 300],
               "indicators": {"quote": [{"open": [1, None], "high": [2, None], "low": [0.5, None],
                                          "close": [1.5, None], "volume": [None, None]}]}}]}}
    df = parse_chart(payload, "5m")
    assert list(df.index) == [pd.Timestamp("2026-12-15 09:05")]  # 봉 종료 시각
    assert df["volume"].iloc[0] == 0


def test_parse_kis_rows():
    from morning_signal.fetch_kis import parse_rows
    rows = [
        {"stck_bsop_date": "20261215", "stck_cntg_hour": "090100", "futs_oprc": "360.10",
         "futs_hgpr": "360.50", "futs_lwpr": "360.00", "futs_prpr": "360.40", "cntg_vol": "120"},
        {"stck_bsop_date": "20261215", "stck_cntg_hour": "090000", "futs_oprc": "360.00",
         "futs_hgpr": "360.20", "futs_lwpr": "359.90", "futs_prpr": "360.10", "cntg_vol": "300"},
    ]
    df = parse_rows(rows)
    assert list(df.index) == [pd.Timestamp("2026-12-15 09:00"), pd.Timestamp("2026-12-15 09:01")]
    assert df.loc["2026-12-15 09:01", "close"] == 360.40
    assert df["volume"].sum() == 420


def test_incomplete_day_excluded_from_backtest():
    full = make_day("2026-12-14", 350, 0.02)
    partial = make_day("2026-12-15", 360, 0.03, n=200)  # 12:05에 끊긴 날
    sig = compute_signals(series([full, partial]))
    assert np.isnan(sig.iloc[-1]["after_return"])
    assert backtest(sig)["days"] == 1


def _one_trade_bars(path_after):
    """첫날 상승 추세(워밍업) + 둘째날 오전 상승 후 path_after 로 움직이는 1분봉."""
    warm = make_day("2026-12-14", 350, 0.02)
    morning = make_day("2026-12-15", 360, 0.03, n=76)       # 08:45 ~ 10:00
    last = morning["close"].iloc[-1]
    idx = pd.date_range("2026-12-15 10:01", periods=len(path_after), freq="1min")
    close = last + np.asarray(path_after, dtype=float)
    open_ = np.r_[last, close[:-1]]
    after = pd.DataFrame({"open": open_, "high": np.maximum(open_, close) + 0.05,
                          "low": np.minimum(open_, close) - 0.05, "close": close, "volume": 100.0}, index=idx)
    return series([warm, morning, after])


def test_fixed_stop_caps_loss():
    from morning_signal import simulate_trades
    path = list(np.linspace(0, -20, 345))                    # 이후 계속 하락 (~-5.4%)
    bars = _one_trade_bars(path)
    cfg = SignalConfig(min_last_bar=time(14, 0))
    sig = compute_signals(bars, cfg)
    assert sig.iloc[-1]["direction"] == "상승"
    no_stop = simulate_trades(bars, sig, cfg, None).iloc[-1]
    with_stop = simulate_trades(bars, sig, cfg, 0.01).iloc[-1]
    assert no_stop["ret"] < -0.04
    assert with_stop["stopped"]
    assert abs(with_stop["ret"] + 0.01) < 1e-9               # 정확히 -1%에서 청산


def test_stop_not_hit_keeps_close_exit():
    from morning_signal import simulate_trades
    bars = _one_trade_bars(list(np.linspace(0, 5, 345)))
    cfg = SignalConfig(min_last_bar=time(14, 0))
    sig = compute_signals(bars, cfg)
    t = simulate_trades(bars, sig, cfg, 0.01).iloc[-1]
    assert not t["stopped"] and t["ret"] > 0


def test_default_stop_is_orb():
    from morning_signal import simulate_trades
    bars = _one_trade_bars(list(np.linspace(0, -20, 345)))
    cfg = SignalConfig(min_last_bar=time(14, 0))
    sig = compute_signals(bars, cfg)
    default = simulate_trades(bars, sig, cfg).iloc[-1]
    orb = simulate_trades(bars, sig, cfg, "orb").iloc[-1]
    assert default["stopped"] and default["stop_px"] == sig.iloc[-1]["orb_low"]
    assert default["ret"] == orb["ret"]


def test_costs_reduce_return_exactly():
    from morning_signal import Costs, simulate_trades
    bars = _one_trade_bars(list(np.linspace(0, -20, 345)))
    cfg = SignalConfig(min_last_bar=time(14, 0))
    sig = compute_signals(bars, cfg)
    c = Costs(fee=0.0001, tick_size=0.02, slip_ticks=1, stop_slip_ticks=2)
    t = simulate_trades(bars, sig, cfg, 0.01, c).iloc[-1]
    entry, stop_px = t["entry"], t["stop_px"]
    expected = (stop_px - 0.04) / (entry + 0.02) - 1 - 0.0002   # 매수: 비싸게 사고 싸게 손절
    assert abs(t["ret"] - expected) < 1e-12
    assert abs(t["gross_ret"] + 0.01) < 1e-9


def test_hourly_config_uses_first_hour_direction():
    from morning_signal import hourly_config
    days = []
    for i, d in enumerate(pd.bdate_range("2026-11-02", "2026-12-15")):
        idx = pd.date_range(f"{d.date()} 10:00", periods=6, freq="60min")   # 봉 종료 시각
        close = 300 + i * 5 + np.arange(1, 7) * 0.5   # 매일 갭 상승(미충전)
        open_ = close - 0.5
        days.append(pd.DataFrame({"open": open_, "high": close + 0.1, "low": open_ - 0.1,
                                  "close": close, "volume": 1.0}, index=idx))
    sig = compute_signals(pd.concat(days), hourly_config())
    last = sig.iloc[-1]
    assert last["sig_open_dir"] == 1 and last["sig_gap"] == 1 and last["sig_orb"] == 0
    assert last["sig_ema"] == 1 and last["score"] == 2.0      # EMA는 계산되지만 가중치 0
    assert last["direction"] == "상승"


def test_short_only_skips_long_signals():
    from morning_signal import simulate_trades
    bars = _one_trade_bars(list(np.linspace(0, 5, 345)))
    cfg = SignalConfig(min_last_bar=time(14, 0))
    sig = compute_signals(bars, cfg)
    assert sig.iloc[-1]["direction"] == "상승"
    assert len(simulate_trades(bars, sig, cfg, sides=("하락",))) == 0
    assert len(simulate_trades(bars, sig, cfg)) >= 1


def test_today_report_shows_both_signals_separately():
    from morning_signal.today import build_report
    # 1분봉: 전일 + 당일(09:00 시작, 봉 종료 시각)
    def minute_day(date, start, drift, n=360):
        idx = pd.date_range(f"{date} 09:01", periods=n, freq="1min")
        close = start + drift * np.arange(1, n + 1)
        open_ = np.r_[start, close[:-1]]
        return pd.DataFrame({"open": open_, "high": np.maximum(open_, close) + 0.05,
                             "low": np.minimum(open_, close) - 0.05, "close": close, "volume": 1.0}, index=idx)
    mins = pd.concat([minute_day("2026-12-14", 400, 0.01), minute_day("2026-12-15", 395, -0.02, n=90)])
    hours = mins.resample("60min", label="right", closed="right").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
    rep = build_report(mins, hours, pd.Timestamp("2026-12-15"))
    assert "1) 기존 신호: ▼ 하락" in rep
    assert "2) 매도 전용 신호: ▼ 매도 발생" in rep
    assert "직전 거래일" not in rep or "12-14" in rep


def test_today_report_before_cutoff():
    from morning_signal.today import build_report
    idx = pd.date_range("2026-12-15 09:01", periods=30, freq="1min")
    df = pd.DataFrame({"open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}, index=idx)
    assert "아직 없습니다" in build_report(df, df, pd.Timestamp("2026-12-15"))
