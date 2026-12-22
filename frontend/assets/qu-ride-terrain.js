/* 주행 지형: 1km 지점마다 바뀌는 지형(초원 → 사막·도심·바다·북극·숲)의 계획과 색.
   계획은 시드 하나로 정해지는 순수 계산이라 새로고침해도 같은 길이 나온다(그리기·DOM·네트워크 없음).
   - 거리 난수: k km 지점을 지난 뒤 0~400 m 사이(100 m 단위)의 한 지점에서 k번째 지형이 시작된다.
   - 지형 난수: 초원에서 출발해 나머지 다섯 지형을 시드로 섞은 순서대로 만난다(한 여정에서 같은 지형은 반복하지 않는다).
   질문 열 번이 끝나(도착) 이동 거리가 멈추면 지형도 더 바뀌지 않는다. 수치는 가정값이다. 외부 호스트·인라인 스타일 없음(CSP). */
(() => {
  'use strict';
  const QU = (window.QU = window.QU || {});

  const LEG_M = 1000;          // 지형이 바뀌는 간격(m)
  const JITTER_STEPS = 5;      // 0, 100, 200, 300, 400 m
  const JITTER_M = 100;
  const LEGS = 3;              // 출발 지형 뒤에 최대 3번 바뀐다(질문 열 번의 최대 거리 3km)
  const START = 'meadow';
  const WILD = ['desert', 'city', 'sea', 'arctic', 'forest'];

  /* 색과 모양. 초원은 화면의 디자인 토큰에서 읽으므로 여기에는 없다. ridges = [먼 산, 가까운 산]의 모양 이름,
     props = 길가 사물. accent는 지형 관문(아치)과 길가 사물의 색. */
  const TERRAINS = Object.freeze({
    desert: { skyTop: '#FCE3B8', skyBottom: '#FFF6E5', sun: '#FF9F5A', far: '#EBC585', near: '#D9A55E',
      groundA: '#E8C27A', groundB: '#DDB36A', fog: '#FFF4DE', accent: '#C9833F', ridges: ['dunes', 'dunes'], props: 'cactus' },
    city: { skyTop: '#C9D8EE', skyBottom: '#F1F5FB', sun: '#FFC9A3', far: '#9FB2CC', near: '#7C90AD',
      groundA: '#8E9AAB', groundB: '#838FA1', fog: '#F0F4FA', accent: '#5B6C86', ridges: ['city', 'city'], props: 'tower' },
    sea: { skyTop: '#BFE6F7', skyBottom: '#EAF8FF', sun: '#FFE0A8', far: '#8CCBE3', near: '#5FB3D3',
      groundA: '#3FA5D0', groundB: '#58B8DE', fog: '#EBFAFF', accent: '#E8644F', ridges: ['swell', 'swell'], props: 'buoy' },
    arctic: { skyTop: '#D3E6F5', skyBottom: '#F6FBFF', sun: '#FFD9EC', far: '#BFD6EA', near: '#A2C2DD',
      groundA: '#EAF4FB', groundB: '#DCEBF6', fog: '#FFFFFF', accent: '#7DB4DA', ridges: ['peaks', 'peaks'], props: 'ice' },
    forest: { skyTop: '#CDEBD3', skyBottom: '#F2FBEF', sun: '#FFE0A0', far: '#7FC49A', near: '#4E9E72',
      groundA: '#3F9B5E', groundB: '#378E55', fog: '#F0FCF0', accent: '#2F7D4A', ridges: ['conifer', 'hills'], props: 'pine' },
  });
  const MEADOW_SHAPE = Object.freeze({ ridges: ['hills', 'hills'], props: '' });

  /* ---------- 난수(시드 문자열 → 같은 수열) ---------- */
  function hashSeed(seed) {
    let h = 2166136261;
    const s = String(seed);
    for (let i = 0; i < s.length; i += 1) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
    return h >>> 0;
  }
  function rng(seed) {
    let a = hashSeed(seed) || 1;
    return () => {
      a = (a + 0x6D2B79F5) >>> 0;
      let t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  const randomSeed = () => {
    try {
      if (typeof crypto !== 'undefined' && crypto.getRandomValues) {
        const a = new Uint32Array(2);
        crypto.getRandomValues(a);
        return a[0].toString(16) + a[1].toString(16);
      }
    } catch (e) { /* 아래로 */ }
    return Math.floor(Math.random() * 4294967296).toString(16) + Date.now().toString(16);
  };

  /** 시드 → 구간 목록. legs[0]은 항상 출발 지형(0 m), legs[k]는 k km 지점 뒤 0~400 m에서 시작한다. */
  function plan(seed) {
    const rand = rng(seed == null || seed === '' ? randomSeed() : seed);
    const order = WILD.slice();
    for (let i = order.length - 1; i > 0; i -= 1) {
      const j = Math.floor(rand() * (i + 1));
      [order[i], order[j]] = [order[j], order[i]];
    }
    const legs = [{ id: START, from: 0, km: 0 }];
    for (let k = 1; k <= LEGS; k += 1) {
      legs.push({ id: order[k - 1], from: k * LEG_M + Math.floor(rand() * JITTER_STEPS) * JITTER_M, km: k });
    }
    return legs;
  }
  /** 이동 거리(m) → 지금 있는 구간의 번호. */
  function indexAt(legs, meters) {
    let idx = 0;
    for (let k = 1; k < legs.length; k += 1) if (Number.isFinite(meters) && meters >= legs[k].from) idx = k;
    return idx;
  }

  /** 구간의 색과 모양. 초원은 화면 토큰에서 읽은 색(meadow)을 받아 그대로 쓴다. */
  function palette(id, meadow) {
    if (TERRAINS[id]) return TERRAINS[id];
    return Object.assign({}, meadow, MEADOW_SHAPE);
  }

  /* ---------- 색 섞기 ---------- */
  function parseColor(c) {
    let m = /^#?([0-9a-f]{6})$/i.exec(c || '');
    if (m) { const n = parseInt(m[1], 16); return [n >> 16, (n >> 8) & 255, n & 255]; }
    m = /^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/i.exec(c || '');
    return m ? [Number(m[1]), Number(m[2]), Number(m[3])] : null;
  }
  /** a와 b를 t(0~1)만큼 섞는다. 읽을 수 없는 색이면 t가 0.5 미만일 때 a, 아니면 b. */
  function mixColor(a, b, t) {
    const x = parseColor(a);
    const y = parseColor(b);
    if (!x || !y) return t < 0.5 ? a : b;
    const u = Math.max(0, Math.min(1, t));
    return `rgb(${x.map((v, i) => Math.round(v + (y[i] - v) * u)).join(',')})`;
  }

  /** 시드: 수업과 학생마다 다르고, 같은 탭에서 새로고침해도 같다. 저장소에 아무것도 쓰지 않으려고, 이미 탭이 기억하는
      익명 반 토큰의 32비트 요약값을 섞는다(원문은 되돌릴 수 없고 어디로도 보내지 않는다). 토큰이 없으면 이번 방문만 새로 정한다. */
  function seedFrom(sessionId, secret) {
    if (!secret) return `${sessionId || 'class'}:${randomSeed()}`;
    return `${sessionId || 'class'}:${hashSeed(secret).toString(36)}`;
  }

  QU.rideTerrain = Object.freeze({ plan, indexAt, palette, mixColor, seedFrom, rng, hashSeed, TERRAINS, LEG_M, LEGS, START });
})();
