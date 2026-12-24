# -*- coding: utf-8 -*-
"""가짜 키움 서버로 하루 흐름을 끝까지 돌려 본다. 실행: python -m unittest test_spy_test"""
import csv
import json
import os
import re
import sys
import tempfile
import threading
import time
import unittest
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

from websockets.sync.server import serve

import spy_test as s

DAY = date(2026, 12, 23)   # 수요일


class FakeRest(BaseHTTPRequestHandler):
    calls = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeRest.calls.append((self.path, body))
        if self.path == "/oauth2/token":
            ok = body["appkey"] == self.server.good_key
            out = {"token": "T", "return_code": 0} if ok else {"return_code": 3, "return_msg": self.server.refusal}
        elif self.path == "/api/us/stkinfo":
            out = {"list": [{"stex_tp": "NA", "stk_cd": "SPY"}], "return_code": 0}
        else:
            out = {"result_list": [], "return_code": 0}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


class FakeKiwoom:
    """첫 연결은 도중에 끊는다. 가격은 12시 전 600, 이후 조금씩 오른다."""

    def __init__(self):
        self.got, self.connections = [], 0

    def handle(self, ws):
        self.connections += 1
        first = self.connections == 1
        self.got.append(json.loads(ws.recv()))
        ws.send(json.dumps({"trnm": "LOGIN", "return_code": 0}))
        self.got.append(json.loads(ws.recv()))
        ws.send(json.dumps({"trnm": "REG", "return_code": 0}))
        ws.send(json.dumps({"trnm": "PING"}))
        self.got.append(json.loads(ws.recv()))
        try:
            for i in range(100000):
                t = s.now()
                price = 600 + max(0, (t - s.at(DAY, s.BASE_T)).total_seconds()) / 1000
                sent = (t - timedelta(hours=14, seconds=2)).strftime("%H%M%S")
                ws.send(json.dumps({"trnm": "REAL", "data": [{"type": "FE", "item": "SPY", "stexTp": "NA", "values": {
                    "10": f"-{price:.4f}", "20": sent, "27": f"-{price + .01:.4f}", "28": f"-{price - .01:.4f}", "290": "1"}}]}))
                time.sleep(0.01)
                if first and i == 50:
                    return
        except Exception:
            pass


class DayFlow(unittest.TestCase):
    def setUp(self):
        self.saved = {k: getattr(s, k) for k in (
            "now", "SERVERS", "PHONE_FILE", "PHONE_URL", "RESULT_DIR", "yahoo_bars", "sync_clock", "SLEEP_COMPARE")}
        self.rest, self.mock = self.rest_server("real"), self.rest_server("mock")
        self.kiwoom = FakeKiwoom()
        self.ws = serve(self.kiwoom.handle, "127.0.0.1", 0)
        threading.Thread(target=self.ws.serve_forever, daemon=True).start()
        ws_url = f"ws://127.0.0.1:{self.ws.socket.getsockname()[1]}"
        s.SERVERS = {"실전투자": (f"http://127.0.0.1:{self.rest.server_port}", ws_url),
                     "모의투자": (f"http://127.0.0.1:{self.mock.server_port}", ws_url)}
        s.RESULT_DIR = tempfile.mkdtemp()
        s.PHONE_FILE = os.path.join(s.RESULT_DIR, "topic.txt")
        s.PHONE_URL = f"http://127.0.0.1:{self.rest.server_port}/phone"
        s.sync_clock = lambda: 0.4
        s.SLEEP_COMPARE = 0.05
        start, real = datetime.combine(DAY, s.dtime(11, 50), s.KST), time.monotonic()
        s.now = lambda: start + timedelta(seconds=(time.monotonic() - real) * 600)   # 600배속

    def rest_server(self, good_key):
        server = HTTPServer(("127.0.0.1", 0), FakeRest)
        server.good_key, server.refusal = good_key, "[8030:투자구분(실전/모의)이 달라서 Appkey를 사용할수가 없습니다]"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(s, k, v)
        self.ws.shutdown()

    def fake_yahoo(self, es):
        def bars(symbol):
            delay = {"ES=F": 10, "^N225": 20, "JPY=X": 0}[symbol]
            slope = {"ES=F": es, "^N225": 1, "JPY=X": 1}[symbol]
            end = s.now() - timedelta(minutes=delay)
            t0 = s.at(DAY, s.dtime(9, 0))
            return [(t0 + timedelta(minutes=i), 1000 + slope * i) for i in range(400)
                    if t0 + timedelta(minutes=i) <= end]
        s.yahoo_bars = bars

    def run_day(self, es):
        self.fake_yahoo(es)
        job = s.Day(("mock", "x", "모의투자"))
        job.start()
        job.join(40)
        self.assertTrue(job.done)
        with open(os.path.join(s.RESULT_DIR, "results.csv"), encoding="utf-8-sig") as f:
            return job, list(csv.DictReader(f))[-1]

    def test_full_day(self):
        job, row = self.run_day(es=1)
        self.assertIn("닛케이도 상승이면 매수", job.title)   # 닛케이는 20분 늦어 13시에는 모름
        self.assertEqual(row["SPY와선물_방향같음"], "같음")
        self.assertEqual(row["연결끊김"], "1")               # 끊긴 뒤 다시 붙었다
        self.assertAlmostEqual(float(row["SPY_변화%"]), 0.6, delta=0.03)
        self.assertLessEqual(float(row["SPY_지연초"]), 30)    # 배속 때문에 여유를 둔다
        login, reg, ping = self.kiwoom.got[:3]
        self.assertEqual(login, {"trnm": "LOGIN", "token": "T"})
        self.assertEqual(reg["data"], [{"item": [{"jmcode": "SPY", "stex_tp": "NA"}], "type": ["FE"]}])
        self.assertEqual(ping, {"trnm": "PING"})

    def test_phone_message_holds_only_the_result(self):
        FakeRest.calls.clear()
        self.assertFalse(s.phone_send("t", ["x"]))           # 켜지 않으면 아무것도 보내지 않는다
        self.assertEqual(FakeRest.calls, [])
        topic = s.phone_on()
        self.assertEqual(topic, s.phone_on())
        self.assertTrue(s.phone_send("t", ["x"]))
        path, body = FakeRest.calls[-1]
        self.assertEqual((path, set(body), body["topic"]), ("/phone", {"topic", "title", "message", "priority"}, topic))
        self.assertIn("매매 기준이 아닙니다", body["message"])

    def test_opposite_futures(self):
        s.phone_on()
        s.PHONE_URL = "http://127.0.0.1:1/"                  # 휴대폰 전송이 안 돼도 기록은 남아야 한다
        _, row = self.run_day(es=-1)
        self.assertEqual(row["SPY와선물_방향같음"], "다름")
        self.assertEqual((row["신호_SPY"], row["신호_선물"]), ("매수", "관망"))

    def test_ip_error_has_hint(self):
        self.mock.refusal = "[8050:지정단말기 인증에 실패했습니다]"
        with self.assertRaisesRegex(s.KiwoomError, "IP 주소"):
            s.find_server("other", "x")

    def test_key_type_is_detected(self):
        self.assertEqual([s.find_server("real", "x"), s.find_server("mock", "x")], ["실전투자", "모의투자"])


class Rules(unittest.TestCase):
    def tick(self, h, m, sec, price):
        return (datetime(2026, 12, 23, h, m, sec, tzinfo=s.KST), price, price - .01, price + .01, 1, "")

    def test_uses_last_trade_before_each_hour(self):
        r = s.spy_summary([self.tick(11, 59, 50, 100), self.tick(12, 0, 0, 105),
                           self.tick(12, 59, 59, 101), self.tick(13, 0, 0, 50)], DAY)
        self.assertEqual((r["p0"], r["p1"], r["ticks"]), (100, 101, 2))

    def test_no_trades(self):
        self.assertIsNone(s.spy_summary([], DAY)["chg"])
        head, _ = s.result_text(s.spy_summary([], DAY), 0.1, 0.1, True)
        self.assertIn("판단 못함", head)

    def test_agree(self):
        self.assertEqual([s.agree(1, 1), s.agree(-1, -1), s.agree(1, 0), s.agree(1, None)], ["매수", "매도", "관망", None])

    def test_delay_ignores_time_zone(self):
        t = datetime(2026, 12, 23, 13, 0, 5, tzinfo=s.KST)
        self.assertEqual([s.delay_seconds(t, x) for x in ("130003", "230003", "124503", "130006")], [2, 2, 902, -1])

    def test_no_order_calls(self):
        with open(s.__file__, encoding="utf-8") as f:
            src = f.read()
        self.assertEqual(set(re.findall(r"/api/[a-z]+/\w+", src)),
                         {"/api/us/websocket", "/api/us/stkinfo", "/api/us/chart"})


@unittest.skipUnless(sys.platform == "win32", "Windows 전용")
class Keys(unittest.TestCase):
    def test_round_trip(self):
        s.KEY_DIR = tempfile.mkdtemp()
        s.KEY_FILE = os.path.join(s.KEY_DIR, "keys.dat")
        s.save_keys("app-key-1", "secret-2", "모의투자")
        with open(s.KEY_FILE, "rb") as f:
            self.assertNotIn(b"secret-2", s.base64.b64decode(f.read()))
        self.assertEqual(s.load_keys(), ["app-key-1", "secret-2", "모의투자"])


if __name__ == "__main__":
    unittest.main()
