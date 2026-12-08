from datetime import datetime

from bot import KST, Bot
from kis_mini_futures.client import SIDE_BUY, SIDE_SELL, OrderResult
from kis_mini_futures.config import Config
from kis_mini_futures.contract import Position


def cfg(**kw):
    base = dict(app_key="k", app_secret="s", cano="1", acnt_prdt_cd="03", paper=True,
                dry_run=True, symbol="SYM", fast_ma=5, slow_ma=20, contracts=1,
                max_contracts=2, allow_short=True, poll_seconds=60, stop_loss_points=3.0)
    base.update(kw)
    return Config(**base)


class FakeClient:
    def __init__(self, price, pos, closes):
        self.price, self.pos, self.closes, self.orders = price, pos, closes, []

    def current_price(self, s): return self.price
    def position(self, s): return self.pos
    def daily_closes(self, s, days=60): return self.closes

    def order(self, s, side, qty, price=None):
        self.orders.append((side, qty))
        return OrderResult(True, "1", "ok", {})


UP = [400.0 + i for i in range(30)]
DOWN = list(reversed(UP))
NOON = datetime(2026, 12, 7, 12, 0, tzinfo=KST)  # 월요일, 만기일 아님


def test_enters_long():
    c = FakeClient(430.0, Position(), UP)
    Bot(cfg(), c).step(NOON)
    assert c.orders == [(SIDE_BUY, 1)]


def test_flips_to_short():
    c = FakeClient(400.0, Position(1, 401.0), DOWN)
    Bot(cfg(), c).step(NOON)
    assert c.orders == [(SIDE_SELL, 2)]


def test_stop_loss_flattens_and_blocks_reentry():
    c = FakeClient(396.0, Position(1, 400.0), UP)
    bot = Bot(cfg(), c)
    bot.step(NOON)
    assert c.orders == [(SIDE_SELL, 1)]
    c.pos, c.orders = Position(), []
    bot.step(NOON)
    assert c.orders == []


def test_no_new_entry_on_expiry_day():
    c = FakeClient(430.0, Position(), UP)
    Bot(cfg(), c).step(datetime(2026, 12, 10, 10, 0, tzinfo=KST))
    assert c.orders == []
