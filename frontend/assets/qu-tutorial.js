/* 2분 질문 연습(tutorial.html): 수업 전에 질문을 깊게 바꾸는 법과 코치와 주고받는 법을 익힌다.
   서버와 모델을 부르지 않고 아무것도 저장하지 않는다. 주행 엔진(qu-ride.js)·세 칸 응답 모양은 수업 화면과 같다.
   judge()는 연습용 낱말 규칙이다. 실제 판정(nit_engine)이 아니며, 거리(100·200·300 m)만 같은 표를 따른다. */
(() => {
  'use strict';
  const QU = (window.QU = window.QU || {});
  const BLANK = /_{2,}/;
  const METERS = { shallow: 100, mid: 200, deep: 300 };
  const RANK = { shallow: 1, mid: 2, deep: 3 };

  function judge(raw) {
    const t = String(raw || '').trim();
    const asks = /[?？]\s*$/.test(t) || /(까요?|나요|[은는인]가요?|냐)[\s.!]*$/.test(t)
      || (/(왜|무엇|무슨|뭐|뭘|몇|어떻게|어떤|언제|누가|누구|어디)/.test(t) && !/(생각해요|같아요|습니다|해서요|궁금해요)[\s.!]*$/.test(t));
    if (/(알려|설명해|가르쳐|말해)\s*(줘|주세요|줄래|주실)/.test(t)) return { reason: 'request' };
    if (!asks) return { reason: /(모르겠|이해가 안|이해 안|어려워|어렵|헷갈)/.test(t) ? 'understanding_gap' : 'statement' };
    if (/(맞나요|맞아요|맞죠)\s*[?？]?$/.test(t)) return { level: 'shallow' };
    // 조건 · 판단 · 방법 · 의도 · 해석 · 예상과 어긋남
    if (/(려면|조건|기준(?!금리)|타당|적절|바람직|괜찮|한계|의도|목적|하려고|무슨 의미|말하는|방식|방법|예상|어떻게 (풀|구|만들|하면)|어느 (쪽|것|편)[이가]? ?더|좋을까|나을까|효과가 있|(는데|지만) 왜)/.test(t)) return { level: 'deep' };
    // 이유 · 결과 · 비교 · 예시
    if (/(왜|이유|원인|때문|차이|다른|다를|다르|달라|비교|예를|예시|사례|만약|면 |영향|결과|실제로)/.test(t)) return { level: 'mid' };
    return { level: 'shallow' };
  }

  /* 단계별 목표와 도움말. 예시는 모두 judge()가 그 수준으로 읽는다(smoke.mjs가 확인). */
  const GOALS = [
    { level: 'shallow', text: '먼저 교안에서 궁금한 점을 하나 물어보세요.',
      example: '의제설정이 뭐예요?', frames: [] },
    { level: 'mid', text: '이번에는 이유나 차이를 물어 200 m를 가 보세요.',
      example: '언론이 자주 다루면 왜 사람들은 그 이슈를 중요하다고 여길까요?',
      frames: ['___은(는) 왜 ___일까요?', '___와(과) ___은(는) 어떻게 다를까요?'] },
    { level: 'deep', text: '마지막으로 조건이나 판단 기준을 물어 300 m를 가 보세요.',
      example: '뉴스와 SNS 추천 중 어느 쪽의 영향이 더 큰지 무엇을 기준으로 판단할까요?',
      frames: ['어떤 조건에서 ___이(가) ___할까요?', '___와(과) ___ 중 어느 쪽이 더 ___한지 무엇을 기준으로 판단할까요?'] },
  ];
  const REPLY = {
    shallow: { gist: '뜻이나 사실을 확인하는 질문이에요.',
      answer: '교안 3쪽은 의제설정을 이렇게 설명해요. 언론이 자주, 크게 다룬 이슈를 사람들이 더 중요하게 여기는 현상이에요.',
      follow_up: '왜 그런 일이 생길까요? ‘왜’나 ‘차이’를 넣어 다시 물어보세요.' },
    mid: { gist: '두 가지를 이어 보는 질문이에요.',
      answer: '교안 3쪽은 언론이 다루는 횟수와 크기를 사람들의 판단과 이어서 설명해요.',
      follow_up: '언제나 그럴까요? 어떤 조건에서 그런지, 무엇을 기준으로 판단할지 물어보세요.' },
    deep: { gist: '조건이나 기준을 스스로 따지는 질문이에요.',
      answer: '교안만으로는 답이 하나로 정해지지 않아서 수업에서 함께 이야기하기 좋아요.',
      follow_up: '이 질문을 골라 교수자에게 보내 볼까요?' },
  };
  QU.tutorial = { judge, GOALS, METERS };

  const $ = (id) => document.getElementById(id);
  if (!$('tut-thread')) return;
  const { el } = QU;
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const thread = $('tut-thread');
  const input = $('tut-input');
  let ride = null;
  let timer = 0;
  let s = fresh();
  function fresh() { return { best: 0, asked: [], meters: 0, busy: false, sent: false }; }

  /* ---------- 화면 전환 ---------- */
  function go(step) {
    for (const n of [1, 2, 3]) $(`tut-step-${n}`).hidden = n !== step;
    for (const span of $('tut-stepper').children) {
      const n = Number(span.dataset.step);
      span.className = n === step ? 'on' : n < step ? 'done' : '';
      if (n === step) span.setAttribute('aria-current', 'step'); else span.removeAttribute('aria-current');
    }
    scrollTo(0, 0);
    if (step === 2 && !thread.childElementCount) startChat();   // 무대는 보이는 상태에서 붙여야 크기를 잴 수 있다
    if (step === 3) paintSummary();
    $(`tut-${step}-title`).focus({ preventScroll: true });
  }

  $('tut-quiz').addEventListener('click', (event) => {
    const choice = event.target.closest('.tut-choice');
    if (!choice) return;
    for (const b of $('tut-quiz').querySelectorAll('.tut-choice')) b.setAttribute('aria-pressed', String(b === choice));
    const why = '뉴스 배치가 바뀐 뒤 생길 일을 이어서 생각해야 해서 200 m를 가요. 누가 만들었는지는 찾으면 답이 하나로 나와서 100 m예요.';
    $('tut-quiz-feedback').textContent = choice.dataset.answer === 'yes' ? `맞아요. ${why}` : `다른 쪽이 더 멀리 가요. ${why}`;
    $('tut-quiz-feedback').hidden = false;
  });
  $('tut-to-2').addEventListener('click', () => go(2));
  $('tut-back-1').addEventListener('click', () => go(1));
  $('tut-to-3').addEventListener('click', () => go(3));
  $('tut-restart').addEventListener('click', () => {
    clearTimeout(timer);
    if (ride) ride.destroy();
    ride = null;
    s = fresh();
    thread.replaceChildren();
    $('tut-pick-list').replaceChildren();
    $('tut-pick').hidden = true;
    input.value = '';
    go(2);
  });

  /* ---------- 대화 ---------- */
  function add(node) {
    thread.append(node);
    node.scrollIntoView({ block: 'nearest', behavior: calm ? 'auto' : 'smooth' });
    return node;
  }
  const coach = (...children) => add(el('div', { class: 'msg' }, el('span', { class: 'av', 'aria-hidden': 'true', text: 'Q' }), el('div', { class: 'bubble' }, ...children)));
  function reply(r) {
    const slots = [['gist', 'gist', 200], ['answer', 'answer', 500], ['follow_up', 'follow-up', 900]].map(([key, cls, delay]) => {
      const node = el('div', { class: `slot ${cls}`, text: r[key] });
      node.style.setProperty('--slot-delay', `${delay}ms`);
      return node;
    });
    coach(el('div', { class: 'coach-reply' }, ...slots));
  }
  function startChat() {
    $('ride').hidden = false;
    try { ride = QU.ride.mount($('ride')); } catch (err) { console.warn('[tutorial] ride', err && err.message); $('ride').hidden = true; }
    coach(el('span', { text: '교안을 보고 궁금한 점을 질문으로 써 보세요. 질문을 짚어 드리고, 답한 뒤 다시 물어볼게요.' }));
    paint();
  }
  function fill(text) {
    input.value = text;
    paint();
    input.focus();
    const m = BLANK.exec(text);
    if (m) input.setSelectionRange(m.index, m.index + m[0].length);
  }
  function paint() {
    const goal = GOALS[Math.min(s.best, 2)];
    const done = s.best >= 3;
    $('tut-goal').textContent = s.sent ? '연습을 마쳤어요. 다음으로 넘어가 보세요.'
      : done ? '300 m까지 가 봤어요. 아래에서 질문을 골라 보내 보세요.' : goal.text;
    $('tut-help').hidden = done;
    if (!done) {
      $('tut-frames').replaceChildren(
        el('button', { class: 'tut-frame', type: 'button', text: '예시 질문 넣기', onclick: () => fill(goal.example) }),
        ...goal.frames.map((f) => el('button', { class: 'tut-frame', type: 'button', text: f, onclick: () => fill(f) })));
    }
    $('tut-send').disabled = s.busy || !input.value.trim();
    $('tut-pick-send').disabled = !$('tut-pick-list').querySelector('input:checked');
    $('tut-to-3').className = s.sent ? 'btn primary' : 'btn';
  }
  input.addEventListener('input', () => { $('tut-hint').textContent = ''; paint(); });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); $('tut-composer').requestSubmit(); }
  });
  $('tut-composer').addEventListener('submit', (event) => {
    event.preventDefault();
    const text = input.value.trim();
    if (s.busy || !text) return;
    if (BLANK.test(text)) { fill(input.value); $('tut-hint').textContent = '빈칸을 내 말로 채운 뒤 보내 주세요.'; return; }
    s.busy = true;
    input.value = '';
    $('tut-hint').textContent = '';
    add(el('div', { class: 'msg me' }, el('div', { class: 'bubble', text })));
    if (ride) ride.waiting(true);
    paint();
    timer = setTimeout(() => {
      s.busy = false;
      if (ride) ride.waiting(false);
      respond(text, judge(text));
      paint();
    }, 900);
  });
  function respond(text, result) {
    if (!result.level) {
      if (ride) ride.stall(result.reason);
      coach(el('span', { text: '이 말은 질문이 아니라서 거리가 그대로예요. 알고 싶은 점을 물음표로 끝나게 바꿔 보세요.' }));
      return;
    }
    const gained = METERS[result.level];
    s.meters += gained;
    s.asked.push({ text, level: result.level, gained });
    if (ride) ride.advance({ type: 'advance', tier: result.level, meters_gained: gained, journey: { meters: s.meters, questions: s.asked.length, goal: 10, arrived: false }, arrive: false });
    s.best = Math.max(s.best, RANK[result.level]);
    reply(REPLY[result.level]);
    if (result.level !== 'shallow') offer(text);   // 뜻만 묻는 질문은 수업에서도 다듬은 뒤에 목록에 올라간다
  }
  function offer(text) {
    $('tut-pick-list').append(el('label', {}, el('input', { type: 'checkbox', onchange: paint }), el('span', { text })));
    $('tut-pick').hidden = false;
  }
  $('tut-pick-send').addEventListener('click', () => {
    const picked = [...$('tut-pick-list').querySelectorAll('input:checked')];
    if (!picked.length) return;
    picked.forEach((box) => box.closest('label').remove());
    $('tut-pick').hidden = !$('tut-pick-list').childElementCount;
    s.sent = true;
    coach(el('span', { text: `질문 ${picked.length}개를 골랐어요. 연습이라 실제로 보내지는 않았어요. 수업에서는 교수자 화면에 전달돼요.` }));
    paint();
  });

  /* ---------- 정리 ---------- */
  function paintSummary() {
    $('tut-journey-card').hidden = !s.asked.length;
    $('tut-journey-title').textContent = `연습에서 ${s.meters} m를 달렸어요`;
    $('tut-journey').replaceChildren(...s.asked.map((q) => el('li', { class: q.level }, el('b', { class: 'tut-gain', text: `+${q.gained} m` }), el('span', { text: q.text }))));
  }

  go(1);
})();
