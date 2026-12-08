"""한국투자증권 Open API - 국내 선물옵션 REST 클라이언트 (필요한 부분만).

참고: https://apiportal.koreainvestment.com  (국내선물옵션 > 주문/계좌, 기본시세)
TR ID 와 필드는 KIS 가 변경할 수 있으니 실전 투입 전 포털 문서와 대조하세요.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import requests

from .config import Config
from .contract import Position

log = logging.getLogger(__name__)

TOKEN_CACHE = Path(".token_cache.json")

# (실전, 모의) TR ID
TR_ORDER_DAY = ("TTTO1101U", "VTTO1101U")      # 선물옵션 주문 (주간)
TR_BALANCE = ("CTFO6118R", "VTFO6118R")        # 선물옵션 잔고현황
TR_PRICE = "FHMIF10000000"                      # 선물옵션 시세
TR_DAILY_CHART = "FHKIF03020100"                # 선물옵션 기간별 시세(일/주/월/년)

SIDE_SELL = "01"
SIDE_BUY = "02"


class KISError(RuntimeError):
    pass


@dataclass
class OrderResult:
    ok: bool
    order_no: str
    message: str
    raw: dict


class KISClient:
    def __init__(self, cfg: Config, session: requests.Session | None = None):
        self.cfg = cfg
        self.s = session or requests.Session()
        self._token: str | None = None
        self._token_exp: datetime | None = None

    # ------------------------------------------------------------------ auth
    def _load_cached_token(self) -> bool:
        if not TOKEN_CACHE.exists():
            return False
        try:
            data = json.loads(TOKEN_CACHE.read_text())
        except (OSError, ValueError):
            return False
        if data.get("app_key") != self.cfg.app_key or data.get("paper") != self.cfg.paper:
            return False
        exp = datetime.fromisoformat(data["expires_at"])
        if exp - datetime.now() < timedelta(minutes=10):
            return False
        self._token, self._token_exp = data["access_token"], exp
        return True

    def token(self) -> str:
        """접근토큰. KIS 는 토큰 재발급을 1분 1회로 제한하므로 파일에 캐시한다."""
        if self._token and self._token_exp and self._token_exp - datetime.now() > timedelta(minutes=10):
            return self._token
        if self._load_cached_token():
            return self._token  # type: ignore[return-value]
        r = self.s.post(f"{self.cfg.base_url}/oauth2/tokenP", json={
            "grant_type": "client_credentials",
            "appkey": self.cfg.app_key,
            "appsecret": self.cfg.app_secret,
        }, timeout=10)
        data = r.json()
        if "access_token" not in data:
            raise KISError(f"토큰 발급 실패: {data}")
        self._token = data["access_token"]
        self._token_exp = datetime.now() + timedelta(seconds=int(data.get("expires_in", 86400)))
        TOKEN_CACHE.write_text(json.dumps({
            "app_key": self.cfg.app_key, "paper": self.cfg.paper,
            "access_token": self._token, "expires_at": self._token_exp.isoformat(),
        }))
        try:
            TOKEN_CACHE.chmod(0o600)
        except OSError:
            pass
        return self._token

    def _headers(self, tr_id: str) -> dict:
        return {
            "content-type": "application/json; charset=utf-8",
            "authorization": f"Bearer {self.token()}",
            "appkey": self.cfg.app_key,
            "appsecret": self.cfg.app_secret,
            "tr_id": tr_id,
            "custtype": "P",
        }

    def _tr(self, pair: tuple[str, str]) -> str:
        return pair[1] if self.cfg.paper else pair[0]

    def _request(self, method: str, path: str, tr_id: str, *, params=None, body=None,
                 retries: int = 3) -> dict:
        url = f"{self.cfg.base_url}{path}"
        for attempt in range(1, retries + 1):
            try:
                r = self.s.request(method, url, headers=self._headers(tr_id),
                                   params=params, json=body, timeout=10)
                data = r.json()
            except (requests.RequestException, ValueError) as e:
                if attempt == retries:
                    raise KISError(f"{tr_id} 요청 실패: {e}") from e
                time.sleep(attempt)
                continue
            # 초당 거래건수 초과(EGW00201)면 잠시 대기 후 재시도
            if data.get("msg_cd") == "EGW00201" and attempt < retries:
                time.sleep(1)
                continue
            return data
        raise KISError(f"{tr_id} 요청 실패")

    # ---------------------------------------------------------------- quotes
    def current_price(self, symbol: str) -> float:
        data = self._request("GET", "/uapi/domestic-futureoption/v1/quotations/inquire-price",
                             TR_PRICE, params={
                                 "FID_COND_MRKT_DIV_CODE": "F",
                                 "FID_INPUT_ISCD": symbol,
                             })
        if data.get("rt_cd") != "0":
            raise KISError(f"시세 조회 실패: {data.get('msg1')}")
        return float(data["output1"]["futs_prpr"])

    def daily_closes(self, symbol: str, days: int = 60) -> list[float]:
        """일봉 종가 목록 (오래된 것 → 최신 순)."""
        end = datetime.now()
        start = end - timedelta(days=days * 2)
        data = self._request("GET",
                             "/uapi/domestic-futureoption/v1/quotations/inquire-daily-fuopchartprice",
                             TR_DAILY_CHART, params={
                                 "FID_COND_MRKT_DIV_CODE": "F",
                                 "FID_INPUT_ISCD": symbol,
                                 "FID_INPUT_DATE_1": start.strftime("%Y%m%d"),
                                 "FID_INPUT_DATE_2": end.strftime("%Y%m%d"),
                                 "FID_PERIOD_DIV_CODE": "D",
                             })
        if data.get("rt_cd") != "0":
            raise KISError(f"일봉 조회 실패: {data.get('msg1')}")
        rows = [r for r in data.get("output2", []) if r.get("futs_prpr")]
        rows.sort(key=lambda r: r["stck_bsop_date"])
        return [float(r["futs_prpr"]) for r in rows]

    # --------------------------------------------------------------- account
    def position(self, symbol: str) -> Position:
        """해당 종목의 순포지션 (롱 +, 숏 -)."""
        data = self._request("GET", "/uapi/domestic-futureoption/v1/trading/inquire-balance",
                             self._tr(TR_BALANCE), params={
                                 "CANO": self.cfg.cano,
                                 "ACNT_PRDT_CD": self.cfg.acnt_prdt_cd,
                                 "MGNA_DVSN": "01",
                                 "EXCC_STAT_CD": "1",
                                 "CTX_AREA_FK200": "",
                                 "CTX_AREA_NK200": "",
                             })
        if data.get("rt_cd") != "0":
            raise KISError(f"잔고 조회 실패: {data.get('msg1')}")
        return parse_position(data.get("output1", []), symbol)

    # ----------------------------------------------------------------- order
    def order(self, symbol: str, side: str, qty: int, price: float | None = None) -> OrderResult:
        """선물 주문. side: SIDE_BUY / SIDE_SELL. price=None 이면 시장가."""
        if qty <= 0:
            raise ValueError("qty must be positive")
        market = price is None
        body = {
            "ORD_PRCS_DVSN_CD": "02",
            "CANO": self.cfg.cano,
            "ACNT_PRDT_CD": self.cfg.acnt_prdt_cd,
            "SLL_BUY_DVSN_CD": side,
            "SHTN_PDNO": symbol,
            "ORD_QTY": str(qty),
            "UNIT_PRICE": "0" if market else f"{price:.2f}",
            "NMPR_TYPE_CD": "02" if market else "01",   # 01 지정가, 02 시장가
            "KRX_NMPR_CNDT_CD": "0",                    # 0 없음, 3 IOC, 4 FOK
            "ORD_DVSN_CD": "02" if market else "01",    # 01 지정가, 02 시장가
        }
        label = f"{'매수' if side == SIDE_BUY else '매도'} {qty}계약 {symbol} " \
                f"{'시장가' if market else price}"
        if self.cfg.dry_run:
            log.info("[DRY_RUN] 주문 생략: %s", label)
            return OrderResult(True, "DRY_RUN", "dry run", body)
        data = self._request("POST", "/uapi/domestic-futureoption/v1/trading/order",
                             self._tr(TR_ORDER_DAY), body=body, retries=1)
        ok = data.get("rt_cd") == "0"
        order_no = (data.get("output") or {}).get("ODNO", "")
        log.info("주문 %s: %s -> %s", "성공" if ok else "실패", label, data.get("msg1"))
        return OrderResult(ok, order_no, data.get("msg1", ""), data)


def parse_position(rows: list[dict], symbol: str) -> Position:
    """잔고 응답(output1)에서 종목 순포지션을 계산한다."""
    qty, gross, cost = 0, 0, 0.0
    for row in rows:
        code = row.get("shtn_pdno") or row.get("pdno") or ""
        if code != symbol:
            continue
        n = int(float(row.get("cblc_qty") or 0))
        if n == 0:
            continue
        is_short = (row.get("sll_buy_dvsn_cd") == SIDE_SELL
                    or "매도" in row.get("sll_buy_dvsn_name", ""))
        price = float(row.get("excc_unpr") or row.get("pchs_avg_pric") or 0)
        qty += -n if is_short else n
        gross += n
        cost += price * n
    if qty == 0:
        return Position()
    return Position(qty=qty, avg_price=cost / gross)
