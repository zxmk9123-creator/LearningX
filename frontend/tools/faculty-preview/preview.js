// 미리보기 전용: sample.json의 응답으로 탭 하나를 그립니다.
const query = new URLSearchParams(location.search);
const tab = query.get('tab') || 'overview';
fetch('sample.json').then((r) => r.json()).then((data) => {
  const F = window.QU.faculty;
  const view = document.getElementById('fd-view');
  const id = 'sample';
  const nav = document.getElementById('tabs');
  for (const [k, label] of F.TABS) {
    const a = document.createElement('a');
    a.href = `?tab=${k}`; a.textContent = label;
    if (k === tab || (tab === 'student' && k === 'students')) a.setAttribute('aria-current', 'page');
    nav.append(a);
  }
  let node;
  if (tab === 'students') node = F.students(data.students, { sessionId: id, sort: query.get('sort') || 'number', onlyAsked: false });
  else if (tab === 'student') node = F.student(data.student, { sessionId: id });
  else if (tab === 'map') node = F.map(data.analysis, { order: query.get('order') || 'confusion',
    loadQuestions: (page) => Promise.resolve(data.page_questions[page === null ? 'unknown' : String(page)] || { page, questions: [] }),
    opened: new Set(query.get('open') ? query.get('open').split(',').map((v) => (v === 'unknown' ? null : Number(v))) : []), onOpen() {} });
  else if (tab === 'stats') node = F.stats(data.analysis, { curve: query.get('curve') === '1' });
  else if (tab === 'reviews') node = F.reviews(data.feedback);
  else node = F.overview({ analysis: data.analysis, feedback: data.feedback }, { sessionId: id, status: data.session.status });
  view.append(node);
});
