import sys
import os
import gc
import streamlit as st
import pandas as pd
import sqlite3
import plotly.express as px
import plotly.graph_objects as go
from datetime import datetime, timezone, timedelta
from dotenv import load_dotenv

# .env 파일 로드
load_dotenv(override=True)

# sys.path 설정: src 폴더를 포함하여 analytics 등을 임포트 가능하도록 함
sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from core.market_session import format_market_status_title, get_market_status
from core.portfolio import (
    compute_goal_progress,
    normalize_positions,
    parse_kis_balance_response,
    summarize_positions,
)

# ── 페이지 설정 ────────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="QuantFlow · AI Stock Command Center",
    page_icon="📈",
    layout="wide",
    # auto: 데스크톱에서는 펼침, 모바일(작은 화면)에서는 접힌 상태로 시작해
    # 본문을 가리지 않고 메뉴 버튼(☰)으로 열 수 있게 한다.
    initial_sidebar_state="collapsed",
)

# 앱 전체 디자인 시스템. Streamlit의 동작은 유지하면서 카드, 내비게이션, 차트
# 컨테이너를 하나의 현대적인 인포그래픽 언어로 통일한다.
st.markdown(
    """
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=Noto+Sans+KR:wght@400;500;600;700;800&display=swap');
        :root {
            --navy: #081426; --panel: #ffffff; --canvas: #f3f7fb;
            --blue: #2563eb; --cyan: #06b6d4; --mint: #10b981;
            --ink: #10213a; --muted: #64748b; --line: #e2e8f0;
        }
        html, body, [class*="css"] { font-family: 'Inter', 'Noto Sans KR', sans-serif; }
        .stApp { background: radial-gradient(circle at 82% 0%, #e0f2fe 0, transparent 27%), var(--canvas); color: var(--ink); }
        .block-container { max-width: 1480px; padding-top: 1.6rem; padding-bottom: 3rem; }
        header[data-testid="stHeader"] { background: transparent; }
        /* 기본 21rem 사이드바는 데이터 영역을 지나치게 좁힌다. 데스크톱에서는
           13rem로 고정하고 내부 여백과 메뉴 밀도도 함께 낮춘다. */
        section[data-testid="stSidebar"] {
            width: 13rem !important; min-width: 13rem !important; max-width: 13rem !important;
            background: var(--navy); border-right: 1px solid rgba(255,255,255,.08);
        }
        [data-testid="stSidebarUserContent"] {
            padding-top: .5rem !important; padding-bottom: .3rem !important;
            padding-left: .65rem; padding-right: .65rem;
        }
        /* 본문용 .block-container 규칙(padding-bottom:3rem)이 사이드바 내부
           block-container에도 적용되어 메뉴 아래 48px가 비워진다. 사이드바에서는 덜어낸다. */
        section[data-testid="stSidebar"] .block-container {
            padding-top: .2rem !important; padding-bottom: .3rem !important;
        }
        section[data-testid="stSidebar"] * { color: #dbeafe; }
        /* 사이드바 메뉴는 스크롤 없이 한 화면에 모두 보여야 한다. Streamlit 기본
           요소 간격(1rem)과 넉넉한 메뉴 패딩이 세로 공간을 크게 잡아먹으므로,
           사이드바 안에서만 간격 체계를 촘촘하게 재정의한다. */
        section[data-testid="stSidebar"] [data-testid="stVerticalBlock"] { gap: .25rem; }
        section[data-testid="stSidebar"] [data-testid="stElementContainer"] { margin-bottom: 0; }
        section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] hr {
            border-color: rgba(255,255,255,.1); margin: .35rem 0 .45rem;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] { gap: .12rem; }
        section[data-testid="stSidebar"] label[data-baseweb="radio"] {
            padding: .24rem .5rem; border-radius: 9px; transition: .18s ease;
            border: 1px solid transparent; min-height: 0;
        }
        section[data-testid="stSidebar"] label[data-baseweb="radio"] > div:first-child {
            /* 라디오 동그라미가 차지하는 폭/여백 축소 */
            margin-right: .3rem;
        }
        section[data-testid="stSidebar"] label[data-baseweb="radio"] p {
            font-size: .74rem; line-height: 1.2; margin: 0;
        }
        /* 슬라이더: 눈금(5 / 600) 라벨은 아래 캡션이 범위를 이미 알려주므로 제거 */
        section[data-testid="stSidebar"] [data-testid="stTickBar"] { display: none; }
        section[data-testid="stSidebar"] [data-testid="stWidgetLabel"] p {
            font-size: .72rem; margin-bottom: .1rem;
        }
        section[data-testid="stSidebar"] [data-testid="stCaptionContainer"] p {
            font-size: .63rem; line-height: 1.3; margin: 0;
        }
        section[data-testid="stSidebar"] label[data-baseweb="radio"]:hover {
            background: rgba(59,130,246,.13); border-color: rgba(96,165,250,.22); transform: translateX(2px);
        }
        section[data-testid="stSidebar"] label[data-baseweb="radio"]:has(input:checked) {
            background: linear-gradient(135deg, rgba(37,99,235,.9), rgba(6,182,212,.72));
            box-shadow: 0 8px 22px rgba(2,132,199,.22);
        }
        /* 눈금 라벨을 숨긴 만큼 슬라이더 썸(thumb)이 아래 캡션과 붙으므로
           하단 여백으로 간격을 되돌려 준다. */
        section[data-testid="stSidebar"] [data-testid="stSlider"] { padding: .1rem .2rem .85rem; }
        /* Streamlit은 마크다운/캡션 컨테이너에 margin-bottom:-16px를 걸어 기본 p 여백
           (1rem)을 상쇄한다. 위에서 p 여백을 줄였기 때문에 이 음수 여백만 남아
           컨테이너 높이가 붕괴하고 다음 요소와 겹친다. 사이드바에서는 중화하고
           요소 간격은 stVerticalBlock의 gap으로만 제어한다. */
        section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"],
        section[data-testid="stSidebar"] [data-testid="stCaptionContainer"] {
            margin-bottom: 0 !important;
        }
        .brand-block { padding: 0 .25rem .4rem; }
        .brand-mark { display:flex; align-items:center; gap:.45rem; font-size:.95rem; font-weight:800; color:#fff; }
        .brand-icon { width:26px;height:26px;display:grid;place-items:center;border-radius:8px;background:linear-gradient(135deg,#3b82f6,#06b6d4);box-shadow:0 6px 16px rgba(6,182,212,.28); }
        .brand-caption { color:#7dd3fc !important; font-size:.55rem; font-weight:600; letter-spacing:.1em; margin:.18rem 0 0 2.15rem; }
        /* 사이드바 섹션 라벨 (WORKSPACE / LIVE CONTROL) */
        .sb-label { font-size:10px;font-weight:800;letter-spacing:.12em;color:#64748b;margin:0 0 3px 6px; }
        /* 사이드바 하단 링크 버튼. 색상은 반드시 스타일시트에서 지정해야 한다 —
           인라인 color는 사이드바 전역 규칙(section[...] * { color:#dbeafe })에 밀리고,
           인라인 !important는 Streamlit 마크다운 살균기가 제거해 버린다. */
        section[data-testid="stSidebar"] .sb-link {
            padding:6px 9px;border-radius:8px;text-align:center;font-weight:700;
            font-size:11.5px;margin-top:4px;
        }
        section[data-testid="stSidebar"] .sb-link-light { color:#334155 !important; }
        section[data-testid="stSidebar"] .sb-link-dark { color:#ffffff !important; }
        .hero-panel { position:relative; overflow:hidden; padding:1.55rem 1.7rem; border-radius:22px; color:#fff; background:linear-gradient(120deg,#081426 0%,#102d55 58%,#075985 100%); box-shadow:0 18px 45px rgba(15,23,42,.15); margin-bottom:1rem; }
        .hero-panel:after { content:"";position:absolute;width:260px;height:260px;right:-70px;top:-120px;border:48px solid rgba(34,211,238,.12);border-radius:50%; }
        .hero-eyebrow { color:#67e8f9;font-size:.72rem;letter-spacing:.14em;font-weight:800;margin-bottom:.45rem; }
        .hero-title { color:#fff !important;font-size:clamp(1.35rem,2.4vw,2rem);font-weight:800;line-height:1.25;margin:0;letter-spacing:-.035em; }
        .hero-copy { color:#bfdbfe;font-size:.86rem;margin:.55rem 0 0;max-width:720px; }
        .hero-meta { position:absolute;right:1.6rem;bottom:1.5rem;display:flex;align-items:center;gap:.45rem;background:rgba(255,255,255,.1);border:1px solid rgba(255,255,255,.14);border-radius:999px;padding:.45rem .75rem;font-size:.72rem;backdrop-filter:blur(8px); }
        .live-dot { width:7px;height:7px;border-radius:50%;background:#34d399;box-shadow:0 0 0 5px rgba(52,211,153,.13); }
        .kpi-grid { display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:.8rem;margin:0 0 1.25rem; }
        .kpi-card { background:rgba(255,255,255,.92);border:1px solid rgba(226,232,240,.95);border-radius:16px;padding:1rem 1.05rem;box-shadow:0 6px 22px rgba(15,23,42,.045); }
        .kpi-label { color:var(--muted);font-size:.7rem;font-weight:700;letter-spacing:.035em;text-transform:uppercase; }
        .kpi-value { color:var(--ink);font-size:1.35rem;font-weight:800;line-height:1.35;margin-top:.22rem;overflow-wrap:anywhere; }
        .kpi-note { color:#94a3b8;font-size:.67rem;margin-top:.2rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis; }
        .section-heading { display:flex;align-items:center;gap:.85rem;margin:.25rem 0 1rem; }
        .section-icon { display:grid;place-items:center;width:42px;height:42px;border-radius:13px;background:#dbeafe;font-size:1.15rem; }
        .section-title { margin:0;font-size:1.05rem;font-weight:800;color:var(--ink); }
        .section-copy { margin:.15rem 0 0;color:var(--muted);font-size:.76rem; }
        div[data-testid="stPlotlyChart"], div[data-testid="stDataFrame"], div[data-testid="stExpander"] { background:#fff;border:1px solid var(--line);border-radius:16px;padding:.45rem;box-shadow:0 5px 20px rgba(15,23,42,.04);overflow:hidden; }
        div[data-testid="stMetric"] { background:#fff;border:1px solid var(--line);border-radius:15px;padding:.85rem 1rem;box-shadow:0 4px 16px rgba(15,23,42,.04); }
        .stButton > button, .stDownloadButton > button { border-radius:11px;border:1px solid #cbd5e1;font-weight:700;min-height:2.55rem; }
        .stButton > button:hover, .stDownloadButton > button:hover { border-color:var(--blue);color:var(--blue);box-shadow:0 6px 18px rgba(37,99,235,.12); }
        div[data-testid="stAlert"] { border-radius:14px; }
        /* 모바일에서도 표가 찌그러지지 않도록 가로 스크롤 컨테이너를 제공한다. */
        .table-scroll { width:100%; overflow-x:auto; -webkit-overflow-scrolling:touch; }
        .table-scroll table { min-width:520px; }
        /* 보유 포지션: 모바일에서도 한눈에 읽히는 반응형 카드 그리드 */
        .pos-summary { display:flex; flex-wrap:wrap; gap:.35rem .95rem; align-items:center; font-size:.82rem; color:#334155; margin:.15rem 0 .7rem; }
        .pos-card-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(240px,1fr)); gap:.65rem; }
        .pos-card { background:#f8fafc; border:1px solid #e2e8f0; border-radius:13px; padding:.8rem .9rem; }
        .pos-card-head { display:flex; justify-content:space-between; align-items:baseline; gap:.5rem; margin-bottom:.55rem; }
        .pos-card-name { font-weight:800; color:#10213a; font-size:.95rem; }
        .pos-card-code { color:#64748b; font-size:.72rem; font-weight:600; }
        .pos-card-qty { font-size:.75rem; font-weight:800; color:#1d4ed8; background:#dbeafe; border-radius:999px; padding:.15rem .5rem; white-space:nowrap; }
        .pos-stats { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:.45rem .7rem; }
        .pos-stat-label { color:#64748b; font-size:.66rem; font-weight:700; letter-spacing:.02em; }
        .pos-stat-value { color:#10213a; font-size:.86rem; font-weight:700; margin-top:.05rem; }
        .pos-card-foot { margin-top:.55rem; padding-top:.45rem; border-top:1px dashed #e2e8f0; font-size:.64rem; color:#94a3b8; }
        @media (max-width: 768px) {
            .block-container { padding-top:.85rem;padding-left:.8rem;padding-right:.8rem;padding-bottom:2rem; }
            .hero-panel { padding:1.05rem 1.1rem;border-radius:16px;margin-bottom:.8rem; }
            .hero-panel:after { width:150px;height:150px;right:-48px;top:-64px;border-width:26px; }
            .hero-eyebrow { font-size:.6rem;letter-spacing:.1em;margin-bottom:.3rem; }
            .hero-title { font-size:clamp(1.12rem, 5.2vw, 1.5rem); }
            .hero-copy { font-size:.77rem;margin-top:.4rem; }
            .hero-meta { position:static;width:max-content;max-width:100%;margin-top:.7rem;font-size:.66rem;padding:.32rem .6rem; }
            .kpi-grid { grid-template-columns:repeat(2,minmax(0,1fr));gap:.55rem;margin-bottom:.9rem; }
            .kpi-card { padding:.72rem .75rem;border-radius:13px; }
            .kpi-label { font-size:.6rem;letter-spacing:.02em; }
            .kpi-value { font-size:clamp(1rem, 4.6vw, 1.25rem); }
            .kpi-note { font-size:.6rem;white-space:normal;overflow:visible;text-overflow:clip;line-height:1.3; }
            .section-heading { gap:.6rem;margin:.2rem 0 .75rem; }
            .section-icon { width:36px;height:36px;border-radius:11px;font-size:1rem; }
            .section-title { font-size:.98rem; }
            .section-copy { font-size:.7rem; }
            div[data-testid="stPlotlyChart"], div[data-testid="stDataFrame"], div[data-testid="stExpander"] { padding:.3rem;border-radius:13px; }
            .stButton > button, .stDownloadButton > button { min-height:44px;font-size:.86rem;padding:.5rem .75rem; }
            div[data-testid="stExpander"] summary { min-height:44px; }
            .pos-card-grid { grid-template-columns:1fr; }
            .pos-card { padding:.75rem .8rem; }
            .pos-stat-value { font-size:.9rem; }
            .table-scroll table { min-width:480px; }
            section[data-testid="stSidebar"] { width:min(18rem, 86vw) !important; min-width:min(18rem, 86vw) !important; max-width:86vw !important; }
            section[data-testid="stSidebarUserContent"] { padding-left:.8rem;padding-right:.8rem; }
            section[data-testid="stSidebar"] [data-testid="stVerticalBlock"] { gap:.35rem; }
            section[data-testid="stSidebar"] label[data-baseweb="radio"] { min-height:44px;padding:.5rem .6rem;display:flex;align-items:center; }
            section[data-testid="stSidebar"] label[data-baseweb="radio"] p { font-size:.84rem; }
            section[data-testid="stSidebar"] [data-testid="stSlider"] { padding-bottom:1rem; }
            section[data-testid="stSidebar"] [data-baseweb="slider"] { min-height:44px; }
            section[data-testid="stSidebar"] .sb-link { font-size:12.5px;padding:9px;min-height:44px;display:flex;align-items:center;justify-content:center; }
            div[data-testid="collapsedControl"] { min-height:44px;min-width:44px;padding:.3rem; }
            div[data-testid="collapsedControl"] button { min-height:44px;min-width:44px; }
            header[data-testid="stHeader"] { min-height:3rem; }
            .brand-block { padding-bottom:.55rem; }
            .brand-mark { font-size:1.05rem; }
            .brand-caption { font-size:.6rem; }
        }
        @media (max-width: 480px) {
            .block-container { padding-left:.6rem;padding-right:.6rem; }
            .kpi-grid { gap:.45rem; }
            .kpi-card { padding:.65rem .68rem; }
            .kpi-value { font-size:1.02rem; }
            .hero-title { font-size:1.1rem; }
            .hero-copy { display:none; }
            .pos-stats { grid-template-columns:repeat(2,minmax(0,1fr)); }
            .stButton > button, .stDownloadButton > button { width:100%; }
            .table-scroll table { min-width:440px; }
        }
        @media (max-width: 360px) { .kpi-grid { grid-template-columns:1fr; } }
        /* ── 상단 바 + 가로 메뉴 (좌측 사이드바 대체) ─────────────────────────── */
        section[data-testid="stSidebar"], div[data-testid="collapsedControl"] { display:none !important; }
        header[data-testid="stHeader"] { display:none !important; }
        .block-container { padding-top: .9rem !important; }
        .topbar { display:flex; align-items:center; justify-content:space-between; gap:.6rem; flex-wrap:wrap;
                  background:var(--navy); border-radius:16px; padding:.55rem .85rem; margin-bottom:.55rem;
                  box-shadow:0 10px 28px rgba(15,23,42,.12); }
        .topbar-brand { display:flex; align-items:center; gap:.5rem; text-decoration:none !important; }
        .topbar-name { color:#fff; font-weight:800; font-size:1rem; }
        .topbar-caption { color:#7dd3fc; font-size:.58rem; font-weight:700; letter-spacing:.12em; }
        .topbar-right { display:flex; align-items:center; gap:.45rem; flex-wrap:wrap; justify-content:flex-end; }
        .topbar-link { color:#dbeafe !important; text-decoration:none !important; font-size:.72rem; font-weight:700;
                       padding:.3rem .6rem; border-radius:999px; border:1px solid rgba(255,255,255,.14);
                       background:rgba(255,255,255,.06); }
        .topbar-link:hover { background:rgba(59,130,246,.25); }
        .build-badge { display:inline-flex; align-items:center; gap:.38rem; text-decoration:none !important;
                       font-size:.72rem; font-weight:800; padding:.28rem .6rem; border-radius:999px;
                       background:#fff; border:2px solid #cbd5e1; }
        .build-badge code { background:transparent; padding:0; font-size:.78rem; font-weight:800; color:inherit; }
        .build-badge .build-label { font-weight:700; opacity:.8; }
        .build-badge.ok { color:#15803d !important; border-color:#22c55e; }
        .build-badge.warn { color:#dc2626 !important; border-color:#ef4444; background:#fef2f2; }
        .build-badge.unknown { color:#64748b !important; }
        .build-badge svg { flex:none; }
        .topbar-live { display:inline-flex; align-items:center; gap:.4rem; color:#a7f3d0; font-size:.7rem;
                       font-weight:700; white-space:nowrap; }
        /* 메뉴 줄: 메뉴(넓게) + 새로고침 선택(좁게)을 모바일에서도 한 줄로 */
        div[data-testid="stHorizontalBlock"]:has(div[role="radiogroup"]) { flex-wrap:nowrap !important; gap:.5rem; align-items:center; }
        div[data-testid="stHorizontalBlock"]:has(div[role="radiogroup"]) > div[data-testid="column"]:first-child { flex:1 1 auto !important; min-width:0 !important; width:auto !important; }
        div[data-testid="stHorizontalBlock"]:has(div[role="radiogroup"]) > div[data-testid="column"]:last-child { flex:0 0 7.2rem !important; min-width:7.2rem !important; width:7.2rem !important; }
        /* 가로 메뉴: 라디오를 알약 모양 탭으로 */
        div[data-testid="stRadio"] div[role="radiogroup"], .stRadio div[role="radiogroup"] {
            display:flex; flex-wrap:wrap; gap:.35rem; }
        div[data-testid="stRadio"] label[data-baseweb="radio"], .stRadio label[data-baseweb="radio"] {
            margin:0; padding:.38rem .8rem; border-radius:999px; background:#fff; border:1px solid var(--line);
            box-shadow:0 2px 8px rgba(15,23,42,.04); transition:.15s ease; }
        div[data-testid="stRadio"] label[data-baseweb="radio"] > div:first-child,
        .stRadio label[data-baseweb="radio"] > div:first-child { display:none; }
        div[data-testid="stRadio"] label[data-baseweb="radio"] p, .stRadio label[data-baseweb="radio"] p {
            font-size:.8rem; font-weight:700; color:#334155; margin:0; white-space:nowrap; }
        div[data-testid="stRadio"] label[data-baseweb="radio"]:hover, .stRadio label[data-baseweb="radio"]:hover {
            border-color:#93c5fd; }
        div[data-testid="stRadio"] label[data-baseweb="radio"]:has(input:checked),
        .stRadio label[data-baseweb="radio"]:has(input:checked) {
            background:linear-gradient(135deg,#2563eb,#06b6d4); border-color:transparent;
            box-shadow:0 6px 16px rgba(2,132,199,.25); }
        div[data-testid="stRadio"] label[data-baseweb="radio"]:has(input:checked) p,
        .stRadio label[data-baseweb="radio"]:has(input:checked) p { color:#fff; }
        @media (max-width: 768px) {
            .topbar { padding:.5rem .65rem; border-radius:13px; }
            .topbar-caption { display:none; }
            .topbar-link { display:none; }
            div[data-testid="stHorizontalBlock"]:has(div[role="radiogroup"]) > div[data-testid="column"]:last-child { flex:0 0 5.6rem !important; min-width:5.6rem !important; width:5.6rem !important; }
            /* 모바일: 메뉴를 한 줄 가로 스크롤로 */
            div[data-testid="stRadio"] div[role="radiogroup"], .stRadio div[role="radiogroup"] {
                flex-wrap:nowrap; overflow-x:auto; -webkit-overflow-scrolling:touch; padding-bottom:.25rem; }
            div[data-testid="stRadio"] label[data-baseweb="radio"], .stRadio label[data-baseweb="radio"] {
                min-height:40px; display:flex; align-items:center; flex:none; }
        }
    </style>
    """,
    unsafe_allow_html=True
)

# ── 네비게이션 메뉴 정의 및 쿼리 파라미터 헬퍼 ──────────────────────────────
# 대시보드 내용을 한 화면에 모두 나열하지 않고, 사이드바 메뉴로 섹션을 선택해
# 스크롤 없이 열람할 수 있도록 한다. 선택 상태는 URL 쿼리 파라미터(view)에
# 저장하여, 30초 자동 새로고침(meta refresh)에도 선택한 메뉴가 유지되도록 한다.
MENU_ITEMS = [
    "🌐 시장 국면",
    "🎯 수익 도전 현황",
    "📈 누적 자산 곡선",
    "📋 최근 거래 내역",
    "🔥 종목별 손익",
    "🤖 AI 투자 인사이트",
    "🖥️ 시스템 로그",
    "📊 주간 분석",
]

# 거래 시간 안내 표 (사이드바 대신 '수익 도전 현황' 섹션의 expander에서 사용)
MARKET_HOURS_TABLE_HTML = """
<div class="table-scroll">
<table style="width:100%;border-collapse:collapse;font-size:12px;margin-top:5px;border:1px solid #e0e0e0;border-radius:6px;">
  <thead>
    <tr style="border-bottom:2px solid #e0e0e0;background-color:#f8f9fa;">
      <th style="text-align:left;padding:6px;font-weight:bold;color:#333;">구분 (KST 기준)</th>
      <th style="text-align:center;padding:6px;font-weight:bold;color:#03256C;">한국 (KRX)</th>
      <th style="text-align:center;padding:6px;font-weight:bold;color:#a53535;">미국 (NYSE)</th>
    </tr>
  </thead>
  <tbody>
    <tr style="border-bottom:1px solid #eee;">
      <td style="padding:6px;font-weight:bold;color:#555;background-color:#fafafa;">운영 요일</td>
      <td style="text-align:center;padding:6px;color:#333;">월 ~ 금<br><span style="font-size:11px;color:#888;">(주말·KRX 휴장일 제외)</span></td>
      <td style="text-align:center;padding:6px;color:#333;">월 ~ 금<br><span style="font-size:11px;color:#888;">(주말·NYSE 휴장일 제외)</span></td>
    </tr>
    <tr style="border-bottom:1px solid #eee;">
      <td style="padding:6px;font-weight:bold;color:#555;background-color:#fafafa;">정규장</td>
      <td style="text-align:center;padding:6px;color:#2e7d32;font-weight:bold;">09:00 ~ 15:30</td>
      <td style="text-align:center;padding:6px;color:#c62828;font-weight:bold;">23:30 ~ 06:00<br><span style="font-size:11px;font-weight:normal;color:#c62828;">표준시 (서머타임: 22:30 ~ 05:00)</span></td>
    </tr>
    <tr style="border-bottom:1px solid #eee;">
      <td style="padding:6px;font-weight:bold;color:#555;background-color:#fafafa;">자동매매 봇</td>
      <td style="text-align:center;padding:6px;color:#2e7d32;font-weight:bold;">08:50 ~ 15:35<br><span style="font-size:11px;font-weight:normal;color:#2e7d32;">신규 매수 10:00 ~ 14:00</span></td>
      <td style="text-align:center;padding:6px;color:#777;">국내 단타(Extreme Growth) 모드에서는 미사용</td>
    </tr>
    <tr>
      <td style="padding:6px;font-weight:bold;color:#555;background-color:#fafafa;">강제 청산</td>
      <td style="text-align:center;padding:6px;color:#e53935;font-weight:bold;">15:15 이후<br><span style="font-size:11px;font-weight:normal;color:#e53935;">(미수 방지·당일 전량 청산)</span></td>
      <td style="text-align:center;padding:6px;color:#777;">-</td>
    </tr>
  </tbody>
</table>
</div>
"""

def _get_query_param(key, default=None):
    """Streamlit 버전에 무관하게 쿼리 파라미터 값을 읽는다."""
    try:  # Streamlit >= 1.30
        val = st.query_params.get(key)
        if val is not None:
            return val
    except Exception:
        pass
    try:  # Streamlit < 1.30
        vals = st.experimental_get_query_params().get(key)
        if vals:
            return vals[0]
    except Exception:
        pass
    return default

def _set_query_param(key, value):
    """Streamlit 버전에 무관하게 쿼리 파라미터 값을 설정한다.

    Streamlit < 1.30의 experimental_set_query_params는 전달한 값으로 전체
    쿼리 문자열을 교체하므로, view를 저장할 때 refresh 값이 지워지고
    그 반대도 마찬가지였다. 기존 파라미터를 보존하며 하나만 갱신한다.
    """
    value = str(value)
    try:  # Streamlit >= 1.30
        st.query_params[key] = value
        return
    except Exception:
        pass
    try:  # Streamlit < 1.30
        params = st.experimental_get_query_params()
        params[key] = [value]
        st.experimental_set_query_params(**params)
    except Exception:
        pass

# ── 접속 코드 게이트 ──────────────────────────────────────────────────────────
# 외부에서 열람하는 대시보드이므로 계좌 정보가 나오기 전에 접속 코드를 확인한다.
# 코드는 .env의 DASHBOARD_ACCESS_CODE_SHA256(권장) 또는 DASHBOARD_ACCESS_CODE로 받는다.
# 둘 다 비어 있으면 게이트는 꺼진다(기존 동작).
# 자동 새로고침은 페이지 전체를 리로드해 세션이 새로 시작되므로, 통과하면 접속 코드에서
# 파생한 토큰을 URL(k=...)에 남겨 리로드 뒤에도 다시 묻지 않는다.
from core.dashboard_auth import (  # noqa: E402
    check_access_code, check_session_token, expected_digest, session_token)

_ACCESS_PLAIN = os.getenv('DASHBOARD_ACCESS_CODE', '')
_ACCESS_SHA256 = os.getenv('DASHBOARD_ACCESS_CODE_SHA256', '')
if expected_digest(_ACCESS_PLAIN, _ACCESS_SHA256) is not None and not st.session_state.get('_access_ok'):
    if check_session_token(_get_query_param("k"), _ACCESS_PLAIN, _ACCESS_SHA256):
        st.session_state['_access_ok'] = True
    else:
        st.markdown("### 🔒 접속 코드")
        with st.form("access_gate", clear_on_submit=True):
            _entered = st.text_input("접속 코드를 입력하세요", type="password")
            _submitted = st.form_submit_button("확인")
        if _submitted:
            if check_access_code(_entered, _ACCESS_PLAIN, _ACCESS_SHA256):
                st.session_state['_access_ok'] = True
                _set_query_param("k", session_token(_ACCESS_PLAIN, _ACCESS_SHA256))
                st.rerun()
            else:
                import time as _time
                _time.sleep(1.0)  # 무차별 대입 속도 제한
                st.error("접속 코드가 맞지 않습니다.")
        st.stop()

# ── 환경변수 ────────────────────────────────────────────────────────────────────
kis_account_no = os.getenv('KIS_ACCOUNT_NO', 'Unknown')
kis_account_suffix = os.getenv('KIS_ACCOUNT_SUFFIX', '01')
investment_budget = int(os.getenv('INVESTMENT_BUDGET', '10000'))
is_virtual = os.getenv('KIS_VIRTUAL_TRADING', 'true').lower() == 'true'
db_path = "data/trading_history_mock.db" if is_virtual else "data/trading_history_real.db"

# ── 주식 종목명 매핑 ─────────────────────────────────────────────────────────────
STOCK_NAMES = {
    # 한국 주식 (UNIVERSE)
    "035720": "카카오",
    "004020": "현대제철",
    "015760": "한국전력",
    "006360": "GS건설",
    "323410": "카카오뱅크",
    "011200": "HMM",
    "032640": "LG유플러스",
    "003490": "대한항공",
    "207940": "삼성바이오로직스",
    "000660": "SK하이닉스",
    "373220": "LG에너지솔루션",
    "005380": "현대차",
    "293490": "카카오게임즈",
    "005930": "삼성전자",
    "034020": "두산에너빌리티",
    "018260": "삼성에스디에스",
    "006400": "삼성SDI",
    "006280": "GC녹십자",
    "039130": "하나투어",
    "080160": "모두투어",
    "000270": "기아",
    "093370": "후성",
    "204320": "HL만도",
    "0183J0": "TIGER미국우주테크(ETF)",
    "042660": "한화오션",
    "047040": "대우건설",
    "032820": "우리기술",
    "042700": "한미반도체",
    "010170": "대한광통신",
    "001440": "대한전선",
    "229200": "KODEX코스닥150(ETF)",
    "090710": "휴림로봇",
    "067310": "하나마이크론",
    
    # 2026-12 추가 유니버스 (AI/IT/로봇/전력/농업/바이오/항공/ETF)
    "035420": "NAVER",
    "223310": "사토시홀딩스",
    "066570": "LG전자",
    "277810": "레인보우로보틱스",
    "454910": "두산로보틱스",
    "108490": "로보티즈",
    "058610": "에스피지",
    "389500": "에스비비테크",
    "348340": "뉴로메카",
    "117730": "티로보틱스",
    "0053L0": "TIGER차이나휴머노이드로봇(ETF)",
    "388720": "유일로보틱스",
    "460940": "피앤에스로보틱스",
    "012330": "현대모비스",
    "160190": "하이젠알앤엠",
    "009150": "삼성전기",
    "034220": "LG디스플레이",
    "377480": "마음AI",
    "000490": "대동",
    "137610": "TIGER농산물선물(ETF)",
    "271060": "KODEX3대농산물선물(ETF)",
    "026150": "특수건설",
    "089590": "제주항공",
    "008770": "호텔신라",

    # 미국 주식 (US_UNIVERSE)
    "AAPL.US": "Apple",
    "MSFT.US": "Microsoft",
    "GOOGL.US": "Google",
    "TSLA.US": "Tesla",
    "NVDA.US": "NVIDIA",
    "AAPL": "Apple",
    "MSFT": "Microsoft",
    "GOOGL": "Google",
    "TSLA": "Tesla",
    "NVDA": "NVIDIA"
}

@st.cache_data(ttl=300)
def get_stock_name(code: str) -> str:
    if not code:
        return ""
    code_str = str(code).strip()
    if code_str in STOCK_NAMES:
        return STOCK_NAMES[code_str]
    
    # 화면을 그리는 중에는 KIS를 호출하지 않는다(첫 접속 지연 원인).
    # 대신 잔고 캐시(data/balance_cache.json)에 담긴 종목명을 쓴다.
    try:
        import json as _json
        with open("data/balance_cache.json", "r", encoding="utf-8") as _f:
            for _p in (_json.load(_f).get("positions") or []):
                if str(_p.get("code", "")).strip() == code_str and _p.get("name"):
                    return _p["name"]
    except Exception:
        pass
    return code_str

# ── 시장 국면 (지수 200일선 기준) ────────────────────────────────────────────
# 주요 글로벌 지수를 200일 이동평균선과 비교하여 상승장/하락장을 판정한다.
# (현재가 ≥ 200일선 → 상승장 / 현재가 < 200일선 → 하락장)
MARKET_REGIME_INDICES = [
    {"flag": "🇺🇸", "name": "미국 S&P500", "symbol": "^GSPC"},
    {"flag": "🇰🇷", "name": "한국 KOSPI", "symbol": "^KS11"},
    {"flag": "🇭🇰", "name": "홍콩 HSI", "symbol": "^HSI"},
    {"flag": "🇯🇵", "name": "일본 Nikkei225", "symbol": "^N225"},
]

def _fetch_index_closes(symbol: str):
    """야후 파이낸스 차트 API를 requests로 직접 호출하여 일봉 종가 리스트를 반환.

    오래된 yfinance(예: 0.2.31)의 크럼/복호화 실패 이슈를 피하기 위해 경량 차트
    엔드포인트를 브라우저 User-Agent로 직접 조회한다. query1/query2 두 호스트를
    순차 시도한다. 실패 시 예외를 발생시킨다.
    """
    import requests
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    last_err = None
    for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
        url = f"https://{host}/v8/finance/chart/{symbol}?range=1y&interval=1d"
        try:
            resp = requests.get(url, headers=headers, timeout=6)
            resp.raise_for_status()
            data = resp.json()
            result = (data.get("chart", {}).get("result") or [None])[0]
            if not result:
                raise ValueError("빈 응답(result 없음)")
            quote = (result.get("indicators", {}).get("quote") or [{}])[0]
            closes = [c for c in (quote.get("close") or []) if c is not None]
            if len(closes) >= 2:
                return closes
            raise ValueError(f"종가 데이터 부족(len={len(closes)})")
        except Exception as e:
            last_err = e
            continue
    raise last_err if last_err else RuntimeError("알 수 없는 조회 오류")

def _fetch_index_yfinance(symbol: str):
    """폴백: yfinance로 종가 리스트 조회."""
    import yfinance as yf
    hist = yf.Ticker(symbol).history(period="1y", timeout=6)
    closes = hist["Close"].dropna() if hist is not None and "Close" in hist else None
    if closes is not None and len(closes) >= 2:
        return [float(c) for c in closes.tolist()]
    raise ValueError("yfinance 종가 데이터 부족")

def _load_regime_fallback():
    """GitHub Actions가 주기적으로 갱신하는 docs/data/market_regime.json을
    조회 실패 시 폴백 데이터로 읽는다. (심볼 -> 행, 기준시각) 반환."""
    import json
    path = os.path.join("docs", "data", "market_regime.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        rows = {}
        for row in data.get("indices", []):
            if row.get("ok") and row.get("symbol"):
                rows[row["symbol"]] = row
        as_of = data.get("generated_at_kst") or data.get("generated_at_utc")
        return rows, as_of
    except Exception:
        return {}, None

def _fetch_closes_raw(symbol: str):
    """직접 차트 API → 실패 시 yfinance. (백그라운드 스레드용, st 캐시 미사용)"""
    try:
        return _fetch_index_closes(symbol)
    except Exception:
        return _fetch_index_yfinance(symbol)


def _compute_market_regime(ma_window: int = 200, previous=None):
    """4개 지수를 동시에(병렬) 조회해 200일선 대비 국면을 계산한다.

    예전에는 지수 4개를 차례로(각 최대 10초, 실패 시 느린 yfinance 폴백까지) 조회했고,
    실패한 결과는 캐시하지 않아 야후가 막히면 매 접속마다 처음부터 다시 기다렸다.
    """
    from concurrent.futures import ThreadPoolExecutor
    kst_tz = timezone(timedelta(hours=9))
    now_label = datetime.now(kst_tz).strftime("%m-%d %H:%M") + " KST"
    prev_rows = {r["symbol"]: r for r in (previous or []) if r.get("ok") and not r.get("stale")}
    fallback_rows, fallback_as_of = _load_regime_fallback()

    symbols = [item["symbol"] for item in MARKET_REGIME_INDICES]
    outcomes = {}
    with ThreadPoolExecutor(max_workers=len(symbols)) as pool:
        futures = {sym: pool.submit(_fetch_closes_raw, sym) for sym in symbols}
        for sym, fut in futures.items():
            try:
                outcomes[sym] = (fut.result(timeout=20), None)
            except Exception as e:  # noqa: BLE001
                outcomes[sym] = (None, e)

    results = []
    for item in MARKET_REGIME_INDICES:
        symbol = item["symbol"]
        row = {**item, "price": None, "ma": None, "diff_pct": None,
               "is_bull": None, "ok": False, "stale": False, "error": None,
               "as_of": None}
        closes, err = outcomes[symbol]
        try:
            if err is not None:
                raise err
            price = float(closes[-1])
            window = min(ma_window, len(closes))
            ma = float(sum(closes[-window:]) / window)
            diff_pct = ((price - ma) / ma * 100) if ma else 0.0
            row.update({"price": price, "ma": ma, "diff_pct": diff_pct, "is_bull": price >= ma,
                        "ok": True, "as_of": now_label})
        except Exception as e:  # noqa: BLE001
            print(f"Market regime fetch error ({symbol}): {e}")
            prev = prev_rows.get(symbol)
            if prev:  # 직전 정상값 재사용(다소 오래되었을 수 있음)
                row.update({k: prev[k] for k in ("price", "ma", "diff_pct", "is_bull")})
                row.update({"ok": True, "stale": True, "as_of": prev.get("as_of")})
            elif symbol in fallback_rows:
                fb = fallback_rows[symbol]
                row.update({
                    "price": float(fb.get("price")), "ma": float(fb.get("ma")),
                    "diff_pct": float(fb.get("diff_pct")), "is_bull": bool(fb.get("is_bull")),
                    "ok": True, "stale": True, "as_of": fallback_as_of,
                })
            else:
                row["error"] = str(e)[:120]
        results.append(row)
    return results


def _regime_from_fallback_only():
    """백그라운드 조회가 아직 끝나지 않았을 때 보여 줄 값(GitHub Actions 갱신 JSON)."""
    fallback_rows, fallback_as_of = _load_regime_fallback()
    results = []
    for item in MARKET_REGIME_INDICES:
        row = {**item, "price": None, "ma": None, "diff_pct": None, "is_bull": None,
               "ok": False, "stale": False, "error": "지수 조회 중입니다", "as_of": None}
        fb = fallback_rows.get(item["symbol"])
        if fb:
            row.update({
                "price": float(fb.get("price")), "ma": float(fb.get("ma")),
                "diff_pct": float(fb.get("diff_pct")), "is_bull": bool(fb.get("is_bull")),
                "ok": True, "stale": True, "error": None, "as_of": fallback_as_of,
            })
        results.append(row)
    return results


def get_market_regime(ma_window: int = 200, force: bool = False):
    """주요 글로벌 지수의 200일선 대비 등락률로 상승장/하락장을 판정한다.

    반환: [{flag, name, symbol, price, ma, diff_pct, is_bull, ok, stale,
            error, as_of}, ...]
    - 조회는 백그라운드에서 하고 결과를 30분 보관한다. 첫 접속에서는 최대 1.5초만
      기다리고, 그때까지 없으면 docs/data/market_regime.json 값을 먼저 보여 준다.
    - force=True(새로고침 버튼)면 새로 조회하고 최대 20초 기다린다.
    """
    key = f"market_regime_{ma_window}"
    previous = _BG.peek(key)  # 현재 보관값 (직전 정상값 재사용용)
    if force:
        _BG.clear(key)
    value, _ = _BG.get(key, lambda: _compute_market_regime(ma_window, previous),
                       ttl=1800, wait=20.0 if force else 1.5, retry_after=120)
    return value if value else _regime_from_fallback_only()


def render_market_regime_table(regimes):
    """시장 국면 표를 HTML로 렌더링."""
    import html as _html
    rows_html = ""
    for r in regimes:
        if r["ok"]:
            if r["is_bull"]:
                state_html = "<span style='color:#2e7d32;font-weight:bold;'>🟢 상승장</span>"
                diff_color = "#2e7d32"
                sign = "+" if r["diff_pct"] >= 0 else "−"
            else:
                state_html = "<span style='color:#e53935;font-weight:bold;'>🔴 하락장</span>"
                diff_color = "#e53935"
                sign = "+" if r["diff_pct"] >= 0 else "−"
            price_str = f"{r['price']:,.2f}"
            ma_str = f"{r['ma']:,.2f}" if r.get("ma") is not None else "-"
            diff_str = f"{sign}{abs(r['diff_pct']):.2f}%"
            diff_cell = f"<span style='color:{diff_color};font-weight:bold;'>{diff_str}</span>"
            if r.get("stale"):
                as_of = _html.escape(str(r.get("as_of") or ""))
                state_html += (f" <span style='font-size:10px;color:#f9a825;'"
                               f" title='기준: {as_of}'>(이전값)</span>")
        else:
            err = _html.escape(str(r.get("error") or ""))
            tip = f" title='{err}'" if err else ""
            state_html = f"<span style='color:#888;'{tip}>⚪ 조회 실패</span>"
            price_str = "-"
            ma_str = "-"
            diff_cell = "<span style='color:#888;'>-</span>"
        rows_html += (
            "<tr style='border-bottom:1px solid #eee;'>"
            f"<td style='padding:8px 10px;font-weight:600;color:#333;'>{r['flag']} {r['name']}</td>"
            f"<td style='padding:8px 10px;text-align:center;'>{state_html}</td>"
            f"<td style='padding:8px 10px;text-align:right;color:#333;'>{price_str}</td>"
            f"<td style='padding:8px 10px;text-align:right;color:#64748b;'>{ma_str}</td>"
            f"<td style='padding:8px 10px;text-align:right;'>{diff_cell}</td>"
            "</tr>"
        )

    fresh_labels = sorted({r.get("as_of") for r in regimes if r.get("ok") and not r.get("stale") and r.get("as_of")})
    stale_labels = sorted({r.get("as_of") for r in regimes if r.get("ok") and r.get("stale") and r.get("as_of")})
    as_of_bits = []
    if fresh_labels:
        as_of_bits.append(f"기준 시각 {fresh_labels[-1]}")
    if stale_labels:
        as_of_bits.append("이전값 " + ", ".join(stale_labels))
    as_of_str = " · ".join(as_of_bits)

    # 전부 실패한 경우 안내 문구
    all_failed = all((not r["ok"]) for r in regimes)
    footer = ""
    if all_failed:
        footer += (
            "<div style='font-size:12px;color:#e57373;margin-top:10px;'>"
            "⚠️ 지수 데이터를 가져오지 못했습니다. 서버의 인터넷 연결(야후 파이낸스 접근)을 확인하고 "
            "'🔄 시장 국면 새로고침' 버튼을 눌러 다시 시도해 주세요.</div>"
        )
    footer += (
        "<div style='font-size:11px;color:#94a3b8;margin-top:10px;line-height:1.45;'>"
        "ℹ️ 이 표는 주요 지수의 장기 추세(200일 이동평균선)를 보여주는 참고 지표입니다. "
        "자동매매 봇의 단기 국면 필터(20일선·당일 급락 기준)와는 판정 기준이 다릅니다.</div>"
    )
    return f"""
<div style="background-color:#ffffff;border:1px solid #e0e0e0;border-radius:10px;padding:14px 14px;margin-bottom:16px;box-shadow:0 4px 6px rgba(0,0,0,0.05);">
  <div style="font-size:16px;font-weight:bold;color:#03256C;margin-bottom:4px;">
    🌐 시장 국면 <span style="font-size:12px;color:#888;font-weight:normal;">(지수 200일선 기준)</span>
  </div>
  <div style="font-size:11px;color:#94a3b8;margin-bottom:10px;">{as_of_str or ''}</div>
  <div class="table-scroll">
  <table style="width:100%;border-collapse:collapse;font-size:13px;">
    <thead>
      <tr style="border-bottom:2px solid #e0e0e0;background-color:#f8f9fa;">
        <th style="text-align:left;padding:8px 10px;color:#555;">시장</th>
        <th style="text-align:center;padding:8px 10px;color:#555;">상태</th>
        <th style="text-align:right;padding:8px 10px;color:#555;">지수</th>
        <th style="text-align:right;padding:8px 10px;color:#555;">200일선</th>
        <th style="text-align:right;padding:8px 10px;color:#555;">200일선 대비</th>
      </tr>
    </thead>
    <tbody>
      {rows_html}
    </tbody>
  </table>
  </div>
  {footer}
</div>
"""

# ── 데이터 로드 (캐시 TTL=10초) ─────────────────────────────────────────────────
@st.cache_data(ttl=10)
def get_data(_db_path: str):
    """DB에서 거래 내역을 조회한다. 캐시 적용으로 매 rerun 시 DB 연결을 방지."""
    try:
        conn = sqlite3.connect(_db_path)
        try:
            # 최근 500건만 로드하여 메모리 절약
            df = pd.read_sql(
                "SELECT * FROM trades ORDER BY timestamp DESC LIMIT 500",
                conn
            )
            return df
        finally:
            conn.close()
    except Exception:
        return pd.DataFrame()

from core.bg_cache import singleton as _singleton  # noqa: E402


def get_broker(app_key, app_secret, account_no, account_suffix, is_virtual):
    """KISBroker 인스턴스를 프로세스 수명 동안 한 번만 생성한다. 설정이 변경되면 새로 생성한다.

    백그라운드 스레드(잔고 갱신)에서도 부르므로 st.cache_resource 대신 잠금이 있는
    프로세스 전역 캐시를 쓴다. 생성에 실패하면 캐시하지 않아 다음 호출에서 다시 시도한다.
    """
    key = ("kis_broker", app_key, app_secret, account_no, account_suffix, is_virtual)
    return _singleton(key, lambda: _create_broker(app_key, app_secret, account_no,
                                                  account_suffix, is_virtual))


def _create_broker(app_key, app_secret, account_no, account_suffix, is_virtual):
    try:
        from broker.kis_api import KISBroker
        config = {
            'auth': {
                "kis_app_key": app_key,
                "kis_app_secret": app_secret,
                "kis_account_no": account_no,
                "kis_account_suffix": account_suffix,
                "kis_virtual_trading": is_virtual,
            }
        }
        if not app_key or not app_secret:
            return None
        return KISBroker(config)
    except Exception as e:
        print(f"KISBroker init error: {e}")
        return None

def _short_balance_error(detail) -> str:
    """잔고 조회 실패 사유를 화면에 띄울 짧은 문장으로 변환한다.

    원문에는 요청 URL이 포함되어 계좌번호(CANO)가 그대로 노출되므로
    절대 화면에 그대로 내보내지 않는다. 상세 원문은 서버 로그에만 남긴다.
    """
    text = str(detail)
    if "ConnectTimeout" in text or "timed out" in text or "Max retries" in text:
        return "KIS 서버에 연결할 수 없습니다 (네트워크 또는 점검)"
    if "EGW00123" in text or "token" in text.lower() or "인증" in text:
        return "KIS 인증 실패 (앱키·토큰 확인 필요)"
    return "KIS 잔고 조회에 실패했습니다"


# ── 계좌 잔고 조회 ─────────────────────────────────────────────────────────────
# 첫 접속 지연의 주원인: 잔고 캐시 파일이 2분보다 오래되면(장 마감 후·주말에는 봇이
# 갱신하지 않으므로 항상) 화면을 그리기 전에 KIS 잔고 API를 동기 호출했고, 대시보드
# 프로세스의 첫 호출에서는 KIS 브로커 생성(토큰 확인)까지 기다렸다.
# 이제 캐시 파일이 있으면 그 값을 바로 보여 주고, KIS 조회는 백그라운드에서 한다.
# 캐시 파일이 아예 없을 때(최초 1회)만 화면에서 최대 8초 기다린다.
from core.bg_cache import BG as _BG  # noqa: E402

_BALANCE_CACHE_FILE = "data/balance_cache.json"


def _read_balance_cache():
    """(cached{cash,total_assets}, cached_at datetime, positions, updated_at str) 또는 Nones."""
    import json
    if not os.path.exists(_BALANCE_CACHE_FILE):
        return None, None, None, None
    try:
        with open(_BALANCE_CACHE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        cached_at = datetime.strptime(data.get("updated_at"), "%Y-%m-%d %H:%M:%S")
        cached = {'cash': int(data['cash']), 'total_assets': int(data['total_assets'])}
        return cached, cached_at, normalize_positions(data.get('positions')), data.get('updated_at')
    except Exception:
        return None, None, None, None


def _refresh_balance_from_kis():
    """KIS 잔고를 조회해 캐시 파일을 갱신한다. 실패 시 예외. (백그라운드 스레드에서 실행)"""
    import json
    _, _, cached_positions, _ = _read_balance_cache()
    broker = get_broker(
        os.getenv('KIS_APP_KEY', ''),
        os.getenv('KIS_APP_SECRET', ''),
        os.getenv('KIS_ACCOUNT_NO', ''),
        os.getenv('KIS_ACCOUNT_SUFFIX', '01'),
        os.getenv('KIS_VIRTUAL_TRADING', 'true').lower() == 'true'
    )
    if broker is None:
        return {'unconfigured': True}
    res = broker.api.fetch_balance()
    parsed = parse_kis_balance_response(res)
    if not (parsed and parsed.get('total_assets') is not None and parsed.get('cash') is not None):
        if isinstance(res, dict) and res.get('rt_cd') == '0':
            raise RuntimeError("응답 데이터가 비어 있습니다")
        raise RuntimeError(res.get('msg1', '조회 실패') if isinstance(res, dict) else '응답 오류')
    positions = normalize_positions(parsed['positions']) or []
    updated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    # KIS 잔고 응답에는 봇의 청산 계획(목표가·손절가)이 없으므로,
    # 직전 캐시에 같은 종목의 계획이 있으면 유지한다(대시보드가 덮어쓰지 않게).
    prev_plan = {p['code']: p for p in (cached_positions or []) if p.get('code')}
    for pos in positions:
        old = prev_plan.get(pos['code'])
        if not old:
            continue
        if not pos.get('name') and old.get('name'):
            pos['name'] = old['name']
        for key in ('target_price', 'stop_price', 'trail_stop', 'plan_granularity'):
            if pos.get(key) is None and old.get(key) is not None:
                pos[key] = old[key]
    os.makedirs(os.path.dirname(_BALANCE_CACHE_FILE), exist_ok=True)
    tmp = f"{_BALANCE_CACHE_FILE}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"cash": parsed['cash'], "total_assets": parsed['total_assets'],
                   "updated_at": updated_at, "positions": positions},
                  f, ensure_ascii=False, indent=4)
    os.replace(tmp, _BALANCE_CACHE_FILE)
    return {'unconfigured': False}


@st.cache_data(ttl=10)
def get_account_balance():
    """계좌 잔고를 반환한다. 실패하더라도 항상 dict를 반환한다.

    반환 키
      cash / total_assets : 금액. 알 수 없으면 None
      status : 'live'         정상(2분 이내 값, 또는 갱신 중인 10분 이내 값)
               'stale'        최신 조회 실패 또는 오래된 값
               'error'        조회 실패 + 캐시도 없음
               'unconfigured' API 키 미설정
      as_of  : stale일 때 그 값의 기준 시각
      reason : 사용자에게 보여줄 짧은 실패 사유
      positions : 보유 포지션 목록(정규화됨). 알 수 없으면 None
      updated_at : 값이 기록된 시각 문자열
    """
    cached, cached_at, cached_positions, updated_at = _read_balance_cache()
    age = (datetime.now() - cached_at).total_seconds() if cached_at else None

    if cached is not None and age is not None and age < 120:
        return {**cached, 'positions': cached_positions, 'status': 'live',
                'as_of': None, 'reason': '', 'updated_at': updated_at}

    # 오래됐거나 없음 → 백그라운드 갱신. 캐시가 없을 때만 잠시 기다린다.
    result, _ = _BG.get("kis_balance", _refresh_balance_from_kis, ttl=60,
                        wait=0 if cached is not None else 8.0, retry_after=60)
    if result and result.get('unconfigured') and cached is None:
        return {'cash': None, 'total_assets': None, 'positions': None,
                'status': 'unconfigured', 'as_of': None,
                'reason': 'KIS 앱키·시크릿이 설정되지 않았습니다', 'updated_at': None}
    # 갱신이 막 끝났으면 새 파일을 다시 읽는다
    cached2, cached_at2, positions2, updated_at2 = _read_balance_cache()
    if cached2 is not None:
        cached, cached_at, cached_positions, updated_at = cached2, cached_at2, positions2, updated_at2
        age = (datetime.now() - cached_at).total_seconds()

    err = _BG.last_error("kis_balance")
    if err:
        print(f"Error fetching account balance: {err}")
    if cached is not None:
        if age < 120 or (age < 600 and not err):
            return {**cached, 'positions': cached_positions, 'status': 'live',
                    'as_of': None, 'reason': '', 'updated_at': updated_at}
        reason = _short_balance_error(err) if err else "잔고를 갱신하는 중입니다"
        return {**cached, 'positions': cached_positions, 'status': 'stale',
                'as_of': cached_at.strftime("%m-%d %H:%M"), 'reason': reason,
                'updated_at': updated_at}
    return {'cash': None, 'total_assets': None, 'positions': None, 'status': 'error',
            'as_of': None, 'reason': _short_balance_error(err or "잔고 조회 대기 중"),
            'updated_at': None}

# ── 로그 파일 tail (전체 읽기 방지) ────────────────────────────────────────────
def get_recent_logs(log_path="logs/trading.log", num_lines=30):
    """파일 끝에서부터 역방향으로 읽어 전체 파일 메모리 로드를 방지한다."""
    if num_lines <= 0:
        return []
    if not os.path.exists(log_path):
        return ["로그 파일이 존재하지 않습니다."]
    try:
        with open(log_path, "rb") as f:
            f.seek(0, 2)  # 파일 끝으로 이동
            file_size = f.tell()
            block_size = 8192
            lines = []
            remainder = b""
            pos = file_size
            while pos > 0 and len(lines) < num_lines:
                read_size = min(block_size, pos)
                pos -= read_size
                f.seek(pos)
                chunk = f.read(read_size) + remainder
                chunk_lines = chunk.split(b"\n")
                remainder = chunk_lines[0]
                # Count displayable lines, not newline separators or blank lines.
                decoded = [line.decode("utf-8", errors="replace").strip()
                           for line in chunk_lines[1:]]
                lines = [line for line in decoded if line] + lines
            if pos == 0 and remainder:
                first_line = remainder.decode("utf-8", errors="replace").strip()
                if first_line:
                    lines.insert(0, first_line)
            return lines[-num_lines:]
    except Exception as e:
        return [f"로그를 읽는 중 오류가 발생했습니다: {str(e)}"]

def format_logs_to_html(logs):
    formatted_lines = []
    for line in reversed(logs):
        escaped_line = line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        if " - INFO - " in escaped_line:
            if any(emoji in escaped_line for emoji in ["🔥", "🚀", "🎯", "✅", "⚡", "💎"]):
                color = "#4fc3f7"
            else:
                color = "#e0e0e0"
        elif " - WARNING - " in escaped_line or "⚠️" in escaped_line:
            color = "#ffb74d"
        elif " - ERROR - " in escaped_line or "❌" in escaped_line or "🚨" in escaped_line:
            color = "#e57373"
        else:
            color = "#f5f5f5"
        formatted_lines.append(
            f'<div style="color:{color};margin-bottom:4px;border-bottom:1px solid #2d2d2d;'
            f'padding-bottom:4px;font-family:monospace;font-size:13px;">{escaped_line}</div>'
        )
    return "".join(formatted_lines)

# ── 시장 상태 계산 (대시보드·봇 공용 market_session 로직) ────────────────────────
# 과거에는 공휴일 여부만 보고 요일(주말)을 확인하지 않아 토요일에도 '평일'로 표시했고,
# 미국 시간을 UTC-4로 고정해 표준시 기간 1시간이 어긋났다. 이제 공용 모듈이
# KST 요일·KRX 휴장일·NYSE 휴장일·미국 서머타임을 모두 반영한다.
market_status = get_market_status()
now = market_status['now_kst']
today = now.date()
kr_status = market_status['kr']
us_status = market_status['us']
is_kor_trading = kr_status['bot_active']
is_us_trading = us_status['is_open']
is_any_trading = market_status['any_trading']

# ── 데이터 로드 ─────────────────────────────────────────────────────────────────
df = get_data(db_path)

# 종목명 컬럼(name) 추가 및 배치 (Recent Trade History 출력용)
if not df.empty and 'code' in df.columns:
    df['name'] = df['code'].apply(get_stock_name)
    cols = list(df.columns)
    if 'code' in cols and 'name' in cols:
        code_idx = cols.index('code')
        # code 바로 옆에 name 컬럼 배치
        cols.insert(code_idx + 1, cols.pop(cols.index('name')))
        df = df[cols]

total_profit = df['profit'].sum() if not df.empty else 0
current_total = investment_budget + total_profit

balance_info = get_account_balance()
real_total_assets = investment_budget
real_cash = 0
account_balance_str = "조회 불가"
account_balance_note = ""

if balance_info.get('cash') is not None:
    real_cash = balance_info['cash']
    real_total_assets = balance_info['total_assets']
    account_balance_str = f"{real_cash:,}원"
    if balance_info.get('status') == 'stale':
        # 값은 보여주되 최신이 아님을 분명히 한다 (오래된 값을 현재값으로 오인 방지)
        account_balance_note = f"{balance_info['as_of']} 기준 · 최신 조회 실패"
else:
    # 캐시조차 없을 때만 금액을 비운다. 예외 원문은 계좌번호를 포함하므로 노출하지 않는다.
    real_total_assets = current_total
    account_balance_note = balance_info.get('reason', '')

# 보유 포지션(실계좌 잔고 기준) — 봇의 balance_cache.json 또는 KIS 잔고 응답에서 파싱
balance_positions = balance_info.get('positions')
balance_positions_known = balance_positions is not None
positions_summary = summarize_positions(balance_positions or [])
held_positions_count = positions_summary['count']

if is_virtual:
    system_profit = total_profit
    system_profit_label = "시스템 누적 실현손익 (모의)"
else:
    # 실전 실현손익은 총자산 변화량이 아니라 거래 기록(DB)의 손익 합계로 계산한다.
    # 총자산 변화량 방식은 계좌 입금·출금이 그대로 손익으로 오인되는 문제가 있다
    # (예: 4만원 입금 → 거래 0건인데 '실현손익 +40,000원'으로 표시).
    system_profit = total_profit
    system_profit_label = "시스템 누적 실현손익 (실전)"

# ── 사이드바 ──────────────────────────────────────────────────────────────────
status_bg = "#e8f5e9" if is_kor_trading else "#f5f5f5"
status_color = "#2e7d32" if is_kor_trading else "#555555"
trading_type_str = "모의" if is_virtual else "실전"
trading_type_color = "#2e7d32" if is_virtual else "#e53935"

# 계좌/상태 정보 패널 HTML — 사이드바를 간결하게 유지하기 위해 여기서는 렌더링하지
# 않고, '🎯 수익 도전 현황' 섹션에서 출력한다. (사이드바 스크롤 없이 메뉴 접근성 개선)
# 증권사 브랜딩/Open API 링크는 사이드바 하단의 심플 웹링크로 대체되었다.
# 폰트 스케일 통일: 제목 16px · 본문 14px · 보조 12px
account_balance_note_html = (
    f'<br><small style="color:#b45309;font-size:11px;line-height:1.3;">⚠️ {account_balance_note}</small>'
    if account_balance_note else ""
)
account_panel_html = f"""
<div style="background:#fff;border:1px solid #e2e8f0;border-radius:18px;padding:1.15rem 1.25rem;margin-bottom:1rem;box-shadow:0 5px 20px rgba(15,23,42,.04);">
<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:1rem;"><b style="font-size:15px;color:#10213a;">Trading Bot Control</b><span style="font-size:11px;background:{status_bg};color:{status_color};padding:5px 9px;border-radius:999px;font-weight:800;">● SYSTEM ONLINE</span></div>
<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:1px;background:#e2e8f0;border:1px solid #e2e8f0;border-radius:13px;overflow:hidden;">
  <div style="background:#f8fafc;padding:12px;"><small style="color:#64748b;">자동매매</small><br><b>{'⚔️ 거래 진행 중' if is_any_trading else '◷ 시장 대기 중'}</b></div>
  <div style="background:#f8fafc;padding:12px;"><small style="color:#64748b;">KIS 계좌</small><br><b>{kis_account_no}-{kis_account_suffix}</b> · <span style="color:{trading_type_color};">{trading_type_str}</span></div>
  <div style="background:#f8fafc;padding:12px;"><small style="color:#64748b;">운영 원금</small><br><b>{investment_budget:,}원</b></div>
  <div style="background:#f8fafc;padding:12px;"><small style="color:#64748b;">현재 총자산</small><br><b>{real_total_assets:,}원</b></div>
  <div style="background:#f8fafc;padding:12px;"><small style="color:#64748b;">사용 가능 현금</small><br><b>{account_balance_str}</b>{account_balance_note_html}</div>
  <div style="background:#f8fafc;padding:12px;"><small style="color:#64748b;">누적 실현손익</small><br><b style="color:{'#ef4444' if system_profit < 0 else '#10b981' if system_profit > 0 else '#10213a'};">{system_profit:+,}원</b></div>
</div>
</div>
"""

def render_positions_html(positions, summary, known, updated_at=None):
    """현재 보유 포지션을 모바일에서도 읽기 쉬운 반응형 카드 그리드로 렌더링한다."""
    import html as _html
    if not known:
        return (
            "<div style='background:#fff7ed;border:1px solid #fed7aa;border-radius:13px;"
            "padding:.85rem 1rem;color:#9a3412;font-size:.82rem;margin-bottom:1rem;line-height:1.45;'>"
            "⚠️ 보유 포지션 정보를 불러오지 못했습니다. 잠시 후 자동 새로고침되면 다시 시도합니다.</div>"
        )
    if not positions:
        return (
            "<div class='pos-card' style='background:#f8fafc;border-style:dashed;text-align:center;"
            "color:#64748b;font-size:.83rem;margin-bottom:1rem;line-height:1.5;'>"
            "현재 보유 중인 종목이 없습니다.<br>매수 신호가 발생하면 이곳에 보유 종목이 표시됩니다.</div>"
        )

    cards = []
    for p in positions:
        code = _html.escape(str(p.get('code', '')))
        name = p.get('name') or get_stock_name(p.get('code', '')) or code
        name = _html.escape(str(name))
        qty = int(p.get('qty', 0) or 0)
        avg = int(round(float(p.get('avg_price', 0) or 0)))
        cur = p.get('current_price')
        pnl = int(p.get('eval_pnl', 0) or 0)
        pct = float(p.get('pnl_pct', 0) or 0)
        eval_amount = int(round(float(p.get('eval_amount', 0) or 0)))
        target = p.get('target_price')
        stop = p.get('stop_price')
        trail = p.get('trail_stop')
        pnl_color = '#e53935' if pnl < 0 else '#2e7d32' if pnl > 0 else '#10213a'
        cur_str = f"{int(cur):,}원" if cur is not None else "—"
        target_str = f"{int(target):,}원" if target is not None else "—"
        stop_str = f"{int(stop):,}원" if stop is not None else "—"
        if p.get('plan_granularity') == 'bot':
            plan_note = "청산 계획: 봇 산출(ATR 기준)"
        elif target is not None or stop is not None:
            plan_note = "청산 계획: 기본값(장중 감시 시 ATR 기준으로 갱신될 수 있음)"
        else:
            plan_note = "청산 계획: 다음 장중 감시 시 산출"
        if trail is not None:
            plan_note += f" · 트레일링 기준 {int(trail):,}원"
        cards.append(
            "<div class='pos-card'>"
            "<div class='pos-card-head'>"
            f"<div><span class='pos-card-name'>{name}</span> "
            f"<span class='pos-card-code'>{code}</span></div>"
            f"<span class='pos-card-qty'>{qty:,}주</span>"
            "</div>"
            "<div class='pos-stats'>"
            f"<div><div class='pos-stat-label'>평단가</div><div class='pos-stat-value'>{avg:,}원</div></div>"
            f"<div><div class='pos-stat-label'>현재가</div><div class='pos-stat-value'>{cur_str}</div></div>"
            f"<div><div class='pos-stat-label'>평가손익</div><div class='pos-stat-value' style='color:{pnl_color};'>{pnl:+,}원 ({pct:+.2f}%)</div></div>"
            f"<div><div class='pos-stat-label'>평가금액</div><div class='pos-stat-value'>{eval_amount:,}원</div></div>"
            f"<div><div class='pos-stat-label'>목표가</div><div class='pos-stat-value' style='color:#2e7d32;'>{target_str}</div></div>"
            f"<div><div class='pos-stat-label'>손절가</div><div class='pos-stat-value' style='color:#e53935;'>{stop_str}</div></div>"
            "</div>"
            f"<div class='pos-card-foot'>{plan_note}</div>"
            "</div>"
        )

    sum_pnl = int(summary.get('eval_pnl', 0) or 0)
    sum_color = '#e53935' if sum_pnl < 0 else '#2e7d32' if sum_pnl > 0 else '#10213a'
    update_note = f" · 마지막 잔고 동기화 {_html.escape(str(updated_at))}" if updated_at else ""
    return (
        "<div style='background:#fff;border:1px solid #e2e8f0;border-radius:16px;"
        "padding:.95rem 1rem;margin-bottom:1rem;box-shadow:0 5px 20px rgba(15,23,42,.04);'>"
        "<div class='pos-summary'>"
        f"<span>보유 <b>{summary.get('count', 0)}종목</b></span>"
        f"<span>매입금액 <b>{int(summary.get('cost_basis', 0)):,}원</b></span>"
        f"<span>평가금액 <b>{int(summary.get('market_value', 0)):,}원</b></span>"
        f"<span>평가손익 <b style='color:{sum_color};'>{sum_pnl:+,}원 ({summary.get('pnl_pct', 0):+.2f}%)</b></span>"
        "</div>"
        f"<div class='pos-card-grid'>{''.join(cards)}</div>"
        "<div style='font-size:.64rem;color:#94a3b8;margin-top:.55rem;line-height:1.4;'>"
        f"출처: 실계좌 잔고(현재가·평가손익은 마지막 잔고 조회 기준){update_note}</div>"
        "</div>"
    )

# ── 네비게이션 메뉴 (섹션 선택) — 페이지 최상단 가로 메뉴 ──────────────────────
# URL 쿼리 파라미터에 저장된 선택값으로 초기화하여 자동 새로고침에도 유지한다.
_default_idx = 0
_qp_view = _get_query_param("view")
if _qp_view is not None:
    try:
        _i = int(_qp_view)
        if 0 <= _i < len(MENU_ITEMS):
            _default_idx = _i
    except (ValueError, TypeError):
        pass
if "nav_view" not in st.session_state:
    st.session_state["nav_view"] = MENU_ITEMS[_default_idx]

# ── 실행 커밋 배지 (우측 상단) ───────────────────────────────────────────────
# 봇이 시작할 때 data/bot_runtime.json에 남긴 커밋을 '실행 중인 커밋'으로 보고,
# GitHub main 최신 커밋과 비교한다. 같으면(또는 이후 커밋이 데이터 자동 갱신뿐이면)
# 녹색+정상 아이콘, 코드가 뒤처졌으면 빨간색+경고 아이콘, GitHub에 연결할 수 없으면
# 회색으로 표시한다. GitHub 조회는 5분 캐시(비인증 API 한도: 시간당 60회).
import html as _html  # noqa: E402
from core.build_info import (  # noqa: E402
    check_against_github, read_git_commit, read_github_repo, read_runtime_info)

_APP_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@st.cache_resource
def _dashboard_start_commit():
    """대시보드 프로세스가 시작될 때의 커밋 (봇 기록이 없을 때 대체값)."""
    return read_git_commit(_APP_DIR)


def _github_build_status(running, repo):
    """GitHub 비교는 백그라운드에서 하고 5분 보관한다. 첫 접속에서는 1초만 기다린다."""
    value, _ = _BG.get(f"github_build_{running}_{repo}",
                       lambda: check_against_github(running, repo, timeout=4.0),
                       ttl=300, wait=1.0, retry_after=60)
    return value or {"state": "unknown", "latest": None, "detail": "GitHub 최신 커밋을 확인하는 중입니다"}


_ICON_OK = ("<svg width='16' height='16' viewBox='0 0 24 24' fill='none' aria-label='정상'>"
            "<circle cx='12' cy='12' r='11' fill='#16a34a'/>"
            "<path d='M7 12.5l3.2 3.2L17 9' stroke='#fff' stroke-width='2.4' "
            "stroke-linecap='round' stroke-linejoin='round'/></svg>")
_ICON_WARN = ("<svg width='16' height='16' viewBox='0 0 24 24' fill='none' aria-label='경고'>"
              "<path d='M12 2.5L23 21.5H1L12 2.5z' fill='#dc2626'/>"
              "<path d='M12 9v5.5' stroke='#fff' stroke-width='2.4' stroke-linecap='round'/>"
              "<circle cx='12' cy='17.8' r='1.4' fill='#fff'/></svg>")
_ICON_UNKNOWN = ("<svg width='16' height='16' viewBox='0 0 24 24' fill='none' aria-label='확인 불가'>"
                 "<circle cx='12' cy='12' r='11' fill='#94a3b8'/>"
                 "<path d='M9.5 9.3a2.6 2.6 0 115 .9c-.6.9-2 1.3-2 2.8' stroke='#fff' "
                 "stroke-width='2.2' stroke-linecap='round'/>"
                 "<circle cx='12.5' cy='17.3' r='1.3' fill='#fff'/></svg>")


def _build_badge_html():
    _rt = read_runtime_info(os.path.join(_APP_DIR, "data", "bot_runtime.json")) or {}
    _running = _rt.get("commit") or _dashboard_start_commit()
    _who = "봇 실행" if _rt.get("commit") else "실행"
    _repo = read_github_repo(_APP_DIR)
    _status = _github_build_status(_running, _repo)
    _state = _status.get("state")
    _short = (_running or "")[:7] or "알 수 없음"
    _latest = (_status.get("latest") or "")[:7]
    if _state == "ok":
        _cls, _icon, _extra = "ok", _ICON_OK, ""
    elif _state in ("outdated", "diverged", "missing"):
        _cls, _icon = "warn", _ICON_WARN
        _extra = f" · 최신 {_latest}" if _latest else ""
    else:
        _cls, _icon, _extra = "unknown", _ICON_UNKNOWN, ""
    _title = _html.escape(f"{_status.get('detail', '')}"
                          + (f" (GitHub main 최신: {_latest})" if _latest else ""), quote=True)
    _href = (f"https://github.com/{_html.escape(_repo, quote=True)}/commit/{_running}"
             if _running else f"https://github.com/{_html.escape(_repo, quote=True)}")
    return (f"<a class='build-badge {_cls}' href='{_href}' target='_blank' title='{_title}'>"
            f"<span class='build-label'>{_who}</span><code>{_short}</code>"
            f"<span class='build-extra'>{_extra}</span>{_icon}</a>")


try:
    _badge_html = _build_badge_html()
except Exception as _badge_err:  # noqa: BLE001 — 배지 오류로 대시보드가 멈추면 안 된다
    _badge_html = (f"<span class='build-badge unknown' title='{_html.escape(str(_badge_err), quote=True)}'>"
                   f"<span class='build-label'>실행 커밋</span><code>확인 불가</code>{_ICON_UNKNOWN}</span>")

# ── 상단 바: 브랜드 · 외부 링크 · 실행 커밋 배지 ───────────────────────────────
st.markdown(
    f"""
    <div class="topbar">
      <a class="topbar-brand" href="/" target="_self">
        <span class="brand-icon">↗</span><span class="topbar-name">QuantFlow</span>
        <span class="topbar-caption">AI TRADING SYSTEM</span>
      </a>
      <div class="topbar-right">
        <span class="topbar-live"><span class="live-dot"></span>{now.strftime('%m.%d %H:%M')}</span>
        <a class="topbar-link" href="https://leemgs.github.io/stock-quant-trader-kis/" target="_blank">🏠 홈페이지</a>
        <a class="topbar-link" href="https://apiportal.koreainvestment.com/" target="_blank">🏦 KIS API</a>
        {_badge_html}
      </div>
    </div>
    """,
    unsafe_allow_html=True
)

# ── 상단 메뉴(가로 탭) + 새로고침 간격 ─────────────────────────────────────────
# 좌측 사이드바 대신 페이지 맨 위 가로 메뉴로 섹션을 고른다(본문 폭을 넓게 쓴다).
# 선택값과 새로고침 간격은 URL 쿼리 파라미터(view, refresh)로 유지된다.
try:
    _cur_rate = int(_get_query_param("refresh", "30"))
except (ValueError, TypeError):
    _cur_rate = 30
_cur_rate = min(600, max(5, _cur_rate))
_refresh_options = sorted({5, 10, 15, 30, 60, 120, 300, 600, _cur_rate})

_nav_col, _refresh_col = st.columns([7, 1.25])
with _nav_col:
    selected_menu = st.radio(
        "메뉴 선택", MENU_ITEMS, key="nav_view", horizontal=True, label_visibility="collapsed"
    )
with _refresh_col:
    refresh_rate = st.selectbox(
        "새로고침", _refresh_options, index=_refresh_options.index(_cur_rate),
        format_func=lambda v: f"⟳ {v}초" if v < 60 else f"⟳ {v // 60}분",
        label_visibility="collapsed", help="자동 새로고침 간격",
    )
# 현재 선택을 쿼리 파라미터에 반영 (다음 자동 새로고침 시 복원용)
_set_query_param("view", str(MENU_ITEMS.index(selected_menu)))
if refresh_rate != _cur_rate:
    _set_query_param("refresh", str(refresh_rate))

# ── 공통 계산 (요약 KPI 및 각 섹션 공용) ──────────────────────────────────────
INITIAL_SEED = investment_budget
INVESTMENT_PERIOD_MONTH = int(os.getenv('INVESTMENT_PERIOD_MONTH', '1'))
INVESTMENT_INCOME_GOAL = float(os.getenv('INVESTMENT_INCOME_GOAL', '100000'))
TARGET_GOAL = INVESTMENT_INCOME_GOAL

if not is_virtual:
    display_profit = system_profit
    display_current_total = real_total_assets
else:
    display_profit = df['profit'].sum() if not df.empty else 0.0
    display_current_total = INITIAL_SEED + display_profit

if not df.empty:
    total_trades = len(df)
    decided_profits = pd.to_numeric(df['profit'], errors='coerce').dropna()
    decided_profits = decided_profits[decided_profits != 0]
    win_rate = (decided_profits > 0).mean() * 100 if not decided_profits.empty else 0.0
    decided_count = int(len(decided_profits))
    buy_count = len(df[df['type'].str.upper() == 'BUY']) if 'type' in df.columns else 0
    sell_count = len(df[df['type'].str.upper() == 'SELL']) if 'type' in df.columns else 0
else:
    total_trades = 0
    win_rate = 0.0
    decided_count = 0
    buy_count = 0
    sell_count = 0

unfilled_buy = 0
unfilled_sell = 0

# ── 메인 콘텐츠 ───────────────────────────────────────────────────────────────
# 선택 메뉴별 인포그래픽 설명. 사용자가 데이터의 의미를 즉시 이해하도록 한다.
MENU_DESCRIPTIONS = {
    MENU_ITEMS[0]: ("GLOBAL SIGNAL MAP", "글로벌 시장 국면", "주요 지수와 200일 이동평균선으로 시장의 위험 온도를 한눈에 확인합니다."),
    MENU_ITEMS[1]: ("GOAL TRACKER", "수익 도전 현황", "운영 자산, 실현 손익, 목표까지의 여정을 실시간으로 추적합니다."),
    MENU_ITEMS[2]: ("PERFORMANCE", "누적 자산 곡선", "거래가 쌓일수록 변화하는 전략의 누적 성과를 시각화합니다."),
    MENU_ITEMS[3]: ("TRADE INTELLIGENCE", "최근 거래 기록", "체결 내역과 승률 흐름을 함께 살펴보고 전략의 품질을 진단합니다."),
    MENU_ITEMS[4]: ("ALLOCATION MAP", "손익 히트맵", "종목별 수익 기여도와 손실 집중 구간을 면적으로 비교합니다."),
    MENU_ITEMS[5]: ("AI COPILOT", "Gemini 투자 인사이트", "최근 매매 데이터를 AI로 복기해 다음 의사결정에 활용합니다."),
    MENU_ITEMS[6]: ("SYSTEM OBSERVABILITY", "시스템 활동 로그", "자동매매 엔진의 상태와 이벤트를 실시간으로 모니터링합니다."),
    MENU_ITEMS[7]: ("WEEKLY REVIEW", "주간 자동매매 분석", "한 주(월~일) 매매를 승률·손익·종목·시간대·청산 사유로 나눠 로직 개선 근거를 정리합니다. 설정은 자동으로 바꾸지 않습니다."),
}

# 헤더와 KPI를 반응형 인포그래픽 카드로 구성한다.
_profit_color = '#e53935' if display_profit < 0 else '#2e7d32' if display_profit > 0 else '#333'
# Goal Progress: 상단 KPI와 아래 수익 도전 진행 바가 같은 기준을 쓰도록 한 번만 계산한다.
#   목표 자산 = 운영 원금 + 목표 수익금, 진행률 = (현재 총자산 - 운영 원금) / 목표 수익금
# (과거에는 KPI는 실현손익/목표수익금, 진행 바는 총자산/목표수익금을 썼고 목표해석도 달라 모순되었다.)
goal_progress = compute_goal_progress(display_current_total, INITIAL_SEED, TARGET_GOAL)
_goal_pct = goal_progress['progress_pct']
_goal_color = '#e53935' if _goal_pct < 0 else '#2e7d32' if _goal_pct > 0 else '#333'

if decided_count > 0:
    _win_value_html = f"{win_rate:.1f}<small style='font-size:.7rem;color:#64748b'>%</small>"
    _win_note = f"확정 손익 거래 {decided_count}건 기준"
else:
    _win_value_html = "—"
    _win_note = "확정 손익 거래 없음"

_holding_note = f" · 보유 {held_positions_count}종목" if balance_positions_known and held_positions_count > 0 else ""

st.markdown(
    f"""
<div class="kpi-grid">
  <div class="kpi-card"><div class="kpi-label">▦ Total Trades</div><div class="kpi-value">{total_trades:,}<small style="font-size:.7rem;color:#64748b"> 건</small></div><div class="kpi-note">매수 {buy_count} · 매도 {sell_count} · 미체결 {unfilled_buy + unfilled_sell}{_holding_note}</div></div>
  <div class="kpi-card"><div class="kpi-label">◎ Win Rate</div><div class="kpi-value">{_win_value_html}</div><div class="kpi-note">{_win_note}</div></div>
  <div class="kpi-card"><div class="kpi-label">↗ Realized P/L</div><div class="kpi-value" style="color:{_profit_color};">{display_profit:+,.0f}<small style="font-size:.7rem"> 원</small></div><div class="kpi-note">누적 실현 손익</div></div>
  <div class="kpi-card"><div class="kpi-label">◈ Goal Progress</div><div class="kpi-value" style="color:{_goal_color};">{_goal_pct:.1f}<small style="font-size:.7rem">%</small></div><div class="kpi-note">목표 수익 {TARGET_GOAL:,.0f}원 · 목표 자산 {goal_progress['target_assets']:,.0f}원</div></div>
</div>
<div class="section-heading"><div class="section-icon">{selected_menu.split()[0]}</div><div><h2 class="section-title">{MENU_DESCRIPTIONS[selected_menu][1]}</h2><p class="section-copy">{MENU_DESCRIPTIONS[selected_menu][2]}</p></div></div>
""",
    unsafe_allow_html=True
)

# ── 선택된 메뉴에 해당하는 섹션만 렌더링 (스크롤 최소화) ──────────────────────
if selected_menu == "🌐 시장 국면":
    _regime_col1, _regime_col2 = st.columns([5, 1])
    with _regime_col2:
        _force_regime = st.button("🔄 시장 국면 새로고침", use_container_width=True,
                                  help="지수 데이터를 강제로 다시 조회합니다.")
    _regimes = get_market_regime(force=_force_regime)
    st.markdown(render_market_regime_table(_regimes), unsafe_allow_html=True)

elif selected_menu == "🎯 수익 도전 현황":
    # 계좌/봇 상태 정보 패널 (사이드바에서 이전됨)
    st.markdown(account_panel_html, unsafe_allow_html=True)
    # 통일된 폰트 스케일(제목 16px · 본문 14px)로 렌더링 — Streamlit 기본 제목/본문 크기 편차 제거
    st.markdown(
        f"<h4 style='margin:0 0 8px 0;font-size:16px;'>🎯 {INVESTMENT_PERIOD_MONTH}개월 수익 도전 "
        f"({INITIAL_SEED:,}원 → {goal_progress['target_assets']:,.0f}원)</h4>",
        unsafe_allow_html=True
    )
    st.progress(goal_progress['bar_fraction'])
    _gain_color = '#e53935' if goal_progress['asset_gain'] < 0 else '#2e7d32' if goal_progress['asset_gain'] > 0 else '#10213a'
    if goal_progress['achieved']:
        _goal_detail = "🎉 <b style='color:#2e7d32;'>목표 자산 달성!</b>"
    else:
        _goal_detail = (
            f"진행률 <b>{_goal_pct:.1f}%</b> · 원금 {INITIAL_SEED:,}원 대비 "
            f"<b style='color:{_gain_color};'>{goal_progress['asset_gain']:+,.0f}원</b> · "
            f"목표 수익까지 <b>{goal_progress['remaining_profit']:,.0f}원</b> 남음"
        )
    st.markdown(
        f"<p style='font-size:14px;margin:6px 0 2px 0;'>현재 총 자산: <b>{display_current_total:,.0f}원</b> "
        f"/ 목표 자산: <b>{goal_progress['target_assets']:,.0f}원</b> "
        f"<span style='color:#64748b;font-size:12px;'>(운영 원금 {INITIAL_SEED:,}원 + 목표 수익 {TARGET_GOAL:,.0f}원)</span></p>"
        f"<p style='font-size:13px;margin:0 0 10px 0;color:#475569;line-height:1.5;'>{_goal_detail}</p>",
        unsafe_allow_html=True
    )

    # ── 현재 보유 포지션 (실계좌 잔고 기준) ────────────────────────────────
    st.markdown(
        "<h4 style='margin:.6rem 0 8px 0;font-size:16px;'>📦 현재 보유 포지션 "
        "<span style='font-size:12px;color:#64748b;font-weight:400;'>실계좌 잔고 동기화 기준</span></h4>",
        unsafe_allow_html=True
    )
    st.markdown(
        render_positions_html(
            balance_positions or [], positions_summary, balance_positions_known,
            balance_info.get('updated_at')
        ),
        unsafe_allow_html=True
    )

    # ── 설정 및 정보 (사이드바에서 이전됨) ──────────────────────────────────
    st.divider()
    st.markdown("<h4 style='margin:0 0 8px 0;font-size:16px;'>⚙️ 설정 및 정보</h4>", unsafe_allow_html=True)

    # 실전 모드 손익 초기화
    # 외부에서 열람하는 대시보드라 실거래 기록 삭제는 기본으로 막는다.
    # 꼭 필요할 때만 .env에 DASHBOARD_ALLOW_LIVE_RESET=true를 넣고 대시보드를 재시작한다.
    _allow_live_reset = os.getenv('DASHBOARD_ALLOW_LIVE_RESET', 'false').lower() == 'true'
    if not is_virtual and not _allow_live_reset:
        st.caption("실전 손익 초기화는 꺼져 있습니다. (.env의 DASHBOARD_ALLOW_LIVE_RESET=true로 켤 수 있음)")
    if not is_virtual and _allow_live_reset:
        if 'show_reset_confirm' not in st.session_state:
            st.session_state['show_reset_confirm'] = False
        if not st.session_state['show_reset_confirm']:
            if st.button("실전 손익 초기화 🔄", help="실전 거래 기록(DB)을 비워 누적 실현손익을 0원으로 리셋합니다."):
                st.session_state['show_reset_confirm'] = True
                st.rerun()
        else:
            st.warning("기존 실현 손익액이 0원으로 완전히 초기화됩니다. 정말 수행하시겠습니까?")
            _rc1, _rc2, _sp = st.columns([1, 1, 4])
            with _rc1:
                if st.button("예", use_container_width=True):
                    try:
                        from core.database import TradeDatabase
                        db = TradeDatabase("data/trading_history_real.db")
                        # 지우기 전에 백업본을 남긴다 (data/backup/)
                        import shutil as _shutil
                        os.makedirs("data/backup", exist_ok=True)
                        _shutil.copy2(db.db_path, os.path.join(
                            "data/backup",
                            f"trading_history_real_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"))
                        with sqlite3.connect(db.db_path) as conn:
                            conn.execute("DELETE FROM trades")
                            conn.commit()
                    except Exception as e:
                        print(f"Error clearing real trades DB: {e}")
                    get_data.clear()
                    st.session_state['show_reset_confirm'] = False
                    st.success("초기화 완료!")
                    st.rerun()
            with _rc2:
                if st.button("아니오", use_container_width=True):
                    st.session_state['show_reset_confirm'] = False
                    st.rerun()

    # 거래 시간 안내 — 공용 market_session 판정 결과를 그대로 표시한다.
    # 토요일/공휴일에는 '주말 휴장'/'공휴일 휴장'으로 정확히 표시된다.
    expander_title = format_market_status_title(market_status)
    with st.expander(expander_title):
        _kr_note = kr_status['status_label']
        if kr_status.get('holiday_name'):
            _kr_note += f" ({kr_status['holiday_name']})"
        _us_note = us_status['status_label']
        if us_status.get('holiday_name'):
            _us_note += f" ({us_status['holiday_name']})"
        st.markdown(
            f"<div style='font-size:12px;color:#475569;margin-bottom:6px;line-height:1.5;'>"
            f"오늘 {now.strftime('%Y-%m-%d')} ({kr_status['weekday_name']}) · "
            f"한국 <b>{_kr_note}</b> · 미국 <b>{_us_note}</b> "
            f"<span style='color:#94a3b8;'>(미국 현지 {us_status['eastern_now'].strftime('%m-%d %H:%M')})</span></div>"
            + MARKET_HOURS_TABLE_HTML,
            unsafe_allow_html=True
        )

elif selected_menu == "📈 누적 자산 곡선":
    st.subheader("📈 누적 자산 곡선")
    if not df.empty:
        df_chart = df[['timestamp', 'profit']].copy()
        df_chart['timestamp'] = pd.to_datetime(df_chart['timestamp'])
        df_chart = df_chart.sort_values('timestamp')
        df_chart['cum_profit'] = df_chart['profit'].cumsum()
        df_chart['timestamp'] = df_chart['timestamp'].dt.strftime('%Y-%m-%d %H:%M:%S')
        fig_curve = px.line(df_chart, x='timestamp', y='cum_profit', title='누적 실현 손익 추이 (원)')
        fig_curve.update_yaxes(title_text='누적 손익 (원)')
        st.plotly_chart(fig_curve, use_container_width=True)
        del fig_curve  # 즉시 해제하여 메모리 절약
    else:
        st.warning("아직 거래 내역이 없습니다. 시스템이 거래를 시작하면 차트가 활성화됩니다.")

elif selected_menu == "📋 최근 거래 내역":
    col_trade_title, col_trade_btn = st.columns([3, 1.2])
    with col_trade_title:
        st.subheader("📋 최근 거래 내역")
    if not df.empty:
        with col_trade_btn:
            csv_data = df.to_csv(index=False).encode('utf-8')
            st.download_button(
                label="CSV 다운로드 💾",
                data=csv_data,
                file_name=f"trade_history_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
                mime="text/csv",
                use_container_width=True
            )
        st.dataframe(df.sort_values('timestamp', ascending=False).head(20), use_container_width=True)

        # 출력 테이블과 동일한 거래 데이터를 기반으로 자동매매 성과를 요약한다.
        # 보합 거래는 별도로 표시하며 승률은 방향이 결정된 거래(수익/손실)만으로 계산한다.
        from analytics.trade_win_rate import build_win_rate_data

        outcome_df, win_rate_timeline = build_win_rate_data(df)
        wins = int(outcome_df.loc[outcome_df['결과'] == '수익', '거래 수'].iloc[0])
        losses = int(outcome_df.loc[outcome_df['결과'] == '손실', '거래 수'].iloc[0])
        breakeven = int(outcome_df.loc[outcome_df['결과'] == '보합', '거래 수'].iloc[0])
        decided_trades = wins + losses
        auto_win_rate = wins / decided_trades * 100 if decided_trades else 0.0

        st.divider()
        st.subheader("🎯 자동매매 승률 현황")
        st.caption("Recent Trade History 전체 조회 데이터 기준 · 승률 = 수익 거래 ÷ (수익 + 손실 거래)")
        metric_win_rate, metric_wins, metric_losses, metric_breakeven = st.columns(4)
        metric_win_rate.metric("자동매매 승률", f"{auto_win_rate:.1f}%" if decided_trades else "—")
        metric_wins.metric("수익 거래", f"{wins}건")
        metric_losses.metric("손실 거래", f"{losses}건")
        metric_breakeven.metric("보합 거래", f"{breakeven}건")

        chart_outcomes, chart_trend = st.columns([1, 2])
        with chart_outcomes:
            fig_outcomes = px.pie(
                outcome_df,
                names='결과',
                values='거래 수',
                hole=0.58,
                color='결과',
                color_discrete_map={'수익': '#2e7d32', '손실': '#e53935', '보합': '#9e9e9e'},
                title='거래 결과 구성',
            )
            fig_outcomes.update_traces(textinfo='label+value', hovertemplate='%{label}: %{value}건 (%{percent})<extra></extra>')
            fig_outcomes.update_layout(margin=dict(l=10, r=10, t=50, b=10), legend_title_text='결과')
            st.plotly_chart(fig_outcomes, use_container_width=True)

        with chart_trend:
            if not win_rate_timeline.empty:
                fig_win_rate = px.line(
                    win_rate_timeline,
                    x='거래 번호',
                    y='누적 승률',
                    markers=True,
                    title='거래 진행에 따른 누적 승률',
                    hover_data={'timestamp': True, '거래 번호': True, '누적 승률': ':.1f'},
                )
                fig_win_rate.add_hline(
                    y=50,
                    line_dash='dash',
                    line_color='#9e9e9e',
                    annotation_text='50% 기준선',
                )
                fig_win_rate.update_yaxes(range=[0, 100], ticksuffix='%')
                fig_win_rate.update_layout(margin=dict(l=10, r=10, t=50, b=10))
                st.plotly_chart(fig_win_rate, use_container_width=True)
            else:
                st.info("수익 또는 손실이 확정된 거래가 생기면 누적 승률 추이가 표시됩니다.")

        del fig_outcomes
        if 'fig_win_rate' in locals():
            del fig_win_rate
    else:
        st.warning("아직 거래 내역이 없습니다. 시스템이 거래를 시작하면 상세 내역이 활성화됩니다.")
        if balance_positions_known and held_positions_count > 0:
            st.info(
                f"현재 보유 중인 {held_positions_count}종목(합계 평가손익 "
                f"{positions_summary['eval_pnl']:+,}원)은 사이드바의 '🎯 수익 도전 현황' 메뉴 → "
                "'📦 현재 보유 포지션'에서 확인할 수 있습니다."
            )

elif selected_menu == "🔥 종목별 손익":
    st.subheader("🔥 종목별 손익")
    if not df.empty:
        df_group = df.groupby('code', as_index=False)['profit'].sum()
        df_group['abs_profit'] = df_group['profit'].abs().fillna(0)
        # To avoid ZeroDivisionError in plotly's weighted average when weights sum to zero for any group,
        # we ensure abs_profit is at least a small positive number.
        df_group.loc[df_group['abs_profit'] <= 0, 'abs_profit'] = 1e-5
        fig_heat = px.treemap(df_group, path=['code'], values='abs_profit', color='profit',
                              color_continuous_scale='RdYlGn', title='종목별 수익 기여도',
                              hover_data=['profit'])
        st.plotly_chart(fig_heat, use_container_width=True)
        del fig_heat  # 즉시 해제
    else:
        st.warning("아직 거래 내역이 없습니다. 시스템이 거래를 시작하면 히트맵이 활성화됩니다.")

elif selected_menu == "🤖 AI 투자 인사이트":
    st.subheader("🤖 AI 투자 인사이트")
    st.caption("Google Gemini로 최근 매매를 복기합니다. (`.env`의 GEMINI_API_KEY 필요)")
    st.caption("ℹ️ 이 화면에서는 생성 중 결과 유실을 막기 위해 자동 새로고침이 일시 중지됩니다.")

    col_gen, col_clear = st.columns([1, 1])
    with col_gen:
        gen_clicked = st.button("AI 매매 복기 생성", use_container_width=True)
    with col_clear:
        if st.button("결과 지우기", use_container_width=True):
            st.session_state.pop('ai_review', None)
            st.rerun()

    if gen_clicked:
        from analytics.ai_journal import AITradingJournal
        api_key = os.getenv("GEMINI_API_KEY", "")
        with st.spinner("AI가 오늘의 매매를 분석 중입니다... (모델에 따라 최대 1~2분 소요될 수 있습니다)"):
            journal = AITradingJournal(api_key)
            review = journal.generate_review(df, "Nasdaq: +1.2%, USD/KRW: -0.5%")
        # 결과를 세션에 저장하여 재실행(rerun)에도 유지 (생성에 오래 걸려도 소실 방지)
        st.session_state['ai_review'] = review

    # 저장된 결과가 있으면 표시 (버튼을 다시 누르지 않아도 유지됨)
    review = st.session_state.get('ai_review')
    if review:
        # 실패 원인이 특정되도록 메시지 접두어(❌/⚠️)에 따라 심각도 표시
        if review.startswith("❌"):
            st.error(review)
        elif review.startswith("⚠️"):
            st.warning(review)
        else:
            st.success(review)

elif selected_menu == "📊 주간 분석":
    # 봇의 로컬 거래 기록(sqlite)만 읽으므로 빠르다. 분석만 하고 설정은 바꾸지 않는다.
    from core.weekly_report import (
        analyze_week, build_report_markdown, load_trades, week_label, week_start_of)
    _now_naive = now.replace(tzinfo=None)
    _wk_trades = load_trades(db_path, since=_now_naive - timedelta(days=7 * 12))
    _this_week = week_start_of(_now_naive)
    _weeks = [_this_week - timedelta(days=7 * i) for i in range(8)]
    _wk_labels = [("이번 주 · " if i == 0 else "지난주 · " if i == 1 else "") + week_label(w)
                  for i, w in enumerate(_weeks)]
    _wk_idx = st.selectbox("분석할 주", list(range(len(_weeks))), index=1,
                           format_func=lambda i: _wk_labels[i], key="weekly_pick")
    _wk = _weeks[_wk_idx]
    _cur = analyze_week(_wk_trades, _wk)
    _prev = analyze_week(_wk_trades, _wk - timedelta(days=7))

    def _won(v):
        return "—" if v is None else f"{v:+,.0f}<small style='font-size:.7rem'> 원</small>"

    _pnl_color = '#e53935' if _cur['pnl'] < 0 else '#2e7d32' if _cur['pnl'] > 0 else '#333'
    _pnl_delta = _cur['pnl'] - _prev['pnl']
    _wr = "—" if _cur['win_rate'] is None else f"{_cur['win_rate']:.1f}<small style='font-size:.7rem'>%</small>"
    _pf = "—" if _cur['profit_factor'] is None else f"{_cur['profit_factor']:.2f}"
    _hold = "—" if _cur['avg_hold_min'] is None else f"{_cur['avg_hold_min']:.0f}분"
    _prev_wr = "—" if _prev['win_rate'] is None else f"{_prev['win_rate']:.1f}%"
    _avg_w = "—" if _cur['avg_win'] is None else f"{_cur['avg_win']:+,.0f}원"
    _avg_l = "—" if _cur['avg_loss'] is None else f"{_cur['avg_loss']:+,.0f}원"
    st.markdown(
        f"""
<div class="kpi-grid">
  <div class="kpi-card"><div class="kpi-label">청산</div><div class="kpi-value">{_cur['closed']}<small style="font-size:.7rem;color:#64748b"> 건</small></div><div class="kpi-note">수익 {_cur['wins']} · 손실 {_cur['losses']} · 신규 매수 {_cur['buys']}</div></div>
  <div class="kpi-card"><div class="kpi-label">승률</div><div class="kpi-value">{_wr}</div><div class="kpi-note">지난주 {_prev_wr}</div></div>
  <div class="kpi-card"><div class="kpi-label">실현 손익</div><div class="kpi-value" style="color:{_pnl_color};">{_won(_cur['pnl'])}</div><div class="kpi-note">지난주 대비 {_pnl_delta:+,.0f}원</div></div>
  <div class="kpi-card"><div class="kpi-label">손익비 · 평균 보유</div><div class="kpi-value">{_pf}</div><div class="kpi-note">평균 수익 {_avg_w} · 평균 손실 {_avg_l} · 보유 {_hold}</div></div>
</div>
""",
        unsafe_allow_html=True,
    )

    st.markdown("##### 💡 개선 힌트")
    if _cur['hints']:
        st.markdown("\n".join(f"- {h}" for h in _cur['hints']))
    else:
        st.caption("특이사항이 없습니다.")
    if _cur['closed'] == 0:
        st.info("이 주에는 청산된 매매가 없습니다. 거래가 쌓이면 종목·시간대·청산 사유별 분석이 표시됩니다.")
    else:
        _tab_cols = st.columns(3)
        for _col, (_title, _key) in zip(_tab_cols, (("종목별", "by_symbol"), ("진입 시간대별", "by_hour"),
                                                    ("청산 사유별", "by_exit"))):
            with _col:
                st.markdown(f"**{_title}**")
                _rows = _cur[_key]
                if not _rows:
                    st.caption("데이터 없음")
                    continue
                _df_g = pd.DataFrame([{
                    "구분": (f"{get_stock_name(r['key'])}({r['key']})" if _key == "by_symbol" else r['key']),
                    "건수": r['trades'], "승률": f"{r['win_rate']:.0f}%", "손익(원)": f"{r['pnl']:+,.0f}",
                } for r in _rows])
                st.dataframe(_df_g, use_container_width=True, hide_index=True)

    # 최근 8주 추이
    _trend = [analyze_week(_wk_trades, w) for w in reversed(_weeks)]
    if any(t['closed'] for t in _trend):
        _df_t = pd.DataFrame([{"주": t['key'], "실현 손익": t['pnl'], "청산": t['closed'],
                               "승률": t['win_rate'] if t['win_rate'] is not None else 0} for t in _trend])
        fig_week = px.bar(_df_t, x="주", y="실현 손익", text="청산", title="최근 8주 실현 손익 (막대 위 숫자: 청산 건수)",
                          color=_df_t["실현 손익"].apply(lambda v: "수익" if v > 0 else "손실" if v < 0 else "0"),
                          color_discrete_map={"수익": "#2e7d32", "손실": "#e53935", "0": "#9e9e9e"})
        fig_week.update_layout(margin=dict(l=10, r=10, t=50, b=10), showlegend=False)
        st.plotly_chart(fig_week, use_container_width=True)
        del fig_week

    # 월요일 자동 리포트(봇이 data/reports/에 저장)
    _rep_dir = os.path.join("data", "reports")
    _reports = sorted([f for f in os.listdir(_rep_dir) if f.startswith("weekly_") and f.endswith(".md")],
                      reverse=True) if os.path.isdir(_rep_dir) else []
    with st.expander(f"📁 월요일 자동 리포트 ({len(_reports)}개)"):
        st.caption("봇이 매주 월요일 08:00(KST) 이후 지난주 리포트를 data/reports/에 저장하고 Slack으로 요약을 보냅니다.")
        if _reports:
            _pick = st.selectbox("리포트", _reports, key="weekly_report_file")
            try:
                with open(os.path.join(_rep_dir, _pick), "r", encoding="utf-8") as _rf:
                    _rtext = _rf.read()
                st.markdown(_rtext)
                st.download_button("리포트 내려받기 (.md)", _rtext, file_name=_pick, mime="text/markdown")
            except Exception as _re:
                st.caption(f"리포트를 읽지 못했습니다: {_re}")
        else:
            st.download_button("이 화면 내용을 리포트로 내려받기 (.md)", build_report_markdown(_cur, _prev),
                               file_name=f"weekly_{_cur['key']}.md", mime="text/markdown")

elif selected_menu == "🖥️ 시스템 로그":
    col_log_title, col_log_btn = st.columns([4, 1])
    with col_log_title:
        st.subheader("🖥️ System Activity Logs (실시간 시스템 로그)")
    with col_log_btn:
        log_file_path = "logs/trading.log"
        if os.path.exists(log_file_path):
            try:
                # 전체 파일을 메모리로 읽지 않고 최근 5,000줄만 다운로드한다.
                log_content = "\n".join(get_recent_logs(log_file_path, 5000))
                st.download_button(
                    label="로그 다운로드 💾",
                    data=log_content,
                    file_name=f"trading_log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt",
                    mime="text/plain",
                    use_container_width=True
                )
            except Exception:
                pass

    log_lines = get_recent_logs()
    formatted_html = format_logs_to_html(log_lines)
    log_box_html = f"""
<div style="
    background-color:#1e1e1e;
    padding:12px;
    border-radius:8px;
    height:60vh;
    min-height:320px;
    max-height:560px;
    overflow-y:auto;
    -webkit-overflow-scrolling:touch;
    border:1px solid #333;
    box-shadow:inset 0 0 10px rgba(0,0,0,0.5);
">
    {formatted_html}
</div>
<p style="font-size:11px;color:#888;margin-top:5px;text-align:right;">※ 최신 로그가 상단에 표시됩니다. (새로고침 간격: {refresh_rate}초)</p>
"""
    st.markdown(log_box_html, unsafe_allow_html=True)

# ── 메모리 정리 후 자동 새로고침 ─────────────────────────────────────────────
gc.collect()

# ⚠️ 자동 새로고침은 iframe 내부 JS 타이머로 구현한다.
#
# 과거의 `<meta http-equiv="refresh">` 방식은 브라우저가 한 번 파싱하면 리로드를
# '예약'해 버려서, 다른 화면(예: 로그)에서 타이머가 걸린 뒤 사이드바로 Gemini AI
# 화면에 진입(soft rerun)하면 태그를 지워도 예약된 리로드가 취소되지 않아 복기 생성
# 도중 페이지가 리로드되는 문제가 있었다.
#
# components.html로 만든 iframe의 setTimeout은, 해당 컴포넌트가 다음 실행에서
# 렌더링되지 않으면(=Gemini 화면) iframe이 DOM에서 제거되며 타이머도 함께 취소된다.
# 따라서 Gemini AI 화면에서는 생성이 아무리 오래 걸려도 리로드되지 않는다.
if selected_menu != "🤖 AI 투자 인사이트":
    import streamlit.components.v1 as _components
    _components.html(
        f"""
        <script>
          (function() {{
            var delay = {int(refresh_rate) * 1000};
            var pwin = window.parent;
            try {{
              var pdoc = pwin.document;
              // 이전 iframe이 남긴 타이머·이벤트 리스너 정리(메뉴 전환 시 누적 방지)
              if (pwin.__qfRefreshTimer) clearTimeout(pwin.__qfRefreshTimer);
              if (pwin.__qfRefreshHandler) {{
                ['pointerdown', 'touchstart', 'keydown'].forEach(function (ev) {{
                  pdoc.removeEventListener(ev, pwin.__qfRefreshHandler, true);
                }});
              }}
              var timer = null;
              function schedule() {{
                if (pwin.__qfRefreshTimer) clearTimeout(pwin.__qfRefreshTimer);
                pwin.__qfRefreshTimer = setTimeout(function () {{
                  pwin.location.reload();
                }}, delay);
              }}
              // 모바일에서 메뉴·슬라이더·버튼을 조작하는 중(터치/입력)에는
              // 새로고침을 미루고, 마지막 조작 후 delay초가 지나면 다시 예약한다.
              pwin.__qfRefreshHandler = schedule;
              ['pointerdown', 'touchstart', 'keydown'].forEach(function (ev) {{
                pdoc.addEventListener(ev, schedule, true);
              }});
              schedule();
            }} catch (e) {{
              setTimeout(function () {{
                pwin.location.reload();
              }}, delay);
            }}
          }})();
        </script>
        """,
        height=0,
    )
