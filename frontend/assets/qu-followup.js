/* 되묻는 말 안내: 코치의 역질문 바로 아래에 붙어 왜 묻는지, 어떻게 이어 쓰는지, 언제 끝나는지 알려 준다.
   수업 화면(student.html)과 연습 화면(tutorial.html)이 같이 쓴다. 서버를 부르지 않고 아무것도 저장하지 않는다.
   아래 문장은 서버 규칙을 따른다: 질문이 아닌 말은 거리가 0이고(judge_turn), 질문 10개에서 도착하며 그 뒤에는
   거리가 늘지 않는다(walk). 규칙이 바뀌면 문장도 바꾼다. */
(() => {
  'use strict';
  const QU = (window.QU = window.QU || {});
  const COPY = {
    line: '정답을 맞히는 문제가 아니에요. 내 생각을 붙여 다시 질문해 보세요.',
    open: '어떻게 이어 쓰나요?',
    close: '설명 닫기',
    why: ['왜 되묻나요?', '방금 한 질문을 한 단계 더 넓히거나 좁혀 보라는 제안이에요.'],
    how: ['어떻게 쓰나요?', '“그런 것 같아요”처럼 답만 쓰면 거리가 늘지 않아요. 코치는 방금 나눈 이야기를 알고 있어요. 그 말에 이어 내 생각을 쓰고 물음표로 끝내 보세요.'],
    example: '예: 저는 ___ 때문이라고 생각하는데, ___일 때도 그럴까요?',
    end: '언제 끝나나요?',
    free: '꼭 답하지 않아도 돼요. 다른 질문을 하거나 여기서 멈춰도 돼요. 교수자에게는 한 개만 보낼 수 있고, 보낼 수 있는 질문은 대화 아래 목록에 나와요.',
    goal: (n, goal) => `질문 ${goal}개를 채우면 도착해요. 지금 ${n}개예요.`,
    goalOnly: '수업에서는 질문 10개를 채우면 도착해요.',
    arrived: '이미 도착했어요. 더 질문해도 되지만 거리는 늘지 않아요.',
  };
  function progress(journey) {
    if (journey && journey.arrived) return COPY.arrived;
    if (journey && Number.isFinite(journey.questions) && Number.isFinite(journey.goal)) return COPY.goal(journey.questions, journey.goal);
    return COPY.goalOnly;
  }
  let count = 0;
  function guide(journey) {
    const { el } = QU;
    const id = `followup-${count += 1}`;
    const item = (name, ...lines) => el('div', {}, el('b', { text: name }), ...lines.map((text) => el('p', { text })));
    const more = el('div', { class: 'followup-more', id, hidden: true },
      item(...COPY.why), item(...COPY.how, COPY.example), item(COPY.end, COPY.free, progress(journey)));
    const toggle = el('button', { class: 'linkbtn', type: 'button', 'aria-expanded': 'false', 'aria-controls': id, text: COPY.open,
      onclick: () => {
        more.hidden = !more.hidden;
        toggle.setAttribute('aria-expanded', String(!more.hidden));
        toggle.textContent = more.hidden ? COPY.open : COPY.close;
        if (!more.hidden) more.scrollIntoView({ block: 'nearest' });
      } });
    return el('div', { class: 'followup' }, el('p', { text: COPY.line }), toggle, more);
  }
  QU.followUp = { COPY, progress, guide };
})();
