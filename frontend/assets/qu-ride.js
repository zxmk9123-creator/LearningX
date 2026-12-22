/* 주행 엔진: 1인칭 오토바이 주행 장면(Canvas 2D 의사 3D 도로)과 거리계·알림 줄의 상태 기계.
   프런트 디자인 명세 3~5장. 네트워크를 부르지 않고, DOM은 #ride 안쪽만 만진다.
   화면 코드(qu-student.js)는 판정·문구 선택·API를 맡고, 여기서는 그리기와 연출만 맡는다.
   지형(qu-ride-terrain.js): 1km 지점을 지날 때마다 사막·도심·바다·북극·숲 중 하나로 길의 풍경이 바뀐다.
   수치(지속시간·속도 배수 등)는 명세의 가정값이다. 의존성 0개, 인라인 스타일·외부 호스트 없음(CSP). */
(() => {
  'use strict';
  const QU = (window.QU = window.QU || {});

  /* ---------- 순수 계산(테스트가 직접 부른다) ---------- */
  const TIERS = {
    shallow: { meters: 100, ms: 1400, fov: 0, lines: 0, shake: 0 },
    mid: { meters: 200, ms: 2000, fov: 6, lines: 12, shake: 1 },
    deep: { meters: 300, ms: 2600, fov: 12, lines: 24, shake: 1.5 },
  };
  const TIER_BY_METERS = { 100: 'shallow', 200: 'mid', 300: 'deep' };
  const STALL_REASONS = ['understanding_gap', 'statement', 'request', 'off_topic'];
  const SPEED = { cruise: 100, wait: 35, stall: 25 };
  const FIRST_BEACON = 7;

  const tierOf = (meters) => TIER_BY_METERS[meters] || null;
  /** 가속 0~35%, 순항 35~75%, 감속 75~100%의 적분이 dm이 되는 정점 속도 (명세 4.3). */
  const peakSpeed = (dm, seconds, vs) => (dm / seconds - 0.175 * vs) / 0.7;
  const speedAt = (t, D, vs, vp) => {
    if (t <= 0) return vs;
    if (t >= D) return 0;
    const a = 0.35 * D;
    const c = 0.75 * D;
    if (t < a) return vs + ((vp - vs) * t) / a;
    if (t < c) return vp;
    return vp * (1 - (t - c) / (D - c));
  };
  const posAt = (t, D, vs, vp) => {
    const a = 0.35 * D;
    const c = 0.75 * D;
    const pa = (a * (vs + vp)) / 2;
    const pc = pa + vp * (c - a);
    if (t <= 0) return 0;
    if (t < a) return vs * t + ((vp - vs) * t * t) / (2 * a);
    if (t < c) return pa + vp * (t - a);
    const len = D - c;
    const u = Math.min(t, D) - c;
    return pc + vp * u - (vp * u * u) / (2 * len);
  };
  const beaconSize = (questions) => ({ 7: 0.3, 8: 0.45, 9: 0.65 }[questions] ?? (questions >= 10 ? 1 : 0));
  /** 마무리 멘트용 km 글자: 1800 → 1.8, 2350 → 2.35, 1000 → 1 (소수 둘째 자리까지). */
  const formatKm = (n) => String(Math.round(n / 10) / 100);
  const formatMeters = (n) => String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  const plainMeters = (n) => String(Math.round(n));
  const easeOutCubic = (x) => 1 - Math.pow(1 - x, 3);
  const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
  const easeInvOutCubic = (y) => 1 - Math.pow(1 - clamp(y, 0, 1), 1 / 3);
  const smooth = (x) => { const u = clamp(x, 0, 1); return u * u * (3 - 2 * u); };
  const rnd01 = (n) => { const x = Math.sin(n * 12.9898) * 43758.5453; return x - Math.floor(x); };
  const withAlpha = (c, a) => {
    const m = /^#([0-9a-f]{6})$/i.exec(c);
    if (m) { const n = parseInt(m[1], 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`; }
    return String(c).replace(/^rgb\((.*)\)$/, `rgba($1,${a})`);
  };
  /** 이동 거리계가 b(m)에 닿는 순간의 장면 위치: 관문은 그 자리의 길 위에 세워 거리계와 풍경이 같은 순간에 바뀐다.
      거리계는 이벤트 시간의 80% 동안 easeOutCubic으로 m0에서 target까지 오른다(advanceSpec.update). */
  const gateZAt = (z0, m0, target, b, D, vs, vp) => z0 + posAt(0.8 * D * easeInvOutCubic((b - m0) / (target - m0)), D, vs, vp);
  /** 지형 모양별 산·건물 높이(0~1 안팎). u는 가로 위치(px + 패럴랙스). */
  const tri = (x) => 1 - Math.abs((((x / Math.PI) % 2) + 2) % 2 - 1);
  function ridgeHeight(kind, u, f1, f2) {
    if (kind === 'dunes') return 0.42 + 0.34 * Math.sin(u * f1 * 0.55) + 0.1 * Math.sin(u * f2 * 0.4 + 0.7);
    if (kind === 'peaks') return 0.22 + 0.62 * tri(u * f1 * 0.9) * (0.6 + 0.4 * Math.sin(u * f2 * 0.6 + 2));
    if (kind === 'swell') return 0.1 + 0.34 * Math.pow(Math.max(0, Math.sin(u * f1 * 0.5)), 3);
    if (kind === 'conifer') return 0.48 + 0.18 * Math.sin(u * f1) + 0.2 * tri(u * 0.05);
    return 0.55 + 0.3 * Math.sin(u * f1) + 0.15 * Math.sin(u * f2 + 1.3); // hills(초원)
  }

  /** 서버 응답 하나 → 주행 이벤트 하나 (명세 3.1). 범주·수준 이름은 읽지 않는다. */
  function decide(resp) {
    const ignore = (why) => ({ type: 'ignore', why });
    if (!resp || typeof resp !== 'object') return ignore('empty');
    if (resp.status === 'judge_failed') return { type: 'fail', kind: 'judge' };
    if (resp.status === 'reply_failed') return { type: 'fail', kind: 'reply' };
    if (resp.status) return ignore('status');
    if (resp.advanced === false) {
      return STALL_REASONS.includes(resp.reason) ? { type: 'stall', reason: resp.reason } : ignore('reason');
    }
    if (resp.advanced === true) {
      const tier = tierOf(resp.meters_gained);
      if (!tier) return ignore('meters_gained');
      const journey = resp.journey && typeof resp.journey === 'object' ? resp.journey : null;
      return { type: 'advance', tier, meters_gained: resp.meters_gained, journey, arrive: !!(journey && journey.arrived) };
    }
    return ignore('fields');
  }

  /* ---------- 도로 기하(명세 4.2) ---------- */
  const CONFETTI_MS = 3600;
  const CONFETTI_N = 56;
  const SEG = 200; // 세그먼트 1개 = 가상 2m = 200 단위
  const ROAD = 2000;
  const CAM_H = 1000;
  const CURVE = (i) => 0.6 * (0.6 * Math.sin(i / 9) + 0.4 * Math.sin(i / 17 + 1)); // 진폭 ≤ 0.6
  const HILL = (i) => 400 * (0.5 * Math.sin(i / 23) + 0.5 * Math.sin(i / 41 + 1)); // 진폭 ≤ 400
  const QUALITY = [
    { seg: 120, layers: 2, lines: true, dpr: 2 },
    { seg: 80, layers: 2, lines: true, dpr: 1.5 },
    { seg: 50, layers: 1, lines: false, dpr: 1 },
  ];

  function shade(hex, amount) {
    const m = /^#?([0-9a-f]{6})$/i.exec(hex || '');
    if (!m) return hex;
    const n = parseInt(m[1], 16);
    const mix = (c) => Math.round(c + (255 - c) * amount);
    return `rgb(${mix(n >> 16)},${mix((n >> 8) & 255)},${mix(n & 255)})`;
  }

  /* ---------- 엔진 ---------- */
  function mount(container, opts = {}) {
    const $ = (sel) => container.querySelector(sel);
    const canvas = $('canvas');
    const odo = $('#ride-odo');
    const gain = $('#ride-gain');
    const notice = $('#ride-notice');
    const live = $('#ride-live');
    if (!canvas || !odo || !gain || !notice || !live) throw new Error('ride: markup is missing');
    const copy = QU.rideCopy;
    if (!copy) throw new Error('ride: copy is missing');
    const clock = opts.now || (() => (typeof performance !== 'undefined' ? performance.now() : Date.now()));
    const RAF = opts.raf || ((fn) => requestAnimationFrame(fn));
    const CAF = opts.caf || ((id) => cancelAnimationFrame(id));
    const timers = new Set();
    const later = (fn, ms) => {
      const id = setTimeout(() => { timers.delete(id); fn(); }, ms);
      timers.add(id);
      return id;
    };
    const unlater = (id) => { clearTimeout(id); timers.delete(id); };

    const mq = typeof matchMedia === 'function' ? matchMedia('(prefers-reduced-motion: reduce)') : null;
    let reduced = opts.reducedMotion != null ? !!opts.reducedMotion : !!(mq && mq.matches);
    let ctx = null;
    try { ctx = canvas.getContext ? canvas.getContext('2d') : null; } catch (e) { ctx = null; }
    let fallback = false;
    let fallbackImg = null;

    const cs = typeof getComputedStyle === 'function' ? getComputedStyle(container) : null;
    const tok = (name, dflt) => (cs && cs.getPropertyValue(name).trim()) || dflt;
    const C = {
      skyTop: tok('--sage-100', '#EAF8EF'), skyBottom: tok('--surface', '#FFFFFF'),
      far: tok('--sage-300', '#A6EBC0'), near: tok('--sage-500', '#3CC08A'),
      road: tok('--forest', '#163C2C'), edge: tok('--deep-edge', '#0B4F42'),
      white: tok('--surface', '#FFFFFF'), sun: tok('--coral-300', '#FFB98F'), gate: tok('--sage-600', '#1E9A72'),
    };
    C.roadAlt = shade(C.road.startsWith('#') ? C.road : '#163C2C', 0.07);
    C.grassA = C.near;
    C.grassB = shade(C.near.startsWith('#') ? C.near : '#3CC08A', 0.08);

    /* 지형: 모듈이 없으면 초원 하나로 이전과 똑같이 그린다. 시드가 같으면 계획도 같다. */
    const T = QU.rideTerrain || null;
    const plan = T ? T.plan(opts.seed) : [{ id: 'meadow', from: 0, km: 0 }];
    const meadowPal = { skyTop: C.skyTop, skyBottom: C.skyBottom, sun: C.sun, far: C.far, near: C.near, groundA: C.grassA, groundB: C.grassB, fog: '#FFFFFF', accent: C.gate };
    const PAL = plan.map((leg) => (T ? T.palette(leg.id, meadowPal) : Object.assign({ ridges: ['hills', 'hills'], props: '' }, meadowPal)));
    const mix = (a, b, t) => (T ? T.mixColor(a, b, t) : (t < 0.5 ? a : b));
    const terrainEl = $('#ride-terrain');
    const stampEl = $('#ride-stamp');

    /* 상태 */
    let state = 'idle';
    let meters = 0;
    let shownMeters = 0;
    let questions = 0;
    let arrivedLatch = false;
    let z = 0; // 장면 위치(가상 m). 거리계와는 별개로, 이동 연출에서만 meters_gained만큼 늘어난다
    let speed = 0;
    let fovBonus = 0;
    let lineCount = 0;
    let shakeAmp = 0;
    let tilt = 0;
    let lamp = 1; // 헤드라이트 밝기(실패 때 흐려짐, 점멸 없음)
    let beacon = 0;
    let gate = 0;
    let q = opts.quality != null ? opts.quality : (typeof navigator !== 'undefined' && navigator.hardwareConcurrency && navigator.hardwareConcurrency <= 2 ? 1 : 0);
    let visible = true;
    let current = null;
    const queue = [];
    let raf = 0;
    let last = 0;
    const frames = [];
    let waitTimer = 0;
    let gainTimer = 0;
    let idleSoon = 0;
    let destroyed = false;
    const gateZ = [];       // k번째 지형 관문의 장면 위치(가상 m). 거리계가 그 지점에 닿는 이벤트가 시작될 때 길 위에 놓인다
    let entered = 0;        // 지금까지 들어선 가장 먼 구간 번호
    let terrainLive = '';   // 이번 이벤트에서 들어선 구간의 스크린 리더 문장
    let stampTimer = 0;
    let trailTimer = 0;
    let confettiT0 = 0;     // 도착 폭죽이 시작된 시각(0이면 없음)
    const warn = (...a) => { if (typeof console !== 'undefined') console.warn('[ride]', ...a); };

    /* ---------- DOM 갱신 ---------- */
    const setState = (s) => { state = s; container.setAttribute('data-state', s); };
    const showOdo = (n) => { odo.textContent = formatMeters(n); };
    const setNotice = (text, kind) => {
      notice.textContent = text;
      notice.setAttribute('data-kind', kind || '');
      notice.hidden = !text;
    };
    const clearNotice = () => setNotice('', '');
    const setLive = (text) => { live.textContent = text; };
    const emit = () => {
      if (typeof opts.onSettled === 'function') opts.onSettled({ state, meters });
      if (typeof CustomEvent === 'function' && container.dispatchEvent) {
        container.dispatchEvent(new CustomEvent('ride:settled', { detail: { state, meters } }));
      }
    };
    const showGain = (m, hold) => {
      unlater(gainTimer);
      gain.textContent = copy.gain(m);
      gain.classList.add('is-on');
      gainTimer = later(() => gain.classList.remove('is-on'), hold);
    };
    const hideGainNow = () => { unlater(gainTimer); gain.classList.remove('is-on'); };

    /* ---------- 지형 구간 ---------- */
    const legName = (k) => (copy.terrain && copy.terrain[plan[k].id]) || '';
    const trail = () => { const out = []; for (let k = 0; k <= entered; k += 1) out.push(legName(k)); return out.filter(Boolean); };
    function paintTerrain() {
      if (!terrainEl) return;
      terrainEl.textContent = legName(entered);
      terrainEl.setAttribute('data-terrain', plan[entered].id);
      terrainEl.hidden = !terrainEl.textContent;
    }
    function showStamp(text, hold = 2800, kind = '') {
      if (!stampEl) return;
      unlater(stampTimer);
      stampEl.textContent = text;
      stampEl.setAttribute('data-kind', kind);
      stampEl.classList.add('is-on');
      stampTimer = later(() => stampEl.classList.remove('is-on'), hold);
    }
    const hideStampNow = () => { unlater(stampTimer); unlater(trailTimer); confettiT0 = 0; if (stampEl) stampEl.classList.remove('is-on'); };
    /** 거리계가 k번째 관문에 닿았다: 칩·표어·스크린 리더 문장과 ride:terrain 이벤트(게이미피케이션이 걸리는 자리). */
    function enterLeg(k) {
      entered = k;
      paintTerrain();
      const name = legName(k);
      if (name) {
        showStamp(copy.terrainEnter(plan[k].km, name));
        terrainLive = copy.live.terrain(plan[k].km, name);
      }
      if (typeof CustomEvent === 'function' && container.dispatchEvent) {
        container.dispatchEvent(new CustomEvent('ride:terrain', { detail: { index: k, id: plan[k].id, km: plan[k].km, from: plan[k].from, visited: trail() } }));
      }
    }
    function syncLegs(m) {
      while (entered + 1 < plan.length && Number.isFinite(m) && m >= plan[entered + 1].from) enterLeg(entered + 1);
    }
    /** 이 이벤트 동안 거리계가 넘는 관문을 길 위에 세운다. */
    function placeGates(spec) {
      for (let k = 1; k < plan.length; k += 1) {
        const b = plan[k].from;
        if (gateZ[k] === undefined && b > spec.m0 && b <= spec.target) {
          gateZ[k] = gateZAt(spec.z0, spec.m0, spec.target, b, spec.D, spec.vs, spec.vp);
        }
      }
    }
    const legAtWorld = (wz) => { let idx = 0; for (let k = 1; k < plan.length; k += 1) if (gateZ[k] !== undefined && wz >= gateZ[k]) idx = k; return idx; };
    /** 카메라가 관문을 지나는 동안 하늘·먼 풍경이 이전 구간에서 새 구간으로 섞인다. */
    function skyMix() {
      for (let k = 1; k < plan.length; k += 1) {
        const g = gateZ[k];
        if (g !== undefined && z >= g - 40 && z < g + 25) return { a: k - 1, b: k, t: smooth((z - (g - 40)) / 65) };
      }
      const idx = legAtWorld(z);
      return { a: idx, b: idx, t: 1 };
    }

    /* ---------- 크기와 품질 ---------- */
    let cw = 0;
    let ch = 0;
    function resize() {
      if (fallback) return;
      const rect = canvas.getBoundingClientRect ? canvas.getBoundingClientRect() : { width: 0, height: 0 };
      const dpr = Math.min(typeof devicePixelRatio === 'number' ? devicePixelRatio : 1, QUALITY[q].dpr);
      const w = Math.max(2, Math.min(1600, Math.round((rect.width || 320) * dpr)));
      const h = Math.max(2, Math.round((rect.height || 240) * dpr));
      if (w !== cw || h !== ch) { cw = w; ch = h; canvas.width = w; canvas.height = h; }
      draw(clock());
    }
    function lowerQuality() {
      if (q >= QUALITY.length - 1) return;
      q += 1;
      frames.length = 0;
      resize();
    }
    function monitor(ms) {
      frames.push(ms);
      if (frames.length > 30) frames.shift();
      if (frames.length === 30 && frames.reduce((a, b) => a + b, 0) / 30 > 24) lowerQuality();
    }

    /* ---------- 그리기 ---------- */
    function draw(now) {
      if (fallback || !ctx || !cw) return;
      const W = cw;
      const H = ch;
      const horizon = H * 0.44;
      const zu = z * 100;
      const base = Math.floor(zu / SEG);
      const pct = (zu % SEG) / SEG;
      const fov = (100 + fovBonus) * (Math.PI / 180);
      const depth = 1 / Math.tan(fov / 2);
      const camY = CAM_H + HILL(base) + (HILL(base + 1) - HILL(base)) * pct;
      const curveNow = CURVE(base);

      // 지형: 카메라가 지나는 구간. 관문 가까이에서는 이전·다음 구간의 하늘과 먼 풍경이 섞인다
      const sm = skyMix();
      const PA = PAL[sm.a];
      const PB = PAL[sm.b];
      const blend = (key) => (sm.a === sm.b ? PA[key] : mix(PA[key], PB[key], sm.t));

      // 하늘과 해의 번짐
      let g = ctx.createLinearGradient(0, 0, 0, horizon);
      g.addColorStop(0, blend('skyTop'));
      g.addColorStop(1, blend('skyBottom'));
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, W, horizon + 1);
      const sunColor = blend('sun');
      g = ctx.createRadialGradient(W * 0.64, horizon, 0, W * 0.64, horizon, H * 0.42);
      g.addColorStop(0, sunColor);
      g.addColorStop(1, withAlpha(sunColor, 0));
      ctx.globalAlpha = 0.32;
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, W, horizon + 1);
      ctx.globalAlpha = 1;

      // 먼 산, 가까운 산(패럴랙스 0.1, 0.25). 구간마다 모양이 다르다: 언덕·모래언덕·빌딩·섬·얼음 봉우리·침엽수
      const ridge = (kind, color, parallax, amp, f1, f2, shift, alpha) => {
        const off = zu * parallax + curveNow * 600 * parallax + shift;
        ctx.globalAlpha = alpha;
        ctx.fillStyle = color;
        if (kind === 'city') {
          const bw = Math.max(14, W / 26) * (parallax > 0.2 ? 1.3 : 1);
          const salt = parallax > 0.2 ? 3 : 0;
          for (let col = Math.floor(off / bw); col * bw - off < W; col += 1) {
            const h = amp * 1.25 * (0.25 + 0.75 * rnd01(col * 7 + salt));
            ctx.fillRect(col * bw - off, horizon - h, bw * 0.9, h + 1);
          }
        } else {
          ctx.beginPath();
          ctx.moveTo(0, horizon + 1);
          for (let x = 0; ; x += 8) {
            const xx = Math.min(x, W);
            const hgt = ridgeHeight(kind, xx + off, f1, f2);
            ctx.lineTo(xx, horizon - amp * hgt);
            if (xx >= W) break;
          }
          ctx.lineTo(W, horizon + 1);
          ctx.closePath();
          ctx.fill();
        }
        ctx.globalAlpha = 1;
      };
      const skyline = (P_, alpha) => {
        ridge(P_.ridges[0], P_.far, 0.1, H * 0.16, 0.0042 * (1600 / Math.max(W, 400)), 0.011, 0, alpha);
        if (QUALITY[q].layers > 1) ridge(P_.ridges[1], P_.near, 0.25, H * 0.09, 0.0075 * (1600 / Math.max(W, 400)), 0.019, 400, alpha);
      };
      if (sm.a === sm.b) skyline(PA, 1);
      else { skyline(PA, 1 - sm.t); skyline(PB, sm.t); }

      // 바닥: 먼 끝의 구간 색으로 깔고, 도로 세그먼트마다 자기 구간의 색으로 덮는다
      ctx.fillStyle = PAL[legAtWorld((base + QUALITY[q].seg) * 2)].groundA;
      ctx.fillRect(0, horizon, W, H - horizon);

      // 도로 세그먼트: 가까운 것부터 투영하고 먼 것부터 그린다
      const N = QUALITY[q].seg;
      const proj = (wx, wy, zr) => {
        const s = depth / zr;
        return { x: W / 2 + s * wx * (W / 2), y: horizon + s * (camY - wy) * (H / 2), w: s * ROAD * (W / 2) };
      };
      const arch = (Pk, p) => {
        const half = p.w * 1.45;
        const hgt = p.w * 1.35;
        const bar = Math.max(2, p.w * 0.16);
        ctx.fillStyle = Pk.accent;
        ctx.fillRect(p.x - half - bar / 2, p.y - hgt, bar, hgt);
        ctx.fillRect(p.x + half - bar / 2, p.y - hgt, bar, hgt);
        ctx.fillRect(p.x - half - bar / 2, p.y - hgt, half * 2 + bar, bar * 1.2);
        ctx.fillStyle = C.white;
        for (let j = 0; j < 5; j += 1) {
          ctx.beginPath();
          ctx.arc(p.x - half + (half * 2 * j) / 4, p.y - hgt + bar * 0.6, Math.max(1, bar * 0.3), 0, 6.2832);
          ctx.fill();
        }
      };
      const roadside = (Ps, i, p) => {
        const every = Ps.props === 'tower' ? 8 : 6;
        if (i % every !== 0) return;
        const side = Math.floor(i / every) % 2 === 0 ? 1 : -1;
        const u = p.w;
        const x0 = p.x + side * u * (1.9 + 0.9 * rnd01(i + 3));
        const y0 = p.y;
        const r = rnd01(i);
        ctx.fillStyle = Ps.accent;
        if (Ps.props === 'cactus') {
          const tw = u * 0.1; const th = u * (0.45 + 0.25 * r);
          ctx.fillRect(x0 - tw / 2, y0 - th, tw, th);
          ctx.fillRect(x0 - tw * 2.1, y0 - th * 0.6, tw * 1.6, tw * 0.8);
          ctx.fillRect(x0 - tw * 2.1, y0 - th * 0.6 - tw * 1.6, tw * 0.8, tw * 1.7);
          ctx.fillRect(x0 + tw * 0.5, y0 - th * 0.45, tw * 1.6, tw * 0.8);
          ctx.fillRect(x0 + tw * 1.3, y0 - th * 0.45 - tw * 1.4, tw * 0.8, tw * 1.5);
        } else if (Ps.props === 'tower') {
          const bw = u * 0.34; const bh = u * (0.7 + 0.9 * r);
          ctx.fillRect(x0 - bw / 2, y0 - bh, bw, bh);
          ctx.fillStyle = C.white; ctx.globalAlpha = 0.5;
          for (let row = 1; row < 5; row += 1) ctx.fillRect(x0 - bw * 0.3, y0 - bh + (bh * row) / 5.4, bw * 0.6, Math.max(1, bh * 0.04));
          ctx.globalAlpha = 1;
        } else if (Ps.props === 'buoy') {
          const rr = u * 0.1;
          ctx.beginPath(); ctx.arc(x0, y0 - rr, rr, 0, 6.2832); ctx.fill();
          ctx.fillStyle = C.white; ctx.fillRect(x0 - rr, y0 - rr * 1.15, rr * 2, Math.max(1, rr * 0.35));
        } else if (Ps.props === 'ice') {
          const ih = u * (0.5 + 0.4 * r); const iw = u * 0.17;
          ctx.beginPath(); ctx.moveTo(x0 - iw, y0); ctx.lineTo(x0 - iw * 0.2, y0 - ih); ctx.lineTo(x0 + iw, y0); ctx.closePath(); ctx.fill();
          ctx.fillStyle = C.white; ctx.globalAlpha = 0.55;
          ctx.beginPath(); ctx.moveTo(x0 - iw * 0.2, y0 - ih); ctx.lineTo(x0 + iw * 0.15, y0 - ih * 0.25); ctx.lineTo(x0 - iw * 0.45, y0 - ih * 0.25); ctx.closePath(); ctx.fill();
          ctx.globalAlpha = 1;
        } else if (Ps.props === 'pine') {
          const ph = u * (0.6 + 0.35 * r); const pw = u * 0.2;
          ctx.fillStyle = '#6B4F3A'; ctx.fillRect(x0 - pw * 0.12, y0 - ph * 0.2, pw * 0.24, ph * 0.2);
          ctx.fillStyle = Ps.accent;
          ctx.beginPath(); ctx.moveTo(x0 - pw, y0 - ph * 0.18); ctx.lineTo(x0, y0 - ph * 0.7); ctx.lineTo(x0 + pw, y0 - ph * 0.18); ctx.closePath(); ctx.fill();
          ctx.beginPath(); ctx.moveTo(x0 - pw * 0.75, y0 - ph * 0.5); ctx.lineTo(x0, y0 - ph); ctx.lineTo(x0 + pw * 0.75, y0 - ph * 0.5); ctx.closePath(); ctx.fill();
        }
      };
      const segs = [];
      let x = 0;
      let dx = -curveNow * pct;
      let maxY = H;
      let farCx = W / 2;
      let farY = horizon;
      for (let n = 0; n < N; n += 1) {
        const i = base + n;
        const zr1 = i * SEG - zu + CAM_H * 0.84;
        const zr2 = zr1 + SEG;
        if (zr1 <= depth) { x += dx; dx += CURVE(i); continue; }
        const p1 = proj(-x, HILL(i), zr1);
        const p2 = proj(-x - dx, HILL(i + 1), zr2);
        x += dx;
        dx += CURVE(i);
        if (p2.y >= maxY || p2.y >= p1.y) continue;
        segs.push({ i, p1, p2 });
        maxY = p2.y;
        farCx = p2.x;
        farY = p2.y;
      }
      for (let k = segs.length - 1; k >= 0; k -= 1) {
        const { i, p1, p2 } = segs[k];
        const band = Math.floor(i / 3) % 2 === 0;
        const leg = legAtWorld(i * 2);
        const Ps = PAL[leg];
        ctx.fillStyle = band ? Ps.groundA : Ps.groundB;
        ctx.fillRect(0, p2.y, W, p1.y - p2.y + 1);
        const quad = (c, a, b, wa, wb) => {
          ctx.fillStyle = c;
          ctx.beginPath();
          ctx.moveTo(a.x - wa, a.y); ctx.lineTo(a.x + wa, a.y);
          ctx.lineTo(b.x + wb, b.y); ctx.lineTo(b.x - wb, b.y);
          ctx.closePath(); ctx.fill();
        };
        quad(band ? C.edge : C.white, p1, p2, p1.w * 1.14, p2.w * 1.14); // 길 가장자리
        quad(band ? C.road : C.roadAlt, p1, p2, p1.w, p2.w); // 길 바닥
        if (band) { // 차선
          [-1 / 3, 1 / 3].forEach((lane) => {
            ctx.fillStyle = C.white;
            ctx.beginPath();
            const w1 = p1.w * 0.012; const w2 = p2.w * 0.012;
            ctx.moveTo(p1.x + p1.w * lane - w1, p1.y); ctx.lineTo(p1.x + p1.w * lane + w1, p1.y);
            ctx.lineTo(p2.x + p2.w * lane + w2, p2.y); ctx.lineTo(p2.x + p2.w * lane - w2, p2.y);
            ctx.closePath(); ctx.fill();
          });
        }
        if (i % 50 === 0) { // 100m 표지판: 글자 없는 작은 마름모
          const sx = p1.x + p1.w * 1.38;
          const r = Math.max(2, p1.w * 0.07);
          ctx.strokeStyle = C.white; ctx.lineWidth = Math.max(1, r * 0.18);
          ctx.beginPath(); ctx.moveTo(sx, p1.y); ctx.lineTo(sx, p1.y - r * 2.4); ctx.stroke();
          ctx.fillStyle = C.white;
          ctx.beginPath();
          ctx.moveTo(sx, p1.y - r * 3.4); ctx.lineTo(sx + r, p1.y - r * 2.4);
          ctx.lineTo(sx, p1.y - r * 1.4); ctx.lineTo(sx - r, p1.y - r * 2.4);
          ctx.closePath(); ctx.fill();
        }
        // 길가 사물: 지형마다 다르다(초원은 없다). 가까이는 키가 크고 멀리는 작게 보인다
        if (QUALITY[q].layers > 1 && Ps.props && p1.w > 3) roadside(Ps, i, p1);
        // 지형 관문: 새 구간이 시작되는 자리에 세운 아치
        for (let k = 1; k < plan.length; k += 1) if (gateZ[k] !== undefined && Math.floor(gateZ[k] / 2) === i) arch(PAL[k], p1);
      }

      // 지평선의 안개
      const fogColor = blend('fog');
      g = ctx.createLinearGradient(0, horizon - H * 0.05, 0, horizon + H * 0.07);
      g.addColorStop(0, withAlpha(fogColor, 0));
      g.addColorStop(0.5, withAlpha(fogColor, 0.55));
      g.addColorStop(1, withAlpha(fogColor, 0));
      ctx.fillStyle = g;
      ctx.fillRect(0, horizon - H * 0.05, W, H * 0.12);

      // 도착 비콘과 게이트
      if (gate > 0) {
        const s = 0.65 + 0.35 * gate;
        const yb = horizon + s * s * (H - horizon) * 0.92;
        const half = s * W * 0.34;
        const top = yb - s * H * 0.6;
        ctx.fillStyle = C.gate;
        ctx.fillRect(W / 2 - half - W * 0.012 * s, top, W * 0.024 * s, yb - top);
        ctx.fillRect(W / 2 + half - W * 0.012 * s, top, W * 0.024 * s, yb - top);
        ctx.fillRect(W / 2 - half - W * 0.012 * s, top, half * 2 + W * 0.024 * s, H * 0.035 * s);
        ctx.fillStyle = C.white;
        for (let k = 0; k < 7; k += 1) {
          ctx.beginPath();
          ctx.arc(W / 2 - half + (half * 2 * k) / 6, top + H * 0.0175 * s, Math.max(2, H * 0.008 * s), 0, 6.2832);
          ctx.fill();
        }
      } else if (beacon > 0) {
        const bh = H * 0.34 * beacon;
        const bw = W * 0.03 * (0.5 + beacon);
        const cx = farY < horizon + 4 ? farCx : W / 2;
        g = ctx.createLinearGradient(0, horizon - bh, 0, horizon);
        g.addColorStop(0, 'rgba(30,154,114,0)');
        g.addColorStop(1, C.gate);
        ctx.globalAlpha = clamp(0.35 + beacon * 0.6, 0, 1);
        ctx.fillStyle = g;
        ctx.fillRect(cx - bw / 2, horizon - bh, bw, bh);
        ctx.globalAlpha = 1;
      }

      // 속도선: 번쩍이지 않고 중심에서 바깥으로 흐른다
      if (lineCount > 0 && QUALITY[q].lines && speed > 1) {
        const ratio = clamp(speed / SPEED.cruise, 0, 1.6);
        ctx.strokeStyle = C.white;
        ctx.globalAlpha = 0.3;
        ctx.lineWidth = Math.max(1, W / 900);
        const R = Math.hypot(W, H) * 0.6;
        for (let k = 0; k < lineCount; k += 1) {
          const a = (k * 2.399963 + 0.5) % 6.2832;
          const f = ((now / 700) * ratio + k / lineCount) % 1;
          const r0 = R * (0.18 + 0.7 * f);
          const r1 = r0 + R * 0.12 * ratio;
          ctx.beginPath();
          ctx.moveTo(W / 2 + Math.cos(a) * r0, horizon + Math.sin(a) * r0 * 0.7);
          ctx.lineTo(W / 2 + Math.cos(a) * r1, horizon + Math.sin(a) * r1 * 0.7);
          ctx.stroke();
        }
        ctx.globalAlpha = 1;
      }

      // 헤드라이트와 핸들바·계기판 프레임(숫자는 그리지 않는다)
      g = ctx.createRadialGradient(W / 2, H * 0.98, 0, W / 2, H * 0.98, H * 0.55);
      g.addColorStop(0, C.white);
      g.addColorStop(1, 'rgba(255,255,255,0)');
      ctx.globalAlpha = 0.28 * lamp;
      ctx.fillStyle = g;
      ctx.fillRect(0, H * 0.45, W, H * 0.55);
      ctx.globalAlpha = 1;
      const unit = H / 240;
      ctx.save();
      ctx.translate(W / 2, H);
      ctx.rotate((tilt * Math.PI) / 180);
      ctx.translate(0, Math.sin(now / 38) * shakeAmp * (speed > 1 ? 1 : 0) * unit);
      ctx.fillStyle = C.edge;
      ctx.fillRect(-W * 0.46, -28 * unit, W * 0.92, 7 * unit); // 바
      ctx.fillStyle = C.road;
      ctx.beginPath(); ctx.ellipse(-W * 0.43, -26 * unit, 14 * unit, 24 * unit, 0, 0, 6.2832); ctx.fill(); // 그립
      ctx.beginPath(); ctx.ellipse(W * 0.43, -26 * unit, 14 * unit, 24 * unit, 0, 0, 6.2832); ctx.fill();
      ctx.fillStyle = C.road;
      ctx.beginPath(); ctx.arc(0, -6 * unit, 38 * unit, Math.PI, 0); ctx.closePath(); ctx.fill(); // 계기판
      ctx.strokeStyle = C.white; ctx.globalAlpha = 0.55; ctx.lineWidth = 2 * unit;
      ctx.beginPath(); ctx.arc(0, -6 * unit, 28 * unit, Math.PI * 1.1, Math.PI * 1.9); ctx.stroke();
      ctx.globalAlpha = 1;
      ctx.fillStyle = C.white; ctx.globalAlpha = 0.4 + 0.6 * lamp;
      ctx.beginPath(); ctx.arc(0, -40 * unit, 4 * unit, 0, 6.2832); ctx.fill(); // 램프
      ctx.globalAlpha = 1;
      ctx.restore();

      // 도착 폭죽: 양쪽 아래에서 쏘아 올려 포물선으로 떨어지는 색종이(시드 없는 고정 난수라 같은 모양)
      if (confettiT0 > 0) {
        const el = now - confettiT0;
        if (el > CONFETTI_MS) confettiT0 = 0;
        else if (el >= 0) {
          const colors = [C.gate, C.sun, '#FFD166', '#4FC3F7', '#F78FB3', '#FFFFFF'];
          const fade = clamp((CONFETTI_MS - el) / 900, 0, 1);
          for (let k = 0; k < CONFETTI_N; k += 1) {
            const r1 = rnd01(k * 3 + 1); const r2 = rnd01(k * 3 + 2); const r3 = rnd01(k * 3 + 3);
            const sec = el / 1000 - r3 * 0.7;
            if (sec < 0) continue;
            const left = k % 2 === 0;
            const ang = -Math.PI / 2 + (r1 - 0.5) * 1.5 + (left ? 0.25 : -0.25);
            const v = (0.7 + 0.7 * r2) * H;
            const tau = 0.9; // 색종이는 공기 저항으로 올라가다 천천히 내려온다
            const kk = 1 - Math.exp(-sec / tau);
            const px = (left ? W * 0.18 : W * 0.82) + Math.cos(ang) * v * tau * kk + Math.sin(sec * 5 + k) * unit * 6;
            const py = H * 0.86 + Math.sin(ang) * v * tau * kk + H * 0.7 * tau * (sec - tau * kk);
            const sz = unit * (3 + 3 * r3);
            ctx.save();
            ctx.globalAlpha = fade;
            ctx.translate(px, py);
            ctx.rotate(sec * (4 + 8 * r2));
            ctx.fillStyle = colors[k % colors.length];
            ctx.fillRect(-sz, -sz / 2, sz * 2, sz);
            ctx.restore();
          }
        }
      }
    }

    /* ---------- 재생 ---------- */
    const idleOrArrived = () => setState(arrivedLatch ? 'arrived' : 'idle');
    function finish(spec, snapped) {
      if (current !== spec) return;
      spec.apply(snapped);
      current = null;
      emit();
      next();
    }
    function next() {
      if (current || destroyed) return;
      const spec = queue.shift();
      if (spec) start(spec);
      else if (state !== 'waiting') draw(clock());
    }
    function start(spec) {
      current = spec;
      spec.t0 = clock();
      spec.begin();
      if (reduced || fallback || !visible) { finish(spec, true); return; }
      loop();
    }
    function play(spec) {
      return new Promise((resolve) => {
        spec.resolve = resolve;
        queue.push(spec);
        // 겹침(명세 4.8): 둘 이상 쌓이면 진행 중인 것과 앞쪽은 즉시 완료(snap)하고 마지막만 재생한다
        if (queue.length + (current ? 1 : 0) >= 2) {
          if (current) { const running = current; current = null; running.apply(true); }
          while (queue.length > 1) {
            const skipped = queue.shift();
            skipped.begin();
            skipped.apply(true);
          }
        }
        next();
      });
    }
    const settle = (spec) => { if (spec.resolve) spec.resolve(); };

    function advanceSpec(ev) {
      const t = TIERS[ev.tier];
      const spec = {
        D: t.ms / 1000, vs: 0, vp: 0, z0: 0, m0: 0, target: 0,
        begin() {
          unlater(waitTimer); unlater(idleSoon);
          clearNotice(); hideGainNow(); lamp = 1;
          spec.m0 = meters;
          spec.target = meters + ev.meters_gained;
          const j = ev.journey;
          if (j && Number.isFinite(j.meters) && j.meters !== spec.target) {
            warn('server meters differ from the screen total; the server wins', j.meters, spec.target);
            spec.target = j.meters;
          }
          spec.vs = state === 'waiting' || speed > 1 ? SPEED.wait : 0;
          spec.vp = peakSpeed(ev.meters_gained, spec.D, spec.vs);
          spec.z0 = z;
          spec.q0 = questions;
          placeGates(spec);
          setState('advancing');
          showGain(ev.meters_gained, t.ms + 1200);
          if (!reduced && !fallback && visible) { lineCount = t.lines; shakeAmp = t.shake; }
        },
        update(now) {
          const e = Math.min((now - spec.t0) / 1000, spec.D);
          speed = speedAt(e, spec.D, spec.vs, spec.vp);
          z = spec.z0 + posAt(e, spec.D, spec.vs, spec.vp);
          fovBonus = t.fov * clamp(speed / spec.vp, 0, 1);
          shownMeters = spec.m0 + (spec.target - spec.m0) * easeOutCubic(Math.min(1, e / (spec.D * 0.8)));
          showOdo(shownMeters);
          syncLegs(shownMeters);
          const toQ = ev.journey && Number.isFinite(ev.journey.questions) ? ev.journey.questions : spec.q0 + 1;
          beacon = beaconSize(spec.q0) + (beaconSize(toQ) - beaconSize(spec.q0)) * (0.5 - 0.5 * Math.cos(Math.PI * Math.min(1, e / spec.D)));
          return e >= spec.D;
        },
        apply() {
          meters = spec.target;
          shownMeters = meters;
          showOdo(meters);
          syncLegs(meters);
          z = spec.z0 + ev.meters_gained;
          speed = 0; fovBonus = 0; lineCount = 0; shakeAmp = 0;
          if (ev.journey && Number.isFinite(ev.journey.questions)) questions = ev.journey.questions; else questions += 1;
          beacon = beaconSize(questions);
          if (ev.arrive) {
            arrivedLatch = true;
            gate = 1;
            setState('arrived');
            const names = trail();
            const km = formatKm(meters);
            setLive([copy.live.arrive(plainMeters(meters)), copy.live.congrats(km), terrainLive, names.length > 1 ? copy.live.trail(names) : ''].filter(Boolean).join(' '));
            // 마무리 멘트를 먼저 오래 보여 주고, 지형을 지났다면 이어서 지나온 길을 보여 준다
            showStamp(copy.congrats(km), names.length > 1 ? 4200 : 6000, 'cheer');
            if (names.length > 1) trailTimer = later(() => showStamp(copy.terrainTrail(names), 4000), 4400);
          } else {
            idleOrArrived();
            setLive([copy.live.advance(ev.meters_gained, plainMeters(meters)), terrainLive].filter(Boolean).join(' '));
          }
          terrainLive = '';
          draw(clock());
          settle(spec);
        },
      };
      if (ev.arrive && !reduced && !fallback) {
        // 마지막 ADVANCE 뒤에 게이트로 진입한다: 같은 이벤트 안에서 이어서 재생(명세 3.2의 ARRIVE)
        const inner = spec.update;
        spec.update = (now) => {
          const elapsed = (now - spec.t0) / 1000;
          if (elapsed < spec.D) return inner(now);
          if (!spec.arriveAt) { spec.arriveAt = now; setState('arrived'); inner(spec.t0 + spec.D * 1000); confettiT0 = now; }
          const a = clamp((now - spec.arriveAt) / 1800, 0, 1);
          gate = easeOutCubic(a);
          speed = 40 * (1 - a);
          z += speed * 0.016;
          return a >= 1;
        };
      }
      return spec;
    }

    function stallSpec(reason) {
      const spec = {
        begin() {
          unlater(waitTimer); unlater(idleSoon);
          hideGainNow();
          setNotice(copy.notice[reason] || copy.notice.statement, 'stall');
          setState('stalled');
          spec.v0 = speed > 1 ? speed : SPEED.wait;
        },
        update(now) {
          const e = (now - spec.t0) / 700;
          speed = e < 0.5 ? spec.v0 + (SPEED.stall - spec.v0) * (e * 2) : SPEED.stall * (1 - (e - 0.5) * 2);
          z += Math.max(0, speed) * 0.012;
          tilt = Math.sin(Math.PI * clamp(e, 0, 1)) * 2.2;
          return e >= 1;
        },
        apply() { speed = 0; tilt = 0; lineCount = 0; idleOrArrived(); settle(spec); },
      };
      return spec;
    }

    function failSpec(kind) {
      const spec = {
        begin() {
          unlater(waitTimer); unlater(idleSoon);
          hideGainNow();
          setNotice(copy.failed, 'fail');
          setLive(copy.live.fail);
          setState('failed');
          spec.v0 = speed;
          spec.kind = kind;
        },
        update(now) {
          const e = clamp((now - spec.t0) / 900, 0, 1);
          speed = spec.v0 * Math.pow(1 - e, 2);
          z += speed * 0.012;
          lamp = 1 - 0.65 * e; // 서서히 흐려진다(점멸 금지)
          return e >= 1;
        },
        apply() { speed = 0; lamp = 0.35; lineCount = 0; idleOrArrived(); settle(spec); },
      };
      return spec;
    }

    /* ---------- 루프 ---------- */
    function needsLoop() {
      return !destroyed && !fallback && !reduced && visible && !(typeof document !== 'undefined' && document.hidden) && (state === 'waiting' || current || speed > 0.5 || (confettiT0 > 0 && clock() - confettiT0 < CONFETTI_MS));
    }
    function loop() {
      if (raf || !needsLoop()) return;
      last = clock();
      raf = RAF(frame);
    }
    function frame() {
      raf = 0;
      const now = clock();
      const dt = clamp((now - last) / 1000, 0, 0.1);
      last = now;
      if (current) {
        if (current.update(now, dt)) { finish(current, false); }
      } else if (state === 'waiting') {
        speed += (SPEED.wait - speed) * (1 - Math.exp(-dt / 0.1));
        z += speed * dt;
      } else {
        speed *= Math.exp(-dt / 0.2);
        if (speed < 0.5) speed = 0;
        z += speed * dt;
      }
      draw(now);
      monitor(dt * 1000);
      if (needsLoop()) raf = RAF(frame);
    }
    const stopLoop = () => { if (raf) { CAF(raf); raf = 0; } };

    /* ---------- 숨김·화면 밖·시스템 설정 ---------- */
    const finishAll = () => {
      if (current) finish(current, true);
      while (queue.length) { const s = queue.shift(); s.begin(); s.apply(true); }
    };
    function onVisibility() {
      if (typeof document !== 'undefined' && document.hidden) { stopLoop(); finishAll(); } else { draw(clock()); loop(); }
    }
    function onMotionChange(e) {
      reduced = opts.reducedMotion != null ? reduced : !!e.matches;
      stopLoop();
      finishAll();
      speed = 0; fovBonus = 0; lineCount = 0; shakeAmp = 0; tilt = 0;
      draw(clock());
    }
    let io = null;
    if (typeof IntersectionObserver === 'function') {
      io = new IntersectionObserver((entries) => {
        visible = entries.some((en) => en.isIntersecting);
        if (!visible) { stopLoop(); finishAll(); } else { draw(clock()); loop(); }
      });
      io.observe(container);
    }
    let ro = null;
    if (typeof ResizeObserver === 'function') { ro = new ResizeObserver(() => resize()); ro.observe(canvas); }
    if (typeof document !== 'undefined' && document.addEventListener) document.addEventListener('visibilitychange', onVisibility);
    if (mq && mq.addEventListener) mq.addEventListener('change', onMotionChange);
    const onLost = () => enterFallback();
    if (canvas.addEventListener) canvas.addEventListener('contextlost', onLost);

    function enterFallback() {
      if (fallback) return;
      fallback = true;
      stopLoop();
      finishAll();
      canvas.hidden = true;
      if (typeof document !== 'undefined' && document.createElement) {
        fallbackImg = document.createElement('img');
        fallbackImg.className = 'ride-fallback';
        fallbackImg.setAttribute('src', 'assets/ride-fallback.svg');
        fallbackImg.setAttribute('alt', '');
        if (canvas.parentNode && canvas.parentNode.insertBefore) canvas.parentNode.insertBefore(fallbackImg, canvas);
      }
    }
    if (!ctx) enterFallback();

    /* ---------- 컨트롤러(명세 5.4) ---------- */
    setState('idle');
    canvas.setAttribute('aria-hidden', 'true');
    showOdo(0);
    clearNotice();
    gain.classList.remove('is-on');
    paintTerrain();
    resize();

    const api = {
      setJourney(j, o = {}) {
        if (!j || !Number.isFinite(j.meters)) return;
        stopLoop();
        finishAll();
        meters = j.meters;
        shownMeters = meters;
        z = meters; // 새로고침 뒤: 지나온 관문은 길 뒤에 두고 지금 구간으로 시작한다
        gateZ.length = 0;
        entered = T ? T.indexAt(plan, meters) : 0;
        for (let k = 1; k <= entered; k += 1) gateZ[k] = plan[k].from;
        terrainLive = '';
        hideStampNow();
        paintTerrain();
        questions = Number.isFinite(j.questions) ? j.questions : 0;
        arrivedLatch = !!j.arrived;
        beacon = beaconSize(questions);
        gate = arrivedLatch ? 1 : 0;
        speed = 0; fovBonus = 0; lineCount = 0; shakeAmp = 0; tilt = 0;
        showOdo(meters);
        idleOrArrived();
        draw(clock());
        if (o.animate) warn('setJourney animates nothing; use advance()');
      },
      waiting(on) {
        if (destroyed) return;
        if (on) {
          unlater(waitTimer); unlater(idleSoon);
          clearNotice();
          hideGainNow();
          setLive('');
          setState('waiting');
          setNotice(copy.reading, 'wait');
          waitTimer = later(() => { if (state === 'waiting') setNotice(copy.slow, 'wait'); }, 20000);
          if (lamp < 1) lamp = 1;
          if (!reduced && !fallback) loop();
        } else {
          unlater(waitTimer);
          if (notice.getAttribute('data-kind') === 'wait') clearNotice();
          // 곧바로 이벤트가 이어지지 않으면 정지로 돌아간다
          idleSoon = later(() => { if (state === 'waiting' && !current && !queue.length) { idleOrArrived(); } }, 0);
        }
      },
      advance(ev) {
        if (!ev || !tierOf(ev.meters_gained)) { warn('advance ignored', ev && ev.meters_gained); return Promise.resolve(); }
        ev = { ...ev, tier: TIERS[ev.tier] ? ev.tier : tierOf(ev.meters_gained), arrive: ev.arrive != null ? !!ev.arrive : !!(ev.journey && ev.journey.arrived) };
        return play(advanceSpec(ev));
      },
      stall(reason) { return play(stallSpec(reason)); },
      fail(kind) { return play(failSpec(kind)); },
      arrive() {
        if (arrivedLatch) return Promise.resolve();
        arrivedLatch = true;
        return play({
          begin() { setState('arrived'); },
          update(now) { const a = clamp((now - this.t0) / 1800, 0, 1); gate = easeOutCubic(a); speed = 40 * (1 - a); return a >= 1; },
          apply() { gate = 1; speed = 0; setLive(copy.live.arrive(plainMeters(meters))); draw(clock()); },
        });
      },
      destroy() {
        destroyed = true;
        stopLoop();
        timers.forEach((id) => clearTimeout(id));
        timers.clear();
        queue.length = 0;
        current = null;
        if (io) io.disconnect();
        if (ro) ro.disconnect();
        if (typeof document !== 'undefined' && document.removeEventListener) document.removeEventListener('visibilitychange', onVisibility);
        if (mq && mq.removeEventListener) mq.removeEventListener('change', onMotionChange);
        if (canvas.removeEventListener) canvas.removeEventListener('contextlost', onLost);
        if (fallbackImg && fallbackImg.parentNode) fallbackImg.parentNode.removeChild(fallbackImg);
        odo.textContent = '';
        if (terrainEl) terrainEl.textContent = '';
        if (stampEl) { stampEl.textContent = ''; stampEl.classList.remove('is-on'); }
        gain.textContent = '';
        notice.textContent = '';
        live.textContent = '';
      },
      // 지금까지 지나온 구간 이름(처음 → 지금)
      visited() { return trail(); },
      // 테스트가 읽는 값
      get plan() { return plan.map((l) => ({ ...l })); },
      get terrain() { return plan[entered].id; },
      get cheering() { return confettiT0 > 0 && clock() - confettiT0 < CONFETTI_MS; },
      get state() { return state; },
      get meters() { return meters; },
      get quality() { return q; },
    };
    return api;
  }

  QU.ride = { mount, decide, core: { TIERS, SPEED, tierOf, peakSpeed, speedAt, posAt, beaconSize, formatMeters, plainMeters, FIRST_BEACON, gateZAt, easeOutCubic, formatKm } };
})();
