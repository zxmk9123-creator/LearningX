// 미리보기 전용: sample.json을 읽어 학생 대시보드를 그립니다.
fetch('sample.json')
  .then(r => r.json())
  .then(data => window.QU.dashboard.render(document.getElementById('dashboard-view'), data, { course: '생명과학 1' }));
