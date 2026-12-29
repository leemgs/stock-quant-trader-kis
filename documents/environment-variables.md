# 💡 환경 변수 설정 상세 (.env)

본 시스템은 보안 및 유연성을 위해 모든 설정을 `.env` 파일의 환경 변수로 관리합니다. 각 변수의 역할과 권장 세팅은 아래와 같습니다.

| 환경변수명 | 필수여부 | 기본값 | 설명 | 기타 |
| :--- | :---: | :---: | :--- | :--- |
| **`KIS_APP_KEY`** | **필수** | - | 한국투자증권 Open API App Key | 실전/모의투자에 맞는 키 입력 필요 |
| **`KIS_APP_SECRET`** | **필수** | - | 한국투자증권 Open API App Secret | 실전/모의투자에 맞는 키 입력 필요 |
| **`KIS_ACCOUNT_NO`** | **필수** | - | 종합계좌번호 (8자리 숫자) | 예: `73334504` |
| **`KIS_ACCOUNT_SUFFIX`** | **필수** | `01` | 계좌 상품코드 (2자리 숫자) | 일반 주식위탁 계좌는 보통 `01` |
| **`KIS_VIRTUAL_TRADING`** | **필수** | `true` | 모의투자 여부 (`true`: 모의 / `false`: 실전) | 실계좌 거래 시 반드시 `false` 설정 |
| **`INVESTMENT_BUDGET`** | **필수** | `10000` | 최초 투자 자본금 (원) | 봇이 거래를 시작할 최초 원금이자 대시보드의 '운영 원금' |
| **`INVESTMENT_PERIOD_MONTH`** | 선택 | `1` | 수익 도전 기간 (개월) | 대시보드 '수익 도전 현황' 제목에 표시 |
| **`INVESTMENT_INCOME_GOAL`** | 선택 | `100000` | 목표 **수익금** (원) | 목표 자산 = `INVESTMENT_BUDGET + INVESTMENT_INCOME_GOAL`. 대시보드 진행률 = (현재 총자산 − 운영 원금) ÷ 목표 수익금 |
| **`MAX_TRADING_LIMIT`** | **필수** | `100000` | 최대 매매 한도 금액 (원) | 보유 중인 포지션의 매수 원금 합계가 이 금액을 넘지 못한다. **1주 가격보다 작게 설정하면 어떤 종목도 매수할 수 없으므로**, 유니버스 최저가 종목의 1주 가격 이상으로 설정해야 한다 |
| **`UNIVERSE`** | **필수** | `005930,000660,...` | 한국 주식 감시 대상 종목 코드 리스트 | 쉼표(`,`)로 구분한 **6자리 국내 종목코드**(ETF/ETN 포함). `.KS`·`.KQ` 같은 야후 접미사는 붙이지 않는다. 종목 수에 비례해 스캔 1회 소요 시간이 늘어난다(종목당 최소 `KIS_MIN_REQUEST_INTERVAL`초) |
| **`US_UNIVERSE`** | 선택 | `AAPL.US,MSFT.US,...` | 미국 주식 감시 대상 종목 코드 리스트 | ⚠️ **현재 활성 전략(Extreme Growth)에서는 사용되지 않는다.** 시세·주문 경로가 국내 전용(`uapi/domestic-stock/...`)이라 해외 종목은 조회·주문이 불가능하다 |
| **`K_VALUE`** | 필수 | `0.4` | 변동성 돌파 전략의 $K$값 범위 (0 ~ 1) | 값이 낮을수록 돌파에 민감하게 반응 |
| **`STOP_LOSS`** | 필수 | `0.015` | 손절 비율 (단위: 1 = 100%) | `0.015`는 -1.5% 발생 시 손절 청산 |
| **`TAKE_PROFIT`** | 필수 | `0.03` | 익절 비율 (단위: 1 = 100%) | `0.03`은 +3.0% 발생 시 익절 청산 |
| **`MAX_STOCKS`** | 필수 | `1` | 최대 동시 보유 주식 종목 수 | 이 수에 도달하면 신규 매수 스캔 자체를 중단한다 (보유 포지션 감시·청산은 계속 동작) |
| **`SLACK_BOT_TOKEN`** | 선택 | - | 실시간 매매 알림용 Slack Bot Token | `xoxb-`로 시작하는 토큰 |
| **`SLACK_CHANNEL_ID`** | 선택 | - | 슬랙 알림을 전송할 채널 ID | 슬랙 채널 상세정보에서 확인 가능 |
| **`GEMINI_API_KEY`** | 선택 | - | AI 매매 복기 및 시장 분석용 Google Gemini API Key | 미등록 시 대시보드 AI 분석 기능 비활성화 |
| **`EXTREME_GROWTH_ENABLE`** | 필수 | `true` | 초강력 성장 모드(Extreme Growth) 활성화 여부 | `true` 설정 시 전용 스캘핑 엔진 가동 |
| **`EXTREME_GROWTH_USE_MARGIN`** | 필수 | `true` | 미수/신용 레버리지 사용 여부 | 자본 대비 고수익(미수 베팅)을 노릴 때 사용 |
| **`EXTREME_GROWTH_SMART_ORDER`** | 필수 | `true` | 스마트 지정가 주문(Maker) 라우팅 적용 여부 | 시장가 슬리피지 방지 및 Maker 수수료 혜택 적용 |
| **`EXTREME_GROWTH_MICRO_SCALPING`** | 필수 | `3` | 마이크로 틱 스캘핑 호가창 조건 기준 (틱수) | 돌파 매수를 유발할 호가 깊이 기준 |
| **`EXTREME_GROWTH_LIMIT_UP`** | 선택 | `false` | 상한가 잔량이 두터운 경우 당일 매도 예외(오버나잇) 여부 | 단타 전략에서는 `false`. `EXTREME_GROWTH_FORCE_DAILY_LIQUIDATION=true`면 이 값과 무관하게 오버나잇하지 않음 (현재 코드상 미호출) |
| **`EXTREME_GROWTH_KELLY`** | 필수 | `true` | 켈리 공식을 통한 승률/손익비 기반 동적 비중 조절 여부 | 자금 관리 엔진 활성화 |
| **`EXTREME_GROWTH_BREAKOUT_THRESHOLD`** | 필수 | `0.015` | 스마트 모멘텀 시가 대비 상승률 임계값 | 예: `0.015` (1.5% 상승 시 돌파 신호 확인 시작) |
| **`EXTREME_GROWTH_MOMENTUM_TICKS`** | 필수 | `3` | 스마트 모멘텀 연속 상승 틱 수 조건 | 가격 이력이 연속으로 N번 올라야 매수 확정 |
| **`EXTREME_GROWTH_TRAILING_STOP`** | 필수 | `0.015` | 트레일링 스탑 비율 | 예: `0.015` (보유 후 최고점 대비 1.5% 하락 시 매도 청산) |
| **`MARKET_REGIME_FILTER_ENABLE`** | 선택 | `true` | 시장 국면 필터 사용 여부 | `true` 시 한·미 시장이 상승세가 아니면 신규 매수 중단 (보유 청산은 정상 동작) |
| **`MARKET_REGIME_INDICES`** | 선택 | `^KS11,^KQ11,^GSPC,^IXIC` | 국면 판단용 감시 지수 (야후 심볼) | 한국 코스피·코스닥 + 미국 S&P500·나스닥. 심볼은 국가별로 자동 분류됨 (`^DJI`, `^RUT`도 미국으로 인식) |
| **`MARKET_REGIME_MA_WINDOW`** | 선택 | `20` | 추세 판정용 이동평균 기간(일) | 지수 현재가가 이 이평선 아래면 BEAR로 간주 |
| **`MARKET_REGIME_CRASH_THRESHOLD`** | 선택 | `0.015` | 당일 급락 판정 임계값 | `0.015` = 지수가 당일 -1.5% 이하로 급락하면 이평선 위여도 BEAR |
| **`MARKET_REGIME_CACHE_TTL`** | 선택 | `300` | 국면 판정 결과 캐시(초) | 지수 조회 부하 및 rate limit 완화용 |
| **`MARKET_REGIME_AGGREGATION`** | 선택 | `any` | (구버전 호환) 다중 지수 종합 방식 | `MARKET_REGIME_COUNTRY_POLICY`가 비어 있을 때만 승계됨 |
| **`MARKET_REGIME_COUNTRY_POLICY`** | 선택 | `any` | 국가 간 종합 방식 | `any`: 한·미 중 한 나라라도 하락이면 매수 차단(자본 보존 우선) / `all`: 양국 모두 하락일 때만 차단 |
| **`MARKET_REGIME_ENTRY_MODE`** | 선택 | `bull_only` | 신규 매수 진입 조건 | `bull_only`: 양국 모두 상승세(BULL)일 때만 매수 / `not_bear`: 하락 국면만 아니면 중립장에서도 매수 |
| **`EXTREME_GROWTH_FORCE_DAILY_LIQUIDATION`** | 선택 | `true` | 장 마감 시 전량 청산(단타 원칙) | `true`면 손익과 무관하게 당일 전량 청산해 오버나잇 갭 리스크 제거. `false`면 수익 포지션만 청산하고 손실 포지션은 익일로 넘김 |
| **`EXTREME_GROWTH_BUY_START_TIME`** | 선택 | `10:00:00` | 신규 매수 진입 시작 시각 | 고도화 기본값. 장초반 1시간(장초반 휩쏘·가짜 돌파)은 진입하지 않는다 |
| **`EXTREME_GROWTH_BUY_END_TIME`** | 선택 | `14:00:00` | 신규 매수 진입 마감 시각 | 장 마감(15:15) 전 청산할 여유를 남기기 위해 이 시각 이후 신규 진입을 중단한다 |
| **`EXTREME_GROWTH_ENHANCED_ENABLE`** | 선택 | `true` | 고도화(Enhanced) 로직 사용 여부 | `false`면 기존 고정 손익절·기존 사이징·총손익 기록으로 되돌아간다 |
| **`EXTREME_GROWTH_COMMISSION_RATE`** | 선택 | `0.00015` | 위탁 수수료율(매수·매도 각각) | 비용 인식 손익·손익분기 계산에 사용 |
| **`EXTREME_GROWTH_SELL_TAX_RATE`** | 선택 | `0.0020` | 매도 증권거래세율 | 2026 국내 주식: KOSPI 0.05%+농특세 0.15% / KOSDAQ 0.20% |
| **`EXTREME_GROWTH_SLIPPAGE_RATE`** | 선택 | `0.0010` | 편도 슬리피지 가정(보수적) | 시장가 주문 체결 오차 보수 가정 |
| **`EXTREME_GROWTH_ATR_STOP_MULT`** | 선택 | `0.45` | ATR 동적 손절 배수 | 손절폭 = clamp(배수 × 일봉 ATR14%, 최소손절, 최대손절) |
| **`EXTREME_GROWTH_MIN_STOP_LOSS`** | 선택 | `0.008` | ATR 손절 최소폭 | 저변동성 종목의 손절이 너무 좁아지지 않게 함 |
| **`EXTREME_GROWTH_MAX_STOP_LOSS`** | 선택 | `0.03` | ATR 손절 최대폭 | 고변동성 종목의 손절 상한 |
| **`EXTREME_GROWTH_RISK_REWARD_RATIO`** | 선택 | `1.5` | 손익비(=목표폭/손절폭) | 목표폭 = max(손익비×손절폭, 왕복비용+최소순마진), 상한 `TAKE_PROFIT` |
| **`EXTREME_GROWTH_MIN_NET_MARGIN`** | 선택 | `0.005` | 목표 익절의 최소 순마진 | 비용 차감 후 최소 이 정도는 남는 가격을 목표로 한다 |
| **`EXTREME_GROWTH_TRAIL_ACTIVATION_ATR_MULT`** | 선택 | `0.5` | 트레일링 활성화 배수(ATR%) | 고점이 진입가 대비 이 비율만큼 상승하면 트레일링 가동 (1~3% 클램프) |
| **`EXTREME_GROWTH_TRAIL_ATR_MULT`** | 선택 | `0.25` | 트레일링 거리 배수(ATR%) | 고점 대비 이 비율 하락 시 청산 (0.6~2% 클램프), 기준선은 본전 이상 유지 |
| **`EXTREME_GROWTH_BREAKEVEN_AFTER_R`** | 선택 | `1.0` | 본전 스탑 전환 R배수 | +1R 도달 시 손절선을 비용 회수 가격으로 상향 |
| **`EXTREME_GROWTH_TIME_STOP_MINUTES`** | 선택 | `180` | 시간 손절(최대 보유 분) | 경과 시 순수익률이 1%(`TIMEOUT_PROFIT_THRESHOLD`) 미만이면 횡보로 보고 청산. 0이면 비활성 |
| **`EXTREME_GROWTH_MIN_VWAP_EXTENSION`** | 선택 | `0.008` | VWAP 최소 괴리 | VWAP 바로 위(+0.8% 미만)의 힘없는 돌파를 배제 |
| **`EXTREME_GROWTH_MAX_VWAP_EXTENSION`** | 선택 | `0.025` | VWAP 최대 괴리 | VWAP 대비 +2.5% 초과 과확장 추격 배제 |
| **`EXTREME_GROWTH_MIN_VOLUME_SURGE`** | 선택 | `0.8` | 최소 거래량 급증비 | 직전 완성 5분봉 거래량 / 이전 봉 평균 (거래량 없는 돌파 배제) |
| **`EXTREME_GROWTH_MAX_VOLUME_SURGE`** | 선택 | `1.5` | 최대 거래량 급증비 | 과도한 거래량 폭증(클라이맥스) 추격 배제 |
| **`EXTREME_GROWTH_MAX_DAY_RETURN`** | 선택 | `0.05` | 전일 종가 대비 당일 상승률 상한 | 이미 당일 +5% 이상 오른 종목 추격 금지 |
| **`EXTREME_GROWTH_MIN_BAR_CLOSE_POSITION`** | 선택 | `0.8` | 직전 5분봉 종가 위치 하한 | 봉 내 상단 20% 이상에서 마감(윗꼬리 약한 봉 배제) |
| **`EXTREME_GROWTH_STOCK_TREND_MA_WINDOW`** | 선택 | `20` | 종목 일봉 추세 이평 기간 | 일봉 종가가 이 기간 이동평균 위일 때만 진입(0이면 비활성) |
| **`EXTREME_GROWTH_MAX_CONSECUTIVE_LOSSES`** | 선택 | `2` | 연속손실 서킷브레이커 | 연속 N회 순손실이면 당일 신규 진입 중단 |
| **`EXTREME_GROWTH_DAILY_LOSS_LIMIT`** | 선택 | `0.03` | 일일 최대 손실 한도 | 당일 시작 자본 대비 실현 순손실이 이 비율을 넘으면 당일 신규 진입 중단 |
| **`EXTREME_GROWTH_MAX_TRADES_PER_DAY`** | 선택 | `3` | 일일 최대 거래횟수 | 초과 시 당일 신규 진입 중단 |
| **`EXTREME_GROWTH_LOSS_COOLDOWN_MINUTES`** | 선택 | `60` | 일반 손실 쿨다운(분) | 손실 청산 후 해당 종목 재진입 금지 시간 |
| **`EXTREME_GROWTH_STOP_LOSS_COOLDOWN_MINUTES`** | 선택 | `1440` | 손절 쿨다운(분, 기본 24시간) | 손절·트레일링 청산 직후 동일 종목 뇌동 재진입 방지 |
| **`EXTREME_GROWTH_VOLATILITY_TARGET_ATR`** | 선택 | `0.03` | 변동성 역가중 목표 ATR | 포지션 배율 = clamp(목표ATR / 종목ATR%, 하한, 1.0). 0이면 비활성 |
| **`EXTREME_GROWTH_VOLATILITY_SCALE_FLOOR`** | 선택 | `0.35` | 변동성 배율 하한 | 아무리 변동성이 커도 이 비율 밑으로는 줄이지 않는다(최소 1주는 유지) |
| **`EXTREME_GROWTH_REGIME_NEUTRAL_SCALE`** | 선택 | `0.5` | 중립장 비중 배율 | `MARKET_REGIME_ENTRY_MODE=not_bear`일 때 NEUTRAL 국가가 있으면 이 배율로 축소 진입 |
| **`DASHBOARD_ACCESS_CODE_SHA256`** | 선택(외부 공개 시 권장) | - | 대시보드 접속 코드의 SHA-256 해시 | `echo -n '내코드' \| sha256sum` 결과의 64자리. 설정하면 계좌 정보가 나오기 전에 접속 코드를 묻는다 |
| **`DASHBOARD_ACCESS_CODE`** | 선택 | - | 대시보드 접속 코드 평문 | 해시 값이 없을 때만 사용. 둘 다 비우면 게이트 꺼짐 |
| **`DASHBOARD_ALLOW_LIVE_RESET`** | 선택 | `false` | 대시보드 '실전 손익 초기화'(실거래 DB 삭제) 허용 | 켜도 삭제 전에 `data/backup/`에 백업한다 |
| **`BOT_WATCHDOG_TIMEOUT`** | 선택 | `600` | 메인 루프 멈춤 감지 시간(초) | 넘기면 봇이 스스로 종료하고 Docker restart 정책으로 재시작. `0`이면 끔 |
| **`KIS_TOKEN_TIMEOUT`** | 선택 | `10` | KIS 접근토큰 발급 요청 타임아웃(초) | |
| **`RISK_STATE_FILE`** | 선택 | `data/risk_state_{mock\|real}.json` | 리스크 상태 저장 파일 | 일일 손실·연속 손실 정지·손절 쿨다운·당일 거래 종목을 저장해 재시작 후에도 유지 |

*참고: 전략 설정, 대상 종목, 미국 주식 유니버스 및 투자 금액 등 모든 설정은 `.env` 파일에서 수정합니다.*
