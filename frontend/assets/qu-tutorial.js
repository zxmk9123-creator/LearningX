/* 수업 전 연습 화면(tutorial.html): 사용 가이드(qu-tour.js)로 화면을 둘러본 뒤 질문 코치와 직접 연습한다.
   서버와 모델을 부르지 않고 아무것도 저장하지 않는다. 주행 엔진(qu-ride.js)·세 칸 응답 모양은 수업 화면과 같다.
   judge()는 연습용 낱말 규칙이다. 실제 판정(nit_engine)이 아니며, 거리(100·200·300 m)만 같은 표를 따른다. */
(() => {
  'use strict';
  const QU = (window.QU = window.QU || {});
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

  /* 단계별 목표. 예시는 모두 judge()가 그 수준으로 읽는다(smoke.mjs가 확인). */
  const GOALS = [
    { level: 'shallow', text: '먼저 교안에서 궁금한 점을 하나 물어보세요.',
      example: '의제설정이 뭐예요?' },
    { level: 'mid', text: '이번에는 이유나 차이를 물어보세요. 막히면 [질문 도움]을 눌러 보세요.',
      example: '언론이 자주 다루면 왜 사람들은 그 이슈를 중요하다고 여길까요?' },
    { level: 'deep', text: '마지막으로 조건이나 판단 기준을 물어보세요. [질문 도움]에 방법이 있어요.',
      example: '뉴스와 SNS 추천 중 어느 쪽의 영향이 더 큰지 무엇을 기준으로 판단할까요?' },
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
      follow_up: '기준을 바꾸면 판단도 달라질까요? 기준 하나를 정해 다시 물어보세요.' },
  };
  QU.tutorial = { judge, GOALS, METERS };

  const $ = (id) => document.getElementById(id);
  if (!$('tut-goal')) return;
  const { el } = QU;
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const thread = $('thread');
  const input = $('q-input');
  const PAGES = [
    ['1. 오늘 배울 내용', '우리는 왜 어떤 이슈를 다른 이슈보다 중요하다고 느낄까? 언론의 역할에서 답을 찾아본다.'],
    ['2. 이슈와 관심', '사람들이 관심을 두는 이슈는 시기마다 바뀐다. 직접 겪지 않은 일은 언론을 통해 알게 되는 경우가 많다.'],
    ['3. 의제설정', '언론이 자주, 크게 다루는 이슈일수록 사람들은 그 이슈를 더 중요하다고 여긴다.'],
  ];
  let page = 3;
  let ride = null;
  let timer = 0;
  let s = fresh();
  function fresh() { return { best: 0, meters: 0, count: 0, busy: false, sent: false }; }

  // 아래에 고정된 입력창이 목록을 가리지 않게 높이를 알려 준다(qu-student.js의 measureComposer와 같다).
  const composerWrap = document.querySelector('.composer-wrap');
  new ResizeObserver(() => document.documentElement.style.setProperty('--composer-h', `${Math.ceil(composerWrap.getBoundingClientRect().height)}px`)).observe(composerWrap);

  /* ---------- 탭과 교안 ---------- */
  function setTab(name) {
    document.body.classList.toggle('tab-live', name === 'live');
    document.body.classList.toggle('tab-ask', name === 'ask');
    for (const tab of document.querySelectorAll('#stu-tabs [data-tab]')) {
      const on = tab.dataset.tab === name;
      tab.setAttribute('aria-selected', String(on));
      tab.tabIndex = on ? 0 : -1;
    }
    $('student-browse').hidden = name !== 'ask';
    if (name === 'ask' && !ride) mountRide();   // 무대는 보이는 상태에서 붙여야 크기를 잴 수 있다
    scrollTo(0, 0);
  }
  for (const tab of document.querySelectorAll('#stu-tabs [data-tab]')) {
    tab.addEventListener('click', () => setTab(tab.dataset.tab));
    tab.addEventListener('keydown', (e) => {
      if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
      const other = $(tab.dataset.tab === 'live' ? 'tab-ask' : 'tab-live');
      other.click(); other.focus();
    });
  }
  const slide = (n) => [el('h2', { text: PAGES[n - 1][0] }), el('p', { text: PAGES[n - 1][1] })];
  function showPage(n) {
    page = n;
    $('browse-view').replaceChildren(el('div', { class: 'tut-page' }, ...slide(n)));
    $('browse-select').value = String(n);
    $('browse-prev').disabled = n === 1;
    $('browse-next').disabled = n === PAGES.length;
    $('browse-live').hidden = n === 3;
  }
  $('tut-live-page').append(...slide(3));
  $('browse-select').append(...PAGES.map((_, i) => el('option', { value: String(i + 1), text: i === 2 ? '3쪽 · 지금 공유 중' : `${i + 1}쪽` })));
  $('browse-prev').addEventListener('click', () => showPage(page - 1));
  $('browse-next').addEventListener('click', () => showPage(page + 1));
  $('browse-live').addEventListener('click', () => showPage(3));
  $('browse-select').addEventListener('change', (e) => showPage(Number(e.target.value)));
  const picked = () => { const sel = getSelection(); return sel.rangeCount && $('browse-view').contains(sel.anchorNode) ? String(sel).trim() : ''; };
  document.addEventListener('selectionchange', () => {
    const quote = picked();
    $('browse-pick').textContent = quote ? `고른 부분 “${quote.slice(0, 40)}”` : '글자를 고르지 않으면 이 쪽 전체에 관해 질문해요.';
  });
  $('browse-ask').addEventListener('click', () => {
    const quote = picked();
    input.placeholder = quote ? `“${quote.slice(0, 40)}”에 관해 질문하세요` : `${page}쪽에 관해 질문하세요`;
    input.focus();
  });

  /* ---------- 대화 ---------- */
  function add(node) {
    thread.append(node);
    if (!touring) node.scrollIntoView({ block: 'center', behavior: calm ? 'auto' : 'smooth' });
    return node;
  }
  const coach = (...children) => add(el('div', { class: 'msg' }, el('span', { class: 'av', 'aria-hidden': 'true', text: 'Q' }), el('div', { class: 'bubble' }, ...children)));
  const mine = (text) => add(el('div', { class: 'msg me' }, el('div', { class: 'bubble', text })));
  function reply(r) {
    coach(el('div', { class: 'coach-reply' }, ...[['gist', 'gist', 200], ['answer', 'answer', 500], ['follow_up', 'follow-up', 900]].map(([key, cls, delay]) => {
      const node = el('div', { class: `slot ${cls}`, text: r[key] });
      node.style.setProperty('--slot-delay', `${delay}ms`);
      return node;
    })), QU.followUp.guide());
  }
  function mountRide() {
    $('ride').hidden = false;
    try {
      ride = QU.ride.mount($('ride'));
      if (s.meters) ride.setJourney({ meters: s.meters, questions: s.count, arrived: false });
    } catch (err) { console.warn('[tutorial] ride', err && err.message); $('ride').hidden = true; }
  }
  function clear() {
    clearTimeout(timer);
    if (ride) ride.destroy();
    ride = null;
    s = fresh();
    thread.replaceChildren();
    $('question-options').replaceChildren();
    $('question-selection').hidden = true;
    $('question-batch-status').textContent = '';
    $('to-mine').hidden = true;
    input.value = '';
    help.sent();
  }

  /* 가이드를 보는 동안에는 이미 한 번 주고받은 화면을 보여 주고, 끝나면 비워서 직접 해 보게 한다. */
  let touring = false;
  const help = QU.questionHelp.mount($('question-help'), input);
  document.addEventListener('tour:start', () => {
    touring = true;
    clear();
    s.meters = METERS.deep;
    s.count = 1;
    mine(GOALS[2].example);
    reply(REPLY.deep);
    offer(GOALS[2].example);   // 보낼 수 있는 질문의 예시
    $('to-mine').hidden = false;
    $('ride').hidden = false;
    if (document.body.classList.contains('tab-ask')) mountRide();
    paint();
  });
  document.addEventListener('tour:end', () => {
    touring = false;
    clear();
    setTab('ask');
    mountRide();
    coach(el('span', { text: '이제 직접 해 볼까요? 3쪽을 보고 궁금한 점을 질문으로 써 보세요.' }),
      el('span', { class: 'muted', text: '연습에서는 핵심 낱말만 보고 정해 둔 답을 보여 줘요. 수업에서는 AI가 문장 전체와 교안을 읽고 답해요.' }));
    paint();
  });

  $('tut-example').addEventListener('click', () => { input.value = GOALS[Math.min(s.best, 2)].example; help.sent(); paint(); input.focus(); });
  function paint() {
    const done = s.best >= 3;
    $('tut-goal').textContent = s.sent ? '연습을 마쳤어요.' : done ? '이제 아래에서 질문을 하나 골라 보내 보세요.' : GOALS[s.best].text;
    $('tut-goal').hidden = touring;
    $('tut-example').hidden = done;
    $('send').disabled = s.busy || !input.value.trim();
    const boxes = $('question-options').querySelectorAll('input');
    $('question-count').textContent = `보낼 수 있는 질문 ${boxes.length}개`;
    $('question-batch-send').disabled = ![...boxes].some((b) => b.checked);
    $('ride-chip').textContent = `${s.meters} m`;
    $('ride-chip').hidden = false;
  }
  input.addEventListener('input', () => { $('paste-status').textContent = ''; paint(); });
  input.addEventListener('paste', (e) => { e.preventDefault(); $('paste-status').textContent = '붙여넣기는 사용할 수 없어요. 질문을 직접 입력해 주세요.'; });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); $('composer').requestSubmit(); }
  });
  $('composer').addEventListener('submit', (event) => {
    event.preventDefault();
    const text = input.value.trim();
    if (s.busy || !text) return;
    if (help.unfilled()) { $('paste-status').textContent = '빈칸을 내 말로 채운 뒤 보내 주세요.'; return; }
    s.busy = true;
    help.sent();
    input.value = '';
    input.placeholder = '궁금한 점을 질문으로 써 보세요';
    $('paste-status').textContent = '';
    mine(text);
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
    s.count += 1;
    if (ride) ride.advance({ type: 'advance', tier: result.level, meters_gained: gained, journey: { meters: s.meters, questions: s.count, goal: 10, arrived: false }, arrive: false });
    s.best = Math.max(s.best, RANK[result.level]);
    reply(REPLY[result.level]);
    if (result.level === 'deep') offer(text);   // 수업의 목록과 같은 규칙(qu-student.js의 sendable). 수업에서는 서버가 적합성도 본다
  }
  function offer(text) {
    if (s.sent) return;   // 수업에서도 한 번 보내면 목록이 다시 열리지 않는다
    const list = $('question-options');
    list.append(el('div', { class: 'question-option' }, el('label', { class: 'row' },
      el('input', { id: `pick-${list.childElementCount}`, type: 'radio', name: 'question-pick', onchange: paint }), el('span', { text }))));
    $('question-selection').hidden = false;
    $('question-disclosure').open = true;
  }
  $('question-batch-send').addEventListener('click', () => {
    if (!$('question-options').querySelector('input:checked')) return;
    $('question-options').replaceChildren();
    $('question-selection').hidden = true;
    s.sent = true;
    coach(el('span', { text: `질문을 골랐어요. 연습이라 실제로 보내지는 않았어요. 수업에서는 한 번 보내면 바꿀 수 없어요. 연습에서 ${s.meters} m를 달렸어요.` }),
      el('div', { class: 'row' }, el('a', { class: 'btn primary', href: 'student.html', text: '수업 코드로 입장하기' }),
        el('button', { class: 'btn', type: 'button', text: '가이드 다시 보기', onclick: () => QU.tour.start() })));
    paint();
  });

  setTab('live');
  showPage(3);
  QU.tour.start();
})();
