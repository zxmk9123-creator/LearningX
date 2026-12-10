/* Question-up unit learning objective step (after evidence approval, right before the class opens).
 * The faculty sets one learning objective and how concretely coaching asks back (support level).
 * Pure helpers live on window.QU.objectiveRules so they can be tested alone. */
(() => {
  'use strict';
  const { el } = window.QU;

  const SUPPORT = [
    ['minimal', '힌트 최소', '필요한 자료나 관점만 짧게 묻습니다.'],
    ['directional', '방향 제시', '살펴볼 방향을 제시하며 묻습니다.'],
    ['stepwise', '단계별 안내', '학생이 바로 할 수 있는 첫 단계를 구체적으로 묻습니다.'],
  ];
  const WARNING = { objective_not_observable: '학습목표가 관찰하기 어려운 표현이에요. 학생이 말하거나 수행할 행동으로 바꿔 보세요.' };
  const label = (table, key) => (table.find(([k]) => k === key) || [])[1] || '';

  /* ---------- pure rules (tested in smoke.mjs) ---------- */
  const rules = {
    SUPPORT,
    emptyDraft: () => ({ objective: '', support: 'directional' }),
    fromProfile(profile) {
      if (!profile) return rules.emptyDraft();
      return { objective: profile.objective, support: profile.support };
    },
    // Request body for POST /objective-profiles.
    payload: (draft) => ({ objective: draft.objective.trim(), support: draft.support }),
    missing: (draft) => (draft.objective.trim().length < 5 ? ['학습목표'] : []),
    same: (a, b) => JSON.stringify(rules.payload(a)) === JSON.stringify(rules.payload(b)),
    summary(profile) {
      if (!profile) return '미설정 · 기존 코칭 흐름을 사용합니다';
      return `v${profile.version} · ${label(SUPPORT, profile.support)} · ${profile.objective}`;
    },
  };

  /* ---------- form ---------- */
  function createObjectiveForm({ api, root, status, onState }) {
    let materialId = null;
    let saved = null;
    let draft = rules.emptyDraft();
    let busy = false;
    let token = 0;

    const uid = (name) => `obj-${name}`;
    const say = (text) => { status.textContent = text || ''; };
    const dirty = () => !rules.same(draft, rules.fromProfile(saved));
    const state = () => ({ saved, dirty: dirty(), missing: rules.missing(draft), busy });
    const notify = () => onState?.(state());

    // Required cards carry a visible "*" (read as "필수" by screen readers).
    function card(title, hint, ...children) {
      const required = title.endsWith('*');
      const name = required ? title.slice(0, -1).trim() : title;
      return el('section', { class: 'card obj-card' },
        el('div', { class: 'obj-card-head' }, el('h2', { class: 'obj-title' }, name,
          required ? el('span', { class: 'obj-req', 'aria-hidden': 'true', text: '*' }) : null,
          required ? el('span', { class: 'sr-only', text: ' (필수)' }) : null),
          hint ? el('p', { class: 'muted small', text: hint }) : null),
        ...children);
    }

    function supportControl() {
      return el('div', { class: 'obj-seg', role: 'radiogroup', 'aria-label': '코칭 지원 정도' },
        ...SUPPORT.map(([value, text, hint]) => el('label', { class: 'obj-seg-item' + (draft.support === value ? ' is-on' : '') },
          el('input', { type: 'radio', name: uid('support'), id: uid(`support-${value}`), value, checked: draft.support === value,
            onchange: () => { draft.support = value; render(); } }),
          el('b', { text: text }), el('span', { class: 'small', text: hint }))));
    }

    function render() {
      // Re-rendering replaces the controls; keep keyboard focus (radios) where it was.
      const focused = document.activeElement && root.contains(document.activeElement) ? document.activeElement.id : null;
      root.replaceChildren(
        card('단원 학습목표 *', '“학생은 [조건·자료]를 사용해 [대상]을 [관찰 가능한 행동]할 수 있다.”',
          el('textarea', { id: uid('objective'), class: 'obj-text', rows: 2, maxlength: 300, text: draft.objective,
            placeholder: '학생은 토론 전후 분포를 보고 평균 변화가 어느 집단의 변화에서 비롯됐는지 설명할 수 있다.',
            'aria-label': '단원 학습목표', 'aria-required': 'true',
            oninput: (e) => { draft.objective = e.target.value; notify(); } })),
        card('코칭 지원 정도', '역질문을 얼마나 구체적으로 할지 정해요.', supportControl()));
      if (focused) document.getElementById(focused)?.focus();
      notify();
    }

    async function save() {
      busy = true; notify(); say('확정하는 중…');
      try {
        const result = await api(`/v1/materials/${materialId}/objective-profiles`, { method: 'POST', body: rules.payload(draft) });
        saved = result;
        draft = rules.fromProfile(saved);
        say((result.warnings || []).map((w) => WARNING[w]).join(' '));
        return result;
      } catch (err) {
        say(err.message);
        throw err;
      } finally { busy = false; render(); }
    }

    async function load(id) {
      const mine = ++token;
      materialId = id; saved = null; draft = rules.emptyDraft();
      say('불러오는 중…'); render();
      try {
        const res = await api(`/v1/materials/${id}/objective-profiles`);
        if (mine !== token) return;
        saved = res.latest; draft = rules.fromProfile(saved); say('');
      } catch (err) {
        if (mine !== token) return;
        say('학습목표를 불러오지 못했어요. 다음에 설정하고 진행할 수 있습니다.');
      }
      render();
    }

    return { load, save, state, discard: () => { draft = rules.fromProfile(saved); render(); } };
  }

  window.QU = Object.assign(window.QU || {}, { createObjectiveForm, objectiveRules: rules });
})();
