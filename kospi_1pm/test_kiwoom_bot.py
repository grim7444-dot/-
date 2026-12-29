# -*- coding: utf-8 -*-
"""kiwoom_bot.BotCore 시험: 가짜 시계·가격·신호로 하루를 돌려 본다 (키움 없이).  python test_kiwoom_bot.py"""
import csv
import os
import sys
import tempfile
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kiwoom_bot as B


class FakeSignals:
    def __init__(self, answers):
        self.answers, self.q, self.asked = answers, [], []

    def request(self, kind):
        self.asked.append(kind)
        ans = self.answers.get(kind)
        if isinstance(ans, list):
            ans = ans.pop(0) if ans else None
        if ans is not None:
            self.q.append((kind, ans))

    def poll(self):
        out, self.q = self.q, []
        return out


class FakeBroker:
    def __init__(self):
        self.orders = []

    def order(self, delta, why):
        self.orders.append(delta)


def run_day(answers, prices, cfg_over=None, start="08:30", end="15:30", day="2027-01-05"):
    """prices: [(HH:MM:SS, px)]. 그 시각부터 그 가격이 매초 들어온다고 본다(09:00~15:45만)."""
    tmp = tempfile.mkdtemp()
    clock = {"t": datetime.fromisoformat(f"{day}T{start}:00").replace(tzinfo=B.KST)}
    cfg = dict(B.DEFAULTS, **(cfg_over or {}))
    msgs = []
    core = B.BotCore(cfg, FakeBroker(), FakeSignals(answers), now_fn=lambda: clock["t"], notify=msgs.append,
                     state_file=os.path.join(tmp, "s.json"), trades_file=os.path.join(tmp, "t.csv"),
                     stop_file=os.path.join(tmp, "STOP"))
    end_t = datetime.fromisoformat(f"{day}T{end}:00").replace(tzinfo=B.KST)
    pts = sorted(prices)
    px = None
    while clock["t"] <= end_t:
        hhmmss = clock["t"].strftime("%H:%M:%S")
        while pts and pts[0][0] <= hhmmss:
            px = pts.pop(0)[1]
        if px is not None and "09:00:00" <= hhmmss <= "15:45:00":
            core.on_price(px)
        core.step()
        clock["t"] += timedelta(seconds=1)
    rows = []
    if os.path.exists(core.trades_file):
        with open(core.trades_file, encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
    return core, rows, msgs, tmp


def check(name, cond):
    print(("OK   " if cond else "FAIL ") + name)
    if not cond:
        check.failed = True


check.failed = False


def buy(g="정식"):
    return dict(ready=True, side="매수", grade=g, info="x")


def sell():
    return dict(ready=True, side="매도", grade="정식", info="x")


none = dict(ready=True, side=None, grade=None, info="x")

# 1) 오전 매수 → 15:15 청산, 13시 관망
core, rows, msgs, _ = run_day({"morning": buy(), "pm": [dict(ready=False), none]},
                              [("09:00:00", 800.0), ("12:00:00", 806.0), ("15:10:00", 805.0)])
check("오전 매수 1건 기록", len(rows) == 1 and rows[0]["rule"] == "오전" and rows[0]["side"] == "매수")
check("오전 손익 +5pt, 15:15 청산", rows and rows[0]["pt"] == "5.00" and rows[0]["note"] == "15:15 청산")
check("주문 +1 → -1", core.broker.orders == [1, -1])
check("13시 관망 알림", any("관망" in m for m in msgs))

# 2) 10시 손절: 매도 800 진입, 10:00에 805 (0.625% 반대)
core, rows, msgs, _ = run_day({"morning": sell(), "pm": none}, [("09:00:00", 800.0), ("09:50:00", 805.0)])
check("10시 손절", len(rows) == 1 and rows[0]["note"] == "10시 손절" and rows[0]["pt"] == "-5.00")

# 3) 13시 매수: 데이터가 늦게 와서 13:01:30에 진입, 13:00 가격도 기록
core, rows, msgs, _ = run_day({"morning": none, "pm": [dict(ready=False), buy()]},
                              [("09:00:00", 800.0), ("13:00:00", 801.0), ("13:01:00", 802.0), ("15:00:00", 806.0)])
r = rows[0] if rows else {}
check("13시 매수 진입·청산, 13:00 가격 801", len(rows) == 1 and r.get("rule") == "13시" and r.get("ref_px") == "801.00")
check("13시 진입가 = 판단 시점 가격 802", r.get("entry_px") == "802.00" and r.get("pt") == "4.00")

# 4) 하루 손실 한도 10pt
core, rows, msgs, _ = run_day({"morning": buy(), "pm": none},
                              [("09:00:00", 800.0), ("10:30:00", 795.0), ("11:00:00", 789.0)])
check("손실 한도 → 청산·중지", core.halted and rows and "손실 한도" in rows[0]["note"])

# 5) STOP 파일
core, rows, msgs, tmp = run_day({"morning": buy(), "pm": none}, [("09:00:00", 800.0)], end="09:10")
open(os.path.join(tmp, "STOP"), "w").close()
core.step()
check("STOP 파일 → 청산·중지", core.halted and not core.legs)

# 6) 보조 신호 끔
core, rows, msgs, _ = run_day({"morning": buy("보조"), "pm": none}, [("09:00:00", 800.0)],
                              cfg_over=dict(morning_weak=False))
check("보조 신호를 끄면 진입 안 함", not rows and core.broker.orders == [])

# 7) 가격이 안 들어오면 진입 안 함
core, rows, msgs, _ = run_day({"morning": buy(), "pm": none}, [])
check("가격 없으면 오전 진입 포기", not rows and any("포기" in m for m in msgs))

# 8) 최대 보유: 오전 매수 2계약 + 13시 매수 → 13시 거절
core, rows, msgs, _ = run_day({"morning": buy(), "pm": buy()}, [("09:00:00", 800.0)],
                              cfg_over=dict(qty=2, max_qty=2))
check("최대 보유 초과 진입 거절", any("최대 보유" in m for m in msgs) and len(rows) == 1)

# 9) 오전 매수 + 13시 매도: 주문이 상쇄되고 15:15에 둘 다 청산
core, rows, msgs, _ = run_day({"morning": buy(), "pm": sell()}, [("09:00:00", 800.0), ("14:00:00", 803.0)])
check("반대 다리 두 개 따로 기록", len(rows) == 2 and sum(core.broker.orders) == 0 and not core.legs)

# 10) 재시작: 11:00까지 돌린 상태 파일로 새 BotCore가 이어서 관리
core, rows, msgs, tmp = run_day({"morning": buy(), "pm": none}, [("09:00:00", 800.0)], end="11:00")
clock = datetime.fromisoformat("2027-01-05T11:00:05").replace(tzinfo=B.KST)
core2 = B.BotCore(dict(B.DEFAULTS), FakeBroker(), FakeSignals({}), now_fn=lambda: clock, notify=msgs.append,
                  state_file=os.path.join(tmp, "s.json"), trades_file=os.path.join(tmp, "t.csv"),
                  stop_file=os.path.join(tmp, "STOP"))
check("재시작 후 포지션 복구", len(core2.legs) == 1 and "morning_in" in core2.done)

sys.exit(1 if check.failed else 0)
