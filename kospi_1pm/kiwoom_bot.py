# -*- coding: utf-8 -*-
"""
키움 영웅문 OpenAPI+ 미니코스피 자동매매 봇

1단계(기본, mode="paper"): 실시간 미니선물 가격으로 신호대로 '가상' 진입·청산하고 기록만 합니다. 주문을 내지 않습니다.
2단계(mode="live"): 같은 규칙으로 실제 주문(시장가)을 냅니다. 키움 '모의투자' 서버에서만 허용되고,
                   실전 서버에서는 bot_settings.json에 "allow_real": true를 직접 넣어야 합니다.

자동으로 하는 매매
  오전 신호: 08:40 판단(정식/보조) → 09:00 시장가 진입 → 10:00 손절 점검(진입가 대비 0.5% 반대) → 15:15 청산
  13시 신호: 13:00 가격 기록 → 세 시장 데이터가 들어오면(보통 13:15~13:25) 진입 → 15:15 청산
            무료 해외 시세가 늦어서 판단이 13:00보다 늦습니다. 기록에 13:00 가격(ref_px)과 실제 진입가를 함께 남깁니다.
안전장치
  - 하루 손실 한도(daily_loss_pt, 계약 수 반영) 도달 → 전부 청산, 그날 매매 중지
  - [비상 정지] 버튼 또는 같은 폴더에 STOP 파일 → 전부 청산, 그날 매매 중지
  - 15:15 이후 신규 진입 없음, 15:15에 전부 청산. 최대 보유 계약 max_qty 초과 주문 안 함
  - 실시간 가격이 30초 넘게 안 들어오면 진입하지 않고 기다림

실행: 32비트 Python에서  kiwoom_bot.py   (start_bot_windows.bat)
신호 계산(yfinance)은 64비트 Python의 kospi_1pm_signal.py --bot-signal 로 따로 돌립니다.
"""
import csv
import json
import os
import queue
import subprocess
import sys
import threading
from datetime import datetime, time as dtime, timedelta

try:
    from zoneinfo import ZoneInfo
    KST = ZoneInfo("Asia/Seoul")
except Exception:                      # tzdata 없는 PC: 고정 +9시간
    from datetime import timezone
    KST = timezone(timedelta(hours=9))

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(HERE, "bot_settings.json")
STATE_FILE = os.path.join(HERE, "bot_state.json")
TRADES_FILE = os.path.join(HERE, "bot_trades.csv")
STOP_FILE = os.path.join(HERE, "STOP")
MULTIPLIER = 50_000                    # 미니 KOSPI200 선물 1pt = 5만 원

DEFAULTS = dict(
    code="",                # 미니선물 종목코드(영웅문 화면의 코드). 월물이 바뀌면 바꿔 넣기
    account="",             # 선물옵션 계좌번호(빈칸이면 로그인 후 첫 계좌)
    mode="paper",           # paper = 기록만 / live = 실제 주문
    allow_real=False,       # live를 키움 실전 서버에서 허용(모의투자 서버는 항상 허용)
    qty=1,                  # 정식 신호 계약 수
    weak_qty=1,             # 보조 신호 계약 수
    max_qty=2,              # 동시에 들고 있을 최대 계약 수(순포지션)
    daily_loss_pt=10.0,     # 하루 손실 한도(pt, 계약 수 반영 합계)
    morning=True,           # 오전 신호 사용
    morning_weak=True,      # 오전 보조 신호 사용
    pm=True,                # 13시 신호 사용
    signal_python="",       # 64비트 Python 경로(설치 스크립트가 채움)
)

T_MORNING_SIG = dtime(8, 40)
T_MORNING_IN = dtime(9, 0, 5)
T_MORNING_LATE = dtime(9, 30)          # 이때까지 가격이 없으면 오전 진입 포기
T_CUT = dtime(10, 0, 30)
CUT_PCT = 0.005
T_PM_REF = dtime(13, 0)
T_PM_SIG = dtime(13, 0, 30)
T_PM_LAST = dtime(13, 45)              # 이 시각까지 신호 데이터가 안 오면 13시 매매 포기
T_EXIT = dtime(15, 15)
T_EXIT_GIVEUP = dtime(15, 19)
PRICE_STALE_SEC = 30


def load_settings():
    cfg = dict(DEFAULTS)
    try:
        with open(SETTINGS_FILE, encoding="utf-8-sig") as f:     # 메모장·PowerShell이 붙이는 BOM 허용
            cfg.update(json.load(f))
    except FileNotFoundError:
        save_settings(cfg)
    except Exception as e:
        raise SystemExit(f"bot_settings.json을 읽지 못했습니다: {e}")
    return cfg


def save_settings(cfg):
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


# ------------------------------------------------------------------ 신호 (64비트 Python 따로 실행)
class Signals:
    """kospi_1pm_signal.py --bot-signal 을 백그라운드로 돌리고 결과를 큐로 넘긴다."""

    def __init__(self, cfg):
        self.py = cfg.get("signal_python") or ""
        self.q = queue.Queue()
        self.busy = set()

    def _cmd(self, kind):
        if self.py:
            base = [self.py]
        elif os.name == "nt":
            base = ["py", "-3"]
        else:
            base = [sys.executable]
        return base + [os.path.join(HERE, "kospi_1pm_signal.py"), "--bot-signal", kind]

    def request(self, kind):
        if kind in self.busy:
            return
        self.busy.add(kind)

        def run():
            try:
                flags = 0x08000000 if os.name == "nt" else 0   # CREATE_NO_WINDOW
                out = subprocess.run(self._cmd(kind), capture_output=True, text=True, encoding="utf-8",
                                     timeout=240, creationflags=flags)
                line = [x for x in out.stdout.strip().splitlines() if x.startswith("{")]
                res = json.loads(line[-1]) if line else dict(kind=kind, ready=False,
                                                              error=(out.stderr or "출력 없음")[-200:])
            except Exception as e:
                res = dict(kind=kind, ready=False, error=str(e)[:200])
            self.q.put((kind, res))
        threading.Thread(target=run, daemon=True).start()

    def poll(self):
        out = []
        while True:
            try:
                kind, res = self.q.get_nowait()
            except queue.Empty:
                return out
            self.busy.discard(kind)
            out.append((kind, res))


# ------------------------------------------------------------------ 봇 본체 (키움과 무관, 시험 가능)
class BotCore:
    """시각과 가격만 받아 규칙대로 포지션(다리 legs)을 열고 닫는다. 주문은 broker.order(delta)로만 낸다."""

    def __init__(self, cfg, broker, signals, now_fn=lambda: datetime.now(KST), notify=print,
                 state_file=STATE_FILE, trades_file=TRADES_FILE, stop_file=STOP_FILE):
        self.cfg, self.broker, self.signals = cfg, broker, signals
        self.now_fn, self.notify = now_fn, notify
        self.state_file, self.trades_file, self.stop_file = state_file, trades_file, stop_file
        self.px = None
        self.px_t = None
        self._reset(None)
        self._load_state()

    # ---- 상태
    def _reset(self, day):
        self.day = day
        self.legs = []            # 열린 다리
        self.halted = False
        self.done = set()         # 처리한 단계: morning_sig, morning_in, cut, pm_ref, pm, exit
        self.morning = None       # 오전 신호 결과
        self.pm_ref = None        # 13:00 가격
        self.pm_next = None       # 13시 신호 다음 요청 시각

    def _load_state(self):
        try:
            with open(self.state_file, encoding="utf-8") as f:
                st = json.load(f)
        except Exception:
            return
        today = self.now_fn().date()
        if st.get("day") != today.isoformat():
            if st.get("legs"):
                self.notify(f"{st.get('day')}에 청산 안 된 포지션 기록이 있습니다. HTS에서 잔고를 확인하세요!")
            return
        self.day = today
        self.legs = st.get("legs", [])
        self.halted = st.get("halted", False)
        self.done = set(st.get("done", []))
        self.pm_ref = st.get("pm_ref")
        self.morning = st.get("morning")
        if self.legs:
            self.notify(f"재시작: 오늘 열린 포지션 {len(self.legs)}개를 이어서 관리합니다.")

    def _save_state(self):
        st = dict(day=self.day.isoformat() if self.day else None, legs=self.legs, halted=self.halted,
                  done=sorted(self.done), pm_ref=self.pm_ref, morning=self.morning)
        tmp = self.state_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.state_file)

    # ---- 가격
    def on_price(self, px):
        self.px, self.px_t = float(px), self.now_fn()

    def fresh(self, now):
        return self.px is not None and (now - self.px_t).total_seconds() <= PRICE_STALE_SEC

    def net(self):
        return sum(l["side"] * l["qty"] for l in self.legs)

    def pnl_pt(self):
        """오늘 실현 + 미실현 손익(pt × 계약 수)."""
        real = sum(r["pt"] * r["qty"] for r in self._today_closed())
        open_ = sum((self.px - l["entry_px"]) * l["side"] * l["qty"] for l in self.legs) if self.px else 0.0
        return real + open_

    def _today_closed(self):
        if not self.day or not os.path.exists(self.trades_file):
            return []
        with open(self.trades_file, encoding="utf-8-sig") as f:
            return [dict(pt=float(r["pt"]), qty=int(r["qty"])) for r in csv.DictReader(f)
                    if r["date"] == self.day.isoformat() and r["mode"] == self.cfg["mode"] and r["pt"]]

    # ---- 매매
    def open_leg(self, now, rule, grade, side_txt, qty, ref_t=None, ref_px=None, info=""):
        side = 1 if side_txt == "매수" else -1
        if abs(self.net() + side * qty) > self.cfg["max_qty"]:
            self.notify(f"[{rule}] 최대 보유 {self.cfg['max_qty']}계약을 넘어 진입하지 않습니다.")
            return False
        self.broker.order(side * qty, f"{rule} {side_txt} 진입")
        self.legs.append(dict(rule=rule, grade=grade, side=side, qty=qty, entry_t=now.strftime("%H:%M:%S"),
                              entry_px=self.px, ref_t=ref_t, ref_px=ref_px, info=info))
        self._save_state()
        self.notify(f"[{rule}] {grade} {side_txt} {qty}계약 진입 {self.px:.2f} ({info})")
        return True

    def close_leg(self, now, leg, note):
        self.broker.order(-leg["side"] * leg["qty"], f"{leg['rule']} 청산 ({note})")
        pt = (self.px - leg["entry_px"]) * leg["side"]
        self.legs.remove(leg)
        self._write_trade(leg, now, pt, note)
        self._save_state()
        self.notify(f"[{leg['rule']}] 청산 {self.px:.2f} · {pt:+.2f}pt × {leg['qty']} = "
                    f"{pt * leg['qty'] * MULTIPLIER:+,.0f}원 ({note})")

    def close_all(self, now, note):
        for leg in list(self.legs):
            self.close_leg(now, leg, note)

    def halt(self, now, why):
        if self.halted:
            return
        self.halted = True
        if self.legs:
            if self.fresh(now):
                self.close_all(now, why)
            else:
                self.notify(f"{why}: 실시간 가격이 없어 청산 주문을 못 냈습니다. HTS에서 직접 청산하세요!")
        self._save_state()
        self.notify(f"오늘 매매를 중지했습니다 ({why}).")

    def fill(self, side, px):
        """실제 체결 통보: 같은 방향이면서 아직 체결가를 못 받은 다리의 진입가를 체결가로 바꾼다."""
        for leg in self.legs:
            if leg["side"] == side and not leg.get("filled"):
                leg["entry_px"], leg["filled"] = float(px), True
                self._save_state()
                return

    def _write_trade(self, leg, now, pt, note):
        new = not os.path.exists(self.trades_file)
        with open(self.trades_file, "a", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["date", "mode", "rule", "grade", "side", "qty", "ref_time", "ref_px", "entry_time",
                            "entry_px", "exit_time", "exit_px", "pt", "krw", "note", "info"])
            w.writerow([self.day.isoformat(), self.cfg["mode"], leg["rule"], leg["grade"],
                        "매수" if leg["side"] > 0 else "매도", leg["qty"], leg.get("ref_t") or "",
                        f"{leg['ref_px']:.2f}" if leg.get("ref_px") else "", leg["entry_t"],
                        f"{leg['entry_px']:.2f}", now.strftime("%H:%M:%S"), f"{self.px:.2f}", f"{pt:.2f}",
                        f"{pt * leg['qty'] * MULTIPLIER:.0f}", note, leg.get("info", "")])

    # ---- 1초마다
    def step(self):
        now = self.now_fn()
        day, t = now.date(), now.time()
        if day != self.day:
            if self.legs:
                self.notify("날짜가 바뀌었는데 어제 포지션이 남아 있습니다. HTS에서 잔고를 확인하세요!")
            self._reset(day)
            self._save_state()
        if now.weekday() >= 5:
            return
        for kind, res in self.signals.poll():
            self._on_signal(now, kind, res)
        if self.halted:
            return
        if os.path.exists(self.stop_file):
            self.halt(now, "STOP 파일")
            return
        if self.legs and self.px is not None and self.pnl_pt() <= -abs(self.cfg["daily_loss_pt"]):
            self.halt(now, f"하루 손실 한도 {self.cfg['daily_loss_pt']:g}pt")
            return

        # 오전 신호
        if self.cfg["morning"] and T_MORNING_SIG <= t < T_MORNING_LATE and "morning_sig" not in self.done:
            self.done.add("morning_sig")
            self.signals.request("morning")
        m = self.morning
        if "morning_in" not in self.done and t >= T_MORNING_IN and (m or t > T_MORNING_LATE):
            if not m or not m.get("side") or (m.get("grade") == "보조" and not self.cfg["morning_weak"]):
                self.done.add("morning_in")
            elif t > T_MORNING_LATE:
                self.done.add("morning_in")
                self.notify("오전 신호: 09:30까지 실시간 가격이 없어 진입을 포기했습니다.")
            elif self.fresh(now):
                self.done.add("morning_in")
                qty = self.cfg["qty"] if m["grade"] == "정식" else self.cfg["weak_qty"]
                self.open_leg(now, "오전", m["grade"], m["side"], qty, info=m.get("info", ""))
        if "cut" not in self.done and t >= T_CUT and (self.fresh(now) or t >= T_PM_REF):
            self.done.add("cut")
            for leg in [l for l in self.legs if l["rule"] == "오전"]:
                if self.fresh(now) and (self.px - leg["entry_px"]) * leg["side"] < -leg["entry_px"] * CUT_PCT:
                    self.close_leg(now, leg, "10시 손절")

        # 13시 신호
        if self.cfg["pm"] and T_PM_REF <= t < T_PM_SIG and "pm_ref" not in self.done and self.fresh(now):
            self.done.add("pm_ref")
            self.pm_ref = self.px
            self._save_state()
        if self.cfg["pm"] and "pm" not in self.done and T_PM_SIG <= t <= T_PM_LAST:
            if self.pm_next is None or now >= self.pm_next:
                self.pm_next = now + timedelta(seconds=60)
                self.signals.request("pm")
        if self.cfg["pm"] and "pm" not in self.done and t > T_PM_LAST:
            self.done.add("pm")
            self._save_state()
            self.notify("13시 신호: 13:45까지 해외 시세가 다 들어오지 않아 오늘은 매매하지 않습니다.")

        # 청산
        if t >= T_EXIT and "exit" not in self.done:
            if not self.legs:
                self.done.add("exit")
            elif self.fresh(now):
                self.done.add("exit")
                self.close_all(now, "15:15 청산")
            elif t >= T_EXIT_GIVEUP:
                self.done.add("exit")
                self.notify("15:19까지 실시간 가격이 없어 청산 주문을 못 냈습니다. HTS에서 직접 청산하세요!")

    def _on_signal(self, now, kind, res):
        t = now.time()
        name = "오전" if kind == "morning" else "13시"
        if res.get("error"):
            self.notify(f"{name} 신호 계산 오류: {res['error'][-150:]}")
        if kind == "morning":
            if not res.get("ready"):
                if t < T_MORNING_LATE:
                    self.done.discard("morning_sig")          # 다음 틱에 다시 요청
                return
            self.morning = res
            self._save_state()
            txt = f"{res['grade']} {res['side']}" if res.get("side") else "없음"
            self.notify(f"오전 신호: {txt} ({res.get('info', '')})" + (f" ⚠ {res['warn']}" if res.get("warn") else ""))
        elif kind == "pm" and "pm" not in self.done and res.get("ready"):
            self.done.add("pm")
            self._save_state()
            if not res.get("side"):
                self.notify(f"13시 신호: 관망 ({res.get('info', '')})")
            elif self.halted or t >= T_EXIT:
                self.notify(f"13시 신호 {res['side']}: 매매 중지 상태라 진입하지 않습니다.")
            elif not self.fresh(now):
                self.notify(f"13시 신호 {res['side']}: 실시간 가격이 없어 진입하지 않았습니다.")
            else:
                self.open_leg(now, "13시", "정식", res["side"], self.cfg["qty"], ref_t="13:00",
                              ref_px=self.pm_ref, info=res.get("info", ""))


# ------------------------------------------------------------------ 키움 OpenAPI+ (Windows, 32비트 Python)
def run_kiwoom():
    from PyQt5.QAxContainer import QAxWidget
    from PyQt5.QtCore import QEventLoop, QTimer, Qt
    from PyQt5.QtWidgets import (QApplication, QInputDialog, QLabel, QMessageBox, QPushButton, QTextEdit,
                                 QVBoxLayout, QWidget)

    cfg = load_settings()
    app = QApplication(sys.argv)
    win = QWidget()
    win.setWindowTitle("미니코스피 봇")
    status = QLabel("키움 로그인 중… 키움 로그인 창이 안 보이면 작업 표시줄이나 Alt+Tab에서 찾으세요")
    status.setWordWrap(True)
    status.setStyleSheet("font-size:15px;font-weight:bold")
    pos = QLabel("")
    logbox = QTextEdit()
    logbox.setReadOnly(True)
    stop_btn = QPushButton("비상 정지 (전부 청산 후 오늘 매매 중지)")
    stop_btn.setStyleSheet("background:#c8371e;color:white;font-weight:bold;padding:8px")
    lay = QVBoxLayout(win)
    for w in (status, pos, logbox, stop_btn):
        lay.addWidget(w)
    win.resize(540, 420)
    win.show()

    def notify(msg):
        now = datetime.now(KST)
        logbox.append(f"{now:%H:%M:%S} {msg}")
        with open(os.path.join(HERE, "bot_log.txt"), "a", encoding="utf-8") as f:
            f.write(f"{now:%Y-%m-%d %H:%M:%S} {msg}\n")

    ocx = QAxWidget("KHOPENAPI.KHOpenAPICtrl.1")
    loop = QEventLoop()
    login = {}

    def on_connect(err):
        login["err"] = err
        loop.quit()
    ocx.OnEventConnect.connect(on_connect)
    ret = ocx.dynamicCall("CommConnect()")
    if ret != 0:
        QMessageBox.critical(win, "로그인", f"키움 로그인 창을 열지 못했습니다 (코드 {ret}).\n"
                             "다른 OpenAPI 프로그램(KOA Studio 등)을 닫고 다시 실행하세요.")
        return
    loop.exec_()
    if login.get("err") != 0:
        QMessageBox.critical(win, "로그인 실패", f"키움 로그인 실패 (코드 {login.get('err')})")
        return
    server_mock = ocx.dynamicCall("GetLoginInfo(QString)", "GetServerGubun") == "1"
    accs = [a for a in ocx.dynamicCall("GetLoginInfo(QString)", "ACCNO").split(";") if a]

    def code_name(c):
        return ocx.dynamicCall("GetMasterCodeName(QString)", c) if c else ""

    code = cfg["code"].strip()
    name = code_name(code)
    if not name and code.upper().startswith("A"):          # 영웅문 화면의 'A' 붙은 코드
        if code_name(code[1:]):
            code = code[1:]
            name = code_name(code)
    if not name:
        code, ok = QInputDialog.getText(win, "종목코드", "미니코스피 선물 근월물 종목코드를 넣으세요\n(영웅문 선물 현재가 화면의 코드):")
        code = code.strip().lstrip("Aa") if ok else ""
        name = code_name(code)
        if not name:
            QMessageBox.critical(win, "종목코드", f"종목코드 '{code}'를 찾지 못했습니다.")
            return
    if cfg["code"] != code:
        cfg["code"] = code
        save_settings(cfg)
    acc = cfg["account"] if cfg["account"] in accs else ""
    if not acc and len(accs) == 1:
        acc = accs[0]
    elif not acc:
        acc, ok = QInputDialog.getItem(win, "계좌", "선물옵션 계좌를 고르세요 (모의투자면 모의 선물옵션 계좌):", accs, 0, False)
        if not ok:
            return
    if cfg["account"] != acc:
        cfg["account"] = acc
        save_settings(cfg)

    live = cfg["mode"] == "live"
    if live and not server_mock and not cfg.get("allow_real"):
        QMessageBox.warning(win, "실전 서버", "실전 서버라 실제 주문이 꺼져 있습니다 (allow_real=false).\n기록 모드로 실행합니다.")
        live = False
        cfg["mode"] = "paper"

    class KiwoomBroker:
        n = 0

        def order(self, delta, why):
            if not live or delta == 0:
                return
            KiwoomBroker.n += 1
            ret = ocx.dynamicCall(
                "SendOrderFO(QString, QString, QString, QString, int, QString, QString, int, QString, QString)",
                [f"bot{KiwoomBroker.n}", "2000", acc, code, 1, "2" if delta > 0 else "1", "3",
                 abs(int(delta)), "0", ""])
            notify(f"주문 {'매수' if delta > 0 else '매도'} {abs(delta)}계약 시장가 ({why}) → "
                   + ("접수" if ret == 0 else f"실패 코드 {ret}. HTS에서 확인하세요!"))

    core = BotCore(cfg, KiwoomBroker(), Signals(cfg), notify=notify)

    def on_real(c, rtype, data):
        if c == code:
            try:
                core.on_price(abs(float(ocx.dynamicCall("GetCommRealData(QString, int)", c, 10))))
            except ValueError:
                pass
    ocx.OnReceiveRealData.connect(on_real)

    def on_chejan(gubun, cnt, fids):
        if gubun != "0":
            return

        def g(fid):
            return ocx.dynamicCall("GetChejanData(int)", fid).strip()
        px, qty = g(910), g(911)
        if px and qty and g(9001).lstrip("A") == code:
            side = 1 if g(907) == "2" else -1
            core.fill(side, abs(float(px)))
            notify(f"체결 {'매수' if side > 0 else '매도'} {qty}계약 {abs(float(px)):.2f}")
    ocx.OnReceiveChejanData.connect(on_chejan)
    ocx.OnReceiveMsg.connect(lambda scr, rq, tr, msg: notify(f"키움: {msg}"))
    ocx.dynamicCall("SetRealReg(QString, QString, QString, QString)", "1000", code, "10", "0")

    win.setWindowFlags(win.windowFlags() | Qt.WindowStaysOnTopHint)     # 로그인 뒤에만 항상 위
    win.show()
    mode_txt = ("실제 주문" if live else "기록만 (주문 안 냄)") + (" · 키움 모의투자 서버" if server_mock else " · 실전 서버")
    notify(f"시작: {name} ({code}) · 계좌 {acc[:4]}**** · {mode_txt}")

    def stop():
        if QMessageBox.question(win, "비상 정지", "열린 포지션을 모두 청산하고 오늘 매매를 멈출까요?") == QMessageBox.Yes:
            core.halt(datetime.now(KST), "비상 정지 버튼")
    stop_btn.clicked.connect(stop)

    def tick():
        try:
            core.step()
        except Exception as e:
            notify(f"오류: {e}")
        now = datetime.now(KST)
        p = f"{core.px:.2f}" if core.px else "가격 대기"
        stale = " (30초 넘게 안 들어옴)" if core.px and not core.fresh(now) else ""
        status.setText(f"{'실제 주문' if live else '기록만'} · {name} {p}{stale} · {now:%H:%M:%S}"
                       + (" · 오늘 매매 중지" if core.halted else ""))
        legs = [f"{l['rule']} {'매수' if l['side'] > 0 else '매도'} {l['qty']}계약 @ {l['entry_px']:.2f}"
                + (f" ({(core.px - l['entry_px']) * l['side']:+.2f}pt)" if core.px else "") for l in core.legs]
        pos.setText("보유: " + (", ".join(legs) if legs else "없음") + f" · 오늘 {core.pnl_pt():+.2f}pt")
    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(1000)
    app.exec_()


if __name__ == "__main__":
    run_kiwoom()
