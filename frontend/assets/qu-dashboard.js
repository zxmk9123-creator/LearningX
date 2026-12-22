/* Question-up · 학생 대시보드 (최종 질문 제출 뒤)
   GET /v1/session-questions/{id}/dashboard 응답 하나로 한 페이지를 그립니다.
   - 오늘의 성장: 처음 질문 → 마지막 질문
   - 질문 여정: 턴마다 전진 여부와 이동 근거(질문 종류 · 한 일 · 근거 한 줄)
   - 오늘의 라이딩: 질문마다 한 구간, 깊은 질문일수록 긴 구간(숫자 없음)
   - 잘된 점: 기준마다 한 줄 + 짧은 인용(없으면 카드를 숨김)
   - 질문 수준 안내: 작은 벤다이어그램, 칩에 마우스를 올리거나 누르면 근거 한 줄
   CSP: 인라인 스타일이나 HTML 문자열 없이 DOM과 SVG 속성만 씁니다. */
(() => {
  'use strict';
  const { el } = window.QU;
  const NS = 'http://www.w3.org/2000/svg';

  function svg(tag, attrs = {}, ...children) {
    const node = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === undefined || v === null || v === false) continue;
      if (k === 'text') node.textContent = v;
      else if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, String(v));
    }
    for (const child of children.flat()) if (child) node.append(child);
    return node;
  }

  const card = (title, sub, ...body) => el('section', { class: 'qd-card' },
    el('h2', {}, title, sub ? el('span', { class: 'qd-sub', text: sub }) : null), ...body);

  /* ---------- 오늘의 성장 ---------- */
  function growth(g) {
    return card('오늘의 성장', null,
      el('div', { class: 'qd-growth' },
        el('div', { class: 'qd-q' }, el('small', { text: '처음 질문' }), g.first),
        el('div', { class: 'qd-arrow', 'aria-hidden': 'true', text: '→' }),
        el('div', { class: 'qd-q final' }, el('small', { text: '마지막 질문' }), g.final)),
      g.message ? el('p', { class: 'qd-msg', text: g.message }) : null);
  }

  /* ---------- 질문 여정 ---------- */
  function journey(turns) {
    return card('질문 여정', null, el('ol', { class: 'qd-turns' }, turns.map((t) => {
      const b = t.basis || {};
      const why = t.advanced === null || t.advanced === undefined ? null : el('div', { class: 'qd-why' },
        el('span', { class: t.advanced ? `qd-mv lv-${b.level}` : 'qd-mv off', text: t.advanced ? '전진' : '전진 없음' }),
        el('span', { class: `qd-kind lv-${b.level || 'none'}`, text: b.label || '판정 보류' }),
        el('b', { text: b.did }), el('span', { class: 'qd-reason', text: `— ${b.why}` }));
      return el('li', { class: 'qd-turn' },
        el('span', { class: t.advanced === false ? 'qd-no off' : 'qd-no', text: String(t.turn) }),
        el('div', {},
          el('div', { class: 'qd-me', text: t.text }), why,
          t.coach ? el('div', { class: 'qd-coach' }, el('b', { text: '코치' }), ' ', t.coach) : null));
    })));
  }

  /* ---------- 오늘의 라이딩 ---------- */
  const W = 400, ROAD = 112, X0 = 26, SPAN = 300;
  function bike(x) {
    // 옆에서 본 오토바이(직접 그린 단순 도형)
    return svg('g', { transform: `translate(${x - 30},${ROAD - 40})`, class: 'qd-bike', 'aria-hidden': 'true' },
      svg('path', { d: 'M16 32 L2 31', class: 'pipe' }),
      svg('circle', { cx: 10, cy: 32, r: 8, class: 'wheel' }),
      svg('circle', { cx: 46, cy: 32, r: 8, class: 'wheel' }),
      svg('path', { d: 'M40 15 L46 32', class: 'fork' }),
      svg('rect', { x: 21, y: 22, width: 13, height: 9, rx: 2, class: 'engine' }),
      svg('path', { d: 'M10 32 L21 26', class: 'fork' }),
      svg('path', { d: 'M12 23 Q16 15 26 15 L39 14 L44 20 L35 24 L14 26 Z', class: 'tank' }),
      svg('path', { d: 'M38 14 L42 7', class: 'bar' }),
      svg('path', { d: 'M24 15 L32 4 L41 8', class: 'rider' }),
      svg('circle', { cx: 33, cy: -2, r: 5.6, class: 'helmet' }),
      svg('path', { d: 'M35 -4 L39 -2', class: 'visor' }));
  }

  function ride(r) {
    if (!r || !r.stops.length) return null;
    const px = (f) => X0 + SPAN * f;
    const parts = [
      svg('rect', { x: 0, y: 0, width: W, height: 150, rx: 12, class: 'qd-sky' }),
      svg('circle', { cx: 352, cy: 34, r: 13, class: 'qd-sun' }),
      svg('path', { d: 'M0 104 L30 104 L42 82 L96 82 L106 104 L200 104 L214 90 L262 90 L272 104 L400 104 L400 150 L0 150 Z', class: 'qd-mesa' }),
      svg('path', { d: `M0 ${ROAD - 6} L400 ${ROAD - 6} L400 150 L0 150 Z`, class: 'qd-ground' }),
      svg('rect', { x: X0, y: ROAD - 5, width: W - X0, height: 10, rx: 5, class: 'qd-road' }),
      svg('circle', { cx: X0, cy: ROAD, r: 5, class: 'qd-pin start' }),
      svg('text', { x: X0, y: ROAD + 22, class: 'qd-rl', 'text-anchor': 'middle', text: '출발' }),
    ];
    const labels = [], pins = [];
    for (const s of r.stops) {
      const a = px(s.from), b = px(s.to);
      if (s.advanced) {
        parts.push(svg('rect', { x: a, y: ROAD - 5, width: Math.max(b - a, 1), height: 10, class: `qd-seg lv-${s.level}` }));
        const w = 14 + 11 * s.label.length, mid = (a + b) / 2;
        labels.push(svg('g', { class: `qd-tag lv-${s.level}` },
          svg('rect', { x: mid - w / 2, y: ROAD - 31, width: w, height: 18, rx: 9 }),
          svg('text', { x: mid, y: ROAD - 18, 'text-anchor': 'middle', text: s.label })));
        pins.push(svg('circle', { cx: b, cy: ROAD, r: 5.5, class: `qd-pin lv-${s.level}` }),
          svg('text', { x: b, y: ROAD + 22, 'text-anchor': 'middle', class: `qd-rn lv-${s.level}`, text: String(s.turn) }));
      } else {
        // 전진하지 않은 말: 그 자리에 '멈춤'
        pins.push(svg('text', { x: b + 12, y: ROAD + 22, 'text-anchor': 'middle', class: 'qd-rn off', text: String(s.turn) }),
          svg('text', { x: b + 12, y: ROAD + 34, 'text-anchor': 'middle', class: 'qd-rl', text: `${s.label || '판정 보류'} · 멈춤` }));
      }
    }
    const end = px(r.stops[r.stops.length - 1].to);
    const picture = svg('svg', { viewBox: `0 0 ${W} 150`, class: 'qd-ride', role: 'img',
      'aria-label': '오늘의 라이딩: ' + r.stops.filter(s => s.advanced).map(s => `${s.turn}번 ${s.label}`).join(', ') },
    ...parts, ...labels, ...pins, bike(end));
    return card('오늘의 라이딩', '깊은 질문일수록 한 번에 더 멀리 가요', picture);
  }

  /* ---------- 잘된 점 ---------- */
  function highlights(items) {
    if (!items.length) return null;
    return card('잘된 점', null, el('ul', { class: 'qd-hl' },
      items.map(h => el('li', {}, el('p', { text: h.message }), el('q', { text: h.quote })))));
  }

  /* ---------- 질문 수준 안내 (작은 벤다이어그램) ---------- */
  const CIRCLES = { shallow: [140, 140], mid: [300, 140], deep: [220, 270] };
  const HEADS = { shallow: [100, 58], mid: [340, 66], deep: [220, 270] };
  const SLOTS = {
    shallow: [[40, 74], [102, 74], [40, 98], [102, 98], [40, 122], [102, 122]],
    mid: [[280, 86], [342, 86], [280, 110], [342, 110]],
    deep: [[131, 286], [193, 286], [255, 286], [131, 310], [193, 310], [255, 310]],
  };

  function guide(g) {
    if (!g) return null;
    const tipBox = svg('g', { class: 'qd-tip', visibility: 'hidden', 'aria-hidden': 'true' });
    const tipLine = el('p', { class: 'qd-tipline', 'aria-live': 'polite' });  // 화면 읽기 프로그램용
    let active = null;

    // 툴팁: 칩 아래(공간이 없으면 위)에 두 줄 상자를 SVG 안에 그립니다. 그림이 작게 줄어도 읽히도록 글자를 키웁니다.
    function showTip(node, title, text, x, y, w) {
      if (active) active.classList.remove('on');
      active = node; node.classList.add('on');
      const width = Math.min(432, Math.max(title.length, text.length) * 17 + 30);
      const left = Math.min(Math.max(4, x + w / 2 - width / 2), 436 - width);
      const top = y + 26 + 60 > 408 ? y - 64 : y + 26;
      tipBox.replaceChildren(
        svg('rect', { x: left, y: top, width, height: 58, rx: 10 }),
        svg('text', { x: left + 15, y: top + 24, class: 'qd-tip-title', text: title }),
        svg('text', { x: left + 15, y: top + 47, text }));
      tipBox.setAttribute('visibility', 'visible');
      tipLine.textContent = `${title} — ${text}`;
    }
    function hideTip(node) {
      if (active !== node) return;
      node.classList.remove('on'); active = null;
      tipBox.setAttribute('visibility', 'hidden');
    }
    const hover = (node, title, text, x, y, w) => {
      const on = () => showTip(node, title, text, x, y, w), off = () => hideTip(node);
      node.setAttribute('tabindex', '0');
      node.setAttribute('aria-label', `${title}: ${text}`);
      node.addEventListener('mouseenter', on); node.addEventListener('focus', on);
      node.addEventListener('click', on);
      node.addEventListener('mouseleave', off); node.addEventListener('blur', off);
      return node;
    };

    const parts = Object.entries(CIRCLES).map(([lv, [cx, cy]]) =>
      svg('circle', { cx, cy, r: 125, class: `qd-circle lv-${lv}` }));
    for (const level of g.levels) {
      const [hx, hy] = HEADS[level.level];
      parts.push(hover(svg('text', { x: hx, y: hy, 'text-anchor': 'middle', class: `qd-vh lv-${level.level}` },
        level.label, svg('tspan', { class: 'qd-vm', dx: 4, text: `+${level.gain_m}m` })),
      level.label, level.tip, hx - 40, hy - 14, 80));
      level.categories.forEach((c, i) => {
        const [x, y] = SLOTS[level.level][i] || [0, 0];
        parts.push(hover(svg('g', { class: `qd-chip lv-${level.level}` },
          svg('rect', { x, y, width: 58, height: 20, rx: 10 }),
          svg('text', { x: x + 29, y: y + 14, 'text-anchor': 'middle', text: c.label })),
        `${level.label} · ${c.label}`, c.tip, x, y, 58));
      });
    }
    parts.push(hover(svg('g', { class: 'qd-center' },
      svg('circle', { cx: 220, cy: 190, r: 9 }), svg('text', { x: 220, y: 194, 'text-anchor': 'middle', text: '?' })),
    '여러 질문이 섞이면', g.center_tip, 211, 181, 18));
    parts.push(tipBox);

    const outside = el('div', { class: 'qd-out' }, el('span', { class: 'qd-out-label', text: '원 밖 · 0m' }),
      g.outside.categories.map(c => {
        const chip = el('button', { type: 'button', class: 'qd-out-chip', text: c.label, title: c.tip, 'aria-label': `${c.label}: ${c.tip}` });
        const on = () => showTip(chip, `원 밖 · ${c.label}`, c.tip, 220, 320, 0), off = () => hideTip(chip);
        chip.addEventListener('mouseenter', on); chip.addEventListener('focus', on); chip.addEventListener('click', on);
        chip.addEventListener('mouseleave', off); chip.addEventListener('blur', off);
        return chip;
      }));
    return card('질문 수준 안내', '칸에 마우스를 올려 보세요',
      svg('svg', { viewBox: '0 0 440 410', class: 'qd-venn', role: 'group', 'aria-label': '질문 수준 벤다이어그램' }, ...parts),
      outside, tipLine);
  }

  /* ---------- 한 페이지 ---------- */
  function render(container, data, { title = '오늘의 질문 여정', course = '' } = {}) {
    if (data.legacy) {
      container.replaceChildren(el('div', { class: 'qd' },
        el('header', { class: 'qd-head' }, el('h1', { text: title })),
        el('p', { class: 'qd-msg', text: '이 질문은 예전 기준으로 판정되어 여정을 보여 줄 수 없어요.' }),
        journey(data.journey)));
      return;
    }
    container.replaceChildren(el('div', { class: 'qd' },
      el('header', { class: 'qd-head' }, el('h1', { text: title }),
        el('span', { text: [course, data.submitted === false ? '수업이 끝나 보내지 못한 질문' : '최종 질문 제출 완료'].filter(Boolean).join(' · ') })),
      el('div', { class: 'qd-grid' },
        el('div', { class: 'qd-col' }, growth(data.growth), journey(data.journey)),
        el('div', { class: 'qd-col' }, ride(data.ride), highlights(data.highlights || []), guide(data.guide)))));
  }

  window.QU.dashboard = { render };
})();
