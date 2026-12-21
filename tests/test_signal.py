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
