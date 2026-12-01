# -*- coding: utf-8 -*-
"""
KOSPI200 미니선물 '13시 3시장 일치 신호' 팝업

규칙 (2023-11 ~ 2026-12 KOSPI200 시간봉 백테스트, 승률 약 59%, 214회):
  13:00에 아래 3개의 '직전 1시간' 변화 방향을 본다.
    - USD/JPY 환율      : 12:00 대비 13:00
    - S&P500 선물 (ES)  : 12:00 대비 13:00
    - 닛케이225          : 오전장 마감(11:30) 대비 13:00
  3개 모두 상승 -> 미니선물 매수 / 3개 모두 하락 -> 매도 / 섞이면 관망
  청산: 15:15 ~ 15:20 (종가 동시호가 전)

사용법:
  python kospi_1pm_signal.py            # 상주 모드: 하루 종일 창을 띄워두고 13:00 신호, 15:14 청산 알림
  python kospi_1pm_signal.py --once     # 13시 신호 창 한 번만 (13:00 이전이면 기다렸다가 표시)
  python kospi_1pm_signal.py --exit     # 15:15 청산 알림 창
  python kospi_1pm_signal.py --now      # 시간 상관없이 지금 데이터로 바로 계산 (테스트용)
  python kospi_1pm_signal.py --console  # 창 없이 콘솔에만 출력
"""
import argparse
import csv
import os
import sys
import time
from datetime import datetime, timedelta, time as dtime

try:
    from zoneinfo import ZoneInfo
    KST = ZoneInfo("Asia/Seoul")
except Exception:  # pragma: no cover
    print("tzdata 패키지가 필요합니다: pip install tzdata")
    raise

import yfinance as yf

# ------------------------------------------------------------------ 설정
MULTIPLIER = 50_000          # 미니 KOSPI200 선물 1pt 당 금액(원)
STOP_PT = 8.0                # 참고용 손절폭(pt). 백테스트로 검증한 값 아님 - 본인 기준으로 수정
EXIT_TIME = "15:15"
MAX_WAIT_MIN = 40            # 13:00 데이터가 지연될 때 최대 대기(분)
HERE = os.path.dirname(os.path.abspath(__file__))
LOG_FILE = os.path.join(HERE, "signal_log.csv")

ASSETS = [
    # (표시이름, 야후 티커, 기준시각)
    ("USD/JPY 환율", "JPY=X", dtime(12, 0)),
    ("S&P500 선물(ES)", "ES=F", dtime(12, 0)),
    ("닛케이225", "^N225", dtime(12, 0)),   # 12:00 이전 마지막 값 = 11:30 오전장 마감
]
KS200 = "^KS200"


# ------------------------------------------------------------------ 데이터
def intraday(ticker, day):
    """해당 날짜(KST) 1분봉. index = 봉 시작시각(KST)."""
    df = yf.Ticker(ticker).history(period="5d", interval="1m", auto_adjust=False)
    if df.empty:
        return df
    df.index = df.index.tz_convert(KST)
    return df[df.index.date == day]


def price_at(df, t):
    """시각 t(KST)에 알 수 있는 가격 = t 이전에 시작한 마지막 봉의 종가."""
    sub = df[df.index.time < t]
    if sub.empty:
        return None, None
    return float(sub.Close.iloc[-1]), sub.index[-1] + timedelta(minutes=1)


def compute(day, at=dtime(13, 0)):
    rows, ready = [], True
    for name, tk, base_t in ASSETS:
        try:
            df = intraday(tk, day)
        except Exception as e:  # 네트워크 오류 등
            rows.append(dict(name=name, err=str(e)[:60]))
            ready = False
            continue
        p0, t0 = price_at(df, base_t)
        p1, t1 = price_at(df, at)
        if p0 is None or p1 is None:
            rows.append(dict(name=name, err="데이터 없음"))
            ready = False
            continue
        # 13:00 직전(12:55 이후) 값이 들어왔는지 = 지연 여부
        fresh = t1 >= datetime.combine(day, at, KST) - timedelta(minutes=5)
        ready &= fresh
        chg = p1 / p0 - 1
        rows.append(dict(name=name, p0=p0, t0=t0, p1=p1, t1=t1, chg=chg,
                         dir=(1 if chg > 0 else -1 if chg < 0 else 0), fresh=fresh))
    dirs = [r.get("dir") for r in rows]
    if all(d == 1 for d in dirs):
        sig = "매수"
    elif all(d == -1 for d in dirs):
        sig = "매도"
    else:
        sig = "관망"

    ks = {}
    try:
        k = intraday(KS200, day)
        if not k.empty:
            ks["open"] = float(k.Open.iloc[0])
            ks["now"], ks["t"] = price_at(k, at)
    except Exception:
        pass
    return sig, rows, ready, ks


# ------------------------------------------------------------------ 기록
def log_signal(day, sig, rows, ks):
    new = not os.path.exists(LOG_FILE)
    # 같은 날 기록이 있으면 덮어쓰기
    keep, prev = [], {}
    if not new:
        with open(LOG_FILE, newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                if r["date"] == str(day):
                    prev = r
                else:
                    keep.append(r)
    fields = ["date", "signal", "jpy_chg", "es_chg", "nk_chg", "ks200_1300", "ks200_exit", "paper_pt", "paper_krw"]
    rec = dict(date=str(day), signal=sig,
               jpy_chg=f"{rows[0].get('chg', 0)*100:.3f}", es_chg=f"{rows[1].get('chg', 0)*100:.3f}",
               nk_chg=f"{rows[2].get('chg', 0)*100:.3f}",
               ks200_1300=(f"{ks['now']:.2f}" if ks.get('now') else ""),
               ks200_exit=prev.get("ks200_exit", ""), paper_pt=prev.get("paper_pt", ""),
               paper_krw=prev.get("paper_krw", ""))
    keep.append(rec)
    with open(LOG_FILE, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(keep)


def read_log(day):
    if not os.path.exists(LOG_FILE):
        return None, []
    with open(LOG_FILE, newline="", encoding="utf-8-sig") as f:
        allr = list(csv.DictReader(f))
    today = [r for r in allr if r["date"] == str(day)]
    return (today[0] if today else None), allr


def update_exit(day, exit_px):
    rec, allr = read_log(day)
    if not rec or not rec["ks200_1300"]:
        return None
    side = {"매수": 1, "매도": -1}.get(rec["signal"], 0)
    pt = side * (exit_px - float(rec["ks200_1300"]))
    for r in allr:
        if r["date"] == str(day):
            r["ks200_exit"] = f"{exit_px:.2f}"
            r["paper_pt"] = f"{pt:.2f}" if side else ""
            r["paper_krw"] = f"{pt*MULTIPLIER:.0f}" if side else ""
    with open(LOG_FILE, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(allr[0].keys()))
        w.writeheader()
        w.writerows(allr)
    return rec["signal"], pt if side else None


def stats(allr):
    pts = [float(r["paper_pt"]) for r in allr if r.get("paper_pt")]
    if not pts:
        return "모의 기록 없음"
    win = sum(p > 0 for p in pts) / len(pts) * 100
    return f"누적 모의 {len(pts)}회 · 승률 {win:.0f}% · 합계 {sum(pts):+.2f}pt ({sum(pts)*MULTIPLIER:+,.0f}원)"


# ------------------------------------------------------------------ 체크리스트
def special_day_notes(day):
    notes = []
    if day.weekday() == 3 and 8 <= day.day <= 14:
        notes.append("오늘은 옵션 만기일(둘째 목요일) - 변동성 큼, 수량 줄이기")
        if day.month in (3, 6, 9, 12):
            notes.append("동시만기일 - 마감 직전 프로그램 매매 주의")
    if day.weekday() == 4:
        notes.append("금요일 - 주말 전 포지션 남기지 않기")
    return notes


CHECKLIST = [
    "세 지표 방향이 모두 같을 때만 진입 (하나라도 다르면 관망)",
    "진입 수량: 미니선물 1계약부터 (처음 2~4주는 모의로 기록만)",
    f"손절 주문 먼저 걸기: 진입가 ±{STOP_PT:g}pt (참고값, 본인 기준으로 조정)",
    f"청산: {EXIT_TIME}~15:20, 종가 동시호가 전에 반드시 정리",
    "오늘 FOMC·CPI·고용지표 등 큰 발표가 있는지 확인",
    "HTS 화면에서 숫자 한번 더 확인 (무료 데이터는 지연될 수 있음)",
]


# ------------------------------------------------------------------ 출력
def fmt_rows(rows):
    out = []
    for r in rows:
        if "err" in r:
            out.append((r["name"], "-", "-", "확인불가: " + r["err"], 0))
            continue
        arrow = "▲ 상승" if r["dir"] > 0 else "▼ 하락" if r["dir"] < 0 else "－ 보합"
        stale = "" if r["fresh"] else f"  (지연: {r['t1']:%H:%M} 값)"
        out.append((r["name"], f"{r['p0']:,.2f}", f"{r['p1']:,.2f}",
                    f"{arrow} {r['chg']*100:+.3f}%{stale}", r["dir"]))
    return out


def console(day, sig, rows, ready, ks):
    print(f"\n===== {day} 13:00 신호: {sig} {'(데이터 일부 지연)' if not ready else ''} =====")
    for n, a, b, c, _ in fmt_rows(rows):
        print(f"  {n:16s} 기준 {a:>12s} → 13시 {b:>12s}   {c}")
    if ks.get("now"):
        print(f"  KOSPI200 지수 13시 {ks['now']:.2f} (시가대비 {(ks['now']/ks['open']-1)*100:+.2f}%)")
    for n in special_day_notes(day):
        print("  ! " + n)
    print("  체크리스트:")
    for c in CHECKLIST:
        print("   [ ] " + c)


def font_family():
    if sys.platform.startswith("win"):
        return "Malgun Gothic"
    if sys.platform == "darwin":
        return "Apple SD Gothic Neo"
    return "NanumGothic"


SIG_COLOR = {"매수": "#d62828", "매도": "#1d4ed8", "관망": "#555555"}


def show_signal_window(day, at, do_log=True):
    import tkinter as tk

    F = font_family()
    root = tk.Tk()
    root.title(f"KOSPI 13시 신호 - {day}" + ("" if do_log else "  [테스트 모드: 기록 안 함]"))
    root.attributes("-topmost", True)
    root.configure(bg="white")
    root.geometry("+80+60")

    head = tk.Label(root, text="", font=(F, 40, "bold"), bg="white")
    head.pack(padx=24, pady=(18, 0))
    sub = tk.Label(root, text="", font=(F, 11), bg="white", fg="#666")
    sub.pack()

    tbl = tk.Frame(root, bg="white")
    tbl.pack(padx=20, pady=12)
    ksl = tk.Label(root, text="", font=(F, 11), bg="white")
    ksl.pack()
    notes = tk.Label(root, text="", font=(F, 11, "bold"), bg="white", fg="#b45309", justify="left")
    notes.pack(padx=20, anchor="w")

    box = tk.LabelFrame(root, text=" 체크리스트 ", font=(F, 11, "bold"), bg="white", padx=10, pady=6)
    box.pack(fill="x", padx=20, pady=10)
    for c in CHECKLIST:
        tk.Checkbutton(box, text=c, font=(F, 11), bg="white", anchor="w", justify="left").pack(fill="x")

    statl = tk.Label(root, text="", font=(F, 10), bg="white", fg="#444")
    statl.pack()
    btns = tk.Frame(root, bg="white")
    btns.pack(pady=(6, 16))

    state = {"start": datetime.now(KST), "result": None}

    def render(sig, rows, ready, ks):
        state["result"] = (sig, rows, ready, ks)
        head.config(text=f"{sig}", fg=SIG_COLOR[sig])
        msg = {"매수": "3개 모두 상승 → 미니선물 매수", "매도": "3개 모두 하락 → 미니선물 매도",
               "관망": "방향이 섞임 → 오늘은 거래하지 않음"}[sig]
        if not ready:
            msg += "   ⏳ 일부 데이터 지연 - 자동으로 다시 확인 중"
        sub.config(text=f"{msg}\n갱신 {datetime.now(KST):%H:%M:%S}")
        for w in tbl.winfo_children():
            w.destroy()
        for j, h in enumerate(["지표", "기준값(12:00·닛케이 11:30)", "13시 값", "변화"]):
            tk.Label(tbl, text=h, font=(F, 11, "bold"), bg="#f1f1f1", padx=8, pady=3).grid(row=0, column=j, sticky="nsew")
        for i, (n, a, b, c, d) in enumerate(fmt_rows(rows), 1):
            col = "#d62828" if d > 0 else "#1d4ed8" if d < 0 else "#555"
            for j, v in enumerate([n, a, b, c]):
                tk.Label(tbl, text=v, font=(F, 12, "bold" if j == 3 else "normal"), bg="white",
                         fg=col if j == 3 else "black", padx=8, pady=3, anchor="w").grid(row=i, column=j, sticky="w")
        if ks.get("now"):
            ksl.config(text=f"KOSPI200 지수 13시 {ks['now']:.2f}  (시가 대비 {(ks['now']/ks['open']-1)*100:+.2f}%)")
        notes.config(text="\n".join("⚠ " + n for n in special_day_notes(day)))
        _, allr = read_log(day)
        statl.config(text=stats(allr))

    def refresh(auto=True):
        try:
            r = compute(day, at)
        except Exception as e:
            sub.config(text=f"데이터 오류: {e}")
            r = None
        if r:
            render(*r)
            if r[2] and do_log:
                log_signal(day, r[0], r[1], r[3])
        waited = (datetime.now(KST) - state["start"]).total_seconds() / 60
        if auto and (r is None or not r[2]) and waited < MAX_WAIT_MIN:
            root.after(30_000, refresh)

    def save():
        if state["result"]:
            sig, rows, _, ks = state["result"]
            log_signal(day, sig, rows, ks)
            sub.config(text=sub.cget("text") + "  ✔ 기록됨")

    tk.Button(btns, text="새로고침", font=(F, 11), command=lambda: refresh(False), width=10).pack(side="left", padx=6)
    tk.Button(btns, text="기록 저장", font=(F, 11), command=save, width=10).pack(side="left", padx=6)
    tk.Button(btns, text="닫기", font=(F, 11), command=root.destroy, width=10).pack(side="left", padx=6)

    head.config(text="계산 중…", fg="#999")
    root.after(200, refresh)
    root.bell()
    root.mainloop()


def show_exit_window(day):
    import tkinter as tk

    F = font_family()
    rec, _ = read_log(day)
    ex = None
    try:
        k = intraday(KS200, day)
        if not k.empty:
            ex = float(k.Close.iloc[-1])
    except Exception:
        pass
    res = update_exit(day, ex) if ex else None
    _, allr = read_log(day)

    root = tk.Tk()
    root.title(f"청산 알림 - {day}")
    root.attributes("-topmost", True)
    root.configure(bg="white")
    root.geometry("+80+60")
    sig = rec["signal"] if rec else "기록 없음"
    if sig in ("매수", "매도"):
        title, col = f"⏰ 지금 청산하세요 ({sig} 포지션)", "#b91c1c"
    else:
        title, col = f"오늘 신호: {sig} - 포지션 없음", "#555"
    tk.Label(root, text=title, font=(F, 22, "bold"), fg=col, bg="white").pack(padx=24, pady=(18, 6))
    lines = ["종가 동시호가(15:20) 전에 미니선물 포지션을 정리하세요."]
    if res and res[1] is not None:
        lines.append(f"모의 결과(지수 기준): {res[1]:+.2f}pt  ≈ {res[1]*MULTIPLIER:+,.0f}원 / 1계약")
    lines.append(stats(allr))
    lines.append(f"기록 파일: {LOG_FILE}")
    tk.Label(root, text="\n".join(lines), font=(F, 12), bg="white", justify="left").pack(padx=24, pady=6)
    tk.Button(root, text="확인", font=(F, 12), width=12, command=root.destroy).pack(pady=(6, 18))
    root.bell()
    root.mainloop()


# ------------------------------------------------------------------ 상주 모드
SIGNAL_AT = dtime(13, 0, 30)
EXIT_AT = dtime(15, 14)
EXIT_POPUP_UNTIL = dtime(16, 0)
LOCK_PORT = 47613


def single_instance():
    """이미 실행 중이면 None. 같은 PC에서 창이 두 개 뜨는 것 방지."""
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", LOCK_PORT))
        s.listen(1)
        return s
    except OSError:
        return None


def open_log_file():
    if not os.path.exists(LOG_FILE):
        return
    if sys.platform.startswith("win"):
        os.startfile(LOG_FILE)  # noqa
    elif sys.platform == "darwin":
        os.system(f'open "{LOG_FILE}"')
    else:
        os.system(f'xdg-open "{LOG_FILE}" >/dev/null 2>&1 &')


def fmt_left(sec):
    sec = int(max(sec, 0))
    h, m = divmod(sec // 60, 60)
    return f"{h}시간 {m}분" if h else f"{m}분 {sec % 60}초"


def run_resident():
    import queue
    import threading
    import tkinter as tk
    from tkinter import messagebox

    lock = single_instance()
    if lock is None:
        print("이미 실행 중입니다.")
        return

    F = font_family()
    root = tk.Tk()
    root.title("KOSPI 미니선물 13시 신호")
    root.configure(bg="white")
    root.geometry("+60+40")
    q = queue.Queue()

    # ---- 위젯
    top = tk.Frame(root, bg="#111827")
    top.pack(fill="x")
    clock = tk.Label(top, text="", font=(F, 13, "bold"), fg="white", bg="#111827")
    clock.pack(side="left", padx=14, pady=8)
    status = tk.Label(top, text="", font=(F, 12), fg="#fde68a", bg="#111827")
    status.pack(side="right", padx=14)

    head = tk.Label(root, text="대기", font=(F, 40, "bold"), fg="#9ca3af", bg="white")
    head.pack(padx=24, pady=(14, 0))
    sub = tk.Label(root, text="13:00에 USD/JPY · S&P500 선물 · 닛케이 방향을 자동 확인합니다",
                   font=(F, 11), bg="white", fg="#666", justify="center")
    sub.pack(padx=20)
    tbl = tk.Frame(root, bg="white")
    tbl.pack(padx=20, pady=10)
    ksl = tk.Label(root, text="", font=(F, 11), bg="white")
    ksl.pack()
    notes = tk.Label(root, text="", font=(F, 11, "bold"), bg="white", fg="#b45309", justify="left")
    notes.pack(padx=20, anchor="w")

    box = tk.LabelFrame(root, text=" 체크리스트 ", font=(F, 11, "bold"), bg="white", padx=10, pady=6)
    box.pack(fill="x", padx=20, pady=8)
    checks = []
    for c in CHECKLIST:
        v = tk.IntVar()
        tk.Checkbutton(box, text=c, variable=v, font=(F, 11), bg="white", anchor="w").pack(fill="x")
        checks.append(v)

    statl = tk.Label(root, text="", font=(F, 10), bg="white", fg="#444")
    statl.pack()
    btns = tk.Frame(root, bg="white")
    btns.pack(pady=(6, 14))
    ontop = tk.IntVar(value=0)

    st = {"day": None, "final": False, "busy": False, "first_try": None,
          "next_try": None, "exit_done": False, "result": None}

    def new_day(d):
        st.update(day=d, final=False, busy=False, first_try=None, next_try=None,
                  exit_done=False, result=None)
        for v in checks:
            v.set(0)
        head.config(text="대기", fg="#9ca3af")
        sub.config(text="13:00에 USD/JPY · S&P500 선물 · 닛케이 방향을 자동 확인합니다")
        for w in tbl.winfo_children():
            w.destroy()
        ksl.config(text="")
        notes.config(text="\n".join("⚠ " + n for n in special_day_notes(d)))
        rec, allr = read_log(d)
        statl.config(text=stats(allr))
        if rec and rec.get("ks200_exit"):
            st["exit_done"] = True

    def bring_front():
        root.deiconify()
        root.lift()
        root.attributes("-topmost", True)
        root.bell()
        root.after(8000, lambda: root.attributes("-topmost", bool(ontop.get())))

    def render(res, preview=False):
        sig, rows, ready, ks = res
        head.config(text=sig, fg=SIG_COLOR[sig])
        msg = {"매수": "3개 모두 상승 → 미니선물 매수", "매도": "3개 모두 하락 → 미니선물 매도",
               "관망": "방향이 섞임 → 오늘은 거래하지 않음"}[sig]
        if preview:
            msg = "[미리보기 - 13:00 전 값, 기록 안 함] " + msg
        elif not ready:
            msg += "   ⏳ 일부 데이터 지연 - 30초마다 다시 확인"
        sub.config(text=f"{msg}\n갱신 {datetime.now(KST):%H:%M:%S}")
        for w in tbl.winfo_children():
            w.destroy()
        for j, h in enumerate(["지표", "기준값(12:00·닛케이 11:30)", "13시 값", "변화"]):
            tk.Label(tbl, text=h, font=(F, 11, "bold"), bg="#f1f1f1", padx=8, pady=3).grid(row=0, column=j, sticky="nsew")
        for i, (n, a, b, c, d) in enumerate(fmt_rows(rows), 1):
            col = "#d62828" if d > 0 else "#1d4ed8" if d < 0 else "#555"
            for j, v in enumerate([n, a, b, c]):
                tk.Label(tbl, text=v, font=(F, 12, "bold" if j == 3 else "normal"), bg="white",
                         fg=col if j == 3 else "black", padx=8, pady=3, anchor="w").grid(row=i, column=j, sticky="w")
        if ks.get("now"):
            ksl.config(text=f"KOSPI200 지수 {ks['now']:.2f}  (시가 대비 {(ks['now']/ks['open']-1)*100:+.2f}%)")
        elif not preview:
            ksl.config(text="KOSPI200 오늘 데이터 없음 - 휴장일일 수 있습니다")

    def worker(kind, day, at):
        try:
            if kind == "exit":
                k = intraday(KS200, day)
                ex = float(k.Close.iloc[-1]) if not k.empty else None
                q.put(("exit", day, update_exit(day, ex) if ex else None))
            else:
                q.put((kind, day, compute(day, at)))
        except Exception as e:
            q.put(("error", day, str(e)[:80]))

    def start(kind, at=None):
        st["busy"] = True
        threading.Thread(target=worker, args=(kind, st["day"], at), daemon=True).start()

    def exit_popup(res):
        rec, allr = read_log(st["day"])
        sig = rec["signal"] if rec else (st["result"][0] if st["result"] else "기록 없음")
        w = tk.Toplevel(root)
        w.title("청산 알림")
        w.configure(bg="white")
        w.attributes("-topmost", True)
        w.geometry("+120+120")
        if sig in ("매수", "매도"):
            t, col = f"⏰ 지금 청산하세요 ({sig} 포지션)", "#b91c1c"
        else:
            t, col = f"오늘 신호: {sig} - 포지션 없음", "#555"
        tk.Label(w, text=t, font=(F, 22, "bold"), fg=col, bg="white").pack(padx=24, pady=(18, 6))
        lines = ["종가 동시호가(15:20) 전에 미니선물 포지션을 정리하세요."]
        if res and res[1] is not None:
            lines.append(f"모의 결과(지수 기준): {res[1]:+.2f}pt  ≈ {res[1]*MULTIPLIER:+,.0f}원 / 1계약")
        lines.append(stats(allr))
        tk.Label(w, text="\n".join(lines), font=(F, 12), bg="white", justify="left").pack(padx=24, pady=6)
        tk.Button(w, text="확인", font=(F, 12), width=12, command=w.destroy).pack(pady=(6, 18))
        w.bell()

    def handle_queue():
        while not q.empty():
            kind, day, res = q.get()
            st["busy"] = False
            if day != st["day"]:
                continue
            if kind == "error":
                sub.config(text=f"데이터 오류: {res}  (30초 후 재시도)")
                st["next_try"] = datetime.now(KST) + timedelta(seconds=30)
            elif kind == "preview":
                render(res, preview=True)
            elif kind == "signal":
                st["result"] = res
                render(res)
                waited = (datetime.now(KST) - st["first_try"]).total_seconds() / 60
                if res[2] or waited >= MAX_WAIT_MIN:
                    st["final"] = True
                    if res[3].get("now"):  # KOSPI 개장일일 때만 기록
                        log_signal(day, res[0], res[1], res[3])
                    statl.config(text=stats(read_log(day)[1]))
                    bring_front()
                else:
                    st["next_try"] = datetime.now(KST) + timedelta(seconds=30)
            elif kind == "exit":
                st["exit_done"] = True
                statl.config(text=stats(read_log(day)[1]))
                if datetime.now(KST).time() < EXIT_POPUP_UNTIL:
                    bring_front()
                    exit_popup(res)

    def tick():
        now = datetime.now(KST)
        if st["day"] != now.date():
            new_day(now.date())
        handle_queue()
        t = now.time()
        weekend = now.weekday() >= 5
        clock.config(text=f"{now:%Y-%m-%d (%a) %H:%M:%S} KST")
        if weekend:
            status.config(text="주말 - 월요일 13:00에 다시 확인합니다")
        elif t < SIGNAL_AT:
            left = (datetime.combine(now.date(), SIGNAL_AT, KST) - now).total_seconds()
            status.config(text=f"13시 신호까지 {fmt_left(left)}")
        elif not st["final"]:
            status.config(text="13시 신호 확인 중…")
            if not st["busy"] and (st["next_try"] is None or now >= st["next_try"]):
                if st["first_try"] is None:
                    st["first_try"] = now
                start("signal", dtime(13, 0))
        elif t < EXIT_AT:
            left = (datetime.combine(now.date(), EXIT_AT, KST) - now).total_seconds()
            pos = st["result"][0] if st["result"] else "-"
            status.config(text=f"오늘 신호 {pos} · 청산 알림까지 {fmt_left(left)}")
        elif t < dtime(15, 20):
            status.config(text="⏰ 청산 시간 - 15:20 동시호가 전에 정리")
        else:
            status.config(text="오늘 일정 종료 - 다음 영업일 13:00 대기")
        if (not weekend and st["final"] and not st["exit_done"] and not st["busy"]
                and t >= EXIT_AT):
            rec, _ = read_log(now.date())
            if rec and rec.get("ks200_1300"):
                start("exit")
            else:
                st["exit_done"] = True
        root.after(1000, tick)

    def preview():
        now = datetime.now(KST)
        if now.time() >= SIGNAL_AT or now.weekday() >= 5:
            return
        if now.time() < dtime(12, 1):
            sub.config(text="미리보기는 12:00 이후에 가능합니다")
            return
        start("preview", now.time().replace(second=0, microsecond=0))

    def on_close():
        root.iconify()  # X 버튼은 최소화 (계속 실행)

    def quit_all():
        if messagebox.askyesno("종료", "종료하면 오늘 13시 신호/청산 알림이 뜨지 않습니다.\n종료할까요?"):
            lock.close()
            root.destroy()

    tk.Button(btns, text="미리보기", font=(F, 10), width=9, command=preview).pack(side="left", padx=4)
    tk.Button(btns, text="기록 열기", font=(F, 10), width=9, command=open_log_file).pack(side="left", padx=4)
    tk.Checkbutton(btns, text="항상 위", variable=ontop, font=(F, 10), bg="white",
                   command=lambda: root.attributes("-topmost", bool(ontop.get()))).pack(side="left", padx=4)
    tk.Button(btns, text="최소화", font=(F, 10), width=9, command=root.iconify).pack(side="left", padx=4)
    tk.Button(btns, text="종료", font=(F, 10), width=9, command=quit_all).pack(side="left", padx=4)
    root.protocol("WM_DELETE_WINDOW", on_close)

    tick()
    root.mainloop()


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="13시 신호 창 한 번만")
    ap.add_argument("--exit", action="store_true", help="15:15 청산 알림")
    ap.add_argument("--now", action="store_true", help="지금 시각 기준으로 바로 계산(테스트)")
    ap.add_argument("--console", action="store_true", help="창 없이 콘솔 출력")
    a = ap.parse_args()

    if not (a.once or a.exit or a.now or a.console):
        run_resident()
        return

    now = datetime.now(KST)
    day = now.date()
    if now.weekday() >= 5 and not a.now:
        print("주말입니다.")
        return

    if a.exit:
        if a.console:
            k = intraday(KS200, day)
            print(update_exit(day, float(k.Close.iloc[-1])) if not k.empty else "데이터 없음")
        else:
            show_exit_window(day)
        return

    if a.now:
        at = min(dtime(13, 0), now.time()) if now.time() > dtime(12, 1) else dtime(13, 0)
        if now.time() < dtime(12, 1):  # 오전에 테스트하면 전 영업일 13시로 계산
            day = day - timedelta(days=1)
            while day.weekday() >= 5:
                day -= timedelta(days=1)
    else:
        at = dtime(13, 0)
        target = datetime.combine(day, dtime(13, 0, 30), KST)
        if now < target:
            wait = (target - now).total_seconds()
            print(f"13:00까지 {wait/60:.1f}분 대기…")
            time.sleep(wait)

    if a.console:
        sig, rows, ready, ks = compute(day, at)
        console(day, sig, rows, ready, ks)
        if ready and not a.now:
            log_signal(day, sig, rows, ks)
        return
    try:
        show_signal_window(day, at, do_log=not a.now)
    except Exception as e:  # tkinter 없음 등
        print("창을 띄울 수 없어 콘솔로 표시합니다:", e)
        sig, rows, ready, ks = compute(day, at)
        console(day, sig, rows, ready, ks)


if __name__ == "__main__":
    main()
