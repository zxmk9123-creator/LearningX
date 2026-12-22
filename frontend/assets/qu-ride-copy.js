/* 주행 화면 문구: 이 파일에만 문장을 둔다(프런트 디자인 명세 6장). 로직 없음.
   정본은 백엔드 명세 8.4. 가정·초안 표시는 명세 문서의 표를 따른다. 수준 이름과 범주 이름은 쓰지 않는다. */
(() => {
  'use strict';
  const QU = (window.QU = window.QU || {});
  QU.rideCopy = Object.freeze({
    unit: 'm',
    gain: (m) => `+${m} m`,
    label: '이동 거리',
    // 알림 줄: 질문이 아닌 말(사유 코드별)
    notice: Object.freeze({
      statement: '질문으로 판정되지 않아 전진하지 못했습니다',
      understanding_gap: '막혀도 괜찮아요. 어디가 헷갈리는지 질문으로 적어 보면 한 걸음 나아갈 수 있어요.',
      request: '이번에는 거리가 그대로예요. 알고 싶은 점을 질문으로 적어 보면 나아갈 수 있어요.',
      // 해당 없음: 공통 문구. 코치의 "그러셨군요~"는 세 칸 응답으로 따로 보인다.
      off_topic: '질문으로 판정되지 않아 전진하지 못했습니다',
    }),
    // 상태 말풍선(.coach-status)과 알림 줄: 판정·응답 실패, 네트워크 오류
    failed: '잠시 응답이 늦어지고 있어요. 다시 시도해 주세요',
    retry: '다시 보내기',
    // 모델이 없는 수업(판정 보류): 상태 말풍선. 문구는 임시안, 팀 확정 전
    noModel: '이번에는 질문을 살펴보지 못했어요. 교수자에게 보낼 질문을 골라 보내 주세요.',
    // 대기
    reading: '질문을 읽고 있어요',
    slow: '조금 오래 걸리고 있어요. 답이 오면 바로 보여 드릴게요.',
    // 도착
    arrived: '도착했어요. 오늘 수업의 질문 여정을 마쳤어요.',
    // 마지막 질문의 응답 뒤 마무리 멘트(km는 formatKm이 만든 글자: 1.8, 2.35, 1)
    congrats: (km) => `축하드립니다! ${km} km를 달성하셨습니다!`,
    arrivedLine: '오늘 수업의 질문 여정을 마쳤어요.',
    // 지형: 1km 지점마다 길의 풍경이 바뀐다
    terrain: Object.freeze({ meadow: '초원', desert: '사막', city: '도심', sea: '바다', arctic: '북극', forest: '숲' }),
    terrainEnter: (km, name) => `${km} km 돌파! ${name} 구간이에요`,
    terrainTrail: (names) => `지나온 길 · ${names.join(' → ')}`,
    // 스크린 리더(#ride-live). 숫자에는 천 단위 쉼표를 쓰지 않는다.
    live: Object.freeze({
      advance: (gain, total) => `질문이 이동 거리를 ${gain}미터 늘렸어요. 총 ${total}미터예요.`,
      stall: (total) => `이번에는 이동 거리가 늘지 않았어요. 총 ${total}미터예요.`,
      fail: '응답을 받지 못했어요. 다시 시도해 주세요.',
      arrive: (total) => `도착했어요. 총 ${total}미터예요.`,
      congrats: (km) => `축하드립니다! ${km}킬로미터를 달성했어요.`,
      terrain: (km, name) => `${km}킬로미터를 지났어요. ${name} 구간이에요.`,
      trail: (names) => `지나온 길은 ${names.join(', ')} 순서예요.`,
    }),
  });
})();
