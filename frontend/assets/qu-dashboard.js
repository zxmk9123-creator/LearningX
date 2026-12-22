/* Question-up · 학생 대시보드
   내 질문 전체: GET /v1/sessions/{id}/dashboard/me/overview 응답 하나로 한 페이지를 그립니다(renderOverview).
   질문 하나: GET /v1/session-questions/{id}/dashboard 응답 하나로 한 페이지를 그립니다(render).
   - 한눈에 보기: 질문·코칭·전진 횟수와 도착까지(전체 보기)
   - 질문 종류 분포: 수준별 막대와 종류별 칩(전체 보기)
   - 오늘의 성장: 처음 질문 → 마지막 질문
   - 질문 여정: 턴마다 전진 여부와 이동 근거(질문 종류 · 한 일 · 근거 한 줄)
   - 오늘의 라이딩: 질문마다 한 구간, 깊은 질문일수록 긴 구간(숫자 없음)
   - 잘된 점: 기준마다 한 줄 + 짧은 인용(없으면 카드를 숨김)
   - 분석 결과(전체 보기, 서버가 판정 결과로 계산): 내 질문 패턴 · 빌드업(깊이가 쌓인 막대) · 좋은 점/아쉬운 점(원칙별) ·
     다음 수업 때 해 볼 것(써 볼 질문 틀 포함). 응답에 insights가 없으면(예전 응답) 기존 '잘된 점'만 보입니다.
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
  function turnItem(t) {
    const b = t.basis || {};
    const why = t.advanced === null || t.advanced === undefined ? null : el('div', { class: 'qd-why' },
      el('span', { class: t.advanced ? `qd-mv lv-${b.level}` : 'qd-mv off', text: t.advanced ? '전진' : '전진 없음' }),
      el('span', { class: `qd-kind lv-${b.level || 'none'}`, text: b.label || '판정 보류' }),
      el('b', { text: b.did }), el('span', { class: 'qd-reason', text: `— ${b.why}` }));
    return el('li', { class: 'qd-turn' },
      el('span', { class: t.advanced === false ? 'qd-no off' : 'qd-no', text: t.turn ? String(t.turn) : '·' }),
      el('div', {},
        el('div', { class: 'qd-me', text: t.text }), why,
        t.coach ? el('div', { class: 'qd-coach' }, el('b', { text: '코치' }), ' ', t.coach) : null));
  }

  function journey(turns) {
    return card('질문 여정', null, el('ol', { class: 'qd-turns' }, turns.map(turnItem)));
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

  /* ---------- 내 질문 전체 ---------- */
  // The server says what the tag is (it knows whether a depth was really kept). Without it, no tag is drawn.
  const changeText = (g) => (typeof g.change_label === 'string' && g.change_label ? g.change_label : null);
  const LEVEL_NAME = { shallow: '얕은 질문', mid: '중간 질문', deep: '깊은 질문', none: '질문이 아닌 말' };

  function stat(value, label) {
    return el('div', { class: 'qd-stat' }, el('b', { text: String(value) }), el('small', { text: label }));
  }

  function overviewSummary(s) {
    const left = Math.max(0, s.goal - s.counted);
    return card('한눈에 보기', null,
      el('div', { class: 'qd-stats' }, stat(s.questions, '내 질문'), stat(s.turns, '코치와 나눈 말'),
        stat(s.moved, '전진한 말'), stat(`${s.counted} / ${s.goal}`, s.arrived ? '도착 완료' : '도착까지')),
      el('p', { class: 'qd-msg', text: s.arrived ? `${s.goal}번째 질문까지 모두 도착했어요.`
        : s.turns ? `질문으로 인정된 말이 ${s.counted}번이에요. ${left}번 더 하면 도착해요.` : '아직 코치와 나눈 말이 없어요.' }));
  }

  /* 수준별 막대 + 질문 종류 칩. 폭은 SVG 속성으로만 정합니다(인라인 스타일 없음). */
  function mix(m, turns) {
    if (!turns) return null;
    const BAR = 210, ROWH = 26;
    const rows = ['shallow', 'mid', 'deep', 'none'].filter((k) => m.levels[k] > 0 || k !== 'none');
    const parts = [];
    rows.forEach((k, i) => {
      const n = m.levels[k], y = i * ROWH;
      parts.push(
        svg('text', { x: 0, y: y + 17, class: `qd-mixl lv-${k}`, text: LEVEL_NAME[k] }),
        svg('rect', { x: 92, y: y + 5, width: BAR, height: 14, rx: 7, class: 'qd-mixbg' }),
        n ? svg('rect', { x: 92, y: y + 5, width: Math.max(14, Math.round((BAR * n) / turns)), height: 14, rx: 7, class: `qd-mixbar lv-${k}` }) : null,
        svg('text', { x: 92 + BAR + 10, y: y + 17, class: 'qd-mixn', text: `${n}번` }));
    });
    const picture = svg('svg', { viewBox: `0 0 340 ${rows.length * ROWH + 2}`, class: 'qd-mix', role: 'img',
      'aria-label': '질문 종류 분포: ' + rows.map((k) => `${LEVEL_NAME[k]} ${m.levels[k]}번`).join(', ') }, ...parts);
    const chips = el('div', { class: 'qd-kinds' }, m.kinds.map((k) =>
      el('span', { class: `qd-kindchip lv-${k.level || 'none'}`, text: `${k.label} ${k.count}` })));
    return card('질문 종류 분포', '전체 질문을 합쳐 봤어요', picture, chips);
  }

  function groupHeader(g, index, closed) {
    const sent = g.submitted ? '전송됨' : closed ? '수업 종료로 보내지 못함' : '작성 중';
    const when = g.submitted_at ? new Date(g.submitted_at).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit' }) : '';
    return el('div', { class: 'qd-ghead' },
      el('b', { text: `질문 ${index + 1}` }),
      el('span', { class: 'qd-gmeta', text: [g.slide_page ? `${g.slide_page}쪽` : '', sent, when].filter(Boolean).join(' · ') }),
      !g.legacy && changeText(g) ? el('span', { class: `qd-gchange ${g.change} lv-held-${g.level || 'none'}`, text: changeText(g) }) : null);
  }

  function groupedJourney(groups, closed) {
    return card('질문 여정', '질문마다 이어서 보여 드려요', el('div', { class: 'qd-groups' }, groups.map((g, i) =>
      el('section', { class: 'qd-group', id: `my-indexed-${g.id}` },
        groupHeader(g, i, closed),
        g.legacy ? el('p', { class: 'qd-msg', text: '예전 기준으로 판정되어 분석에는 넣지 않았어요.' }) : null,
        el('ol', { class: 'qd-turns' }, g.turns.map(turnItem))))));
  }


  /* ---------- 분석 결과: 패턴 · 빌드업 · 좋은 점/아쉬운 점 · 다음 수업 행동 ---------- */
  function patterns(items) {
    if (!items || !items.length) return null;
    return card('내 질문 패턴', '이번 수업에서 읽힌 습관', el('ul', { class: 'qd-pat' }, items.map((p) =>
      el('li', { class: `qd-pat-${p.code}` }, el('b', { text: p.title }), el('small', { text: p.detail })))));
  }

  /* 빌드업: 말 하나마다 막대 하나. 높이는 깊이, 질문이 아닌 말은 바닥의 점. 모든 크기는 SVG 속성으로만 정합니다. */
  function buildup(b) {
    if (!b || !b.steps || !b.steps.length) return null;
    const n = b.steps.length, H = 96, BASE = 82, UNIT = 22, LEFT = 8, W = 340;
    const slot = Math.min(26, (W - LEFT * 2) / n), bar = Math.max(4, Math.min(18, slot - 4));
    const parts = [svg('line', { x1: LEFT, y1: BASE + 1, x2: W - LEFT, y2: BASE + 1, class: 'qd-bu-base' })];
    b.steps.forEach((s, i) => {
      const x = LEFT + slot * i + (slot - bar) / 2;
      if (s.level) {
        const h = UNIT * ({ shallow: 1, mid: 2, deep: 3 }[s.level] || 1);
        parts.push(svg('rect', { x, y: BASE - h, width: bar, height: h, rx: Math.min(4, bar / 2), class: `qd-bu-bar lv-${s.level}` }));
      } else {
        parts.push(svg('circle', { cx: x + bar / 2, cy: BASE - 4, r: Math.min(3.5, bar / 2), class: 'qd-bu-stop' }));
      }
      if (n <= 18) parts.push(svg('text', { x: x + bar / 2, y: BASE + 14, 'text-anchor': 'middle', class: 'qd-bu-no', text: String(s.turn) }));
    });
    const picture = svg('svg', { viewBox: `0 0 ${W} ${H + 8}`, class: 'qd-bu', role: 'img',
      'aria-label': '빌드업: ' + b.steps.map((s) => `${s.turn}번 ${s.level ? LEVEL_NAME[s.level] : '질문이 아닌 말'}`).join(', ') }, ...parts);
    const legend = el('p', { class: 'qd-bu-legend' },
      el('span', { class: 'lv-shallow', text: '■ 얕은 질문' }), el('span', { class: 'lv-mid', text: '■ 중간 질문' }),
      el('span', { class: 'lv-deep', text: '■ 깊은 질문' }), el('span', { class: 'lv-none', text: '● 질문이 아닌 말' }));
    return card('빌드업', '질문이 쌓이며 깊이가 어떻게 변했는지', picture, legend,
      b.message ? el('p', { class: 'qd-msg', text: b.message }) : null);
  }

  function reviewItem(r, tone) {
    return el('li', { class: `qd-rv-item ${tone}` },
      el('span', { class: 'qd-rv-principle', text: r.principle }),
      el('b', { text: r.title }), el('p', { text: r.detail }),
      r.quote ? el('q', { text: r.quote }) : null,
      r.why ? el('p', { class: 'qd-rv-why', text: `→ ${r.why}` }) : null);
  }

  function review(r) {
    if (!r || (!r.strengths.length && !r.gaps.length)) return null;
    const column = (title, tone, items, none) => el('div', { class: `qd-rv-col ${tone}` }, el('h3', { text: title }),
      items.length ? el('ul', { class: 'qd-rv' }, items.map((x) => reviewItem(x, tone))) : el('p', { class: 'qd-rv-none', text: none }));
    return card('좋은 점과 아쉬운 점', '질문이 쌓인 흐름과 질문 원칙으로 읽었어요',
      el('div', { class: 'qd-rv-cols' },
        column('좋은 점', 'good', r.strengths, '아직 뽑을 좋은 점이 없어요. 질문을 고쳐 쓰며 키워 보세요.'),
        column('아쉬운 점', 'gap', r.gaps, '눈에 띄는 아쉬운 점은 없어요.')));
  }

  function actions(items) {
    if (!items || !items.length) return null;
    return card('다음 수업 때 해 볼 것', '이번 질문에서 바로 이어지는 행동이에요', el('ol', { class: 'qd-act' }, items.map((a) =>
      el('li', {}, el('span', { class: 'qd-act-when', text: a.moment }), el('b', { text: a.title }), el('p', { text: a.how }),
        a.frame ? el('div', { class: 'qd-act-frame' }, el('small', { text: a.kind ? `써 볼 질문 틀 · ${a.kind}` : '써 볼 질문 틀' }),
          el('code', { text: a.frame })) : null))));
  }

  function renderOverview(container, data, { course = '' } = {}) {
    const closed = data.session && data.session.status === 'CLOSED';
    const status = closed ? '수업 종료' : data.session && data.session.status === 'PAUSED' ? '잠시 멈춤' : '수업 중';
    const head = el('header', { class: 'qd-head' }, el('h1', { text: '내 질문 전체 분석' }),
      el('span', { text: [course || (data.session && data.session.course_title) || '', status].filter(Boolean).join(' · ') }));
    if (!data.groups.length) {
      container.replaceChildren(el('div', { class: 'qd' }, head, card('아직 보낸 질문이 없어요', null,
        el('p', { class: 'qd-msg', text: '질문을 보내면 여기에서 전체 질문을 한 번에 분석해 드려요.' }))));
      return;
    }
    const ins = data.insights || null;   // older responses have none: the page then shows what it always did
    container.replaceChildren(el('div', { class: 'qd' }, head,
      el('div', { class: 'qd-grid' },
        el('div', { class: 'qd-col' }, overviewSummary(data.summary), data.growth ? growth(data.growth) : null,
          ins ? review(ins.review) : null, ins ? actions(ins.actions) : null, groupedJourney(data.groups, closed)),
        el('div', { class: 'qd-col' }, ins ? patterns(ins.patterns) : null, ins ? buildup(ins.buildup) : null,
          ride(data.ride), mix(data.mix, data.summary.turns),
          ins ? null : highlights(data.highlights || []), guide(data.guide)))));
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

  window.QU.dashboard = { render, renderOverview };
})();
