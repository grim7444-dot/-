"""환경변수(.env) 기반 설정."""
from __future__ import annotations

import os
from dataclasses import dataclass

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # python-dotenv 미설치 시 OS 환경변수만 사용
    pass


def _bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    if v is None or v == "":
        return default
    return v.strip().lower() in ("1", "true", "yes", "y", "on")


@dataclass
class Config:
    app_key: str
    app_secret: str
    cano: str
    acnt_prdt_cd: str
    paper: bool
    dry_run: bool
    symbol: str
    fast_ma: int
    slow_ma: int
    contracts: int
    max_contracts: int
    allow_short: bool
    poll_seconds: int
    stop_loss_points: float
    broker: str = "kis"          # "kis" 또는 "kiwoom"
    kiwoom_account: str = ""     # 비우면 로그인 계좌 중 첫 번째

    @property
    def base_url(self) -> str:
        if self.paper:
            return "https://openapivts.koreainvestment.com:29443"
        return "https://openapi.koreainvestment.com:9443"

    @classmethod
    def from_env(cls) -> "Config":
        cfg = cls(
            app_key=os.getenv("KIS_APP_KEY", ""),
            app_secret=os.getenv("KIS_APP_SECRET", ""),
            cano=os.getenv("KIS_CANO", ""),
            acnt_prdt_cd=os.getenv("KIS_ACNT_PRDT_CD", "03"),
            paper=_bool("PAPER", _bool("KIS_PAPER", True)),
            dry_run=_bool("DRY_RUN", True),
            symbol=os.getenv("SYMBOL", ""),
            fast_ma=int(os.getenv("FAST_MA", "5")),
            slow_ma=int(os.getenv("SLOW_MA", "20")),
            contracts=int(os.getenv("CONTRACTS", "1")),
            max_contracts=int(os.getenv("MAX_CONTRACTS", "2")),
            allow_short=_bool("ALLOW_SHORT", True),
            poll_seconds=int(os.getenv("POLL_SECONDS", "60")),
            stop_loss_points=float(os.getenv("STOP_LOSS_POINTS", "3.0")),
            broker=os.getenv("BROKER", "kiwoom").strip().lower(),
            kiwoom_account=os.getenv("KIWOOM_ACCOUNT", "").strip(),
        )
        cfg.validate()
        return cfg

    def validate(self) -> None:
        if self.broker not in ("kis", "kiwoom"):
            raise ValueError("BROKER 는 kis 또는 kiwoom 이어야 합니다")
        required = [("SYMBOL", self.symbol)]
        if self.broker == "kis":
            required += [("KIS_APP_KEY", self.app_key), ("KIS_APP_SECRET", self.app_secret),
                         ("KIS_CANO", self.cano)]
        missing = [n for n, v in required if not v]
        if missing:
            raise ValueError(f"필수 설정 누락: {', '.join(missing)} (.env 확인)")
        if self.fast_ma >= self.slow_ma:
            raise ValueError("FAST_MA 는 SLOW_MA 보다 작아야 합니다")
        if not 0 < self.contracts <= self.max_contracts:
            raise ValueError("CONTRACTS 는 1 이상, MAX_CONTRACTS 이하여야 합니다")
