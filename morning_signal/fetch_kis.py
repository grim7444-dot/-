"""한국투자증권 KIS Open API로 지수선물(미니 코스피200 등) 1분봉을 받아 CSV로 저장한다.

앱키·시크릿은 환경변수로만 받는다(코드·저장소에 넣지 말 것).
  export KIS_APP_KEY=...  KIS_APP_SECRET=...
  python3 -m morning_signal.fetch_kis out.csv --code <종목코드> --start 20261101 --end 20261218

  --code   : HTS에서 확인한 미니 코스피200 선물 종목코드(월물마다 다름)
  --market : FID_COND_MRKT_DIV_CODE. 지수선물은 F (기본). 다른 값이 필요하면 지정
  --mock   : 모의투자 서버 사용

API: 선물옵션 분봉조회 (tr_id FHKIF03020200). 응답 필드명이 예상과 다르면
--debug로 원본 응답 키를 출력해 확인한다.
"""
from __future__ import annotations

import argparse
import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

import pandas as pd

REAL = "https://openapi.koreainvestment.com:9443"
MOCK = "https://openapivts.koreainvestment.com:29443"
PATH = "/uapi/domestic-futureoption/v1/quotations/inquire-time-fuopchartprice"
TR_ID = "FHKIF03020200"

FIELDS = {  # 응답 필드 -> 컬럼
    "futs_oprc": "open", "futs_hgpr": "high", "futs_lwpr": "low",
    "futs_prpr": "close", "cntg_vol": "volume",
}


def _post(url: str, body: dict) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def get_token(base: str, key: str, secret: str) -> str:
    res = _post(base + "/oauth2/tokenP", {"grant_type": "client_credentials", "appkey": key, "appsecret": secret})
    if "access_token" not in res:
        raise RuntimeError(f"토큰 발급 실패: {res}")
    return res["access_token"]


def parse_rows(rows: list[dict]) -> pd.DataFrame:
    recs = []
    for r in rows:
        d, h = r.get("stck_bsop_date"), r.get("stck_cntg_hour")
        if not d or not h:
            continue
        rec = {"datetime": pd.Timestamp(datetime.strptime(d + h.zfill(6), "%Y%m%d%H%M%S"))}
        for src, dst in FIELDS.items():
            rec[dst] = float(r.get(src) or 0)
        recs.append(rec)
    if not recs:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    return pd.DataFrame(recs).set_index("datetime").sort_index()


def fetch(code: str, start: str, end: str, market: str = "F", mock: bool = False, debug: bool = False) -> pd.DataFrame:
    key, secret = os.environ.get("KIS_APP_KEY"), os.environ.get("KIS_APP_SECRET")
    if not key or not secret:
        raise SystemExit("환경변수 KIS_APP_KEY, KIS_APP_SECRET 을 설정하세요.")
    base = MOCK if mock else REAL
    token = get_token(base, key, secret)
    headers = {"authorization": f"Bearer {token}", "appkey": key, "appsecret": secret,
               "tr_id": TR_ID, "custtype": "P", "content-type": "application/json; charset=utf-8"}

    start_dt = datetime.strptime(start, "%Y%m%d")
    cursor = datetime.strptime(end, "%Y%m%d").replace(hour=15, minute=45)
    frames = []
    while cursor >= start_dt:
        q = {"FID_COND_MRKT_DIV_CODE": market, "FID_INPUT_ISCD": code, "FID_HOUR_CLS_CODE": "60",
             "FID_PW_DATA_INCU_YN": "Y", "FID_FAKE_TICK_INCU_YN": "N",
             "FID_INPUT_DATE_1": cursor.strftime("%Y%m%d"), "FID_INPUT_HOUR_1": cursor.strftime("%H%M%S")}
        req = urllib.request.Request(base + PATH + "?" + urllib.parse.urlencode(q), headers=headers)
        with urllib.request.urlopen(req, timeout=30) as r:
            res = json.load(r)
        if res.get("rt_cd") not in (None, "0"):
            raise RuntimeError(f"API 오류: {res.get('msg_cd')} {res.get('msg1')}")
        rows = res.get("output2") or []
        if debug:
            print(json.dumps({"output1": res.get("output1"), "output2_first": rows[:1]}, ensure_ascii=False, indent=1))
            debug = False
        df = parse_rows(rows)
        if df.empty:
            break
        frames.append(df)
        earliest = df.index.min().to_pydatetime()
        if earliest >= cursor:  # 진행이 없으면 중단
            break
        cursor = earliest - timedelta(minutes=1)
        print(f"  {earliest:%Y-%m-%d %H:%M} 까지 받음", flush=True)
        time.sleep(0.1)  # 초당 호출 제한 대비
    if not frames:
        return parse_rows([])
    out = pd.concat(frames)
    out = out[~out.index.duplicated()].sort_index()
    return out.loc[start_dt:]


def main() -> None:
    p = argparse.ArgumentParser(description="KIS Open API 지수선물 1분봉 수집")
    p.add_argument("out")
    p.add_argument("--code", required=True, help="선물 종목코드 (HTS에서 확인)")
    p.add_argument("--start", required=True, help="YYYYMMDD")
    p.add_argument("--end", default=datetime.now().strftime("%Y%m%d"), help="YYYYMMDD (기본 오늘)")
    p.add_argument("--market", default="F")
    p.add_argument("--mock", action="store_true")
    p.add_argument("--debug", action="store_true")
    a = p.parse_args()
    df = fetch(a.code, a.start, a.end, a.market, a.mock, a.debug)
    df.index.name = "datetime"
    df.to_csv(a.out)
    print(f"{len(df)}봉" + (f", {df.index[0]} ~ {df.index[-1]}" if len(df) else "") + f" -> {a.out}")


if __name__ == "__main__":
    main()
