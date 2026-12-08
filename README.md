# 미니코스피200 선물 자동매매 봇 (키움 OpenAPI+ / 한국투자증권)

**미니코스피200 선물**을 MA 교차 전략으로 매매하는 Python 봇입니다.
기본 증권사는 **키움 OpenAPI+** 이고, `BROKER=kis` 로 한국투자증권 Open API도 쓸 수 있습니다.

## 키움으로 실행하기 (모의투자)
키움 REST API는 국내 선물을 지원하지 않는 것으로 알려져 있어, 선물 주문이 되는
**OpenAPI+ (OCX)** 를 사용합니다. 그래서 **Windows + 32비트 Python** 이 필요합니다.

1. 키움증권 계좌 개설 → 홈페이지에서 **Open API 사용 신청**
2. **상시 모의투자(선물옵션)** 신청 → 모의 선물옵션 계좌 발급
3. [키움 OpenAPI+](https://www.kiwoom.com/h/customer/download/VOpenApiInfoView) 모듈과 KOA Studio 설치
4. **32비트 Python** 설치 (예: Anaconda 32bit 또는 python.org 의 Windows x86 버전)
   ```bat
   pip install -r requirements.txt PyQt5
   copy .env.example .env
   ```
5. `.env` 에서 `BROKER=kiwoom`, `PAPER=true`, `SYMBOL=<미니코스피200 근월물 코드>` 설정
   - 종목코드는 KOA Studio 또는 영웅문 종목정보에서 확인
6. `python bot.py --status` 실행 → 로그인 창에서 **'모의투자 접속' 체크** 후 로그인
   - 처음에 계좌 비밀번호를 요구하면, 트레이의 키움 아이콘 → **계좌비밀번호 저장**에서 등록하세요
7. 시세·잔고가 정상이면 `DRY_RUN=false` 로 바꾸고 `python bot.py` (모의계좌에 실제 주문)

안전장치: `PAPER=true` 인데 실서버로 로그인하면 봇이 시작을 거부합니다.

> 키움 상시 모의투자에서 **미니** 코스피200 선물을 거래할 수 있는지는 확인하지 못했습니다.
> 종목코드 조회가 실패하면 일반 코스피200 선물 코드로 시험해 보세요 (거래승수가 25만원으로 다르므로
> 손익 표시는 맞지 않습니다).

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

## 한국투자증권으로 실행하기 (`BROKER=kis`)
```bash
pip install -r requirements.txt
cp .env.example .env   # BROKER=kis, 앱키/시크릿/계좌/종목코드 입력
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

기본값은 **모의투자(`PAPER=true`) + 주문 생략(`DRY_RUN=true`)** 입니다.
로그로 동작을 확인한 뒤 `DRY_RUN=false`(모의 실주문) → 충분히 검증 후 `PAPER=false`(실전) 순서로 바꾸세요.

## 구성
```
bot.py                       실행 진입점, 장중 루프·리스크 규칙
kis_mini_futures/kiwoom.py   키움 OpenAPI+ (로그인, opt50001 시세, opt50030 일봉, opw20007 잔고, SendOrderFO 주문)
kis_mini_futures/client.py   KIS REST (토큰 캐시, 시세, 일봉, 잔고, 주문)
kis_mini_futures/contract.py 상품 명세, 손익, 만기일 계산
kis_mini_futures/strategy.py MA 교차 신호, 주문 수량 계산
kis_mini_futures/config.py   .env 설정
```

## 주의
- 키움 TR 이름·필드명(`opt50001`, `opt50030`, `opw20007`, `SendOrderFO`)은 KOA Studio 에서 한 번 확인하세요.
  Linux 환경에서 작성되어 실제 키움 OCX 로는 실행해 보지 못했습니다.
- 키움 조회 TR은 초당 5회 제한이 있어 요청 간격을 0.25초로 둡니다 (`POLL_SECONDS` 는 60초 이상 권장).
- TR ID·응답 필드는 KIS가 바꿀 수 있습니다. 실전 전 포털 문서와 대조하고 모의투자에서 먼저 확인하세요.
  (주문 `TTTO1101U`/`VTTO1101U`, 잔고 `CTFO6118R`/`VTFO6118R`, 시세 `FHMIF10000000`, 일봉 `FHKIF03020100`)
- 야간(KRX 야간파생) 주문은 지원하지 않습니다.
- 선물은 레버리지 상품으로 원금 이상 손실이 날 수 있습니다. 이 코드는 예시이며 수익을 보장하지 않습니다.
