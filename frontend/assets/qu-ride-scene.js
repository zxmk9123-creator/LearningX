/* 주행 장면의 1인칭 차 앞부분과 길가 사물(그리기만: DOM·네트워크·저장소 없음, 인라인 스타일 없음).
   - drawCar: 운전석에서 본 차의 앞부분. 가운데 앞머리(노즈)와 양쪽 앞바퀴가 보이고, 바퀴는 달린 거리(turns)만큼 굴러간다
     (트레드 줄무늬가 위로 흐르고 옆면의 점선 띠가 돈다). 글자·상표 없는 원본 도형이다.
   - pick/drawProp: 길가의 나무·덤불 같은 사물. 같은 구간 번호면 언제나 같은 자리에 같은 모양이 서고(시드 없는 고정 난수),
     자리·간격·크기·가까운 정도는 비정형이다. 지형마다 어울리는 사물이 다르다(초원·사막·도심·바다·북극·숲).
     빠를수록 가까운 사물 뒤에 옅은 잔상이 끌려 속도감을 준다.
   화면에 글자나 수준 낱말은 없다. */
(() => {
  'use strict';
  const QU = (window.QU = window.QU || {});
  const TAU = Math.PI * 2;
  const rnd01 = (n) => { const x = Math.sin(n * 12.9898) * 43758.5453; return x - Math.floor(x); };
  const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));

  /* ---------- 색 ---------- */
  const memo = new Map();
  function rgb(c) {
    let m = /^#?([0-9a-f]{6})$/i.exec(c || '');
    if (m) { const n = parseInt(m[1], 16); return [n >> 16, (n >> 8) & 255, n & 255]; }
    m = /^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/i.exec(c || '');
    return m ? [Number(m[1]), Number(m[2]), Number(m[3])] : [60, 140, 100];
  }
  /** c를 k(-1~1)만큼 어둡게(-)·밝게(+) 한다. */
  function tone(c, k) {
    const key = `${c}|${k}`;
    if (memo.has(key)) return memo.get(key);
    const base = rgb(c);
    const to = k < 0 ? 0 : 255;
    const a = Math.abs(k);
    const out = `rgb(${base.map((v) => Math.round(v + (to - v) * a)).join(',')})`;
    if (memo.size > 400) memo.clear();
    memo.set(key, out);
    return out;
  }

  /* ---------- 지형별 길가 사물 ---------- */
  // density: 한 구간(가상 2 m)의 한쪽 길가에 사물이 설 확률. kinds: [사물, 가중치]
  const THEMES = {
    meadow: { seed: 1, density: 0.46, kinds: [['tree', 4], ['bush', 5], ['flowers', 3], ['post', 1]] },
    desert: { seed: 2, density: 0.4, kinds: [['cactus', 4], ['shrub', 4], ['rock', 3], ['cactusLow', 2]] },
    city: { seed: 3, density: 0.55, kinds: [['tower', 4], ['lamp', 4], ['planter', 3], ['sign', 1]] },
    sea: { seed: 4, density: 0.44, kinds: [['palm', 4], ['reed', 4], ['buoy', 2], ['rock', 2]] },
    arctic: { seed: 5, density: 0.44, kinds: [['crag', 3], ['snowpine', 4], ['mound', 4], ['stake', 1]] },
    forest: { seed: 6, density: 0.66, kinds: [['pine', 5], ['fir', 4], ['birch', 3], ['stump', 2]] },
  };
  const FAR_KINDS = { tower: 0.7, crag: 0.5 }; // 큰 사물은 길에서 더 떨어져 선다

  /** i번째 구간 side(-1 왼쪽, 1 오른쪽)에 서는 사물, 없으면 null. off는 길 반폭의 몇 배 바깥인지. */
  function pick(theme, i, side) {
    const T = THEMES[theme] || THEMES.meadow;
    const s = T.seed * 101 + side * 57.3;
    if (rnd01(i * 1.731 + s) > T.density) return null;
    const total = T.kinds.reduce((a, k) => a + k[1], 0);
    let w = rnd01(i * 3.17 + s + 5) * total;
    let kind = T.kinds[0][0];
    for (const k of T.kinds) { w -= k[1]; if (w <= 0) { kind = k[0]; break; } }
    // 가까운 쪽으로 치우치게(제곱 분포): 길가를 스치는 사물이 많아야 빠르게 지나가는 느낌이 난다
    const near = Math.pow(rnd01(i * 5.3 + s + 2), 1.7);
    return {
      kind,
      off: 1.24 + 1.9 * near + (FAR_KINDS[kind] || 0),
      size: 0.72 + 0.62 * rnd01(i * 2.9 + s + 8),
      tone: rnd01(i * 8.8 + s + 9),
      n: rnd01(i * 6.1 + s + 4) > 0.72 ? 2 : 1,   // 덤불·풀은 가끔 두 덩이
    };
  }

  /* ---------- 사물 그리기 ---------- */
  const BROWN = '#6B4F3A';
  const circle = (ctx, x, y, r) => { ctx.beginPath(); ctx.arc(x, y, Math.max(0.5, r), 0, TAU); ctx.fill(); };
  const tri = (ctx, x, y, w, h) => { ctx.beginPath(); ctx.moveTo(x - w, y); ctx.lineTo(x, y - h); ctx.lineTo(x + w, y); ctx.closePath(); ctx.fill(); };

  const SHAPES = {
    tree(ctx, x, y, s, p, P) {
      ctx.fillStyle = BROWN; ctx.fillRect(x - s * 0.035, y - s * 0.34, s * 0.07, s * 0.34);
      const g = tone(P.accent, -0.1 - 0.16 * p.tone);
      ctx.fillStyle = g; circle(ctx, x, y - s * 0.5, s * 0.25);
      circle(ctx, x - s * 0.14, y - s * 0.4, s * 0.17); circle(ctx, x + s * 0.15, y - s * 0.42, s * 0.16);
      ctx.fillStyle = tone(g, 0.22); circle(ctx, x - s * 0.07, y - s * 0.58, s * 0.12);
    },
    bush(ctx, x, y, s, p, P) {
      const g = tone(P.accent, -0.18 - 0.14 * p.tone);
      ctx.fillStyle = g; circle(ctx, x, y - s * 0.09, s * 0.13); circle(ctx, x - s * 0.13, y - s * 0.06, s * 0.1); circle(ctx, x + s * 0.13, y - s * 0.06, s * 0.1);
      ctx.fillStyle = tone(g, 0.2); circle(ctx, x - s * 0.03, y - s * 0.14, s * 0.06);
    },
    flowers(ctx, x, y, s, p, P) {
      ctx.fillStyle = tone(P.accent, -0.05); ctx.beginPath(); ctx.ellipse(x, y - s * 0.03, s * 0.17, s * 0.05, 0, 0, TAU); ctx.fill();
      const colors = ['#FF8FB1', '#FFD166', '#FFFFFF', '#B79CFF'];
      for (let k = 0; k < 5; k += 1) { ctx.fillStyle = colors[(k + Math.floor(p.tone * 4)) % 4]; circle(ctx, x + (k - 2) * s * 0.07, y - s * (0.07 + 0.04 * ((k * 7) % 3)), s * 0.025); }
    },
    post(ctx, x, y, s) { // 목장 울타리 말뚝
      ctx.fillStyle = '#B9A58B'; ctx.fillRect(x - s * 0.02, y - s * 0.2, s * 0.04, s * 0.2); ctx.fillRect(x - s * 0.02 - s * 0.12, y - s * 0.15, s * 0.28, s * 0.025);
    },
    cactus(ctx, x, y, s, p, P) {
      const tw = s * 0.1; const th = s * (0.45 + 0.25 * p.tone);
      ctx.fillStyle = P.accent;
      ctx.fillRect(x - tw / 2, y - th, tw, th);
      ctx.fillRect(x - tw * 2.1, y - th * 0.6, tw * 1.6, tw * 0.8); ctx.fillRect(x - tw * 2.1, y - th * 0.6 - tw * 1.6, tw * 0.8, tw * 1.7);
      ctx.fillRect(x + tw * 0.5, y - th * 0.45, tw * 1.6, tw * 0.8); ctx.fillRect(x + tw * 1.3, y - th * 0.45 - tw * 1.4, tw * 0.8, tw * 1.5);
    },
    cactusLow(ctx, x, y, s, p, P) { // 둥근 선인장
      ctx.fillStyle = tone(P.accent, -0.1); ctx.beginPath(); ctx.ellipse(x, y - s * 0.07, s * 0.1, s * 0.08, 0, 0, TAU); ctx.fill();
      ctx.fillStyle = '#F7E8C8'; for (let k = -1; k <= 1; k += 1) ctx.fillRect(x + k * s * 0.04, y - s * 0.12, s * 0.008, s * 0.05);
    },
    shrub(ctx, x, y, s, p) { // 마른 덤불
      ctx.strokeStyle = tone('#9C6B3A', -0.1 * p.tone); ctx.lineWidth = Math.max(1, s * 0.018); ctx.lineCap = 'round';
      for (let k = -3; k <= 3; k += 1) { ctx.beginPath(); ctx.moveTo(x, y); ctx.quadraticCurveTo(x + k * s * 0.03, y - s * 0.1, x + k * s * 0.07, y - s * (0.2 - Math.abs(k) * 0.02)); ctx.stroke(); }
    },
    rock(ctx, x, y, s, p, P) {
      ctx.fillStyle = tone(P.accent, -0.25 + 0.2 * p.tone);
      ctx.beginPath(); ctx.moveTo(x - s * 0.15, y); ctx.lineTo(x - s * 0.1, y - s * 0.1); ctx.lineTo(x + s * 0.02, y - s * 0.15); ctx.lineTo(x + s * 0.13, y - s * 0.07); ctx.lineTo(x + s * 0.16, y); ctx.closePath(); ctx.fill();
      ctx.fillStyle = 'rgba(255,255,255,0.22)'; ctx.beginPath(); ctx.moveTo(x - s * 0.1, y - s * 0.1); ctx.lineTo(x + s * 0.02, y - s * 0.15); ctx.lineTo(x - s * 0.02, y - s * 0.07); ctx.closePath(); ctx.fill();
    },
    tower(ctx, x, y, s, p, P) {
      const bw = s * 0.34; const bh = s * (0.7 + 0.9 * p.tone);
      ctx.fillStyle = P.accent; ctx.fillRect(x - bw / 2, y - bh, bw, bh);
      const a0 = ctx.globalAlpha;
      ctx.fillStyle = '#FFFFFF'; ctx.globalAlpha = a0 * 0.5;
      for (let row = 1; row < 5; row += 1) ctx.fillRect(x - bw * 0.3, y - bh + (bh * row) / 5.4, bw * 0.6, Math.max(1, bh * 0.04));
      ctx.globalAlpha = a0;
    },
    lamp(ctx, x, y, s) { // 가로등
      ctx.fillStyle = '#4B5568'; ctx.fillRect(x - s * 0.012, y - s * 0.55, s * 0.024, s * 0.55); ctx.fillRect(x - s * 0.012, y - s * 0.55, s * 0.12, s * 0.02);
      ctx.fillStyle = '#FFE9A8'; circle(ctx, x + s * 0.1, y - s * 0.53, s * 0.03);
    },
    planter(ctx, x, y, s, p, P) {
      ctx.fillStyle = tone(P.accent, 0.15); ctx.fillRect(x - s * 0.1, y - s * 0.07, s * 0.2, s * 0.07);
      ctx.fillStyle = '#4E9E72'; circle(ctx, x - s * 0.04, y - s * 0.11, s * 0.06); circle(ctx, x + s * 0.04, y - s * 0.1, s * 0.055);
    },
    sign(ctx, x, y, s) { // 글자 없는 표지판
      ctx.fillStyle = '#4B5568'; ctx.fillRect(x - s * 0.01, y - s * 0.32, s * 0.02, s * 0.32);
      ctx.fillStyle = '#FFFFFF'; ctx.fillRect(x - s * 0.07, y - s * 0.42, s * 0.14, s * 0.1);
      ctx.fillStyle = '#3CA3D8'; ctx.fillRect(x - s * 0.055, y - s * 0.405, s * 0.11, s * 0.07);
    },
    palm(ctx, x, y, s, p) {
      const lean = (p.tone - 0.5) * s * 0.16;
      ctx.strokeStyle = BROWN; ctx.lineWidth = Math.max(1, s * 0.035); ctx.lineCap = 'round';
      ctx.beginPath(); ctx.moveTo(x, y); ctx.quadraticCurveTo(x + lean * 0.2, y - s * 0.3, x + lean, y - s * 0.55); ctx.stroke();
      ctx.strokeStyle = '#2F9E6B'; ctx.lineWidth = Math.max(1, s * 0.03);
      for (let k = -2; k <= 2; k += 1) { ctx.beginPath(); ctx.moveTo(x + lean, y - s * 0.55); ctx.quadraticCurveTo(x + lean + k * s * 0.08, y - s * 0.68, x + lean + k * s * 0.15, y - s * (0.5 - Math.abs(k) * 0.03)); ctx.stroke(); }
    },
    reed(ctx, x, y, s, p) { // 해변 풀
      ctx.strokeStyle = tone('#B8C56B', -0.12 * p.tone); ctx.lineWidth = Math.max(1, s * 0.016); ctx.lineCap = 'round';
      for (let k = -3; k <= 3; k += 1) { ctx.beginPath(); ctx.moveTo(x + k * s * 0.015, y); ctx.quadraticCurveTo(x + k * s * 0.03, y - s * 0.12, x + k * s * 0.06, y - s * (0.22 - Math.abs(k) * 0.015)); ctx.stroke(); }
    },
    buoy(ctx, x, y, s, p, P) {
      const rr = s * 0.1; ctx.fillStyle = P.accent; circle(ctx, x, y - rr, rr);
      ctx.fillStyle = '#FFFFFF'; ctx.fillRect(x - rr, y - rr * 1.15, rr * 2, Math.max(1, rr * 0.35));
    },
    crag(ctx, x, y, s, p, P) { // 얼음 봉우리
      const ih = s * (0.5 + 0.4 * p.tone); const iw = s * 0.17;
      ctx.fillStyle = P.accent; ctx.beginPath(); ctx.moveTo(x - iw, y); ctx.lineTo(x - iw * 0.2, y - ih); ctx.lineTo(x + iw, y); ctx.closePath(); ctx.fill();
      const a0 = ctx.globalAlpha;
      ctx.fillStyle = '#FFFFFF'; ctx.globalAlpha = a0 * 0.55;
      ctx.beginPath(); ctx.moveTo(x - iw * 0.2, y - ih); ctx.lineTo(x + iw * 0.15, y - ih * 0.25); ctx.lineTo(x - iw * 0.45, y - ih * 0.25); ctx.closePath(); ctx.fill();
      ctx.globalAlpha = a0;
    },
    snowpine(ctx, x, y, s, p, P) {
      const h = s * (0.34 + 0.2 * p.tone); const w = s * 0.12;
      ctx.fillStyle = BROWN; ctx.fillRect(x - w * 0.12, y - h * 0.2, w * 0.24, h * 0.2);
      ctx.fillStyle = tone(P.accent, -0.35); tri(ctx, x, y - h * 0.15, w, h * 0.6); tri(ctx, x, y - h * 0.5, w * 0.75, h * 0.55);
      ctx.fillStyle = '#FFFFFF'; tri(ctx, x, y - h * 0.5, w * 0.5, h * 0.3); tri(ctx, x, y - h * 0.85, w * 0.28, h * 0.2);
    },
    mound(ctx, x, y, s, p, P) { // 눈더미
      ctx.fillStyle = '#FFFFFF'; ctx.beginPath(); ctx.ellipse(x, y - s * 0.04, s * 0.15, s * 0.07, 0, Math.PI, TAU); ctx.fill();
      ctx.fillStyle = tone(P.accent, 0.35); ctx.beginPath(); ctx.ellipse(x + s * 0.03, y - s * 0.02, s * 0.1, s * 0.035, 0, 0, Math.PI); ctx.fill();
    },
    stake(ctx, x, y, s) { // 눈길 표지 막대
      ctx.fillStyle = '#E8644F'; ctx.fillRect(x - s * 0.012, y - s * 0.3, s * 0.024, s * 0.3);
      ctx.fillStyle = '#FFFFFF'; ctx.fillRect(x - s * 0.012, y - s * 0.3, s * 0.024, s * 0.06);
    },
    pine(ctx, x, y, s, p, P) {
      const ph = s * (0.6 + 0.35 * p.tone); const pw = s * 0.2;
      ctx.fillStyle = BROWN; ctx.fillRect(x - pw * 0.12, y - ph * 0.2, pw * 0.24, ph * 0.2);
      ctx.fillStyle = P.accent; tri(ctx, x, y - ph * 0.18, pw, ph * 0.52); tri(ctx, x, y - ph * 0.5, pw * 0.75, ph * 0.5);
      ctx.fillStyle = tone(P.accent, 0.18); tri(ctx, x, y - ph * 0.72, pw * 0.45, ph * 0.28);
    },
    fir(ctx, x, y, s, p, P) { // 작은 전나무 덤불
      const h = s * (0.22 + 0.1 * p.tone); const w = s * 0.12;
      ctx.fillStyle = tone(P.accent, -0.12); tri(ctx, x, y, w, h); tri(ctx, x - w * 0.9, y, w * 0.7, h * 0.7); tri(ctx, x + w * 0.9, y, w * 0.7, h * 0.65);
    },
    birch(ctx, x, y, s, p) {
      ctx.fillStyle = '#F2EFE6'; ctx.fillRect(x - s * 0.02, y - s * 0.46, s * 0.04, s * 0.46);
      ctx.fillStyle = '#3A3A3A'; for (let k = 1; k < 5; k += 1) ctx.fillRect(x - s * 0.02, y - s * 0.09 * k, s * 0.02, s * 0.012);
      ctx.fillStyle = tone('#8FD18A', -0.1 * p.tone); circle(ctx, x, y - s * 0.52, s * 0.16); circle(ctx, x - s * 0.09, y - s * 0.44, s * 0.1); circle(ctx, x + s * 0.09, y - s * 0.45, s * 0.1);
    },
    stump(ctx, x, y, s) {
      ctx.fillStyle = BROWN; ctx.fillRect(x - s * 0.06, y - s * 0.1, s * 0.12, s * 0.1);
      ctx.fillStyle = '#C9A57A'; ctx.beginPath(); ctx.ellipse(x, y - s * 0.1, s * 0.06, s * 0.02, 0, 0, TAU); ctx.fill();
    },
  };

  /** 길가 사물 하나. x, y는 땅에 닿는 자리(px), u는 그 자리의 길 반폭(px), streak은 빠르기(0~1.6)다. */
  function drawProp(ctx, it, x, y, u, P, streak, side) {
    const shape = SHAPES[it.kind];
    if (!shape) return;
    const s = u * it.size;
    if (streak > 0.45 && u > 26) { // 빠를수록 가까운 사물 뒤에 옅은 잔상(길 쪽으로 끌린다)
      const a = ctx.globalAlpha;
      ctx.globalAlpha = a * 0.16 * Math.min(1, streak);
      shape(ctx, x - side * u * 0.1 * streak, y, s * 0.94, it, P);
      ctx.globalAlpha = a;
    }
    shape(ctx, x, y, s, it, P);
    if (it.n === 2 && (it.kind === 'bush' || it.kind === 'reed' || it.kind === 'fir' || it.kind === 'flowers' || it.kind === 'shrub')) {
      shape(ctx, x + side * s * 0.26, y - s * 0.01, s * 0.78, it, P);
    }
  }

  /* ---------- 1인칭 차 앞부분 ---------- */
  /** 바퀴 한 개. (cx, cy)는 바퀴 중심, rx·ry는 반지름, side는 -1(왼쪽)·1(오른쪽), turns는 구른 바퀴 수. */
  function wheel(ctx, cx, cy, rx, ry, side, turns, spin, accent) {
    ctx.fillStyle = '#171B26';
    ctx.beginPath(); ctx.ellipse(cx, cy, rx, ry, 0, 0, TAU); ctx.fill();
    // 트레드: 위쪽 윗면의 줄무늬가 앞으로(위로) 흘러간다
    ctx.save();
    ctx.beginPath(); ctx.ellipse(cx, cy, rx, ry, 0, 0, TAU); ctx.clip();
    const K = 7; const period = (ry * 2) / K;
    const off = (turns * K % 1 + 1) % 1;
    ctx.fillStyle = 'rgba(255,255,255,0.1)';
    for (let k = -1; k <= K; k += 1) ctx.fillRect(cx - rx, cy + ry - (k + off) * period, rx * 2, Math.max(1, period * 0.26));
    ctx.fillStyle = 'rgba(255,255,255,0.12)'; // 윗면의 햇빛
    ctx.beginPath(); ctx.ellipse(cx - side * rx * 0.1, cy - ry * 0.72, rx * 0.7, ry * 0.2, 0, 0, TAU); ctx.fill();
    ctx.restore();
    // 안쪽 옆면(차 쪽): 어두운 면과 돌아가는 점선 띠
    const fx = cx - side * rx * 0.3; const frx = rx * 0.6; const fry = ry * 0.88;
    ctx.fillStyle = '#242A39';
    ctx.beginPath(); ctx.ellipse(fx, cy, frx, fry, 0, 0, TAU); ctx.fill();
    const a = frx * 0.74; const b = fry * 0.76;
    const perimeter = Math.PI * (3 * (a + b) - Math.sqrt((3 * a + b) * (a + 3 * b)));
    ctx.save();
    ctx.strokeStyle = accent; ctx.lineWidth = Math.max(1.5, rx * 0.2);
    ctx.setLineDash([perimeter / 12, perimeter / 12]);
    ctx.lineDashOffset = -turns * perimeter * 2;
    ctx.beginPath(); ctx.ellipse(fx, cy, a, b, 0, 0, TAU); ctx.stroke();
    ctx.restore();
    // 빠를 때는 낱낱의 점선 대신 번진 띠
    if (spin > 0.9) { ctx.strokeStyle = 'rgba(255,255,255,0.14)'; ctx.lineWidth = Math.max(1.5, rx * 0.26); ctx.beginPath(); ctx.ellipse(fx, cy, a, b, 0, 0, TAU); ctx.stroke(); }
    ctx.fillStyle = '#8A93A6'; ctx.beginPath(); ctx.ellipse(fx, cy, frx * 0.22, fry * 0.2, 0, 0, TAU); ctx.fill();
  }

  /** 운전석에서 본 앞머리와 앞바퀴. 원점은 화면 아래 가운데(y는 위로 음수)로 옮겨 둔 상태다. */
  function drawCar(ctx, W, H, unit, s) {
    const body = s.body;
    const rx = Math.min(W * 0.07, 26 * unit);
    const ry = rx * 2.05;
    const wx = Math.min(W * 0.3, 150 * unit);
    const wy = -ry * 0.62;
    const nb = Math.min(W * 0.17, 66 * unit);          // 앞머리 아래 반폭
    const nh = Math.min(H * 0.3, 78 * unit);           // 앞머리 높이
    // 서스펜션 팔
    ctx.strokeStyle = '#11151E'; ctx.lineWidth = Math.max(1.5, 2.4 * unit); ctx.lineCap = 'round';
    [-1, 1].forEach((sd) => {
      ctx.beginPath(); ctx.moveTo(sd * nb * 0.72, -nh * 0.22); ctx.lineTo(sd * (wx - rx * 0.6), wy - ry * 0.18); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(sd * nb * 0.8, -nh * 0.06); ctx.lineTo(sd * (wx - rx * 0.6), wy + ry * 0.16); ctx.stroke();
    });
    // 앞머리: 아래가 넓고 위로 좁아지는 둥근 몸체
    const g = ctx.createLinearGradient(-nb, 0, nb, 0);
    g.addColorStop(0, s.bodyDark); g.addColorStop(0.5, body); g.addColorStop(1, s.bodyDark);
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.moveTo(-nb, 0);
    ctx.quadraticCurveTo(-nb * 0.92, -nh * 0.55, -nb * 0.3, -nh);
    ctx.lineTo(nb * 0.3, -nh);
    ctx.quadraticCurveTo(nb * 0.92, -nh * 0.55, nb, 0);
    ctx.closePath(); ctx.fill();
    ctx.fillStyle = 'rgba(255,255,255,0.28)';           // 가운데 햇빛 줄
    ctx.beginPath(); ctx.moveTo(-nb * 0.1, -nh * 0.05); ctx.lineTo(-nb * 0.06, -nh * 0.98); ctx.lineTo(nb * 0.06, -nh * 0.98); ctx.lineTo(nb * 0.1, -nh * 0.05); ctx.closePath(); ctx.fill();
    ctx.fillStyle = '#11151E';                           // 앞머리 끝 날개
    ctx.beginPath(); ctx.ellipse(0, -nh, nb * 0.34, Math.max(1.5, nh * 0.045), 0, 0, TAU); ctx.fill();
    // 바퀴
    wheel(ctx, -wx, wy, rx, ry, -1, s.turns, s.spin, s.stripe);
    wheel(ctx, wx, wy, rx, ry, 1, s.turns, s.spin, s.stripe);
    // 앞머리 위 램프(실패 때 흐려짐)
    ctx.fillStyle = '#FFFFFF'; ctx.globalAlpha = 0.4 + 0.6 * s.lamp;
    circle(ctx, 0, -nh * 0.45, Math.max(2, 3.4 * unit));
    ctx.globalAlpha = 1;
  }

  QU.rideScene = { pick, drawProp, drawCar, themes: Object.keys(THEMES), kinds: Object.keys(SHAPES), tone };
})();
