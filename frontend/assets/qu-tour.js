/* 사용 가이드: 화면의 실제 버튼을 하나씩 비추며 무엇이고 어떻게 쓰는지 설명하는 투어.
   수업 화면(student.html)과 수업 전 연습 화면(tutorial.html)이 같은 단계를 쓴다. 두 화면의 id가 같아야 한다.
   지금 화면에 없는 기능(잠긴 채팅, 정하지 않은 학습목표 등)은 건너뛴다. 서버를 부르지 않고 아무것도 저장하지 않는다.
   문서에 tour:start, tour:end 이벤트를 보낸다. */
(() => {
  'use strict';
  const QU = (window.QU = window.QU || {});
  const STEPS = [
    { title: 'Question-up 사용 가이드', text: '수업을 따라가고, 질문하고, 교수자에게 보내는 방법을 차례로 보여 드릴게요. 언제든 건너뛸 수 있어요.' },
    { target: '#student-slide', tab: 'live', title: '교수자 공유 교안', text: '교수자가 지금 설명하는 쪽이 여기에 나와요. 쪽을 넘기면 내 화면도 같이 넘어가요.' },
    { target: '#objective-box', tab: 'live', title: '오늘의 학습목표', text: '교수자가 정한 목표예요. 무엇을 물을지 고민될 때 먼저 읽어 보세요.' },
    { target: '#tab-ask', tab: 'live', title: '교안 열람 · 질문 탭', text: '지난 쪽이나 다음 쪽을 보거나 질문하려면 이 탭을 눌러요.' },
    { target: '#student-browse', tab: 'ask', title: '교안 다시 보고 질문하기', text: '쪽을 마음대로 넘기며 볼 수 있어요. 궁금한 글자를 끌어 고르고 [이 부분으로 질문]을 누르면 그 부분에 관해 물을 수 있어요.' },
    { target: '#chat-lock', tab: 'ask', title: '질문 채팅이 잠겨 있을 때', text: '질문 시간에 교수자가 채팅을 열면 여기에 입력창이 나와요. 그때 AI 코치에게 질문하고, 교수자에게 보낼 질문을 고를 수 있어요.' },
    { target: '.composer-wrap', tab: 'ask', chat: true, help: true, title: '질문 쓰기와 질문 도움', text: '궁금한 점을 직접 써서 보내세요. 막히면 [질문 도움]에서 예시를 볼 수 있어요. 예시와 다르게 물어도 괜찮아요.' },
    { target: '#thread > .msg:last-child', tab: 'ask', chat: true, title: '질문 코치의 답', text: '코치가 질문을 짚어 주고, 답한 뒤, 다시 물어봐요. 정답을 맞히는 문제가 아니니 내 생각을 붙여 다시 질문하면 돼요. [어떻게 이어 쓰나요?]에서 방법과 끝나는 때를 볼 수 있어요.' },
    { target: '#ride', tab: 'ask', chat: true, title: '깊게 물을수록 멀리 가요', text: '질문을 보낼 때마다 길을 달려요. 질문이 아닌 말에는 움직이지 않아요.',
      list: [['짧게', '의제설정이 뭐예요?'], ['더 멀리', '언론이 자주 다루면 왜 중요하다고 여길까요?'], ['가장 멀리', '어느 쪽의 영향이 더 큰지 무엇을 기준으로 판단할까요?']] },
    { target: '#question-selection', tab: 'ask', chat: true, title: '교수자에게 보낼 질문', text: '교수자에게는 질문 한 개만 보낼 수 있어요. 보낼 수 있는 질문 가운데 가장 나누고 싶은 하나를 골라 보내세요. 한 번 보내면 바꿀 수 없어요. 보내지 않은 질문은 이름 없이 반 전체 통계에만 들어가고, 교수자에게 개별로는 보이지 않아요.' },
    { target: '#to-mine', tab: 'ask', title: '내 질문 분석', text: '질문을 보낸 뒤에는 오늘 내가 어떻게 물었는지 여기서 볼 수 있어요.' },
    { target: '#guide-open', title: '다시 보고 싶을 때', text: '수업 중에도 이 버튼을 누르면 가이드가 열려요.' },
  ];

  /** 지금 화면에서 보여 줄 수 있는 단계인지. 탭에 가려진 것(#student-browse)은 탭을 옮기면 보이므로 센다. */
  function available(step) {
    if (!step.target) return true;
    const node = document.querySelector(step.target);
    if (!node) return false;
    for (let n = node; n; n = n.parentElement) if (n.hidden && n.id !== 'student-browse') return false;
    return !(step.chat && document.querySelector('#screen-coach.is-chat-locked'));
  }

  let tour = null;
  function start() {
    if (tour) return;
    const { el } = QU;
    const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
    const opener = document.activeElement;
    document.dispatchEvent(new CustomEvent('tour:start'));   // 연습 화면은 이때 예시 대화를 채운다
    const steps = STEPS.filter(available);
    const tabNow = () => document.querySelector('#stu-tabs [aria-selected="true"]')?.dataset.tab;
    const home = { tab: tabNow(), y: window.scrollY };
    let at = 0;
    let frame = 0;
    let shape = '';

    const title = el('h2', { id: 'tour-title' });
    const text = el('p', { id: 'tour-text' });
    const list = el('dl', { class: 'tour-list' });
    const count = el('span', { class: 'tour-count' });
    const prev = el('button', { class: 'btn sm', type: 'button', text: '이전', onclick: () => go(at - 1) });
    const skip = el('button', { class: 'btn sm', type: 'button', text: '건너뛰기', onclick: end });
    const next = el('button', { class: 'btn sm primary', type: 'button', onclick: () => (at === steps.length - 1 ? end() : go(at + 1)) });
    const hole = el('div', { class: 'tour-hole' });
    const card = el('div', { class: 'tour-card', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'tour-title', 'aria-describedby': 'tour-text' },
      el('div', { 'aria-live': 'polite' }, title, text, list),
      el('div', { class: 'tour-foot' }, count, prev, skip, next));
    const root = el('div', { class: 'tour' }, hole, card);
    const behind = [...document.body.children].filter((n) => n.tagName !== 'SCRIPT' && !n.inert);

    function setTab(name) {
      if (name && tabNow() !== name) document.querySelector(`#stu-tabs [data-tab="${name}"]`)?.click();
    }
    function setHelp(open) {
      const toggle = document.querySelector('#question-help .q-help-toggle');
      if (toggle && (toggle.getAttribute('aria-expanded') === 'true') !== open) toggle.click();
    }
    function go(n) {
      const was = steps[at];
      at = Math.max(0, Math.min(steps.length - 1, n));
      const step = steps[at];
      if (was.help && !step.help) setHelp(false);
      setTab(step.tab);
      if (step.help) setHelp(true);
      title.textContent = step.title;
      text.textContent = step.text;
      list.hidden = !step.list;
      list.replaceChildren(...(step.list || []).flatMap(([k, v]) => [el('dt', { text: k }), el('dd', { text: v })]));
      count.textContent = `${at + 1} / ${steps.length}`;
      prev.hidden = at === 0;
      skip.hidden = at === steps.length - 1;
      next.textContent = at === 0 ? '시작하기' : at === steps.length - 1 ? '마치기' : '다음';
      const node = step.target && document.querySelector(step.target);
      if (node) node.scrollIntoView({ block: 'center', behavior: 'auto' });
      shape = '';
      next.focus({ preventScroll: true });
    }
    /* 매 프레임 자리를 다시 잰다: 교안이 늦게 그려지거나 화면이 돌아가도 비추는 곳이 어긋나지 않는다. */
    function place() {
      frame = requestAnimationFrame(place);
      const W = document.documentElement.clientWidth;
      const H = window.innerHeight;
      const step = steps[at];
      const node = step.target && document.querySelector(step.target);
      let box = node && node.getBoundingClientRect();
      if (box && (!box.width || !box.height)) box = null;
      const w = card.offsetWidth;
      const h = card.offsetHeight;
      const key = [W, H, w, h, box && [box.left, box.top, box.width, box.height].map(Math.round)].join();
      if (key === shape) return;
      shape = key;
      const pad = 6;
      const gap = 14;
      const edge = 12;
      let r = { l: W / 2, t: H / 2, r: W / 2, b: H / 2 };
      if (box) r = { l: Math.max(4, box.left - pad), t: Math.max(4, box.top - pad), r: Math.min(W - 4, box.right + pad), b: Math.min(H - 4, box.bottom + pad) };
      hole.classList.toggle('is-empty', !box);
      hole.style.transform = `translate(${r.l}px,${r.t}px)`;
      hole.style.width = `${Math.max(0, r.r - r.l)}px`;
      hole.style.height = `${Math.max(0, r.b - r.t)}px`;
      const clampX = (x) => Math.max(edge, Math.min(W - w - edge, x));
      const clampY = (y) => Math.max(edge, Math.min(H - h - edge, y));
      let x = clampX((r.l + r.r - w) / 2);
      let y = (H - h) / 2;
      if (box) {
        if (r.b + gap + h + edge <= H) y = r.b + gap;
        else if (r.t - gap - h >= edge) y = r.t - gap - h;
        else if (r.r + gap + w + edge <= W) { x = r.r + gap; y = clampY(r.t); }
        else if (r.l - gap - w >= edge) { x = r.l - gap - w; y = clampY(r.t); }
        else y = H - h - edge;
      }
      card.style.transform = `translate(${Math.round(x)}px,${Math.round(clampY(y))}px)`;
    }
    function onKey(event) {
      if (event.key === 'Escape') end();
      else if (event.key === 'ArrowRight' && at < steps.length - 1) go(at + 1);
      else if (event.key === 'ArrowLeft' && at > 0) go(at - 1);
      else return;
      event.preventDefault();
    }
    function end() {
      if (!tour) return;
      tour = null;
      cancelAnimationFrame(frame);
      document.removeEventListener('keydown', onKey);
      if (steps[at].help) setHelp(false);
      root.remove();
      behind.forEach((n) => { n.inert = false; });
      setTab(home.tab);          // 수업 중에 열었다면 보던 곳으로 돌려놓는다
      window.scrollTo(0, home.y);
      if (opener && opener.focus) opener.focus({ preventScroll: true });
      document.dispatchEvent(new CustomEvent('tour:end'));
    }

    tour = { end };
    behind.forEach((n) => { n.inert = true; });
    document.body.append(root);
    document.addEventListener('keydown', onKey);
    go(0);
    place();
    if (!calm) requestAnimationFrame(() => requestAnimationFrame(() => root.classList.add('is-moving')));
  }

  QU.tour = { STEPS, available, start };
  const opener = document.getElementById('guide-open');
  if (opener) opener.addEventListener('click', start);
})();
