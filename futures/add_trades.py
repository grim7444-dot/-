#!/usr/bin/env python3
"""새로 쌓인 매매를 거래 CSV에 이어붙이는 스크립트.

    python add_trades.py 다음주_매매기록.xlsx

업로드했던 원본 분석 엑셀과 같은 형식('매매별타점' 시트, 같은 20개
컬럼)이라고 가정한다 -- 그 형식 그대로 계속 기록하고 계시다면 그 파일을
그대로 이 스크립트에 넣으면 된다. 이미 들어있는 매매ID는 건너뛰고,
새로 보이는 매매ID만 누적 CSV(기본: data/trades_all.csv)에 추가한다.

data/trades_2026-10-19_2026-10-23.csv는 건드리지 않는다 -- 그 파일은
tests/test_simulate.py가 원본 분석 엑셀의 숫자와 정확히 일치하는지
고정해두는 용도라, 계속 자라는 데이터는 별도 파일(data/trades_all.csv)에
쌓는다. 처음 실행할 때 그 파일이 없으면 원본 41건으로 시작해서 만든다.

필요 패키지: openpyxl (``pip install openpyxl``). rules.py/risk.py/
simulate.py 본체는 여전히 표준 라이브러리만 쓴다 -- 이 스크립트 하나만
엑셀을 읽으려고 추가 의존성이 필요하다.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

HEADERS = [
    "trade_id", "date", "direction", "result", "pnl_pt", "pnl_krw",
    "entry_time", "exit_time", "time_bucket", "hold_minutes", "trend",
    "dotcon", "mfe_pt", "mae_pt", "time_to_mfe_min", "eval_3min_pt",
    "eval_5min_pt", "eval_10min_pt", "flow_prev5min_pt", "flow_prev15min_pt",
]

SHEET_NAME = "매매별타점"
HEADER_ROW = 4
FIRST_DATA_ROW = 5

DEFAULT_SEED_CSV = Path(__file__).resolve().parent / "data" / "trades_2026-10-19_2026-10-23.csv"
DEFAULT_OUT_CSV = Path(__file__).resolve().parent / "data" / "trades_all.csv"


def _cell_to_str(value) -> str:
    if value is None:
        return ""
    if hasattr(value, "strftime"):
        # 날짜 전체 셀이면 날짜만, 시각 셀이면 HH:MM:SS만 -- 원본 분석에서
        # 쓴 두 형태를 그대로 따라간다 (export_trades.py 당시의 관례).
        if hasattr(value, "hour") and not hasattr(value, "year"):
            return value.strftime("%H:%M:%S")
        return value.date().isoformat() if hasattr(value, "date") else str(value)
    return str(value)


def read_trades_from_xlsx(path: Path, sheet_name: str = SHEET_NAME) -> list[dict]:
    try:
        import openpyxl
    except ImportError as exc:
        raise SystemExit(
            "openpyxl이 설치돼 있지 않습니다. `pip install openpyxl` 실행 후 다시 시도하세요."
        ) from exc

    wb = openpyxl.load_workbook(path, data_only=True)
    if sheet_name not in wb.sheetnames:
        raise SystemExit(
            f"'{sheet_name}' 시트를 찾을 수 없습니다. 이 파일의 시트 목록: {wb.sheetnames}"
        )
    ws = wb[sheet_name]

    rows = []
    for r in range(FIRST_DATA_ROW, ws.max_row + 1):
        values = [ws.cell(row=r, column=c).value for c in range(1, len(HEADERS) + 1)]
        if values[0] is None:
            continue
        rows.append(dict(zip(HEADERS, (_cell_to_str(v) for v in values))))
    return rows


def load_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=HEADERS)
        writer.writeheader()
        writer.writerows(rows)


def merge_new_trades(existing: list[dict], new: list[dict]) -> tuple[list[dict], int]:
    """existing + new에서 new 중 trade_id가 겹치지 않는 것만 이어붙인다.
    순서는 유지 (existing 먼저, 그 다음 new에서 걸러진 것들을 원래 순서대로)."""
    seen = {row["trade_id"] for row in existing}
    added = []
    for row in new:
        if row["trade_id"] in seen:
            continue
        seen.add(row["trade_id"])
        added.append(row)
    return existing + added, len(added)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("xlsx_path", type=Path, help="새/갱신된 매매 기록 엑셀 (매매별타점 시트 포함)")
    parser.add_argument(
        "--out", type=Path, default=DEFAULT_OUT_CSV,
        help=f"누적 CSV 경로 (기본: {DEFAULT_OUT_CSV})",
    )
    parser.add_argument(
        "--sheet", default=SHEET_NAME,
        help=f"읽을 시트 이름 (기본: {SHEET_NAME})",
    )
    args = parser.parse_args(argv)

    if not args.xlsx_path.exists():
        print(f"파일을 찾을 수 없습니다: {args.xlsx_path}", file=sys.stderr)
        return 1

    existing = load_csv(args.out)
    if not existing and args.out == DEFAULT_OUT_CSV:
        existing = load_csv(DEFAULT_SEED_CSV)
        print(f"{args.out.name}이(가) 없어서 원본 41건으로 새로 시작합니다.")

    new_trades = read_trades_from_xlsx(args.xlsx_path, sheet_name=args.sheet)
    merged, added_count = merge_new_trades(existing, new_trades)

    write_csv(args.out, merged)
    print(
        f"{args.xlsx_path.name}에서 {len(new_trades)}건 읽음, "
        f"그 중 신규 {added_count}건 추가 -> {args.out} (총 {len(merged)}건)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
