# 💡 환경 변수 설정 상세 (.env)

본 시스템은 보안 및 유연성을 위해 모든 설정을 `.env` 파일의 환경 변수로 관리합니다. 각 변수의 역할과 권장 세팅은 아래와 같습니다.

| 환경변수명 | 필수여부 | 기본값 | 설명 | 기타 |
| :--- | :---: | :---: | :--- | :--- |
| **`KIS_APP_KEY`** | **필수** | - | 한국투자증권 Open API App Key | 실전/모의투자에 맞는 키 입력 필요 |
| **`KIS_APP_SECRET`** | **필수** | - | 한국투자증권 Open API App Secret | 실전/모의투자에 맞는 키 입력 필요 |
| **`KIS_ACCOUNT_NO`** | **필수** | - | 종합계좌번호 (8자리 숫자) | 예: `73334504` |
| **`KIS_ACCOUNT_SUFFIX`** | **필수** | `01` | 계좌 상품코드 (2자리 숫자) | 일반 주식위탁 계좌는 보통 `01` |
| **`KIS_VIRTUAL_TRADING`** | **필수** | `true` | 모의투자 여부 (`true`: 모의 / `false`: 실전) | 실계좌 거래 시 반드시 `false` 설정 |
| **`INVESTMENT_BUDGET`** | **필수** | `10000` | 최초 투자 자본금 (원) | 봇이 거래를 시작할 최초 원금 |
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

*참고: 전략 설정, 대상 종목, 미국 주식 유니버스 및 투자 금액 등 모든 설정은 `.env` 파일에서 수정합니다.*
