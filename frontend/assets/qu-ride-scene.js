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
  const CARBON = '#12151D';
  /** 둥근 사각형 경로(ctx.roundRect가 없는 브라우저에서도 돈다). */
  function rr(ctx, x, y, w, h, r) {
    const k = Math.min(r, w / 2, h / 2);
    ctx.beginPath(); ctx.moveTo(x + k, y);
    ctx.arcTo(x + w, y, x + w, y + h, k); ctx.arcTo(x + w, y + h, x, y + h, k);
    ctx.arcTo(x, y + h, x, y, k); ctx.arcTo(x, y, x + w, y, k);
    ctx.closePath();
  }
  /** 바퀴 한 개. (cx, cy)는 바퀴 중심, rx·ry는 반지름, side는 -1(왼쪽)·1(오른쪽), turns는 구른 바퀴 수. */
  function wheel(ctx, cx, cy, rx, ry, side, turns, spin, accent) {
    ctx.fillStyle = 'rgba(0,0,0,0.26)';                 // 바닥에 닿는 그림자
    ctx.beginPath(); ctx.ellipse(cx, cy + ry * 0.96, rx * 1.35, Math.max(1.5, ry * 0.09), 0, 0, TAU); ctx.fill();
    // 타이어: 위에서 내려다본 트레드 면. 줄무늬가 앞(위)으로 흘러간다
    ctx.save();
    rr(ctx, cx - rx, cy - ry, rx * 2, ry * 2, rx * 0.62); ctx.clip();
    ctx.fillStyle = '#151925'; ctx.fillRect(cx - rx, cy - ry, rx * 2, ry * 2);
    const K = 8; const period = (ry * 2) / K;
    const off = (turns * K % 1 + 1) % 1;
    ctx.fillStyle = 'rgba(255,255,255,0.085)';
    for (let k = -1; k <= K; k += 1) ctx.fillRect(cx - rx, cy + ry - (k + off) * period, rx * 2, Math.max(1, period * 0.24));
    const shade = ctx.createLinearGradient(0, cy - ry, 0, cy + ry);  // 위는 햇빛, 아래는 그늘
    shade.addColorStop(0, 'rgba(255,255,255,0.2)'); shade.addColorStop(0.35, 'rgba(255,255,255,0)'); shade.addColorStop(1, 'rgba(0,0,0,0.34)');
    ctx.fillStyle = shade; ctx.fillRect(cx - rx, cy - ry, rx * 2, ry * 2);
    const round = ctx.createLinearGradient(cx - rx, 0, cx + rx, 0);  // 바깥쪽 어깨는 어둡게
    round.addColorStop(0, side < 0 ? 'rgba(0,0,0,0.34)' : 'rgba(0,0,0,0)'); round.addColorStop(0.5, 'rgba(0,0,0,0)'); round.addColorStop(1, side < 0 ? 'rgba(0,0,0,0)' : 'rgba(0,0,0,0.34)');
    ctx.fillStyle = round; ctx.fillRect(cx - rx, cy - ry, rx * 2, ry * 2);
    ctx.restore();
    // 안쪽 옆면(차 쪽): 어두운 면, 돌아가는 점선 띠, 휠 커버
    const fx = cx - side * rx * 0.34; const frx = rx * 0.56; const fry = ry * 0.86;
    ctx.fillStyle = '#1E2431';
    ctx.beginPath(); ctx.ellipse(fx, cy, frx, fry, 0, 0, TAU); ctx.fill();
    const a = frx * 0.78; const b = fry * 0.8;
    const perimeter = Math.PI * (3 * (a + b) - Math.sqrt((3 * a + b) * (a + 3 * b)));
    ctx.save();
    ctx.strokeStyle = accent; ctx.lineWidth = Math.max(1.5, rx * 0.17);
    ctx.setLineDash([perimeter / 14, perimeter / 14]);
    ctx.lineDashOffset = -turns * perimeter * 2;
    ctx.beginPath(); ctx.ellipse(fx, cy, a, b, 0, 0, TAU); ctx.stroke();
    ctx.restore();
    if (spin > 0.9) { ctx.strokeStyle = 'rgba(255,255,255,0.13)'; ctx.lineWidth = Math.max(1.5, rx * 0.24); ctx.beginPath(); ctx.ellipse(fx, cy, a, b, 0, 0, TAU); ctx.stroke(); }
    ctx.fillStyle = '#0C0F16'; ctx.beginPath(); ctx.ellipse(fx, cy, frx * 0.5, fry * 0.46, 0, 0, TAU); ctx.fill();   // 휠 커버
    ctx.fillStyle = '#9099AD'; ctx.beginPath(); ctx.ellipse(fx, cy, frx * 0.17, fry * 0.15, 0, 0, TAU); ctx.fill();    // 허브 너트
    ctx.fillStyle = 'rgba(255,255,255,0.16)';           // 옆면 윗부분의 빛 번짐
    ctx.beginPath(); ctx.ellipse(fx - side * frx * 0.1, cy - fry * 0.62, frx * 0.5, fry * 0.1, 0, 0, TAU); ctx.fill();
  }

  /** 앞머리 윤곽(오른쪽 절반을 거울처럼 되돌려 그린다). w는 폭 배율, t는 끝이 어디까지 오르는지(0~1). */
  function nosePath(ctx, nb, nh, w, t) {
    const top = -nh * t;
    const P = [[0.9, -0.12, 0.55, -0.3, 0.42, -0.55], [0.3, -0.78, 0.22, -0.93, 0.17, -1]];
    ctx.beginPath(); ctx.moveTo(-nb * w, nh * 0.1);
    ctx.bezierCurveTo(-nb * P[0][0] * w, nh * P[0][1] * t, -nb * P[0][2] * w, nh * P[0][3] * t, -nb * P[0][4] * w, nh * P[0][5] * t);
    ctx.bezierCurveTo(-nb * P[1][0] * w, nh * P[1][1] * t, -nb * P[1][2] * w, nh * P[1][3] * t, -nb * P[1][4] * w, top);
    ctx.quadraticCurveTo(0, top - nh * 0.045 * t, nb * P[1][4] * w, top);
    ctx.bezierCurveTo(nb * P[1][2] * w, nh * P[1][3] * t, nb * P[1][0] * w, nh * P[1][1] * t, nb * P[0][4] * w, nh * P[0][5] * t);
    ctx.bezierCurveTo(nb * P[0][2] * w, nh * P[0][3] * t, nb * P[0][0] * w, nh * P[0][1] * t, nb * w, nh * 0.1);
    ctx.closePath();
  }
  /** 프런트 윙의 한 장: 가운데가 앞으로 내민 얇은 띠. */
  function plane(ctx, span, y, chord, rise) {
    ctx.beginPath();
    ctx.moveTo(-span, y + rise * 0.25); ctx.lineTo(-span * 0.32, y - rise * 0.2); ctx.lineTo(0, y - rise); ctx.lineTo(span * 0.32, y - rise * 0.2); ctx.lineTo(span, y + rise * 0.25);
    ctx.lineTo(span, y + rise * 0.25 + chord * 0.8); ctx.lineTo(span * 0.32, y - rise * 0.2 + chord); ctx.lineTo(0, y - rise + chord * 1.2); ctx.lineTo(-span * 0.32, y - rise * 0.2 + chord); ctx.lineTo(-span, y + rise * 0.25 + chord * 0.8);
    ctx.closePath(); ctx.fill();
  }

  /** 운전석에서 본 F1 풍 앞부분: 가늘게 뻗은 앞머리, 다층 프런트 윙, 위시본 서스펜션, 둥근 앞바퀴. 원점은 화면 아래 가운데(y는 위로 음수). */
  function drawCar(ctx, W, H, unit, s) {
    const u = unit; const body = s.body; const dark = s.bodyDark;
    const rx = Math.min(W * 0.052, 21 * u);
    const ry = rx * 2.1;
    const wx = Math.min(W * 0.3, 150 * u);
    const wy = -ry * 0.52;
    const nb = Math.min(W * 0.13, 52 * u);            // 앞머리 아래 반폭
    const nh = Math.min(H * 0.31, 80 * u);            // 앞머리 끝까지 높이
    const ws = (wx + rx) * 0.84;                      // 윙 반폭: 멀리 있어 바퀴 바깥보다 조금 좁게 보인다
    const wingY = -nh;
    const lit = clamp(s.lamp, 0, 1);
    // 그림자: 윙 아래와 앞머리 옆
    ctx.fillStyle = 'rgba(0,0,0,0.17)';
    ctx.beginPath(); ctx.ellipse(0, wingY + 12 * u, ws * 0.96, Math.max(2, 4.4 * u), 0, 0, TAU); ctx.fill();
    ctx.fillStyle = 'rgba(0,0,0,0.13)';
    ctx.beginPath(); ctx.ellipse(0, -nh * 0.22, nb * 1.7, nh * 0.34, 0, 0, TAU); ctx.fill();
    // 사이드포드: 앞머리 양옆으로 넓게 깔린 어두운 어깨
    const sp = ctx.createLinearGradient(0, 0, 0, -nh * 0.4);
    sp.addColorStop(0, tone(dark, -0.45)); sp.addColorStop(1, tone(dark, -0.05));
    ctx.fillStyle = sp;
    [-1, 1].forEach((sd) => {
      ctx.beginPath(); ctx.moveTo(sd * nb * 1.75, nh * 0.1);
      ctx.bezierCurveTo(sd * nb * 1.6, -nh * 0.08, sd * nb * 1.1, -nh * 0.2, sd * nb * 0.55, -nh * 0.37);
      ctx.lineTo(0, -nh * 0.2); ctx.lineTo(0, nh * 0.1); ctx.closePath(); ctx.fill();
      ctx.strokeStyle = s.stripe; ctx.globalAlpha = 0.5 * lit + 0.1; ctx.lineWidth = Math.max(1, 1.2 * u);
      ctx.beginPath(); ctx.moveTo(sd * nb * 1.7, -nh * 0.02); ctx.bezierCurveTo(sd * nb * 1.5, -nh * 0.12, sd * nb * 1.1, -nh * 0.22, sd * nb * 0.62, -nh * 0.36); ctx.stroke();
      ctx.globalAlpha = 1;
    });
    // 서스펜션: 위·아래 위시본과 푸시로드(탄소 섬유색, 윗면에 가는 빛)
    ctx.lineCap = 'round';
    [-1, 1].forEach((sd) => {
      const hx = sd * (wx - rx * 0.45);
      const arms = [
        [sd * nb * 0.62, -nh * 0.34, hx, wy - ry * 0.3, 2.4],
        [sd * nb * 0.78, -nh * 0.16, hx, wy + ry * 0.26, 2.6],
        [sd * nb * 0.5, -nh * 0.08, hx, wy - ry * 0.12, 1.6],
      ];
      arms.forEach(([x0, y0, x1, y1, lw]) => {
        ctx.strokeStyle = '#0B0E15'; ctx.lineWidth = Math.max(1.2, lw * u);
        ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
        ctx.strokeStyle = 'rgba(255,255,255,0.2)'; ctx.lineWidth = Math.max(0.6, lw * u * 0.32);
        ctx.beginPath(); ctx.moveTo(x0, y0 - lw * u * 0.22); ctx.lineTo(x1, y1 - lw * u * 0.22); ctx.stroke();
      });
    });
    // 프런트 윙: 맨 앞 메인 플레인, 그 뒤로 낮아지는 두 장의 플랩, 양끝 엔드플레이트
    ctx.fillStyle = CARBON; plane(ctx, ws, wingY - 2 * u, 5.6 * u, 2.2 * u);
    ctx.strokeStyle = s.stripe; ctx.globalAlpha = 0.35 + 0.65 * lit; ctx.lineWidth = Math.max(1, 1.5 * u);   // 윙 앞날의 띠
    ctx.beginPath(); ctx.moveTo(-ws * 0.97, wingY - 1.4 * u); ctx.lineTo(-ws * 0.32, wingY - 3.8 * u); ctx.lineTo(0, wingY - 4.6 * u); ctx.lineTo(ws * 0.32, wingY - 3.8 * u); ctx.lineTo(ws * 0.97, wingY - 1.4 * u); ctx.stroke();
    ctx.globalAlpha = 1;
    ctx.fillStyle = body; plane(ctx, ws * 0.95, wingY + 3 * u, 3.6 * u, 1.8 * u);
    ctx.fillStyle = tone(body, 0.16); plane(ctx, ws * 0.9, wingY + 6.4 * u, 3.2 * u, 1.4 * u);
    ctx.fillStyle = tone(dark, -0.2); plane(ctx, ws * 0.84, wingY + 9.6 * u, 2.6 * u, 1 * u);
    [-1, 1].forEach((sd) => {
      const ex = sd * ws;
      ctx.fillStyle = CARBON;                            // 엔드플레이트: 바닥 발판과 위로 선 판
      ctx.beginPath(); ctx.moveTo(ex - 2 * u, wingY + 12 * u); ctx.lineTo(ex + 2 * u, wingY + 12 * u); ctx.lineTo(ex + 1.3 * u, wingY - 8 * u); ctx.lineTo(ex - 1.3 * u, wingY - 7.4 * u); ctx.closePath(); ctx.fill();
      ctx.fillRect(ex - 4 * u, wingY + 10.8 * u, 8 * u, Math.max(1, 1.4 * u));
      ctx.fillStyle = s.stripe; ctx.globalAlpha = 0.35 + 0.65 * lit;
      ctx.fillRect(ex - 1.3 * u, wingY - 8 * u, 2.6 * u, Math.max(1, 3 * u)); ctx.globalAlpha = 1;
      ctx.fillStyle = 'rgba(255,255,255,0.16)'; ctx.fillRect(ex - 0.9 * u, wingY - 4 * u, Math.max(0.8, 0.9 * u), 13 * u);
    });
    // 앞머리(모노코크): 가운데가 잘록하고 끝이 가는 몸체
    const g = ctx.createLinearGradient(-nb, 0, nb, 0);
    g.addColorStop(0, tone(dark, -0.2)); g.addColorStop(0.3, body); g.addColorStop(0.5, tone(body, 0.14)); g.addColorStop(0.7, body); g.addColorStop(1, tone(dark, -0.2));
    ctx.fillStyle = g; nosePath(ctx, nb, nh, 1, 1); ctx.fill();
    ctx.save(); nosePath(ctx, nb, nh, 1, 1); ctx.clip();
    const depth = ctx.createLinearGradient(0, 0, 0, -nh);   // 가까운 쪽 콕핏 그늘, 먼 끝은 살짝 어둡게
    depth.addColorStop(0, 'rgba(0,0,0,0.34)'); depth.addColorStop(0.28, 'rgba(0,0,0,0)'); depth.addColorStop(0.8, 'rgba(0,0,0,0)'); depth.addColorStop(1, 'rgba(0,0,0,0.22)');
    ctx.fillStyle = depth; ctx.fillRect(-nb, -nh * 1.1, nb * 2, nh * 1.3);
    ctx.fillStyle = s.stripe; ctx.globalAlpha = 0.4 + 0.6 * lit;   // 가운데 띠(실패하면 흐려진다)
    nosePath(ctx, nb, nh, 0.17, 1); ctx.fill();
    ctx.globalAlpha = 1;
    ctx.fillStyle = 'rgba(255,255,255,0.3)';                       // 윗면 하이라이트
    nosePath(ctx, nb, nh, 0.045, 0.97); ctx.fill();
    ctx.strokeStyle = 'rgba(0,0,0,0.28)'; ctx.lineWidth = Math.max(0.8, 0.9 * u);   // 패널 이음선
    [0.32, 0.6].forEach((q) => { ctx.beginPath(); ctx.moveTo(-nb * (1 - q * 0.62), -nh * q); ctx.lineTo(nb * (1 - q * 0.62), -nh * q); ctx.stroke(); });
    ctx.restore();
    ctx.fillStyle = CARBON;                                         // 앞머리 끝(윙과 만나는 부분)
    ctx.beginPath(); ctx.ellipse(0, -nh - 1 * u, nb * 0.2, Math.max(1.5, nh * 0.035), 0, 0, TAU); ctx.fill();
    // 바퀴
    wheel(ctx, -wx, wy, rx, ry, -1, s.turns, s.spin, s.stripe);
    wheel(ctx, wx, wy, rx, ry, 1, s.turns, s.spin, s.stripe);
  }

  QU.rideScene = { pick, drawProp, drawCar, themes: Object.keys(THEMES), kinds: Object.keys(SHAPES), tone };
})();
