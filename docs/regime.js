// 시장 국면 대시보드 — docs/data/market_regime.json 을 fetch 하여 표로 렌더링.
// GitHub Actions 크론(2시간마다)이 JSON을 갱신하므로, 이 페이지는 순수 정적(브라우저)에서 동작한다.

function escHtml(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
  });
}

function fmtNum(n) {
  if (n === null || n === undefined || isNaN(Number(n))) return "-";
  return Number(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function fmtPct(n) {
  if (n === null || n === undefined || isNaN(Number(n))) return "-";
  const v = Number(n);
  const sign = v >= 0 ? "+" : "−";
  return sign + Math.abs(v).toFixed(2) + "%";
}

function renderRegime(data) {
  const body = document.getElementById("regime-body");
  const rows = (data && data.indices) || [];
  const summaryEl = document.getElementById("regime-summary");
  if (!rows.length) {
    body.innerHTML = '<tr><td colspan="5" class="muted" style="text-align:center;padding:24px;">데이터가 없습니다.</td></tr>';
    if (summaryEl) summaryEl.innerHTML = "";
    return;
  }

  const okRows = rows.filter(function (r) { return r.ok; });
  const bull = okRows.filter(function (r) { return r.is_bull; }).length;
  const bear = okRows.filter(function (r) { return !r.is_bull; }).length;
  const stale = okRows.filter(function (r) { return r.stale; }).length;

  if (summaryEl) {
    summaryEl.innerHTML =
      '<div class="rs-chip bull"><span>🟢 상승장</span><b>' + bull + '</b></div>' +
      '<div class="rs-chip bear"><span>🔴 하락장</span><b>' + bear + '</b></div>' +
      (stale ? '<div class="rs-chip stale"><span>⏳ 이전값</span><b>' + stale + '</b></div>' : "") +
      '<div class="rs-note">' + (bull === okRows.length
        ? "모든 지수가 200일선 위에 있습니다. 신규 매수에 우호적인 국면입니다."
        : bear === okRows.length
          ? "모든 지수가 200일선 아래에 있습니다. 신규 매수는 신중해야 하는 국면입니다."
          : "지수별 국면이 엇갈립니다. 보수적으로 판단하세요.") + "</div>";
  }

  body.innerHTML = rows.map(function (r) {
    let state, pctClass;
    if (r.ok) {
      if (r.is_bull) { state = '<span class="bull">🟢 상승장</span>'; pctClass = "bull"; }
      else { state = '<span class="bear">🔴 하락장</span>'; pctClass = "bear"; }
      if (r.stale) state += ' <span class="stale">(이전값)</span>';
    } else {
      state = '<span class="muted">⚪ 조회 실패</span>';
      pctClass = "muted";
    }
    const price = r.ok ? fmtNum(r.price) : "-";
    const ma = r.ok ? fmtNum(r.ma) : "-";
    const pct = r.ok ? '<span class="' + pctClass + '">' + fmtPct(r.diff_pct) + "</span>" : '<span class="muted">-</span>';
    return (
      "<tr>" +
      '<td class="name" data-label="시장" style="font-weight:600;">' + escHtml(r.flag || "") + " " + escHtml(r.name || "") + "</td>" +
      '<td class="state" data-label="상태" style="text-align:center;">' + state + "</td>" +
      '<td class="num" data-label="지수">' + price + "</td>" +
      '<td class="num" data-label="200일선">' + ma + "</td>" +
      '<td class="num" data-label="200일선 대비">' + pct + "</td>" +
      "</tr>"
    );
  }).join("");

  const updated = document.getElementById("regime-updated");
  const mw = data.ma_window || 200;
  updated.textContent = "기준: " + mw + "일 이동평균선 · 갱신: " + (data.generated_at_kst || data.generated_at_utc || "-") + " · 출처: " + (data.source || "Yahoo Finance");
}

function loadRegime() {
  const body = document.getElementById("regime-body");
  body.innerHTML = '<tr><td colspan="5" class="muted" style="text-align:center;padding:24px;">데이터를 불러오는 중…</td></tr>';
  // 캐시 무력화를 위해 쿼리 파라미터 부여
  fetch("data/market_regime.json?t=" + Date.now())
    .then(function (res) {
      if (!res.ok) throw new Error("HTTP " + res.status);
      return res.json();
    })
    .then(renderRegime)
    .catch(function (err) {
      body.innerHTML = "";
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 5;
      td.className = "muted";
      td.style.cssText = "text-align:center;padding:24px;";
      td.textContent = "데이터를 불러오지 못했습니다: " + (err && err.message ? err.message : err);
      tr.appendChild(td);
      body.appendChild(tr);
    });
}

document.addEventListener("DOMContentLoaded", loadRegime);
