from kis_mini_futures.contract import Position
from kis_mini_futures.kiwoom import kw_num, parse_kiwoom_position


def test_kw_num():
    assert kw_num("+402.35") == 402.35
    assert kw_num("-402.35") == 402.35
    assert kw_num(" 000012 ") == 12
    assert kw_num("") == 0


def test_parse_kiwoom_position():
    rows = [
        {"종목코드": "SYM", "매도매수구분": "2", "보유수량": "000002", "매입단가": "+400.00"},
        {"종목코드": "OTHER", "매도매수구분": "2", "보유수량": "5", "매입단가": "1"},
    ]
    assert parse_kiwoom_position(rows, "SYM") == Position(2, 400.0)
    short = [{"종목코드": "SYM", "매도매수구분": "매도", "보유수량": "1", "매입단가": "410"}]
    assert parse_kiwoom_position(short, "SYM") == Position(-1, 410.0)
    assert parse_kiwoom_position([], "SYM") == Position()
