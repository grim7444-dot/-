"""Yahoo Finance 차트 API에서 분봉을 받아 CSV로 저장한다.

Yahoo에는 미니 코스피200 선물 분봉이 없으므로 코스피200 지수(^KS200)를 대용으로 쓴다.
  - 1m: 최근 약 30일까지(요청 1회에 최대 8일)
  - 5m: 최근 약 60일까지
시간은 한국시간(Asia/Seoul) **봉 종료 시각**으로 저장한다(Yahoo는 봉 시작 시각을 준다).
진행 중인 마지막 틱(봉 경계에 맞지 않는 시각)은 버린다.

  python3 -m morning_signal.fetch_yahoo out.csv --symbol ^KS200 --interval 5m --days 59
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.request

import pandas as pd

URL = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval={iv}&period1={p1}&period2={p2}&includePrePost=false"


def parse_chart(payload: dict, interval: str = "1m") -> pd.DataFrame:
    res = payload["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    idx = pd.to_datetime(res["timestamp"], unit="s", utc=True).tz_convert("Asia/Seoul").tz_localize(None)
    df = pd.DataFrame({k: q[k] for k in ("open", "high", "low", "close", "volume")}, index=idx)
    if interval == "1d":
        df.index = df.index.normalize()                 # 일봉은 날짜만
    else:
        step = pd.Timedelta(interval.replace("m", "min"))
        df = df[df.index == df.index.floor(step)]      # 진행 중 틱 제거
        df.index = df.index + step                      # 봉 종료 시각
    df.index.name = "datetime"
    return df.dropna(subset=["open", "high", "low", "close"]).fillna({"volume": 0})


def fetch(symbol: str, interval: str, days: int) -> pd.DataFrame:
    chunk = 7 if interval == "1m" else days
    end = int(time.time())
    start = end - days * 86400
    frames, p1 = [], start
    while p1 < end:
        p2 = min(p1 + chunk * 86400, end)
        req = urllib.request.Request(URL.format(sym=urllib.request.quote(symbol), iv=interval, p1=p1, p2=p2),
                                     headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            frames.append(parse_chart(json.load(r), interval))
        p1 = p2
    df = pd.concat(frames)
    return df[~df.index.duplicated()].sort_index()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("out")
    p.add_argument("--symbol", default="^KS200")
    p.add_argument("--interval", default="5m", choices=["1m", "2m", "5m", "15m", "30m", "60m", "1d"])
    p.add_argument("--days", type=int, default=59)
    a = p.parse_args()
    df = fetch(a.symbol, a.interval, a.days)
    df.to_csv(a.out)
    print(f"{len(df)}봉, {df.index[0]} ~ {df.index[-1]} -> {a.out}")


if __name__ == "__main__":
    main()
