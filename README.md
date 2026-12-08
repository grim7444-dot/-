# 미니코스피200 선물 자동매매 봇 (한국투자증권 Open API)

알파카(Alpaca)는 KRX 선물을 지원하지 않아서, 한국투자증권(KIS) Open API로
**미니코스피200 선물**을 실제 주문하는 Python 봇으로 만들었습니다.

## 상품 명세 (코드에 반영됨)
| 항목 | 값 |
|---|---|
| 거래승수 | 1pt = 50,000원 |
| 호가단위 | 0.02pt (1틱 = 1,000원) |
| 결제월 | 매월 |
| 최종거래일 | 결제월 두 번째 목요일 |
| 주간 거래시간 | 08:45 ~ 15:45 |

## 전략
- 일봉 종가 **단기 MA(기본 5) vs 장기 MA(기본 20)** 교차
  - 단기 > 장기 → 롱 `CONTRACTS` 계약, 단기 < 장기 → 숏 (`ALLOW_SHORT=false`면 무포지션)
- 리스크 관리
  - 손절 `STOP_LOSS_POINTS` (기본 3pt = 계약당 15만원) → 청산 후 당일 재진입 금지
  - 최대 보유 `MAX_CONTRACTS` 제한
  - 15:30 이후·만기일에는 신규 진입 금지, 만기일 15:20에 전량 청산
- 롱↔숏 전환은 순수량 한 번의 주문으로 처리 (예: +1 → -1 이면 매도 2계약)

## 설치
```bash
pip install -r requirements.txt
cp .env.example .env   # 앱키/시크릿/계좌/종목코드 입력
```

1. [KIS Developers](https://apiportal.koreainvestment.com)에서 **선물옵션 계좌**로 앱키 발급
   (모의투자용 앱키는 별도로 발급받아야 합니다)
2. `SYMBOL` 에 미니코스피200 **근월물 단축종목코드**를 입력 (HTS/MTS 종목정보 또는 KIS 종목마스터에서 확인)
3. 매월 만기 후 다음 월물 코드로 `SYMBOL` 을 바꿔주세요 (자동 롤오버 없음)

## 실행
```bash
python bot.py --status   # 시세·포지션 확인
python bot.py --once     # 신호 한 번 점검 (+주문)
python bot.py            # 장중 루프 (POLL_SECONDS 마다)
python -m pytest         # 테스트 (네트워크 불필요)
```

기본값은 **모의투자(`KIS_PAPER=true`) + 주문 생략(`DRY_RUN=true`)** 입니다.
로그로 동작을 확인한 뒤 `DRY_RUN=false`(모의 실주문) → 충분히 검증 후 `KIS_PAPER=false`(실전) 순서로 바꾸세요.

## 구성
```
bot.py                       실행 진입점, 장중 루프·리스크 규칙
kis_mini_futures/client.py   KIS REST (토큰 캐시, 시세, 일봉, 잔고, 주문)
kis_mini_futures/contract.py 상품 명세, 손익, 만기일 계산
kis_mini_futures/strategy.py MA 교차 신호, 주문 수량 계산
kis_mini_futures/config.py   .env 설정
```

## 주의
- TR ID·응답 필드는 KIS가 바꿀 수 있습니다. 실전 전 포털 문서와 대조하고 모의투자에서 먼저 확인하세요.
  (주문 `TTTO1101U`/`VTTO1101U`, 잔고 `CTFO6118R`/`VTFO6118R`, 시세 `FHMIF10000000`, 일봉 `FHKIF03020100`)
- 야간(KRX 야간파생) 주문은 지원하지 않습니다.
- 선물은 레버리지 상품으로 원금 이상 손실이 날 수 있습니다. 이 코드는 예시이며 수익을 보장하지 않습니다.
