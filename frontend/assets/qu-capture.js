/*
 * 화면 캡처: 화면의 한 부분(예: 내 질문 전체 분석 대시보드)을 그대로 PNG 그림으로 저장합니다.
 *
 * - 서버로 아무것도 보내지 않고, 브라우저 저장소에도 남기지 않습니다. 그림은 이 기기에 내려받거나(데스크톱)
 *   공유 창으로 넘겨(휴대폰) 끝납니다.
 * - 라이브러리 없이 동작합니다. 화면 조각을 복제해 계산된 스타일을 클래스로 붙이고(인라인 style 속성 없이),
 *   SVG foreignObject 그림으로 만든 뒤 캔버스에 그려 PNG로 바꿉니다. 외부 주소는 부르지 않습니다.
 * - CSP(img-src 'self' data:)에 맞춰 data: 주소만 씁니다.
 */
(function () {
  'use strict';
  const QU = (window.QU = window.QU || {});
  const XHTML = 'http://www.w3.org/1999/xhtml';
  const SVGNS = 'http://www.w3.org/2000/svg';
  const MAX_PIXELS = 16e6;       // 아주 긴 화면은 해상도를 낮춰 메모리를 지킨다
  const MAX_SIDE = 16000;
  const PAD = 16;
  // 그림에 담지 않을 스타일: 움직임·상호작용 관련
  const SKIP_PROP = /^(transition|animation|will-change|cursor|pointer-events|scroll|overscroll|view-transition|caret|resize|user-select|touch-action)/;

  /* ---------- 순수 함수(테스트 대상) ---------- */
  const pad2 = (n) => String(n).padStart(2, '0');
  /** question-up-2026-12-22-1937.png */
  function fileName(d) {
    return `question-up-${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}-${pad2(d.getHours())}${pad2(d.getMinutes())}.png`;
  }
  /** 해상도 배율: 화면 배율(최대 2배)을 쓰되, 너무 큰 그림은 줄인다. */
  function scaleFor(w, h, dpr) {
    let s = Math.min(2, Math.max(1, Number(dpr) || 1));
    s = Math.min(s, Math.sqrt(MAX_PIXELS / Math.max(1, w * h)), MAX_SIDE / Math.max(1, w, h));
    return Math.max(0.25, s);
  }
  /** 스타일 한 줄(속성: 값). 움직임 관련이거나 바깥 주소를 부르는 값은 버린다. */
  function declaration(prop, value) {
    if (!prop || SKIP_PROP.test(prop)) return '';
    const v = String(value == null ? '' : value).replace(/[\r\n]+/g, ' ');
    if (!v) return '';
    if (/url\(/i.test(v) && !/url\(\s*["']?data:/i.test(v)) return '';
    return `${prop}:${v};`;
  }
  /** 같은 스타일은 같은 클래스를 쓰게 모아 그림 크기를 줄인다. */
  function sheet() {
    const byText = new Map();
    return {
      classFor(text) {
        let name = byText.get(text);
        if (!name) { name = `qc${byText.size}`; byText.set(text, name); }
        return name;
      },
      css() { return [...byText].map(([text, name]) => `.${name}{${text}}`).join('\n'); },
      get size() { return byText.size; },
    };
  }

  /* ---------- 화면 조각 → 그림 ---------- */
  function computedText(node) {
    const cs = window.getComputedStyle(node);
    let out = '';
    for (let i = 0; i < cs.length; i += 1) out += declaration(cs[i], cs.getPropertyValue(cs[i]));
    return { text: out, display: cs.display };
  }
  /** 같은 모양의 두 나무(원본 s, 복제 c)를 함께 걸으며 계산된 스타일을 클래스로 붙인다. */
  function dress(s, c, rules) {
    const { text, display } = computedText(s);
    if (display === 'none') return false;
    c.setAttribute('class', rules.classFor(text));
    const sk = s.children; const ck = c.children;
    for (let i = sk.length - 1; i >= 0; i -= 1) {
      const kid = sk[i]; const tag = kid.localName;
      if (tag === 'script' || tag === 'style' || tag === 'link' || tag === 'noscript' || tag === 'template') { ck[i].remove(); continue; }
      if (tag === 'canvas') {
        const pic = document.createElement('img');
        try { pic.setAttribute('src', kid.toDataURL('image/png')); } catch (err) { ck[i].remove(); continue; }
        const { text: t, display: d } = computedText(kid);
        if (d === 'none') { ck[i].remove(); continue; }
        pic.setAttribute('class', rules.classFor(t)); ck[i].replaceWith(pic);
        continue;
      }
      if (tag === 'img') {
        const src = kid.getAttribute('src') || '';
        if (!/^data:/i.test(src)) {
          try {
            const cv = document.createElement('canvas');
            cv.width = kid.naturalWidth || 1; cv.height = kid.naturalHeight || 1;
            cv.getContext('2d').drawImage(kid, 0, 0);
            ck[i].setAttribute('src', cv.toDataURL('image/png'));
          } catch (err) { ck[i].remove(); continue; }
        }
      }
      if (!dress(kid, ck[i], rules)) ck[i].remove();
    }
    return true;
  }
  function pageBackground() {
    const clear = (v) => !v || v === 'transparent' || /rgba\(\s*0\s*,\s*0\s*,\s*0\s*,\s*0\s*\)/.test(v);
    const body = window.getComputedStyle(document.body).backgroundColor;
    if (!clear(body)) return body;
    const root = window.getComputedStyle(document.documentElement).backgroundColor;
    return clear(root) ? '#ffffff' : root;
  }
  function loadImage(url, ms) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      const timer = setTimeout(() => reject(new Error('capture: image timeout')), ms);
      img.onload = () => { clearTimeout(timer); resolve(img); };
      img.onerror = () => { clearTimeout(timer); reject(new Error('capture: image failed')); };
      img.src = url;
    });
  }
  /** el 전체를(스크롤로 가려진 아래쪽까지) 그린 SVG 글을 돌려준다. */
  function snapshot(el, opts) {
    const o = opts || {};
    const rect = el.getBoundingClientRect();
    const w = Math.ceil(Math.max(rect.width, el.scrollWidth || 0));
    const h = Math.ceil(Math.max(rect.height, el.scrollHeight || 0));
    const outW = w + PAD * 2; const outH = h + PAD * 2;
    const rules = sheet();
    const clone = el.cloneNode(true);
    dress(el, clone, rules);
    const frame = document.createElementNS(XHTML, 'div');
    frame.setAttribute('class', rules.classFor(`box-sizing:border-box;width:${outW}px;height:${outH}px;padding:${PAD}px;background-color:${o.background || pageBackground()};overflow:hidden;`));
    const style = document.createElementNS(XHTML, 'style');
    style.textContent = rules.css();
    frame.appendChild(style);
    frame.appendChild(clone);
    const svg = document.createElementNS(SVGNS, 'svg');
    svg.setAttribute('xmlns', SVGNS);
    svg.setAttribute('width', String(outW)); svg.setAttribute('height', String(outH));
    svg.setAttribute('viewBox', `0 0 ${outW} ${outH}`);
    const fo = document.createElementNS(SVGNS, 'foreignObject');
    fo.setAttribute('x', '0'); fo.setAttribute('y', '0'); fo.setAttribute('width', String(outW)); fo.setAttribute('height', String(outH));
    fo.appendChild(frame); svg.appendChild(fo);
    return { xml: new XMLSerializer().serializeToString(svg), width: outW, height: outH, classes: rules.size };
  }
  /** el 전체를 PNG(Blob)로 만든다. */
  async function toPng(el, opts) {
    const o = opts || {};
    const snap = snapshot(el, o);
    const img = await loadImage(`data:image/svg+xml;charset=utf-8,${encodeURIComponent(snap.xml)}`, o.timeout || 15000);
    const scale = scaleFor(snap.width, snap.height, o.dpr != null ? o.dpr : window.devicePixelRatio);
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(snap.width * scale)); canvas.height = Math.max(1, Math.round(snap.height * scale));
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = o.background || pageBackground(); ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    return new Promise((resolve, reject) => {
      try {
        canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error('capture: empty image'))), 'image/png');
      } catch (err) { reject(err); }
    });
  }
  const touchFirst = () => !!(window.matchMedia && window.matchMedia('(pointer: coarse)').matches);
  /** 그림을 만들어 내보낸다: 휴대폰은 공유 창(이미지 저장 포함), 그 밖에는 내려받기. */
  async function save(el, opts) {
    const o = opts || {};
    const blob = await toPng(el, o);
    const name = fileName(o.now || new Date());
    if (o.share !== false && touchFirst() && typeof File === 'function' && navigator.canShare && navigator.share) {
      const file = new File([blob], name, { type: 'image/png' });
      if (navigator.canShare({ files: [file] })) {
        try { await navigator.share({ files: [file] }); return { how: 'share', name, bytes: blob.size }; } catch (err) {
          if (err && err.name === 'AbortError') return { how: 'cancel', name, bytes: blob.size };
        }
      }
    }
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = name; a.rel = 'noopener'; a.hidden = true;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
    return { how: 'download', name, bytes: blob.size };
  }

  QU.capture = { save, toPng, snapshot, fileName, scaleFor, declaration, sheet };
})();
