/* Question-up · 교수자 흐름
   체험 시작 → 내 수업 → 교안 올리기 → 검토·승인 → 수업 중 보드 → 화면에 띄우기 → 수업 대시보드(수업 중·종료 뒤)
   토큰은 메모리에만 둡니다. 새로고침하면 현재 체험 수업 관리 세션이 종료됩니다. */
(() => {
  'use strict';
  const { el, client, LEVEL, levelText, relTime, liveMark, liveTimingEnabled } = window.QU;
  const $ = (id) => document.getElementById(id);

  const MAX_APPROVAL_ITEMS = 1000;
  let token = null;
  const state = {
    courses: [],          // [{...course, materials, openSession}]
    upload: null,         // {courseId, file, uploadId, timer}
    prepare: null,        // {course, material, candidates, approved}
    live: null,           // {session, level, items, seen, timer}
    tick: null,
    dash: null,           // {id, session, tab, num, sort, order, curve, analysis, feedback, list, detail, key}
    dashTimer: null,
  };

  // A 401 usually means the sign-in expired mid-class. Recover without leaving the
  // current screen when possible (a Google sign-in renews silently); otherwise sign in again.
  let authKind = null;
  let recovering = null;
  function signedIn(value, kind) {
    token = value;
    if (kind) authKind = kind;
    fresh.schedule();
  }
  function lostAuth() {
    recovering ??= (async () => {
      if (authKind === 'google') {
        try {
          await google.session();
          const result = await google.exchange('faculty');
          if (result?.role === 'faculty' && result.access_token) { signedIn(result.access_token); return; }
        } catch (_) { /* fall through to sign-in */ }
      }
      token = null;
      fresh.stop();
      go('login');
    })().finally(() => { recovering = null; });
  }
  const api = client(() => token, lostAuth);
  const fresh = window.QU.keepTokenFresh({ getToken: () => token, setToken: (value) => { token = value; }, onLost: lostAuth });
  // Sign-in exchange: no token and no 401 redirect (a failed exchange must not re-enter the login screen).
  const authApi = client(() => null);
  // Unit learning objective step, shown after evidence approval and right before the class opens.
  const objectiveRules = window.QU.objectiveRules;
  const objectiveForm = window.QU.createObjectiveForm({ api, root: $('objective-form'), status: $('objective-status'),
    onState: paintObjectiveBar });

  /* ---------- helpers ---------- */
  function show(node, on = true) { node.hidden = !on; }
  function setError(node, err) {
    if (!err) { node.hidden = true; node.textContent = ''; return; }
    node.textContent = typeof err === 'string' ? err : err.message;
    node.hidden = false;
  }
  function globalError(err) { setError($('global-error'), err); }
  function busy(btn, on, label) {
    if (on) { btn.dataset.label = btn.textContent; btn.textContent = label || '처리 중…'; btn.disabled = true; }
    else { if (btn.dataset.label) btn.textContent = btn.dataset.label; btn.disabled = false; }
  }
  let liveView;
  let uploadedPdf;
  let openedSession;
  function stopTimers() {
    liveView?.stop();
    if (state.live && state.live.timer) clearInterval(state.live.timer);
    if (state.live && state.live.presenceTimer) clearInterval(state.live.presenceTimer);
    if (state.upload && state.upload.timer) clearTimeout(state.upload.timer);
    if (state.tick) clearInterval(state.tick);
    state.tick = null;
    if (state.dashTimer) clearInterval(state.dashTimer);
    state.dashTimer = null;
  }
  function coachingAllowed(course) {
    return course.policy !== 'PROHIBITED' && (course.policy === 'PERMITTED' || course.teacher_approved);
  }

  /* ---------- routing ---------- */
  function go(route) {
    const target = '#' + route;
    if (location.hash === target) render(); else location.hash = target;
  }

  function header({ crumb, step, live, paused, back }) {
    show($('crumb'), !!crumb); show($('crumb-sep'), !!crumb);
    $('crumb').textContent = crumb || '';
    show($('stepper'), !!step);
    if (step) {
      for (const s of $('stepper').querySelectorAll('[data-step]')) {
        const n = Number(s.dataset.step);
        s.className = n < step ? 'done' : n === step ? 'on' : '';
      }
    }
    show($('live-chip'), !!live); show($('paused-chip'), !!paused);
    show($('to-courses'), !!back);
  }

  function screen(name) {
    for (const s of document.querySelectorAll('[data-screen]')) s.hidden = s.id !== 'screen-' + name;
    show($('prepare-bar'), name === 'prepare');
    show($('objective-bar'), name === 'objective');
    show($('projector'), false);
    globalError(null);
    window.scrollTo(0, 0);
  }

  async function render() {
    stopTimers();
    const [name, a, b, c] = location.hash.replace(/^#/, '').split('/');
    if (!token && name !== 'login') { history.replaceState(null, '', '#login'); return renderLogin(); }
    try {
      switch (name) {
        case 'login': return renderLogin();
        case 'upload': return renderUpload(a);
        case 'objective': return await renderObjective(a, b);
        case 'prepare': return await renderPrepare(a, b);
        case 'live': return await renderLive(a);
        case 'dashboard': return await renderDashboard(a, b, c);
        case 'end': return go(`dashboard/${a}`);   // 예전 종료 화면 주소
        default: return await renderCourses();
      }
    } catch (err) {
      globalError(err);
    }
  }
  window.addEventListener('hashchange', render);

  /* ---------- 1 · 초대 코드 ---------- */
  async function renderLogin() {
    if (token) return go('courses');
    header({});
    screen('login');
    $('guest-start').focus();
    // Back from Google sign-in (or sent here by the student page): finish the exchange.
    if (await resumeGoogle()) go('courses');
  }

  $('guest-start').addEventListener('click', async () => {
    const button = $('guest-start');
    setError($('login-error'), null);
    busy(button, true, '준비 중…');
    try {
      const result = await api('/v1/faculty/guest', { method: 'POST', body: {} });
      signedIn(result.access_token, 'guest');
      go('upload');
    } catch (err) {
      setError($('login-error'), err.status === 429 ? '오늘 열 수 있는 체험 수업이 모두 사용됐습니다.' : err);
    } finally {
      busy(button, false);
    }
  });

  /* ---------- 학교 Google 로그인 (Neon Auth) ---------- */
  // First sign-in picks a role once; later sign-ins are classified from the database.
  const google = window.QU.createGoogleLogin({ api: authApi });

  async function finishGoogle(result) {
    if (!result) return false;
    if (result.needsRole) {
      $('google-role-email').textContent = google.roleIntro(result);
      show($('google-role'), true);
      $('google-role').querySelector('.role-card').focus();
      return false;
    }
    show($('google-role'), false);
    if (result.role === 'student') { google.goTo('student.html', 'student'); return false; }
    signedIn(result.access_token, 'google');
    google.clearReturnParams();
    return true;
  }

  async function resumeGoogle() {
    if (!google.returning()) return false;
    const button = $('google-start');
    busy(button, true, '로그인 확인 중…');
    try {
      return await finishGoogle(await google.exchange());
    } catch (err) {
      setError($('login-error'), err);
      return false;
    } finally { busy(button, false); }
  }

  $('google-start').addEventListener('click', async () => {
    const button = $('google-start');
    setError($('login-error'), null);
    busy(button, true, 'Google로 이동 중…');
    try {
      // A live Neon session signs in without leaving the page (for example after the 60-minute token expired).
      if (await google.session()) {
        if (await finishGoogle(await google.exchange())) return go('courses');
        return busy(button, false);
      }
      await google.start();
    } catch (err) {
      setError($('login-error'), err);
      busy(button, false);
    }
  });

  $('google-role').addEventListener('click', async (event) => {
    const card = event.target.closest('[data-role]');
    if (!card) return;
    setError($('login-error'), null);
    $('google-role').querySelectorAll('[data-role]').forEach((b) => { b.disabled = true; });
    try {
      if (await finishGoogle(await google.exchange(card.dataset.role))) go('courses');
    } catch (err) {
      setError($('login-error'), err);
    } finally {
      $('google-role').querySelectorAll('[data-role]').forEach((b) => { b.disabled = false; });
    }
  });

  $('google-cancel').addEventListener('click', async () => {
    show($('google-role'), false);
    await google.signOut();
    $('google-start').focus();
  });

  /* ---------- 3 · 내 수업 ---------- */
  async function loadCourses() {
    const { items } = await api('/v1/courses/mine');
    const mine = items.filter((c) => c.role === 'faculty');
    await Promise.all(mine.map(async (c) => {
      const [mats, sess] = await Promise.all([
        api(`/v1/courses/${c.id}/materials`).catch(() => ({ items: [] })),
        api(`/v1/courses/${c.id}/sessions`).catch(() => ({ items: [] })),
      ]);
      c.materials = mats.items;
      c.openSession = sess.items.find((s) => s.status !== 'CLOSED') || null;
      c.lastSession = sess.items[0] || null;
    }));
    state.courses = mine;
    return mine;
  }

  function courseAction(c) {
    if (c.openSession) {
      return { label: '수업 이어가기', cls: 'btn primary', href: `#live/${c.openSession.id}`,
        meta: c.openSession.status === 'PAUSED' ? '잠시 멈춤' : c.openSession.chat_open ? '질문 받는 중' : '채팅 잠김', chip: 'ok' };
    }
    const signed = c.materials.find((m) => m.status === 'FACULTY_SIGNED');
    const pending = c.materials.find((m) => m.status === 'PENDING_FACULTY_REVIEW');
    if (signed) return { label: '수업 시작', cls: 'btn primary', href: `#objective/${c.id}/${signed.id}`, meta: '승인 완료', chip: 'ok' };
    if (pending) return { label: '검토하기', cls: 'btn', href: `#prepare/${c.id}/${pending.id}`, meta: '검토 대기', chip: 'warn' };
    return { label: '교안 올리기', cls: 'btn', href: `#upload/${c.id}`, meta: '교안 없음', chip: '' };
  }

  async function renderCourses() {
    header({ crumb: '내 수업' });
    screen('courses');
    const list = $('course-list');
    list.replaceChildren(el('div', { class: 'item' }, el('div', { class: 'progress indeterminate grow' }, el('span'))));
    const courses = await loadCourses();
    if (!courses.length) {
      list.replaceChildren(el('div', { class: 'item' },
        el('div', { class: 'grow' }, el('div', { class: 'title', text: '아직 준비한 수업이 없어요' }),
          el('div', { class: 'meta', text: '“+ 새 수업 준비”로 교안을 올리면 시작할 수 있습니다.' }))));
      return;
    }
    list.replaceChildren(...courses.map((c) => {
      const act = courseAction(c);
      const mat = c.materials[0];
      const last = c.lastSession && c.lastSession.status === 'CLOSED'
        ? el('a', { class: 'btn ghost sm', href: `#dashboard/${c.lastSession.id}`, text: '지난 수업 결과' }) : null;
      return el('div', { class: 'item' },
        el('div', { class: 'grow' },
          el('div', { class: 'title', text: c.title }),
          el('div', { class: 'meta', text: mat ? `${mat.filename}${c.materials.length > 1 ? ` 외 ${c.materials.length - 1}개` : ''}` : '교안을 올려 주세요' })),
        el('span', { class: `chip ${act.chip}`, text: act.meta }),
        last,
        c.materials.length ? el('a', { class: 'btn ghost sm', href: `#upload/${c.id}`, text: '교안 추가' }) : null,
        el('a', { class: act.cls, href: act.href, text: act.label }),
        el('button', { class: 'btn ghost sm course-delete', type: 'button', 'data-course': c.id,
          'aria-label': `${c.title} 삭제`, text: '삭제' }));
    }));
  }

  // Two-step delete without a modal dialog: the first press asks, the second deletes.
  $('course-list').addEventListener('click', async (e) => {
    const btn = e.target.closest('button.course-delete');
    if (!btn) return;
    const course = state.courses.find((c) => c.id === btn.dataset.course);
    if (!course) return;
    if (btn.dataset.confirm !== '1') {
      btn.dataset.confirm = '1';
      btn.classList.remove('ghost'); btn.classList.add('danger');
      btn.textContent = course.openSession ? '진행 중인 수업도 종료돼요. 삭제할까요?' : '정말 삭제할까요?';
      setTimeout(() => {
        if (!btn.isConnected || btn.disabled) return;
        btn.dataset.confirm = ''; btn.textContent = '삭제';
        btn.classList.remove('danger'); btn.classList.add('ghost');
      }, 4000);
      return;
    }
    busy(btn, true, '삭제하는 중…');
    try {
      await api(`/v1/courses/${course.id}`, { method: 'DELETE' });
      state.courses = state.courses.filter((c) => c.id !== course.id);
      await renderCourses();
    } catch (err) {
      busy(btn, false);
      globalError(err.status === 404 ? '이미 삭제된 수업이에요.' : err);
      if (err.status === 404) await renderCourses();
    }
  });

  $('new-course').addEventListener('click', () => go('upload'));

  /* ---------- 2 · 교안 올리기 ---------- */
  function renderUpload(courseId) {
    const course = courseId ? state.courses.find((c) => c.id === courseId) : null;
    header({ crumb: course ? course.title : '새 수업', step: 1, back: true });
    screen('upload');
    state.upload = { courseId: course ? course.id : null };
    show($('course-title-field'), !course);
    $('course-title').value = '';
    $('upload-file').value = '';
    $('upload-file').removeAttribute('aria-invalid');
    $('upload-picker').classList.remove('is-dragging');
    paintPicker();
    $('upload-rights').checked = false;
    show($('upload-progress'), false);
    setError($('upload-error'), null);
    $('upload-submit').disabled = false;
    (course ? $('upload-file') : $('course-title')).focus();
  }

  function paintPicker(file) {
    $('upload-picker').classList.toggle('has-file', Boolean(file));
    $('upload-picker-name').textContent = file?.name ?? '교안을 여기에 놓으세요';
    $('upload-picker-meta').textContent = file
      ? (file.size >= 1024 * 1024 ? (file.size / (1024 * 1024)).toFixed(1) + ' MB' : Math.ceil(file.size / 1024) + ' KB')
      : 'PDF 최대 60MB · PPTX 최대 40MB';
    $('upload-picker-action').textContent = file ? '파일 변경' : '파일 선택';
  }

  function fileError(file) {
    if (!file) return '올릴 교안 파일을 골라 주세요.';
    if (!/\.(pdf|pptx)$/i.test(file.name)) return 'PDF 또는 PPTX 파일만 올릴 수 있습니다.';
    const maxMb = /\.pdf$/i.test(file.name) ? 60 : 40;
    if (file.size > maxMb * 1024 * 1024) return maxMb + 'MB 이하 파일만 올릴 수 있습니다.';
    return null;
  }

  function chooseFile(files) {
    const upload = state.upload;
    if (!upload || $('upload-submit').disabled || !files.length) return;
    const file = files[0];
    const error = files.length > 1 ? '교안 파일을 한 번에 하나만 선택해 주세요.' : fileError(file);
    setError($('upload-error'), error);
    $('upload-file').setAttribute('aria-invalid', String(Boolean(error)));
    upload.selection = error ? null : file;
    upload.failed = false;
    upload.uploadId = null;
    $('upload-submit').textContent = '올리기';
    show($('upload-progress'), false);
    paintPicker(upload.selection);
  }

  const picker = $('upload-picker');
  const fileInput = $('upload-file');
  picker.addEventListener('click', event => { if ($('upload-submit').disabled) event.preventDefault(); });
  fileInput.addEventListener('change', () => {
    chooseFile(fileInput.files);
    fileInput.value = '';
  });
  for (const eventName of ['dragenter', 'dragover']) {
    picker.addEventListener(eventName, event => {
      if (!event.dataTransfer?.types.includes('Files')) return;
      event.preventDefault();
      const busy = $('upload-submit').disabled;
      event.dataTransfer.dropEffect = busy ? 'none' : 'copy';
      picker.classList.toggle('is-dragging', !busy);
    });
  }
  picker.addEventListener('dragleave', event => {
    if (!picker.contains(event.relatedTarget)) picker.classList.remove('is-dragging');
  });
  picker.addEventListener('drop', event => {
    event.preventDefault();
    picker.classList.remove('is-dragging');
    if (event.dataTransfer) chooseFile(event.dataTransfer.files);
  });

  function setUploadState(label, pct) {
    show($('upload-progress'), true);
    $('upload-state').textContent = label;
    const bar = $('upload-bar');
    bar.classList.toggle('indeterminate', pct === null);
    bar.firstElementChild.style.width = pct === null ? '' : `${pct}%`;
  }

  function putFile(url, headers, file) {
    // XHR gives upload progress; fetch does not. The presigned URL needs no token.
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('PUT', url);
      for (const [k, v] of Object.entries(headers || {})) xhr.setRequestHeader(k, v);
      xhr.upload.onprogress = (e) => { if (e.lengthComputable) setUploadState('올리는 중', Math.round((e.loaded / e.total) * 100)); };
      xhr.onload = () => (xhr.status >= 200 && xhr.status < 300 ? resolve() : reject(new Error(`파일 전송에 실패했습니다. (${xhr.status})`)));
      xhr.onerror = () => reject(new Error('파일 전송 중 연결이 끊어졌습니다.'));
      xhr.send(file);
    });
  }

  const JOB_LABEL = { AWAITING_UPLOAD: '전송 대기', QUEUED: '분석 대기 중', RUNNING: '교안 분석 중', READY: '분석 완료', FAILED: '분석 실패' };

  async function pollUpload() {
    const u = state.upload;
    if (!u || !u.uploadId) return;
    try {
      const job = await api(`/v1/courses/${u.courseId}/uploads/${u.uploadId}`);
      setUploadState(JOB_LABEL[job.status] || job.status, job.status === 'READY' ? 100 : null);
      if (job.status === 'READY' && job.material_id) {
        u.timer = null;
        if (u.file && /\.pdf$/i.test(u.file.name)) uploadedPdf = {material: job.material_id, file: u.file};
        await loadCourses().catch(() => {});
        return go(`prepare/${u.courseId}/${job.material_id}`);
      }
      if (job.status === 'FAILED') {
        setError($('upload-error'), '교안을 분석하지 못했습니다. 다시 시도하거나 다른 파일을 올려 주세요.');
        const retry = $('upload-submit');
        retry.disabled = false; retry.textContent = '분석 다시 시도';
        u.failed = true;
        return;
      }
    } catch (err) {
      if (err.status === 401) return;
      setUploadState('상태 확인 재시도 중', null);
    }
    u.timer = setTimeout(pollUpload, 3000);
  }

  $('upload-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const u = state.upload;
    const btn = $('upload-submit');
    setError($('upload-error'), null);

    if (u.failed && u.uploadId) {          // retry analysis of the same file
      busy(btn, true, '다시 요청 중…');
      try {
        await api(`/v1/courses/${u.courseId}/uploads/${u.uploadId}/retry`, { method: 'POST' });
        u.failed = false; btn.textContent = '올리기';
        setUploadState('분석 대기 중', null);
        pollUpload();
      } catch (err) { setError($('upload-error'), err); busy(btn, false); }
      return;
    }

    const file = u.selection;
    const title = $('course-title').value.trim();
    if (!u.courseId && title.length < 2) return setError($('upload-error'), '수업 이름을 2자 이상 입력해 주세요.');
    const problem = fileError(file);
    if (problem) return setError($('upload-error'), problem);
    if (!$('upload-rights').checked) return setError($('upload-error'), '업로드 권한을 확인해 주세요.');

    busy(btn, true, '올리는 중…');
    $('upload-name').textContent = file.name;
    setUploadState('준비 중', 0);
    try {
      if (!u.courseId) {
        const course = await api('/v1/courses', { method: 'POST', body: { title, policy: 'RESTRICTED_HINT_ONLY', teacher_approved: false } });
        u.courseId = course.id;
        header({ crumb: title, step: 1, back: true });
        show($('course-title-field'), false);
      }
      const init = await api(`/v1/courses/${u.courseId}/uploads/initiate`, { method: 'POST', body: { filename: file.name, size_bytes: file.size } });
      u.uploadId = init.upload_id;
      u.file = file;
      await putFile(init.upload_url, init.headers, file);
      setUploadState('분석 요청 중', null);
      await api(`/v1/courses/${u.courseId}/uploads/${u.uploadId}/complete`, { method: 'POST' });
      btn.textContent = '분석 중…';
      pollUpload();
    } catch (err) {
      setError($('upload-error'), err);
      show($('upload-progress'), false);
      busy(btn, false);
    }
  });

  /* ---------- 3 · 학습목표 ---------- */
  async function renderObjective(courseId, materialId) {
    if (!state.courses.length) await loadCourses();
    const course = state.courses.find((c) => c.id === courseId);
    if (!course) return go('courses');
    let material = (course.materials || []).find((m) => m.id === materialId);
    if (!material) material = ((await loadCourses()).find((c) => c.id === courseId)?.materials || []).find((m) => m.id === materialId);
    // The preview and the class both coach from approved evidence, so approval (step 2) comes first.
    if (!material || material.status !== 'FACULTY_SIGNED' || !coachingAllowed(course)) return go(`prepare/${courseId}/${materialId}`);
    header({ crumb: course.title, step: 3, back: true });
    screen('objective');
    state.objective = { course, material };
    setError($('objective-error'), null);
    $('approval-edit').setAttribute('href', `#prepare/${courseId}/${materialId}`);
    resetSkip();
    await objectiveForm.load(materialId);
  }

  function paintObjectiveBar({ saved, dirty, missing, busy: working }) {
    const next = $('objective-next');
    const skip = $('objective-skip');
    $('objective-bar-state').textContent = saved ? `v${saved.version} 확정됨${dirty ? ' · 변경 있음' : ''}` : dirty ? '작성 중' : '미설정';
    $('objective-bar-hint').textContent = dirty && missing.length ? `${missing.join(', ')}을(를) 적으면 확정할 수 있어요`
      : dirty ? '확정하면 이후 여는 수업부터 이 설정을 써요'
        : saved ? objectiveRules.summary(saved).replace(/^v\d+ · /, '')
          : '학습목표와 수행 증거를 적으면 확정할 수 있어요';
    next.textContent = dirty || !saved ? '확정하고 수업 시작' : '수업 시작';
    next.disabled = working || (dirty ? missing.length > 0 : !saved);
    show(skip, !saved || dirty);
    if (!skip.dataset.confirm) skip.textContent = saved ? '변경 취소하고 수업 시작' : '설정 없이 수업 시작';
  }

  function resetSkip() {
    const skip = $('objective-skip');
    skip.dataset.confirm = '';
    skip.classList.remove('dark');
  }

  async function startClass(btn) {
    const { course, material } = state.objective;
    setError($('objective-error'), null);
    busy(btn, true, '시작하는 중…');
    try {
      const session = await api(`/v1/courses/${course.id}/sessions`, { method: 'POST', body: { material_id: material.id } });
      openedSession = session;
      go(`live/${session.id}`);
    } catch (err) {
      setError($('objective-error'), err.status === 409 && err.detail === 'LIVE_PREVIEW_UNAVAILABLE'
        ? '이 교안의 송출 화면이 준비되지 않았습니다. 새로 올리거나 PDF로 저장해 올려 주세요.' : err);
      busy(btn, false);
    }
  }

  $('objective-next').addEventListener('click', async () => {
    const btn = $('objective-next');
    if (btn.disabled || !state.objective) return;
    const { dirty } = objectiveForm.state();
    if (dirty) {
      busy(btn, true, '확정하는 중…');
      try { await objectiveForm.save(); } catch (_) { busy(btn, false); return; }
      busy(btn, false);
    }
    await startClass(btn);
  });

  $('objective-skip').addEventListener('click', () => {
    const btn = $('objective-skip');
    const { saved, dirty } = objectiveForm.state();
    // Unconfirmed input would be lost: ask once more before leaving.
    if (dirty && btn.dataset.confirm !== 'yes') {
      btn.dataset.confirm = 'yes';
      btn.classList.add('dark');
      btn.textContent = saved ? '변경을 버리고 진행' : '입력한 내용을 버리고 진행';
      setTimeout(() => { resetSkip(); paintObjectiveBar(objectiveForm.state()); }, 4000);
      return;
    }
    resetSkip();
    objectiveForm.discard();
    startClass(btn);
  });

  /* ---------- 2 · 교안 승인 ---------- */
  function clearConsentError() {
    setError($('ai-consent-error'), null);
    $('prepare-consent').classList.remove('consent-required');
    $('ai-consent').removeAttribute('aria-invalid');
    $('ai-consent').removeAttribute('aria-describedby');
  }

  $('ai-consent').addEventListener('change', clearConsentError);

  function showConsentError() {
    const card = $('prepare-consent');
    const checkbox = $('ai-consent');
    setError($('ai-consent-error'), 'AI 질문 코칭 사용에 동의해야 다음 단계로 갈 수 있습니다.');
    checkbox.setAttribute('aria-invalid', 'true');
    checkbox.setAttribute('aria-describedby', 'ai-consent-error');
    card.classList.remove('consent-required');
    void card.offsetWidth;
    card.classList.add('consent-required');
    checkbox.focus({preventScroll: true});
    card.scrollIntoView({block: 'nearest'});
  }

  async function renderPrepare(courseId, materialId) {
    if (!state.courses.length) await loadCourses();
    const course = state.courses.find((c) => c.id === courseId);
    if (!course) return go('courses');
    const material = (course.materials || []).find((m) => m.id === materialId) || { id: materialId, filename: '' };
    header({ crumb: course.title, step: 2, back: true });
    screen('prepare');
    clearConsentError();
    setError($('prepare-error'), null);
    const list = $('candidate-list');
    list.replaceChildren(el('div', { class: 'candidate' }, el('div', { class: 'progress indeterminate grow' }, el('span'))));

    const res = await api(`/v1/materials/${materialId}/candidates`, { timeout: 120000 });
    const isPptx = /\.pptx$/i.test(material.filename || '');
    state.prepare = { course, material, candidates: res.eligible_candidates, approved: res.approved_count, isPptx };
    $('cand-count').textContent = String(res.eligible_candidates.length);
    $('cand-approved').textContent = String(res.approved_count);
    show($('media-notice'), isPptx); show($('media-ack-row'), isPptx);
    $('media-ack').checked = false;
    $('ai-consent').checked = coachingAllowed(course);
    $('ai-consent').disabled = coachingAllowed(course);

    if (!res.eligible_candidates.length) {
      list.replaceChildren(el('div', { class: 'candidate' }, el('span', { class: 'tx muted',
        text: res.approved_count ? '새로 승인할 내용이 없습니다. 이미 승인한 내용으로 수업을 시작할 수 있어요.'
          : '코칭에 쓸 수 있는 텍스트를 찾지 못했습니다. 텍스트가 들어 있는 PDF·PPTX인지 확인해 주세요.' })));
    } else {
      list.replaceChildren(...res.eligible_candidates.map((c, i) => el('label', { class: 'candidate' },
        el('input', { type: 'checkbox', 'data-index': i, onchange: updateSelection }),
        el('span', { class: 'pg', text: `${c.page}쪽` }),
        el('span', { class: 'tx', text: c.preview || '(내용 없음)' }))));
    }
    updateSelection();
  }

  function selectedItems() {
    const p = state.prepare;
    return [...$('candidate-list').querySelectorAll('input[type=checkbox]:checked')]
      .map((box) => p.candidates[Number(box.dataset.index)])
      .map(({ page, block_id, block_sha256 }) => ({ page, block_id, block_sha256 }));
  }

  function updateSelection() {
    const p = state.prepare;
    if (!p) return;
    const items = selectedItems();
    const pages = new Set(items.map((x) => x.page)).size;
    $('cand-selected').textContent = String(items.length);
    $('bar-count').textContent = items.length ? `${pages}쪽 ${items.length}개 내용` : p.approved ? `승인된 ${p.approved}개 내용` : '0개 내용';
    const all = $('candidate-list').querySelectorAll('input[type=checkbox]');
    $('select-all').textContent = items.length === Math.min(all.length, MAX_APPROVAL_ITEMS) && items.length ? '선택 해제' : all.length > MAX_APPROVAL_ITEMS ? '최대 1,000개 선택' : '모두 선택';
    $('select-all').disabled = !all.length;
    $('approve-start').textContent = items.length ? '승인하고 다음' : '다음';
    $('approve-start').disabled = items.length > MAX_APPROVAL_ITEMS || (!items.length && !p.approved);
    if (items.length > MAX_APPROVAL_ITEMS) $('bar-count').textContent = '한 번에 최대 1,000개까지 승인할 수 있습니다.';
  }

  $('select-all').addEventListener('click', () => {
    const boxes = [...$('candidate-list').querySelectorAll('input[type=checkbox]')];
    const on = !boxes.slice(0, MAX_APPROVAL_ITEMS).every((b) => b.checked);
    boxes.forEach((b, index) => { b.checked = on && index < MAX_APPROVAL_ITEMS; });
    updateSelection();
  });

  $('approve-start').addEventListener('click', async () => {
    const p = state.prepare;
    const btn = $('approve-start');
    if (!p) return;
    setError($('prepare-error'), null);
    const items = selectedItems();
    if (items.length > MAX_APPROVAL_ITEMS) return setError($('prepare-error'), '한 번에 최대 1,000개까지 승인할 수 있습니다.');
    if (!$('ai-consent').checked) return showConsentError();
    if (items.length && p.isPptx && !$('media-ack').checked) return setError($('prepare-error'), '분석되지 않은 오디오·도표 안내를 확인해 주세요.');
    busy(btn, true, '승인하는 중…');
    try {
      if (!coachingAllowed(p.course)) {
        const policy = p.course.policy === 'PROHIBITED' ? 'RESTRICTED_HINT_ONLY' : p.course.policy;
        const res = await api(`/v1/courses/${p.course.id}/policy`, { method: 'PUT', body: { policy, teacher_approved: true } });
        Object.assign(p.course, { policy: res.policy, teacher_approved: res.teacher_approved });
      }
      if (items.length) {
        await api(`/v1/materials/${p.material.id}/approve`, { method: 'POST', timeout: 120000,
          body: { items, acknowledge_unprocessed_media: p.isPptx && $('media-ack').checked } });
      }
      const known = (p.course.materials || []).find((m) => m.id === p.material.id);
      if (known) known.status = 'FACULTY_SIGNED';
      else (p.course.materials ||= []).push({ ...p.material, status: 'FACULTY_SIGNED' });
      busy(btn, false);
      go(`objective/${p.course.id}/${p.material.id}`);
    } catch (err) {
      if (err.status === 409 && /narration/i.test(err.detail)) {
        show($('media-ack-row'), true); show($('media-notice'), true); p.isPptx = true;
        setError($('prepare-error'), '이 PPTX에는 분석되지 않은 내레이션이 있습니다. 확인란에 체크한 뒤 다시 시도해 주세요.');
      } else {
        setError($('prepare-error'), err);
      }
      busy(btn, false);
    }
  });

  /* ---------- 5–6 · 수업 중 보드 ---------- */
  async function renderLive(sessionId) {
    const session = openedSession?.id === sessionId ? openedSession : await api(`/v1/sessions/${sessionId}`);
    openedSession = null;
    if (session.status === 'CLOSED') return go(`dashboard/${sessionId}`);
    const prev = state.live && state.live.session.id === sessionId ? state.live : null;
    state.live = { session, level: prev ? prev.level : 'all', seen: prev ? prev.seen : null, items: [], timer: null };
    screen('live');
    $('live-dashboard').href = `#dashboard/${sessionId}`;
    liveView = window.QU.createLiveView({
      api, session: sessionId, panel: $('teacher-slide'), faculty: true,
      initial: session.initial_live,
      localFile: uploadedPdf?.material === session.material_id ? uploadedPdf.file : null,
      onState: ({slide, status}) => {
        if (slide && state.live?.lastRequestedPage === slide.page) state.live.lastRequestedPage = undefined;
        if (status === 'CLOSED') go(`dashboard/${sessionId}`);
      },
      onQuestion: async (id) => {
        if (document.fullscreenElement) await document.exitFullscreen();
        setFilter('all');
        await refreshBoard();
        document.getElementById('indexed-' + id)?.scrollIntoView({block: 'center'});
      },
    });
    paintLiveHeader();
    $('live-code').textContent = session.join_code || '––––––';
    renderJoinQr($('live-qr'), session.join_code);
    $('live-url').textContent = location.host + location.pathname.replace(/teacher\.html$/, '');
    setFilter(state.live.level);
    await refreshBoard();
    state.live.timer = setInterval(refreshBoard, 5000);
    state.live.presenceOpen = false;
    paintPresence({online: 0, joined: s0Joined(session)});
    $('presence-roster').hidden = true;
    $('presence-toggle').setAttribute('aria-expanded', 'false');
    refreshPresence();
    state.live.presenceTimer = setInterval(() => refreshPresence(), 2000);
  }

  const s0Joined = session => session.participants || 0;

  function paintPresence(data) {
    $('live-joined').textContent = `${data.online}명`;
    $('live-joined-total').textContent = data.joined > data.online ? `/ 입장 ${data.joined}명` : '';
    if (data.roster && state.live) state.live.roster = data.roster;
    paintRoster();
  }

  function paintRoster() {
    const list = $('presence-roster');
    const data = {roster: state.live?.roster};
    if (list.hidden) return;
    if (!data.roster) { list.replaceChildren(Object.assign(document.createElement('li'), {textContent: '명부를 불러오는 중…'})); return; }
    list.replaceChildren(...(data.roster.length ? data.roster.map(r => {
      const li = document.createElement('li');
      li.className = r.online ? '' : 'away';
      const dot = document.createElement('span'); dot.className = 'dot';
      const who = document.createElement('span'); who.className = 'roster-name';
      who.textContent = r.name ? (r.email ? `${r.name} (${r.email})` : r.name) : `익명 학생 ${r.number}`;
      const st = document.createElement('span'); st.className = 'state';
      st.textContent = r.online ? '접속 중' : '나감';
      li.append(dot, who, st);
      return li;
    }) : [Object.assign(document.createElement('li'), {textContent: '아직 입장한 학생이 없어요.'})]));
  }

  let presenceBusy = false;
  let presenceTick = 0;
  async function refreshPresence(force = false) {
    const live = state.live;
    if (!live || (presenceBusy && force !== true) || document.hidden || $('screen-live').hidden) return;
    presenceBusy = true;
    // The roster is also fetched quietly every ~10 s while folded, so opening it is instant.
    const withRoster = live.presenceOpen || !live.roster || presenceTick++ % 5 === 0;
    try {
      const data = await api(`/v1/sessions/${live.session.id}/presence${withRoster ? '?roster=true' : ''}`, {timeout: 5000});
      if (state.live === live) paintPresence(data);
    } catch { /* the next tick tries again */ } finally { presenceBusy = false; }
  }

  $('presence-toggle').addEventListener('click', () => {
    const live = state.live;
    if (!live) return;
    live.presenceOpen = !live.presenceOpen;
    $('presence-toggle').setAttribute('aria-expanded', String(live.presenceOpen));
    $('presence-roster').hidden = !live.presenceOpen;
    if (live.presenceOpen) paintRoster();
    refreshPresence(true);
  });

  async function broadcast(page) {
    const live = state.live;
    const view = liveView;
    if (!live || !view || !Number.isInteger(page) || page < 1 || page > (view.total() ?? Infinity)) return;
    live.requestedPage = page;
    live.requestedAt = performance.now();
    live.publishAfter = live.requestedAt + 80;
    live.lastRequestedPage = page;
    view.select(page);
    if (live.sendingPage) return;
    live.sendingPage = true;
    try {
      while (live.requestedPage !== undefined && state.live === live && liveView === view) {
        const wait = live.publishAfter - performance.now();
        if (wait > 0) {
          await new Promise(resolve => setTimeout(resolve, wait));
          continue;
        }
        const next = live.requestedPage;
        live.requestedPage = undefined;
        const batchId = crypto.randomUUID();
        const version = batchId + ':0';
        let serverTiming;
        const options = {
          method: 'PUT', body: {page: next, batch_id: batchId, expected_version: view.confirmedVersion()}, timeout: 8000,
          onResponse: liveTimingEnabled ? response => { serverTiming = response.headers.get('Server-Timing'); } : undefined,
        };
        liveMark?.('teacher-action', version, next, live.requestedAt);
        liveMark?.('publish-start', version, next);
        try {
          const url = `/v1/sessions/${live.session.id}/live`;
          const result = await api(url, options).catch(async err => {
            // An expired sign-in renews in place; send the same page once more with the new token.
            if (err.status === 401 && recovering) {
              await recovering;
              if (token && state.live === live && liveView === view && live.requestedPage === undefined) return api(url, options);
            }
            if ((err.status === 0 || err.status >= 500) && state.live === live && liveView === view &&
                live.requestedPage === undefined) return api(url, options);
            throw err;
          });
          liveMark?.('publish-response', version, next, undefined, serverTiming);
          view.acknowledge(result);
          setError($('global-error'), null);
        } catch (err) {
          if (state.live !== live || liveView !== view) return;
          if (live.requestedPage === undefined) {
            live.lastRequestedPage = undefined;
            view.reconcile();
          }
          setError($('global-error'), err.status === 422 ? '송출할 수 없는 페이지입니다.' : err);
        }
      }
    } finally {
      live.sendingPage = false;
    }
  }

  function moveSlide(delta) {
    const next = liveView?.neighbor(delta);
    if (next) broadcast(next);
  }
  $('share-prev').addEventListener('click', () => moveSlide(-1));
  $('share-next').addEventListener('click', () => moveSlide(1));
  $('teacher-slide').querySelector('[data-live-content]').addEventListener('click', e => {
    if (e.button === 0 && !window.getSelection()?.toString() && !e.target.closest('button, a')) moveSlide(1);
  });
  document.addEventListener('keydown', e => {
    if ($('teacher-slide').hidden || location.hash.split('/')[0] !== '#live' ||
        document.fullscreenElement && document.fullscreenElement !== $('teacher-slide') ||
        e.defaultPrevented || e.ctrlKey || e.altKey || e.metaKey || e.shiftKey ||
        e.target.closest('input, textarea, select, button, a, [contenteditable]')) return;
    const delta = ['ArrowRight', 'PageDown', ' '].includes(e.key) ? 1 :
      ['ArrowLeft', 'PageUp'].includes(e.key) ? -1 : 0;
    if (!delta) return;
    e.preventDefault();
    moveSlide(delta);
  });
  $('share-fullscreen').addEventListener('click', async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else {
        const panel = $('teacher-slide');
        await panel.requestFullscreen();
        panel.focus({preventScroll: true});
      }
    } catch (err) {
      setError($('global-error'), err);
    }
  });

  function paintLiveHeader() {
    const s = state.live.session;
    const chatting = s.status === 'OPEN' && s.chat_open === true;
    header({ crumb: s.course_title, step: 4, live: chatting, paused: !chatting, back: true });
    $('paused-chip').textContent = s.status === 'PAUSED' ? '잠시 멈춤' : '채팅 잠김';
    const toggle = $('chat-toggle');
    if (!toggle.disabled) toggle.textContent = s.chat_open ? '질문 채팅 닫기' : '질문 채팅 열기';
    toggle.className = s.chat_open ? 'btn block' : 'btn primary block';
    toggle.setAttribute('aria-pressed', String(!!s.chat_open));
    $('chat-state').textContent = s.chat_open ? '열림' : '잠김';
    paintBrowse(s.browse_pages || []);
    $('chat-hint').textContent = s.chat_open ? '학생이 질문을 쓰고 AI 코칭을 받을 수 있어요. 닫으면 새 질문과 전송이 멈춰요.'
      : '질문 시간이 되면 열어 주세요. 열기 전에는 학생이 교안만 볼 수 있어요.';
  }

  function setFilter(level) {
    state.live.level = level;
    for (const b of $('level-filter').querySelectorAll('button')) b.setAttribute('aria-pressed', String(b.dataset.level === level));
  }

  $('level-filter').addEventListener('click', (e) => {
    const b = e.target.closest('button[data-level]');
    if (!b || !state.live) return;
    setFilter(b.dataset.level);
    paintBoard(state.live);
  });

  async function refreshBoard() {
    const live = state.live;
    if (!live) return;
    const request = live.boardRequest = (live.boardRequest || 0) + 1;
    let data;
    try {
      data = await api(`/v1/sessions/${live.session.id}/board?include_hidden=true`);
    } catch (err) {
      if (state.live === live && request === live.boardRequest && err.status !== 401) globalError(err);
      return;
    }
    if (state.live !== live || request !== live.boardRequest || $('screen-live').hidden) return;
    live.session = data.session;
    if (live.session.status === 'CLOSED') return go(`dashboard/${live.session.id}`);
    live.items = data.items;
    live.boardLoaded = true;
    paintLiveHeader();
    if (!proj.hidden && !proj.classList.contains('code-mode')) paintProjected(live);
    for (const k of ['all', 'deep', 'mid', 'shallow', 'unassessed']) {
      const n = $('level-filter').querySelector(`[data-count="${k}"]`);
      if (n) n.textContent = String(data.counts[k] || 0);
    }
    $('live-total').textContent = `${data.counts.all || 0}개`;
    paintBoard(live);
  }

  function paintBoard(live) {
    const items = live.level === 'all' ? live.items : live.items.filter(q => q.level === live.level);
    const firstLoad = live.seen === null;
    if (live.boardLoaded) live.seen ??= new Set();
    const board = $('board');
    if (!items.length) {
      board.replaceChildren(el('div', { class: 'empty' },
        live.level === 'all' ? '아직 들어온 질문이 없어요. 학생들이 코드로 입장해 질문을 다듬고 보내면 여기에 나타납니다.'
          : live.level === 'unassessed' ? '수준 판정이 보류된 질문이 아직 없어요.'
            : `${LEVEL[live.level]} 수준 질문이 아직 없어요.`));
      return;
    }
    board.replaceChildren(...items.map((q) => {
      const isNew = !firstLoad && !live.seen.has(q.id);
      live.seen.add(q.id);
      return questionCard(q, isNew);
    }));
  }

  // Names of Google students are masked until the faculty clicks; the choice survives board refreshes.
  const revealedNames = new Set();
  function studentChip(q) {
    if (!q.student) return null;
    const { name, email } = q.student;
    const label = (shown) => (shown ? `${name} 학생, ${email}. 눌러서 다시 가리기` : '가려진 학생 이름. 눌러서 보기');
    const shown = revealedNames.has(q.id);
    const nameNode = el('span', { class: 'who-name', text: name, 'aria-hidden': shown ? null : 'true' });
    const chip = el('button', { class: 'who' + (shown ? ' is-shown' : ''), type: 'button', 'aria-pressed': String(shown),
      'aria-label': label(shown), title: shown ? email : '눌러서 학생 이름 보기' }, nameNode);
    chip.addEventListener('click', () => {
      const now = !revealedNames.has(q.id);
      if (now) revealedNames.add(q.id); else revealedNames.delete(q.id);
      chip.classList.toggle('is-shown', now);
      chip.setAttribute('aria-pressed', String(now));
      chip.setAttribute('aria-label', label(now));
      chip.title = now ? email : '눌러서 학생 이름 보기';
      if (now) nameNode.removeAttribute('aria-hidden'); else nameNode.setAttribute('aria-hidden', 'true');
    });
    return chip;
  }

  function questionCard(q, isNew) {
    const cls = ['qcard', q.projected ? 'projected' : '', isNew ? 'is-new' : '', q.hidden ? 'is-hidden' : ''].filter(Boolean).join(' ');
    return el('article', { class: cls, id: 'indexed-' + q.id },
      el('span', { class: `edge ${q.level}` }),
      el('div', { class: 'body' },
        el('p', { class: 'q', text: q.text }),
        q.original ? el('p', { class: 'orig', text: `처음 질문: ${q.original}` }) : null,
        el('div', { class: 'meta' },
          el('span', { class: `lv ${q.level}`, text: levelText(q.level) }),
          studentChip(q),
          q.original ? el('span', { text: '다시 씀' }) : null,
          el('span', { text: relTime(q.submitted_at) }),
          q.hidden ? el('span', { text: '숨김' }) : null,
          el('div', { class: 'acts' },
            q.hidden
              ? el('button', { class: 'btn sm', type: 'button', text: '다시 보이기', onclick: () => act(`/v1/session-questions/${q.id}/unhide`) })
              : el('button', { class: 'btn ghost sm', type: 'button', text: '숨기기', onclick: () => act(`/v1/session-questions/${q.id}/hide`) }),
            q.hidden ? null : el('button', { class: 'btn dark sm', type: 'button', text: '화면에 띄우기', onclick: () => project(q.id) })))));
  }

  async function act(path) {
    try { await api(path, { method: 'POST' }); await refreshBoard(); } catch (err) { globalError(err); }
  }

  /* 학생 교안 열람 허용 쪽 */
  function formatPages(pages) {
    const parts = [];
    for (let i = 0; i < pages.length; i++) {
      let j = i;
      while (j + 1 < pages.length && pages[j + 1] === pages[j] + 1) j++;
      parts.push(j > i ? `${pages[i]}-${pages[j]}` : String(pages[i]));
      i = j;
    }
    return parts.join(', ');
  }

  function parsePages(text) {
    const pages = new Set();
    for (const token of text.split(/[,\s]+/).filter(Boolean)) {
      const m = token.match(/^(\d{1,5})(?:[-~](\d{1,5}))?$/);
      if (!m) return { error: `“${token}”은(는) 쪽 번호로 읽을 수 없어요. 예: 1-5, 8` };
      const a = Number(m[1]); const b = m[2] ? Number(m[2]) : a;
      if (!a || !b || b < a) return { error: `“${token}”의 범위를 확인해 주세요.` };
      if (b - a > 2000 || pages.size + (b - a) > 2000) return { error: '한 번에 2,000쪽까지 열 수 있어요.' };
      for (let p = a; p <= b; p++) pages.add(p);
    }
    return { pages: [...pages].sort((x, y) => x - y) };
  }

  function paintBrowse(pages) {
    const input = $('browse-pages');
    $('browse-state').textContent = pages.length ? `${pages.length}쪽 허용` : '허용 안 함';
    const shown = formatPages(pages);
    if (document.activeElement !== input && input.dataset.dirty !== '1') input.value = shown;
    input.dataset.saved = shown;
  }

  async function saveBrowse(body, btn) {
    const s = state.live.session;
    setError($('browse-hint'), null);
    busy(btn, true, '적용 중…');
    try {
      const updated = await api(`/v1/sessions/${s.id}/browse`, { method: 'PUT', body });
      Object.assign(state.live.session, updated);
      $('browse-pages').dataset.dirty = '';
      busy(btn, false);
      paintBrowse(updated.browse_pages);
      $('browse-pages').value = formatPages(updated.browse_pages);
      $('browse-hint').className = 'sub';
      $('browse-hint').textContent = updated.browse_pages.length
        ? `학생이 ${formatPages(updated.browse_pages)}쪽을 넘겨볼 수 있어요.` : '학생 교안 열람을 모두 닫았어요.';
      $('browse-hint').hidden = false;
    } catch (err) {
      busy(btn, false);
      if (err.status === 409 && body.upto_current) {
        $('browse-hint').className = 'sub error';
        $('browse-hint').textContent = '아직 송출 중인 쪽이 없어요. 교안을 송출한 뒤 다시 눌러 주세요.';
        $('browse-hint').hidden = false;
        return;
      }
      const outside = err.status === 422 && err.detail?.pages;
      $('browse-hint').className = 'sub error';
      $('browse-hint').textContent = outside ? `${outside.join(', ')}쪽은 없거나 숨긴 쪽이라 열 수 없어요.` : (err.message || '적용하지 못했어요.');
      $('browse-hint').hidden = false;
    }
  }

  $('browse-pages').addEventListener('input', () => { $('browse-pages').dataset.dirty = '1'; });
  $('browse-form').addEventListener('submit', (e) => {
    e.preventDefault();
    const parsed = parsePages($('browse-pages').value.trim());
    if (parsed.error) {
      $('browse-hint').className = 'sub error'; $('browse-hint').textContent = parsed.error; $('browse-hint').hidden = false;
      return;
    }
    saveBrowse({ pages: parsed.pages }, $('browse-save'));
  });
  $('browse-current').addEventListener('click', () => saveBrowse({ upto_current: true }, $('browse-current')));
  $('browse-all').addEventListener('click', () => saveBrowse({ all: true }, $('browse-all')));
  $('browse-clear').addEventListener('click', () => saveBrowse({ pages: [] }, $('browse-clear')));

  $('chat-toggle').addEventListener('click', async () => {
    const s = state.live.session;
    const btn = $('chat-toggle');
    busy(btn, true, s.chat_open ? '닫는 중…' : '여는 중…');
    try {
      // A paused class from before the chat switch resumes with the chat.
      if (!s.chat_open && s.status === 'PAUSED') await api(`/v1/sessions/${s.id}/state`, { method: 'PUT', body: { status: 'OPEN' } });
      const updated = await api(`/v1/sessions/${s.id}/chat`, { method: 'PUT', body: { open: !s.chat_open } });
      Object.assign(state.live.session, updated);
      busy(btn, false);
      paintLiveHeader();
    } catch (err) { busy(btn, false); globalError(err); }
  });

  $('end-class').addEventListener('click', async () => {
    const btn = $('end-class');
    if (btn.dataset.confirm !== '1') {        // two-step confirm without a modal dialog
      btn.dataset.confirm = '1'; btn.textContent = '정말 종료할까요?'; btn.classList.add('dark');
      setTimeout(() => { btn.dataset.confirm = ''; btn.textContent = '수업 종료'; btn.classList.remove('dark'); }, 4000);
      return;
    }
    busy(btn, true, '종료 중…');
    try {
      const live = state.live;
      await live.projectionSync;
      if (state.live !== live) return;
      const s = await api(`/v1/sessions/${live.session.id}/state`, { method: 'PUT', body: { status: 'CLOSED' } });
      go(`dashboard/${s.id}`);
    } catch (err) { busy(btn, false); globalError(err); }
  });

  /* ---------- 7 · 화면에 띄우기 ---------- */
  const proj = $('projector');

  // QR to the student page with the code filled in: scanning it joins the class directly.
  function renderJoinQr(box, code) {
    if (box.dataset.code === (code || '') && box.childNodes.length) return;  // live refreshes keep the same QR
    const svg = code ? QU.qrSvg(QU.joinUrl(code), { label: `입장 코드 ${code} QR` }) : null;
    box.replaceChildren(...(svg ? [svg] : []));
    box.dataset.code = svg ? code : '';
    box.hidden = !svg;
  }

  function openProjector() {
    proj.hidden = false;
    $('proj-code').textContent = state.live.session.join_code || '';
    if (proj.requestFullscreen && !document.fullscreenElement) proj.requestFullscreen().catch(() => {});
  }
  function closeProjector() {
    proj.hidden = true;
    proj.classList.remove('code-mode');
    $('proj-qr').hidden = true;
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    refreshBoard();
  }

  function project(id) {
    const live = state.live;
    if (!live?.items.some(q => q.id === id && !q.hidden)) return;
    live.projectorItem = id;
    paintProjected(live);
    if (proj.hidden) openProjector();
    live.pendingProjection ??= new Set();
    live.pendingProjection.add(id);
    live.publishProjectionAt = performance.now() + 80;
    void syncProjection(live);
  }

  async function syncProjection(live) {
    if (live.projectionSync) return live.projectionSync;
    const publish = async () => {
      while (live.pendingProjection.size && state.live === live) {
        const delay = live.publishProjectionAt - performance.now();
        if (delay > 0) {
          await new Promise(resolve => setTimeout(resolve, delay));
          continue;
        }
        const id = live.projectorItem;
        const selectedAt = live.publishProjectionAt;
        const displayedIds = [...live.pendingProjection].filter(other => other !== id).slice(0, 100);
        for (const displayedId of [...displayedIds, id]) live.pendingProjection.delete(displayedId);
        const path = `/v1/session-questions/${id}/project`;
        const options = { method: 'POST', body: { displayed_ids: displayedIds }, timeout: 8000 };
        try {
          await api(path, options).catch(err => {
            if (state.live !== live || !(err.status === 0 || err.status >= 500)) throw err;
            if (live.publishProjectionAt !== selectedAt) {
              for (const displayedId of [...displayedIds, id]) live.pendingProjection.add(displayedId);
              return;
            }
            return api(path, options);
          });
        } catch (err) {
          if (state.live !== live) return;
          if (live.projectorItem === id) globalError('발표 상태를 저장하지 못했습니다. 질문을 다시 선택해 주세요.');
        }
      }
    };
    live.projectionSync = publish().finally(() => { live.projectionSync = null; });
    return live.projectionSync;
  }

  function paintProjected(live) {
    proj.classList.remove('code-mode');
    const items = live.items.filter(q => !q.hidden);
    const index = items.findIndex(q => q.id === live.projectorItem);
    const item = items[index];
    $('proj-label').textContent = item && item.level !== 'unassessed' ? `${item.level_label} 질문` : '학생 질문';
    $('proj-text').textContent = item ? item.text : '띄울 질문이 없습니다.';
    $('proj-meta').textContent = item && item.original ? `처음 질문: ${item.original}` : '이름 없이 들어온 질문입니다.';
    const canMove = items.length > 1;
    live.prevId = canMove ? items[index < 0 ? items.length - 1 : (index + items.length - 1) % items.length].id : null;
    live.nextId = canMove ? items[(index + 1) % items.length].id : null;
    $('proj-prev').disabled = !live.prevId;
    $('proj-next').disabled = !live.nextId;
  }

  $('proj-prev').addEventListener('click', () => { if (state.live?.prevId) project(state.live.prevId); });
  $('proj-next').addEventListener('click', () => { if (state.live?.nextId) project(state.live.nextId); });
  $('proj-close').addEventListener('click', closeProjector);
  $('code-full').addEventListener('click', () => {
    proj.classList.add('code-mode');
    $('proj-label').textContent = '입장 코드';
    $('proj-text').textContent = state.live.session.join_code || '';
    $('proj-meta').textContent = `QR을 찍거나 ${location.host}${location.pathname.replace(/teacher\.html$/, '')} 에서 코드를 입력하세요`;
    renderJoinQr($('proj-qr'), state.live.session.join_code);
    $('proj-prev').disabled = true;
    $('proj-next').disabled = true;
    openProjector();
  });
  document.addEventListener('keydown', (e) => {
    if (proj.hidden) return;
    if (e.key === 'Escape') return closeProjector();
    if (proj.classList.contains('code-mode') || !state.live) return;
    const id = e.key === 'ArrowLeft' ? state.live.prevId
      : (e.key === 'ArrowRight' || (e.key === ' ' && !e.target.closest('button'))) ? state.live.nextId : null;
    if (id) { e.preventDefault(); project(id); }
  });
  document.addEventListener('fullscreenchange', () => { if (!document.fullscreenElement && !proj.hidden) closeProjector(); });

  /* ---------- 8 · 수업 대시보드 (수업 중에도, 끝난 뒤에도 같은 화면) ---------- */
  const DASH_REFRESH_MS = 15000;
  const F = window.QU.faculty;
  const dashPath = (id, tab, num) => `dashboard/${id}${tab && tab !== 'overview' ? `/${tab}` : ''}${num ? `/${num}` : ''}`;

  function dashLoad(d) {
    const base = `/v1/sessions/${d.id}`;
    if (d.tab === 'overview') return Promise.all([api(`${base}/analysis`), api(`${base}/feedback`)]).then(([a, f]) => { d.analysis = a; d.feedback = f; });
    if (d.tab === 'students' && d.num) return api(`${base}/analysis/students/${d.num}`).then((x) => { d.detail = x; });
    if (d.tab === 'students') return api(`${base}/analysis/students`).then((x) => { d.list = x; });
    if (d.tab === 'reviews') return api(`${base}/feedback`).then((x) => { d.feedback = x; });
    return api(`${base}/analysis`).then((x) => { d.analysis = x; });   // map, stats
  }

  function dashPaint(d) {
    const view = $('fd-view');
    const again = () => dashPaint(d);
    let node;
    if (d.tab === 'overview') node = F.overview({ analysis: d.analysis, feedback: d.feedback }, { sessionId: d.id, status: d.session.status });
    else if (d.tab === 'students' && d.num) node = F.student(d.detail, { sessionId: d.id });
    else if (d.tab === 'students') node = F.students(d.list, { sessionId: d.id, sort: d.sort, onlyAsked: d.onlyAsked,
      onSort: (v) => { d.sort = v; again(); }, onOnlyAsked: (v) => { d.onlyAsked = v; again(); } });
    else if (d.tab === 'map') node = F.map(d.analysis, { order: d.order, onOrder: (v) => { d.order = v; again(); },
      loadQuestions: (page) => api(`/v1/sessions/${d.id}/analysis/pages/${page === null ? 'unknown' : page}`),
      opened: d.opened, onOpen: (page, isOpen) => { if (isOpen) d.opened.add(page); else d.opened.delete(page); } });
    else if (d.tab === 'stats') node = F.stats(d.analysis, { curve: d.curve, onCurve: (v) => { d.curve = v; again(); } });
    else node = F.reviews(d.feedback);
    view.replaceChildren(node);
    $('fd-capture').disabled = false;
  }

  function dashStatus(d) {
    const t = new Date();
    const at = `${String(t.getHours()).padStart(2, '0')}:${String(t.getMinutes()).padStart(2, '0')}`;
    $('fd-status').textContent = d.session.status === 'CLOSED' ? `수업이 끝났어요 · ${at} 기준` : `수업 중 · 15초마다 새로 불러와요 · ${at} 기준`;
    show($('fd-live'), d.session.status !== 'CLOSED');
  }

  // Quiet refresh while the class runs: repaint only when the numbers changed, so a menu the teacher is using stays open.
  async function dashRefresh(d, force) {
    const [session] = await Promise.all([api(`/v1/sessions/${d.id}`), dashLoad(d)]);
    if (state.dash !== d) return;
    d.session = session;
    const key = JSON.stringify([d.tab, d.num, session.status, d.analysis, d.feedback, d.list, d.detail]);
    dashStatus(d);
    if (!force && key === d.key) return;
    d.key = key;
    dashPaint(d);
  }

  async function renderDashboard(sessionId, tab, num) {
    const tabs = F.TABS.map(([k]) => k);
    tab = tabs.includes(tab) ? tab : 'overview';
    const session = await api(`/v1/sessions/${sessionId}`);
    const prev = state.dash && state.dash.id === sessionId ? state.dash : null;
    const d = state.dash = {
      id: sessionId, session, tab, num: tab === 'students' && /^\d+$/.test(num || '') ? Number(num) : null,
      sort: prev ? prev.sort : 'number', onlyAsked: prev ? prev.onlyAsked : false,
      order: prev ? prev.order : 'confusion', curve: prev ? prev.curve : false, key: null,
      opened: prev ? prev.opened : new Set(),   // slide pages whose question list is open
    };
    header({ crumb: session.course_title, back: true });
    screen('dashboard');
    $('fd-sub').textContent = [`${F.when(session.created_at)} 수업`, `입장 ${session.participants}명`].filter(Boolean).join(' · ');
    $('fd-live').href = `#live/${sessionId}`;
    $('fd-capture').disabled = true;
    captureNote('');
    $('fd-tabs').replaceChildren(...F.TABS.map(([k, label]) => el('a', {
      href: `#${dashPath(sessionId, k)}`, text: label, 'aria-current': k === tab ? 'page' : null })));
    $('fd-view').replaceChildren(el('div', { class: 'fd-card' }, el('div', { class: 'progress indeterminate grow' }, el('span'))));
    dashStatus(d);
    await dashRefresh(d, true);
    if (state.dash !== d) return;
    if (session.status !== 'CLOSED') {
      state.dashTimer = setInterval(() => {
        if (document.hidden || state.dash !== d) return;
        dashRefresh(d, false).catch(() => {});   // a failed refresh keeps what is on screen
      }, DASH_REFRESH_MS);
    }
  }

  // 「이미지로 저장」: the tab on screen, saved on this device only (nothing is sent to the server).
  let dashCaptureTimer = 0;
  let dashCapturing = false;
  function captureNote(text, isError) {
    const note = $('fd-capture-note');
    note.textContent = text || '';
    note.classList.toggle('is-error', !!isError);
    clearTimeout(dashCaptureTimer);
    if (text) dashCaptureTimer = setTimeout(() => { note.textContent = ''; note.classList.remove('is-error'); }, 6000);
  }
  $('fd-capture').addEventListener('click', async () => {
    if (dashCapturing || !window.QU.capture) return;
    dashCapturing = true;
    const btn = $('fd-capture');
    btn.disabled = true;
    captureNote('이미지로 만드는 중이에요…');
    try {
      const done = await window.QU.capture.save($('fd-view'));
      captureNote(done.how === 'cancel' ? '' : done.how === 'share' ? '공유 창에서 이미지를 저장하거나 보낼 수 있어요.' : '이미지를 내려받았어요. 이 기기에만 저장돼요.');
    } catch (err) {
      captureNote('이 브라우저에서는 이미지를 만들지 못했어요. 화면 캡처 기능을 이용해 주세요.', true);
    } finally { dashCapturing = false; btn.disabled = false; }
  });

  render();
})();
