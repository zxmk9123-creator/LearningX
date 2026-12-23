/* 질문 도움: 막혔을 때 여는 도움말. 궁금한 종류를 고르면 물어보는 틀을 보여 주고, 고른 틀을 입력창에 넣는다.
   수업 화면(student.html)과 수업 전 연습(tutorial.html)이 같이 쓴다. 서버를 부르지 않고 아무것도 저장하지 않으며,
   수준·거리는 말하지 않는다(거리는 완성된 문장을 보고 서버가 정한다). 빈칸은 학생이 자기 말로 채운다. */
(() => {
  'use strict';
  const QU = (window.QU = window.QU || {});
  const GROUPS = [
    { id: 'meaning', name: '뜻', tip: '낯선 말이나 헷갈리는 부분을 그대로 집어 물어보세요.',
      frames: ['___은(는) 무슨 뜻인가요?', '___에 ___도 포함되나요?'] },
    { id: 'reason', name: '이유', tip: '당연해 보이는 내용에 ‘왜’를 붙여 보세요.',
      frames: ['___은(는) 왜 ___일까요?', '___이(가) 달라지면 ___은(는) 어떻게 될까요?'] },
    { id: 'compare', name: '차이', tip: '비슷한 두 가지를 나란히 놓아 보세요.',
      frames: ['___와(과) ___은(는) 어떻게 다를까요?', '___의 실제 사례에는 무엇이 있을까요?'] },
    { id: 'condition', name: '조건', tip: '언제나 맞는 말인지, 맞지 않는 경우는 없는지 떠올려 보세요.',
      frames: ['어떤 조건에서 ___이(가) ___할까요?', '___라고 예상했는데 왜 ___일까요?'] },
    { id: 'judge', name: '판단', tip: '무엇을 보고 정할지 기준을 함께 물어보세요.',
      frames: ['___와(과) ___ 중 어느 쪽이 더 ___한지 무엇을 기준으로 판단할까요?', '___의 한계는 무엇이고 어떻게 보완할 수 있을까요?'] },
  ];
  const BLANK = /(^|[^_])(___)(?!_)/;

  function mount(box, input) {
    const { el } = QU;
    let used = '';       // 마지막으로 넣은 틀. 손대지 않았으면 다른 틀로 바꿔 끼운다
    let on = GROUPS[1].id;
    const panel = el('div', { class: 'q-help-panel', id: `${box.id}-panel`, hidden: true });
    const toggle = el('button', { class: 'q-help-toggle', type: 'button', 'aria-expanded': 'false', 'aria-controls': panel.id,
      text: '질문 도움', onclick: () => open(panel.hidden) });
    const note = el('span', { hidden: true, text: ' 아래는 질문 예시입니다.' });
    box.replaceChildren(el('div', { class: 'q-help-bar' }, toggle, el('span', { class: 'muted' }, '어떻게 물을지 막히면 눌러 보세요.', note)), panel);

    function open(show) {
      panel.hidden = !show;
      note.hidden = !show;   // 접혀 있으면 아래에 예시가 없다
      toggle.setAttribute('aria-expanded', String(show));
      toggle.textContent = show ? '도움 닫기' : '질문 도움';
      if (show) paint();
    }
    function paint() {
      const group = GROUPS.find((g) => g.id === on);
      panel.replaceChildren(
        el('div', { class: 'q-help-kinds', role: 'group', 'aria-label': '무엇이 궁금한가요?' }, ...GROUPS.map((g) => el('button', {
          class: 'q-help-kind', type: 'button', 'aria-pressed': String(g.id === on), text: g.name,
          onclick: () => { on = g.id; paint(); panel.querySelector('[aria-pressed="true"]').focus(); } }))),
        el('p', { class: 'q-help-tip', text: group.tip }),
        ...group.frames.map((f) => el('button', { class: 'q-help-frame', type: 'button', text: f, onclick: () => pick(f) })));
    }
    function pick(frame) {
      const now = input.value.trim();
      input.value = !now || now === used ? frame : `${now}\n${frame}`;   // 학생이 쓴 글은 지우지 않는다
      used = frame;
      open(false);
      input.dispatchEvent(new Event('input', { bubbles: true }));
      selectBlank();
    }
    function selectBlank() {
      input.focus();
      const m = BLANK.exec(input.value);
      if (m) input.setSelectionRange(m.index + m[1].length, m.index + m[1].length + 3);
    }
    return {
      close: () => open(false),
      sent: () => { used = ''; open(false); },
      /** 도움에서 넣은 틀의 빈칸이 남았으면 그 자리를 골라 주고 true. 학생이 직접 쓴 밑줄(__init__ 등)은 막지 않는다. */
      unfilled() {
        if (!used || !BLANK.test(input.value)) return false;
        selectBlank();
        return true;
      },
    };
  }
  QU.questionHelp = { GROUPS, mount };
})();
