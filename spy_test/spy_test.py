# -*- coding: utf-8 -*-
"""
13시 SPY 시세 시험 (시세만 받음, 주문 기능 없음)

알고 싶은 것
  1. 키움이 13시에 SPY 시세를 늦지 않고 끊김 없이 주는가
  2. SPY의 12:00 -> 13:00 방향이 S&P500 선물과 같은가

사용법
  python spy_test.py          평일 작업: 11:50에 켜져 13:00 결과, 13:13에 선물과 비교
  python spy_test.py --keys   앱 키 입력 창
  python spy_test.py --check  지금 바로 60초 동안 연결 점검
"""
import argparse
import base64
import csv
import json
import os
import secrets
import statistics
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone, time as dtime
from email.utils import parsedate_to_datetime

import websocket  # websocket-client

KST = timezone(timedelta(hours=9))   # 한국은 서머타임이 없어 고정값으로 충분
WS_PATH = "/api/us/websocket"
SERVERS = {   # 키마다 쓸 수 있는 서버가 다르다
    "실전투자": ("https://api.kiwoom.com", "wss://api.kiwoom.com:10000"),
    "모의투자": ("https://mockapi.kiwoom.com", "wss://mockapi.kiwoom.com:10000"),
}
YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{}?interval=1m&range=1d&includePrePost=true"

# 이 프로그램이 부르는 키움 기능은 아래 두 개뿐이다. 주문 기능은 넣지 않는다.
ALLOWED_API = {
    "usa10098": "/api/us/stkinfo",   # 종목의 거래소 조회
    "usa06011": "/api/us/chart",     # 분봉 조회(나중에 대조할 원본 저장용)
}

SYMBOL = "SPY"
BASE_T, SIGNAL_T = dtime(12, 0), dtime(13, 0)
COMPARE_T, COMPARE_END_T, CLOSE_T = dtime(13, 13), dtime(13, 40), dtime(14, 0)
HERE = os.path.dirname(os.path.abspath(__file__))
RESULT_DIR = os.path.join(HERE, "results")
KEY_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "spy_test")
KEY_FILE = os.path.join(KEY_DIR, "keys.dat")
PHONE_FILE = os.path.join(KEY_DIR, "phone_topic.txt")   # 이 파일이 있을 때만 휴대폰으로 보낸다
PHONE_URL = "https://ntfy.sh/"

_clock_fix = timedelta(0)   # PC 시계가 틀렸을 때의 보정값


def now():
    return datetime.now(KST) + _clock_fix


def at(day, t):
    return datetime.combine(day, t, KST)


# ------------------------------------------------------------------ 앱 키 보관
def _dpapi(data, protect):
    """Windows 로그인 계정으로 암호화한다. 다른 PC나 다른 계정에서는 풀 수 없다."""
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("ptr", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src, out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    crypt = ctypes.windll.crypt32
    func = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    if not func(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("Windows 암호화 기능을 쓸 수 없습니다.")
    try:
        return ctypes.string_at(out.ptr, out.size)
    finally:
        free = ctypes.windll.kernel32.LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(ctypes.cast(out.ptr, ctypes.c_void_p))


def save_keys(app_key, secret, server):
    os.makedirs(KEY_DIR, exist_ok=True)
    data = _dpapi(json.dumps([app_key, secret, server]).encode(), True)
    with open(KEY_FILE, "wb") as f:
        f.write(base64.b64encode(data))


def load_keys():
    if not os.path.exists(KEY_FILE):
        raise KiwoomError("앱 키가 없습니다. install_windows.bat 을 먼저 실행하세요.")
    with open(KEY_FILE, "rb") as f:
        return json.loads(_dpapi(base64.b64decode(f.read()), False))


# ------------------------------------------------------------------ 키움
class KiwoomError(Exception):
    pass


def explain(msg):
    """자주 나는 키움 오류에 할 일을 붙인다."""
    msg = str(msg)
    for code, hint in (
        ("8050", "키움 REST API 사이트에 이 PC의 IP 주소가 등록되어 있는지 확인하세요."),
        ("8040", "키움 REST API 사이트에 이 PC의 IP 주소가 등록되어 있는지 확인하세요."),
        ("8104", "모의투자에서는 이 시세를 주지 않습니다. 실전투자 키가 필요합니다."),
        ("8001", "앱 키와 시크릿 키를 다시 복사해 넣으세요."),
        ("8002", "앱 키와 시크릿 키를 다시 복사해 넣으세요."),
    ):
        if code in msg:
            return f"{msg}\n→ {hint}"
    return msg


def _post(server, path, body, headers=None):
    req = urllib.request.Request(
        SERVERS[server][0] + path, json.dumps(body).encode(),
        {"Content-Type": "application/json;charset=UTF-8", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("return_msg")
        except Exception:
            msg = None
        raise KiwoomError(explain(msg or f"키움 서버 오류 {e.code}")) from None
    if str(data.get("return_code", 0)) != "0":
        raise KiwoomError(explain(f"{data.get('return_msg')} ({data.get('return_code')})"))
    return data


def get_token(app_key, secret, server):
    return _post(server, "/oauth2/token", {"grant_type": "client_credentials",
                                           "appkey": app_key, "secretkey": secret})["token"]


def find_server(app_key, secret):
    """이 키가 실전투자용인지 모의투자용인지 토큰을 발급해 보고 정한다."""
    errors = []
    for server in SERVERS:
        try:
            get_token(app_key, secret, server)
            return server
        except KiwoomError as e:
            errors.append(str(e))
    # 키 종류가 달라서 난 오류보다 IP 미등록 같은 진짜 원인을 보여 준다
    errors.sort(key=lambda m: any(code in m for code in ("8030", "8001", "8002")))
    raise KiwoomError(errors[0])


def call(token, server, api_id, body):
    return _post(server, ALLOWED_API[api_id], body, {"api-id": api_id, "authorization": f"Bearer {token}"})


def find_exchange(token, server):
    for row in call(token, server, "usa10098", {"stk_cd": SYMBOL}).get("list") or []:
        if row.get("stk_cd") == SYMBOL:
            return row["stex_tp"]
    raise KiwoomError("키움에서 SPY 종목을 찾지 못했습니다.")


def number(text):
    """키움 가격은 '+198.5000'처럼 등락 부호가 붙어 온다."""
    try:
        return abs(float(text))
    except (TypeError, ValueError):
        return None


def delay_seconds(received, hhmmss):
    """받은 시각 - 체결 시각(초). 체결 시각이 한국/미국 어느 시간이든 되도록 1시간 단위 차이는 버린다.

    키움이 체결 시각을 분까지만 주는 것으로 보여(초가 늘 00) 60 미만은 '1분 미만'이라는 뜻일 뿐이다.
    """
    try:
        s = str(hhmmss).zfill(6)
        sent = int(s[2:4]) * 60 + int(s[4:6])
    except ValueError:
        return None
    d = (received.minute * 60 + received.second - sent) % 3600
    return d - 3600 if d > 3300 else d   # 시계가 조금 어긋나면 살짝 음수가 될 수 있다


class Feed(threading.Thread):
    """키움 실시간 체결을 받아 ticks에 쌓는다. 끊기면 다시 연결한다."""

    def __init__(self, keys, log):
        super().__init__(daemon=True)
        self.keys, self.server, self.log = keys, keys[2], log
        self.ticks = []          # (받은 시각, 가격, 매수호가, 매도호가, 지연 초, 장구분)
        self.status = "연결 준비 중"
        self.drops = 0
        self.token = self.exchange = None
        self.stop = threading.Event()

    def run(self):
        wait = 2
        while not self.stop.is_set():
            count = len(self.ticks)
            try:
                self.token = get_token(*self.keys)
                self.exchange = self.exchange or find_exchange(self.token, self.server)
                self._listen()
            except Exception as e:
                if self.stop.is_set():
                    return
                self.drops += 1
                self.status = f"연결 끊김, 다시 연결 중: {e}"
                self.log(self.status)
            wait = 2 if len(self.ticks) > count else min(wait * 2, 60)
            self.stop.wait(wait)

    def _listen(self):
        ws = websocket.create_connection(SERVERS[self.server][1] + WS_PATH, timeout=15)
        try:
            ws.send(json.dumps({"trnm": "LOGIN", "token": self.token}))
            ws.settimeout(1)
            last_frame = time.monotonic()
            while not self.stop.is_set():
                try:
                    raw = ws.recv()
                except websocket.WebSocketTimeoutException:
                    if time.monotonic() - last_frame > 120:
                        raise KiwoomError("2분 동안 아무 신호도 오지 않음")
                    continue
                if not raw:
                    raise KiwoomError("키움이 연결을 닫음")
                last_frame = time.monotonic()
                self._on_frame(ws, raw)
        finally:
            ws.close()

    def _on_frame(self, ws, raw):
        received = now()
        try:
            msg = json.loads(raw)
        except ValueError:
            return
        kind = msg.get("trnm")
        if kind == "PING":
            ws.send(raw)
        elif kind in ("LOGIN", "REG"):
            if str(msg.get("return_code", 0)) != "0":
                raise KiwoomError(explain(f"{kind} 실패: {msg.get('return_msg')} ({msg.get('return_code')})"))
            if kind == "LOGIN":
                ws.send(json.dumps({"trnm": "REG", "grp_no": "1", "refresh": "1", "data": [
                    {"item": [{"jmcode": SYMBOL, "stex_tp": self.exchange}], "type": ["FE"]}]}))
            else:
                self.status = "연결됨"
                self.log("SPY 실시간 시세 등록 완료")
        elif kind == "REAL":
            for d in msg.get("data") or []:
                v = d.get("values")
                if isinstance(v, list):
                    v = v[0] if v else {}
                price = number((v or {}).get("10"))
                if d.get("type") == "FE" and d.get("item") == SYMBOL and price:
                    self.ticks.append((received, price, number(v.get("28")), number(v.get("27")),
                                       delay_seconds(received, v.get("20")), v.get("290", "")))
        elif kind == "SYSTEM":
            self.log(f"키움 안내: {msg.get('message')}")


# ------------------------------------------------------------------ 무료 시세(Yahoo)
def yahoo_open(symbol):
    req = urllib.request.Request(YAHOO_URL.format(urllib.request.quote(symbol)),
                                 headers={"User-Agent": "Mozilla/5.0"})
    return urllib.request.urlopen(req, timeout=15)


def yahoo_bars(symbol):
    """[(봉 시작 시각, 종가)]"""
    with yahoo_open(symbol) as r:
        res = json.loads(r.read())["chart"]["result"][0]
    closes = res["indicators"]["quote"][0].get("close") or []
    return [(datetime.fromtimestamp(t, KST), c)
            for t, c in zip(res.get("timestamp") or [], closes) if c]


def sync_clock():
    """PC 시계가 틀리면 13시 기준이 어긋나므로 서버 시각으로 맞춘다."""
    global _clock_fix
    with yahoo_open("JPY=X") as r:
        server = parsedate_to_datetime(r.headers["Date"])
    _clock_fix = server - datetime.now(timezone.utc)
    return _clock_fix.total_seconds()


def bar_change(bars, day, t0=BASE_T, t1=SIGNAL_T):
    """기존 13시 신호와 같은 계산: 각 시각 전에 시작한 마지막 1분봉의 종가를 비교. (변화율, 마지막 봉이 끝난 시각)"""
    today = [(t, c) for t, c in bars if t.date() == day]
    a = [c for t, c in today if t < at(day, t0)]
    b = [(t, c) for t, c in today if t < at(day, t1)]
    if not a or not b:
        return None, None
    return b[-1][1] / a[-1] - 1, b[-1][0] + timedelta(minutes=1)


def yahoo_change(symbol, day, log):
    try:
        chg, end = bar_change(yahoo_bars(symbol), day)
    except Exception as e:
        log(f"{symbol} 조회 실패: {e}")
        return None, None, False
    return chg, end, bool(end and end >= at(day, SIGNAL_T) - timedelta(minutes=5))


# ------------------------------------------------------------------ 계산
def sign(x):
    return 0 if not x else (1 if x > 0 else -1)


def word(x):
    return "확인 못함" if x is None else ("보합", "상승", "하락")[sign(x)]


def agree(*changes):
    """모두 상승이면 매수, 모두 하락이면 매도, 아니면 관망. 하나라도 모르면 None."""
    if any(c is None for c in changes):
        return None
    signs = {sign(c) for c in changes}
    return "매수" if signs == {1} else "매도" if signs == {-1} else "관망"


def spy_summary(ticks, day):
    """12시와 13시 직전의 마지막 체결로 방향을 정하고, 시세 품질을 잰다."""
    t0, t1 = at(day, BASE_T), at(day, SIGNAL_T)
    before = [x for x in ticks if x[0] < t0]
    hour = [x for x in ticks if t0 <= x[0] < t1]
    out = dict(chg=None, p0=None, p1=None, ticks=len(hour), delay=None, max_gap=None,
               spread=None, age0=None, age1=None)
    delays = [x[4] for x in hour if x[4] is not None]
    spreads = [x[3] - x[2] for x in hour if x[2] and x[3] and x[3] >= x[2]]
    if delays:
        out["delay"] = statistics.median(delays)
    if spreads:
        out["spread"] = statistics.median(spreads)
    if hour:
        times = [t0] + [x[0] for x in hour] + [t1]
        out["max_gap"] = max((b - a).total_seconds() for a, b in zip(times, times[1:]))
    if before and hour:
        a, b = before[-1], hour[-1]
        out.update(p0=a[1], p1=b[1], chg=b[1] / a[1] - 1,
                   age0=(t0 - a[0]).total_seconds(), age1=(t1 - b[0]).total_seconds())
    return out


def result_text(spy, jpy, nk, nk_fresh):
    lines = [f"SPY(S&P500)  {word(spy['chg'])}  {pct(spy['chg'])}",
             f"엔/달러  {word(jpy)}  {pct(jpy)}",
             f"닛케이  {word(nk) if nk_fresh else '늦음, 영웅문에서 확인'}  {pct(nk) if nk_fresh else ''}".rstrip()]
    two = agree(spy["chg"], jpy)
    full = agree(spy["chg"], jpy, nk if nk_fresh else None)
    if two is None:
        head = "시세가 부족해 판단 못함"
    elif full is None and two != "관망":
        head = f"닛케이도 {'상승' if two == '매수' else '하락'}이면 {two}, 아니면 관망"
    else:
        head = full or "관망"
    lines.append(f"후보 신호(닛케이 제외): {two or '판단 못함'}")
    if spy["chg"] is not None:
        if spy["spread"] and abs(spy["p1"] - spy["p0"]) <= spy["spread"]:
            lines.append("주의: SPY가 거의 움직이지 않아 방향을 믿기 어렵습니다.")
        if max(spy["age0"], spy["age1"]) > 60:
            lines.append("주의: 12시나 13시 직전 1분 동안 SPY 체결이 없었습니다.")
        if spy["delay"] is not None and spy["delay"] > 60:
            lines.append(f"주의: SPY 시세가 약 {spy['delay'] / 60:.0f}분 늦습니다.")
    return head, lines


def pct(x):
    return "" if x is None else f"{x * 100:+.3f}%"


# ------------------------------------------------------------------ 기록
FIELDS = ["날짜", "SPY_12시", "SPY_13시", "SPY_변화%", "SPY_체결수", "SPY_지연초", "SPY_최대공백초",
          "SPY_호가차이", "12시전_마지막체결_초", "13시전_마지막체결_초", "연결끊김", "PC시계보정초",
          "엔달러_변화%", "닛케이_13시조회_변화%", "닛케이_13시조회_마지막시각", "선물_변화%", "닛케이_나중조회_변화%",
          "SPY와선물_방향같음", "신호_SPY", "신호_선물", "서버", "메모"]


def write_row(row):
    os.makedirs(RESULT_DIR, exist_ok=True)
    path = os.path.join(RESULT_DIR, "results.csv")
    new = not os.path.exists(path)
    try:
        f = open(path, "a", newline="", encoding="utf-8" if not new else "utf-8-sig")
    except PermissionError:   # 엑셀로 열어 둔 경우
        path = os.path.join(RESULT_DIR, f"results_{row['날짜']}.csv")
        new = not os.path.exists(path)
        f = open(path, "a", newline="", encoding="utf-8" if not new else "utf-8-sig")
    with f:
        w = csv.DictWriter(f, FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)


def write_ticks(ticks, day):
    os.makedirs(RESULT_DIR, exist_ok=True)
    with open(os.path.join(RESULT_DIR, f"ticks_{day}.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["received", "price", "bid", "ask", "delay_s", "session"])
        for t, *rest in ticks:
            w.writerow([t.strftime("%H:%M:%S.%f")[:-3], *rest])


def log(text):
    os.makedirs(RESULT_DIR, exist_ok=True)
    line = f"{now():%Y-%m-%d %H:%M:%S} {text}"
    with open(os.path.join(RESULT_DIR, "log.txt"), "a", encoding="utf-8") as f:
        f.write(line + "\n")
    if sys.stdout:
        print(line, flush=True)


# ------------------------------------------------------------------ 휴대폰 알림(선택)
def phone_topic():
    try:
        with open(PHONE_FILE, encoding="ascii") as f:
            return f.read().strip()
    except OSError:
        return ""


def phone_on():
    """받는 주소를 만든다. 주소를 아는 사람은 알림을 볼 수 있으므로 추측할 수 없게 짓는다."""
    if not phone_topic():
        os.makedirs(KEY_DIR, exist_ok=True)
        with open(PHONE_FILE, "w", encoding="ascii") as f:
            f.write("spy-" + secrets.token_hex(10))
    return phone_topic()


def phone_send(title, lines):
    """신호 문구만 보낸다. 실패해도 예외를 내지 않는다."""
    topic, url = phone_topic(), PHONE_URL
    if not topic:
        return False
    text = "\n".join(["[시험용] 매매 기준이 아닙니다. 영웅문에서 확인하세요."] + lines)
    body = json.dumps({"topic": topic, "title": title, "message": text, "priority": 4}).encode()
    for wait in (0, 3, 10):
        time.sleep(wait)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, body), timeout=10):
                log("휴대폰 전송 완료")
                return True
        except Exception as e:
            log(f"휴대폰 전송 실패: {e}")
    return False


# ------------------------------------------------------------------ 하루 작업
class Day(threading.Thread):
    """화면과 분리된 하루 작업. 화면은 title, lines만 읽는다."""

    def __init__(self, keys):
        super().__init__(daemon=True)
        self.feed = Feed(keys, log)
        self.title, self.lines, self.popup, self.done = "준비 중", [], False, False

    def run(self):
        try:
            self._run()
        except Exception:
            log("오류\n" + traceback.format_exc())
            self.title, self.lines = "오류가 났습니다", ["results 폴더의 log.txt 를 보내 주세요."]
            self.popup = True
        finally:
            self.feed.stop.set()
            self.done = True

    def _until(self, target, title):
        while now() < target:
            self.title = title
            last = self.feed.ticks[-1] if self.feed.ticks else None
            self.lines = [f"키움: {self.feed.status}",
                          f"SPY {last[1]:.2f} ({last[0]:%H:%M:%S})" if last else "SPY 체결을 기다리는 중"]
            time.sleep(min(1, max(0.01, (target - now()).total_seconds())))

    def _run(self):
        try:
            fix = sync_clock()
        except Exception as e:
            fix = None
            log(f"시계 확인 실패: {e}")
        day = now().date()
        if day.weekday() >= 5:
            self.title = "주말에는 쉽니다"
            return
        if now() >= at(day, BASE_T):
            self.title = "12시 이후에 켜져 오늘은 비교할 수 없습니다"
            self.lines = ["평일 11:50 전에 PC를 켜 두면 자동으로 실행됩니다."]
            log(self.title)
            return
        self.feed.start()
        self._until(at(day, BASE_T), "12시 기준값을 기다리는 중")
        self._until(at(day, SIGNAL_T) + timedelta(seconds=3), "13시를 기다리는 중")

        ticks = list(self.feed.ticks)
        spy = spy_summary(ticks, day)
        jpy, _, jpy_ok = yahoo_change("JPY=X", day, log)
        jpy = jpy if jpy_ok else None
        nk, nk_end, nk_ok = yahoo_change("^N225", day, log)
        head, lines = result_text(spy, jpy, nk, nk_ok)
        self.title, self.lines, self.popup = f"13시 시험 결과: {head}", lines, True
        # 따로 돌려서 전송이 늦거나 실패해도 아래 기록에 영향이 없게 한다
        threading.Thread(target=phone_send, args=(f"{day:%m/%d} {self.title}", list(lines)), daemon=True).start()
        log(f"{self.title} | " + " | ".join(lines))
        drops = self.feed.drops
        write_ticks(ticks, day)
        self._save_chart(day)
        self.feed.stop.set()

        late = {"ES=F": None, "^N225": None}   # 13시 직전 봉까지 도착한 뒤의 값
        while None in late.values() and now() < at(day, COMPARE_END_T):
            if now() >= at(day, COMPARE_T):
                for symbol in [k for k, v in late.items() if v is None]:
                    chg, end, _ = yahoo_change(symbol, day, log)
                    if end and end >= at(day, SIGNAL_T) - timedelta(minutes=1):
                        late[symbol] = chg
            if None in late.values():
                time.sleep(SLEEP_COMPARE)
        es, nk2 = late["ES=F"], late["^N225"]
        same = None if es is None or spy["chg"] is None else sign(es) == sign(spy["chg"])

        def p(x):
            return "" if x is None else f"{x * 100:.4f}"

        def n(x, d=0):
            return "" if x is None else f"{x:.{d}f}"

        write_row(dict(zip(FIELDS, [
            day.isoformat(), n(spy["p0"], 4), n(spy["p1"], 4), p(spy["chg"]), spy["ticks"], n(spy["delay"]),
            n(spy["max_gap"]), n(spy["spread"], 4), n(spy["age0"]), n(spy["age1"]), drops, n(fix, 1),
            p(jpy), p(nk), f"{nk_end:%H:%M}" if nk_end else "", p(es), p(nk2),
            "" if same is None else ("같음" if same else "다름"),
            agree(spy["chg"], jpy, nk2) or "", agree(es, jpy, nk2) or "", self.feed.server,
            "" if spy["ticks"] else f"SPY 체결 없음: {self.feed.status}"])))
        self.lines = lines + ["", f"S&P500 선물(10분 늦은 시세)  {word(es)}  {pct(es)}",
                              "비교 못함" if same is None else "SPY와 선물의 방향이 " + ("같습니다." if same else "다릅니다.")]
        log("선물 비교: " + self.lines[-2] + " / " + self.lines[-1])

    def _save_chart(self, day):
        try:
            data = call(self.feed.token, self.feed.server, "usa06011", {
                "stex_tp": self.feed.exchange, "stk_cd": SYMBOL, "tic_scope": "1",
                "upd_stkpc_tp": "0", "exrt_appl_tp": "0"})
            with open(os.path.join(RESULT_DIR, f"chart_{day}.json"), "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
        except Exception as e:
            log(f"분봉 저장 실패: {e}")


SLEEP_COMPARE = 60


# ------------------------------------------------------------------ 화면
def day_window():
    import tkinter as tk
    root = tk.Tk()
    root.title("13시 SPY 시험 (주문 기능 없음)")
    root.geometry("460x400")
    title = tk.Label(root, font=("맑은 고딕", 14, "bold"), wraplength=430, justify="left", anchor="w")
    title.pack(fill="x", padx=14, pady=(14, 8))
    body = tk.Label(root, font=("맑은 고딕", 11), wraplength=430, justify="left", anchor="nw")
    body.pack(fill="both", expand=True, padx=14)
    tk.Label(root, text="시험용입니다. 실제 판단은 영웅문 화면으로 확인하세요.",
             font=("맑은 고딕", 9), fg="#666").pack(pady=(0, 8))
    try:
        job = Day(load_keys())
    except Exception as e:
        title.config(text="시작하지 못했습니다")
        body.config(text=str(e))
        log(f"시작 실패: {e}")
        root.mainloop()
        return
    job.start()

    def refresh():
        title.config(text=job.title)
        body.config(text="\n".join(job.lines))
        if job.popup:
            job.popup = False
            root.deiconify()
            root.attributes("-topmost", True)
            root.lift()
            root.bell()
        if job.done and now() >= at(now().date(), CLOSE_T):
            root.destroy()   # 다음 날 작업이 새로 열 수 있게 닫는다
            return
        root.after(500, refresh)

    refresh()
    root.mainloop()


def keys_window():
    """앱 키를 받아 토큰 발급까지 확인한 뒤 저장한다. 성공하면 True."""
    import tkinter as tk
    root = tk.Tk()
    root.title("키움 앱 키 입력")
    root.geometry("520x270")
    saved = []
    tk.Label(root, text="키는 이 PC에만 암호화되어 저장됩니다. 채팅에는 올리지 마세요.",
             font=("맑은 고딕", 10)).pack(pady=(14, 6))
    entries = []

    def paste(entry):
        try:
            text = root.clipboard_get().strip()
        except tk.TclError:
            msg.config(text="복사된 내용이 없습니다. 키 파일에서 먼저 복사해 주세요.")
            return
        entry.delete(0, "end")
        entry.insert(0, text)
        msg.config(text="")

    for name in ("앱 키 (App Key)", "시크릿 키 (Secret Key)"):
        tk.Label(root, text=name, font=("맑은 고딕", 10), anchor="w").pack(fill="x", padx=20)
        row = tk.Frame(root)
        row.pack(fill="x", padx=20, pady=(0, 6))
        e = tk.Entry(row, show="*")
        e.pack(side="left", fill="x", expand=True)
        # 한글 입력 상태에서는 Ctrl+V가 듣지 않으므로 버튼으로도 넣을 수 있게 한다
        tk.Button(row, text="붙여넣기", font=("맑은 고딕", 9), command=lambda e=e: paste(e)).pack(side="left", padx=(6, 0))
        entries.append(e)
    msg = tk.Label(root, font=("맑은 고딕", 10), fg="#b00", wraplength=480, justify="left")

    def submit():
        a, s = (e.get().strip() for e in entries)
        if not a or not s:
            msg.config(text="두 칸을 모두 채워 주세요.")
            return
        msg.config(text="키움에 확인하는 중...")
        root.update()
        try:
            save_keys(a, s, find_server(a, s))
        except Exception as e:
            msg.config(text=str(e))
            return
        saved.append(True)
        root.destroy()

    tk.Button(root, text="확인하고 저장", font=("맑은 고딕", 11), command=submit).pack(pady=6)
    msg.pack(padx=20)
    root.mainloop()
    return bool(saved)


def check(seconds=60):
    """지금 SPY 시세가 들어오는지 본다."""
    try:
        print(f"PC 시계 보정: {sync_clock():+.1f}초")
    except Exception as e:
        print(f"시계 확인 실패: {e}")
    feed = Feed(load_keys(), lambda s: print("  " + s))
    feed.start()
    print(f"{feed.server} 키로 {seconds}초 동안 SPY 시세를 받아 봅니다...")
    time.sleep(seconds)
    feed.stop.set()
    ticks = list(feed.ticks)
    if not ticks:
        print(f"\n결과: SPY 체결이 들어오지 않았습니다. (상태: {feed.status})")
        print("미국주식 주간거래 시간(평일 10:00~17:45쯤)인지 확인하고 다시 해 보세요.")
        if feed.server == "모의투자":
            print("그 시간에도 안 되면 모의투자에서는 SPY 시세를 주지 않는 것이라 실전투자 키가 필요합니다.")
        return False
    d = [x[4] for x in ticks if x[4] is not None]
    print(f"\n결과: 정상 ({feed.server}). 체결 {len(ticks)}건, 마지막 가격 {ticks[-1][1]:.2f}달러"
          + ((", 지연 1분 미만" if statistics.median(d) < 60 else f", 지연 약 {statistics.median(d) / 60:.0f}분") if d else ""))
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keys", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--phone", action="store_true", help="휴대폰 알림을 켜고 시험 알림을 보낸다")
    a = ap.parse_args()
    if a.phone:
        print(f"알림 주소: {phone_on()}")
        return 0 if phone_send("13시 SPY 시험 알림 연결됨", ["평일 13시에 결과를 여기로 보냅니다."]) else 1
    if a.keys:
        return 0 if keys_window() else 1
    if a.check:
        try:
            return 0 if check() else 1
        except KiwoomError as e:
            print(e)
            return 1
    day_window()
    return 0


if __name__ == "__main__":
    sys.exit(main())
