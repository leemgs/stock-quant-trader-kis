<p align="center">
  <img src="assets/repo-logo.svg" alt="stock-quant-trader-kis logo" width="100%">
</p>

# KIS-based Stock Quant Trader (Korea Investment KIS API 🚀)

> 🎯 **목표: "지정한 금액으로 지정한 기간 동안 운영 후, 지정한 금액의 수익을 실현하기 위한 시스템입니다."**
>
> **한국투자증권 KIS API 기반 크로스플랫폼(Ubuntu/Windows/macOS) 자동매매 프레임워크**
>
> 🌐 **개인 바로가기 페이지**: [docs/index.html](docs/index.html) — 운영 중인 대시보드로 가는 링크 한 장짜리 페이지입니다. (시장 국면 데이터는 `docs/data/market_regime.json`에 계속 자동 갱신됩니다)

---

## 🧩 한눈에 보기

**`.env` 파일 하나로 설정**하고 봇을 켜면, 매매 엔진이 KIS API로 시세를 감시·주문하고, 그 기록을 대시보드로 실시간 확인하는 구조입니다.

```mermaid
flowchart LR
    subgraph EXT["🌐 외부 서비스"]
        KIS["🏦 한국투자증권<br/>KIS Open API"]
        SLACK["💬 Slack<br/>(선택: 매매 알림)"]
        GEM["🤖 Google Gemini<br/>(선택: AI 뉴스/복기 분석)"]
    end

    subgraph BOT["stock-quant-trader-kis"]
        direction LR
        ENV["⚙️ .env<br/><b>설정</b><br/>계좌·유니버스·전략 파라미터"]
        M["🚀 main.py<br/><b>자동매매 엔진</b><br/>전략 판정·리스크 관리"]
        DB["🗂️ SQLite DB<br/><b>거래 기록</b><br/>data/"]
        D["📊 dashboard<br/><b>실시간 모니터링</b><br/>Streamlit (:8501)"]
        ENV --> M
        M -->|"체결 기록 (실제 체결만)"| DB
        DB -->|거래 내역·손익| D
    end

    KIS <-->|"시세 조회 · 주문/체결"| M
    KIS -->|예수금·잔고 조회| D
    M -.->|매매 알림| SLACK
    GEM -.->|호재/악재 점수| M

    style M fill:#dbeafe,stroke:#3b82f6,color:#1e3a8a
    style DB fill:#fef3c7,stroke:#f59e0b,color:#78350f
    style D fill:#dcfce7,stroke:#22c55e,color:#14532d
```

| 구성 요소 | 역할 | 한 줄 설명 |
|---|---|---|
| [`main.py`](./main.py) | 🚀 **진입점** | `.env` 설정을 읽어 매매 봇 전체를 가동 |
| [`src/strategies/`](./src/strategies) | 📈 **전략 엔진** | 변동성 돌파 + 스마트 모멘텀(Extreme Growth) 진입/청산 판정 |
| [`src/broker/`](./src/broker) | 🏦 **KIS 연동** | REST 시세 조회·주문 집행, 호출 간격 스로틀링(rate limit 보호) |
| [`src/monitor/dashboard.py`](./src/monitor/dashboard.py) | 📊 **대시보드** | 자산·손익·시스템 로그를 웹으로 실시간 시각화 |
| [`src/analytics/`](./src/analytics), [`src/backtester/`](./src/backtester) | 🧪 **분석/백테스트** | 성과 리포트, 슬리피지 분석, 유전 알고리즘 파라미터 최적화 |
| `data/` | 🗂️ **런타임 데이터** | 거래 기록 SQLite DB, 잔고 캐시 (git 미추적) |
| [`.env`](./.env.sample) | ⚙️ **설정** | 계좌·API 키·감시 종목·손절/익절 등 모든 운영 설정 |

---

## 📈 기본 매매 전략 (Base Strategy)

**한국·미국 시장이 함께 상승세일 때만 진입하고, 당일 안에 전량 청산하는 단타 전략**입니다.
시장 국면 필터가 신규 매수의 1차 관문 역할을 하며, 보유 포지션의 익절·손절·청산은
국면과 무관하게 항상 동작합니다.

### 1) 시장 국면 판정

지수별로 3단계 상태를 매기고, 이를 국가 단위로 종합합니다.

| 상태 | 판정 기준 |
|---|---|
| 🔴 **BEAR** | 현재가가 20일 이동평균선 아래 **또는** 당일 −1.5% 이하 급락 |
| 🟢 **BULL** | 현재가가 20일 이동평균선 이상 **그리고** 당일 등락률 ≥ 0 |
| ⚪ **NEUTRAL** | 그 외 (추세선 위이나 당일 소폭 약세) |

- **국가 종합**: 그 나라 지수 중 하나라도 BEAR면 BEAR, 전부 BULL이면 BULL (보수적)
- **감시 지수**: 🇰🇷 KOSPI·KOSDAQ / 🇺🇸 S&P500·NASDAQ

### 2) 신규 매수 게이트

| 한국 | 미국 | 신규 매수 |
|---|---|---|
| 🟢 BULL | 🟢 BULL | ✅ 허용 |
| 🟢 BULL | ⚪/🔴 | 🚫 차단 |
| ⚪/🔴 | 🟢 BULL | 🚫 차단 |
| 🔴 BEAR | 🔴 BEAR | 🚫 차단 |

기본값은 **한 나라라도 상승세가 아니면 차단**입니다 (자본 보존 우선).
지수 조회가 모두 실패하면 매매를 전면 중단하지 않고 직전 정상 판정을 재사용하며,
그마저 없으면 통과시킵니다(fail-open).

### 3) 청산 — 당일 전량 (단타 원칙)

장 마감(15:15) 시 **손익과 무관하게 전 포지션을 청산**하여 오버나잇 갭하락 위험을 없앱니다.
장중에는 아래 고도화 청산 규칙(기본 활성)이 동작합니다.

### 4) 자금·보유 한도

진입이 허용돼도 주문 수량은 세 겹의 한도를 모두 통과해야 합니다.

| 한도 | 의미 |
|---|---|
| `MAX_TRADING_LIMIT` | 보유 포지션 매수 원금 합계의 상한. 잔여 한도가 1주 값에 못 미치면 매수하지 않음 |
| 실제 예수금 | 한도가 남아도 현금이 없으면 매수 불가 |
| 증거금 안전 마진 | KIS 실전 시장가 주문은 상한가(+30%) 기준 심사 → 현재가의 1.35배 여유 필요 |

`MAX_STOCKS`에 도달하면 신규 매수 스캔 자체를 건너뜁니다.

> ⚠️ `MAX_TRADING_LIMIT`을 유니버스 최저가 종목의 1주 가격보다 작게 두면
> **어떤 종목도 매수할 수 없습니다.** 이 경우 로그에 필요 금액이 경고로 남습니다.

### 5) 단기 승률·수익률 고도화 (Enhanced — 기본 활성)

기존 스마트 모멘텀 신호는 그대로 두고, **진입 품질 필터 · 비용 인식 청산 · 리스크 가드**를
2차 관문으로 추가했습니다. `EXTREME_GROWTH_ENHANCED_ENABLE=false`로 끌 수 있습니다.

**① 진입 품질 필터 (기존 3중 조건 통과 후 추가)**

| 조건 | 기본값 | 이유 |
|---|---|---|
| 진입 시간창 `10:00~14:00` | `BUY_START_TIME` / `BUY_END_TIME` | 장초반 45분 휩쏘 회피, 장 마감 전 청산 여유 확보 |
| VWAP 괴리 밴드 | +0.8% ~ +2.5% | VWAP 위 매수 우위 확인, 너무 붙거나 과확장된 추격 배제 |
| 거래량 급증 밴드 | 0.8 ~ 1.5배 | 거래량 없는 돌파와 클라이맥스 폭증을 모두 배제 |
| 전일 대비 상승률 상한 | +5% | 이미 급등한 종목 추격 방지 |
| 직전 5분봉 종가 위치 | 상단 20% 이상 | 윗꼬리 달린 약한 마감 배제 |
| 종목 일봉 20일선 | 가격 ≥ MA20 | 하락 추세 종목의 반등 배제 |

**② 비용 인식 청산 (ATR 동적·트레일링·시간 손절)**

- **거래비용 모델**: 수수료 0.015%×2 + 매도 거래세 0.20% + 슬리피지 0.10%×2 (왕복 ≈ 0.43%)
- **ATR 동적 손절**: `clamp(0.45 × 일봉 ATR14%, 0.8%, 3.0%)` — 변동성 큰 종목은 넓게, 작은 종목은 좁게
- **비용 인식 목표 익절**: `max(1.5 × 손절폭, 왕복비용 + 0.5%)`, 상한 `TAKE_PROFIT`(기본 5%)
- **본전 스탑**: +1R 도달 시 손절선을 비용 회수 가격으로 상향
- **ATR 연동 트레일링**: 활성화 0.5×ATR%, 거리 0.25×ATR% (클램프), 본전 이상 유지
- **시간 손절**: 180분 경과 시 순수익 1% 미만이면 횡보로 보고 청산
- **순손익 기록**: DB·승률·켈리 피드백 모두 비용 차감 순손익 기준(기존 총손익 → 순손익)

**③ 리스크·자본 관리**

- **손절 쿨다운**: 손절/트레일링 청산 종목 24시간 재진입 금지(일반 손실 60분)
- **연속손실 서킷브레이커**: 2회 연속 순손실 → 당일 신규 진입 중단
- **일일 손실 한도**: 당일 시작 자본 대비 −3% → 당일 신규 진입 중단
- **일일 거래 한도**: 최대 3회
- **변동성 역가중 사이징**: `clamp(목표 ATR 3% / 종목 ATR%, 0.35, 1.0)`
- **국면별 동적 비중**: `not_bear` 모드에서 중립장은 50% 비중

**백테스트 검증 요약** (야후 5분봉 60거래일, 2026-09-22~12-18, 39종목, 비용 차감 후 — 상세는
[`documents/strategy-enhancement-report.md`](./documents/strategy-enhancement-report.md)):

| 지표 | 기존(Baseline) | 고도화(Enhanced) |
|---|---:|---:|
| 거래 횟수 | 157 | 27 |
| 승률 | 40.1% | 55.6% |
| 손익비(Payoff) | 0.63 | 1.48 |
| Profit Factor | 0.42 | 1.85 |
| 최대 낙폭(MDD) | 14.10% | 0.44% |
| 순수익률(비용 차감) | −13.93% | +1.20% |

> ⓘ 시장국면 하드게이트를 뺀 전체 신호 비교입니다. 기본값(`bull_only`+`any`)에서는
> 60거래일 중 3일만 통과해 표본이 너무 작습니다. 검증은 과거 데이터 백테스트이며 미래 수익을 보장하지 않습니다.

### 6) 관련 설정 (`.env`)

| 변수 | 기본값 | 설명 |
|---|---|---|
| `MARKET_REGIME_INDICES` | `^KS11,^KQ11,^GSPC,^IXIC` | 감시할 한·미 대표 지수 |
| `MARKET_REGIME_COUNTRY_POLICY` | `any` | `any`: 한 나라라도 하락이면 차단 / `all`: 양국 모두 하락일 때만 차단 |
| `MARKET_REGIME_ENTRY_MODE` | `bull_only` | `bull_only`: 양국 상승세일 때만 매수 / `not_bear`: 하락만 아니면 매수(중립장은 50% 비중) |
| `MARKET_REGIME_MA_WINDOW` | `20` | 추세 판정용 이동평균 기간(일) |
| `MARKET_REGIME_CRASH_THRESHOLD` | `0.015` | 당일 급락 판정 임계값 |
| `EXTREME_GROWTH_ENHANCED_ENABLE` | `true` | 고도화 로직 사용 여부 |
| `EXTREME_GROWTH_BUY_START_TIME` | `10:00:00` | 신규 매수 시작 시각 |
| `EXTREME_GROWTH_BUY_END_TIME` | `14:00:00` | 신규 매수 마감 시각 |
| `EXTREME_GROWTH_FORCE_DAILY_LIQUIDATION` | `true` | 장 마감 전량 청산(단타). `false`면 손실 포지션 오버나잇 |

> 전체 고도화 환경변수(ATR·트레일링·진입품질·리스크가드)는 [`documents/environment-variables.md`](./documents/environment-variables.md)를 참고하세요.
> 💡 `bull_only` + `any`는 가장 보수적인 조합이라 매매 기회가 눈에 띄게 줄어듭니다.
> 진입 빈도를 늘리려면 `MARKET_REGIME_ENTRY_MODE=not_bear`로 중립장 진입을 허용하세요(중립장은 자동으로 50% 비중).

---

## 📊 실시간 대시보드 (Web UI)

`src/monitor/dashboard.py` (Streamlit, 기본 포트 `8501`)가 자동매매 봇과 **같은 판정 모듈**을 공유해
자산·손익·보유 포지션·시장 상태를 보여 줍니다.

- **시장 상태 정확화** (`src/core/market_session.py`)
  - 한국(KRX): KST 기준 **요일(주말) + KRX 휴장일**을 모두 확인해 `08:50~15:35` 봇 가동 시간과 일치시킴
  - 미국(NYSE): **미국 동부 서머타임(EDT/EST)을 자동 적용**하고 NYSE 휴장일을 미국 현지 날짜 기준으로 판정
  - 거래 시간 안내 제목 예: `⏰ 2026-12-19 13:33 (토) · 한국: 주말 휴장 · 미국: 장외 ℹ️`
- **Goal Progress 기준 통일**
  - 목표 자산 = `INVESTMENT_BUDGET`(운영 원금) + `INVESTMENT_INCOME_GOAL`(목표 수익금)
  - 진행률 = `(현재 총자산 − 운영 원금) ÷ 목표 수익금 × 100` — 상단 KPI와 `🎯 수익 도전 현황` 진행 바가
    같은 계산식(`compute_goal_progress`)을 사용합니다.
  - 예: 원금 90,000원 · 목표 수익 100,000원 · 현재 총자산 107,215원 → 목표 자산 190,000원, 진행률 **17.2%**
- **현재 보유 포지션 카드** (`🎯 수익 도전 현황` → `📦 현재 보유 포지션`)
  - 종목명/코드 · 수량 · 평단가 · 현재가 · 평가손익 · 평가금액 · 목표가 · 손절가를 카드로 표시
  - 봇이 잔고 동기화 시 `data/balance_cache.json`에 `positions`를 함께 기록하며, 대시보드는 캐시가
    오래되면 KIS 잔고를 직접 조회해 채웁니다.
- **로그·시장국면 개선**
  - 장외 대기 로그는 같은 날 같은 사유(주말/공휴일/장외)로 **한 번만** 기록합니다.
  - 시장 국면은 1시간 캐시 + GitHub Actions 갱신 JSON 폴백을 사용하고, 기준 시각·200일선 값을 표시합니다.
- **모바일 최적화**
  - `768px` 이하에서 KPI 카드 2열 · 히어로 배너 축소 · 버튼/라디오/슬라이더 **터치 영역 44px 이상**
  - 보유 포지션은 카드형으로 전환, 시장 국면 표는 가로 스크롤 래퍼로 가독성 유지
  - 모바일에서는 사이드바가 접힌 상태로 시작(`initial_sidebar_state="auto"`)하며, 화면을 터치·조작하는
    동안에는 자동 새로고침을 미룹니다.

---

## 📚 문서 (Documentation)

README를 간결하게 유지하기 위해 상세 내용은 [`documents/`](./documents) 폴더로 분리했습니다.

| 문서 | 내용 |
| :--- | :--- |
| 🛠️ [설치 및 실행 가이드](./documents/installation-and-run.md) | 설치 · `.env` 세팅 · 실행 옵션(Python/Docker/systemd) · 대시보드 · 문제 해결 |
| ☁️ [**무료 Open Cloud VM 운영 가이드**](./documents/free-oracle-cloud-vm.md) | **Oracle Cloud Always-Free 등 무료 VM에서 24시간 상시 운영하기** |
| 💡 [환경 변수 상세 (.env)](./documents/environment-variables.md) | 모든 환경 변수의 역할 · 기본값 · 권장 세팅 표 |
| 🏗️ [시스템 아키텍처 & 동작 원리](./documents/architecture.md) | 증권사 비교 · 아키텍처/동작 흐름 다이어그램 · 핵심 모듈 · 탑재 전략 |
| 📖 [자동매매 운영 가이드](./documents/operation-guide.md) | 매매 시간 · 전략 변경 · 모니터링 · 실전 전환 주의 · 리포트 샘플 |
| 🚀 [고수익 달성 로드맵](./documents/high-profit-roadmap.md) | 소액 고수익 도전 전략 · 추천 `.env` 세팅 (고위험) |
| 📚 [참고문헌](./documents/references.md) | 공식 리소스 · 연구 논문 · 실무 사이트 |

---

## ⚡ 빠른 시작 (Quick Start)

```bash
# 1) 코드 내려받기 & 의존성 설치
git clone https://github.com/leemgs/stock-quant-trader-kis.git
cd stock-quant-trader-kis
pip install -r requirements.txt

# 2) 설정 파일 준비 (KIS 앱키/시크릿/계좌번호 입력)
cp .env.sample .env
nano .env

# 3) 실행
python3 main.py

# 4) (선택) 실시간 대시보드
streamlit run src/monitor/dashboard.py   # http://localhost:8501
```

- 처음이라면 **반드시 모의투자**(`KIS_VIRTUAL_TRADING=true`)로 검증하세요.
- 상세 설치·실행 옵션은 👉 [설치 및 실행 가이드](./documents/installation-and-run.md)
- 개인 PC 대신 **무료 클라우드에서 24시간 운영**하려면 👉 [무료 Open Cloud VM 가이드](./documents/free-oracle-cloud-vm.md)
- KIS API 키 발급: [한국투자증권 KIS Developers](https://apiportal.koreainvestment.com/)

---

## 🌌 프로젝트 명칭 및 철학 (Naming & Philosophy)

**Stock Quant Trader 🚀** 는 특정 증권사에 종속되지 않고, 리눅스(Ubuntu) 환경에서도 중단 없이 돌아가는 견고한 퀀트 시스템을 지향합니다.

- **Cross-Platform**: Windows에 갇혀있던 자동매매를 리눅스/클라우드 환경으로 확장합니다.
- **REST + WebSocket**: 현대적인 API 방식을 통해 안정적이고 빠른 데이터 수신과 주문 집행을 실현합니다.
- **Quant**: 인간의 주관적 감정을 배제하고, 수학적 모델과 데이터에 기반한 **계량 투자(Quantitative Analysis)**의 정교함을 추구합니다.
- **Pro**: 단순 자동매매를 넘어 백테스트, AI 감성 분석, 통계 리포팅 등 **전문가 수준의 프레임워크**임을 뜻합니다.

본 프로젝트는 개인 투자자도 기관 수준의 전략과 분석 시스템을 소유할 수 있도록 돕기 위해 탄생했습니다.

---

## 2. 실행 화면 (Screenshots)

| 📈 실시간 매매 대시보드 (Web UI) | 💻 퀀트 엔진 자동매매 로그 (Terminal) |
| :---: | :---: |
| ![Dashboard Preview](img/dashboard_preview.jpg) | ![Terminal Logs](img/terminal_logs.jpg) |

---

## 🔒 홈페이지 접근 제한 (Access Gate)

바로가기 페이지([docs/index.html](docs/index.html))는 개인용입니다. 접속 시 코드 게이트가 표시되며, 올바른 접속 코드를 입력해야 열람할 수 있습니다.

- 구현: [`docs/assets/site.js`](docs/assets/site.js)의 `initAuth()` / `unlock()`
- 설정: [`docs/config/access.json`](docs/config/access.json) 에 접속 코드의 **SHA-256 해시만** 저장 (평문 비밀번호는 저장하지 않음)
- 동작: 입력한 코드를 브라우저에서 SHA-256으로 해시한 뒤 `access.json`의 `digest` 값과 비교해, 일치하면 `sessionStorage`에 접근 허용 상태를 기록합니다.

> ⚠️ 정적 사이트의 간단한 접근 제한이며, 민감정보 보호 목적이 아닙니다. 해시가 클라이언트에 노출되므로 진짜 보안 경계로 사용하지 마세요.

### 접속 코드 변경 방법
1. 새 코드를 정합니다.
2. SHA-256 해시를 계산합니다.
   ```bash
   node -e "const c=require('crypto');console.log(c.createHash('sha256').update('새코드').digest('hex'))"
   ```
3. [`docs/config/access.json`](docs/config/access.json)의 `digests` 값을 교체하고 `version`을 올립니다. (`version`을 올리면 기존 세션의 접근 허용이 무효화되어 재입력을 요구합니다.)

---

## ⚠️ 면책 조항 및 투자 위험 고지 (Disclaimer)

> **본 프로젝트(Stock Quant Trader)는 "1개월 내 10배 수익" 등 어떠한 형태의 특정 수익률 달성도 절대 보장하지 않습니다.**

본 소프트웨어에서 제공하는 매매 시그널, 종목 포착(IonQ 등 고변동성 종목 포함) 및 모든 알고리즘 로직은 참고용 정보일 뿐이며, 기술적 오류나 시장의 급격한 변동으로 인해 예기치 못한 **막대한 원금 손실**이 발생할 수 있습니다.

본 앱의 사용(실계좌 자동매매 연동 포함)으로 인해 발생하는 **모든 금전적 손실과 법적 책임은 전적으로 사용자 본인에게** 있습니다. 사용자는 이 시스템이 수익을 마법처럼 보장해 주지 않는다는 점을 명확히 인지하고, 반드시 충분한 기간 동안의 모의투자를 통해 리스크를 검증한 후 전적으로 본인의 판단과 책임하에 운용해야 합니다.

### 오프라인 대시보드 로그 검증

실제 계좌·거래 데이터/API 없이 합성 로그의 최근 행 표시를 검증: `python tests/test_dashboard_log_tail.py`.
