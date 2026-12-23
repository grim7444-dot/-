# -*- coding: utf-8 -*-
"""큰 기회 규칙: Yahoo 일봉에 거래일이 빠졌을 때의 계산. 실행: python -m unittest -v (이 폴더에서)"""
import unittest
from datetime import date
from unittest import mock

import pandas as pd

import kospi_1pm_signal as m

DAY = date(2026, 12, 23)
SEOUL, NY = "Asia/Seoul", "America/New_York"


def daily(tz, last_rows):
    """11/16~12/18 종가 100 고정 + last_rows {날짜: (시가, 종가)}"""
    rows = {d: (100.0, 100.0) for d in pd.bdate_range("2026-11-16", "2026-12-18")}
    rows.update({pd.Timestamp(d): v for d, v in last_rows.items()})
    return pd.DataFrame(list(rows.values()), columns=["Open", "Close"],
                        index=pd.DatetimeIndex(rows).tz_localize(tz))


def hourly(tz, days):
    """{날짜: (첫 봉 시가, 마지막 봉 종가)}"""
    idx, rows = [], []
    for d, (o, c) in days.items():
        idx += [pd.Timestamp(f"{d} 10:00", tz=tz), pd.Timestamp(f"{d} 14:00", tz=tz)]
        rows += [(o, o), (c, c)]
    return pd.DataFrame(rows, columns=["Open", "Close"], index=pd.DatetimeIndex(idx))


class FakeTicker:
    """네트워크(Yahoo)만 대신한다."""
    def __init__(self, d, h, meta):
        self.d, self.h, self.history_metadata = d, h, meta

    def history(self, interval, **kw):
        return (self.d if interval == "1d" else self.h).copy()


def tickers(kospi_open=100.53, spx_close=99.0, kospi_prev=100.0, hourly_empty=False):
    """12/22 일봉이 두 지수 모두 빠짐. 코스피 시간봉 종가는 동시호가 전 값(99.88)."""
    k = FakeTicker(daily(SEOUL, {"2026-12-21": (100, 102.3), "2026-12-23": (kospi_open, 101)}),
                   hourly(SEOUL, {"2026-12-21": (100, 102.1), "2026-12-22": (102, 99.88),
                                  "2026-12-23": (kospi_open, 101)}),
                   dict(chartPreviousClose=kospi_prev, regularMarketTime=pd.Timestamp("2026-12-23 09:16", tz=SEOUL)))
    s = FakeTicker(daily(NY, {"2026-12-21": (100, 100)}),
                   hourly(NY, {"2026-12-21": (100, 100), "2026-12-22": (100, spx_close)}),
                   dict(chartPreviousClose=100.0, regularMarketTime=pd.Timestamp("2026-12-21 16:00", tz=NY)))
    if hourly_empty:
        k.h = k.h.iloc[:0]
    return {"^KS11": k, "^GSPC": s}


class MissingDailyBar(unittest.TestCase):
    def status(self, **kw):
        t = tickers(**kw)
        with mock.patch.object(m.yf, "Ticker", side_effect=t.__getitem__):
            return m.big_status(DAY)

    def test_uses_last_night_us_session(self):
        v = self.status()["vals"]
        self.assertEqual(v["spx_date"], date(2026, 12, 22))
        self.assertAlmostEqual(v["spx"], -0.01)

    def test_gap_uses_official_previous_close(self):
        # 시간봉 종가(99.88)로 재면 +0.65%라 규칙 B가 잘못 켜진다
        b = self.status()
        self.assertAlmostEqual(b["vals"]["gap"], 0.0053)
        self.assertEqual(b["entries"], [])

    def test_rule_b_is_not_missed(self):
        self.assertEqual([e[0] for e in self.status(kospi_open=101.0)["entries"]], ["B"])

    def test_implausible_previous_close_is_ignored(self):
        self.assertAlmostEqual(self.status(kospi_prev=50.0)["vals"]["gap"], 100.53 / 99.88 - 1)

    def test_fails_loudly_when_days_cannot_be_checked(self):
        with self.assertRaisesRegex(RuntimeError, "시간봉"):
            self.status(hourly_empty=True)


if __name__ == "__main__":
    unittest.main()
