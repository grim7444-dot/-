# 미니 코스피200 선물 오전 방향성 신호

판단 시점(기본 10:00)까지의 분봉만 써서 그날 방향을 `상승 / 하락 / 중립`으로 판단합니다.

## 구성 요소 (각각 +1 / 0 / -1)

| 요소 | 내용 | 가중치 |
|---|---|---|
| `gap` | 전일 종가 대비 시가 갭(0.2% 이상). 판단 시점까지 갭을 메우지 못했을 때만 갭 방향 | 1.0 |
| `orb` | 개장(08:45) 후 15분 고가·저가 범위를 판단 시점 가격이 돌파한 방향 | 1.0 |
| `vwap` | 판단 시점 가격이 당일 VWAP 위/아래 | 1.0 |
| `ema` | 5분봉 EMA 9/21. 정배열 + 가격이 빠른 EMA 위 + 느린 EMA 상승 → +1 (역배열·반대 조건이면 -1). 2년 검증에서 우위가 없어 **기본 미반영**(값은 출력). `--ema-weight 1.5`로 켬 | 0 |

갭·ORB·VWAP 중 두 개 이상이 같은 방향이면(가중합 점수가 +2 이상) `상승`, -2 이하이면 `하락`, 그 사이면 `중립`입니다.
EMA는 전일 데이터부터 이어서 계산하므로 장 초반에도 값이 나옵니다. 데이터가 느린 EMA 길이보다 짧으면 0(중립)으로 둡니다.

## 사용법

입력은 `datetime,open,high,low,close,volume` 형식의 1분봉 CSV입니다.

```bash
python3 -m morning_signal data/mini_kospi_1min.csv
```

```bash
python3 -m morning_signal data/mini_kospi_1min.csv --cutoff 09:30 --ema-weight 1.5 --ema-fast 5 --ema-slow 20 --ema-tf 1min
```

매매 시뮬레이션은 기본으로 **ORB 손절**(매수는 시초가 범위 저가, 매도는 고가)을 쓰고, 손절 없는 경우와 나란히 보여줍니다. `--stop 1.5`(1.5% 고정 손절)나 `--stop none`(손절 없음만)으로 바꿀 수 있습니다.
수수료·슬리피지는 기본으로 반영됩니다(편도 0.003%, 진입·청산 1틱, 손절 2틱, 호가 0.02). `--fee`, `--slip`, `--stop-slip`, `--tick`으로 바꾸고 `--no-costs`로 끕니다.

최근 신호표와 함께 백테스트 결과(신호가 판단 시점 이후 종가 방향과 맞은 비율, 요소별 적중률)를 출력합니다.

## 오늘의 신호 리포트

```bash
python3 -m morning_signal.today
```

기존 신호(갭·ORB·VWAP)와 **매도 전용 신호**(갭 하락 + 첫 1시간 하락)를 따로 보여주고, 직전 거래일 결과도 적습니다.
Yahoo 시세가 약 20분 늦으므로 10:20 이후에 실행하세요. 지난 날짜는 `--date 2026-12-18`처럼 봅니다.

## 실데이터 받기 (한국투자증권 KIS Open API, 미니 코스피 선물)

PC에서 실행합니다. 앱키·시크릿은 환경변수로만 넣고 저장소에 커밋하지 마세요.

```bash
export KIS_APP_KEY=발급받은_앱키
export KIS_APP_SECRET=발급받은_시크릿
python3 -m morning_signal.fetch_kis data/mini_1m.csv --code 종목코드 --start 20261101 --debug
```

```bash
python3 -m morning_signal data/mini_1m.csv
```

미니 코스피200 선물은 월물마다 종목코드가 바뀝니다. 기간이 월물을 넘으면 월물별로 받아 이어 붙여야 합니다.
응답 필드명이 예상과 다르면 `--debug` 출력(원본 응답 일부)을 알려주세요.

## 실데이터 받기 (Yahoo Finance)

Yahoo에는 미니 코스피200 선물 분봉이 없어서 코스피200 지수(`^KS200`)를 대용으로 씁니다.
지수는 09:00에 열리므로 `--open 09:00`을 줍니다. 시각은 봉 종료 기준으로 저장됩니다.
1시간봉(약 2년)은 `--interval 60m --days 729`로 받고 `--hourly`로 돌립니다(첫 1시간 방향 + 갭 + 1시간봉 EMA).

`--short-only`를 주면 매도 신호만 매매합니다(검증 중인 가설).

백테스트 결과: [분봉 39일](reports/backtest_ks200_2026-12.md), [1시간봉 2년](reports/backtest_ks200_2y_hourly.md), [매도 신호만](reports/short_only_check.md) 5분봉은 최근 약 60일, 1분봉은 약 30일까지 받을 수 있습니다.

```bash
python3 -m morning_signal.fetch_yahoo data/ks200_5m.csv --interval 5m --days 59
```

```bash
python3 -m morning_signal data/ks200_5m.csv --open 09:00
```

## 테스트

```bash
python3 -m pytest -q tests
```
