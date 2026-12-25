# 대시보드 API (v3 판정 기준)

v3 문서 12장의 20개 범주와 거리 m 위에서 학생·교수자 대시보드를 만든다. 범주 판정(재구축 2단계, `classroom._with_turn`)이 턴마다
범주 코드를 `turn_log`의 `cat`에 남기고 대시보드는 그것으로 계산한다. 모델이 없거나 판정 보류인 턴과 판정 이전에 쌓인 행에는 `cat`이 없어
"예전 기준(legacy)"으로 다룬다. 대시보드의 범주 표(`question_categories.py`)는 판정의 표(`nit_engine/runtime/categories.py`)와 같아야 하며,
테스트가 코드·순서·수준·거리·사유를 비교한다.
범주·수준·거리 표는 `backend/learningx/question_categories.py` 한 곳에 있고, 범주 코드는 정답지(PR #130)와 같다.

## 계산 규칙

| 항목 | 규칙 |
| --- | --- |
| 수준 | 범주에서 서버가 파생한다. 얕음 6, 중간 4, 깊음 6. 질문이 아닌 4개는 수준 없음 |
| 거리 | 얕음 +100m, 중간 +200m, 깊음 +300m. 질문이 아닌 말과 판정 못 한 턴은 0m |
| 도착 | 전진한 질문 10개째에서 도착. 도착 뒤 질문은 기록만 하고 거리를 더하지 않는다 |
| 사유 코드 | 진술 `statement`, 요청 `request`, 이해 부족 `understanding_gap`, 해당 없음 `off_topic`, 판정 못 함 `unjudged` |
| 안내 문구 | 전진하지 않은 턴은 모두 "질문으로 판정되지 않아 전진하지 못했습니다" (결정 ③) |
| `level` 컬럼 | 파생 수준, 전진하지 않으면 기존 값 `unassessed` (결정 ①) |
| 옛 기록 | 범주가 하나도 없는 대화는 `legacy: true`. 거리·도착·잘된 점을 만들지 않는다 |

## 학생

학생 입장 토큰으로 부른다. 자기 질문만 열리고, 제출 전에는 `409 {"code": "not_submitted"}`.
질문 여정은 몇 m 전진했는지 대신 **어떤 근거로 이동했는지**를 보여 준다(`basis`): 질문 종류(수준 안내의
칩과 같은 이름·색), 학생이 한 일, 근거 한 줄. 전진하지 않은 턴도 같은 방식으로 이유를 보여 준다.
`gain_m`·`distance_m`은 그대로 내려 주지만 화면에는 쓰지 않아도 된다.

`GET /v1/session-questions/{row_id}/dashboard`

```json
{
  "id": "…", "submitted_at": "…", "legacy": false,
  "growth": {"first": "처음 질문", "final": "제출한 질문", "change": "deeper|same|shallower|unknown",
             "message": "처음 질문보다 한 걸음 더 깊이 들어갔어요."},
  "journey": [{"turn": 1, "text": "학생 말", "coach": "코치 역질문", "advanced": true,
               "gain_m": 100, "distance_m": 100, "notice": null, "reason_code": null,
               "basis": {"label": "정의", "level": "shallow", "did": "뜻을 물었어요",
                         "why": "뜻 한 문장으로 답이 정해져요"}}],
  "ride": {"stops": [{"turn": 1, "advanced": true, "label": "정의", "level": "shallow", "from": 0, "to": 0.1667},
                     {"turn": 2, "advanced": false, "label": "진술", "level": null, "from": 0.1667, "to": 0.1667}]},
  "arrival": {"arrived": false, "questions": 3, "goal": 10, "distance_m": 600, "arrived_at_turn": null},
  "highlights": [{"criterion": "grew|beyond_understanding|own_thinking", "quote": "40자 이내 인용", "message": "…"}]
}
```

- `ride`는 "오늘의 라이딩" 그림용이다. 위치는 오늘 달린 길 전체에 대한 비율(0=출발, 1=오토바이가 멈춘 곳)이라
  화면에 거리 숫자가 필요 없다. 깊은 질문일수록 구간이 길고, 전진하지 않은 말은 그 자리의 `멈춤`이다.
- `arrival`(도착까지 남은 개수)은 학생 화면에 쓰지 않는다(제출 뒤 화면이라 "남았어요"가 실패처럼 읽힘). 값은 남겨 둔다.
- `highlights`는 좋은 질문 기준마다 최대 1개, 해당이 없으면 빠진다(빈 배열이면 칸을 숨긴다).
  - `grew`: 마지막 질문이 처음 질문보다 깊다
  - `beyond_understanding`: 중간·깊음 질문이 있다(가장 깊은 것을 인용)
  - `own_thinking`: 기대 불일치 질문, 또는 자기 생각(진술)을 말한 뒤 이어서 한 질문
- 화면에서 거리 숫자를 보여 줄지는 프런트가 정한다(값은 내려 준다).

`GET /v1/sessions/{session_id}/dashboard/me` — 이 수업에서 제출한 질문마다 처음·마지막 질문, 변화, 도착, 잘된 점 개수.

`GET /v1/sessions/{session_id}/dashboard/me/overview` — **내 질문 전체 분석**(학생 화면의 "내 질문"이 중간 목록 없이 바로 여는 대시보드).
이 수업에서 이 학생이 보낸 모든 질문(수업이 끝나면 보내지 못한 질문도)을 질문한 순서대로 한 번에 걷는다. 코칭 화면의 라이딩과 같은
계산(`classroom._with_journey`)이라 턴 번호가 질문을 넘어 이어지고, 전진한 질문 10개째가 도착이다.

- `groups`: 질문마다 `id`, `slide_page`, `submitted`, `submitted_at`, `legacy`, `first`, `final`, `change`, `moved`, `turns`
  (턴은 질문 하나의 여정과 같은 모양, `turn` 번호는 전체 기준). 옛 기준(legacy) 질문은 글만 싣고 걷지 않는다.
- `summary`: `questions`(분석에 든 질문), `turns`, `moved`, `counted`/`goal`(도착까지), `arrived`. 거리 숫자는 내려 주지 않는다.
- `growth`: 전체의 처음 질문 → 마지막 질문과 변화(걸을 턴이 없으면 `null`).
- `mix`: 수준별 턴 수(`levels`: shallow·mid·deep·none)와 질문 종류별 횟수(`kinds`).
- `ride`, `highlights`, `guide`: 질문 하나 대시보드와 같은 모양이지만 전체 턴 기준.
- 세션 토큰으로 호출할 수 있고 본인 것만 나온다.

## 교수자

`GET /v1/sessions/{session_id}/dashboard` — 집계만. 학생 글과 신원은 없다(질문 글은 기존 보드에서 본다).

- `students`: 입장·질문·제출한 학생 수
- `turns`: 수업의 모든 코칭 턴(제출 전 포함) — 20개 범주별 건수, 수준별 건수, 전진하지 않은 사유별 건수,
  대화별 "연속으로 전진하지 않은 턴" 최장 길이 분포(0, 1, 2, 3+)
- `questions`: 제출되고 숨기지 않은 질문 — 처음·마지막 수준 분포, 깊어짐·같음·얕아짐, 도착 수, 거리 중앙값·p90
- `legacy_rows`: v3 이전 판정이라 계산에서 뺀 대화 수

## 수업 분석 (교수자)

교수자만 호출한다(수업 토큰·학생 토큰은 403). 학생 글은 학생 상세에서만, 그것도 처음·마지막 문장과 고쳐 쓴 횟수만 내려 준다(코치 대화·중간 문장은 없음).
모든 응답은 `Cache-Control: no-store`. 코드는 `backend/learningx/faculty_analysis.py`, 새 표는 없다(기존 질문·고쳐 쓰기·쪽 기록에서 계산, AI 호출 없음).
반 평균·분포·도착 인원은 열린 수업이든 끝난 수업이든 모든 학생의 모든 질문(보낸 것과 안 보낸 것)으로 센다. 한 학생의 개별 내역(`/analysis/students/{number}`)만 열린 수업에서는 보낸 질문만 보여 준다. 한 학생의 거리는 학생이 자기 분석에서 본 여정과 같은 걷기 결과다.

| 요청 | 내용 |
|---|---|
| `GET /v1/sessions/{id}/analysis` | 거리·깊이 통계, 정·반·합 요약, 쪽별 혼란·호기심 순위 |
| `GET /v1/sessions/{id}/analysis/students` (화면 없음) | 입장한 학생 전원(입장 번호 순): 이름·학교 이메일(Google 로그인 학생만), 질문 수, 거리, 평균 깊이, 처음·마지막 수준, 변화 |
| `GET /v1/sessions/{id}/analysis/students/{number}` (화면 없음) | 한 학생: 질문마다 처음·마지막 문장, 고쳐 쓴 횟수, 턴별 질문 종류, 거리 변화, 슬라이드 쪽, 본인 별점·후기 |

**통계 모양**(`describe`): `sample`{`n`, `small`(n<5), `reference_only`(n<30)}, `mean`, `median`, `mode`{`bins`, `count`}(동률이면 구간 여러 개), `sd`, `min`, `max`, `q1`, `q3`,
`histogram`(거리는 100m 구간, 깊이는 0.5 구간), `normal`(곡선 점 — n≥5이고 sd>0일 때만). n이 작으면 화면에서 "표본 적음", 30 미만이면 "참고용"으로 보여 준다.

- `distance`: 학생별 누적 거리 분포 + `arrived`{`students`, `of`} + `ceiling`(질문 10개에서 도착하므로 3000m가 상한 — 상한 근처에 몰리면 정규분포와 달라짐).
- `depth.questions`: 질문 하나하나의 수준 분포(`counts`, `n`, `mean`(1~3), `median`, `mode`). `depth.students`: 학생별 평균 깊이의 분포(`describe`).
- `synthesis`: 정(처음 질문 수준 분포, `headline`), 반(`stalled_turns`, 이유별 횟수, 최장 연속 정체), 합(마지막 수준 분포, `movement`{deeper·same·shallower·unknown}, 도착 수).
- `pages`: 쪽마다 `questions`, `students`, `turns`, `understanding_gap`(이해 부족 말), `rewrites`(고쳐 쓴 횟수), `stalled`(전진 못한 턴), `stuck_questions`(고쳐 썼는데도 더 깊어지지 않은 질문),
  `confusion_score` = 이해 부족 말(두 번 셈) + 전진 못한 말 + 막힌 질문, `mean_depth`, `deep_questions`, `thin`(질문 3개 미만 — 순위는 그대로 두고 화면이 "표본 적음" 표시를 붙인다).
  `order.confusion`(혼란 점수 > 0인 쪽만, 점수↓·학생 수↓)·`order.curiosity`(질문 수↓·평균 깊이↓)는 쪽 번호 목록. 슬라이드 쪽을 모르는 질문은 `page: null`("쪽 미상")로 따로 모아 맨 뒤에 둔다.
- 고쳐 쓰기 자체는 혼란이 아니다(코치가 고쳐 쓰라고 하므로). 더 깊어지지 않은 채 고쳐 쓴 질문만 혼란으로 센다.
- `truncated`: 질문이 읽기 한도(2000행)에 닿으면 참.

### 교수자 화면 (수업 대시보드)

`teacher.html#dashboard/{수업 id}[/탭[/학생 번호]]` — 탭: 수업 한눈에(기본) · `students` · `map` · `stats` · `reviews`. 수업 중에도 종료 뒤에도 같은 화면이고,
내 수업의 「지난 수업 결과」와 수업 중 화면의 「수업 대시보드 보기」가 여기로 온다(예전 `#end/…` 주소도 여기로 보낸다).
탭마다 필요한 응답만 부른다: 한눈에 = `/analysis` + `/feedback`,
질문 지도·통계 = `/analysis`, 후기 = `/feedback`. 수업이 진행 중이면 15초마다 조용히 다시 불러오고(숨긴 탭에서는 멈춤, 숫자가 같으면 다시 그리지 않음),
끝난 수업은 한 번만 부른다. 「이미지로 저장」은 학생 화면과 같은 캡처 모듈(`qu-capture.js`)로 지금 탭을 이 기기에만 저장한다.
CSV 내려받기 버튼은 없앴다(서버의 `GET /v1/sessions/{id}/export`는 그대로 남아 있다).
- 미리보기: `frontend/tools/faculty-preview/index.html?tab=overview|students|student|map|stats|reviews`(백엔드 없이 `sample.json`, 실제 API 응답 모양).

## 질문 수준 안내 (학생 대시보드의 작은 곁 카드)

학생 질문 대시보드 응답에 `guide`로 함께 내려간다(한 번 불러 한 페이지를 채운다). 교수자 화면용으로
`GET /v1/sessions/{session_id}/dashboard/guide`도 있다. 내용은 `question_categories.level_guide()` 한 곳에서 나온다.

작은 벤다이어그램(원 세 개: 얕음·중간·깊음, 원 밖: 질문이 아닌 말)에 범주 칩만 놓고,
칩이나 수준 이름에 마우스를 올리면 근거 한 줄(`tip`, 30자 이내)을 보여 준다.

```json
"guide": {
  "version": "v3-ch12",
  "levels": [{"level": "shallow", "label": "얕음", "gain_m": 100, "tip": "답이 하나로 정해진 질문",
              "categories": [{"code": "verification", "label": "확인", "tip": "맞다·아니다로 답이 끝나요"}]}],
  "center_tip": "질문이 여러 개 섞이면 가장 깊은 쪽으로 봐요",
  "outside": {"tip": "질문이 아니라서 전진하지 않아요", "categories": [ … ]}
}
```

예시 화면(한 페이지 학생 대시보드): `docs/images/student-dashboard-example.png`.

## 프런트엔드

- `frontend/assets/qu-dashboard.js`: `QU.dashboard.render(container, data, {course})` — 위 응답 하나로 한 페이지를 그린다.
  CSP 규칙(인라인 스타일·HTML 문자열 금지)을 지키고 SVG 속성과 클래스만 쓴다.
- `frontend/assets/qu-dashboard.css`: 수준 색(`--qd-shallow/mid/deep`), 900px 이하에서 한 열.
- `QU.dashboard.renderOverview(container, data, {course})` — 내 질문 전체 분석 한 페이지(한눈에 보기, 질문 줄을 나누지 않은 한 목록의
  질문 여정(질문이 아닌 말은 직전 질문 아래 한 단계 안쪽 글머리), 라이딩, 질문 종류 분포, 잘된 점, 질문 수준 안내).
- `student.html`·`qu-student.js`: "내 질문 분석"(코칭 화면), 제출 화면의 "내 질문 전체 분석 보기", 여러 개 보내기 뒤 코치 메시지의
  같은 버튼, 수업이 끝난 뒤의 입장 모두 `screen-dashboard`를 바로 연다. 예전의 "내 질문" 목록 화면(`screen-mine`)은 없다.
  수업이 끝나면 "닫으면 다시 볼 수 없어요" 안내와 "다른 수업에 입장하기"가 이 화면에 붙는다.
- 미리보기: `frontend/tools/dashboard-preview/index.html`(백엔드 없이 `sample.json`으로 그림, `?view=overview`는 `overview.json`).
  로컬에서 `cd frontend && python3 -m http.server` 후 `/tools/dashboard-preview/` 열기.

## 수업 평가 (별점·후기)

수업이 끝난 뒤 학교 계정(Google)으로 입장한 학생이 별점(1~5, 필수)과 후기(선택, 500자)를 남긴다. 익명 입장 학생은 평가 단계 없이
바로 분석으로 넘어가고, 서버도 익명 학생의 평가는 403으로 막는다. 코드는 `backend/learningx/feedback.py`, 표는 새 표 `session_feedback`
(수업·학생당 1행, 다시 보내면 같은 행을 고친다. 마지막 값만 센다).

| 요청 | 누가 | 내용 |
|---|---|---|
| `POST /v1/sessions/{id}/feedback` | 학생(수업 토큰 허용) | `{rating, comment?}`. 수업이 `CLOSED`일 때만(아니면 409). 평점 범위·후기 길이는 422 |
| `GET /v1/sessions/{id}/feedback/me` | 학생(수업 토큰 허용) | `{eligible, closed, submitted, required, rating, comment}`. `required`가 참이면 분석 전에 평가 화면을 연다 |
| `GET /v1/sessions/{id}/feedback` | 교수자 | 평균·별 분포·응답 수·응답률(학교 계정 학생 중)과 후기 목록(이름·학교 이메일·점수·시각) |
| `GET /v1/courses/{id}/ratings` | 교수자 | 수업별 평균·응답 수와 과목 전체 평균(별점 하나를 한 번씩 센다 — 응답이 많은 수업이 더 무겁다) |

- 평균은 저장하지 않고 읽을 때마다 별점 행에서 계산하므로 새 별점·고친 별점이 다음 응답에 바로 들어간다.
- 후기 본문은 로그·감사 기록·오류 메시지에 남기지 않는다(감사 기록은 "누가 언제 평가했다"만).
- 평가 화면 순서: 수업 종료 → (학교 계정 학생) 별점 화면 → 내 질문 전체 분석. 이미 평가했으면 곧바로 분석. 다시 입장해도 별점이 없으면
  평가 화면부터 시작한다. 이 순서는 화면(`showDashboard()`)이 지키며, 서버가 분석 API를 막지는 않는다(확인 호출이 실패하면 분석을 그대로 연다).
- 학생 화면의 안내 문구는 "별점과 후기는 내 이름·학교 이메일과 함께 교수자에게 전달돼요"이며, 입장 화면과 교수자 화면의 역할 카드에도 같은 내용이 있다.

## 내 질문 분석 결과 (`insights`)

`GET /v1/sessions/{id}/dashboard/me/overview` 응답에 `insights`가 들어간다(보낸 말이 없으면 `null`). 코드는 `backend/learningx/student_insights.py`.
판정 결과(질문 종류·깊이)와 학생 본인의 말만으로 정해진 규칙에 따라 계산한다. 모델 호출과 추가 SQL이 없고, 같은 입력은 항상 같은 문장을 만든다.
다른 학생과의 비교는 넣지 않는다.

| 키 | 내용 |
|---|---|
| `sample` | `{questions, turns, small}` — 질문으로 인정된 말이 3개 미만이면 `small`(습관을 읽지 않음) |
| `patterns` | 최대 4개 `{code, title, detail}` — 깊이 추세, 확인형 시작, 한 종류 반복, 생각 말하기, 멈춘 구간, 고쳐 쓰기 등. 숫자는 모두 센 값 |
| `buildup` | `{trend, ups, downs, stairs, first_deep_turn, peak, steps[{turn, level, label}], message}` — 말마다 막대 하나(질문이 아닌 말은 점) |
| `review` | `{strengths[], gaps[]}` 각 최대 4개 — 원칙(키워 가기 · 이해를 넘어서기 · 내 생각에서 출발하기 · 질문으로 묻기 · 다양하게 묻기)별로 제목·근거 숫자·학생 본인의 말 인용. 아쉬운 점에는 `why`(왜 중요한지)가 붙는다 |
| `actions` | 1~3개 `{code, moment, title, how, kind, frame}` — 다음 수업 때 할 행동과 써 볼 질문 틀(안 써 본 종류에서 고름, 빈칸은 `…`) |

- 좋은 점·아쉬운 점은 근거가 있을 때만 나온다. 받을 칭찬이 없으면 `strengths`가 비고, 지적할 것이 없으면 `gaps`가 빈다(화면이 한 줄로 알린다).
- 화면은 `insights`가 있으면 기존 「잘된 점」 카드를 이 분석 카드들로 바꿔 그린다. 한 질문만 보는 화면(`/session-questions/{id}/dashboard`)에는 아직 없다.

### 깊이 태그 (`change` · `change_label`)

`change`·`level`·`change_label`·`growth`는 서버가 계속 계산해 내려주지만 학생 화면은 더 이상 그리지 않는다(질문별 태그와 「오늘의 성장」 카드 삭제). 값은 서버가 `change`(`deeper` · `same` · `shallower` · `single` · `unknown`), `level`(마지막 질문의 깊이),
`change_label`로 정해 준다. 화면은 `change_label`이 있을 때만 태그를 그린다.

| 상황 | 태그 |
|---|---|
| 처음보다 깊어짐 | 더 깊어졌어요 |
| 처음보다 가벼워짐 | 범위를 좁혔어요 |
| 처음과 끝이 같은 깊이 — 따져 묻는 질문 | 깊이를 지켰어요 |
| 같은 깊이 — 이유·비교 질문 | 같은 깊이에서 다듬었어요 |
| 같은 깊이 — 확인 질문 | 아직 확인하는 질문이에요 |
| 처음과 끝은 같지만 중간에 더 깊어졌다가 돌아옴 | 중간에 깊어졌다 돌아왔어요 |
| 질문을 한 번만 보냈거나, 마지막 말이 질문이 아님 | (태그 없음) |

예전에는 처음과 마지막 깊이가 같기만 하면 "깊이를 지켰어요"가 붙어, 한 번만 보낸 질문이나 확인 질문에도 나왔다.



## 교수자에게 보내는 질문 (학생)

- 학생은 수업당 질문 **한 개**만 보낼 수 있고, 보낸 뒤에는 바꿀 수 없다. 보낼 수 있는 질문은 깊이가 가장 깊은 단계로 판정된 질문뿐이다.
- `POST /v1/sessions/{id}/questions/submit-batch`는 항목이 정확히 1개여야 한다(`409 one_question_only`).
- `POST /v1/session-questions/{id}/submit`와 위 배치는 같은 검사를 쓴다: `409 not_deep`(깊은 질문이 아님), `409 one_per_class`(이미 하나를 보냄), 그리고 기존의 `stale_revision` · `not_eligible` · `check_pending` · `policy_changed`.
- 질문 응답과 `GET /v1/sessions/{id}/mine`의 각 항목에 `deep`(참/거짓)이 들어 있다. 학생 화면은 `deep`이 참이고 적합성이 `eligible`인 질문만 목록에 올린다. 수준 이름은 학생 응답에 담지 않는다.
- `classroom.SEND_ONE_DEEP`(기본 `True`)가 이 규칙의 스위치다. 테스트에서 질문을 많이 보내 두거나 급히 되돌려야 할 때만 끈다.
- 수업 화면의 쪽별 질문 색인(학생·교수자)은 없앴다. 서버의 `index`와 `index_version` 응답은 그대로이고, 화면은 슬라이드 위의 표시에만 쓴다.

## 교수자 화면: 학생 한 명씩 보는 화면은 없다

- 대시보드 탭은 수업 한눈에 · 질문 지도 · 통계 · 후기 넷이다. 「학생별」 탭과 학생 한 명의 상세 화면은 없앴다.
- `/analysis/students`와 `/analysis/students/{number}`는 서버에 남아 있지만 화면이 쓰지 않는다. 반 평균과 분포는 `/analysis`가 같은 학생별 자료로 계산한다.

## 학생 교안 열람 (쪽수 허용 없음)

교수자가 학생에게 열어 줄 쪽을 고르는 절차는 없다. 수업이 열려 있는 동안 학생은 교안의 모든 쪽을 송출 화면과 별개로 넘겨 볼 수 있고, 숨긴 슬라이드도 포함한다.

| 엔드포인트 | 규칙 |
| --- | --- |
| `GET /v1/sessions/{id}/browse/{page}` | 학생: 교안의 모든 쪽(숨긴 슬라이드 포함). 교수자: 숨기지 않은 쪽. 없는 쪽은 404, 끝난 수업은 409 |
| `PUT /v1/sessions/{id}/browse` | 없앴다(쪽 허용). 호출하면 404 또는 405 |
| `browse_pages` (세션 요약·입장·`/live` 응답) | 없앴다. 학생 화면은 송출 쪽 정보의 `total`로 1쪽부터 `total`쪽까지 만든다 |

`session_page_access` 테이블은 더는 쓰지 않는다. 기존 행은 남겨 두고 읽지 않는다.

## 역질문에 이어 쓰기 (`follows`)

`POST /v1/sessions/{id}/questions`는 선택 필드 `follows`(학생 본인의 직전 질문 id)를 받는다.

- 서버는 그 질문의 학생 말과 코치의 역질문을 **자기 기록에서** 읽어 코치와 판정 호출에 앞 대화로 넘긴다. 요청 본문에 대화 내용을 싣지 않는다.
- 이어 쓴 말은 새 질문 행으로 남는다(보낼 질문 목록·거리 계산은 그대로). 질문이 아니라 짧은 답("네, 그런 것 같아요")도 대화로 받아 코치가 지지하며 답하고, 게시판에 올리지 않는 초안으로 둔다. 거리는 늘지 않는다.
- 다른 학생·다른 수업의 id나 없는 id는 조용히 무시되어 새 질문으로 처리한다.
- 이어 쓴 행은 `latest_coaching_json.thread_of`에 앞 질문 id를 담고(학생 응답에는 나가지 않는다), 그 행을 다시 고쳐 쓸 때도 앞 대화가 함께 간다(최대 4개 질문 앞까지).
- 화면: 코치의 역질문 뒤에 새 구절을 고르지 않고 이어 쓰면 `follows`를 보낸다. 슬라이드에서 새 구절을 고르면 새 주제로 본다.

## 쪽별 질문 목록: 보낸 질문만 (`GET /v1/sessions/{id}/analysis/pages/{page}`)

교수자 화면의 쪽별 질문 목록은 **학생이 교수자에게 보낸 질문**만 이름·문구와 함께 돌려준다. 보내지 않은 질문은 목록에 없고
개수만 `not_sent`로 나간다(문구·이름·번호 없음). 쪽별 질문 수·평균 같은 반 전체 통계는 보내지 않은 질문도 그대로 센다.
화면은 `보내지 않은 질문 N개는 이름과 내용 없이 질문 개수에만 들어가요.`라고 알린다.

## 코치 답변 길이 (`답변` 칸)

서버가 `답변` 칸을 공백 포함 `ANSWER_CHARS`(220자, 휴대폰 화면 약 6줄)로 맞춘다. 모델이 더 길게 써도 문장 끝에서 자르고(문장이 반쯤
잘리지 않는다) 소프트 플래그 `clipped`를 남긴다. 첫 문장이 한도보다 길어도 칸을 비우지 않고 그 문장은 통째로 둔다. 코치 프롬프트
(`INSTRUCTION`) 문구는 바꾸지 않았다. 짚기·역질문 칸은 이 규칙의 대상이 아니다.

## 내 질문 분석 단추 (`#to-mine`)

수업 중에는 질문을 하나라도 보낸 뒤에만 보이고, 수업이 끝나면 보낸 질문이 없어도 모든 학생에게 보인다(빈 분석 화면은
"아직 보낸 질문이 없어요"로 안내).
