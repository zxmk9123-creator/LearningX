// 미리보기 전용: 기본은 sample.json(질문 하나), ?view=overview 는 overview.json(내 질문 전체 분석)을 그립니다.
const overview = new URLSearchParams(location.search).get('view') === 'overview';
fetch(overview ? 'overview.json' : 'sample.json')
  .then(r => r.json())
  .then(data => {
    const view = document.getElementById('dashboard-view');
    if (overview) window.QU.dashboard.renderOverview(view, data, { course: '생명과학 1' });
    else window.QU.dashboard.render(view, data, { course: '생명과학 1' });
  });
