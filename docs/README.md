# stock-quant-trader-kis docs

> `docs/`는 GitHub Pages로 공개되는 **QuantFlow · 자동매매 대시보드 안내 페이지**와, GitHub Actions가 2시간마다 갱신하는 **시장 국면 데이터** `data/market_regime.json`을 담은 폴더입니다. 안내 페이지는 별도 운영 서버의 Streamlit 대시보드로 가는 바로가기이고, JSON은 그 대시보드가 시세 조회에 실패할 때 쓰는 폴백입니다. 이 문서는 폴더 안 파일들의 관계를 한 장으로 정리한 안내판입니다.

> [!NOTE]
> 이 README는 웹 페이지 본체가 아닙니다. 전략·설치·운영 문서는 저장소의 [`documents/`](../documents) 폴더와 루트 [README](../README.md)에 있습니다. 이 폴더의 어떤 값도 수익이나 투자 판단을 뜻하지 않습니다(루트 README "면책 조항").

---

## 한눈에 보기

| 항목 | 값 | 근거 |
|---|---|---|
| 페이지 | **1개** — `index.html` ("자동매매 대시보드" 바로가기·안내) | `docs/index.html` |
| 스크립트 | `assets/site.js` — 접속 코드 게이트 | `index.html`의 `<script>` |
| 데이터 파일 | `data/market_regime.json` — 지수 200일선 기반 시장 국면 | `.github/workflows/update-market-regime.yml` |
| 데이터를 읽는 곳 | `src/monitor/dashboard.py`의 `_load_regime_fallback()` (조회 실패 시 폴백) — `index.html`은 읽지 않음 | `dashboard.py`, `index.html` |
| 갱신 워크플로 | `update-market-regime.yml` — cron `0 */2 * * *`(UTC 2시간마다) · 수동 · 관련 파일 push 시 | 워크플로 파일 |
| 접근 제한 | 접속 코드 게이트 (해시만 저장). 운영 서버 대시보드 인증과는 별개 | `config/access.json`, `index.html` 문구 |

> [!WARNING]
> 워크플로 파일 주석은 `docs/regime.html`이 이 JSON을 읽는다고 적고 있지만, 현재 `docs/`에는 `regime.html`이 없습니다(2027-01-02 기준 파일 목록). 실제로 JSON을 읽는 코드는 `src/monitor/dashboard.py`입니다.

### 데이터 스냅샷 (산출, 2027-01-02 기준)

`docs/data/market_regime.json`의 구조만 적었습니다. 지수 값·국면 판정은 옮기지 않았고, 파일은 2시간마다 바뀝니다.

| 항목 | 값 | 근거 |
|---|---|---|
| 생성 시각 | 2027-01-02 11:17:06 KST (02:17:06Z) | `generated_at_kst`, `generated_at_utc` |
| 이동평균 창 | 200 | `ma_window` |
| 출처 | Yahoo Finance (v8 chart API) — Secrets 불필요 | `source`, 워크플로 주석 |
| 지수 레코드 | **4개** — 미국 S&P500 `^GSPC` · 한국 KOSPI `^KS11` · 홍콩 HSI `^HSI` · 일본 Nikkei225 `^N225` | `indices[].name`, `symbol` |
| 레코드 상태 | 4개 모두 `ok: true`, `stale: false` | `indices[].ok`, `stale` |
| 레코드 필드 | `name`, `symbol`, `price`, `ma`, `diff_pct`, `is_bull`, `flag`, `ok`, `stale` | `indices[0]` 키 |

---

## 페이지 맵

| 페이지 / 구역 | `<title>` / 머리 | 보여 주는 것 |
|---|---|---|
| `index.html` 히어로 | QuantFlow · 자동매매 대시보드 / "자동매매 대시보드" | 집 서버의 실시간 대시보드로 가는 📊 대시보드 열기 버튼 (HTTP 주소, 상태 미확인 표시) |
| 〃 "접속 경로와 확인 범위" | — | 01 GitHub Pages 현재 화면(정적 안내) → 02 별도 운영 서버 Streamlit 대시보드(별도 인증) |
| 〃 "별도 대시보드에서 보는 정보" | — | 시장 상태 · 자산·손익 · 근거·갱신 — README Web UI 설명에 정의된 표시 항목 |
| 바닥 링크 | — | GitHub 저장소, 루트 README, KIS Open API 포털 |

> [!IMPORTANT]
> 안내 페이지는 운영 서버 상태나 계좌 정보를 조회하지 않고, 주문을 실행하지 않습니다(`index.html` 문구).

---

## 데이터 흐름

```mermaid
flowchart LR
    subgraph GA["⏰ GitHub Actions"]
        WF["update-market-regime.yml<br/>UTC 2시간마다 · 수동 · push"]
    end
    YF["Yahoo Finance<br/>v8 chart API"]
    BMR["scripts/build_market_regime.py"]
    MR[("docs/data/market_regime.json<br/>지수 4개 · 200일선")]
    subgraph WEB["🌐 docs/ (GitHub Pages)"]
        GATE["assets/site.js<br/>접속 게이트"]
        IDX["index.html<br/>바로가기 · 안내"]
    end
    ACC[("config/access.json<br/>해시만 저장")]
    subgraph SRV["🖥️ 별도 운영 서버"]
        DASH["src/monitor/dashboard.py<br/>Streamlit :8501"]
        BOT["main.py<br/>자동매매 엔진"]
    end

    WF --> BMR
    YF --> BMR
    BMR -- "변경 시 커밋" --> MR
    ACC --> GATE --> IDX
    IDX -- "📊 대시보드 열기" --> DASH
    MR -. "조회 실패 시 폴백" .-> DASH
    BOT --> DASH
```

---

## 기능 카드

| | 기능 | 설명 | 근거 |
|---|---|---|---|
| 🧭 | 바로가기 | 운영 서버 Streamlit 대시보드로 이동, 그곳에서 접속 코드를 한 번 더 확인 | `index.html` |
| 🔀 | 역할 구분 안내 | 정적 안내 페이지와 운영 서버 대시보드의 인증·역할이 다름을 단계로 표시 | `index.html` "접속 경로와 확인 범위" |
| 🌐 | 시장 국면 JSON | 지수 4개의 200일선 기준 데이터를 2시간마다 커밋 | 워크플로, `build_market_regime.py` |
| 🛟 | 대시보드 폴백 | 시장 국면은 1시간 캐시 + GitHub Actions 갱신 JSON 폴백, 기준 시각·200일선 표시 | 루트 README "실시간 대시보드" |
| 🔐 | 접속 게이트 | 코드를 브라우저에서 해시해 비교, `sessionStorage`에 기록 | 루트 README "홈페이지 접근 제한" |

> [!WARNING]
> 접속 게이트는 정적 사이트의 간단한 접근 제한입니다. 해시가 클라이언트에 노출되므로 진짜 보안 경계로 쓰지 마세요(루트 README).

---

## 갱신·실행 단계

```mermaid
sequenceDiagram
    autonumber
    participant CR as update-market-regime.yml
    participant PY as build_market_regime.py
    participant YF as Yahoo Finance
    participant R as main 브랜치
    participant D as dashboard.py
    CR->>CR: pip install requests
    CR->>PY: python scripts/build_market_regime.py
    PY->>YF: 지수 4개 range=1y interval=1d 조회
    PY-->>CR: docs/data/market_regime.json
    CR->>R: 변경 있으면 커밋 [skip ci] · push
    Note over D: 시세 조회 실패 시 로컬 docs/data/market_regime.json을 폴백으로 읽음
```

1. **수동 갱신** — Actions → *Update Market Regime Data* → Run workflow, 또는 로컬 `python scripts/build_market_regime.py`.
2. **운영 대시보드 실행** — 루트 README "빠른 시작" 4번과 [`documents/installation-and-run.md`](../documents/installation-and-run.md) (Streamlit 기본 포트 `8501`).
3. **오프라인 검증** — `python tests/test_dashboard_log_tail.py` (실제 계좌·API 없이 합성 로그로 확인).
4. **접속 코드 변경** — 루트 README "접속 코드 변경 방법".

---

## 폴더 트리

```
docs/
├── index.html              QuantFlow 자동매매 대시보드 바로가기·안내
├── assets/site.js          접속 코드 게이트
├── config/access.json      접속 코드 해시 설정
├── data/market_regime.json 시장 국면 데이터 (Actions 자동 커밋)
└── README.md               이 안내판
```

## 어디서부터 읽을까

1. **운영 대시보드로 가고 싶다** → `index.html`의 📊 대시보드 열기.
2. **시장 국면 데이터가 언제 바뀌나** → [데이터 흐름](#데이터-흐름)과 `.github/workflows/update-market-regime.yml`.
3. **전략과 구조를 알고 싶다** → [`documents/architecture.md`](../documents/architecture.md), 루트 README "기본 매매 전략".
4. **위험 고지** → 루트 README "면책 조항 및 투자 위험 고지".
