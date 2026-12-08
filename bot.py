"""미니코스피200 선물 자동매매 봇 (키움 OpenAPI+ / 한국투자증권 Open API).

사용법:
    python bot.py            # 장중 루프 실행
    python bot.py --once     # 한 번만 점검하고 종료
    python bot.py --status   # 시세/포지션만 출력
"""
from __future__ import annotations

import argparse
import logging
import time
from datetime import date, datetime
from datetime import time as dtime
from zoneinfo import ZoneInfo

from kis_mini_futures.client import SIDE_BUY, SIDE_SELL, KISClient, KISError
from kis_mini_futures.config import Config
from kis_mini_futures.contract import MULTIPLIER_KRW, expiry_date, notional_krw
from kis_mini_futures.strategy import (orders_to_reach, restrict_entries, stop_hit,
                                         target_position)

KST = ZoneInfo("Asia/Seoul")
SESSION_OPEN = dtime(8, 45)
SESSION_CLOSE = dtime(15, 45)
# 장 종료 직전·만기일 마감 무렵에는 신규 진입하지 않는다
NO_ENTRY_AFTER = dtime(15, 30)
EXPIRY_CLOSE = dtime(15, 20)

log = logging.getLogger("bot")


def in_session(now: datetime) -> bool:
    return now.weekday() < 5 and SESSION_OPEN <= now.time() < SESSION_CLOSE


def is_expiry_day(d: date) -> bool:
    return d == expiry_date(d.year, d.month)


class Bot:
    def __init__(self, cfg: Config, client):
        self.cfg = cfg
        self.client = client
        self.stopped_on: date | None = None  # 손절 발생일: 당일 재진입 금지

    def status(self) -> None:
        price = self.client.current_price(self.cfg.symbol)
        pos = self.client.position(self.cfg.symbol)
        print(f"종목 {self.cfg.symbol}  현재가 {price:.2f}  "
              f"1계약 명목 {notional_krw(price):,.0f}원")
        print(f"포지션 {pos.qty:+d}계약  평균가 {pos.avg_price:.2f}  "
              f"평가손익 {pos.unrealized_points(price) * MULTIPLIER_KRW * abs(pos.qty):,.0f}원")

    def step(self, now: datetime) -> None:
        sym = self.cfg.symbol
        price = self.client.current_price(sym)
        pos = self.client.position(sym)
        today = now.date()

        if stop_hit(pos, price, self.cfg.stop_loss_points):
            log.warning("손절: 포지션 %+d @ %.2f, 현재가 %.2f", pos.qty, pos.avg_price, price)
            self._execute(pos.qty, 0)
            self.stopped_on = today
            return

        if is_expiry_day(today) and now.time() >= EXPIRY_CLOSE:
            if pos.qty:
                log.warning("만기일 마감 전 청산. 다음 월물로 SYMBOL 을 바꿔주세요.")
                self._execute(pos.qty, 0)
            return

        closes = self.client.daily_closes(sym, days=self.cfg.slow_ma * 2)
        target = target_position(closes, self.cfg.fast_ma, self.cfg.slow_ma,
                                 self.cfg.contracts, self.cfg.allow_short)

        # 신규/확대 진입 제한 (청산·축소는 허용)
        blocked = (self.stopped_on == today
                   or now.time() >= NO_ENTRY_AFTER
                   or is_expiry_day(today))
        if blocked:
            target = restrict_entries(pos.qty, target)

        log.info("현재가 %.2f  포지션 %+d  목표 %+d", price, pos.qty, target)
        self._execute(pos.qty, target)

    def _execute(self, current: int, target: int) -> None:
        for side, qty in orders_to_reach(current, target, self.cfg.max_contracts):
            res = self.client.order(self.cfg.symbol,
                                    SIDE_BUY if side == "buy" else SIDE_SELL, qty)
            if not res.ok:
                raise KISError(f"주문 실패: {res.message}")

    def run(self) -> None:
        log.info("시작: %s %s / %s / 종목 %s", self.cfg.broker,
                 "모의투자" if self.cfg.paper else "실전",
                 "DRY_RUN" if self.cfg.dry_run else "실주문", self.cfg.symbol)
        while True:
            now = datetime.now(KST)
            if in_session(now):
                try:
                    self.step(now)
                except KISError as e:
                    log.error("%s", e)
            sleep = getattr(self.client, "sleep", time.sleep)  # 키움: Qt 이벤트 처리
            sleep(self.cfg.poll_seconds)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--once", action="store_true", help="한 번만 점검 후 종료")
    ap.add_argument("--status", action="store_true", help="시세/포지션만 출력")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = Config.from_env()
    if not cfg.paper and not cfg.dry_run:
        log.warning("실전 계좌 실주문 모드입니다.")
    if cfg.broker == "kiwoom":
        from kis_mini_futures.kiwoom import KiwoomClient
        client = KiwoomClient(cfg)
    else:
        client = KISClient(cfg)
    bot = Bot(cfg, client)

    if args.status:
        bot.status()
    elif args.once:
        bot.step(datetime.now(KST))
    else:
        bot.run()


if __name__ == "__main__":
    main()
