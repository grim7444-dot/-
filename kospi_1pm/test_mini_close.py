# -*- coding: utf-8 -*-
"""미니코스피 마감 규칙. 실행: python -m unittest -v (이 폴더에서)"""
import unittest
from datetime import date
from unittest import mock

import pandas as pd

import kospi_1pm_signal as m

DAY = date(2026, 12, 23)


def run(price, day=DAY):
    k = pd.DataFrame({"Close": [price]}, index=pd.DatetimeIndex([f"{day} 15:08"]).tz_localize("Asia/Seoul"))
    d = pd.DataFrame({"Open": [90.0, 100.0], "Close": [90.0, 100.0]}, index=[date(2026, 12, 21), date(2026, 12, 22)])
    with mock.patch.object(m, "intraday", return_value=k), mock.patch.object(m, "daily_filled", return_value=d):
        return m.mini_close_signal(day)


class MiniClose(unittest.TestCase):
    def test_states(self):
        for price, want in ((101.6, ("유력", "매수")), (98.4, ("유력", "매도")), (101.1, ("경계", "매수")),
                            (99.3, ("경계", "매도")), (100.3, ("없음", None))):
            r = run(price)
            self.assertEqual((r["state"], r["side"]), want, price)

    def test_expiry_day_is_skipped(self):
        self.assertTrue(m.is_expiry_day(date(2026, 12, 10)))
        self.assertFalse(m.is_expiry_day(date(2026, 12, 17)))
        self.assertTrue(m.is_expiry_day(date(2027, 5, 12)))      # 둘째 목요일 5/13 휴장 → 전날
        self.assertEqual(run(105, date(2026, 12, 10))["state"], "만기일")

    def test_failure_does_not_break_kosdaq_alert(self):
        kq = dict(signal="매수", chg=0.01, t=pd.Timestamp("2026-12-23 15:00"))
        k = pd.DataFrame({"Close": [1.0]}, index=pd.DatetimeIndex([f"{DAY} 15:00"]).tz_localize("Asia/Seoul"))
        with mock.patch.object(m, "compute_morning", side_effect=RuntimeError("x")), \
                mock.patch.object(m, "intraday", return_value=k), mock.patch.object(m, "kq_signal", return_value=kq), \
                mock.patch.object(m, "mini_close_signal", side_effect=RuntimeError("x")):
            t = m.report("kq", DAY)
        self.assertTrue(t.startswith(f"[{DAY} 15:16] 코스닥150 선물 신호: 매수"))
        self.assertIn("직접 확인", t)


if __name__ == "__main__":
    unittest.main()
