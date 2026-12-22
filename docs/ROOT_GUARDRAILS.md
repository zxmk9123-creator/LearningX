# 루트 가드레일·컴플라이언스 (v1)

## 원칙

**모델은 제안만 하고, 판정은 플랫폼(루트)이 내린다.**

- 어떤 모델이 호출되든 학생과 교수자가 보는 문장, 수준, 적합성 판정은 루트 규칙을 통과한 것만 나간다.
- `auto` 라우팅으로 모델이 바뀌어도, 공급자가 멈춰도 판정은 같아야 한다.
- 이 보장은 프롬프트로 모델에게 부탁해서 얻는 게 아니다. 루트 코드가 강제한다. 프롬프트는 제안의 품질을 높이는 보조 수단일 뿐이다.

## 판정 우선순위 (위에서 결정되면 아래는 실행하지 않음)

| 순서 | 단계 | 코칭 (수준·역질문) | 적합성 |
|---|---|---|---|
| 1 | 결정론 차단 규칙 | 질문 형식 아님, 정보 조회 등 → `suitability_blocked` (모델 호출 없음) | `rule_reasons` — 저장된 판정보다 항상 우선 (`effective_check`) |
| 2 | **결정 원장** `root_judgments` | 같은 맥락에서 같은 질문 → 저장된 결정을 그대로 재생 (모델 호출 없음) | 같은 교안 맥락에서 같은 질문 → 저장된 판정 재생 |
| 3 | 근거 권한 검사 | 교수자 서명 근거 없음, 승인 안 된 쪽 인용 → 고정 폴백 | — |
| 4 | 모델 제안 | 역질문의 안전 규칙(I4·I15·I16) → 수준 규칙 순으로 검증한 뒤에만 채택하고 원장에 기록. 형식 어긋남(I27)은 보정하거나 그 부분만 버린다 | 스키마·이유 코드 검증 뒤 채택하고 원장에 기록 |
| 5 | 실패 | 역질문이 안전 규칙을 어겼거나 JSON·역질문 자체가 없을 때만 고정 폴백 문구 + **판정 보류**. 원장에 기록하지 않음 | 재시도 후 `check_unavailable`. 원장에 기록하지 않음 |

## 결정 원장 키

`sha256(종류, 루트 정책 버전, 맥락 지문, 정규화한 질문)`

- **정규화:** NFKC, 연속 공백을 하나로, 끝의 물음표·마침표 제거.
- **코칭 맥락 지문:** 교안 ID와 sha256, 서명 근거 집합 지문, 코스 정책, 교수자 승인 여부, 학습목표 프로필 버전, 고쳐 쓰기일 때는 이전 턴 대화 지문(턴 목록·단계·탐구 지점 포함), 사고 발전형 모드와 수업 지식 모델 버전(`lesson_model_version`).
- **적합성 맥락 지문:** 교안 ID, 코스명, 쪽, 학생이 선택한 인용, 학습목표.
- **코칭 루트 정책 버전** = `nit_coaching_v1 + coaching-prompt-v9 + level-rubric-v1 + guardrails-v5 + thinking-v10`
- **적합성 루트 정책 버전** = `suitability-v1 + suitability-prompt-v1`
- **규칙을 하나라도 바꾸면 해당 버전을 올린다.** 그러면 원장이 새로 시작되어, 옛 결정이 새 규칙 아래에서 재생되지 않는다.

## 불변식

| # | 불변식 | 강제 위치 | 검증 테스트 |
|---|---|---|---|
| I1 | 같은 맥락의 같은 질문은 모델이 바뀌어도 같은 수준과 같은 역질문을 받는다 | `learningx/judgments.py`, `classroom._coach` | `RootLedgerTests.test_any_model_after_the_first_decision_is_not_asked` |
| I2 | 공급자 장애 중에도 이미 결정된 질문은 같은 결정을 받는다 | 원장 조회가 모델 호출보다 먼저 | `test_a_provider_outage_still_replays_the_decision` |
| I3 | 수준 단서가 있는 질문은 모델과 무관하게 같은 단계로 판정된다 (이유·영향·비교·관계·적용 → 중간, 기준 판단·선택·설계 → 깊은, 정의·지칭·구성·사실 → 얕은) | `runtime/level_rules.py` | `RepeatedModelDriftTests` |
| I4 | 학생에게 가는 모델 문장은 한국어 질문 한 문장이다. 정답·해설·결론 암시, 모델 자기언급, 학생 질문 되풀이, 교안 원문 복사, URL은 없다 | `runtime/guardrails.py`, `validate_model_response` | `GuardrailTests` |
| I5 | `feedback` 필드는 루트 고정 문구만 쓴다. 모델 문장은 가드레일을 통과한 역질문·수준 이유·질문 틀뿐이다 | `run_coaching` | `test_feedback_is_the_fixed_root_sentence` |
| I6 | 폴백은 수준을 빌리지 않는다 (판정 보류). 원장에도 남지 않는다 | `_fallback`, `judgments.coaching_decision` | `test_unassessed_level`, `test_fallbacks_are_not_decisions` |
| I7 | 같은 교안 맥락의 같은 질문은 적합성 판정이 바뀌지 않는다. 결정론 규칙은 언제나 우선한다 | `suitability.run`, `effective_check` | `test_the_root_ledger_keeps_a_verdict_whichever_model_answers_next` |
| I8 | 맥락(교안·근거·학습목표 버전)이 바뀌면 새로 판정한다 | 맥락 지문 | `test_another_class_material_decides_afresh`, `test_a_different_lesson_gets_its_own_verdict` |
| I9 | 모델 호출은 temperature 0과 고정 seed로 한다 (`NIT_LLM_SEED`, 기본 7). seed를 거부하는 공급자에게는 seed 없이 1회만 다시 호출한다 | `runtime/gateway.py` | `GatewayTests` |
| I10 | 학생·교수자 화면은 화이트리스트 필드만 받는다. 모델 이름과 원판정은 운영 기록에만 남는다 | `_student_coaching`, 보드 직렬화 | `test_classroom` (model_observability 미노출) |
| I11 | 수준 이유(`level_reason`)는 최종 수준을 학생에게 직접 말하는 해요체 한 문장이다(80자 이내, 물음표·3인칭·정답 암시 없음). 모델 이유가 다른 수준을 말하거나 규칙에 어긋나면 규칙 단서 이유(`RULE_REASONS`), 단서가 없으면 수준 문장(`TIER_REASONS`)을 쓴다. 검증된 판정에는 언제나 이유가 붙는다 | `_clean_reason`, `_reason_for` | `test_coaching_phase2.ReasonTests` |
| I12 | 질문 틀(`question_frames`)은 빈칸(`___`)이 있는 질문 최대 2개이며, 빈칸을 채워 루브릭으로 판정했을 때 학생 질문보다 높은 수준이어야 한다. 같은 수준·단서 없음·명령형("~해 보세요?")·빈칸 없음·정답 암시·학생 질문 되풀이는 버리고, 남는 틀이 없으면 고정 템플릿을 쓴다 | `_clean_frames`, `_frames_above`, `guideFor` | `test_coaching_phase2.FrameTests` |
| I13 | 고쳐 쓰기에는 같은 질문의 이전 턴(처음 질문, 직전 질문, 직전 역질문·수준)을 서버 기록에서만 넘긴다. 직전 역질문을 그대로 되풀이하면 거절한다. 대화 지문이 원장 맥락에 들어가 다른 대화 뒤의 같은 문장은 새로 판정한다 | `_coaching_history`, `_conversation`, `classroom._coach` | `test_coaching_phase2.ConversationTests` |
| I14 | (사고 발전형) 학생에게 가는 `reflection`은 학생이 한 말을 짚는 해요체 한 문장이고, 학생 발화의 낱말을 하나 이상 쓰며, 일반적인 칭찬·정답 암시·교안 관계·물음표가 없다. 규칙을 어긴 reflection은 첫 문장만 남겨 한 번 다시 검사하고, 그래도 어기면 **버린다**(화면에는 질문만 간다). 어긴 문장이 학생에게 가는 일은 없고, reflection 때문에 질문을 잃는 일도 없다 | `runtime/thinking.check_reflection`, `settle_reflection` | `test_thinking_coaching.GuardrailTests` |
| I15 | 대화의 이전 역질문과 이미 다룬 탐구 지점(seed)은 되풀이하지 않는다. 역질문은 한 문장이다 | `thinking.check_follow_up`, `check_thread` | `AppendixAScenarioTests.test_turn_3...` |
| I16 | **(폐지: 수업 지식 모델 삭제, 2026-12)** 학생이나 앞선 대화에 나오지 않은 지식 모델 관계(두 개념의 연결)를 역질문·reflection에 담지 않는다 | `lesson_model.reveal` | `test_follow_up_may_not_tell_a_relation`, `test_reflection_may_not_state_a_lesson_relation` |
| I17 | **(폐지: 수업 지식 모델 삭제, 2026-12)** 지식 모델의 모든 개념·관계·탐구 지점은 서명 근거 ID를 가진다. 개념 용어는 인용 근거에 나타나고, 추출 관계의 두 개념은 인용 근거에 함께 나타나며, 탐구 지점 힌트는 관계를 서술하지 않는 질문 한 문장이다. 서명 근거가 바뀌면 그 모델은 쓰지 않는다 | `runtime/lesson_model._Builder`, `lesson_models.effective` | `test_thinking_coaching.ValidatorTests`, `test_lesson_model_review_api` |
| I18 | grounding·probe ID는 서버가 지식 모델에 있는지 확인하고, 없으면 grounded=false로 낮춘다 | `thinking.check_thread` | `test_unknown_seed_is_not_grounded` |
| I19 | 학생 화면에는 질문 수준·수준 이유·지식 모델 내용이 가지 않는다. 질문 틀은 첫 응답에서만 주고, 이후 막힘은 지원 유형(hint·compare·example·explain)으로 다룬다. `NIT_STUDENT_LEVEL_VISIBLE=1`이면 예전 수준 표시를 복원한다 | `classroom._student_coaching` | `EndpointTests.test_conversation_turns...`, `test_levels_return_with_the_transition_flag` |
| I20 | **(폐지: 수업 지식 모델 삭제, 2026-12)** 지식 모델 환류는 지식 모델 ID별 횟수만 저장한다. 학생 원문은 저장하지 않으며, 바뀐 우선순위·헷갈리는 개념은 교수자가 반영해야 적용된다 | `lesson_models.record_turn_counts`, `feedback` | `EndpointTests.test_conversation_turns...` |
| I21 | (대화 연속성) 처음 질문과 그 안의 교안 개념(`origin`)을 둘째 턴부터 모델에 준다. 학생 말이 처음 질문과 낱말을 하나도 공유하지 않으면 `maybe_drifted`를 붙이고, 그때 역질문이 처음 질문의 낱말을 하나도 쓰지 않으면 한 번 다시 묻는다(그래도 안 되면 채택하고 `guardrail_off_origin` 기록). 모델 없이도 직전 답까지 벗어났으면 되돌아오는 고정 질문을 쓴다 | `thinking.drifted/touches_origin`, `coaching.run_coaching` | `DialogueSprintTests.test_origin_is_sent...`, `test_drifting_follow_up...` |
| I22 | (반복 방지) 지금까지 시킨 사고 활동(`done_activities`)과 아직 안 한 활동(`next_activities`)을 주고, 직전 역질문과 글자 겹침(bigram Dice) 0.8 이상이거나 최근 두 활동만 되풀이하면 한 번 다시 묻는다. 정확히 같은 역질문은 여전히 거절한다. 소프트 규칙은 마지막 시도에서는 채택하고 `soft_flags`에 남긴다 | `thinking.similar_to_previous`, `activities_of` | `test_a_reworded_repeat_is_a_soft_signal`, `test_same_kind_of_thinking_again...` |
| I23 | (오개념·단계별 지원) 학생 말이 교안·교수자 확인 오개념과 어긋나 보이면 모델이 `concern=misconception`으로 표시하고 비교·반례·사례를 질문으로 던진다. 지원 메시지(`support`)는 hint/compare/example/explain/define 중 서버가 허용한 유형만, 해요체 140자 이내 서술(물음표 없음)이며 근거 ID는 승인된 것만 쓴다. hint/compare/example은 교안 관계를 알려 주지 않고, explain은 막힘이 2번 이어지거나 같은 오개념이 반복될 때만, 서명 근거 쪽수를 달고 근거를 베끼지 않아야 한다. define(개념 짚기)은 매 턴 허용하되 학생이 방금 쓴 낱말의 뜻만 100자 이내 한 문장으로 쓰고, 이유·결론·관계·영향 표현은 버린다. 규칙에 어긋난 지원은 버려도 대화는 계속된다 | `thinking.support_allowed/check_support` | `test_support_is_limited...`, `test_explanation_needs...`, `test_support_that_tells...` |
| I24 | (실제 발전) 모델은 Paul-Elder 기준(정확성·관련성·논리·깊이)과 직전 발화 대비 변화(`first/improved/same/regressed`)를 `thread.progress`로 낸다. 값이 이상하면 `unknown`/없음으로 기록하고 대화는 계속한다. 최종 질문은 오개념 표시가 남았거나 `regressed`이면 교수자 전달을 제안하지 않는다 | `thinking.clean_progress`, `final_proposal` | `test_progress_is_read...`, `test_a_question_is_not_proposed...` |
| I25 | (마무리) 역질문이 3번 이어진 뒤(`REFRAME_AFTER`) 학생에게 처음 질문을 다시 써 보게 한다. 모델이 따르지 않으면 한 번 다시 묻고, 그래도 안 되면 고정 질문(`REFRAME_PROBE`)으로 대신한다. 학생이 이미 최종 질문을 썼거나 이미 한 번 물었으면 다시 묻지 않는다. 모델이 없어도 같다 | `thinking.reframe_due`, `coaching.run_coaching`, `_thinking_fallback` | `test_closing_reframe_after_a_few_follow_ups` |
| I26 | **(폐지: 수업 지식 모델 삭제, 2026-12)** (외부 지식) 교안 밖 분야 지식은 **질문을 더 깊게 만드는 데만** 쓴다. 교안 분석 때 미리 만든 외부 탐구 지점(`origin=external`)은 교안 개념에 걸려 있어 서명 근거 ID를 그대로 갖고, 질문 한 문장이며 외부 사실·수치·연도를 서술하지 않는다. 교수자가 확정한 것만, 그 수업이 외부 지식을 켠 경우에만 코칭에 들어가고(기본 꺼짐), 수업 중에는 검색하지 않는다. 학생 화면에는 외부 내용이 가지 않으며 `basis`는 모델에게만 가고 옮겨 쓰면 검증에서 막힌다 | `lesson_model.expand/for_course`, `lesson_models.CourseResearch`, `classroom._coach` | `ExternalExpansionTests`, `ExternalEndpointTests` |
| I27 | (형식 관용) 규칙은 **내용**과 **형식**으로 나뉜다. 내용(역질문의 정답 암시·교안 베끼기·교안 관계 서술·한국어 아님·한 문장 질문 아님·직전 역질문 반복)은 그대로 엄격하게 막고 폴백한다. 형식(여분 키, 틀린 `schema_version`, 허용 목록 밖 근거 ID, 빠졌거나 틀린 `thread`·`reflection`·`goal_relevance`)은 보정하거나 그 부분만 버린다. 근거 ID는 허용된 것만 남으므로 승인 안 된 근거 인용은 여전히 없다. 보정한 내용은 `repairs`·`soft_flags`에 운영 기록으로만 남고 학생 화면에는 가지 않는다. 재시도 때는 실패한 규칙 코드를 모델에게 알려 준다 | `coaching.validate_model_response`, `thinking.default_thread/settle_reflection`, `coaching._retry_note` | `test_form_slips_never_cost_the_student_the_turn`, `test_an_answer_hint_in_the_question_still_falls_back`, `test_the_retry_names_the_rule_that_failed` |
| I28 | (답 누설 방지) ① 코치의 말(역질문·도움말)에 교안 블록의 28자 이상이 그대로(띄어쓰기·문장부호·대소문자 무시) 들어 있으면, 앞뒤에 다른 말을 붙였어도 거절한다. ② 두 개념의 관계를 말했는지 볼 때 "이미 말한 것"은 **학생이 쓴 말**만 센다. 코치가 앞서 던진 질문 속 개념은 세지 않는다(학생 말을 짚는 `reflection`만 예외: 학생이 코치가 쓴 용어로 바꿔 말하는 경우가 있어서). ③ 직접 설명(`explain`) 도움말은 근거 ID를 달았다는 것만으로 통과하지 않는다. 인용한 블록의 낱말로 이루어져 있어야 하고(2글자 조각 20% 이상), 문장이 말하는 개념 관계는 인용한 블록이 직접 담은 관계여야 한다(추론 관계·다른 블록의 관계는 버린다) | `guardrails.copied_span/grounded_in`, `lesson_model.revealed_relations`, `thinking.check_follow_up/check_support` | `test_leak_guards` |
| I29 | (품질·운영) ① 역질문이 학생 질문과 80% 이상(글자 2개 조각 기준) 겹치면 되돌려주기로 보고 거절한다(학생 질문이 8자 미만이면 겹침은 보지 않는다). ② `reflection`은 학생이 쓴 주제 낱말(앞 두 글자 기준, 그런·어떻·우리 같은 기능어 제외)을 하나 이상 써야 한다. 학생이 주제 낱말을 쓰지 않았으면(예: "왜 그런가요?") 따지지 않는다. 어기면 I27에 따라 응답을 버리지 않고 그 문장만 생략한다. ③ 재작성 요청에는 걸린 규칙 코드와 바꿀 점을 알린다(`RETRY_HINTS`, 고정 문구만이며 모델이 쓴 말은 싣지 않는다). ④ 거절된 시도의 규칙 코드는 모두 턴 기록(`rej`)에 남고, 교수자 전용 `coaching-paths`가 규칙별 걸린 턴 수·비율, 기본 질문 대체율(`fallback_rate`), 재시도로 살아난 턴(`retry_recovered`)을 보여 준다. 학생 화면에는 나가지 않는다 | `guardrails.followup_violation`, `thinking.echoes_student`, `coaching.retry_note`, `classroom.coaching_paths` | `test_p2_quality`, `EndpointTests.test_faculty_sees_which_rules_turned_attempts_away_and_the_retry_names_the_rule` |
| I30 | (자율성) 모델에게 꼭 필요한 것은 역질문 하나다. ① 응답은 앞뒤에 글이 붙은 JSON, 코드 블록, 출력 한도로 끝이 잘린 JSON(질문까지 온 경우), 질문만 쓴 글(사고 대화에 한함)도 읽는다. 질문 키 이름이 달라도(`question` 등) 받는다. ② 질문의 형식은 고쳐 쓴다(줄바꿈·``` 제거, 물음표가 여럿이면 첫 질문만, 180자를 넘으면 첫 문장만). 고친 뒤의 질문에 안전 규칙(교안 베끼기·답 누설·되돌려주기·URL)을 그대로 적용한다. ③ 빠진 키·덧붙은 키는 이름만(`schema_keys`) 기록하고, 모델이 쓴 값은 기록하지 않는다. ④ 모델 답을 쓸 수 없을 때(검증 실패·시간 초과·모델 없음)도 학생이 쓴 낱말(교안 개념이면 그 이름)로 만든 질문(`FOCUS_PROBES`)을 낸다. 같은 안전 규칙을 통과해야 하고 이미 한 질문은 반복하지 않는다. 쓸 낱말이 없으면 일반 질문, 막힘이면 막힘 질문을 쓴다. 학생 화면에는 `repairs`·`schema_keys`·`contextual`이 나가지 않으며 교수자 `coaching-paths`에 `repairs`·`schema_keys`·`contextual_fallbacks`로 집계된다 | `coaching._json_object/_tidy_question/_thinking_fallback`, `thinking.contextual_probe` | `test_autonomy`, `EndpointTests.test_form_repairs_and_contextual_fallbacks_are_counted_for_operators_only` |
| I31 | (대기 시간) 학생 코칭 한 번(판정+응답)은 **최대 60초**(`NIT_COACH_TURN_S`, `NIT_LLM_COACH_CEILING` 기본 60)만 기다린다. 모델 호출 한 번은 20초(`NIT_LLM_ATTEMPT_TIMEOUT`)까지만 기다리고, 느리거나 일시 오류(408·425·429·5xx·연결 오류·시간 초과)이면 1초부터 두 배씩(최대 8초) 쉬고 **다른 모델로 바꿔 새로 부른다**(`NIT_LLM_FALLBACK_MODELS`에 쉼표로 적은 모델을 돌아가며, 없으면 같은 모델을 다시 부르고 앞의 라우터가 다른 공급자로 보낸다). 요청 자체가 틀렸거나 키를 받지 않는 경우(400·401·403·404·405·413·422)만 바로 멈춘다. `ANTHROPIC_API_KEY`가 있으면 Claude를 먼저 한 번(최대 15초 `NIT_CLAUDE_TIMEOUT`, 같은 마감 안에서) 부르고, 어떤 이유로든 실패하면 위 방식으로 넘어간다. 판정과 응답은 한 턴의 마감 시각(`turn_deadline`)을 함께 쓰며, 마감에 닿으면 맥락형 대체 질문(I30)을 내거나 실패(503)를 돌려준다. **모델을 부르기 전에 DB 연결을 풀에 돌려주고**(`classroom._free_connection`: 판정 기록을 커밋한 뒤 호출, 끝난 뒤 새로 잡음) 모델 대기 동안 연결을 쥐고 있지 않는다. 학생 화면은 75초까지 기다린 뒤 실패 안내와 함께 **"다시 보내기" 버튼**을 보여 주며, 같은 글이 새 호출로 다시 나가고(판정이 이미 저장되어 있으면 판정은 건너뜀) 학생 말풍선은 두 번 그려지지 않는다. 적합성 검사처럼 임대 시간이 짧은 호출은 이 방식을 쓰지 않고 시간 초과 뒤 한 번만 더 부른다(`NIT_LLM_BUDGET`, 기본 75초). 수업 지식 모델 생성은 다시 부르지 않는다. 학생 화면에는 대기 시간·모델 이름이 나가지 않으며 교수자 `coaching-paths`에 `latency_ms`(p50·p90·최대)·`model_retries`·`extra_model_calls`·`timeouts_lost`·`served_models`로 집계된다 | `runtime/gateway.generate`, `engine_adapter.coach_question`, `classroom._coach/_free_connection`, `qu-student.js showOutage` | `test_llm_budget`, `test_coach_wait`, `EndpointTests.test_model_waiting_time_and_retries_are_counted_for_operators_only`, `smoke.mjs`(다시 보내기) |
| I32 | (정의 후 역질문) 학생이 낱말의 뜻만 묻는 간단한 질문("X가 뭐예요?", 40자 이내, 왜·어떻게·차이·사례를 함께 묻지 않음)이면 코치는 `support.type=define`으로 뜻 한 문장 + 핵심 개념 한 문장(합쳐 200자 이내)을 먼저 주고 그 뒤에 학생 자신의 생각을 끌어내는 역질문을 한다. 정의는 학생이 쓴 낱말에 대한 것이어야 하며, 이유·결론·개념 사이의 관계·영향, 세 문장 이상, 교안 28자 베끼기는 버린다. 정의가 빠지면 한 번 다시 부르고 그래도 없으면 역질문만 낸다. 생각을 묻는 질문에는 적용하지 않는다(뜻 한 문장만 허용하는 기존 define 규칙 그대로) | `thinking.simple_definition_question`, `thinking.check_support(simple=True)`, `coaching.run_coaching` | `SimpleDefinitionTests` |

## 운영 관측 (저장 코칭 JSON)

- `decision_source`: `model_proposal_accepted`(이번에 채택) 또는 `ledger`(재생).
- `root_policy`: 판정에 쓰인 루트 정책 버전.
- `level_basis`: `rule:<단서>`, `model`, 또는 원장에서 재생한 경우 원래의 근거.
- `model_observability.model`, `model_observability.model_level`: 이번 호출의 모델과 그 모델의 원판정. 재생된 결정에는 없음.
- `repairs`: 보정한 형식 어긋남(`extra_keys`, `evidence_ids_trimmed`, `schema_version` 등). `soft_flags`: 버린 reflection(`reflection_dropped:<코드>`)·기본값으로 바꾼 thread(`thread_defaulted:<코드>`).
- `model_errors`: 거절 사유 코드. 예: `InvalidModelOutput: guardrail_answer_leak`. 모델 원문은 기록하지 않는다.

## 변경 절차

1. 규칙, 프롬프트, 가드레일 중 무엇이든 바꾸면 해당 버전 상수를 올린다. 코칭은 `PROMPT_VERSION`, `RUBRIC_VERSION`, `GUARDRAIL_VERSION`, 적합성은 `POLICY_VERSION`, `MODEL_PROMPT_VERSION`이다.
2. 불변식 표의 테스트를 함께 갱신하고, 전체 테스트를 통과시킨다.
3. 배포한 뒤 운영 반복 측정을 한다. 수준별 질문을 5번씩 보내 같은 결정이 나오는지 확인한다.

## 알려진 한계

- 원장은 **같은 질문**(정규화 후 동일)을 보장한다. 단서가 없으면서 표현이 크게 다른 질문은 처음 받을 때 모델 제안을 따른다.
- 원장 결정을 되돌리려면 정책 버전을 올리거나, 해당 키를 운영자가 지운다.
