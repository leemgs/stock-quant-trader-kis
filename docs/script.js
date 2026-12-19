document.addEventListener('DOMContentLoaded', () => {
    const reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    // 1. 스크롤 애니메이션 (Fade-in 효과)
    const animated = document.querySelectorAll('.fade-in, .feature-card, .step');
    if (!('IntersectionObserver' in window) || reduceMotion) {
        // 관찰자를 지원하지 않거나 모션 줄이기를 켠 경우: 처음부터 보이게 둔다.
        animated.forEach(el => el.classList.add('visible'));
    } else {
        const observer = new IntersectionObserver((entries) => {
            entries.forEach(entry => {
                if (entry.isIntersecting) {
                    entry.target.classList.add('visible');
                    observer.unobserve(entry.target);
                }
            });
        }, { threshold: 0.1 });
        animated.forEach(el => {
            el.classList.add('fade-in');
            observer.observe(el);
        });
    }

    // 2. 헤더 스크롤 효과
    const header = document.getElementById('main-header');
    if (header) {
        const onScroll = () => {
            if (window.scrollY > 50) {
                header.style.padding = '0.5rem 0';
                header.style.background = 'rgba(10, 10, 15, 0.95)';
            } else {
                header.style.padding = '1rem 0';
                header.style.background = 'rgba(10, 10, 15, 0.8)';
            }
        };
        window.addEventListener('scroll', onScroll, { passive: true });
        onScroll();
    }

    // 3. 모바일 메뉴 (햄버거 버튼) — 좁은 화면에서 메뉴가 통째로 사라지지 않도록
    const navToggle = document.querySelector('.nav-toggle');
    const navLinks = document.getElementById('main-nav-list') || document.querySelector('.nav-links');
    if (navToggle && navLinks) {
        const setOpen = (open) => {
            navLinks.classList.toggle('open', open);
            navToggle.setAttribute('aria-expanded', String(open));
            navToggle.setAttribute('aria-label', open ? '메뉴 닫기' : '메뉴 열기');
            navToggle.textContent = open ? '✕' : '☰';
        };
        navToggle.addEventListener('click', (e) => {
            e.stopPropagation();
            setOpen(!navLinks.classList.contains('open'));
        });
        navLinks.querySelectorAll('a').forEach(a => a.addEventListener('click', () => setOpen(false)));
        document.addEventListener('click', (e) => {
            if (navLinks.classList.contains('open') && header && !header.contains(e.target)) setOpen(false);
        });
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && navLinks.classList.contains('open')) {
                setOpen(false);
                navToggle.focus();
            }
        });
        window.addEventListener('resize', () => {
            if (window.innerWidth > 860) setOpen(false);
        });
    }

    // 4. 스무스 스크롤 (네비게이션 링크) — 실제 대상이 있는 앵커만 처리
    document.querySelectorAll('a[href^="#"]').forEach(anchor => {
        anchor.addEventListener('click', function (e) {
            const href = this.getAttribute('href');
            if (!href || href === '#') return;
            const target = document.querySelector(href);
            if (!target) return; // 없는 앵커면 기본 동작에 맡긴다
            e.preventDefault();
            target.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth' });
        });
    });

    // 5. 푸터에 페이지 링크 추가(모바일에서도 하단으로 쉽게 이동)
    const footer = document.getElementById('main-footer');
    if (footer) {
        const box = footer.querySelector('.container');
        if (box && !box.querySelector('.footer-links')) {
            const pages = [
                ['regime.html', '시장국면'], ['features.html', '주요기능'], ['high_profit.html', '핵심가이드'],
                ['installation.html', '설치방법'], ['manual.html', '사용자매뉴얼'], ['strategy.html', '수익전략'],
                ['contact.html', '문의하기'], ['https://github.com/leemgs/stock-quant-trader-kis', 'GitHub'],
            ];
            const links = document.createElement('div');
            links.className = 'footer-links';
            pages.forEach(([href, label]) => {
                const a = document.createElement('a');
                a.href = href;
                a.textContent = label;
                if (/^https?:/.test(href)) { a.target = '_blank'; a.rel = 'noopener'; }
                links.appendChild(a);
            });
            box.insertBefore(links, box.firstChild);
        }
    }

    // 6. 홈 화면: 최신 시장 국면 요약 스트립(docs/data/market_regime.json)
    const strip = document.getElementById('market-strip');
    if (strip) {
        fetch('data/market_regime.json?t=' + Date.now())
            .then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
            .then(data => {
                const rows = (data && data.indices) || [];
                if (!rows.length) { strip.hidden = true; return; }
                const bull = rows.filter(r => r.ok && r.is_bull).length;
                const bear = rows.filter(r => r.ok && !r.is_bull).length;
                const chips = rows.map(r => {
                    const cls = !r.ok ? 'flat' : (r.is_bull ? 'bull' : 'bear');
                    const label = !r.ok ? '조회 실패' : (r.is_bull ? '상승장' : '하락장');
                    const pct = (r.ok && r.diff_pct != null) ? ` ${r.diff_pct >= 0 ? '+' : ''}${Number(r.diff_pct).toFixed(2)}%` : '';
                    return `<a class="ms-chip ${cls}" href="regime.html" title="200일선 대비">
                        <span>${r.flag || ''} ${escapeHtml(r.name || '')}</span>
                        <b>${label}${pct}</b></a>`;
                }).join('');
                strip.innerHTML = `<div class="ms-head"><b>📊 실시간 시장 국면</b>
                        <span>200일선 기준 · 🟢 상승장 ${bull} · 🔴 하락장 ${bear}</span>
                        <a href="regime.html">자세히 →</a></div>
                    <div class="ms-row">${chips}</div>
                    <div class="ms-foot">갱신: ${escapeHtml(data.generated_at_kst || data.generated_at_utc || '-')} · 2시간마다 자동 갱신</div>`;
                strip.hidden = false;
            })
            .catch(() => { strip.hidden = true; });
    }
});

function escapeHtml(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
