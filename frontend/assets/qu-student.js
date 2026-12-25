/* Question-up · 학생 흐름
   코드 입장 → 대화형 질문 코치(이동 거리 주행) → 교수자에게 보내기 → 내 질문
   익명 토큰은 메모리에만 둡니다. 탭을 닫으면 사라집니다. */
(() => {
  'use strict';
  const { el, client } = window.QU;
  const $ = (id) => document.getElementById(id);

  document.addEventListener('copy', event => {
    if (event.target?.closest?.('input, textarea') || event.target?.isContentEditable) return;
    const selection = window.getSelection();
    if (!selection || selection.isCollapsed) return;
    const protectedNodes = [...document.querySelectorAll('#student-slide [data-copy-protected], #student-browse [data-copy-protected]')];
    for (let i = 0; i < selection.rangeCount; i++) {
      const range = selection.getRangeAt(i);
      if (protectedNodes.some(node => range.intersectsNode(node))) {
        event.preventDefault();
        return;
      }
    }
  }, true);

  let token = null;
  // A refresh keeps an anonymous student in the class: only this tab's session storage holds the
  // class token (never a school-account token), and it goes away with the tab.
  const SAVED = 'qu.class.v1';
  const saved = {
    read() { try { return JSON.parse(sessionStorage.getItem(SAVED) || 'null'); } catch { return null; } },
    write(value) { try { if (value) sessionStorage.setItem(SAVED, JSON.stringify(value)); else sessionStorage.removeItem(SAVED); } catch { /* storage blocked: a refresh then asks for the code again */ } },
  };
  const st = {
    thread: null,   // id of the question whose coach reply a new message may answer
    session: null,      // {id, course_title, status}
    current: null,      // {id, level, original}
    sentCount: 0,
    sending: false,
  };
  const api = client(() => token, () => {
    token = null;
    saved.write(null);
    fresh.stop();
    stopPoll();
    clearTimeout(draftPoll);
    showScreen('join');
    setError($('join-error'), '입장 시간이 만료됐습니다. 코드를 다시 입력해 주세요.');
  });

  // Closing the page tells the teacher right away; if this never arrives the 8-second timeout still applies.
  addEventListener('pagehide', () => {
    if (!token || !st.session?.id) return;
    try {
      fetch(QU.apiBase() + `/v1/sessions/${st.session.id}/presence/leave`,
        {method: 'POST', keepalive: true, headers: {Authorization: 'Bearer ' + token}}).catch(() => {});
    } catch { /* the timeout covers it */ }
  });

  // Class tokens last four hours; an open tab renews before then.
  const fresh = window.QU.keepTokenFresh({ getToken: () => token, setToken: (value) => {
    token = value;
    const kept = saved.read();
    if (kept && st.session?.id === kept.session) saved.write({ ...kept, token: value });
  } });

  /* ---------- helpers ---------- */
  function setError(node, msg) {
    node.hidden = !msg;
    node.textContent = msg ? (typeof msg === 'string' ? msg : msg.message) : '';
  }
  function showScreen(name) {
    for (const s of document.querySelectorAll('[data-screen]')) s.hidden = s.id !== 'screen-' + name;
    if (name === 'join' || name === 'dashboard' || name === 'feedback') hideTabs();
    window.scrollTo(0, 0);
  }

  // How long a student waits for the coach. The server keeps calling the model until an answer comes (at most
  // NIT_LLM_COACH_CEILING, 300 s by default); the page waits a little longer than that.
  // The server gives one coaching turn (judgment + reply) at most 60 s and tries another model when a call is slow
  // or fails; the page waits a little longer than that, then offers to send the same question again.
  const ASK_WAIT_MS = 75000;

  /* ---------- 상단 탭: 교수자 공유 교안 / 교안 열람 · 질문 ---------- */
  const tabs = { current: 'live' };
  function showTabs() {
    $('stu-tabs').hidden = false;
    paintObjective();
    setTab(tabs.current, { scroll: false });
  }
  // The faculty's learning objective for this class, in the box under the tabs. Plain text only.
  function paintObjective() {
    const text = typeof st.session?.learning_objective === 'string' ? st.session.learning_objective.trim() : '';
    $('objective-box-text').textContent = text;
    $('objective-box').hidden = !text || $('stu-tabs').hidden;
  }
  function hideTabs() {
    $('stu-tabs').hidden = true;
    $('objective-box').hidden = true;
    document.body.classList.remove('tab-live', 'tab-ask');
    $('student-browse').hidden = true;
  }
  const composerWrap = document.querySelector('#screen-coach .composer-wrap');
  function measureComposer() {
    if (composerWrap) document.documentElement.style.setProperty('--composer-h', Math.ceil(composerWrap.getBoundingClientRect().height) + 'px');
  }
  if (composerWrap && window.ResizeObserver) new ResizeObserver(measureComposer).observe(composerWrap);
  function setTab(name, { focus = false, scroll = true } = {}) {
    if (name !== 'live' && name !== 'ask') return;
    if (name !== 'live' && expanded()) collapseSlide();
    tabs.current = name;
    document.body.classList.toggle('tab-live', name === 'live');
    document.body.classList.toggle('tab-ask', name === 'ask');
    for (const tab of document.querySelectorAll('#stu-tabs [data-tab]')) {
      const on = tab.dataset.tab === name;
      tab.setAttribute('aria-selected', String(on));
      tab.tabIndex = on ? 0 : -1;
      if (on && focus) tab.focus();
    }
    $('student-browse').hidden = name !== 'ask';
    if (name === 'live') {
      $('tab-live-dot').hidden = true;
      browse.unseen = false;
      requestAnimationFrame(() => liveView?.resize());
    } else {
      browse.open = true;
      showBrowsePage(browse.page ?? browse.live ?? (browse.total ? 1 : null));
    }
    if (scroll) window.scrollTo(0, 0);
  }
  for (const tab of document.querySelectorAll('#stu-tabs [data-tab]')) {
    tab.addEventListener('click', () => setTab(tab.dataset.tab));
  }
  $('stu-tabs').addEventListener('keydown', e => {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight' && e.key !== 'Home' && e.key !== 'End') return;
    e.preventDefault();
    setTab(e.key === 'ArrowLeft' || e.key === 'Home' ? 'live' : 'ask', { focus: true });
  });
  let liveView;
  let questionAnchor;
  const slidePanel = $('student-slide');
  const expandButton = $('student-slide-expand');

  const fullscreenElement = () => document.fullscreenElement || document.webkitFullscreenElement;
  let fullscreenResizeFrame;

  function expanded() {
    return fullscreenElement() === slidePanel || slidePanel.classList.contains('live-expanded');
  }

  function resizeExpandedSlide() {
    cancelAnimationFrame(fullscreenResizeFrame);
    fullscreenResizeFrame = requestAnimationFrame(() => liveView?.resize());
  }

  function updateFullscreen() {
    const active = expanded();
    slidePanel.classList.toggle('live-native-fullscreen', fullscreenElement() === slidePanel);
    document.documentElement.classList.toggle('live-view-expanded', active);
    const label = active ? '교안 전체화면 종료' : '교안 전체화면';
    expandButton.setAttribute('aria-label', label);
    expandButton.title = label;
    expandButton.setAttribute('aria-pressed', String(active));
    resizeExpandedSlide();
  }

  async function collapseSlide() {
    const exit = document.exitFullscreen || document.webkitExitFullscreen;
    if (fullscreenElement() === slidePanel && exit) {
      try { await exit.call(document); } catch (_) { /* The browser may already have exited. */ }
    }
    if (slidePanel.classList.contains('live-expanded')) {
      slidePanel.classList.remove('live-expanded');
      updateFullscreen();
    }
  }

  expandButton.addEventListener('click', async () => {
    if (expanded()) return collapseSlide();
    try {
      const request = slidePanel.requestFullscreen || slidePanel.webkitRequestFullscreen;
      if (request) {
        await request.call(slidePanel);
        updateFullscreen();
        return;
      }
    } catch (_) { /* Use the viewport on browsers that deny native fullscreen. */ }
    slidePanel.classList.add('live-expanded');
    updateFullscreen();
  });
  document.addEventListener('fullscreenchange', updateFullscreen);
  document.addEventListener('webkitfullscreenchange', updateFullscreen);
  window.addEventListener('resize', () => {
    if (expanded()) resizeExpandedSlide();
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && slidePanel.classList.contains('live-expanded')) collapseSlide();
  });
  function stopPoll() {
    liveView?.stop();
    liveView = null;
    if (expanded()) collapseSlide();
    slidePanel.hidden = true;
    browse.total = 0;
    syncBrowseControls();
  }

  function scrollThread() {
    requestAnimationFrame(() => window.scrollTo({ top: document.body.scrollHeight, behavior: 'smooth' }));
  }

  // One "AI is answering" indicator at a time; it stays at the end of the thread.
  let thinkingNode = null;
  let thinkingGuard = null;
  function showThinking() {
    hideThinking();
    thinkingNode = QU.thinking();
    $('thread').append(thinkingNode);
    rideWaiting(true);
    scrollThread();
    // Never leave it spinning: a check that never resolves on screen ends the wait after ASK_WAIT_MS.
    thinkingGuard = setTimeout(() => hideThinking(), ASK_WAIT_MS);
  }
  function hideThinking(draftId) {
    if (!thinkingNode) return;
    if (draftId && thinkingNode.draftId && thinkingNode.draftId !== draftId) return;
    clearTimeout(thinkingGuard);
    thinkingNode.stop();
    thinkingNode.remove();
    thinkingNode = null;
    rideWaiting(false);
  }

  // Only a student who is looking at the end of the thread is scrolled down with it (spec 4.4): someone who
  // scrolled up to read is not pulled away.
  function nearBottom() {
    return window.innerHeight + window.scrollY >= document.body.scrollHeight - 120;
  }
  function coachMsg(...children) {
    const node = el('div', { class: 'msg' }, el('span', { class: 'av', 'aria-hidden': 'true', text: 'Q' }), el('div', { class: 'bubble' }, ...children));
    const stick = nearBottom();
    if (thinkingNode && thinkingNode.parentNode === $('thread')) $('thread').insertBefore(node, thinkingNode);
    else $('thread').append(node);
    if (stick) scrollThread();
    return node;
  }
  function meMsg(text) {
    $('thread').append(el('div', { class: 'msg me' }, el('div', { class: 'bubble', text })));
    scrollThread();
  }

  /* ---------- 주행 화면(질문 → 이동 거리) ---------- */
  /* ride:start */
  // The ride engine only draws; this block decides which event a response is, writes the three-slot reply
  // and the failure bubble, and never lets a drawing error keep the student from typing (spec 5.5).
  let ride = null;
  let rideSynced = false;   // false until the first event after a mount: the server's total is then taken as the start
  const RIDE_SLOTS = [['gist', 'gist', 200], ['answer', 'answer', 500], ['follow_up', 'follow-up', 900]];
  const rideCopy = () => window.QU.rideCopy;

  function rideSafe(fn) {
    try { return fn(); } catch (err) { console.warn('[ride]', err && err.message); return undefined; }
  }
  function rideWaiting(on) {
    if (ride) rideSafe(() => ride.waiting(on));
  }
  function paintChip(meters) {
    const chip = $('ride-chip');
    if (!chip || !window.QU.ride) return;
    chip.textContent = `${window.QU.ride.core.formatMeters(meters)} ${rideCopy().unit}`;
    chip.hidden = false;
  }
  function onRideSettled(event) {
    paintChip(event.detail.meters);
  }
  function unmountRide() {
    if (!ride) return;
    $('ride').removeEventListener('ride:settled', onRideSettled);
    rideSafe(() => ride.destroy());
    ride = null;
  }
  // The terrain path (a new landscape every 1 km) is cosmetic. Nothing is stored for it: the seed mixes in a short
  // digest of the class token this tab already keeps, so a refresh in the same tab shows the same road.
  function rideSeed() {
    try { return window.QU.rideTerrain ? window.QU.rideTerrain.seedFrom(st.session && st.session.id, token) : undefined; } catch (err) { return undefined; }
  }
  // Without a working engine the stage stays hidden; the chat and the reply bubbles still work.
  function mountRide() {
    unmountRide();
    const box = $('ride');
    if (!box || !window.QU.ride || !window.QU.rideCopy) return;
    try {
      box.hidden = false;
      ride = window.QU.ride.mount(box, { seed: rideSeed() });
    } catch (err) {
      console.warn('[ride] not mounted', err && err.message);
      box.hidden = true;
      ride = null;
      return;
    }
    rideSynced = false;
    box.addEventListener('ride:settled', onRideSettled);
    paintChip(0);
    // TODO(V5): restore the total after a refresh from the question list API once the team decides where it
    // comes from (design spec 5.6). Until then the first response of a visit sets the starting point.
  }
  function hideRide() {
    unmountRide();
    $('ride').hidden = true;
    $('ride-chip').hidden = true;
  }

  // Response -> one ride event; the reply bubble does not wait for it.
  function playRide(event) {
    if (!ride) return;
    rideSafe(() => {
      if (event.type === 'advance') {
        const j = event.journey;
        if (!rideSynced && j && Number.isFinite(j.meters)) {
          // First event after a refresh or join: start from the server's total, animate only this gain.
          ride.setJourney({ meters: j.meters - event.meters_gained, questions: Math.max(0, (j.questions || 1) - 1), arrived: false });
        }
        rideSynced = true;
        ride.advance(event);
      } else if (event.type === 'stall') {
        rideSynced = true;
        ride.stall(event.reason);
      } else if (event.type === 'fail') {
        ride.fail(event.kind);
      } else {
        console.warn('[ride] response ignored:', event.why);
      }
    });
  }

  function replyBubble(reply, refs, journey) {
    if (!reply || typeof reply !== 'object') return null;
    const slots = RIDE_SLOTS
      .filter(([key]) => typeof reply[key] === 'string' && reply[key].trim())
      .map(([key, cls, delay]) => {
        const node = el('div', { class: `slot ${cls}`, text: reply[key].trim() });
        node.style.setProperty('--slot-delay', `${delay}ms`);
        return node;
      });
    if (!slots.length) return null;
    const parts = [el('div', { class: 'coach-reply' }, ...slots)];
    if (window.QU.followUp && typeof reply.follow_up === 'string' && reply.follow_up.trim()) parts.push(window.QU.followUp.guide(journey));
    const pages = Array.isArray(refs) ? [...new Set(refs.map((r) => r && r.page).filter(Boolean))] : [];
    if (pages.length) parts.push(el('div', { class: 'row' }, ...pages.slice(0, 4).map((p) => el('span', { class: 'evidence', text: `근거 · 교안 p.${p}` }))));
    return coachMsg(...parts);
  }
  // A status bubble is shaped unlike the coach's, and has no question in it (F8).
  function statusBubble(text, kind, action) {
    const node = action
      ? el('div', { class: `coach-status has-action${kind ? ` is-${kind}` : ''}`, role: 'status' },
        el('span', { text }), el('button', { type: 'button', class: 'coach-retry', text: action.label, onclick: action.run }))
      : el('div', { class: `coach-status${kind ? ` is-${kind}` : ''}`, role: 'status', text });
    $('thread').append(node);
    if (nearBottom()) scrollThread();
    return node;
  }

  // The closing line after the last question's reply: congratulations with the distance reached (km), else the plain arrival line.
  function arrivalText(event) {
    const copy = rideCopy();
    const m = event.journey && event.journey.meters;
    if (!window.QU.ride || !Number.isFinite(m) || !copy.congrats) return copy.arrived;
    return `${copy.congrats(window.QU.ride.core.formatKm(m))} ${copy.arrivedLine}`;
  }

  // The new reply format (stage 3a): three slots and a judgment. Old rows without `reply` use the old renderers.
  function renderRide(c, draft) {
    const event = window.QU.ride ? window.QU.ride.decide(c) : { type: 'ignore', why: 'engine' };
    if (event.type === 'fail') return showOutage(event.kind);   // a failure the server reports as a status
    playRide(event);
    replyBubble(c.reply, c.evidence_refs, c.journey);
    if (event.type === 'advance' && event.arrive && rideCopy()) statusBubble(arrivalText(event), 'arrived');
    if (!draft) $('q-input').placeholder = '내 생각을 이어서 적어 보세요';
  }
  // The server could not answer (judge or reply failed, offline, timed out): status only, nothing made up.
  const OUTAGE = new Set([0, 500, 502, 503, 504]);
  const isOutage = (err) => !!err && OUTAGE.has(err.status);
  function showOutage(kind, resendText) {
    playRide({ type: 'fail', kind: kind || 'network' });
    const message = rideCopy() ? rideCopy().failed : '잠시 응답이 늦어지고 있어요. 다시 시도해 주세요';
    if (!resendText) { statusBubble(message); return; }
    // "다시 보내기": the same words go out again as a new call (the earlier one stored nothing, or a stored answer
    // is returned at once by the request id); the student's own bubble is not drawn twice.
    const node = statusBubble(message, '', {
      label: (rideCopy() && rideCopy().retry) || '다시 보내기',
      run() {
        if (st.sending) return;
        node.remove();
        retryText = resendText;
        $('q-input').value = resendText;
        updateComposer();
        const form = $('composer');
        if (typeof form.requestSubmit === 'function') form.requestSubmit();
        else form.dispatchEvent(new Event('submit', { cancelable: true }));
      },
    });
  }
  /* ride:end */

  /* ---------- 교수자에게 보낼 질문 ---------- */
  const EDIT_MULTIPLE_WARNING = '다듬기는 한 번에 하나만 가능해요. 질문을 하나만 선택해 주세요.';
  const REJECTION_MESSAGE = '반응만 적기보다 수업에서 궁금하거나 더 알아보고 싶은 내용을 적어 주세요.';
  let retryText = null;   // set by the "다시 보내기" button: the next send repeats this text and draws no second bubble
  const drafts = new Map();
  const selected = new Map();
  const checking = new Set();
  const requestedLegacyChecks = new Set();
  let batchSupported = false;
  let batchSending = false;
  let pendingBatch = null;
  let pendingAsk = null;
  let draftPoll;
  let draftRead = 0;

  // Faculty hold the chat: it stays locked until the teacher opens it at question time.
  const chatOpen = () => st.session?.chat_open === true;
  const openForQuestions = () => st.session?.status === 'OPEN' && chatOpen();
  // One question per class goes to the teacher, and it is final: once one is sent the list closes.
  // Only a question the server marks as sendable (deep + eligible) is offered; the screen never names a level.
  const alreadySent = () => st.sentCount > 0;
  const sendable = draft => draft.deep === true && draft.suitability?.status === 'eligible';
  function selectable(draft) {
    return openForQuestions() && !alreadySent() && draft.revision_id && sendable(draft);
  }

  function updateBatchButton() {
    const button = $('question-batch-send');
    button.disabled = !openForQuestions() || st.sending || batchSending || !selected.size;
    button.textContent = batchSending ? '보내는 중…' : '이 질문 보내기';
    $('question-new').disabled = $('question-edit').disabled = !openForQuestions() || st.sending || batchSending;
  }

  function paintDrafts() {
    const visible = alreadySent() ? [] : [...drafts.values()].filter(sendable);
    for (const [id, revision] of selected) {
      const draft = drafts.get(id);
      if (!draft || !selectable(draft) || draft.revision_id !== revision) selected.delete(id);
    }
    $('question-selection').hidden = !batchSupported || !visible.length;
    $('question-count').textContent = `보낼 수 있는 질문 ${visible.length}개`;
    if (!visible.length) $('question-disclosure').open = false;
    const list = $('question-options');
    const focused = list.contains(document.activeElement) ? document.activeElement.id : '';
    const scrollTop = list.scrollTop;
    const cards = visible.map(draft => {
      const {id, revision_id} = draft;
      const checkbox = el('input', {
        id: 'pick-' + id, type: 'radio', name: 'question-pick', checked: selected.has(id),
        disabled: !selectable(draft) || batchSending,
        'aria-label': '교수자에게 보낼 질문 선택: ' + draft.text,
        onchange: event => {
          if (!event.target.checked) return;
          selected.clear();               // one question only
          selected.set(id, revision_id);
          $('question-batch-status').textContent = '';
          updateBatchButton();
        },
      });
      return el('div', {class: 'question-option'},
        el('label', {class: 'row'}, checkbox, el('span', {text: draft.text})));
    });
    list.replaceChildren(...cards);
    list.scrollTop = scrollTop;
    if (focused) $(focused)?.focus({preventScroll: true});
    updateBatchButton();
  }

  function editDraft(draft = null) {
    if (st.sending || batchSending || !openForQuestions()) return;
    if (draft && selected.size > 1) {
      $('question-batch-status').textContent = EDIT_MULTIPLE_WARNING;
      return false;
    }
    $('question-batch-status').textContent = '';
    st.current = draft ? {...draft} : null;
    questionAnchor = null;
    const input = $('q-input');
    input.value = draft?.text || '';
    input.placeholder = '궁금한 점을 질문으로 써 보세요';
    input.style.height = '';
    updateComposer();
    paintDrafts();
    input.focus();
    return true;
  }

  function scheduleDraftPoll() {
    clearTimeout(draftPoll);
    if (token && openForQuestions() && [...drafts.values()].some(({id, suitability, revision_id}) =>
      suitability?.status === 'pending' && suitability.primary_reason !== 'check_unavailable' &&
      (!revision_id?.startsWith('legacy-') || requestedLegacyChecks.has(id)))) {
      draftPoll = setTimeout(refreshDrafts, 3000);
    }
  }

  async function refreshDrafts() {
    const access = token;
    const read = ++draftRead;
    try {
      const data = await api(`/v1/sessions/${st.session.id}/mine`);
      if (token !== access || read !== draftRead || !data.suitability?.policy_version) return;
      batchSupported = true;
      const unsent = data.items.filter(draft => !draft.submitted).reverse();
      for (const draft of unsent) {
        const previous = drafts.get(draft.id);
        if (previous?.revision_id === draft.revision_id && previous.suitability?.status === 'pending' &&
            (draft.suitability?.status !== 'pending' ||
             previous.suitability.primary_reason !== draft.suitability.primary_reason)) {
          showDraftOutcome(draft);
        } else if (!previous && draft.suitability?.status === 'pending' &&
                   (draft.revision_id?.startsWith('legacy-') ||
                    draft.suitability.primary_reason === 'check_unavailable')) {
          showDraftRetry(draft);
        }
      }
      drafts.clear();
      for (const draft of unsent) if (draft.suitability?.status !== 'needs_revision') drafts.set(draft.id, draft);
      st.sentCount = data.items.length - unsent.length;
      updateComposer();
      paintDrafts();
    } catch (_) { /* Keep local drafts on a transient read failure. */ }
    finally { if (token === access && read === draftRead) scheduleDraftPoll(); }
  }

  function showDraftRetry(draft) {
    hideThinking(draft.id);
    coachMsg(el('span', {text: '질문 적합성을 다시 확인해 주세요.'}),
      el('button', {class: 'btn sm', type: 'button', text: '다시 확인', onclick: event => {
        const latest = drafts.get(draft.id);
        if (latest?.revision_id !== draft.revision_id || latest.suitability?.status !== 'pending') return;
        const button = event.currentTarget;
        button.disabled = true;
        retryDraft(latest).finally(() => { button.disabled = false; });
      }}));
  }

  function showDraftOutcome(draft) {
    if (draft.suitability?.status !== 'pending') hideThinking(draft.id);
    if (draft.suitability?.status === 'needs_revision') {
      coachMsg(el('span', {class: 'question-rejection'},
        el('span', {class: 'question-rejection-icon', 'aria-hidden': 'true', text: '!'}),
        el('span', {text: REJECTION_MESSAGE})));
    } else if (draft.suitability?.status === 'eligible') {
      renderCoaching(draft.coaching, draft);
    } else if (draft.suitability?.primary_reason === 'check_unavailable') {
      showDraftRetry(draft);
    }
  }

  async function retryDraft(draft) {
    const access = token;
    const {id, revision_id} = draft;
    if (checking.has(id) || !openForQuestions()) return;
    checking.add(id);
    if (revision_id.startsWith('legacy-')) requestedLegacyChecks.add(id);
    paintDrafts();
    try {
      await api(`/v1/session-questions/${id}/suitability/check`, {method: 'POST', body: {revision_id}});
    } catch (err) {
      if (token === access) {
        requestedLegacyChecks.delete(id);
        coachMsg(el('span', {text: err.message}));
      }
    } finally {
      if (token === access) {
        checking.delete(id);
        paintDrafts();
        await refreshDrafts();
      }
    }
  }

  // Opening the send box by hand glides the page to the box's bottom (the send button),
  // kept clear of the sticky composer. Programmatic opens do not move the page.
  let disclosureByUser = false;
  $('question-summary').addEventListener('click', () => { disclosureByUser = true; });
  $('question-disclosure').addEventListener('toggle', event => {
    const opened = event.currentTarget.open && disclosureByUser;
    disclosureByUser = false;
    if (!opened) return;
    const box = $('question-selection');
    const composer = $('composer') && $('composer').parentElement;
    box.style.scrollMarginBottom = ((composer ? composer.offsetHeight : 0) + 12) + 'px';
    const still = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    requestAnimationFrame(() => box.scrollIntoView({block: 'end', behavior: still ? 'auto' : 'smooth'}));
  });
  $('question-new').addEventListener('click', () => editDraft());
  $('question-edit').addEventListener('click', () => {
    const draft = drafts.get(selected.keys().next().value);
    if (draft) editDraft(draft);
    else $('question-batch-status').textContent = '다듬을 질문 하나를 선택해 주세요.';
  });
  $('question-batch-send').addEventListener('click', async () => {
    if ($('question-batch-send').disabled) return;
    const access = token;
    const items = [...drafts.keys()].filter(id => selected.has(id))
      .map(question_id => ({question_id, revision_id: selected.get(question_id)}));
    if (items.some(({question_id}) => question_id === st.current?.id &&
      $('q-input').value.trim() && $('q-input').value.trim() !== st.current.text)) {
      $('question-batch-status').textContent = '수정 중인 질문을 먼저 채팅창에 보내 다시 확인해 주세요.';
      return;
    }
    if (!pendingBatch || JSON.stringify(pendingBatch.items) !== JSON.stringify(items)) {
      pendingBatch = {request_id: crypto.randomUUID(), items};
    }
    batchSending = true;
    draftRead++;
    clearTimeout(draftPoll);
    updateComposer();
    paintDrafts();
    try {
      const data = await api(`/v1/sessions/${st.session.id}/questions/submit-batch`, {method: 'POST', body: pendingBatch});
      if (token !== access) return;
      draftRead++;
      $('question-batch-status').textContent = '';
      pendingBatch = null;
      for (const item of data.submitted) {
        selected.delete(item.question_id);
        drafts.delete(item.question_id);
        if (st.current?.id === item.question_id) st.current = null;
      }
      st.sentCount += data.submitted.length;
      const last = data.submitted[data.submitted.length - 1];
      coachMsg(el('span', {text: '선택한 질문을 교수자에게 보냈어요. 이번 수업에서는 더 보낼 수 없어요. '},
        last ? el('button', {class: 'btn sm', type: 'button', text: '내 질문 전체 분석 보기',
          onclick: () => showDashboard()}) : null));
    } catch (err) {
      if (token !== access) return;
      if (err.status === 409) {
        pendingBatch = null;
        selected.clear();
        await refreshDrafts();
      }
      if (err.status === 423) await pollStatus();
      $('question-batch-status').textContent = err.status === 409
        ? '질문 상태가 바뀌었어요. 다시 확인하고 선택해 주세요.' : err.message;
    } finally {
      if (token === access) {
        batchSending = false;
        updateComposer();
        paintDrafts();
        scheduleDraftPoll();
      }
    }
  });

  /* ---------- 입장 ---------- */
  $('code').addEventListener('input', (e) => {
    e.target.value = e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 6);
    setError($('join-error'), null);
  });

  /* ---------- 학교 Google 로그인 (선택) ---------- */
  // Optional: a Google student joins as the same account; questions stay anonymous on every screen.
  const authApi = client(() => null);
  const google = window.QU.createGoogleLogin({ api: authApi });
  let joinTicket = null;
  const show = (node, on) => { node.hidden = !on; };

  function paintGoogle() {
    const signedIn = !!joinTicket;
    show($('google-start'), !signedIn);
    show($('google-divider'), !signedIn);
    show($('google-privacy'), !signedIn);
    show($('google-cancel'), signedIn || !$('google-role').hidden);
    $('join-mode').textContent = signedIn
      ? `학교 계정(${google.email()})으로 참여해요. 질문을 보내면 이름과 학교 이메일이 교수자에게 함께 전달돼요(다른 학생에게는 보이지 않아요).`
      : '로그인 없이 익명으로 참여합니다. 다른 학생에게는 내 이름이 보이지 않아요.';
  }

  function finishGoogle(result) {
    if (!result) return;
    if (result.needsRole) {
      $('google-role-email').textContent = google.roleIntro(result);
      show($('google-role'), true);
      paintGoogle();
      return;
    }
    show($('google-role'), false);
    if (result.role === 'faculty') return google.goTo('teacher.html', 'faculty');
    joinTicket = result.join_ticket;
    google.clearReturnParams();
    paintGoogle();
    $('code').focus();
  }

  async function runGoogle(task) {
    setError($('join-error'), null);
    const button = $('google-start');
    button.disabled = true;
    try { finishGoogle(await task()); } catch (err) { setError($('join-error'), err); } finally { button.disabled = false; }
  }

  $('google-start').addEventListener('click', () => runGoogle(async () => {
    if (await google.session()) return google.exchange();
    await google.start();
    return null;
  }));
  $('google-role').addEventListener('click', (event) => {
    const card = event.target.closest('[data-role]');
    if (card) runGoogle(() => google.exchange(card.dataset.role));
  });
  $('google-cancel').addEventListener('click', async () => {
    joinTicket = null;
    show($('google-role'), false);
    await google.signOut();
    paintGoogle();
  });
  if (google.returning()) runGoogle(() => google.exchange());

  async function join(code) {
    const btn = $('join-btn');
    btn.disabled = true; btn.textContent = '입장 중…';
    try {
      // With a Google join ticket the student joins as that account; without one, anonymously.
      const joinApi = joinTicket ? client(() => joinTicket) : api;
      const res = await joinApi('/v1/join', { method: 'POST', body: { code } });
      token = res.access_token;
      fresh.schedule();
      st.session = res.session;
      saved.write(joinTicket ? null : { token, session: res.session.id });
      history.replaceState(null, '', location.pathname + (new URLSearchParams(location.search).get('api') ? `?api=${encodeURIComponent(new URLSearchParams(location.search).get('api'))}` : ''));
      startCoach(res.initial_live);
    } catch (err) {
      const msg = err.status === 404 ? '열려 있는 수업을 찾지 못했어요. 코드를 다시 확인해 주세요.'
        : err.status === 423 ? '교수자가 잠시 질문 받기를 멈췄어요. 조금 뒤 다시 입장해 주세요.'
          : err.status === 401 && joinTicket ? '학교 계정 로그인이 만료됐어요. 다시 로그인하거나 익명으로 참여해 주세요.' : err;
      if (err.status === 401 && joinTicket) { joinTicket = null; paintGoogle(); }
      setError($('join-error'), msg);
    } finally {
      btn.disabled = false; btn.textContent = '입장하기';
    }
  }

  $('join-form').addEventListener('submit', (e) => {
    e.preventDefault();
    const code = $('code').value.trim();
    if (!/^[A-Z0-9]{6}$/.test(code)) return setError($('join-error'), '6자리 코드를 입력해 주세요.');
    join(code);
  });

  /* ---------- 질문 코치 ---------- */
  function startCoach(initial) {
    showScreen('coach');
    mountRide();
    $('course-title').textContent = st.session.course_title || '오늘 수업';
    batchSupported = batchSending = st.sending = false;
    pendingBatch = pendingAsk = null;
    drafts.clear();
    selected.clear();
    checking.clear();
    requestedLegacyChecks.clear();
    $('question-batch-status').textContent = '';
    $('question-disclosure').open = false;
    paintDrafts();
    resetThread();
    refreshDrafts();
    applyChat(chatOpen());
    applyStatus(st.session.status);
    stopPoll();
    browse.live = initial?.slide?.page || null;
    browse.liveVersion = initial?.slide?.version || null;
    browse.page = null;
    tabs.current = 'live';
    showTabs();
    browse.total = initial?.slide?.total || 0;
    syncBrowseControls();
    liveView = window.QU.createLiveView({
      api, session: st.session.id, panel: $('student-slide'), initial,
      askable: false,
      onState: ({status, chat_open: open, slide}) => {
        if (slide?.page) {
          const moved = browse.live != null && (slide.page !== browse.live || slide.version !== browse.liveVersion);
          browse.live = slide.page;
          if (slide.total) browse.total = slide.total;
          browse.liveVersion = slide.version || browse.liveVersion;
          syncBrowseControls();
          if (moved && tabs.current === 'ask') { $('tab-live-dot').hidden = false; browse.unseen = true; }
        }
        if (typeof open === 'boolean' && open !== chatOpen()) applyChat(open);
        if (status && status !== st.session.status) applyStatus(status);
      },
    });
  }

  // Attach a page (and optionally a selected passage) to the next question, then jump to the chat.
  function askAbout(page, anchor) {
    if (!chatOpen()) return '교수자가 질문 채팅을 열면 이 부분으로 질문할 수 있어요.';
    if (st.current || st.sending) return '지금 작성 중인 질문을 먼저 마무리해 주세요.';
    questionAnchor = {page, anchor};
    const input = $('q-input');
    input.placeholder = anchor?.quote ? '“' + anchor.quote + '”에 관해 질문하세요' : page + '쪽에 관해 질문하세요';
    requestAnimationFrame(() => {
      const coach = $('screen-coach');
      if (coach.hidden) return;
      if (matchMedia('(pointer: fine)').matches) input.focus({preventScroll: true});
      coach.scrollIntoView({behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth', block: 'start'});
    });
    return true;
  }

  function resetThread() {
    st.current = null;
    st.thread = null;
    questionAnchor = null;
    $('q-input').placeholder = '궁금한 점을 적어 보세요';
    $('thread').replaceChildren();
    coachMsg(el('span', { text: '오늘 수업에서 궁금한 점을 질문으로 써 보세요. 먼저 내 생각대로 쓰면, 질문이 한 마디씩 자라도록 도와 드릴게요.' }));
    $('q-input').value = '';
    $('paste-status').textContent = '';
    $('q-input').placeholder = '궁금한 점을 질문으로 써 보세요';
    updateComposer();
    $('q-input').focus();
  }

  function updateComposer() {
    const v = $('q-input').value.trim();
    const open = openForQuestions();
    $('q-input').disabled = !open;
    $('send').disabled = !open || st.sending || batchSending || !v;
    $('hint').textContent = st.current ? '고친 질문을 보내면 다시 코칭해 드려요' : '다른 학생에게는 내 이름이 보이지 않아요';
    $('send-now').hidden = !st.current || !open || batchSupported;
    updateBatchButton();
    // 수업 중에는 질문을 하나라도 보낸 뒤에, 수업이 끝나면 보낸 게 없어도 모두에게 보입니다.
    $('to-mine').hidden = st.sentCount === 0 && !(st.session && st.session.status === 'CLOSED');
  }
  // 질문 도움(qu-help.js): 없어도 질문은 그대로 쓸 수 있다.
  st.help = window.QU.questionHelp && $('question-help') ? window.QU.questionHelp.mount($('question-help'), $('q-input')) : null;
  function blockQuestionPaste(event) {
    event.preventDefault();
    $('paste-status').textContent = '붙여넣기는 사용할 수 없어요. 질문을 직접 입력해 주세요.';
  }

  $('q-input').addEventListener('paste', blockQuestionPaste);
  $('q-input').addEventListener('beforeinput', event => {
    if (event.cancelable && event.inputType === 'insertFromPaste') blockQuestionPaste(event);
  });
  $('q-input').addEventListener('input', () => {
    const t = $('q-input');
    $('paste-status').textContent = '';
    t.style.height = 'auto'; t.style.height = Math.min(t.scrollHeight, 140) + 'px';
    updateComposer();
  });
  $('q-input').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); $('composer').requestSubmit(); }
  });

  $('composer').addEventListener('submit', async (e) => {
    e.preventDefault();
    const text = $('q-input').value.trim();
    if ($('send').disabled) { retryText = null; return; }
    if (st.help && st.help.unfilled()) { $('paste-status').textContent = '빈칸을 내 말로 채운 뒤 보내 주세요.'; return; }
    if (st.current && batchSupported && selected.size > 1) {
      $('question-disclosure').open = true;
      $('question-batch-status').textContent = EDIT_MULTIPLE_WARNING;
      return;
    }
    const access = token;
    const retried = retryText !== null && retryText === text;
    retryText = null;
    st.sending = true; updateComposer(); paintDrafts();
    if (!retried) meMsg(text);
    if (st.help) st.help.sent();
    $('q-input').value = ''; $('q-input').style.height = '';
    showThinking();
    try {
      const body = {question: text, slide_page: questionAnchor?.page ?? liveView?.page(), anchor: questionAnchor?.anchor};
      // A message right after the coach's question, with no new passage picked, continues that conversation:
      // the server reads the earlier turns from its own records (only the id is sent).
      if (!st.current && st.thread && !questionAnchor) body.follows = st.thread;
      if (!st.current && (!pendingAsk || pendingAsk.content !== JSON.stringify(body))) {
        pendingAsk = {content: JSON.stringify(body), requestId: crypto.randomUUID()};
      }
      const res = st.current
        ? await api(`/v1/session-questions/${st.current.id}/revisions`, { method: 'POST', body: { text }, timeout: ASK_WAIT_MS })
        : await api(`/v1/sessions/${st.session.id}/questions`, { method: 'POST',
          body: {...body, request_id: pendingAsk.requestId}, timeout: ASK_WAIT_MS });
      if (token !== access) { hideThinking(); return; }
      pendingAsk = null;
      st.thread = null;
      if (!st.current) st.current = { id: res.id, original: text };
      st.current.text = text;
      if (res.revision_id && res.starter && res.coaching) {
        // A starter (a definition, an unclear target, "이해가 안 돼요"): coach it and keep the
        // thread on this question, so the next send rewrites it instead of starting over.
        // It reaches the question list only after it becomes a question the board accepts.
        draftRead++;
        batchSupported = true;
        drafts.delete(st.current.id);
        hideThinking();
        renderCoaching(res.coaching, null);
        scheduleDraftPoll();
      } else if (res.revision_id) {
        draftRead++;
        batchSupported = true;
        const draft = {...st.current, revision_id: res.revision_id, suitability: res.suitability, coaching: res.coaching};
        st.current = null;
        if (draft.suitability?.status !== 'needs_revision') st.thread = draft.id;   // the next message may answer the coach
        questionAnchor = null;
        $('q-input').placeholder = '궁금한 점을 질문으로 써 보세요';
        if (draft.suitability?.status === 'needs_revision') drafts.delete(draft.id);
        else drafts.set(draft.id, draft);
        $('question-batch-status').textContent = '';
        // The coaching appears once the suitability check finishes; keep the indicator until then.
        if (draft.suitability?.status === 'pending' && draft.suitability.primary_reason !== 'check_unavailable') {
          if (thinkingNode) thinkingNode.draftId = draft.id;
        } else {
          hideThinking();
        }
        showDraftOutcome(draft);
        scheduleDraftPoll();
      } else {
        hideThinking();
        renderCoaching(res.coaching, null);
      }
    } catch (err) {
      hideThinking();
      if (token !== access) return;
      if (err.status === 423) { await pollStatus(); }
      if (isOutage(err)) showOutage(undefined, text);
      else coachMsg(el('span', { text: err.status === 423 ? '지금은 질문을 받지 않는 중이에요. 교수자가 다시 열면 이어서 보낼 수 있어요.'
        : err.status === 409 ? '이미 교수자에게 보낸 질문이에요. 새 질문을 써 주세요.' : `${err.message} 다시 보내 볼까요?` }));
      if (err.status === 423 && err.detail === 'CHAT_LOCKED') applyChat(false);
      if (err.status === 409) { st.current = null; st.thread = null; }
      if (err.status !== 409) $('q-input').value = text;
    } finally {
      if (token === access) { st.sending = false; updateComposer(); paintDrafts(); }
    }
  });

  const NO_MODEL_TEXT = '이번에는 질문을 살펴보지 못했어요. 교수자에게 보낼 질문을 골라 보내 주세요.';
  // A response is either a ride event (reply, advance, stall, failure) or, for a class without a model, a
  // plain status bubble. Old level/frame/plant responses are no longer drawn.
  function renderCoaching(c, draft) {
    if (c && c.status === 'no_model') {   // V8: no model means no judgment, so no stage and no distance
      hideRide();
      statusBubble(rideCopy()?.noModel || NO_MODEL_TEXT);
      return;
    }
    if (c && (c.status === 'judge_failed' || c.status === 'reply_failed' || (c.reply && typeof c.reply === 'object'))) return renderRide(c, draft);
    statusBubble(rideCopy()?.noModel || NO_MODEL_TEXT);
  }

  $('send-now').addEventListener('click', submitCurrent);

  async function submitCurrent() {
    if (!st.current || batchSupported) return;
    try {
      const res = await api(`/v1/session-questions/${st.current.id}/submit`, { method: 'POST' });
      st.sentCount += 1;
      showSent(res);
    } catch (err) {
      coachMsg(el('span', { text: err.status === 423 ? '수업이 끝나 보낼 수 없어요.' : err.message }));
    }
  }

  /* ---------- 제출 완료 ---------- */
  function showSent(res) {
    showScreen('sent');
    const card = $('sent-card');
    card.replaceChildren(...[
      el('b', { text: res.text }),
      res.original && res.original !== res.text ? el('span', { class: 'muted', text: `처음 질문: ${res.original}` }) : null].filter(Boolean));
    $('sent-dashboard').textContent = '내 질문 전체 분석 보기';
    $('ask-another').disabled = !openForQuestions();
  }
  $('ask-another').addEventListener('click', () => { showScreen('coach'); resetThread(); });
  $('sent-dashboard').addEventListener('click', () => showDashboard());

  /* ---------- 내 질문 전체 분석 (내 질문 목록 화면 없이 바로 대시보드) ---------- */
  // Every question this student sent in this class (once the class has ended, also those that could no longer be
  // sent) is walked as one ride by GET /v1/sessions/{id}/dashboard/me/overview and drawn on one page.
  let dashboardRead = 0;
  async function showDashboard() {
    showScreen('dashboard');
    const read = ++dashboardRead;
    const view = $('dashboard-view');
    $('dashboard-capture').disabled = true;   // nothing to save until the analysis is drawn
    captureNote('');
    view.replaceChildren(el('div', { class: 'progress indeterminate' }, el('span')));
    try {
      const data = await api(`/v1/sessions/${st.session.id}/dashboard/me/overview`);
      if (read !== dashboardRead) return;
      st.session = Object.assign(st.session, data.session);
      const closed = st.session.status === 'CLOSED';
      // A school-account student rates the class first; the analysis opens after the rating is sent.
      if (closed && await ratingRequired(read)) return;
      if (read !== dashboardRead) return;
      $('dashboard-closed').hidden = !closed;
      $('dashboard-back').hidden = closed;
      $('dashboard-rejoin').hidden = !closed;
      window.QU.dashboard.renderOverview(view, data, { course: st.session.course_title || '' });
      $('dashboard-capture').disabled = false;
    } catch (err) {
      if (read !== dashboardRead) return;
      view.replaceChildren(el('p', { class: 'error', text: err.message }));
    }
  }
  /* 화면 저장: the whole analysis page as one PNG, made and kept on this device only (nothing is sent anywhere). */
  let captureTimer = 0;
  function captureNote(text, isError) {
    const note = $('dashboard-capture-note');
    note.textContent = text || '';
    note.classList.toggle('is-error', !!isError);
    clearTimeout(captureTimer);
    if (text) captureTimer = setTimeout(() => { note.textContent = ''; note.classList.remove('is-error'); }, 6000);
  }
  let capturing = false;
  $('dashboard-capture').addEventListener('click', async () => {
    if (capturing || !window.QU.capture) return;
    capturing = true;
    const btn = $('dashboard-capture');
    btn.disabled = true; btn.setAttribute('aria-busy', 'true');
    captureNote('이미지로 만드는 중이에요…');
    try {
      const done = await window.QU.capture.save($('dashboard-view'));
      captureNote(done.how === 'cancel' ? '' : done.how === 'share' ? '공유 창에서 이미지를 저장하거나 보낼 수 있어요.' : '이미지를 내려받았어요. 이 기기에만 저장돼요.');
    } catch (err) {
      captureNote('이 브라우저에서는 이미지를 만들지 못했어요. 화면 캡처 기능을 이용해 주세요.', true);
    } finally {
      capturing = false; btn.removeAttribute('aria-busy');
      btn.disabled = false;
    }
  });

  /* ---------- 수업 평가 (수업이 끝난 뒤, 학교 계정 학생) ---------- */
  const STAR_WORDS = ['', '많이 아쉬웠어요', '조금 아쉬웠어요', '보통이에요', '좋았어요', '아주 좋았어요'];
  const feedback = { rating: 0, sending: false };

  function paintStars() {
    for (const star of $('fb-stars').children) {
      const n = Number(star.dataset.n);
      star.classList.toggle('on', n <= feedback.rating);
      star.setAttribute('aria-checked', String(n === feedback.rating));
    }
    $('fb-label').textContent = feedback.rating ? `${feedback.rating}점 · ${STAR_WORDS[feedback.rating]}` : '별을 눌러 점수를 골라 주세요';
    $('fb-send').disabled = !feedback.rating || feedback.sending;
  }

  function buildStars() {
    $('fb-stars').replaceChildren(...[1, 2, 3, 4, 5].map((n) => el('button', {
      class: 'fb-star', type: 'button', role: 'radio', 'data-n': String(n), 'aria-checked': 'false',
      'aria-label': `${n}점`, text: '★',
      onclick: () => { feedback.rating = n; setError($('fb-error'), null); paintStars(); },
    })));
  }

  // Asks the server where this student stands. Returns true when the rating screen took over.
  // If the check itself fails the analysis is shown anyway: the gate never blocks the student's own work.
  async function ratingRequired(read) {
    let state;
    try { state = await api(`/v1/sessions/${st.session.id}/feedback/me`); } catch { return false; }
    if (read !== dashboardRead || !state.required) return false;
    feedback.rating = 0; feedback.sending = false;
    $('fb-comment').value = '';
    $('fb-count').textContent = '0 / 500';
    setError($('fb-error'), null);
    buildStars();
    paintStars();
    showScreen('feedback');
    return true;
  }

  $('fb-comment').addEventListener('input', () => {
    $('fb-count').textContent = `${$('fb-comment').value.length} / 500`;
  });
  $('feedback-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    if (!feedback.rating || feedback.sending) return;
    feedback.sending = true; paintStars();
    setError($('fb-error'), null);
    try {
      await api(`/v1/sessions/${st.session.id}/feedback`, { method: 'POST', body: { rating: feedback.rating, comment: $('fb-comment').value.trim() || null } });
      feedback.sending = false;
      showDashboard();
    } catch (err) {
      feedback.sending = false; paintStars();
      setError($('fb-error'), `보내지 못했어요. 다시 눌러 주세요. (${err.message})`);
    }
  });
  $('dashboard-back').addEventListener('click', () => {
    showScreen('coach'); showTabs(); updateComposer();
  });
  $('to-mine').addEventListener('click', () => showDashboard());

  /* ---------- 교안 넘겨보기 (모든 쪽, 교수자 허용 없이) ---------- */
  const browse = { total: 0, page: null, live: null, liveVersion: null, open: false, request: 0, unseen: false, frame: null };

  // Every page of the lesson opens, whatever the teacher is showing; the live slide's total says how many.
  const browsable = () => Array.from({ length: browse.total }, (_, i) => i + 1);

  function syncBrowseControls() {
    const list = browsable();
    const select = $('browse-select');
    select.replaceChildren(...list.map(p => el('option', { value: String(p), text: p === browse.live ? `${p}쪽 · 지금 공유 중` : `${p}쪽` })));
    if (browse.page != null) select.value = String(browse.page);
    const index = list.indexOf(browse.page);
    $('browse-prev').disabled = index <= 0;
    $('browse-next').disabled = index < 0 || index >= list.length - 1;
    $('browse-live').hidden = browse.live == null || browse.live === browse.page;
  }

  async function showBrowsePage(page) {
    if (page == null) { $('browse-status').textContent = '아직 열람할 수 있는 쪽이 없어요. 교수자가 교안을 공유하면 여기서 볼 수 있어요.'; return; }
    browse.page = page;
    syncBrowseControls();
    const list = browsable();
    const request = ++browse.request;
    const view = $('browse-view');
    browse.frame = null;
    $('browse-ask').disabled = true;
    $('browse-status').textContent = `${page}쪽을 불러오는 중…`;
    try {
      const url = page === browse.live && browse.liveVersion != null
        ? `/v1/sessions/${st.session.id}/live/page/${encodeURIComponent(browse.liveVersion)}?page=${page}`
        : `/v1/sessions/${st.session.id}/browse/${page}`;
      const bytes = await api(url, { raw: true }).then(r => r.arrayBuffer());
      if (request !== browse.request) return;
      const width = Math.max(240, view.clientWidth - 24);
      const frame = await window.QU.renderPdfSelectable(bytes, width, Math.max(320, innerHeight * 0.8), `${page}쪽 교안`);
      if (request !== browse.request) return;
      frame.addEventListener('contextmenu', e => e.preventDefault());
      view.replaceChildren(frame);
      browse.frame = frame;
      $('browse-ask').disabled = false;
      updateBrowsePick();
      $('browse-status').textContent = `${page}쪽 · ${list.indexOf(page) + 1} / ${list.length}`;
    } catch (err) {
      if (request !== browse.request) return;
      view.replaceChildren();
      $('browse-status').textContent = err.status === 404 ? '없는 쪽이에요.'
        : err.status === 409 ? '이 쪽은 더 이상 열람할 수 없어요.' : '교안을 불러오지 못했어요. 잠시 뒤 다시 시도해 주세요.';
    }
  }

  function stepBrowse(delta) {
    const list = browsable();
    const next = list[list.indexOf(browse.page) + delta];
    if (next != null) showBrowsePage(next);
  }

  function updateBrowsePick() {
    const picked = browse.frame ? window.QU.selectionAnchor(browse.frame) : null;
    const note = $('browse-pick');
    note.replaceChildren();
    if (picked) note.append(el('span', { 'data-copy-protected': true, text: '선택: “' + picked.quote.slice(0, 80) + '”' }));
    else note.textContent = '글자를 고르지 않으면 이 쪽 전체에 관해 질문해요.';
    return picked;
  }
  document.addEventListener('selectionchange', () => { if (tabs.current === 'ask' && browse.frame) updateBrowsePick(); });

  $('browse-ask').addEventListener('click', () => {
    if (browse.page == null || !browse.frame) return;
    const picked = window.QU.selectionAnchor(browse.frame);
    const result = askAbout(browse.page, picked || undefined);
    if (typeof result === 'string') $('browse-status').textContent = result;
    else window.getSelection()?.removeAllRanges();
  });
  $('browse-prev').addEventListener('click', () => stepBrowse(-1));
  $('browse-next').addEventListener('click', () => stepBrowse(1));
  $('browse-live').addEventListener('click', () => showBrowsePage(browse.live));
  $('browse-select').addEventListener('change', e => showBrowsePage(Number(e.target.value)));
  $('student-browse').addEventListener('keydown', e => {
    if (e.target.closest('select')) return;
    if (e.key === 'ArrowLeft') { e.preventDefault(); stepBrowse(-1); }
    if (e.key === 'ArrowRight') { e.preventDefault(); stepBrowse(1); }
  });

  /* ---------- 수업 상태 ---------- */
  function applyChat(open) {
    const wasOpen = chatOpen();
    st.session.chat_open = open;
    const coach = $('screen-coach');
    coach.classList.toggle('is-chat-locked', !open);
    $('chat-lock').hidden = open || st.session.status === 'CLOSED';
    updateComposer();
    paintDrafts();
    if (open && !wasOpen && !coach.hidden && matchMedia('(pointer: fine)').matches) $('q-input').focus({preventScroll: true});
  }

  function applyStatus(status) {
    st.session.status = status;
    const banner = $('status-banner');
    banner.hidden = status === 'OPEN';
    banner.textContent = status === 'PAUSED' ? '교수자가 잠시 질문 받기를 멈췄어요. 다시 열리면 보낼 수 있어요.'
      : status === 'CLOSED' ? '수업이 끝났어요. 보낸 질문은 “내 질문 분석”에서 볼 수 있어요.' : '';
    updateComposer();
    paintDrafts();
    scheduleDraftPoll();
    $('dashboard-back').hidden = status === 'CLOSED';   // nothing more to write once the class has ended
    if (status === 'CLOSED') {
      stopPoll();
      // The dashboard also refreshes: questions that could no longer be sent now belong in it.
      if (!$('screen-coach').hidden || !$('screen-sent').hidden || !$('screen-dashboard').hidden) showDashboard();
    }
  }

  async function pollStatus() {
    if (!st.session || !token) return;
    try {
      const s = await api(`/v1/sessions/${st.session.id}`);
      if (s.chat_open !== chatOpen()) applyChat(s.chat_open === true);
      if (s.status !== st.session.status) applyStatus(s.status);
    } catch (_) { /* transient; next tick retries */ }
  }

  /* ---------- 시작 ---------- */
  showScreen('join');
  const preset = (new URLSearchParams(location.search).get('code') || '').toUpperCase().replace(/[^A-Z0-9]/g, '');

  // Same tab, same class, token still valid: go back in as the same student.
  async function resume() {
    const kept = saved.read();
    if (!kept?.token || !kept.session) return false;
    token = kept.token;
    try {
      const data = await api(`/v1/sessions/${encodeURIComponent(kept.session)}/mine`);
      st.session = data.session;
      fresh.schedule();
      if (st.session.status === 'CLOSED') showDashboard(); else startCoach(undefined);
      return true;
    } catch {
      token = null;
      saved.write(null);
      return false;
    }
  }

  (async () => {
    if (preset.length !== 6 && await resume()) return;
    if (preset.length === 6) { $('code').value = preset; join(preset); } else { $('code').focus(); }
  })();
})();
