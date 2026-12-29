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
import traceback
from datetime import datetime, timedelta, time as dtime

ERROR_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "error_log.txt")


def report_error(exc_text):
    """pythonw로 실행하면 오류가 화면에 안 보이므로 파일과 팝업으로 알림."""
    try:
        with open(ERROR_LOG, "a", encoding="utf-8") as f:
            f.write(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} =====\n{exc_text}")
    except Exception:
        pass
    print(exc_text, file=sys.stderr)
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror("KOSPI 신호 프로그램 오류",
                             exc_text[-1500:] + f"\n\n오류 기록: {ERROR_LOG}\n"
                             "install_windows.bat 을 다시 실행해 보세요.")
        r.destroy()
    except Exception:
        pass


try:
    from zoneinfo import ZoneInfo
    KST = ZoneInfo("Asia/Seoul")
    import yfinance as yf
except Exception:
    report_error("필요한 패키지가 없습니다 (yfinance / tzdata).\n"
                 "install_windows.bat 을 다시 실행하세요.\n\n" + traceback.format_exc())
    sys.exit(1)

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


def daily_filled(ticker):
    """최근 1년 일봉(index = 날짜). Yahoo 일봉에서 빠진 최근 거래일은 시간봉으로 채운다.
    KRX 시간봉은 종가 동시호가 전에 끝나므로, 최근 두 거래일이면 Yahoo가 따로 주는 현재가·전일 종가를 쓴다."""
    t = yf.Ticker(ticker)
    d = t.history(period="1y", interval="1d", auto_adjust=False).dropna(subset=["Open", "Close"])
    if d.empty:
        return None
    d.index = d.index.tz_localize(None).date
    h = t.history(period="1mo", interval="60m", auto_adjust=False).dropna(subset=["Open", "Close"])
    if h.empty:
        raise RuntimeError(f"{ticker} 시간봉 없음 - 일봉에 빠진 날이 있는지 확인 불가")
    days = h.groupby(h.index.date).agg({"Open": "first", "Close": "last"})
    missing = [x for x in days.index if x > d.index[0] and x not in set(d.index)]
    if not missing:
        return d
    t.history(period="1d", interval="1m", auto_adjust=False)   # 현재가·전일 종가(메타데이터) 갱신
    meta = t.history_metadata or {}
    mt = meta.get("regularMarketTime")
    if hasattr(mt, "date"):
        before = [x for x in set(days.index) | set(d.index) if x < mt.date()]
        for x, px in ((mt.date(), meta.get("regularMarketPrice")),
                      (max(before, default=None), meta.get("chartPreviousClose"))):
            if x in missing and px and abs(px / days.loc[x, "Close"] - 1) < 0.01:   # 엉뚱한 날의 값이면 쓰지 않음
                days.loc[x, "Close"] = px
    for x in missing:
        d.loc[x, ["Open", "Close"]] = days.loc[x, ["Open", "Close"]].values
    return d.sort_index()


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


def candidate_signal(rows):
    """검증 중인 후보: 엔/달러와 S&P500 선물만 같은 방향이면 신호(닛케이 제외). 매매 규칙이 아니라 참고 기록용.
    백테스트(2024-08~2026-12, 13:00→15:00, 비용 0.03% 차감): 278회 60.4%, 평균 +0.18% (3개 일치 215회 59.5%, +0.13%)."""
    dirs = [r.get("dir") for r in rows[:2]]   # ASSETS 순서: 엔/달러, S&P500 선물, 닛케이
    if None in dirs:
        return None
    return "매수" if dirs == [1, 1] else "매도" if dirs == [-1, -1] else "관망"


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
    return f"13시 모의 {len(pts)}회 · 승률 {win:.0f}% · 합계 {sum(pts):+.2f}pt ({sum(pts)*MULTIPLIER:+,.0f}원)"


# ------------------------------------------------------------------ 체크리스트
# ------------------------------------------------------------------ FOMC
# 연준 공식 일정(federalreserve.gov), 정례회의 발표일(미국 날짜). 발표는 한국 시간 새벽 3~4시.
FOMC_DATES = ["2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17", "2026-07-29", "2026-09-16",
              "2026-10-28", "2026-12-09",
              "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09", "2027-07-28", "2027-09-15",
              "2027-10-27", "2027-11-17"]
# 2013-06~2026-11 KOSPI 일봉: FOMC 반영일 108일 중 68.5% 장중(시가→종가) 하락, 갭상승 시작일 64일 중 79.7%
FOMC_STATS = "과거 108일 중 68.5% 장중 하락 · 갭상승 출발이면 79.7%"


def next_weekday(d):
    d = d + timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def fomc_reaction_day(day):
    """FOMC 발표(미국 날짜) 다음 한국 평일 = 반영일. 한국 휴장일은 고려하지 않음."""
    from datetime import date as _date
    return any(next_weekday(_date.fromisoformat(f)) == day for f in FOMC_DATES)


def fomc_notes(day):
    from datetime import date as _date
    out = []
    if fomc_reaction_day(day):
        out.append(f"오늘은 FOMC 반영일 (새벽 FOMC 발표) - {FOMC_STATS}")
    elif fomc_reaction_day(next_weekday(day)):
        out.append("다음 거래일은 FOMC 반영일 - 오늘 밤 미국 FOMC 발표, 포지션 넘기지 않기")
    if day > _date.fromisoformat(FOMC_DATES[-1]):
        out.append("FOMC 일정 목록이 끝났습니다 - 프로그램 업데이트 필요")
    return out


def special_day_notes(day):
    notes = fomc_notes(day)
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
        notes.config(text="\n".join("⚠ " + n for n in special_day_notes(day) if "FOMC" not in n))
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


# ------------------------------------------------------------------ 오전 신호
# 2013-2025 KOSPI 일봉 백테스트: 시가 매수/매도 → 종가 청산, 866회 승률 58.4%, 14개 연도 중 13개 연도 50% 이상
MORNING_BP = 3.0             # 미국 10년물 금리 하루 변화 기준(bp)
MORNING_AT = dtime(8, 30)
M_LOG_FILE = os.path.join(HERE, "morning_log.csv")
M_FIELDS = ["date", "signal", "us_date", "ndx_pct", "tnx_bp", "ks200_open", "ks200_exit", "paper_pt", "paper_krw", "note"]
MORNING_CUT = 0.005          # 10:00에 시가 대비 신호 반대로 0.5% 넘게 가 있으면 10시 청산(손절)
M_CUT_AT = dtime(10, 0, 30)
# 보조 신호(정식 신호가 '없음'일 때만, 절반 수량 권장). KOSPI 일봉 2010~2026 점검, 비용 0.02% 차감:
#  ① 나스닥·금리 같은 방향인데 금리 2~3bp: 336회 52.7%, 평균 +0.05% (2023~ 70회 61%)
#  ② 금리만 ±8bp 이상 크게 움직임(나스닥은 반대 방향): 215회 58.1%, 평균 +0.24% (2020 이전 64회 59%, 이후 151회 58%)
#  ①+② 합계 연 32회 54.8%, 평균 +0.12%. 정식+보조 합계 연 107회 55.2% (정식만 연 75회 55.3%)
#  KOSPI200 시간봉 최근 3년: ① 60회 58%, ② 42회 55% 평균 +0.29%
WEAK_BP = 2.0
BIG_BP = 8.0


def us_last_two(ticker, day):
    df = daily_filled(ticker)
    if df is None:
        raise RuntimeError(f"{ticker} 일봉 없음")
    return df.Close[[d < day for d in df.index]]


def compute_morning(day):
    """전날 밤 미국: 나스닥100 방향 + 10년물 금리 변화(bp). 둘 다 같은 쪽으로 크면 장중 '역방향'."""
    ndx = us_last_two("^NDX", day)
    tnx = us_last_two("^TNX", day)
    common = [d for d in ndx.index if d in set(tnx.index)]
    if len(common) < 2:
        raise RuntimeError("미국 데이터 없음")
    d1, d0 = common[-1], common[-2]
    n_ret = ndx[d1] / ndx[d0] - 1
    bp = (tnx[d1] - tnx[d0]) * 100
    if n_ret > 0 and bp >= MORNING_BP:
        sig = "매도"
    elif n_ret < 0 and bp <= -MORNING_BP:
        sig = "매수"
    else:
        sig = "없음"
    weak, weak_why = None, None
    if sig == "없음":
        if n_ret > 0 and bp >= WEAK_BP:
            weak, weak_why = "매도", f"나스닥 상승·금리 {bp:+.1f}bp (정식 기준 3bp 미달)"
        elif n_ret < 0 and bp <= -WEAK_BP:
            weak, weak_why = "매수", f"나스닥 하락·금리 {bp:+.1f}bp (정식 기준 3bp 미달)"
        elif bp >= BIG_BP:
            weak, weak_why = "매도", f"금리 급등 {bp:+.1f}bp (±{BIG_BP:g}bp 이상)"
        elif bp <= -BIG_BP:
            weak, weak_why = "매수", f"금리 급락 {bp:+.1f}bp (±{BIG_BP:g}bp 이상)"
    # 보류 경고: 전날 한국(KOSPI)이 나스닥100보다 더 많이 빠졌으면 매수 신호 적중률이 크게 낮았음
    # (KOSPI 일봉 2013~2026: 이런 매수 신호일 96일 적중 49.0%, 그 외 330일 60.6%)
    kr_ret, warn = None, None
    try:
        ks = us_last_two("^KS11", day)          # 오늘 이전 한국 거래일 종가들
        if len(ks) >= 2:
            kr_ret = float(ks.iloc[-1] / ks.iloc[-2] - 1)
            if sig == "매수" and kr_ret < n_ret:
                warn = (f"전날 한국(KOSPI {kr_ret*100:+.2f}%)이 나스닥100({n_ret*100:+.2f}%)보다 더 빠짐 - "
                        f"이런 날 매수 신호 과거 적중 49% (평소 61%). 관망 또는 수량 축소 검토 [보류 규칙]")
    except Exception:
        pass
    return dict(signal=sig, us_date=d1, ndx=n_ret, bp=bp, kr_ret=kr_ret, warn=warn, weak=weak, weak_why=weak_why)


def m_read():
    if not os.path.exists(M_LOG_FILE):
        return []
    with open(M_LOG_FILE, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def m_write(rows):
    with open(M_LOG_FILE, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=M_FIELDS)
        w.writeheader()
        w.writerows(rows)


def m_log(day, m):
    rows = m_read()
    prev = next((r for r in rows if r["date"] == str(day)), {})
    rows = [r for r in rows if r["date"] != str(day)]
    rows.append(dict(date=str(day), signal=m["signal"], us_date=str(m["us_date"]),
                     ndx_pct=f"{m['ndx']*100:.2f}", tnx_bp=f"{m['bp']:.1f}",
                     ks200_open=prev.get("ks200_open", ""), ks200_exit=prev.get("ks200_exit", ""),
                     paper_pt=prev.get("paper_pt", ""), paper_krw=prev.get("paper_krw", ""),
                     note=prev.get("note", "")))
    m_write(rows)


def m_update_exit(day, k):
    """k: 오늘 KOSPI200 1분봉. 시가 진입 → 현재가 청산 모의 손익."""
    rows = m_read()
    rec = next((r for r in rows if r["date"] == str(day)), None)
    if not rec or rec["signal"] not in ("매수", "매도") or k is None or k.empty:
        return None
    if rec.get("note") == "10시 손절" and rec.get("paper_pt"):
        return rec["signal"] + "(10시 손절)", float(rec["paper_pt"])
    side = 1 if rec["signal"] == "매수" else -1
    op, ex = float(k.Open.iloc[0]), float(k.Close.iloc[-1])
    pt = side * (ex - op)
    rec.update(ks200_open=f"{op:.2f}", ks200_exit=f"{ex:.2f}", paper_pt=f"{pt:.2f}", paper_krw=f"{pt*MULTIPLIER:.0f}")
    m_write(rows)
    return rec["signal"], pt


def m_check_cut(day):
    """오늘 KOSPI200 시가와 10:00 가격."""
    k = intraday(KS200, day)
    if k.empty:
        return None
    p10, _ = price_at(k, dtime(10, 0))
    return float(k.Open.iloc[0]), p10


def m_cut(day, op, p10):
    rows = m_read()
    rec = next((r for r in rows if r["date"] == str(day)), None)
    if not rec:
        return None
    side = 1 if rec["signal"] == "매수" else -1
    pt = side * (p10 - op)
    rec.update(ks200_open=f"{op:.2f}", ks200_exit=f"{p10:.2f}", paper_pt=f"{pt:.2f}",
               paper_krw=f"{pt*MULTIPLIER:.0f}", note="10시 손절")
    m_write(rows)
    return pt


# ------------------------------------------------------------------ 코스닥150 선물 15:16 신호
# 규칙(사용자 제시): 15:16에 코스닥150 선물이 전날 종가보다 높으면 매수, 낮으면 매도 → 15:44 청산.
# 무료 데이터에 코스닥150 지수·선물이 없어 KODEX 코스닥150 ETF(229200)로 방향을 대신 본다.
# 간이 점검(최근 약 57거래일, ETF 15:00 가격 → 15:30 종가): 적중 약 58%, 평균 +0.14% (15:44 청산은 검증 못 함)
KQ_PROXY = "229200.KS"
KQ_AT = dtime(15, 16)
KQ_EXIT = dtime(15, 44)


def kq_signal(day, at=KQ_AT):
    """코스닥150(ETF 대리) at 시각 가격과 전 거래일 종가 비교."""
    k = intraday(KQ_PROXY, day)
    if k.empty:
        return None
    now, t = price_at(k, at)
    d = daily_filled(KQ_PROXY)
    if d is None:
        return None
    prev = d[d.index < day]
    if now is None or prev.empty:
        return None
    pc = float(prev.Close.iloc[-1])
    sig = "매수" if now > pc else "매도" if now < pc else "관망"
    return dict(signal=sig, now=now, prev=pc, t=t, chg=now / pc - 1)


# ------------------------------------------------------------------ 미니코스피 마감 규칙 (15:30 → 15:45 단일가)
# 15:30에 미니선물이 기준가(전일 정산가)보다 1% 이상 위면 매수, 아래면 매도 → 15:45 마감 단일가 청산. 만기일 제외.
# 미니선물 1분봉(비용 1틱+0.006% 차감): 2016-08~2021 339회 63.1% +0.041% / 2022~2026-10 486회 57.2% +0.023%
# 무료 데이터에는 선물 기준가가 없고 15~20분 늦어 KODEX200 ETF 등락률로 미리 거른다. 최종 판단은 HTS의 기준가 대비 등락률.
#  ETF 15:00 등락률과 실제 15:30 조건 비교(2023-12~2026-10, 644일): 1.5% 이상 221일 중 219일 충족,
#  0.6~1.5%는 216일 중 96일, 0.6% 미만은 207일 중 17일(반대 방향 6일 포함)
MC_PROXY = "069500.KS"
MC_TH = 0.01
MC_SURE = 0.015
MC_NEAR = 0.006
MC_AT = dtime(15, 26)
MC_LAST_ENTRY = dtime(15, 34)


def is_expiry_day(day):
    """옵션·미니선물 만기일: 둘째 목요일(휴장이면 직전 거래일)."""
    first = day.replace(day=1)
    e = first + timedelta(days=(3 - first.weekday()) % 7 + 7)
    while not _is_tday(e):
        e -= timedelta(days=1)
    return day == e


def mini_close_signal(day, at=MC_LAST_ENTRY):
    """KODEX200의 전 거래일 종가 대비 등락률로 본 마감 규칙 후보. 데이터가 없으면 None."""
    if is_expiry_day(day):
        return dict(state="만기일", side=None)
    k = intraday(MC_PROXY, day)
    if k.empty:
        return None
    now, t = price_at(k, at)
    d = daily_filled(MC_PROXY)
    if now is None or d is None:
        return None
    prev = d[d.index < day]
    if prev.empty:
        return None
    chg = now / float(prev.Close.iloc[-1]) - 1
    state = "유력" if abs(chg) >= MC_SURE else "경계" if abs(chg) >= MC_NEAR else "없음"
    return dict(state=state, side=None if state == "없음" else "매수" if chg > 0 else "매도", chg=chg, t=t)


def mini_close_lines(r):
    """진입 전 안내 문장."""
    if r is None:
        return ["[미니코스피 마감 규칙] 데이터 없음 - 15:30에 HTS에서 기준가 대비 ±1%를 직접 확인"]
    if r["state"] == "만기일":
        return ["[미니코스피 마감 규칙] 오늘은 만기일 - 거래 없음"]
    seen = f"KODEX200 {r['chg']*100:+.2f}%, {r['t']:%H:%M} 시세"
    if r["state"] == "없음":
        return [f"[미니코스피 마감 규칙] 거래 없음 예상 ({seen}). 15:30에 HTS 기준가 대비 ±1% 이상이면 그 방향"]
    sign = "+1% 이상" if r["side"] == "매수" else "-1% 이하"
    return [f"[미니코스피 마감 규칙] {r['side']} {'유력' if r['state'] == '유력' else '가능성, 1% 경계'} ({seen})",
            f"→ 15:30에 HTS에서 미니선물이 기준가 대비 {sign}일 때만 {r['side']}, 늦어도 15:34까지. 15:35~15:45에 시장가로 청산 주문"]


# ------------------------------------------------------------------ 큰 기회 규칙 A·B·D (미니코스피)
# 2001~2026 코스피 일봉 백테스트(겹치지 않는 매매, 비용 0.05% 차감)로 고른 1회 평균 1% 이상 규칙.
#  A 월말 급락: 월말 마지막 4~2번째 거래일 종가가 20일선보다 3.5%↑ 낮음 → 종가 매수, 5거래일 뒤 종가 청산 (평균 +1.87%, 67%)
#  B 역행 갭상승: 전날 밤 S&P500 -0.6% 이하인데 코스피 +0.6%↑ 갭상승 → 시가 매수, 다음 날 종가 청산 (평균 +1.67%, 78%)
#  D 동반 급락: 전날 밤 S&P500 -1.2% 이하 & 코스피 최근 5일 -3.4% 이하 → 시가 매수, 10거래일째 종가 청산 (평균 +1.92%, 62%, 최악 -15%)
BIG_KR = "^KS11"
BIG_HOLD = {"A": 5, "B": 2, "D": 10}   # A: 진입일 다음날부터 5거래일, B/D: 진입일 포함 거래일 수
BIG_NAME = {"A": "A 월말 급락", "B": "B 역행 갭상승", "D": "D 동반 급락"}
BIG_OPEN_AT = dtime(9, 25)
BIG_CLOSE_AT = dtime(15, 5)
# KRX 휴장일(평일). 앞으로의 월말·청산일 계산에만 쓰임 - 매년 확인해서 추가
KRX_HOLIDAYS = {"2026-12-25", "2026-12-31", "2027-01-01", "2027-02-08", "2027-02-09", "2027-03-01",
                "2027-05-05", "2027-05-13", "2027-08-16", "2027-09-14", "2027-09-15", "2027-09-16",
                "2027-10-04", "2027-10-11", "2027-12-31"}


def _is_tday(d):
    return d.weekday() < 5 and d.isoformat() not in KRX_HOLIDAYS


def _next_tdays(d, n):
    out = []
    while len(out) < n:
        d = d + timedelta(days=1)
        if _is_tday(d):
            out.append(d)
    return out


def big_status(day):
    """day 기준 A·B·D 상태. 저장 없이 최근 일봉으로 매번 다시 계산.
    반환: dict(today=날짜 데이터 있음 여부, entries=[(규칙, 진입시점, 청산일)], holds=[(규칙, 진입일, 청산일, 손익%)],
               exits=[(규칙, 진입일, 손익%)], vals=판단 숫자, ...)"""
    k = daily_filled(BIG_KR)
    sp = daily_filled("^GSPC")
    if k is None or sp is None:
        return None
    k = k[[d <= day for d in k.index]]
    k = k[~k.index.duplicated(keep="last")]
    spr = sp.Close.pct_change()
    D = list(k.index)
    C, O = k.Close.values, k.Open.values
    has_today = bool(D) and D[-1] == day
    def spx_before(d):
        x = spr[[i < d for i in spr.index]].dropna()
        return (float(x.iloc[-1]), x.index[-1]) if len(x) else (None, None)
    def remaining_in_month(i):
        d = D[i]
        n = sum(1 for j in range(i + 1, len(D)) if D[j].month == d.month)
        if i == len(D) - 1 or D[-1].month == d.month:   # 앞으로 남은 날은 달력으로
            x = D[-1]
            while True:
                x = x + timedelta(days=1)
                if x.month != d.month:
                    break
                if _is_tday(x):
                    n += 1
        return n
    sig = {}   # 규칙 -> [(진입 인덱스, 진입가격 종류)]
    for i in range(20, len(D)):
        s1, _ = spx_before(D[i])
        gap = O[i] / C[i - 1] - 1
        r5 = C[i - 1] / C[i - 6] - 1
        ma20 = C[i] / C[i - 19:i + 1].mean() - 1
        if s1 is not None and s1 <= -0.0064 and gap >= 0.006:
            sig.setdefault("B", []).append(i)
        if s1 is not None and s1 <= -0.012 and r5 <= -0.034:
            sig.setdefault("D", []).append(i)
        if 1 <= remaining_in_month(i) <= 3 and ma20 <= -0.035:
            sig.setdefault("A", []).append(i)
    out = dict(today=has_today, day=day, entries=[], holds=[], exits=[], last=D[-1] if D else None)
    last = len(D) - 1
    for r, idxs in sig.items():
        busy_until = -1
        for i in idxs:
            if i <= busy_until:
                continue
            # 청산 인덱스: A는 종가 진입 후 5거래일, B/D는 진입일 포함 N거래일
            ex = i + BIG_HOLD[r] if r == "A" else i + BIG_HOLD[r] - 1
            busy_until = ex
            ent = C[i] if r == "A" else O[i]
            if ex <= last:
                if ex == last and has_today:
                    out["exits"].append((r, D[i], (C[ex] / ent - 1) * 100))
                continue
            exd = _next_tdays(D[last], ex - last)[-1]
            pl = (C[last] / ent - 1) * 100
            if i == last and has_today:
                out["entries"].append((r, D[i], exd, ent))
            else:
                out["holds"].append((r, D[i], exd, pl))
    if len(D) > 20:
        s1, sd = spx_before(day if has_today else day + timedelta(days=1))
        i = last
        out["vals"] = dict(spx=s1, spx_date=sd,
                           gap=(O[i] / C[i - 1] - 1) if has_today else None,
                           r5=(C[i - 1] / C[i - 6] - 1) if has_today else (C[i] / C[i - 5] - 1),
                           ma20=C[i] / C[i - 19:i + 1].mean() - 1,
                           rem=remaining_in_month(i) if has_today else None, price=float(C[i]))
    return out


def big_text(day, phase):
    """phase: open(09:25 B·D 진입 판단) | close(15:05 A 진입 판단 + 오늘 청산)"""
    b = big_status(day)
    hh = "09:25" if phase == "open" else "15:05"
    if b is None or not b["today"]:
        return f"[{day} {hh}] 큰 기회 규칙: 코스피 오늘 데이터 없음 - 휴장일이거나 데이터 지연"
    v = b.get("vals", {})
    L = []
    ent = [e for e in b["entries"] if (e[0] in ("B", "D")) == (phase == "open")]
    if ent:
        for r, d0, exd, px in ent:
            how = "시가 매수" if r in ("B", "D") else "종가 매수"
            L.append(f"🔔 {BIG_NAME[r]} 신호 → 미니코스피 {how}, {exd:%m/%d} 종가 청산")
        if any(e[0] == "D" for e in ent):
            L.append("  D는 10일 보유 - 진입가 대비 -5%에서 손절 권장 (과거 최악 -15%)")
    else:
        L.append("새 신호 없음")
    if phase == "open":
        L.insert(0, f"[{day} 09:25] 큰 기회 규칙 B·D (미니코스피)")
        sp = f"S&P500 {v['spx']*100:+.2f}%" if v.get("spx") is not None else "S&P500 -"
        L.append(f"{sp} ({v.get('spx_date')}) · 코스피 갭 {v['gap']*100:+.2f}% · 최근 5일 {v['r5']*100:+.2f}%")
        L.append("B: S&P -0.6%↓ & 갭 +0.6%↑ / D: S&P -1.2%↓ & 5일 -3.4%↓")
    else:
        L.insert(0, f"[{day} 15:05] 큰 기회 규칙 A + 청산 (미니코스피)")
        rem = v.get("rem")
        win = "월말 진입 구간" if rem is not None and 1 <= rem <= 3 else "월말 구간 아님"
        L.append(f"{win} · 코스피 20일선 대비 {v['ma20']*100:+.2f}% (기준 -3.5%, 무료 데이터 15~20분 지연)")
        if ent:
            L.append("  A는 15:15쯤 HTS에서 20일선 대비 -3.5% 이하인지 다시 보고 마감 전 매수")
        for r, d0, pl in b["exits"]:
            L.append(f"⏰ {BIG_NAME[r]} ({d0:%m/%d} 진입) 오늘 종가 청산 · 지수 기준 {pl:+.2f}%")
    for r, d0, exd, pl in b["holds"]:
        L.append(f"보유 중: {BIG_NAME[r]} {d0:%m/%d} 진입 → {exd:%m/%d} 청산 예정 · 지금 {pl:+.2f}%")
    return "\n".join(L)


def ema_status(day):
    """KOSPI200 5분봉 EMA 5·20 상태 (참고·보류 규칙). Yahoo 무료 데이터는 장중 약 15~20분 지연."""
    d = yf.Ticker(KS200).history(period="5d", interval="5m", auto_adjust=False)
    if d.empty:
        return None
    d.index = d.index.tz_convert(KST)
    d = d[d.index <= datetime.now(KST) - timedelta(minutes=5)]   # 아직 끝나지 않은 봉 제외
    c = d.Close
    sign = (c.ewm(span=5, adjust=False).mean() - c.ewm(span=20, adjust=False).mean()).apply(lambda x: 1 if x > 0 else -1)
    today = sign[sign.index.date == day]
    if today.empty:
        return None
    prev = sign[sign.index < today.index[0]]
    seq = ([prev.iloc[-1]] if len(prev) else []) + list(today)
    times = ([None] if len(prev) else []) + list(today.index)
    crosses = [(times[i], seq[i]) for i in range(1, len(seq)) if seq[i] != seq[i-1]]
    return dict(state=int(today.iloc[-1]), crosses=crosses,
                last=(crosses[-1][0] + timedelta(minutes=5), crosses[-1][1]) if crosses else None,
                data_time=today.index[-1] + timedelta(minutes=5))


def m_stats():
    pts = [float(r["paper_pt"]) for r in m_read() if r.get("paper_pt")]
    if not pts:
        return "오전 모의 기록 없음"
    win = sum(p > 0 for p in pts) / len(pts) * 100
    return f"오전 모의 {len(pts)}회 · 승률 {win:.0f}% · 합계 {sum(pts):+.2f}pt"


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


SETTINGS_FILE = os.path.join(HERE, "settings.json")


def load_settings():
    import json
    d = {"ontop": 1, "compact": 0}
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            d.update(json.load(f))
    except Exception:
        pass
    return d


def save_settings(d):
    import json
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(d, f)
    except Exception:
        pass


def fmt_left(sec):
    sec = int(max(sec, 0))
    h, m = divmod(sec // 60, 60)
    return f"{h}시간 {m}분" if h else f"{m}분 {sec % 60}초"


def run_resident(quiet_if_running=False):
    import queue
    import threading
    import tkinter as tk
    from tkinter import messagebox

    lock = single_instance()
    if lock is None and quiet_if_running:  # 자동 재시작 점검: 이미 떠 있으면 조용히 끝
        return
    if lock is None:
        import socket
        try:  # 이미 떠 있는 창에게 '앞으로 나와' 신호
            c = socket.create_connection(("127.0.0.1", LOCK_PORT), timeout=2)
            c.close()
        except OSError:
            pass
        try:
            r = tk.Tk()
            r.withdraw()
            messagebox.showinfo("KOSPI 신호", "이미 실행 중입니다. 기존 창을 앞으로 가져왔습니다.\n"
                                "(작업표시줄도 확인해 보세요)\n\n프로그램을 업데이트했다면 기존 창의 [종료]를 누른 뒤 "
                                "다시 실행하세요.")
            r.destroy()
        except Exception:
            print("이미 실행 중입니다.")
        return
    lock.setblocking(False)

    F = font_family()
    root = tk.Tk()
    root.title("KOSPI 미니선물 오전·13시 신호")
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

    fban = tk.Label(root, text="", font=(F, 13, "bold"), bg="#fff4e5", fg="#b45309", anchor="w",
                    justify="left", padx=14, pady=8)
    mbox = tk.LabelFrame(root, text=" 오전 신호 · 09:00 시가 진입 → 15:15 청산 ", font=(F, 11, "bold"),
                         bg="white", padx=10, pady=4)
    mbox.pack(fill="x", padx=20, pady=(10, 0))
    mhead = tk.Label(mbox, text="08:30에 확인", font=(F, 22, "bold"), fg="#9ca3af", bg="white")
    mhead.pack(side="left", padx=(4, 14))
    mdet = tk.Label(mbox, text="전날 밤 나스닥100 방향 + 미국 10년물 금리 변화", font=(F, 11),
                    bg="white", fg="#444", justify="left")
    mdet.pack(side="left")

    emal = tk.Label(root, text="EMA 5·20 (5분봉 · 참고/보류): 09:10 이후 5분마다 표시", font=(F, 11),
                    bg="white", fg="#555", anchor="w", justify="left", wraplength=760)
    emal.pack(fill="x", padx=24, pady=(4, 0))
    tk.Label(root, text="13시 신호 · 13:00 진입 → 15:15 청산", font=(F, 11, "bold"), bg="white",
             fg="#111").pack(pady=(10, 0))
    head = tk.Label(root, text="대기", font=(F, 40, "bold"), fg="#9ca3af", bg="white")
    head.pack(padx=24, pady=(0, 0))
    sub = tk.Label(root, text="13:00에 USD/JPY · S&P500 선물 · 닛케이 방향을 자동 확인합니다",
                   font=(F, 11), bg="white", fg="#666", justify="center")
    sub.pack(padx=20)
    tbl = tk.Frame(root, bg="white")
    tbl.pack(padx=20, pady=10)
    ksl = tk.Label(root, text="", font=(F, 11), bg="white")
    ksl.pack()
    kql = tk.Label(root, text="코스닥150 선물 · 15:16 전날 종가 대비 방향 → 15:44 청산", font=(F, 12, "bold"),
                   bg="#f5f3ff", fg="#555", anchor="w", justify="left", padx=12, pady=6)
    kql.pack(fill="x", padx=20, pady=(6, 0))
    MC_IDLE = "미니코스피 마감 규칙 · 15:30 기준가 대비 ±1% 이상이면 그 방향 → 15:45 단일가 청산"
    mcl = tk.Label(root, text=MC_IDLE, font=(F, 11), bg="#ecfdf5", fg="#555", anchor="w", justify="left",
                   padx=12, pady=6, wraplength=620)
    mcl.pack(fill="x", padx=20, pady=(6, 0))
    BIG_IDLE = "큰 기회 규칙 A·B·D (미니코스피) · 09:25 B·D 판단 · 15:05 A 판단·청산"
    bigl = tk.Label(root, text=BIG_IDLE, font=(F, 11), bg="#fff7ed", fg="#555", anchor="w", justify="left",
                    padx=12, pady=6)
    bigl.pack(fill="x", padx=20, pady=(6, 0))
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
    cfg = load_settings()
    ontop = tk.IntVar(value=int(cfg.get("ontop", 1)))
    compact = tk.IntVar(value=int(cfg.get("compact", 0)))
    root.attributes("-topmost", bool(ontop.get()))

    st = {"day": None, "final": False, "busy": False, "first_try": None,
          "next_try": None, "exit_done": False, "result": None,
          "m_done": False, "m_busy": False, "m_next": None, "m_sig": None, "m_cut_done": False,
          "e_busy": False, "e_next": None, "e_last": None, "p_next": None,
          "kq_done": False, "kq_busy": False, "kq_sig": None, "kq_exit_done": False, "kq_next": None,
          "mc_done": False, "mc_busy": False, "mc_next": None, "mc_side": None, "mc_exit_done": False,
          "big_open_done": False, "big_close_done": False, "big_busy": False, "big_next": None}

    def new_day(d):
        st.update(day=d, final=False, busy=False, first_try=None, next_try=None,
                  exit_done=False, result=None, m_done=False, m_busy=False, m_next=None, m_sig=None,
                  m_cut_done=False, e_busy=False, e_next=None, e_last=None, p_next=None,
                  kq_done=False, kq_busy=False, kq_sig=None, kq_exit_done=False, kq_next=None,
                  mc_done=False, mc_busy=False, mc_next=None, mc_side=None, mc_exit_done=False,
                  big_open_done=False, big_close_done=False, big_busy=False, big_next=None)
        bigl.config(text=BIG_IDLE, fg="#555")
        mcl.config(text=MC_IDLE, fg="#555")
        kql.config(text="코스닥150 선물 · 15:16 전날 종가 대비 방향 → 15:44 청산", fg="#555")
        emal.config(text="EMA 5·20 (5분봉 · 참고/보류): 09:10 이후 5분마다 표시", fg="#555")
        mhead.config(text="08:30에 확인", fg="#9ca3af")
        mdet.config(text="전날 밤 나스닥100 방향 + 미국 10년물 금리 변화")
        fn = fomc_notes(d)
        if fn:
            fban.config(text="\n".join("⚠ " + x for x in fn))
            fban.pack(fill="x", padx=20, pady=(10, 0), before=mbox)
        else:
            fban.pack_forget()
        for v in checks:
            v.set(0)
        head.config(text="대기", fg="#9ca3af")
        sub.config(text="13:00에 USD/JPY · S&P500 선물 · 닛케이 방향을 자동 확인합니다")
        for w in tbl.winfo_children():
            w.destroy()
        ksl.config(text="")
        notes.config(text="\n".join("⚠ " + n for n in special_day_notes(d) if "FOMC" not in n))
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
                r1 = update_exit(day, ex) if ex else None
                q.put(("exit", day, (r1, m_update_exit(day, k))))
            elif kind == "morning":
                q.put(("morning", day, compute_morning(day)))
            elif kind == "mcut":
                q.put(("mcut", day, m_check_cut(day)))
            elif kind == "ema":
                q.put(("ema", day, ema_status(day)))
            elif kind == "kq":
                q.put(("kq", day, kq_signal(day, datetime.now(KST).time())))
            elif kind == "mc":
                q.put(("mc", day, mini_close_signal(day)))
            elif kind == "big":
                q.put(("big", day, (at, big_text(day, at))))
            else:
                q.put((kind, day, compute(day, at)))
        except Exception as e:
            q.put(("m_error" if kind in ("morning", "mcut") else "e_error" if kind == "ema"
                   else "kq_error" if kind == "kq" else "mc_error" if kind == "mc" else "big_error" if kind == "big" else "error",
                   day, str(e)[:80]))

    def start(kind, at=None):
        st["m_busy" if kind in ("morning", "mcut") else "e_busy" if kind == "ema"
           else "kq_busy" if kind == "kq" else "mc_busy" if kind == "mc" else "big_busy" if kind == "big" else "busy"] = True
        threading.Thread(target=worker, args=(kind, st["day"], at), daemon=True).start()

    def exit_popup(both):
        res, mres = both
        rec, allr = read_log(st["day"])
        sig = rec["signal"] if rec else (st["result"][0] if st["result"] else "기록 없음")
        msig = st["m_sig"] or "없음"
        held = [x for x, s_ in (("오전", msig), ("13시", sig)) if s_ in ("매수", "매도")]
        w = tk.Toplevel(root)
        w.title("청산 알림")
        w.configure(bg="white")
        w.attributes("-topmost", True)
        w.geometry("+120+120")
        if held:
            t, col = "⏰ 지금 청산하세요 (" + ", ".join(f"{x} {s_}" for x, s_ in
                                                (("오전", msig), ("13시", sig)) if s_ in ("매수", "매도")) + ")", "#b91c1c"
        else:
            t, col = f"오늘 포지션 없음 (오전 {msig} · 13시 {sig})", "#555"
        tk.Label(w, text=t, font=(F, 22, "bold"), fg=col, bg="white").pack(padx=24, pady=(18, 6))
        lines = ["종가 동시호가(15:20) 전에 미니선물 포지션을 정리하세요."]
        if mres:
            lines.append(f"오전 신호 모의({'10시 손절' if '손절' in mres[0] else '시가→지금'}): {mres[1]:+.2f}pt  ≈ {mres[1]*MULTIPLIER:+,.0f}원 / 1계약")
        if res and res[1] is not None:
            lines.append(f"13시 신호 모의(13시→지금): {res[1]:+.2f}pt  ≈ {res[1]*MULTIPLIER:+,.0f}원 / 1계약")
        lines.append(m_stats())
        lines.append(stats(allr))
        tk.Label(w, text="\n".join(lines), font=(F, 12), bg="white", justify="left").pack(padx=24, pady=6)
        tk.Button(w, text="확인", font=(F, 12), width=12, command=w.destroy).pack(pady=(6, 18))
        w.bell()

    def mc_popup(title, text, color):
        bring_front()
        w = tk.Toplevel(root)
        w.title(title)
        w.configure(bg="white")
        w.attributes("-topmost", True)
        w.geometry("+180+180")
        tk.Label(w, text=text, font=(F, 14, "bold"), fg=color, bg="white", justify="left",
                 wraplength=620).pack(padx=24, pady=(18, 6))
        tk.Button(w, text="확인", font=(F, 12), width=12, command=w.destroy).pack(pady=(6, 18))
        w.bell()

    def handle_queue():
        while not q.empty():
            kind, day, res = q.get()
            st["m_busy" if kind in ("morning", "mcut", "m_error") else
               "e_busy" if kind in ("ema", "e_error") else
               "kq_busy" if kind in ("kq", "kq_error") else
               "mc_busy" if kind in ("mc", "mc_error") else
               "big_busy" if kind in ("big", "big_error") else "busy"] = False
            if day != st["day"]:
                continue
            if kind == "m_error":
                mdet.config(text=f"미국 데이터 오류: {res} (1분 후 재시도)")
                st["m_next"] = datetime.now(KST) + timedelta(seconds=60)
            elif kind == "e_error":
                emal.config(text=f"EMA 5·20 (참고/보류): 데이터 오류 {res}", fg="#555")
            elif kind == "big_error":
                bigl.config(text=f"큰 기회 규칙 데이터 오류: {res} (1분 후 재시도)", fg="#b91c1c")
            elif kind == "big":
                ph, txt = res
                if "데이터 없음" in txt:
                    bigl.config(text=txt + " (1분 후 재시도)", fg="#555")
                    continue
                st["big_open_done" if ph == "open" else "big_close_done"] = True
                hot = ("🔔" in txt) or ("⏰" in txt)
                bigl.config(text=txt, fg="#b45309" if hot else "#333")
                if hot:
                    bring_front()
                    w = tk.Toplevel(root)
                    w.title("큰 기회 규칙")
                    w.configure(bg="white")
                    w.attributes("-topmost", True)
                    w.geometry("+160+160")
                    tk.Label(w, text=txt, font=(F, 13), bg="white", justify="left").pack(padx=24, pady=(18, 6))
                    tk.Button(w, text="확인", font=(F, 12), width=12, command=w.destroy).pack(pady=(6, 18))
                    w.bell()
            elif kind == "mc_error" or (kind == "mc" and res is None):
                mcl.config(text="\n".join(mini_close_lines(None)) + " (1분마다 재시도)", fg="#b91c1c")
            elif kind == "mc":
                st["mc_done"], st["mc_side"] = True, res["side"]
                txt = "\n".join(mini_close_lines(res))
                mcl.config(text=txt, fg=SIG_COLOR.get(res["side"], "#555"))
                if res["side"]:
                    mc_popup("미니코스피 마감 규칙", txt, SIG_COLOR[res["side"]])
            elif kind == "kq_error":
                kql.config(text=f"코스닥150 데이터 오류: {res} (1분 후 재시도)", fg="#b91c1c")
            elif kind == "kq":
                st["kq_done"] = True
                if not res:
                    kql.config(text="코스닥150 오늘 데이터 없음 - 휴장일이거나 지연, HTS에서 확인", fg="#555")
                    continue
                st["kq_sig"] = res["signal"]
                kql.config(text=f"코스닥150 선물 15:16 신호: {res['signal']}  ·  전날 종가 대비 {res['chg']*100:+.2f}% "
                                f"(ETF 기준, 데이터 {res['t']:%H:%M}까지)\n→ 15:44 청산 · HTS '전일대비' 부호로 최종 확인",
                           fg=SIG_COLOR.get(res["signal"], "#555"))
                bring_front()
                w = tk.Toplevel(root)
                w.title("코스닥150 신호")
                w.configure(bg="white")
                w.attributes("-topmost", True)
                w.geometry("+140+140")
                tk.Label(w, text=f"코스닥150 선물 {res['signal']}", font=(F, 26, "bold"),
                         fg=SIG_COLOR.get(res["signal"], "#555"), bg="white").pack(padx=24, pady=(18, 6))
                tk.Label(w, text=f"전날 종가 대비 {res['chg']*100:+.2f}% (무료 데이터 {res['t']:%H:%M}까지, ETF 기준)\n"
                                 f"HTS에서 코스닥150 선물 '전일대비'가 + 면 매수, - 면 매도\n15:44에 청산 (선물 장 마감 15:45)",
                         font=(F, 12), bg="white", justify="left").pack(padx=24, pady=6)
                tk.Button(w, text="확인", font=(F, 12), width=12, command=w.destroy).pack(pady=(6, 18))
                w.bell()
            elif kind == "ema":
                if not res:
                    continue
                stt = "매수 상태 (EMA5 > EMA20)" if res["state"] > 0 else "매도 상태 (EMA5 < EMA20)"
                last = (f" · 마지막 {res['last'][0]:%H:%M} {'상승' if res['last'][1] > 0 else '하락'} 교차"
                        if res["last"] else "")
                txt = (f"EMA 5·20 (5분봉 · 참고/보류): {stt} · 오늘 교차 {len(res['crosses'])}회{last}"
                       f"\n데이터 {res['data_time']:%H:%M}까지 · 무료 데이터는 장중 약 15~20분 늦음, 실시간은 HTS에서 확인")
                col = "#555"
                side = {"매수": 1, "매도": -1}.get(st["m_sig"] or "", 0)
                if res["last"] and side and res["last"][1] == -side and res["last"][0].time() > dtime(9, 5):
                    txt += f"\n⚠ 오전 {st['m_sig']} 포지션과 반대 방향 교차 - 보류 규칙: 60일 검증에서는 이때 청산이 유리(표본 18일)"
                    col = "#b45309"
                    if st["e_last"] != res["last"][0]:
                        bring_front()
                st["e_last"] = res["last"][0] if res["last"] else None
                emal.config(text=txt, fg=col)
            elif kind == "mcut":
                st["m_cut_done"] = True
                if not res or res[1] is None:
                    continue
                op, p10 = res
                side = 1 if st["m_sig"] == "매수" else -1
                mv = side * (p10 / op - 1)
                if mv < -MORNING_CUT:
                    pt = m_cut(day, op, p10)
                    mhead.config(text="손절", fg="#b91c1c")
                    mdet.config(text=f"10:00 점검: 시가 {op:.2f} → {p10:.2f} (신호 반대로 {abs(mv)*100:.2f}%)\n"
                                     f"→ 오전 {st['m_sig']} 포지션 지금 청산 (모의 {pt:+.2f}pt)   |   {m_stats()}")
                    bring_front()
                    w = tk.Toplevel(root)
                    w.title("오전 신호 손절")
                    w.configure(bg="white")
                    w.attributes("-topmost", True)
                    w.geometry("+120+120")
                    tk.Label(w, text=f"⏰ 오전 {st['m_sig']} 포지션 청산하세요", font=(F, 22, "bold"),
                             fg="#b91c1c", bg="white").pack(padx=24, pady=(18, 6))
                    rev = "매수" if st["m_sig"] == "매도" else "매도"
                    tk.Label(w, text=f"10:00에 시가 대비 신호 반대로 {abs(mv)*100:.2f}% 움직였습니다.\n"
                                     f"최근 3년 이런 날은 마감까지 들고 가도 대부분 손실(32일 중 2일만 회복).\n\n"
                                     f"참고(보류 규칙): 지금 {rev}로 다시 들어가 15:15까지 보유했다면\n"
                                     f"과거 32일 중 62.5% 이익, 거래당 평균 +0.41%. 단 최근 1.5년은 50%.\n"
                                     f"중간(11~13시)에 정리하면 대부분 손해였습니다.",
                             font=(F, 12), bg="white", justify="left").pack(padx=24, pady=6)
                    tk.Button(w, text="확인", font=(F, 12), width=12, command=w.destroy).pack(pady=(6, 18))
                    w.bell()
                    st["m_sig"] = st["m_sig"] + "(손절)"
                else:
                    mdet.config(text=mdet.cget("text").split("\n")[0] +
                                f"\n10:00 점검 통과: 시가 대비 신호 방향 {mv*100:+.2f}% → 15:15까지 보유   |   {m_stats()}")
            elif kind == "morning":
                st["m_done"] = True
                st["m_sig"] = res["signal"]
                col = SIG_COLOR.get(res["signal"], "#555")
                mhead.config(text=res["signal"] if res["signal"] != "없음" else "신호 없음", fg=col)
                why = {"매도": "나스닥 상승 + 금리 급등 → 장중 하락 쪽",
                       "매수": "나스닥 하락 + 금리 급락 → 장중 상승 쪽",
                       "없음": f"조건 불충족 (나스닥·금리가 같은 쪽으로 ±{MORNING_BP:g}bp 이상일 때만)"}[res["signal"]]
                fomc_day = fomc_reaction_day(day)
                if fomc_day and res["signal"] == "매수":
                    why += "\n⚠ FOMC 반영일과 방향이 반대 - 수량 줄이거나 관망 검토"
                elif fomc_day and res["signal"] == "매도":
                    why += "\n✔ FOMC 반영일(장중 약세 경향)과 같은 방향"
                if res.get("warn"):
                    why += "\n⚠ " + res["warn"]
                mdet.config(text=f"{why}\n미국 {res['us_date']}: 나스닥100 {res['ndx']*100:+.2f}% · "
                                 f"10년물 {res['bp']:+.1f}bp   |   {m_stats()}")
                m_log(day, res)
                if (res["signal"] != "없음" or fomc_day) and datetime.now(KST).time() < dtime(9, 30):
                    bring_front()
            elif kind == "error":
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
        try:  # 두 번째 실행 시 창을 앞으로
            c, _ = lock.accept()
            c.close()
            bring_front()
        except OSError:
            pass
        now = datetime.now(KST)
        if st["day"] != now.date():
            new_day(now.date())
        handle_queue()
        t = now.time()
        weekend = now.weekday() >= 5
        clock.config(text=f"{now:%Y-%m-%d (%a) %H:%M:%S} KST")
        if (not weekend and t >= MORNING_AT and not st["m_done"] and not st["m_busy"]
                and (st["m_next"] is None or now >= st["m_next"])):
            start("morning")
        if (not weekend and t >= M_CUT_AT and st["m_sig"] in ("매수", "매도") and not st["m_cut_done"]
                and not st["m_busy"] and t < EXIT_AT):
            start("mcut")
        if (not weekend and dtime(9, 10) <= t <= dtime(15, 25) and not st["e_busy"]
                and (st["e_next"] is None or now >= st["e_next"])):
            st["e_next"] = now + timedelta(minutes=5)
            start("ema")
        mpre = f"오전 {st['m_sig']} · " if st["m_sig"] in ("매수", "매도") else ""
        if weekend:
            status.config(text="주말 - 월요일 08:30에 다시 확인합니다")
        elif t < SIGNAL_AT:
            left = (datetime.combine(now.date(), SIGNAL_AT, KST) - now).total_seconds()
            status.config(text=f"{mpre}13시 신호까지 {fmt_left(left)}")
            # 12:01~13:00: 지금 시점 신호(미리보기)를 1분마다 자동 갱신
            if (t >= dtime(12, 1) and not st["busy"]
                    and (st["p_next"] is None or now >= st["p_next"])):
                st["p_next"] = now + timedelta(seconds=60)
                start("preview", t.replace(second=0, microsecond=0))
        elif not st["final"]:
            status.config(text="13시 신호 확인 중…")
            if not st["busy"] and (st["next_try"] is None or now >= st["next_try"]):
                if st["first_try"] is None:
                    st["first_try"] = now
                start("signal", dtime(13, 0))
        elif t < EXIT_AT:
            left = (datetime.combine(now.date(), EXIT_AT, KST) - now).total_seconds()
            pos = st["result"][0] if st["result"] else "-"
            status.config(text=f"{mpre}13시 {pos} · 청산 알림까지 {fmt_left(left)}")
        elif t < dtime(15, 20):
            status.config(text="⏰ 청산 시간 - 15:20 동시호가 전에 정리")
        else:
            status.config(text="오늘 일정 종료 - 다음 영업일 08:30 대기")
        if (not weekend and (st["final"] or t >= dtime(15, 0)) and not st["exit_done"]
                and not st["busy"] and t >= EXIT_AT):
            rec, _ = read_log(now.date())
            if (rec and rec.get("ks200_1300")) or st["m_sig"] in ("매수", "매도"):
                start("exit")
            else:
                st["exit_done"] = True
        for ph, t0, t1 in (("open", BIG_OPEN_AT, dtime(10, 30)), ("close", BIG_CLOSE_AT, dtime(15, 40))):
            if (not weekend and t0 <= t < t1 and not st[f"big_{ph}_done"] and not st["big_busy"]
                    and (st["big_next"] is None or now >= st["big_next"])):
                st["big_next"] = now + timedelta(seconds=60)
                start("big", ph)
        if (not weekend and KQ_AT <= t < KQ_EXIT and not st["kq_done"] and not st["kq_busy"]
                and (st["kq_next"] is None or now >= st["kq_next"])):
            st["kq_next"] = now + timedelta(seconds=60)
            start("kq")
        if (not weekend and MC_AT <= t < MC_LAST_ENTRY and not st["mc_done"] and not st["mc_busy"]
                and (st["mc_next"] is None or now >= st["mc_next"])):
            st["mc_next"] = now + timedelta(seconds=60)
            start("mc")
        if (not weekend and dtime(15, 36) <= t < dtime(15, 45) and not st["mc_exit_done"] and st["mc_side"]):
            st["mc_exit_done"] = True
            mc_popup("미니코스피 마감 청산", "⏰ 15:30에 미니선물을 진입했다면 지금 시장가로 청산 주문\n15:45 단일가에 체결됩니다. 진입 안 했으면 할 일 없음", "#b91c1c")
        if (not weekend and dtime(15, 41) <= t < dtime(15, 45) and not st["kq_exit_done"]
                and st["kq_sig"] in ("매수", "매도")):
            st["kq_exit_done"] = True
            bring_front()
            w = tk.Toplevel(root)
            w.title("코스닥150 청산")
            w.configure(bg="white")
            w.attributes("-topmost", True)
            w.geometry("+140+140")
            tk.Label(w, text=f"⏰ 코스닥150 {st['kq_sig']} 포지션 15:44 청산", font=(F, 22, "bold"),
                     fg="#b91c1c", bg="white").pack(padx=24, pady=(18, 6))
            tk.Label(w, text="선물 장 마감(15:45) 전에 정리하세요.", font=(F, 12), bg="white").pack(padx=24, pady=6)
            tk.Button(w, text="확인", font=(F, 12), width=12, command=w.destroy).pack(pady=(6, 18))
            w.bell()
        root.after(1000, tick)

    def preview():
        now = datetime.now(KST)
        if now.time() >= SIGNAL_AT or now.weekday() >= 5:
            return
        if now.time() < dtime(12, 1):
            sub.config(text="미리보기는 12:00 이후에 가능합니다")
            return
        start("preview", now.time().replace(second=0, microsecond=0))

    def on_close():  # X 버튼: 창을 닫지 않고 그대로 보여줌
        sub_old = status.cget("text")
        status.config(text="창은 항상 표시됩니다 · 숨기려면 [최소화], 끄려면 [종료]")
        root.after(4000, lambda: status.config(text=sub_old))

    def quit_all():
        if messagebox.askyesno("종료", "종료할까요?\n\n자동 재시작이 켜져 있으면 10분 안에 다시 열립니다.\n완전히 끄려면 uninstall_windows.bat 을 실행하세요."):
            lock.close()
            root.destroy()

    tk.Button(btns, text="지금 확인", font=(F, 10), width=9, command=preview).pack(side="left", padx=4)
    tk.Button(btns, text="기록 열기", font=(F, 10), width=9, command=open_log_file).pack(side="left", padx=4)
    def set_ontop():
        root.attributes("-topmost", bool(ontop.get()))
        cfg["ontop"] = ontop.get()
        save_settings(cfg)

    def apply_compact(save=True):
        """작게: 체크리스트·통계·EMA 줄을 숨겨 창 높이를 줄임."""
        for w in (emal, box, statl):
            w.pack_forget()
        if not compact.get():
            emal.pack(fill="x", padx=24, pady=(4, 0), after=mbox)
            statl.pack(before=btns)
            box.pack(fill="x", padx=20, pady=8, before=statl)
        if save:
            cfg["compact"] = compact.get()
            save_settings(cfg)

    tk.Checkbutton(btns, text="항상 위", variable=ontop, font=(F, 10), bg="white",
                   command=set_ontop).pack(side="left", padx=4)
    tk.Checkbutton(btns, text="작게", variable=compact, font=(F, 10), bg="white",
                   command=apply_compact).pack(side="left", padx=4)
    tk.Button(btns, text="최소화", font=(F, 10), width=9, command=root.iconify).pack(side="left", padx=4)
    tk.Button(btns, text="종료", font=(F, 10), width=9, command=quit_all).pack(side="left", padx=4)
    root.protocol("WM_DELETE_WINDOW", on_close)
    if compact.get():
        apply_compact(save=False)

    tick()
    root.mainloop()


# ------------------------------------------------------------------ 알림 문장 (예약 작업·푸시용)
def day_record(day):
    """그날 오전·13시 신호 결과를 한 줄 기록(dict)으로. 월간 운용 보고서 자동 갱신용. 지수 기준 pt."""
    rec = dict(d=str(day), am="없음", amExit="", amPt=None, pm="관망", pmPt=None, open=None, close=None)
    k = intraday(KS200, day)
    if k.empty:
        rec["holiday"] = True
        return rec
    op, cl = float(k.Open.iloc[0]), float(k.Close.iloc[-1])
    rec.update(open=round(op, 2), close=round(cl, 2))
    try:
        m = compute_morning(day)
        rec["am"] = m["signal"]
        if m.get("weak"):
            rec["amWeak"] = m["weak"]
        if m.get("warn"):
            rec["amWarn"] = True
        side = {"매수": 1, "매도": -1}.get(m["signal"], 0)
        if side:
            p10 = price_at(k, dtime(10, 0))[0]
            if side * (p10 / op - 1) < -MORNING_CUT:
                rec.update(amExit="10시 손절", amPt=round(side * (p10 - op), 2))
            else:
                rec.update(amExit="마감 청산", amPt=round(side * (cl - op), 2))
    except Exception as e:
        rec["amErr"] = str(e)[:60]
    sig, rows, ready, ks = compute(day, dtime(13, 0))
    rec["pm"] = sig
    if sig in ("매수", "매도") and ks.get("now"):
        rec["pmPt"] = round((1 if sig == "매수" else -1) * (cl - ks["now"]), 2)
        rec["pmEntry"] = round(ks["now"], 2)
    cand = candidate_signal(rows)
    if cand:                      # 후보 신호 성적 누적용 (pm/pmPt와 합산하지 않음)
        rec["pmCand"] = cand
        if cand != "관망" and ks.get("now"):
            rec["pmCandPt"] = round((1 if cand == "매수" else -1) * (cl - ks["now"]), 2)
    return rec


def report(phase, day=None):
    """phase: morning | check10 | preview | pm0(13시 잠정) | pm(13:20 확정) | exit. 저장 기록 없이 매번 다시 계산해 짧은 한국어 알림 문장을 돌려준다."""
    day = day or datetime.now(KST).date()
    if day.weekday() >= 5:
        return "주말 - 신호 없음"
    if phase in ("bigopen", "bigclose"):
        return big_text(day, "open" if phase == "bigopen" else "close")
    L = []
    fn = fomc_notes(day)
    try:
        m = compute_morning(day)
    except Exception as e:
        m = None
        L.append(f"오전 신호 계산 실패: {str(e)[:60]}")
    msig = m["signal"] if m else "없음"
    side = {"매수": 1, "매도": -1}.get(msig, 0)
    weak = m.get("weak") if m and not side else None
    if weak:                      # 보조 신호: 정식 신호와 같은 방식(09:00 진입, 10시 점검, 15:15 청산), 절반 수량
        side = {"매수": 1, "매도": -1}[weak]
        msig = f"보조 {weak}"
    k = intraday(KS200, day)
    if phase != "morning" and k.empty:
        return f"[{day}] KOSPI200 오늘 데이터 없음 - 휴장일이거나 데이터 지연"

    if phase == "morning":
        L.insert(0, f"[{day} 08:35] 오전 신호: {msig}")
        if m:
            L.append(f"미국 {m['us_date']}: 나스닥100 {m['ndx']*100:+.2f}% · 10년물 {m['bp']:+.1f}bp")
        if weak:
            cut = "+0.5% 넘게 오르면" if weak == "매도" else "-0.5% 넘게 내리면"
            L.append(f"→ 보조 신호({m['weak_why']}): 09:00 미니선물 {weak} 절반 수량, 15:15 청산. 10시에 시가 대비 {cut} 손절")
            L.append("보조 신호 과거 성적: 정식보다 표본이 적음(연 30회 안팎) - 수량을 정식의 절반 이하로")
        elif m:
            L.append({"매도": "→ 09:00 미니선물 매도, 15:15 청산. 10시에 시가 대비 +0.5% 넘게 오르면 손절",
                      "매수": "→ 09:00 미니선물 매수, 15:15 청산. 10시에 시가 대비 -0.5% 넘게 내리면 손절",
                      "없음": "→ 오전 거래 없음 (나스닥·금리가 같은 쪽으로 ±3bp 이상일 때만)"}[msig])
        L += ["⚠ " + x for x in fn]
        if fomc_reaction_day(day) and msig == "매수":
            L.append("⚠ FOMC 반영일(장중 약세 경향)과 방향 반대 - 수량 줄이거나 관망 검토")
        if m and m.get("warn"):
            L.append("⚠ " + m["warn"])
    elif phase == "check10":
        L.insert(0, f"[{day} 10:05] 10시 점검")
        if not side:
            L.append("오전 신호 없음 - 점검할 포지션 없음")
        else:
            op, p10 = m_check_cut(day)
            mv = side*(p10/op-1)
            if mv < -MORNING_CUT:
                rev = "매도" if side > 0 else "매수"
                L.append(f"⛔ 손절: 오전 {msig} 포지션 청산. 시가 {op:.2f} → 10시 {p10:.2f} (신호 반대로 {abs(mv)*100:.2f}%)")
                L.append(f"참고(보류): {rev}로 재진입해 15:15까지 보유 시 과거 32일 중 62.5% 이익, 최근 1.5년 50%")
            else:
                L.append(f"✔ 통과: 오전 {msig} 유지. 시가 {op:.2f} → 10시 {p10:.2f} (신호 방향 {mv*100:+.2f}%), 15:15까지 보유")
    elif phase == "pm":
        sig, rows, ready, ks = compute(day, dtime(13, 0))
        L.insert(0, f"[{day} 13시] 13시 신호: {sig}" + ("" if ready else " (일부 데이터 지연)"))
        for r in rows:
            if "err" in r:
                L.append(f"{r['name']}: 확인불가")
            else:
                arrow = "▲" if r["dir"] > 0 else "▼" if r["dir"] < 0 else "－"
                L.append(f"{r['name']}: {arrow} {r['chg']*100:+.3f}%")
        L.append({"매수": "→ 미니선물 매수, 15:15 청산", "매도": "→ 미니선물 매도, 15:15 청산", "관망": "→ 거래 없음"}[sig])
        L.append(f"참고(검증 중, 매매 규칙 아님) 엔/달러+S&P500 2개 일치: {candidate_signal(rows) or '확인불가'}")
    elif phase == "pm0":          # 13시 정각 알림: 무료 시세 지연 때문에 잠정, 확정은 13:20 알림(pm)
        nowt = datetime.now(KST)
        at = min(dtime(13, 0), nowt.time().replace(second=0, microsecond=0)) if nowt.date() == day else dtime(13, 0)
        sig, rows, ready, ks = compute(day, at)
        L.insert(0, f"[{day} 13시] 13시 잠정 신호: {sig} (확정 아님)")
        L.append(f"참고 후보(엔/달러+S&P500, 매매 규칙 아님) 잠정: {candidate_signal(rows) or '확인불가'}")
        for r in rows:
            if "err" in r:
                L.append(f"{r['name']}: 확인불가")
            else:
                arrow = "▲" if r["dir"] > 0 else "▼" if r["dir"] < 0 else "－"
                base = "11:30" if r["name"].startswith("닛케이") else "12:00"
                nd = 3 if "JPY" in r["name"] else 2
                L.append(f"{r['name']}: {arrow} {base} 기준 {r['p0']:,.{nd}f} → {r['p1']:,.{nd}f} ({r['t1']:%H:%M} 시세)")
        L.append("→ HTS·영웅문 현재가가 기준값보다 위면 상승, 아래면 하락. 셋이 모두 같은지 확인. 확정은 13:20 알림")
        L.append("엔화 선물은 달러/엔과 방향이 반대. S&P500 선물은 월물이 다르면 가격도 다름")
    elif phase == "preview":
        nowt = datetime.now(KST)
        at = min(dtime(13, 0), nowt.time().replace(second=0, microsecond=0)) if nowt.date() == day else dtime(13, 0)
        sig, rows, ready, ks = compute(day, at)
        last = max((r["t1"] for r in rows if "t1" in r), default=None)
        L.insert(0, f"[{day} {at:%H:%M}] 13시 신호 미리보기: 지금이면 {sig}")
        for r in rows:
            if "err" in r:
                L.append(f"{r['name']}: 확인불가")
            else:
                arrow = "▲" if r["dir"] > 0 else "▼" if r["dir"] < 0 else "－"
                L.append(f"{r['name']}: {arrow} {r['chg']*100:+.3f}%")
        if last:
            L.append(f"데이터 {last:%H:%M}까지 (무료 시세라 약 15~20분 늦음)")
        L.append("확정 아님 - 13:00에 HTS로 세 시장 방향을 다시 확인하고 진입")
    elif phase in ("kq", "kqexit"):
        r = kq_signal(day, KQ_AT)
        if r is None:
            return f"[{day}] 코스닥150 데이터 없음 - 휴장일이거나 데이터 지연"
        if phase == "kq":
            L.insert(0, f"[{day} 15:16] 코스닥150 선물 신호: {r['signal']}")
            L.append(f"코스닥150(ETF 기준) 전날 종가 대비 {r['chg']*100:+.2f}% (데이터 {r['t']:%H:%M}까지)")
            L.append({"매수": "→ 코스닥150 선물 매수, 15:44 청산", "매도": "→ 코스닥150 선물 매도, 15:44 청산",
                      "관망": "→ 전날 종가와 같음, 거래 없음"}[r["signal"]])
            L.append("무료 시세는 약 15~20분 늦음 - HTS에서 코스닥150 선물 '전일대비' 부호로 최종 확인")
            L.append("")
            try:
                L += mini_close_lines(mini_close_signal(day))
            except Exception:         # 코스닥150 알림은 그대로 나가야 한다
                L += mini_close_lines(None)
        else:
            L.insert(0, f"[{day} 15:40] 코스닥150 청산 알림 - 15:44에 정리 (선물 장 마감 15:45)")
            L.append(f"15:16 신호: {r['signal']} (전날 종가 대비 {r['chg']*100:+.2f}%, 무료 데이터 기준)")
            if not is_expiry_day(day):
                L.append("[미니코스피 마감 규칙] 15:30에 진입했다면 지금 시장가로 청산 주문 (15:45 단일가 체결). 진입 안 했으면 할 일 없음")
    elif phase == "close":
        L = [f"[{day} 15:26] 미니코스피 마감 알림"] + mini_close_lines(mini_close_signal(day))
    elif phase == "exit":
        L.insert(0, f"[{day} 15:08] 청산 알림 - 15:15~15:20 사이 모든 포지션 정리")
        now = float(k.Close.iloc[-1]); op = float(k.Open.iloc[0])
        if side:
            p10 = price_at(k, dtime(10, 0))[0]
            if side*(p10/op-1) < -MORNING_CUT:
                L.append(f"오전 {msig}: 10시 손절 완료 ({side*(p10-op):+.2f}pt)")
            else:
                L.append(f"오전 {msig}: 시가 {op:.2f} → 현재 {now:.2f} ({side*(now-op):+.2f}pt) - 지금 청산")
        sig, rows, ready, ks = compute(day, dtime(13, 0))
        if sig in ("매수", "매도") and ks.get("now"):
            s2 = 1 if sig == "매수" else -1
            L.append(f"13시 {sig}: 13시 {ks['now']:.2f} → 현재 {now:.2f} ({s2*(now-ks['now']):+.2f}pt) - 지금 청산")
        else:
            L.append("13시 신호: 관망 (포지션 없음)")
        L.append("지수 기준 모의 손익, 무료 데이터라 약 15~20분 늦을 수 있음")
        L += ["⚠ " + x for x in fn if "다음 거래일" in x]
    if phase in ("check10", "pm", "exit"):
        try:
            e = ema_status(day)
            if e:
                last = f", 마지막 {e['last'][0]:%H:%M} {'상승' if e['last'][1] > 0 else '하락'} 교차" if e["last"] else ""
                L.append(f"참고(보류) EMA 5·20: {'매수' if e['state'] > 0 else '매도'} 상태{last} ({e['data_time']:%H:%M} 기준)")
        except Exception:
            pass
    return "\n".join(L)


# ------------------------------------------------------------------ main
def bot_signal(kind, day):
    """키움 봇(kiwoom_bot.py)이 쓰는 신호 한 줄(JSON용 dict). side는 '매수'/'매도'/None."""
    if kind == "morning":
        m = compute_morning(day)
        if m["signal"] in ("매수", "매도"):
            side, grade = m["signal"], "정식"
        elif m.get("weak"):
            side, grade = m["weak"], "보조"
        else:
            side, grade = None, None
        info = f"나스닥100 {m['ndx']*100:+.2f}%, 미 10년물 {m['bp']:+.1f}bp ({m['us_date']})"
        return dict(kind=kind, ready=True, side=side, grade=grade, info=info, warn=m.get("warn"))
    sig, rows, ready, ks = compute(day, dtime(13, 0))
    info = ", ".join(f"{r['name']} {r['chg']*100:+.3f}%" if "chg" in r else f"{r['name']} {r.get('err', '?')}" for r in rows)
    side = sig if sig in ("매수", "매도") else None
    return dict(kind=kind, ready=bool(ready), side=side, grade="정식" if side else None, info=info, warn=None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="13시 신호 창 한 번만")
    ap.add_argument("--exit", action="store_true", help="15:15 청산 알림")
    ap.add_argument("--now", action="store_true", help="지금 시각 기준으로 바로 계산(테스트)")
    ap.add_argument("--console", action="store_true", help="창 없이 콘솔 출력")
    ap.add_argument("--report", choices=["morning", "check10", "preview", "pm0", "pm", "exit", "kq", "kqexit", "close", "bigopen", "bigclose", "json"], help="알림 문장만 출력(예약 작업용), json은 그날 기록 한 줄")
    ap.add_argument("--date", help="--report 기준 날짜 YYYY-MM-DD (테스트용)")
    ap.add_argument("--bot-signal", choices=["morning", "pm"], help="키움 봇용 신호 JSON 한 줄")
    ap.add_argument("--ensure", action="store_true", help="창이 꺼져 있으면 다시 열기(자동 재시작 점검용)")
    a = ap.parse_args()

    if a.bot_signal:
        import json as _json
        from datetime import date as _date
        dd = _date.fromisoformat(a.date) if a.date else datetime.now(KST).date()
        print(_json.dumps(bot_signal(a.bot_signal, dd), ensure_ascii=False, default=str))
        return
    if a.report:
        from datetime import date as _date
        dd = _date.fromisoformat(a.date) if a.date else datetime.now(KST).date()
        if a.report == "json":
            import json as _json
            print(_json.dumps(day_record(dd), ensure_ascii=False))
        else:
            print(report(a.report, dd))
        return
    if not (a.once or a.exit or a.now or a.console):
        run_resident(quiet_if_running=a.ensure)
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
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        report_error(traceback.format_exc())
        sys.exit(1)
