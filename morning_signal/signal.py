"""미니 코스피200 선물 분봉으로 오전 방향성 신호를 계산한다.

판단 시점(cutoff, 기본 10:00)까지의 데이터만 쓴다(미래 데이터 사용 없음).
구성 요소는 각각 +1(상승) / 0(중립) / -1(하락)로 점수화하고 가중합한다.

  gap  : 전일 종가 대비 시가 갭. cutoff까지 갭을 메우지 못했을 때만 갭 방향
  orb  : 개장 후 N분 고가·저가 범위를 cutoff 가격이 돌파한 방향
  vwap : cutoff 가격이 당일 VWAP 위/아래
  ema  : 빠른 EMA vs 느린 EMA 정배열/역배열 + 가격 위치 + 느린 EMA 기울기.
         2년 검증에서 우위가 없어 기본 가중치 0(값은 계산·출력). --ema-weight로 다시 켤 수 있음
  open_dir : 판단 시점 가격이 당일 시가 위/아래 (분봉 기본 설정에서는 가중치 0)

1시간봉처럼 판단 시점까지 봉이 하나뿐인 데이터는 hourly_config()를 쓴다.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import time

import pandas as pd


@dataclass
class SignalConfig:
    session_open: time = time(8, 45)    # KRX 지수선물 정규장 시작
    cutoff: time = time(10, 0)          # 오전 신호 판단 시점
    orb_minutes: int = 15               # 시초가 범위 길이(분)
    gap_threshold: float = 0.002        # 갭 판정 최소 비율(0.2%)
    ema_timeframe: str = "5min"         # EMA 계산용 봉 주기
    ema_fast: int = 9
    ema_slow: int = 21
    ema_slope_bars: int = 3             # 느린 EMA 기울기를 볼 봉 수
    weights: dict = field(default_factory=lambda: {"gap": 1.0, "orb": 1.0, "vwap": 1.0, "ema": 0.0, "open_dir": 0.0})
    threshold: float = 2.0              # |점수| >= threshold 이면 방향 확정
    min_last_bar: time = time(14, 30)   # 마지막 봉이 이보다 이르면 미완성 날로 보고 결과 제외


def hourly_config(**kw) -> SignalConfig:
    """1시간봉용 설정: 10:00 판단 시점에 봉이 하나(09~10시)뿐이므로 ORB·VWAP 대신
    첫 1시간 방향(open_dir)을 쓴다(갭과 둘 다 같은 방향일 때 신호). EMA는 1시간봉으로 계산만 한다.
    ORB 손절은 첫 1시간 저가/고가."""
    base = dict(session_open=time(9, 0), cutoff=time(10, 0), orb_minutes=60, ema_timeframe="60min",
                weights={"gap": 1.0, "orb": 0.0, "vwap": 0.0, "ema": 0.0, "open_dir": 1.0})
    base.update(kw)
    return SignalConfig(**base)


@dataclass
class MorningSignal:
    date: pd.Timestamp
    price: float                         # cutoff 시점 가격
    components: dict
    ema_fast: float
    ema_slow: float
    vwap: float
    score: float
    direction: str                       # "상승" / "하락" / "중립"
    orb_high: float = float("nan")
    orb_low: float = float("nan")

    def to_dict(self) -> dict:
        d = asdict(self)
        comps = d.pop("components")
        d.update({f"sig_{k}": v for k, v in comps.items()})
        return d


REQUIRED = ["open", "high", "low", "close", "volume"]


def load_csv(path: str) -> pd.DataFrame:
    """datetime,open,high,low,close,volume 형식의 분봉 CSV를 읽는다."""
    df = pd.read_csv(path)
    dt_col = next((c for c in df.columns if c.lower() in ("datetime", "date", "time", "timestamp")), df.columns[0])
    df[dt_col] = pd.to_datetime(df[dt_col])
    df = df.set_index(dt_col).sort_index()
    df.columns = [c.lower() for c in df.columns]
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise ValueError(f"CSV에 필요한 컬럼이 없습니다: {missing}")
    return df[REQUIRED].astype(float)


def _sign(x: float, eps: float = 0.0) -> int:
    return 1 if x > eps else (-1 if x < -eps else 0)


def _ema_frame(bars: pd.DataFrame, cfg: SignalConfig) -> pd.DataFrame:
    """여러 날에 걸쳐 연속으로 EMA를 계산한다(전일 데이터로 워밍업)."""
    rs = bars["close"].resample(cfg.ema_timeframe, label="right", closed="right").last().dropna()
    return pd.DataFrame({
        "close": rs,
        "fast": rs.ewm(span=cfg.ema_fast, adjust=False).mean(),
        "slow": rs.ewm(span=cfg.ema_slow, adjust=False).mean(),
    })


def ema_component(ema: pd.DataFrame, cutoff_ts: pd.Timestamp, cfg: SignalConfig) -> tuple[int, float, float]:
    upto = ema.loc[:cutoff_ts]
    if len(upto) < cfg.ema_slow:
        return 0, float("nan"), float("nan")
    fast, slow, price = upto["fast"].iloc[-1], upto["slow"].iloc[-1], upto["close"].iloc[-1]
    slope = slow - upto["slow"].iloc[-1 - cfg.ema_slope_bars]
    if fast > slow and price > fast and slope > 0:
        sig = 1
    elif fast < slow and price < fast and slope < 0:
        sig = -1
    else:
        sig = 0
    return sig, float(fast), float(slow)


def compute_day_signal(bars: pd.DataFrame, day, prev_close: float | None,
                       cfg: SignalConfig, ema: pd.DataFrame | None = None) -> MorningSignal | None:
    day = pd.Timestamp(day).normalize()
    start = day + pd.Timedelta(hours=cfg.session_open.hour, minutes=cfg.session_open.minute)
    cutoff_ts = day + pd.Timedelta(hours=cfg.cutoff.hour, minutes=cfg.cutoff.minute)
    morning = bars.loc[start:cutoff_ts]
    if morning.empty:
        return None
    if ema is None:
        ema = _ema_frame(bars.loc[:cutoff_ts], cfg)

    open_px = morning["open"].iloc[0]
    price = morning["close"].iloc[-1]
    comps: dict[str, int] = {}

    # 1) 갭: 메워지지 않은 갭만 인정
    if prev_close and prev_close > 0:
        gap = open_px / prev_close - 1
        if abs(gap) >= cfg.gap_threshold:
            filled = morning["low"].min() <= prev_close if gap > 0 else morning["high"].max() >= prev_close
            comps["gap"] = 0 if filled else _sign(gap)
        else:
            comps["gap"] = 0
    else:
        comps["gap"] = 0

    # 2) 시초가 범위 돌파
    orb = morning.loc[:start + pd.Timedelta(minutes=cfg.orb_minutes)]
    orb_high, orb_low = orb["high"].max(), orb["low"].min()
    comps["orb"] = 1 if price > orb_high else (-1 if price < orb_low else 0)

    # 3) VWAP
    typical = (morning["high"] + morning["low"] + morning["close"]) / 3
    vol = morning["volume"].sum()
    vwap = float((typical * morning["volume"]).sum() / vol) if vol > 0 else float(typical.mean())
    comps["vwap"] = _sign(price - vwap)

    # 4) 시가 대비 방향
    comps["open_dir"] = _sign(price - open_px)

    # 5) EMA
    comps["ema"], ema_f, ema_s = ema_component(ema, cutoff_ts, cfg)

    score = sum(cfg.weights.get(k, 1.0) * v for k, v in comps.items())
    direction = "상승" if score >= cfg.threshold else ("하락" if score <= -cfg.threshold else "중립")
    return MorningSignal(day, float(price), comps, ema_f, ema_s, vwap, float(score), direction,
                         float(orb_high), float(orb_low))


def compute_signals(bars: pd.DataFrame, cfg: SignalConfig | None = None) -> pd.DataFrame:
    """모든 거래일의 오전 신호와 당일 결과(cutoff 이후 종가 방향)를 계산한다."""
    cfg = cfg or SignalConfig()
    ema = _ema_frame(bars, cfg)  # 연속 계산이지만 ema_component가 cutoff까지로 잘라 쓰므로 미래 참조 없음
    rows, prev_close = [], None
    for day, day_bars in bars.groupby(bars.index.normalize()):
        sig = compute_day_signal(bars, day, prev_close, cfg, ema)
        if sig is not None:
            row = sig.to_dict()
            day_close = float(day_bars["close"].iloc[-1])
            row["day_close"] = day_close
            complete = day_bars.index[-1].time() >= cfg.min_last_bar
            row["after_return"] = day_close / sig.price - 1 if complete else float("nan")
            rows.append(row)
        prev_close = float(day_bars["close"].iloc[-1])
    return pd.DataFrame(rows).set_index("date") if rows else pd.DataFrame()


def backtest(signals: pd.DataFrame) -> dict:
    """방향 신호가 cutoff 이후 종가 방향과 얼마나 맞았는지 집계한다."""
    signals = signals.dropna(subset=["after_return"])
    if signals.empty:
        return {"days": 0}
    active = signals[signals["direction"] != "중립"]
    sign = active["direction"].map({"상승": 1, "하락": -1})
    pnl = sign * active["after_return"]
    result = {
        "days": len(signals),
        "signal_days": len(active),
        "hit_rate": float((pnl > 0).mean()) if len(active) else float("nan"),
        "avg_return": float(pnl.mean()) if len(active) else float("nan"),
    }
    for comp in ("gap", "orb", "vwap", "ema", "open_dir"):
        col = f"sig_{comp}"
        s = signals[signals[col] != 0]
        result[f"{comp}_hit_rate"] = float(((s[col] * s["after_return"]) > 0).mean()) if len(s) else float("nan")
    return result


@dataclass
class Costs:
    """매매 비용 가정. 기본값은 미니 코스피200 선물 온라인 매매 기준의 대략적인 추정치."""
    fee: float = 0.00003            # 편도 수수료(거래대금 대비, 0.003%)
    tick_size: float = 0.02         # 호가 단위(포인트)
    slip_ticks: float = 1.0         # 진입·마감 청산 때 편도 슬리피지(틱)
    stop_slip_ticks: float = 2.0    # 손절 체결 때 슬리피지(틱)


def simulate_trades(bars: pd.DataFrame, signals: pd.DataFrame, cfg: SignalConfig | None = None,
                    stop: float | str | None = "orb", costs: Costs | None = None,
                    sides: tuple = ("상승", "하락")) -> pd.DataFrame:
    """신호 방향으로 판단 시점 가격에 진입해 손절 또는 장 마감에 청산한다.

    stop
      "orb"     : 시초가 범위 반대편 (매수는 ORB 저가, 매도는 ORB 고가). 기본값
      float     : 진입가 대비 고정 비율 손절 (0.01 = 1%)
      None      : 손절 없음(장 마감 청산)

    봉 안에서 손절가를 건드리면 손절가에 체결된 것으로 본다. 봉 시가가 이미 손절가를
    넘어 있으면 시가에 체결(불리한 쪽). costs를 주면 슬리피지만큼 불리하게 체결하고
    수수료를 양쪽에서 뺀다(ret). 비용 전 수익은 gross_ret에 남긴다.
    sides로 매매할 방향을 고른다. ("하락",)이면 매도 신호만 매매.
    """
    cfg = cfg or SignalConfig()
    rows = []
    for day, sig in signals.dropna(subset=["after_return"]).iterrows():
        if sig["direction"] == "중립" or sig["direction"] not in sides:
            continue
        side = 1 if sig["direction"] == "상승" else -1
        entry = sig["price"]
        cutoff_ts = pd.Timestamp(day).normalize() + pd.Timedelta(hours=cfg.cutoff.hour, minutes=cfg.cutoff.minute)
        after = bars.loc[cutoff_ts + pd.Timedelta(seconds=1): pd.Timestamp(day).normalize() + pd.Timedelta(days=1, seconds=-1)]
        if stop is None:
            stop_px = None
        elif stop == "orb":
            stop_px = sig["orb_low"] if side == 1 else sig["orb_high"]
            if (side == 1 and stop_px >= entry) or (side == -1 and stop_px <= entry):
                stop_px = None   # 진입가가 범위 안쪽이면 ORB 손절 불가 -> 마감 청산
        else:
            stop_px = entry * (1 - side * float(stop))
        exit_px, exit_time, stopped = (after["close"].iloc[-1] if len(after) else entry), \
            (after.index[-1] if len(after) else cutoff_ts), False
        if stop_px is not None:
            for ts, b in after.iterrows():
                hit = b["low"] <= stop_px if side == 1 else b["high"] >= stop_px
                if hit:
                    gapped = b["open"] < stop_px if side == 1 else b["open"] > stop_px
                    exit_px, exit_time, stopped = (b["open"] if gapped else stop_px), ts, True
                    break
        gross = side * (exit_px / entry - 1)
        if costs is not None:
            t = costs.tick_size
            entry_fill = entry + side * costs.slip_ticks * t
            exit_fill = exit_px - side * (costs.stop_slip_ticks if stopped else costs.slip_ticks) * t
            net = side * (exit_fill / entry_fill - 1) - 2 * costs.fee
        else:
            net = gross
        rows.append({"date": day, "direction": sig["direction"], "entry": entry, "stop_px": stop_px,
                     "exit": float(exit_px), "exit_time": exit_time, "stopped": stopped,
                     "gross_ret": gross, "ret": net})
    return pd.DataFrame(rows).set_index("date") if rows else pd.DataFrame(columns=["ret", "stopped"])


def summarize_trades(trades: pd.DataFrame) -> dict:
    if trades.empty:
        return {"trades": 0}
    r = trades["ret"]
    wins, losses = r[r > 0], r[r <= 0]
    equity = (1 + r).cumprod()
    return {
        "trades": len(r),
        "win_rate": float((r > 0).mean()),
        "stopped": int(trades["stopped"].sum()),
        "avg_return": float(r.mean()),
        "total_return": float(equity.iloc[-1] - 1),
        "worst": float(r.min()),
        "payoff": float(wins.mean() / -losses.mean()) if len(wins) and len(losses) and losses.mean() < 0 else float("nan"),
        "max_drawdown": float((equity / equity.cummax() - 1).min()),
    }
