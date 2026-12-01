/* Question-up lesson knowledge model review (spec v2 §5.4, §5.5), shown on the learning-objective step.
 * The model is built from approved evidence after approval. Faculty confirm, exclude or edit items;
 * unconfirmed inferences are used only at low priority and are never told to students.
 * Reviewing is optional: a class can start without it. */
(() => {
  'use strict';
  const { el } = window.QU;

  const STATUS = { extracted: '교안에서 추출', inferred: '추론', confirmed: '확정', rejected: '제외' };
  const RELATION = { is_a: '종류', part_of: '부분', influences: '영향', contrasts_with: '대비',
    prerequisite_of: '선행', example_of: '예시', condition_of: '조건' };
  const SEED = { counterexample: '반례', boundary_condition: '경계 조건', hidden_assumption: '숨은 가정',
    missing_factor: '빠진 요인', application_case: '사례 적용', criterion_split: '판단 기준' };
  const ERROR = { model_unavailable: 'AI 모델이 설정되지 않았어요.', no_signed_evidence: '승인된 교안 내용이 없어요.',
    no_valid_concepts: '검증을 통과한 개념이 없어요.', model_output_invalid: 'AI 응답을 해석하지 못했어요.',
    evidence_unavailable: '승인 근거를 읽지 못했어요.', model_too_large: '지식 모델이 너무 커요.', lease_expired: '시간이 초과됐어요.' };

  function createLessonModelPanel({ api, root }) {
    let materialId = null;
    let view = null;
    let timer = null;
    let polls = 0;

    function chip(status) {
      return el('span', { class: `chip ${status === 'confirmed' ? 'ok' : status === 'rejected' ? 'warn' : ''}`, text: STATUS[status] || status });
    }

    async function review(itemId, decision, fields) {
      try {
        view = await api(`/v1/materials/${materialId}/lesson-model/reviews`, { method: 'POST',
          body: { expected_version: view.version, items: [{ item_id: itemId, decision, fields: fields || {} }] } });
        paint();
      } catch (err) {
        if (err.status === 409) await load(materialId);  // changed by someone else: show the latest
        else paint(err.message);
      }
    }

    function actions(item, extra) {
      return el('span', { class: 'row lm-actions' },
        item.status !== 'confirmed' ? el('button', { class: 'btn sm', type: 'button', text: '확정', onclick: () => review(item.id, 'confirm') }) : null,
        item.status !== 'rejected' ? el('button', { class: 'btn sm', type: 'button', text: '제외', onclick: () => review(item.id, 'reject') }) : null,
        item.status === 'confirmed' || item.status === 'rejected'
          ? el('button', { class: 'btn sm', type: 'button', text: '되돌리기', onclick: () => review(item.id, 'reset') }) : null,
        extra || null);
    }

    function editHint(seed, row) {
      const input = el('input', { class: 'input', type: 'text', value: seed.hint, maxlength: 120, 'aria-label': '탐구 질문 힌트' });
      const save = el('button', { class: 'btn sm primary', type: 'button', text: '저장', onclick: () => {
        const hint = input.value.trim();
        if (!hint.endsWith('?')) { input.setCustomValidity('물음표로 끝나는 질문 한 문장으로 써 주세요.'); input.reportValidity(); return; }
        review(seed.id, 'edit', { hint });
      } });
      row.replaceChildren(input, save, el('button', { class: 'btn sm', type: 'button', text: '취소', onclick: paint }));
      input.focus();
    }

    function section(title, count, ...rows) {
      return el('details', { class: 'lm-section' }, el('summary', {}, el('b', { text: title }), ` ${count}개`), ...rows);
    }

    function paint(message) {
      clearTimeout(timer);
      const head = el('div', { class: 'row between' }, el('span', { class: 'k', text: '수업 지식 모델' }));
      const body = [head, el('p', { class: 'muted', text: '챗봇이 학생 생각에서 다음에 물어볼 지점을 고를 때 씁니다. 학생에게 정답이나 정의로 알려 주지 않아요. 검토하지 않아도 수업을 시작할 수 있어요.' })];
      const rebuild = (label) => el('button', { class: 'btn sm', type: 'button', text: label, onclick: build });
      if (!view || (!view.items && !['PENDING', 'RUNNING'].includes(view.status))) {
        body.push(el('p', { class: 'small', text: view && view.status === 'FAILED'
          ? `만들지 못했어요. ${ERROR[view.error] || ''}` : '아직 만들어지지 않았어요.' }), rebuild('만들기'));
      } else if (['PENDING', 'RUNNING'].includes(view.status)) {
        body.push(el('p', { class: 'small', role: 'status', text: '교안을 읽고 개념과 관계를 정리하는 중이에요…' }));
        if (polls++ < 60) timer = setTimeout(() => load(materialId, true), 4000);
      }
      if (view && view.items) {
        const items = view.items;
        const terms = Object.fromEntries(items.concepts.map((c) => [c.id, c.term]));
        if (view.stale) body.push(el('p', { class: 'chip warn', text: '교안 승인이 바뀌었어요. 다시 만들어야 수업에 쓰여요.' }), rebuild('다시 만들기'));
        else head.append(rebuild('다시 만들기'));
        body.push(el('p', { class: 'small muted', text: '‘추론’ 항목은 확정하기 전까지 낮은 순위로만 쓰여요.' }));
        body.push(section('개념', items.concepts.length, ...items.concepts.map((c) => el('div', { class: 'lm-row' },
          el('span', { class: 'grow' }, el('b', { text: c.term }), c.aliases && c.aliases.length ? ` (${c.aliases.join(', ')})` : '',
            c.summary ? el('span', { class: 'muted', text: ` · ${c.summary}` }) : null),
          chip(c.status), actions(c,
            el('button', { class: 'btn sm', type: 'button', text: '헷갈리는 개념', title: '학생이 자주 헷갈리는 개념으로 표시',
              onclick: () => review(c.id, 'misconception') }))))));
        body.push(section('관계', items.relations.length, ...items.relations.map((r) => el('div', { class: 'lm-row' },
          el('span', { class: 'grow', text: `${r.from_term || r.from} → ${r.to_term || terms[r.to] || r.to} (${RELATION[r.type] || r.type})` }),
          chip(r.status), actions(r)))));
        body.push(section('탐구 지점', items.inquiry_seeds.length, ...items.inquiry_seeds.map((s) => {
          const row = el('div', { class: 'lm-row' });
          row.append(el('span', { class: 'grow' }, el('span', { class: 'chip', text: SEED[s.type] || s.type }), ` ${s.hint}`),
            chip(s.status), actions(s, el('button', { class: 'btn sm', type: 'button', text: '수정', onclick: () => editHint(s, row) })));
          return row;
        })));
        if (items.misconceptions && items.misconceptions.length) {
          body.push(el('p', { class: 'small', text: `헷갈리는 개념: ${items.misconceptions.map((m) => terms[m.concept_id] || m.concept_id).join(', ')}` }));
        }
        body.push(el('div', { class: 'lm-feedback' }));
      }
      if (message) body.push(el('p', { class: 'error', text: message }));
      root.replaceChildren(...body);
      if (view && view.items) loadFeedback(root.querySelector('.lm-feedback'));
    }

    async function loadFeedback(node) {
      try {
        const res = await api(`/v1/materials/${materialId}/lesson-model/feedback`);
        if (!res.proposals.length || !node.isConnected) return;
        node.replaceChildren(el('b', { text: '수업 결과로 본 제안' }), ...res.proposals.slice(0, 10).map((p) => el('div', { class: 'lm-row' },
          el('span', { class: 'grow', text: p.kind === 'misconception'
            ? `‘${p.term}’ 부분에 헷갈려요가 ${p.count}번 모였어요. 헷갈리는 개념으로 표시할까요?`
            : `“${p.hint}” 질문 뒤에 학생들이 ${p.count}번 생각을 잇지 못했어요. 우선순위를 올릴까요?` }),
          el('button', { class: 'btn sm', type: 'button', text: '반영', onclick: () => review(p.item_id, p.decision) }))));
      } catch (_) { /* proposals are optional */ }
    }

    async function build() {
      try {
        await api(`/v1/materials/${materialId}/lesson-model`, { method: 'POST' });
        polls = 0;
        await load(materialId);
      } catch (err) { paint(err.message); }
    }

    async function load(id, polling) {
      if (id !== materialId) { materialId = id; polls = 0; }
      if (!polling) root.replaceChildren(el('div', { class: 'progress indeterminate' }, el('span')));
      try {
        view = await api(`/v1/materials/${materialId}/lesson-model`);
        if (id === materialId) paint();
      } catch (err) {
        view = null;
        paint(err.status === 404 ? null : err.message);
      }
    }

    function stop() { clearTimeout(timer); }

    return { load, stop };
  }

  window.QU = Object.assign(window.QU || {}, { createLessonModelPanel });
})();
