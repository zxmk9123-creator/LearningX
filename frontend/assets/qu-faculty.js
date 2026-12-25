/* Question-up · 교수자 수업 대시보드 (화면 조각만 그립니다. 서버 호출은 qu-teacher.js가 합니다)
   탭 네 개: 수업 한눈에 · 질문 지도 · 통계 · 후기 (학생 한 명씩 보는 화면은 없음)
   데이터: GET /v1/sessions/{id}/analysis, /feedback (docs/DASHBOARD_API.md)
   CSP: 인라인 스타일이나 HTML 문자열 없이 DOM과 SVG 속성만 씁니다. 글(질문·후기)은 textContent로만 넣습니다. */
(() => {
  'use strict';
  const { el } = window.QU;
  const NS = 'http://www.w3.org/2000/svg';
  const LEVELS = ['shallow', 'mid', 'deep'];
  const LV = { shallow: '얕은', mid: '중간', deep: '깊은' };
  const MOVE = { deeper: '더 깊어짐', same: '같은 깊이', shallower: '얕아짐', unknown: '비교 없음' };
  const REASON = { statement: '내 생각만 말함', request: '답을 요청함', understanding_gap: '이해가 안 된다고 말함',
    off_topic: '수업과 상관없는 말', unjudged: '판정 보류' };
  const TABS = [['overview', '수업 한눈에'], ['map', '질문 지도'], ['stats', '통계'], ['reviews', '후기']];

  function svg(tag, attrs = {}, ...children) {
    const node = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === undefined || v === null || v === false) continue;
      if (k === 'text') node.textContent = v;
      else node.setAttribute(k, String(v));
    }
    for (const child of children.flat()) if (child) node.append(child);
    return node;
  }

  /* ---------- 작은 도구 ---------- */
  const fmt = (n, digits = 0) => (n === null || n === undefined ? '–'
    : Number(n).toLocaleString('ko-KR', { maximumFractionDigits: digits }));
  const meters = (n) => (n === null || n === undefined ? '–' : `${fmt(n)}m`);
  const pad = (n) => String(n).padStart(2, '0');
  function when(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? '' : `${d.getMonth() + 1}월 ${d.getDate()}일 ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }
  const levelOfRank = (r) => (r === null || r === undefined ? null : LEVELS[Math.min(2, Math.max(0, Math.round(r) - 1))]);
  const pageLabel = (p) => (p === null || p === undefined ? '쪽 미상' : `${p}쪽`);
  /** 이름이 있으면 이름, 없으면 입장 번호(코드로 익명 입장한 학생). */
  const who = (s) => s.name || `익명 ${s.number}번`;

  function sampleChip(sample) {
    if (!sample) return null;
    if (sample.small) return el('span', { class: 'fd-chip warn', text: `표본 적음 · ${sample.n}명` });
    if (sample.reference_only) return el('span', { class: 'fd-chip', text: `참고용 · ${sample.n}명` });
    return null;
  }

  const card = (title, sub, ...body) => el('section', { class: 'fd-card' },
    el('h2', {}, title, sub ? el('span', { class: 'fd-sub', text: sub }) : null), ...body);
  const tile = (label, value, note, extra) => el('div', { class: 'fd-tile' },
    el('div', { class: 'k', text: label }), el('div', { class: 'v', text: value }),
    note ? el('div', { class: 'n', text: note }) : null, extra || null);
  const empty = (text) => el('p', { class: 'fd-empty', text });
  const levelChip = (level, text) => el('span', { class: `fd-chip lv-${level || 'none'}`, text: text || (level ? `${LV[level]} 질문` : '판정 보류') });

  /* ---------- 그림: 수준 누적 막대 ---------- */
  function levelBar(counts, label) {
    const total = LEVELS.reduce((a, k) => a + (counts[k] || 0), 0);
    const W = 300, H = 18;
    let x = 0;
    const parts = [];
    if (!total) parts.push(svg('rect', { x: 0, y: 0, width: W, height: H, rx: 9, class: 'fd-bg' }));
    for (const k of LEVELS) {
      const n = counts[k] || 0;
      if (!n) continue;
      const w = (W * n) / total;
      parts.push(svg('rect', { x, y: 0, width: Math.max(w, 2), height: H, class: `fd-seg lv-${k}` }));
      x += w;
    }
    return el('div', { class: 'fd-levelbar' },
      svg('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': label, preserveAspectRatio: 'none' }, ...parts),
      el('div', { class: 'fd-legend' }, LEVELS.map((k) => el('span', { class: `lv-${k}` }, el('i'), `${LV[k]} ${counts[k] || 0}`))));
  }

  /* ---------- 그림: 히스토그램(+ 정규분포 곡선, 평균·중앙값 선) ---------- */
  function histogram(bins, { unit = '', mean = null, median = null, normal = null, label, labelFmt, markDigits = 1, trim = false }) {
    // 거리는 상한(3000m)까지 칸이 많아 비어 보이므로, 학생이 있는 칸 + 몇 칸까지만 그립니다.
    if (trim && bins.length) {
      let last = 0;
      bins.forEach((b, i) => { if (b.count) last = i; });
      bins = bins.slice(0, Math.min(bins.length, Math.max(last + 3, 8)));
      if (normal && normal.points) normal = { ...normal, points: normal.points.filter((p) => p.x < bins[bins.length - 1].to) };
    }
    const W = 860, H = 250, L = 44, R = 16, T = 26, B = 46;
    const n = bins.length;
    const plotW = W - L - R, plotH = H - T - B;
    const curve = normal && normal.points ? normal.points : [];
    const top = Math.max(1, ...bins.map((b) => b.count), ...curve.map((p) => p.y));
    const yMax = Math.max(Math.ceil(top) + 1, Math.ceil(top * 1.2));   // headroom for the count and mean/median labels
    const bw = plotW / Math.max(1, n);
    const low = bins.length ? bins[0].from : 0, high = bins.length ? bins[n - 1].to : 1;
    const xOf = (v) => L + ((v - low) / Math.max(1e-9, high - low)) * plotW;
    const yOf = (v) => T + plotH - (v / yMax) * plotH;
    const fmtLabel = labelFmt || ((v) => fmt(v, 1));
    const out = [svg('line', { x1: L, y1: T + plotH, x2: W - R, y2: T + plotH, class: 'fd-axis' })];
    for (const t of new Set([0, yMax])) {
      out.push(svg('text', { x: L - 6, y: yOf(t) + 4, 'text-anchor': 'end', class: 'fd-tick', text: String(t) }));
      if (t) out.push(svg('line', { x1: L, y1: yOf(t), x2: W - R, y2: yOf(t), class: 'fd-grid' }));
    }
    const step = Math.max(1, Math.ceil(n / 10));
    bins.forEach((b, i) => {
      const h = (b.count / yMax) * plotH;
      const x = L + i * bw;
      if (b.count) out.push(svg('rect', { x: x + 2, y: T + plotH - h, width: Math.max(1, bw - 4), height: h, rx: 3, class: 'fd-bar' },
        svg('title', { text: `${fmtLabel(b.from)}${unit} ~ ${fmtLabel(b.to)}${unit}: ${b.count}` })));
      if (b.count) out.push(svg('text', { x: x + bw / 2, y: T + plotH - h - 5, 'text-anchor': 'middle', class: 'fd-count', text: String(b.count) }));
      if (i % step === 0) out.push(svg('text', { x, y: T + plotH + 16, 'text-anchor': 'middle', class: 'fd-tick', text: `${fmtLabel(b.from)}${unit}` }));
    });
    if (curve.length) {
      out.push(svg('polyline', { points: curve.map((p) => `${xOf(p.x).toFixed(1)},${yOf(p.y).toFixed(1)}`).join(' '), class: 'fd-normal' }));
    }
    const mark = (value, name, cls, side) => {
      if (value === null || value === undefined || value < low || value > high) return;
      const x = xOf(value);
      out.push(svg('line', { x1: x, y1: T - 4, x2: x, y2: T + plotH, class: `fd-mark ${cls}` }));
      out.push(svg('text', { x: x + (side === 'l' ? -4 : 4), y: T - 8, 'text-anchor': side === 'l' ? 'end' : 'start', class: `fd-marktext ${cls}`, text: `${name} ${fmt(value, markDigits)}${unit}` }));
    };
    const meanLeft = mean === null || median === null || mean <= median;   // the smaller one's label goes left, so they never overlap
    mark(mean, '평균', 'mean', meanLeft ? 'l' : 'r');
    mark(median, '중앙값', 'median', meanLeft ? 'r' : 'l');
    return el('div', { class: 'fd-chart' }, svg('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': label }, ...out));
  }

  /* ---------- 1 · 수업 한눈에 ---------- */
  function topPages(pages, n) {
    const byPage = new Map(pages.pages.map((p) => [p.page, p]));
    return pages.order.confusion.slice(0, n).map((p) => byPage.get(p)).filter(Boolean);
  }

  function overview({ analysis: a, feedback: f }, { sessionId, status }) {
    const d = a.distance, nq = a.analysed.questions;
    const rating = f && f.rating ? f.rating : { average: null, count: 0 };
    const root = el('div', { class: 'fd-stack' });
    root.append(el('div', { class: 'fd-tiles' },
      tile('입장한 학생', `${fmt(a.joined)}명`, `질문한 학생 ${fmt(a.analysed.students)}명`),
      tile('질문', `${fmt(nq)}개`, status && status !== 'CLOSED' ? '수업 중에는 계속 늘어요' : null),
      tile('평균 이동 거리', d.sample.n ? meters(d.mean) : '–', d.sample.n ? `중앙값 ${meters(d.median)}` : '아직 없어요', sampleChip(d.sample)),
      tile('도착', d.arrived ? `${fmt(d.arrived.students)} / ${fmt(d.arrived.of)}명` : '–', `질문 ${a.distance.ceiling.questions}개를 움직이면 도착`),
      tile('수업 평점', rating.count ? `${fmt(rating.average, 1)} / 5` : '–',
        rating.count ? `응답 ${rating.count}명` : '아직 평가가 없어요',
        rating.count && rating.count < 5 ? el('span', { class: 'fd-chip warn', text: `표본 적음 · ${rating.count}명` }) : null)));

    if (!nq) {
      root.append(card('정 · 반 · 합', '질문이 다듬어지는 과정', empty('아직 분석할 질문이 없어요. 학생이 질문을 보내면 여기에 나타나요.')));
    } else {
      const s = a.synthesis;
      const reasons = Object.entries(s.antithesis.reasons).filter(([, n]) => n > 0).sort((x, y) => y[1] - x[1]).slice(0, 3);
      root.append(card('정 · 반 · 합', '질문이 다듬어지는 과정을 질문 하나씩 세었어요',
        el('div', { class: 'fd-thirds' },
          el('div', { class: 'fd-third' },
            el('h3', {}, el('b', { text: '정' }), ' 처음 던진 질문'),
            el('p', { class: 'fd-head', text: s.thesis.headline || '' }),
            levelBar(s.thesis.first_level, '처음 질문의 수준 분포')),
          el('div', { class: 'fd-third' },
            el('h3', {}, el('b', { text: '반' }), ' 코치가 되물어도 막힌 곳'),
            el('p', { class: 'fd-head', text: s.antithesis.headline || '' }),
            reasons.length ? el('ul', { class: 'fd-list' }, reasons.map(([code, n]) => el('li', { text: `${REASON[code] || code} · ${n}번` }))) : empty('막힌 턴이 없어요.'),
            s.antithesis.longest_no_advance_run['3+'] ? el('p', { class: 'fd-note', text: `연속 3번 이상 전진하지 못한 질문 ${s.antithesis.longest_no_advance_run['3+']}개` }) : null),
          el('div', { class: 'fd-third' },
            el('h3', {}, el('b', { text: '합' }), ' 마지막으로 보낸 질문'),
            el('p', { class: 'fd-head', text: s.synthesis.headline || '' }),
            levelBar(s.synthesis.final_level, '마지막 질문의 수준 분포'),
            el('p', { class: 'fd-note', text: `더 깊어짐 ${s.synthesis.movement.deeper} · 같은 깊이 ${s.synthesis.movement.same} · 얕아짐 ${s.synthesis.movement.shallower}` })))));

      const top = topPages(a.pages, 3);
      root.append(card('혼란이 모인 쪽 상위 3개', '이해 부족 말 + 전진 못한 말 + 고쳐 썼는데 더 깊어지지 않은 질문',
        top.length ? el('ol', { class: 'fd-toplist' }, top.map((p, i) => el('li', {},
          el('b', { class: 'fd-rank', text: String(i + 1) }), el('span', { class: 'fd-page', text: pageLabel(p.page) }),
          el('span', { class: 'fd-meta', text: `질문 ${p.questions}개 · ${p.students}명 · 혼란 점수 ${p.confusion_score}` }),
          p.thin ? el('span', { class: 'fd-chip warn', text: '표본 적음' }) : null)))
          : empty('혼란 신호가 잡힌 쪽이 아직 없어요.'),
        el('a', { class: 'fd-more', href: `#dashboard/${sessionId}/map`, text: '질문 지도에서 전체 보기 →' })));
    }
    if (a.analysed.legacy_rows) root.append(el('p', { class: 'fd-note', text: `예전 방식으로 판정된 대화 ${a.analysed.legacy_rows}개는 계산에서 뺐어요.` }));
    if (a.truncated) root.append(el('p', { class: 'fd-note warn', text: '질문이 많아 앞쪽 2,000개까지만 분석했어요.' }));
    return root;
  }

  function stars(n) {
    const out = [];
    for (let i = 1; i <= 5; i += 1) out.push(svg('path', { d: 'M10 1.5l2.6 5.5 6 .8-4.4 4.2 1.1 6L10 15.1 4.7 18l1.1-6L1.4 7.8l6-.8z', transform: `translate(${(i - 1) * 22},0)`, class: i <= n ? 'fd-star on' : 'fd-star' }));
    return svg('svg', { viewBox: '0 0 110 20', class: 'fd-stars', role: 'img', 'aria-label': `별 ${n}개` }, ...out);
  }

  /* ---------- 3 · 질문 지도 ---------- */
  function pageQuestions(d) {
    const hidden = d.not_sent ? el('p', { class: 'fd-note', text: `보내지 않은 질문 ${d.not_sent}개는 이름과 내용 없이 질문 개수에만 들어가요.` }) : null;
    if (!d.questions.length) return el('div', {}, empty(d.not_sent ? '이 쪽에서 학생이 보낸 질문이 없어요.' : '이 쪽에서 나온 질문이 없어요.'), hidden);
    return el('div', {}, el('ul', { class: 'fd-pageqs-list' }, d.questions.map((q) => el('li', {},
      el('div', { class: 'fd-pq-head' },
        el('b', { text: q.name || (q.number ? `익명 ${q.number}번` : '익명') }),
        q.first_level ? levelChip(q.first_level, q.final_level && q.final_level !== q.first_level ? `${LV[q.first_level]} → ${LV[q.final_level]}` : `${LV[q.first_level]} 질문`) : null,
        el('span', { class: 'fd-chip', text: MOVE[q.movement] || '–' }),
        q.rewrites ? el('span', { class: 'fd-chip', text: `${q.rewrites}번 고쳐 씀` }) : null,
        q.stalled ? el('span', { class: 'fd-chip warn', text: `전진 못함 ${q.stalled}` }) : null,
        q.hidden ? el('span', { class: 'fd-chip', text: '보드에서 숨김' }) : null),
      el('div', { class: 'fd-pq-words' },
        el('div', {}, el('small', { text: q.rewrites ? '처음 질문' : '질문' }), q.first),
        q.rewrites ? el('div', { class: 'final' }, el('small', { text: '마지막 질문' }), q.final) : null)))), hidden);
  }

  /** 질문 보기: 펼칠 때 그 쪽의 질문을 불러옵니다(loadQuestions(page) → 응답). */
  function pageDetails(p, { loadQuestions, opened, onOpen }) {
    const body = el('div', { class: 'fd-pageqs-body' });
    const box = el('details', { class: 'fd-pageqs' }, el('summary', { text: `질문 ${p.questions}개 보기` }), body);
    let loaded = false;
    const open = () => {
      if (loaded || !loadQuestions) return;
      loaded = true;
      body.replaceChildren(el('p', { class: 'fd-note', text: '불러오는 중…' }));
      Promise.resolve(loadQuestions(p.page)).then((d) => body.replaceChildren(pageQuestions(d)),
        () => { loaded = false; body.replaceChildren(el('p', { class: 'fd-note warn', text: '질문을 불러오지 못했어요. 다시 펼쳐 보세요.' })); });
    };
    box.addEventListener('toggle', () => { if (onOpen) onOpen(p.page, !!box.open); if (box.open) open(); });
    if (opened && opened.has(p.page)) { box.setAttribute('open', ''); open(); }
    return box;
  }

  const ORDERS = [['confusion', '혼란 순'], ['curiosity', '호기심 순'], ['page', '수업 순']];

  function map(a, { order = 'confusion', onOrder, loadQuestions, opened, onOpen }) {
    const pages = a.pages;
    const byPage = new Map(pages.pages.map((p) => [p.page, p]));
    let list;
    let rest = [];
    if (order === 'page') list = pages.pages;
    else if (order === 'curiosity') list = pages.order.curiosity.map((p) => byPage.get(p));
    else {
      list = pages.order.confusion.map((p) => byPage.get(p));
      rest = pages.pages.filter((p) => !pages.order.confusion.includes(p.page));
    }
    const maxQ = Math.max(1, ...pages.pages.map((p) => p.questions));
    const root = el('div', { class: 'fd-stack' });
    const seg = el('div', { class: 'seg', role: 'group', 'aria-label': '정렬' }, ORDERS.map(([v, t]) =>
      el('button', { type: 'button', 'aria-pressed': v === order ? 'true' : 'false', text: t, onclick: () => onOrder && onOrder(v) })));
    root.append(el('div', { class: 'fd-toolbar' }, seg, el('span', { class: 'fd-sub', text: pages.confusion_rule })));
    if (!pages.pages.length) { root.append(empty('아직 쪽별로 묶을 질문이 없어요.')); return root; }
    const row = (p, i) => {
      const bar = svg('svg', { viewBox: '0 0 200 10', class: 'fd-qbar', role: 'img', 'aria-label': `질문 ${p.questions}개`, preserveAspectRatio: 'none' },
        svg('rect', { x: 0, y: 0, width: 200, height: 10, rx: 5, class: 'fd-bg' }),
        svg('rect', { x: 0, y: 0, width: Math.max(6, (200 * p.questions) / maxQ), height: 10, rx: 5, class: 'fd-fill' }));
      const level = levelOfRank(p.mean_depth);
      return el('li', { class: 'fd-pagerow' },
        el('b', { class: 'fd-rank', text: order === 'page' ? pageLabel(p.page) : String(i + 1) }),
        el('div', { class: 'fd-body' },
          el('div', { class: 'fd-top' }, order === 'page' ? null : el('span', { class: 'fd-page', text: pageLabel(p.page) }),
            el('span', { class: 'fd-meta', text: `질문 ${p.questions}개 · ${p.students}명` }),
            p.thin ? el('span', { class: 'fd-chip warn', text: '표본 적음' }) : null,
            level ? levelChip(level, `평균 ${LV[level]} 질문`) : null),
          bar,
          el('div', { class: 'fd-signals' },
            el('span', { text: `혼란 점수 ${p.confusion_score}` }),
            el('span', { text: `이해 부족 ${p.understanding_gap}` }),
            el('span', { text: `전진 못함 ${p.stalled}` }),
            el('span', { text: `막힌 질문 ${p.stuck_questions}` }),
            el('span', { text: `고쳐 씀 ${p.rewrites}` }),
            el('span', { text: `깊은 질문 ${p.deep_questions}` })),
          p.questions && loadQuestions ? pageDetails(p, { loadQuestions, opened, onOpen }) : null));
    };
    root.append(card(order === 'confusion' ? '헷갈려 한 쪽부터' : order === 'curiosity' ? '궁금해 한 쪽부터' : '수업 순서대로',
      order === 'confusion' ? '점수가 높은 쪽이 위' : order === 'curiosity' ? '질문이 많고 깊은 쪽이 위' : '교안 쪽 번호순, 쪽을 모르는 질문은 맨 아래',
      list.length ? el('ol', { class: 'fd-pagelist' }, list.map(row)) : empty('혼란 신호가 잡힌 쪽이 아직 없어요.'),
      rest.length ? el('p', { class: 'fd-note', text: `혼란 신호가 없는 쪽: ${rest.map((p) => pageLabel(p.page)).join(', ')}` }) : null));
    if (pages.pages.some((p) => p.page === null)) root.append(el('p', { class: 'fd-note', text: '“쪽 미상”은 어느 쪽을 보며 물었는지 기록되지 않은 질문이에요.' }));
    return root;
  }

  /* ---------- 4 · 통계 ---------- */
  function binText(mode) {
    if (!mode) return '–';
    return mode.bins.map((b) => `${fmt(b.from)}~${fmt(b.to)}m`).join(', ') + (mode.tied ? ' (동률)' : '');
  }

  function stats(a, { curve = false, onCurve }) {
    const d = a.distance, dq = a.depth.questions, ds = a.depth.students;
    const root = el('div', { class: 'fd-stack' });
    const toggle = d.normal ? el('label', { class: 'fd-check' },
      Object.assign(el('input', { type: 'checkbox', onchange: (e) => onCurve && onCurve(e.target.checked) }), { checked: curve }), ' 정규분포 곡선 겹쳐 보기(참고용)') : null;
    root.append(card('이동 거리', `학생 1명 = 값 1개 · ${d.sample.n}명`,
      d.sample.n ? [
        el('div', { class: 'fd-tiles small' },
          tile('평균', meters(d.mean)), tile('중앙값', meters(d.median)), tile('최빈값 구간', binText(d.mode), d.mode ? `${d.mode.count}명` : null),
          tile('표준편차', meters(d.sd)), tile('최소 ~ 최대', `${meters(d.min)} ~ ${meters(d.max)}`),
          tile('사분위', `${meters(d.q1)} ~ ${meters(d.q3)}`, '아래 25% ~ 위 25% 경계'),
          tile('도착', `${d.arrived.students} / ${d.arrived.of}명`, d.arrived.of ? `${Math.round((100 * d.arrived.students) / d.arrived.of)}%` : null)),
        el('div', { class: 'fd-toolbar' }, sampleChip(d.sample), toggle),
        histogram(d.histogram, { unit: 'm', mean: d.mean, median: d.median, normal: curve ? d.normal : null, label: '학생별 이동 거리 분포', labelFmt: (v) => fmt(v), markDigits: 0, trim: true }),
        el('p', { class: 'fd-note', text: `가로축은 학생이 있는 구간까지만 보여요. ${d.ceiling.note}` }),
      ] : empty('아직 움직인 학생이 없어요.')));

    root.append(card('질문 깊이', `질문 판정 1번 = 값 1개 · ${dq.n}개 (고쳐 쓴 질문은 쓴 만큼 셈)`,
      dq.n ? [
        el('div', { class: 'fd-tiles small' },
          tile('최빈값', dq.mode.length ? dq.mode.map((k) => `${LV[k]} 질문`).join(', ') : '–'),
          tile('중앙값', dq.median ? `${LV[dq.median]} 질문` : '–'),
          tile('평균(참고)', dq.mean === null ? '–' : fmt(dq.mean, 2), '1 얕음 · 2 중간 · 3 깊음')),
        levelBar(dq.counts, '질문 수준 분포'),
        el('p', { class: 'fd-note', text: '깊이는 순서만 있는 값이라 평균보다 최빈값과 중앙값을 먼저 보세요.' }),
      ] : empty('아직 판정된 질문이 없어요.')));

    root.append(card('학생별 평균 깊이', `학생 1명 = 값 1개 · ${ds.sample.n}명`,
      ds.sample.n ? [
        el('div', { class: 'fd-tiles small' },
          tile('평균', fmt(ds.mean, 2)), tile('중앙값', fmt(ds.median, 2)), tile('최빈값 구간', ds.mode ? ds.mode.bins.map((b) => `${fmt(b.from, 1)}~${fmt(b.to, 1)}`).join(', ') : '–'),
          tile('표준편차', fmt(ds.sd, 2)), tile('최소 ~ 최대', `${fmt(ds.min, 2)} ~ ${fmt(ds.max, 2)}`)),
        el('div', { class: 'fd-toolbar' }, sampleChip(ds.sample)),
        histogram(ds.histogram, { mean: ds.mean, median: ds.median, label: '학생별 평균 깊이 분포', labelFmt: (v) => fmt(v, 1), markDigits: 2 }),
      ] : empty('아직 값이 없어요.')));
    return root;
  }

  /* ---------- 5 · 후기 ---------- */
  function reviews(f) {
    const root = el('div', { class: 'fd-stack' });
    const r = f.rating;
    const max = Math.max(1, ...Object.values(r.distribution));
    root.append(card('수업 평점', 'Google 계정으로 입장한 학생만 남길 수 있어요',
      r.count ? el('div', { class: 'fd-ratingbox' },
        el('div', { class: 'fd-big' }, el('b', { text: fmt(r.average, 1) }), ' / 5', stars(Math.round(r.average)),
          el('div', { class: 'fd-note', text: `응답 ${r.count}명` }),
          r.count < 5 ? el('span', { class: 'fd-chip warn', text: `표본 적음 · ${r.count}명` }) : null,
          f.students.response_rate !== null ? el('div', { class: 'fd-note', text: `응답률 ${Math.round(f.students.response_rate * 100)}% (학교 계정 학생 ${f.students.eligible}명 중 ${f.students.rated}명)` }) : null),
        el('div', { class: 'fd-dist' }, ['5', '4', '3', '2', '1'].map((k) => {
          const n = r.distribution[k] || 0;
          return el('div', { class: 'fd-distrow' }, el('span', { class: 'fd-lab', text: `${k}점` }),
            svg('svg', { viewBox: '0 0 200 10', class: 'fd-qbar', role: 'img', 'aria-label': `${k}점 ${n}명`, preserveAspectRatio: 'none' },
              svg('rect', { x: 0, y: 0, width: 200, height: 10, rx: 5, class: 'fd-bg' }),
              n ? svg('rect', { x: 0, y: 0, width: Math.max(6, (200 * n) / max), height: 10, rx: 5, class: 'fd-fill' }) : null),
            el('span', { class: 'fd-cnt', text: `${n}명` }));
        })))
        : empty(f.students.eligible ? '아직 평가가 없어요. 수업이 끝난 뒤 학교 계정 학생이 별점을 남기면 여기에 나타나요.' : '학교 계정으로 입장한 학생이 없어 평가를 받을 수 없어요.')));
    root.append(card('후기', '이름과 학교 이메일이 함께 전달돼요',
      f.reviews.length ? el('ul', { class: 'fd-reviews' }, f.reviews.map((v) => el('li', {},
        el('div', { class: 'fd-who' }, el('b', { text: v.name || '이름 없음' }), v.email ? el('span', { class: 'fd-email', text: v.email }) : null,
          stars(v.rating), el('span', { class: 'fd-sub', text: `${when(v.at)}${v.edited ? ' · 고침' : ''}` })),
        el('p', { class: 'fd-quote', text: v.text })))) : empty('남겨진 후기가 없어요.'),
      f.truncated ? el('p', { class: 'fd-note warn', text: '후기가 많아 최근 것만 보여요.' }) : null));
    return root;
  }

  window.QU.faculty = { TABS, overview, map, stats, reviews, histogram, levelBar, sampleChip, fmt, who, when, pageQuestions };
})();
