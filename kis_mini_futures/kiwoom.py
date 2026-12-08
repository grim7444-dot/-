"""키움증권 OpenAPI+ (OCX) 선물 클라이언트.

필수 환경: Windows + 32비트 Python + PyQt5 + 키움 OpenAPI+ 모듈 설치.
KISClient 와 같은 인터페이스(current_price / daily_closes / position / order)를
제공하므로 bot.py 의 전략·리스크 로직을 그대로 사용한다.

TR 이름과 입출력 필드는 KOA Studio 에서 한 번 확인하세요:
  opt50001 선물옵션기본요청, opt50030 선물옵션일차트요청,
  opw20007 선옵잔고현황정산가기준요청, SendOrderFO 선물옵션 주문
"""
from __future__ import annotations

import logging
import time
from datetime import datetime

from .client import SIDE_BUY, KISError, OrderResult
from .config import Config
from .contract import Position

log = logging.getLogger(__name__)

# SendOrderFO 인자
ORD_KIND_NEW = 1
KW_SELL, KW_BUY = "1", "2"
ORD_TP_LIMIT, ORD_TP_MARKET = "1", "3"

SCREEN = "5000"
TR_INTERVAL_SEC = 0.25  # 조회 TR 초당 5회 제한


class KiwoomError(KISError):
    pass


def kw_num(text: str) -> float:
    """키움 숫자 문자열('+402.35', '-00012', '') -> float (부호는 등락 표시라 제거)."""
    t = (text or "").strip().replace(",", "")
    if not t:
        return 0.0
    return abs(float(t))


def parse_kiwoom_position(rows: list[dict], symbol: str) -> Position:
    """opw20007 멀티데이터 행 목록에서 순포지션 계산."""
    qty, gross, cost = 0, 0, 0.0
    for row in rows:
        if row.get("종목코드", "").strip().lstrip("A") != symbol:
            continue
        n = int(kw_num(row.get("보유수량", "")))
        if n == 0:
            continue
        side = row.get("매도매수구분", "").strip()
        is_short = side in ("1", "매도") or "매도" in side
        qty += -n if is_short else n
        gross += n
        cost += kw_num(row.get("매입단가", "")) * n
    if qty == 0:
        return Position()
    return Position(qty=qty, avg_price=cost / gross)


class KiwoomClient:
    def __init__(self, cfg: Config):
        from PyQt5.QAxContainer import QAxWidget  # Windows 전용
        from PyQt5.QtCore import QEventLoop
        from PyQt5.QtWidgets import QApplication

        self.cfg = cfg
        self._QEventLoop = QEventLoop
        self.app = QApplication.instance() or QApplication([])
        self.ocx = QAxWidget("KHOPENAPI.KHOpenAPICtrl.1")
        self.ocx.OnEventConnect.connect(self._on_connect)
        self.ocx.OnReceiveTrData.connect(self._on_tr)
        self.ocx.OnReceiveMsg.connect(self._on_msg)
        self.ocx.OnReceiveChejanData.connect(self._on_chejan)
        self._loop = None
        self._connect_err = None
        self._tr_rq = ""
        self._tr_result: dict = {}
        self._last_tr = 0.0
        self.account = ""
        self._login()

    # ------------------------------------------------------------ helpers
    def _call(self, fn: str, *args):
        return self.ocx.dynamicCall(f"{fn}({', '.join(_arg_types(args))})", *args)

    def _wait(self, timeout_ms: int = 10_000) -> None:
        from PyQt5.QtCore import QTimer
        self._loop = self._QEventLoop()
        QTimer.singleShot(timeout_ms, self._loop.quit)
        self._loop.exec_()
        self._loop = None

    def _quit_loop(self) -> None:
        if self._loop is not None:
            self._loop.quit()

    # -------------------------------------------------------------- login
    def _login(self) -> None:
        self._call("CommConnect")
        self._wait(timeout_ms=120_000)  # 로그인 창 입력 대기
        if self._connect_err != 0:
            raise KiwoomError(f"키움 로그인 실패 (err={self._connect_err})")
        is_paper = self._call("KOA_Functions", "GetServerGubun", "") == "1"
        if self.cfg.paper and not is_paper:
            raise KiwoomError("PAPER=true 인데 실서버에 접속했습니다. 로그인 창에서 "
                              "'모의투자 접속'을 체크하거나 PAPER=false 로 바꾸세요.")
        if not self.cfg.paper and is_paper:
            log.warning("PAPER=false 이지만 모의투자 서버에 접속했습니다.")
        accounts = [a for a in self._call("GetLoginInfo", "ACCNO").split(";") if a]
        if self.cfg.kiwoom_account:
            if self.cfg.kiwoom_account not in accounts:
                raise KiwoomError(f"계좌 {self.cfg.kiwoom_account} 없음. 로그인 계좌: {accounts}")
            self.account = self.cfg.kiwoom_account
        else:
            if not accounts:
                raise KiwoomError("로그인 계좌가 없습니다")
            self.account = accounts[0]
        log.info("키움 로그인: %s 서버, 계좌 %s", "모의" if is_paper else "실전", self.account)

    def _on_connect(self, err_code: int) -> None:
        self._connect_err = err_code
        self._quit_loop()

    # ----------------------------------------------------------------- TR
    def _request(self, rqname: str, trcode: str, inputs: dict[str, str],
                 single: list[str], multi: list[str]) -> dict:
        wait = TR_INTERVAL_SEC - (time.time() - self._last_tr)
        if wait > 0:
            time.sleep(wait)
        for k, v in inputs.items():
            self._call("SetInputValue", k, v)
        self._tr_rq = rqname
        self._tr_result = {"single": {}, "multi": [], "_fields": (trcode, single, multi)}
        ret = self._call("CommRqData", rqname, trcode, 0, SCREEN)
        self._last_tr = time.time()
        if ret != 0:
            raise KiwoomError(f"{trcode} 요청 실패 (ret={ret})")
        self._wait()
        if "_done" not in self._tr_result:
            raise KiwoomError(f"{trcode} 응답 시간 초과")
        return self._tr_result

    def _on_tr(self, screen, rqname, trcode, record, prev_next, *rest) -> None:
        if rqname != self._tr_rq:
            return
        _, single, multi = self._tr_result["_fields"]
        get = lambda i, f: self._call("GetCommData", trcode, rqname, i, f).strip()
        self._tr_result["single"] = {f: get(0, f) for f in single}
        if multi:
            n = self._call("GetRepeatCnt", trcode, rqname)
            self._tr_result["multi"] = [{f: get(i, f) for f in multi} for i in range(n)]
        self._tr_result["_done"] = True
        self._quit_loop()

    def _on_msg(self, screen, rqname, trcode, msg) -> None:
        log.info("키움 메시지 [%s] %s", rqname, msg)

    def _on_chejan(self, gubun, item_cnt, fid_list) -> None:
        # gubun "0": 주문접수/체결, "4": 선물옵션 잔고. 9203 주문번호, 911 체결량, 910 체결가
        if gubun == "0":
            get = lambda fid: self._call("GetChejanData", fid).strip()
            log.info("체결통보: 주문번호 %s 종목 %s 체결량 %s 체결가 %s",
                     get(9203), get(9001), get(911), get(910))

    # ------------------------------------------------------- 공용 인터페이스
    def current_price(self, symbol: str) -> float:
        r = self._request("선물기본", "opt50001", {"종목코드": symbol}, ["현재가"], [])
        price = kw_num(r["single"]["현재가"])
        if price <= 0:
            raise KiwoomError(f"현재가 조회 실패: {symbol} (종목코드 확인)")
        return price

    def daily_closes(self, symbol: str, days: int = 60) -> list[float]:
        r = self._request("선물일봉", "opt50030",
                          {"종목코드": symbol, "기준일자": datetime.now().strftime("%Y%m%d")},
                          [], ["일자", "현재가"])
        rows = [x for x in r["multi"] if x["일자"] and kw_num(x["현재가"]) > 0]
        rows.sort(key=lambda x: x["일자"])
        return [kw_num(x["현재가"]) for x in rows][-days:]

    def position(self, symbol: str) -> Position:
        r = self._request("선옵잔고", "opw20007",
                          {"계좌번호": self.account, "비밀번호": "",
                           "비밀번호입력매체구분": "00"},
                          [], ["종목코드", "매도매수구분", "보유수량", "매입단가"])
        return parse_kiwoom_position(r["multi"], symbol)

    def order(self, symbol: str, side: str, qty: int, price: float | None = None) -> OrderResult:
        if qty <= 0:
            raise ValueError("qty must be positive")
        market = price is None
        kw_side = KW_BUY if side == SIDE_BUY else KW_SELL
        label = f"{'매수' if side == SIDE_BUY else '매도'} {qty}계약 {symbol} " \
                f"{'시장가' if market else price}"
        if self.cfg.dry_run:
            log.info("[DRY_RUN] 주문 생략: %s", label)
            return OrderResult(True, "DRY_RUN", "dry run", {})
        ret = self._call("SendOrderFO", "선물주문", SCREEN, self.account, symbol,
                         ORD_KIND_NEW, kw_side, ORD_TP_MARKET if market else ORD_TP_LIMIT,
                         qty, "0" if market else f"{price:.2f}", "")
        ok = ret == 0
        log.info("주문 %s: %s (ret=%s)", "접수" if ok else "실패", label, ret)
        return OrderResult(ok, "", f"ret={ret}", {"ret": ret})

    def sleep(self, seconds: float) -> None:
        """Qt 이벤트(체결통보 등)를 처리하면서 대기."""
        self._wait(timeout_ms=int(seconds * 1000))


def _arg_types(args) -> list[str]:
    return ["int" if isinstance(a, int) else "QString" for a in args]
