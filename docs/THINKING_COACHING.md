> **더 이상 쓰지 않는 설계 문서입니다.** 사고 발전형 코칭(`thinking.py`, `coaching.py`, `guardrails.py`, `level_rules.py`, `NIT_COACHING_MODE`, `NIT_STUDENT_LEVEL_VISIBLE`)은 재구축 단계 4에서 삭제되었습니다. 지금의 흐름은 판정(`judge.py`) → 응답 세 칸(`reply.py`)입니다. 기록용으로만 남겨 둡니다.

# 사고 발전형 코칭 (명세 v2) 구현 노트

> **2026-12 변경:** 수업 지식 모델(개념·관계·탐구 지점, 교안 밖 지식 확장, 교수자 검토 패널)은 코드까지 삭제했다. 아래의 지식 모델 관련 내용은 기록용이다. 코칭은 서명 근거와 학생 말만 쓰고, 개념 관계 누설 검사는 없다. 단원 학습목표는 목표 문장과 코칭 지원 정도만 남겼다(사고 과정 가중치·수행 증거·지식 유형·적용 맥락·기타 항목·해석·미리보기 삭제, DB 열은 유지).

기준 저장소: `zxmk9123-creator/LearningX` main `1a5c980`.
적용: `git apply thinking-coaching.patch` (저장소 루트에서 실행)

## 상태
- 백엔드 P0~P3, 학생 화면, 교수자 지식 모델 검토 패널 구현 완료
- 백엔드 테스트 321개 통과(신규 `tests/test_thinking_coaching.py` 31개 포함), 프론트 스모크 통과

## 구현한 것
| 파일 | 내용 |
|---|---|
| `nit_engine/runtime/lesson_model.py` (신규) | 지식 모델 생성(섹션 호출 + 병합 1회), 검증기(근거·공기·외부사실·질문형·해시 ID), 교수자 리뷰 적용, 버전, 탐구 지점 선택(§7.1), 관계 누설 검사 |
| `nit_engine/runtime/thinking.py` (신규) | 턴 목록(처음+최근 7), 사고 단계, reflection 검증(학생 말 짚기·칭찬 금지·한 문장), 막힘 판정, 일반 되묻기, 성장 요약 |
| `nit_engine/runtime/coaching.py` | `PROMPT_VERSION` v7 + `thinking-v8`, `SYSTEM_THINKING`, `run_coaching(..., thinking=True, lesson_model=...)`, thread/reflection 필수 키, 반복 질문·반복 seed 거부, 막힘 2회 이상일 때만 question_frames |
| `learningx/lesson_models.py` (신규) | 테이블 4개(lesson_models, lesson_model_reviews, lesson_model_current, lesson_model_counts), 백그라운드 생성, 교수자 API, 집계 환류 |
| `learningx/classroom.py` | 대화 이력 UNION 1쿼리, 턴 로그를 `latest_coaching_json.turn_log`에 저장(추가 쿼리 0), 학생 화면에서 수준·이유·기본 틀 숨김, `NIT_STUDENT_LEVEL_VISIBLE=1`로 복원 |
| `learningx/api.py` | 교안 승인 후 지식 모델 자동 생성 예약, 라우터 등록 |
| `learningx/judgments.py` | 판정 기록에 새 필드 추가 (키에 lesson_model_version 포함) |
| `frontend/assets/qu-student.js`, `qu-plant.js` | 수준이 숨겨지면 reflection + 질문 + 생각의 흐름 표시, 콩나무는 사고 단계로 성장(라벨 이유/가설·반례/적용·질문), 최종 질문이면 처음→지금 질문과 보내기 버튼, 막힐 때만 질문 틀 |
| `frontend/assets/qu-lesson-model.js` (신규), `teacher.html`, `qu-teacher.js` | 학습목표 단계에 지식 모델 검토 패널: 생성 상태 폴링, 개념·관계·탐구 지점 확정/제외/되돌리기, 힌트 수정, 헷갈리는 개념 표시, 수업 결과 제안 반영(낙관적 동시성) |
| 기존 테스트 4개 | 수준 파이프라인 테스트는 전환 플래그(`NIT_STUDENT_LEVEL_VISIBLE=1`)로 실행, 버전 문자열 v7 |

### 새 API (교수자 전용)
- `GET /v1/materials/{id}/lesson-model` — 상태, 버전, stale 여부, 항목
- `POST /v1/materials/{id}/lesson-model` — (재)생성, 202
- `POST /v1/materials/{id}/lesson-model/reviews` — `{expected_version, items:[{item_id, decision: confirm|reject|edit|misconception|boost|reset, fields}]}`, 버전 불일치 시 409
- `GET /v1/materials/{id}/lesson-model/feedback` — 환류 제안 (헷갈려요 페이지 집계, 정체된 seed)

### 환경변수
`NIT_COACHING_MODE`(기본 thinking, `legacy`면 v5 흐름), `NIT_STUDENT_LEVEL_VISIBLE`(기본 0), `NIT_LESSON_MODEL_AUTOGEN`(기본 1), `NIT_LESSON_MODEL_MAX_CALLS`(기본 12), `NIT_LESSON_MODEL_MAX_TOKENS`(2048), `NIT_LESSON_MODEL_TIMEOUT`(90), `NIT_RESEARCH_MODE`(model), `NIT_RESEARCH_MAX_CALLS`(3), `NIT_SEARCH_URL`, `NIT_SEARCH_API_KEY`

## 사고 발전형 흐름에서 알아 둘 점
- 학생의 중간 발화(가설·답)는 질문이 아니라서 적합성 검사가 보드 제출을 막는다. 교수자에게는 최종 질문만 간다(명세 §3, §7.2와 일치).
- 교수자 보드의 수준 필터는 그대로다(수준은 내부 판정으로 계속 기록).

## 대화 품질 스프린트 (thinking-v3)
처음 질문 이탈, 오개념 미검토, 비슷한 반문 반복, 단계별 지원 부재, 사고 유형만 분류, 마무리 부재, 반복적인 화면을 다룬다. 규칙은 `docs/ROOT_GUARDRAILS.md` I21~I25.
- 엔진: `origin`·`done_activities`·`next_activities`·`reframe`·`scaffold`·`confirmed_misconceptions`를 payload에 추가, `thread.activities/progress/concern/reframe`와 선택 키 `support`를 관대하게 검증(이상하면 버리고 대화는 계속).
- 기록: 턴 로그에 `act`·`concern`·`chg`·`sup`·`reframe`·`drift`·`soft`를 남기고, 교수자 `GET /v1/sessions/{id}/coaching-paths`의 `signals`로 집계한다.
- 화면: 채팅에는 구체적 피드백(`reflection`) + 질문 + 필요할 때 지원 말풍선만 두고, 사고 단계와 변화(`improved/same/regressed`)는 콩나무 패널의 사고 흐름 영역으로 옮겼다. 역질문이 이어진 뒤에는 "처음 질문 다시 쓰기" 버튼이 나온다.
- 막힌 한 단어 답: 사고 대화의 고쳐 쓰기에서 "모르겠어요" 같은 짧은 답은 더 이상 적합성 검사에서 차단되지 않고 코치에게 가서 지원을 받는다(`coaching_route(..., dialogue=True)`). 첫 질문은 그대로 내용이 있어야 한다.
- 열어 둔 결정: `explain`(직접 설명)은 "정답·해설 금지" 원칙의 예외다. 서명 근거가 있고 막힘/오개념이 반복될 때만 짧게 허용하며, 쓰지 않으려면 `scaffold.allowed`에서 빼면 된다(`thinking.support_allowed`).
- 수업 지식 모델 은퇴(2026-12): 승인 후 자동 생성, 코칭 주입, 교수자 검토 화면·API를 끊었다. 운영 DB에서 15개 교안 중 쓸 수 있는 모델이 사실상 0개였다. 테이블과 엔진 코드(`runtime/lesson_model.py`)는 남아 있어 스키마는 바뀌지 않는다. 개념 관계 누설 검사(`lesson_model.reveal`)는 모델이 없으면 작동하지 않으므로, 누설 방어는 교안 28자 겹침·정답 말투·근거 중첩 검사가 맡는다.
- 하이브리드 응답(thinking-v8): 학생이 쓴 낱말의 뜻을 묻거나 모르는 것으로 보이면 `support.type=define`(개념 짚기)으로 그 낱말의 뜻만 한 문장(100자 이내)으로 짚고 역질문으로 이어 간다. 이유·결론·개념 관계·영향 서술, 학생이 쓰지 않은 낱말에 대한 정의, 교안 28자 베끼기는 버린다(`thinking.check_support`).
- 간단한 정의 질문(thinking-v10): 학생이 "X가 뭐예요?"처럼 낱말의 뜻만 물으면(서버가 `thinking.simple_definition_question`으로 판별: 40자 이내, 뜻을 묻는 말이 있고 왜·어떻게·차이·사례 등을 함께 묻지 않으며 학생이 쓴 낱말이 있어야 함) `define.simple`을 모델에 알려 **뜻 한 문장 + 핵심 개념 한 문장(200자 이내)**을 주고 곧바로 역질문으로 이어 가게 한다. 모델이 정의를 빼먹으면 한 번 다시 부른다(`guardrail_define_missing`, 그래도 없으면 역질문만 내고 기록). 두 문장 모두 학생이 쓴 낱말에 대한 것이어야 하고, 이유·결론·개념 관계·영향 서술과 세 문장 이상, 교안 28자 베끼기는 버린다. 생각을 묻는 질문은 이전처럼 한 문장 정의만 허용한다.

## 외부 지식 질문 (선택)
교안만으로는 질문 수준에 맞는 되물음이 얕아지는 문제를 위해, **교안 분석 때 한 번** 교안 밖 분야 지식으로 탐구 지점을 더 만든다. 수업 중에는 검색도 추가 모델 호출도 없어 답이 느려지지 않는다.
- 만드는 곳: `lesson_models.build` 뒤에 `lesson_model.expand`(최대 `NIT_RESEARCH_MAX_CALLS`=3회). 실패해도 지식 모델 빌드는 성공한다. 다시 만들기를 눌러야 기존 교안에도 생긴다
- 모드 `NIT_RESEARCH_MODE`: `model`(기본, 모델의 분야 지식, 출처 없음) · `search`(`NIT_SEARCH_URL`·`NIT_SEARCH_API_KEY`의 검색 API, Firecrawl `https://api.firecrawl.dev/v2/search`와 Tavily식을 지원로 개념별 메모를 모아 출처 URL과 함께 제안, 45초 예산) · `off`
- 외부 탐구 지점은 개념에 걸린 질문 한 문장 + 교수자용 `basis`(120자) + 출처. 처음엔 `inferred`이고 **교수자가 확정한 것만** 쓰인다. 출처 없는 항목은 패널에 경고가 붙는다
- 수업(코스)별 스위치 `PUT /v1/courses/{id}/research`, 기본 꺼짐. 켜도 학생에게 외부 사실을 알려 주지 않고 질문만 날카로워진다(가드레일 I26)

## 다음에 할 만한 것 (명세 §15~16)
- 시범 수업 후 §13 지표 측정(grounded 비율, 관계 서술 0건, 최종 질문 도달률)과 임계값 조정(`CONFUSION_PROPOSAL`, `STALL_PROPOSAL`)
- 교수자 보드에 처음→최종 질문과 사고 흐름 표시(MVP 이후, 평가로 오해될 위험 검토)
- P4 과목 단위 개념 연결

## 명세와 다르게 정한 점
- 저장: 지식 모델 JSON은 R2 대신 DB(`lesson_models.model_json`, sha256 기록). 수백 KB 이내라 트랜잭션·리뷰 연동이 단순해서. 필요하면 `private_store`로 옮기면 됨.
- inferred 관계·seed의 evidence_ids: 명세 예시는 `[]`지만 §12("서명된 근거 없이는 만들지도 쓰지도 않는다")에 맞춰 끝점 개념의 근거를 물려받게 함.
- 턴별 코치 기록은 새 테이블 대신 `latest_coaching_json.turn_log`에 누적(쿼리 예산 유지). 학생 원문은 기존 questions/revisions에만 있음.
- "헷갈려요"는 제품에서 빠져 있어 기존 `slide_confusions` 데이터(페이지 단위)만 집계에 씀.
- "학생이 자주 제안한 신규 개념" 환류는 학생 원문 저장 금지 원칙과 충돌해 미구현(개념 적중·seed 정체 횟수만 집계).
