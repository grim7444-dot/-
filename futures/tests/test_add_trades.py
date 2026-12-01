from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest

from add_trades import HEADERS, load_csv, main, merge_new_trades, read_trades_from_xlsx

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
SEED_CSV = DATA_DIR / "trades_2026-10-19_2026-10-23.csv"


def _write_sample_xlsx(path: Path, rows: list[list]) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "매매별타점"
    # 원본과 같은 모양: 제목/설명 줄 3개, 4번째 줄이 헤더, 5번째부터 데이터.
    ws.append(["제목 줄"])
    ws.append(["설명 줄"])
    ws.append([])
    ws.append(HEADERS)
    for row in rows:
        ws.append(row)
    wb.save(path)


def _minimal_row(trade_id: str, pnl_pt: float = 1.0) -> list:
    row = [""] * len(HEADERS)
    row[0] = trade_id
    row[1] = "2026-10-26"
    row[2] = "매수"
    row[3] = "승" if pnl_pt > 0 else "패"
    row[4] = pnl_pt
    row[5] = pnl_pt * 150_000
    return row


def test_read_trades_from_xlsx_parses_rows(tmp_path):
    xlsx = tmp_path / "new_day.xlsx"
    _write_sample_xlsx(xlsx, [_minimal_row("2026-10-26-100000", 3.5)])

    rows = read_trades_from_xlsx(xlsx)

    assert len(rows) == 1
    assert rows[0]["trade_id"] == "2026-10-26-100000"
    assert rows[0]["pnl_pt"] == "3.5"
    assert rows[0]["direction"] == "매수"


def test_read_trades_from_xlsx_missing_sheet_raises(tmp_path):
    xlsx = tmp_path / "wrong_sheet.xlsx"
    wb = openpyxl.Workbook()
    wb.active.title = "다른시트"
    wb.save(xlsx)

    with pytest.raises(SystemExit):
        read_trades_from_xlsx(xlsx)


def test_merge_skips_duplicate_trade_ids():
    existing = [{"trade_id": "A", "pnl_pt": "1"}, {"trade_id": "B", "pnl_pt": "2"}]
    new = [{"trade_id": "B", "pnl_pt": "2"}, {"trade_id": "C", "pnl_pt": "3"}]

    merged, added = merge_new_trades(existing, new)

    assert added == 1
    assert [r["trade_id"] for r in merged] == ["A", "B", "C"]


def test_merge_with_no_overlap_appends_everything():
    existing = [{"trade_id": "A"}]
    new = [{"trade_id": "B"}, {"trade_id": "C"}]

    merged, added = merge_new_trades(existing, new)

    assert added == 2
    assert len(merged) == 3


def test_main_seeds_from_original_41_when_output_missing(tmp_path, monkeypatch):
    out_csv = tmp_path / "trades_all.csv"
    monkeypatch.setattr("add_trades.DEFAULT_OUT_CSV", out_csv)
    monkeypatch.setattr("add_trades.DEFAULT_SEED_CSV", SEED_CSV)

    new_xlsx = tmp_path / "new_day.xlsx"
    _write_sample_xlsx(new_xlsx, [_minimal_row("2026-10-26-100000", 2.0)])

    exit_code = main([str(new_xlsx)])

    assert exit_code == 0
    merged = load_csv(out_csv)
    assert len(merged) == 42  # 원본 41건 + 새 1건
    assert merged[-1]["trade_id"] == "2026-10-26-100000"


def test_main_running_twice_does_not_duplicate(tmp_path, monkeypatch):
    out_csv = tmp_path / "trades_all.csv"
    monkeypatch.setattr("add_trades.DEFAULT_OUT_CSV", out_csv)
    monkeypatch.setattr("add_trades.DEFAULT_SEED_CSV", SEED_CSV)

    new_xlsx = tmp_path / "new_day.xlsx"
    _write_sample_xlsx(new_xlsx, [_minimal_row("2026-10-26-100000", 2.0)])

    main([str(new_xlsx)])
    main([str(new_xlsx)])  # 같은 파일을 실수로 두 번 돌려도

    merged = load_csv(out_csv)
    assert len(merged) == 42  # 42건에서 그대로, 중복 추가 없음


def test_main_missing_file_returns_error_without_raising(tmp_path, capsys):
    exit_code = main([str(tmp_path / "does_not_exist.xlsx")])
    assert exit_code == 1
