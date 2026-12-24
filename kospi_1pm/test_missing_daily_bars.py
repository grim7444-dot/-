# -*- coding: utf-8 -*-
"""Yahoo 일봉에 거래일이 빠졌을 때의 신호 계산. 실행: python -m unittest -v (이 폴더에서)"""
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


def one(tz, last_rows, hours, prev, at, price):
    return FakeTicker(daily(tz, last_rows), hourly(tz, hours),
                      dict(chartPreviousClose=prev, regularMarketTime=pd.Timestamp(at, tz=tz), regularMarketPrice=price))


class MorningSignalMissingBar(unittest.TestCase):
    """08:35. 전날(12/22) 일봉이 빠짐. 12/21만 보면 나스닥 +1%·금리 +5bp → 매도로 잘못 나온다."""
    def compute(self):
        us = {"2026-12-21": (100, 101.0)}
        t = {"^NDX": one(NY, us, {"2026-12-21": (100, 101.0), "2026-12-22": (101, 100.0)}, 101.0, "2026-12-22 17:15", 100.0),
             "^TNX": one(NY, {"2026-12-21": (100, 100.05)}, {"2026-12-21": (100, 100.05), "2026-12-22": (100, 100.0)},
                         100.05, "2026-12-22 14:00", 100.0),
             "^KS11": one(SEOUL, {"2026-12-21": (100, 100.0)}, {"2026-12-21": (100, 100.0), "2026-12-22": (100, 98.5)},
                          100.0, "2026-12-22 15:30", 98.0)}
        with mock.patch.object(m.yf, "Ticker", side_effect=t.__getitem__):
            return m.compute_morning(DAY)

    def test_signal_uses_last_night(self):
        r = self.compute()
        self.assertEqual((r["us_date"], r["signal"]), (date(2026, 12, 22), "매수"))

    def test_previous_korea_day_uses_official_close(self):
        # 장 시작 전에는 빠진 날이 Yahoo의 '현재' 거래일이다. 시간봉 종가 98.5가 아니라 98.0
        r = self.compute()
        self.assertAlmostEqual(r["kr_ret"], -0.02)
        self.assertIsNotNone(r["warn"])


class KosdaqMissingBar(unittest.TestCase):
    def test_compares_with_official_previous_close(self):
        # 12/21 종가 90이나 시간봉 종가 99.6과 비교하면 매수로 잘못 나온다
        t = one(SEOUL, {"2026-12-21": (90, 90.0)}, {"2026-12-21": (90, 90.0), "2026-12-22": (99, 99.6)},
                100.0, "2026-12-23 15:16", 99.8)
        k = pd.DataFrame({"Close": [99.8]}, index=pd.DatetimeIndex(["2026-12-23 15:15"]).tz_localize(SEOUL))
        with mock.patch.object(m.yf, "Ticker", return_value=t), mock.patch.object(m, "intraday", return_value=k):
            r = m.kq_signal(DAY)
        self.assertEqual((r["prev"], r["signal"]), (100.0, "매도"))


class EmptyDailyRow(unittest.TestCase):
    def test_row_without_close_is_filled(self):
        t = one(SEOUL, {"2026-12-21": (100, 100), "2026-12-22": (100, float("nan"))},
                {"2026-12-21": (100, 100), "2026-12-22": (100, 99.5)}, 99.4, "2026-12-23 09:10", 101)
        with mock.patch.object(m.yf, "Ticker", return_value=t):
            self.assertAlmostEqual(m.daily_filled("X").Close[date(2026, 12, 22)], 99.4)


if __name__ == "__main__":
    unittest.main()
