"""Thinking-development coaching (spec v2): lesson knowledge model + thinking dialogue.

Covers spec §13's acceptance scenarios with the Appendix A conversation (부모의 자기 이해):
- §5.3 validator: evidence, co-occurrence, no outside facts, question-form hints, stable IDs
- §7 policy: reflection picks up the student's words, one question, no repeats, no relation told
- §7.1 probe selection from the knowledge model, grounded flag verified by the server
- §10 student screen: no level, level reason, default frames or knowledge-model content
- §11 server-built turns (first + latest 7), lesson_model_version in the decision key
- no model / guest: general probes, no error
"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

TEMP = tempfile.TemporaryDirectory(prefix="learningx-thinking-")
os.environ.setdefault("DATABASE_URL", "sqlite:///" + str(Path(TEMP.name) / "test.sqlite3"))
os.environ.setdefault("NIT_JWT_SECRET", "test-only-signing-key-12345678901234567890")
os.environ.setdefault("NIT_STORAGE_DIR", str(Path(TEMP.name) / "private"))

from fastapi.testclient import TestClient  # noqa: E402

from learningx import engine_adapter as nit  # noqa: E402
from learningx import lesson_models  # noqa: E402
from learningx.api import app  # noqa: E402
from learningx.security import issue_token  # noqa: E402
from learningx.storage import Course, Material, Member, SessionLocal, User, uid  # noqa: E402

nit._modules()
import runtime.coaching as engine  # noqa: E402
import runtime.lesson_model as lm  # noqa: E402
import runtime.thinking as tk  # noqa: E402

EVIDENCE = [
    {"page": 12, "block_id": "b0034", "text": "부모의 자기 이해는 양육 태도의 일관성에 영향을 준다."},
    {"page": 12, "block_id": "b0036", "text": "양육 태도의 일관성은 자녀가 부모의 마음을 이해하는 데 도움이 된다."},
    {"page": 13, "block_id": "b0040", "text": "자녀에 대한 이해는 부모와 자녀의 긍정적 관계의 바탕이다."},
]
PROPOSAL = {
    "concepts": [
        {"term": "부모의 자기 이해", "aliases": ["자기 이해"], "summary": "부모가 자신을 아는 것",
         "evidence_ids": ["p12:b0034"]},
        {"term": "양육 태도의 일관성", "aliases": ["일관성", "일관적인 태도"], "evidence_ids": ["p12:b0034", "p12:b0036"]},
        {"term": "자녀에 대한 이해", "aliases": ["자녀의 입장"], "evidence_ids": ["p13:b0040"]},
        {"term": "긍정적 관계", "evidence_ids": ["p13:b0040"]},
        {"term": "애착 이론", "evidence_ids": ["p12:b0034"]},          # not in the lesson: dropped
        {"term": "공감", "evidence_ids": []},                          # no evidence: dropped
    ],
    "relations": [
        {"type": "influences", "from": "부모의 자기 이해", "to": "양육 태도의 일관성", "evidence_ids": ["p12:b0034"]},
        {"type": "influences", "from": "부모의 자기 이해", "to": "긍정적 관계", "evidence_ids": ["p12:b0034"]},  # no co-occurrence
        {"type": "condition_of", "from": "자녀에 대한 이해", "to": "긍정적 관계", "evidence_ids": []},
    ],
    "inquiry_seeds": [
        {"type": "counterexample", "anchor": [{"from": "부모의 자기 이해", "type": "influences", "to": "양육 태도의 일관성"}],
         "hint": "일관된 태도가 항상 긍정적인 결과로 이어질까요?", "evidence_ids": ["p12:b0036"]},
        {"type": "application_case", "anchor": ["긍정적 관계"],
         "hint": "관계가 나빠진 사례에서는 무엇을 함께 살펴봐야 할까요?", "evidence_ids": []},
        {"type": "criterion_split", "anchor": ["자녀에 대한 이해"],
         "hint": "두 요소 중 무엇이 더 큰 영향을 줬는지 어떻게 판단할 수 있을까요?", "evidence_ids": []},
        {"type": "missing_factor", "anchor": [{"from": "부모의 자기 이해", "type": "influences", "to": "양육 태도의 일관성"}],
         "hint": "부모의 자기 이해가 양육 태도의 일관성을 만들까요?", "evidence_ids": []},   # states the relation
        {"type": "boundary_condition", "anchor": ["양육 태도의 일관성"],
         "hint": "일관성은 중요합니다.", "evidence_ids": []},                              # not a question
    ],
}


def lesson():
    items, dropped = lm.validate_items([PROPOSAL], EVIDENCE)
    return {"schema_version": lm.SCHEMA, "evidence_fingerprint": lm.evidence_fingerprint_of(EVIDENCE),
            "generation_policy": lm.GENERATION_POLICY_VERSION, **items, "misconceptions": [], "counts": {},
            "stats": {"dropped": dropped}}


def ids(model):
    by_term = {c["term"]: c["id"] for c in model["concepts"]}
    seeds = {s["type"]: s["id"] for s in model["inquiry_seeds"]}
    return by_term, seeds


def answer(**extra):
    body = {"schema_version": "nit_coaching_v1", "question_level": "analyze", "evidence_ids": [],
            "follow_up_question": "자기 이해가 있을 때와 없을 때 자녀를 대하는 태도는 어떻게 다를까요?",
            "thread": {"stage": "reason", "claims": [], "grounding": {"concepts": [], "relations": []},
                       "shift": "", "probe": {"seed_id": None, "grounded": False}},
            "reflection": "부모의 자기 이해가 왜 필요한지 궁금하군요."}
    body.update(extra)
    return SimpleNamespace(text=json.dumps(body, ensure_ascii=False), provider="mock", model="mock")


def run(gateway, question, history=None, model=None):
    with patch.object(engine, "signed_evidence_coach", return_value={"evidence": EVIDENCE[:1]}), \
         patch.object(engine, "verify_signed_evidence", return_value=EVIDENCE):
        return engine.run_coaching(Path(TEMP.name), question, "PERMITTED", True, "s" * 40, "student", gateway,
                                   history=history, lesson_model=model, thinking=True)


def gateway_of(*responses):
    g = Mock()
    g.generate.side_effect = list(responses)
    return g


class ValidatorTests(unittest.TestCase):
    def setUp(self):
        self.model = lesson()
        self.terms, self.seeds = ids(self.model)

    def test_only_grounded_items_survive(self):
        self.assertEqual(set(self.terms), {"부모의 자기 이해", "양육 태도의 일관성", "자녀에 대한 이해", "긍정적 관계"})
        dropped = self.model["stats"]["dropped"]
        self.assertEqual(dropped.get("concept_not_in_evidence"), 1)
        self.assertEqual(dropped.get("concept_no_evidence"), 1)
        self.assertEqual(dropped.get("relation_no_cooccurrence"), 1)
        self.assertEqual(dropped.get("seed_states_relation"), 1)
        self.assertGreaterEqual(dropped.get("seed_hint_not_question", 0), 1)

    def test_every_item_rests_on_signed_evidence(self):
        allowed = {lm.evidence_key(e) for e in EVIDENCE}
        for key in ("concepts", "relations", "inquiry_seeds"):
            for item in self.model[key]:
                self.assertTrue(item["evidence_ids"], item)
                self.assertTrue(set(item["evidence_ids"]) <= allowed, item)

    def test_statuses(self):
        relations = {r["type"]: r for r in self.model["relations"]}
        self.assertEqual(relations["influences"]["status"], "extracted")
        self.assertEqual(relations["condition_of"]["status"], "inferred")
        self.assertTrue(all(s["status"] == "inferred" for s in self.model["inquiry_seeds"]))
        for seed in self.model["inquiry_seeds"]:
            self.assertTrue(seed["hint"].endswith("?"))

    def test_ids_are_stable(self):
        again = lesson()
        self.assertEqual([c["id"] for c in again["concepts"]], [c["id"] for c in self.model["concepts"]])
        self.assertEqual([s["id"] for s in again["inquiry_seeds"]], [s["id"] for s in self.model["inquiry_seeds"]])

    def test_build_splits_sections_and_merges_once(self):
        g = Mock()
        g.generate.side_effect = [SimpleNamespace(text=json.dumps(PROPOSAL, ensure_ascii=False)),
                                  SimpleNamespace(text=json.dumps({"relations": [], "inquiry_seeds": []}))]
        model = lm.build(EVIDENCE, g, max_calls=4, material_id="m1")
        self.assertEqual(model["stats"]["calls"], 2)
        self.assertEqual(len(model["concepts"]), 4)
        self.assertEqual(model["evidence_fingerprint"], lm.evidence_fingerprint_of(EVIDENCE))
        with self.assertRaises(lm.LessonModelError):
            lm.build(EVIDENCE, None)

    def test_reviews_change_status_and_version(self):
        concept = self.terms["부모의 자기 이해"]
        v0 = lm.model_version(self.model, [])
        reviews = [{"item_id": concept, "decision": "confirm"},
                   {"item_id": self.seeds["application_case"], "decision": "reject"},
                   {"item_id": self.seeds["counterexample"], "decision": "edit",
                    "fields": {"hint": "일관된 태도가 언제나 좋은 관계로 이어질까요?"}}]
        reviewed = lm.apply_reviews(self.model, reviews)
        by_id = {i["id"]: i for k in ("concepts", "inquiry_seeds") for i in reviewed[k]}
        self.assertEqual(by_id[concept]["status"], "confirmed")
        self.assertEqual(by_id[self.seeds["application_case"]]["status"], "rejected")
        self.assertEqual(by_id[self.seeds["counterexample"]]["hint"], "일관된 태도가 언제나 좋은 관계로 이어질까요?")
        self.assertNotEqual(lm.model_version(self.model, reviews), v0)
        bad = lm.apply_reviews(self.model, [{"item_id": self.seeds["counterexample"], "decision": "edit",
                                             "fields": {"hint": "정답은 일관성입니다."}}])
        self.assertNotEqual(next(s for s in bad["inquiry_seeds"] if s["type"] == "counterexample")["hint"],
                            "정답은 일관성입니다.")


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.model = lesson()
        self.terms, self.seeds = ids(self.model)

    def test_hypothesis_gets_a_counterexample_from_the_connected_relation(self):
        picked = lm.select(self.model, ["부모가 자신을 알면 일관적인 태도를 보일 수 있을 것 같아요."], stage="hypothesis")
        self.assertEqual(picked["recommended_seed"], self.seeds["counterexample"])
        self.assertLessEqual(len(picked["seeds"]), lm.SLICE_SEEDS)
        self.assertNotIn("summary", json.dumps(picked, ensure_ascii=False))  # no source-derived sentences

    def test_explored_and_rejected_seeds_are_skipped(self):
        texts = ["일관적인 태도", "자녀의 입장도 이해해야 할 것 같아요", "긍정적 관계"]
        picked = lm.select(self.model, texts, stage="hypothesis", explored=[self.seeds["counterexample"]])
        self.assertNotIn(self.seeds["counterexample"], [s["id"] for s in picked["seeds"]])
        rejected = lm.apply_reviews(self.model, [{"item_id": s, "decision": "reject"} for s in self.seeds.values()])
        self.assertEqual(lm.select(rejected, texts, stage="application")["seeds"], [])

    def test_nothing_grounded_returns_none(self):
        self.assertIsNone(lm.select(self.model, ["오늘 날씨가 좋네요"], stage="reason"))

    def test_relation_reveal(self):
        said = ["부모의 자기 이해가 왜 필요할까?"]
        self.assertEqual(lm.reveal("부모의 자기 이해가 양육 태도의 일관성을 높일까요?", self.model, said),
                         "guardrail_reveals_relation")
        self.assertIsNone(lm.reveal("자기 이해가 일관적인 태도와 이어진다고 보셨네요.", self.model,
                                    ["자기 이해가 있으면 일관적인 태도를 보일 것 같아요"]))


class AppendixAScenarioTests(unittest.TestCase):
    """Spec Appendix A, turn by turn, with the server-built history the classroom passes."""

    def setUp(self):
        self.model = lesson()
        self.terms, self.seeds = ids(self.model)

    def test_turn_1_reason(self):
        result = run(gateway_of(answer()), "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?", model=self.model)
        self.assertEqual(result["mode"], "MODEL_VALIDATED")
        self.assertEqual(result["thread"]["stage"], "reason")
        self.assertEqual(result["growth_summary"], "이유 탐색")
        self.assertNotIn("question_frames", result)
        self.assertNotIn("level_reason", result)

    def test_turn_2_hypothesis_is_checked_with_one_counterexample(self):
        history = {"turns": [{"student": "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?",
                              "coach": "자기 이해가 있을 때와 없을 때 자녀를 대하는 태도는 어떻게 다를까요?"}],
                   "stages": ["reason"]}
        g = gateway_of(answer(
            follow_up_question="부모가 항상 엄격한 태도를 일관되게 유지해도 자녀와 긍정적인 관계를 만들 수 있을까요?",
            reflection="자기 이해와 일관적인 태도를 연결했네요.",
            thread={"stage": "hypothesis", "claims": ["자기 이해 → 일관적인 태도"],
                    "grounding": {"concepts": [self.terms["부모의 자기 이해"], "c_doesnotexist"], "relations": []},
                    "shift": "이유를 묻다가 자신의 가설을 세움",
                    "probe": {"seed_id": self.seeds["counterexample"], "grounded": True}}))
        result = run(g, "부모가 자신을 알면 일관적인 태도를 보일 수 있고, 자녀도 부모의 마음을 더 잘 이해할 수 있을 것 같아요.",
                     history=history, model=self.model)
        self.assertEqual(result["mode"], "MODEL_VALIDATED", result.get("model_errors"))
        self.assertEqual(result["thread"]["probe"], {"seed_id": self.seeds["counterexample"], "grounded": True})
        self.assertEqual(result["thread"]["grounding"]["concepts"], [self.terms["부모의 자기 이해"]])  # unknown ID dropped
        self.assertEqual(result["growth_summary"], "이유 탐색 → 가설 형성")
        self.assertEqual(result["follow_up_question"].count("?"), 1)
        sent = json.loads(g.generate.call_args.args[1])
        self.assertEqual(sent["conversation"]["turns"][0]["coach"], history["turns"][0]["coach"])
        self.assertEqual(sent["lesson_model"]["recommended_seed"], self.seeds["counterexample"])
        self.assertNotIn("excerpt", json.dumps(sent["lesson_model"], ensure_ascii=False))

    def test_turn_3_revision_is_named_and_the_question_is_not_repeated(self):
        asked = "부모가 항상 엄격한 태도를 일관되게 유지해도 자녀와 긍정적인 관계를 만들 수 있을까요?"
        history = {"turns": [{"student": "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?", "coach": "왜 그럴까요?"},
                             {"student": "부모가 자신을 알면 일관적인 태도를 보일 수 있을 것 같아요.", "coach": asked}],
                   "stages": ["reason", "hypothesis"], "explored": [self.seeds["counterexample"]]}
        repeat = answer(follow_up_question=asked, reflection="일관성보다 자녀의 입장도 중요하다고 보셨네요.",
                        thread={"stage": "counterexample", "probe": {"seed_id": None}})
        reused_seed = answer(follow_up_question="관계가 좋지 않은 사례에서는 어떤 요소를 함께 살펴봐야 할까요?",
                             reflection="일관성보다 자녀의 입장도 중요하다고 보셨네요.",
                             thread={"stage": "counterexample", "probe": {"seed_id": self.seeds["counterexample"]}})
        result = run(gateway_of(repeat, reused_seed), "아닌 것 같아요. 일관성이 있다고 무조건 좋은 것은 아니고 자녀의 입장도 이해해야 할 것 같아요.",
                     history=history, model=self.model)
        self.assertEqual(result["mode"], "DETERMINISTIC_FALLBACK")
        self.assertIn("guardrail_repeats_follow_up", " ".join(result["model_errors"]))
        self.assertIn("guardrail_repeats_seed", " ".join(result["model_errors"]))
        self.assertNotEqual(result["follow_up_question"], asked)
        good = answer(follow_up_question="관계가 좋지 않은 사례에서는 어떤 요소들을 함께 살펴봐야 할까요?",
                      reflection="처음엔 일관성을, 이제는 자녀의 입장도 이해해야 한다고 보셨네요.",
                      thread={"stage": "counterexample", "shift": "자녀 이해도 필요하다고 봄",
                              "probe": {"seed_id": self.seeds["application_case"]}})
        result = run(gateway_of(good), "아닌 것 같아요. 일관성이 있다고 무조건 좋은 것은 아니고 자녀의 입장도 이해해야 할 것 같아요.",
                     history=history, model=self.model)
        self.assertEqual(result["mode"], "MODEL_VALIDATED", result.get("model_errors"))
        self.assertIn("이제는", result["reflection"])
        self.assertEqual(result["growth_summary"], "이유 탐색 → 가설 형성 → 반례 검토")

    def test_turn_5_final_question_gets_summary_and_send_proposal(self):
        first = "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?"
        final = ("부모와 자녀의 관계가 악화된 사례에서 부모의 자기 이해 부족과 자녀에 대한 이해 부족이 각각 어떤 영향을 "
                 "미치는지, 그 원인을 구분하여 판단할 수 있는 기준은 무엇일까?")
        history = {"turns": [{"student": first, "coach": "a?"}, {"student": "b", "coach": "b?"},
                             {"student": "c", "coach": "c?"}, {"student": "d", "coach": "d?"}],
                   "stages": ["reason", "hypothesis", "counterexample", "application"]}
        g = gateway_of(answer(question_level="evaluate",
                              follow_up_question="이 질문을 교수자에게 전달해 볼까요?",
                              reflection="처음엔 이유를 물었지만 이제는 원인을 구분할 기준을 묻고 있어요.",
                              thread={"stage": "final", "probe": {"seed_id": None}}))
        result = run(g, final, history=history, model=self.model)
        self.assertEqual(result["mode"], "MODEL_VALIDATED", result.get("model_errors"))
        self.assertTrue(result["final_proposal"])
        self.assertEqual(result["journey"], {"first": first, "final": final})
        self.assertEqual(result["growth_summary"], "이유 탐색 → 가설 형성 → 반례 검토 → 사례 적용 → 최종 질문")


class GuardrailTests(unittest.TestCase):
    def setUp(self):
        self.model = lesson()

    def check(self, **extra):
        return run(gateway_of(answer(**extra), answer(**extra)), "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?",
                   model=self.model)

    def assertReflectionLeftOut(self, result, code):
        """A reflection that breaks a rule is dropped, never shown, and never costs the student the question."""
        self.assertEqual(result["mode"], "MODEL_VALIDATED", result.get("model_errors"))
        self.assertFalse(result["reflection"])
        self.assertIn(code, " ".join(result["soft_flags"]))
        self.assertTrue(result["follow_up_question"].endswith("?"))

    def test_generic_praise_is_left_out(self):
        result = self.check(reflection="좋은 질문이에요, 이해에 대해 생각했네요.")
        self.assertReflectionLeftOut(result, "reflection_generic_praise")

    def test_reflection_must_pick_up_the_students_words(self):
        result = self.check(reflection="흥미로운 주제를 꺼냈군요.")
        self.assertReflectionLeftOut(result, "reflection_ignores_student")

    def test_reflection_may_not_state_a_lesson_relation(self):
        text = "부모의 자기 이해가 양육 태도의 일관성을 만든다는 점이 궁금하군요."
        result = self.check(reflection=text)
        self.assertReflectionLeftOut(result, "reflection_tells_lesson")
        self.assertNotIn("일관성을 만든다", json.dumps(result, ensure_ascii=False))

    def test_a_two_sentence_reflection_is_trimmed_to_its_first_sentence(self):
        result = self.check(reflection="부모의 자기 이해가 왜 필요한지 궁금하군요. 그래서 더 알고 싶어졌어요.")
        self.assertEqual(result["mode"], "MODEL_VALIDATED")
        self.assertEqual(result["reflection"], "부모의 자기 이해가 왜 필요한지 궁금하군요.")
        self.assertIn("reflection_trimmed", result["soft_flags"])

    def test_form_slips_never_cost_the_student_the_turn(self):
        """An extra key, a wrong schema_version, evidence IDs outside the allowed list and a missing
        thread or reflection are repaired or dropped; the model's question still goes out."""
        body = json.loads(answer().text)
        body.update(schema_version="v2", chatter="extra", evidence_ids=["p9:not-allowed", "p9:not-allowed"])
        del body["thread"], body["reflection"]
        raw = SimpleNamespace(text=json.dumps(body, ensure_ascii=False), provider="mock", model="mock")
        result = run(gateway_of(raw), "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?", model=self.model)
        self.assertEqual(result["mode"], "MODEL_VALIDATED", result.get("model_errors"))
        self.assertEqual(result["path"], "model")
        self.assertEqual(result["evidence_refs"], [])  # nothing outside the allowed list is ever cited
        self.assertEqual(result["thread"]["stage"], "reason")
        self.assertFalse(result["reflection"])
        for repair in ("schema_version", "extra_keys", "evidence_ids_trimmed"):
            self.assertIn(repair, result["repairs"])
        self.assertTrue(any(f.startswith("thread_defaulted") for f in result["soft_flags"]))

    def test_the_retry_names_the_rule_that_failed(self):
        bad = answer(follow_up_question="이 문제의 정답은 무엇일까요 정말로요?")
        g = gateway_of(bad, answer())
        result = run(g, "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?", model=self.model)
        self.assertEqual(result["path"], "model_retry")
        self.assertIn("사유 코드: unsafe_followup_format", g.generate.call_args_list[1].args[1])

    def test_an_answer_hint_in_the_question_still_falls_back(self):
        """The platform's purpose is not relaxed: a question that gives the answer never reaches a student."""
        bad = answer(follow_up_question="자기 이해가 핵심이라는 결론은 맞다고 보시나요?")
        result = run(gateway_of(bad, bad), "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?", model=self.model)
        self.assertEqual(result["mode"], "DETERMINISTIC_FALLBACK")

    def test_follow_up_may_not_tell_a_relation(self):
        result = self.check(follow_up_question="부모의 자기 이해는 양육 태도의 일관성에 어떤 영향을 줄까요?")
        self.assertIn("guardrail_reveals_relation", " ".join(result["model_errors"]))

    def test_two_sentences_are_rejected(self):
        result = self.check(follow_up_question="자기 이해는 중요하죠. 왜 그럴까요?")
        self.assertEqual(result["mode"], "DETERMINISTIC_FALLBACK")

    def test_missing_thread_gets_a_neutral_one(self):
        g = gateway_of(*[SimpleNamespace(text=json.dumps({"schema_version": "nit_coaching_v1", "question_level": "analyze",
                                                          "evidence_ids": [], "follow_up_question": "왜 그렇게 생각했나요?"}),
                                         provider="m", model="m")] * 2)
        result = run(g, "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?")
        # The model's question is kept; only its missing thinking state is replaced by a neutral one.
        self.assertEqual(result["mode"], "MODEL_VALIDATED")
        self.assertEqual(result["follow_up_question"], "왜 그렇게 생각했나요?")
        self.assertEqual(result["thread"]["claims"], [])
        self.assertFalse(result["thread"]["probe"]["grounded"])

    def test_unknown_seed_is_not_grounded(self):
        result = self.check(thread={"stage": "reason", "probe": {"seed_id": "s_0000000000", "grounded": True}})
        self.assertEqual(result["thread"]["probe"], {"seed_id": None, "grounded": False})


class StuckTests(unittest.TestCase):
    FRAMES = ["자기 이해가 ___할 때 자녀와의 관계는 어떻게 달라질까요?"]

    def test_first_stuck_turn_gets_a_low_burden_question_without_frames(self):
        g = gateway_of(answer(follow_up_question="어느 부분이 가장 헷갈리나요?", question_frames=self.FRAMES,
                              reflection="모르겠다고 솔직하게 말해 주었군요."))
        result = run(g, "잘 모르겠어요", history={"turns": [{"student": "이해가 왜 필요해?", "coach": "왜 그럴까요?"}]})
        self.assertEqual(result["mode"], "MODEL_VALIDATED", result.get("model_errors"))
        self.assertTrue(result["stuck_support"])
        self.assertNotIn("question_frames", result)
        self.assertEqual(json.loads(g.generate.call_args.args[1])["stuck"], {"streak": 1})

    def test_frames_only_with_the_first_question(self):
        first = run(gateway_of(answer(question_frames=self.FRAMES)), "자기 이해가 왜 필요할까요?")
        self.assertEqual(first["question_frames"], self.FRAMES)
        for stuck_streak in (0, 1, 3):
            g = gateway_of(answer(follow_up_question="떠오르는 낱말 하나만 적어 볼까요?", question_frames=self.FRAMES,
                                  reflection="아직 모르겠다고 했군요."))
            history = {"turns": [{"student": "음", "coach": "어느 부분이 가장 헷갈리나요?"}], "stuck_streak": stuck_streak}
            later = run(g, "모르겠어요", history=history)
            self.assertNotIn("question_frames", later)
            self.assertEqual(json.loads(g.generate.call_args.args[1])["question_frames"], {"allowed": False})

    def test_no_model_stuck_fallback(self):
        result = run(None, "모르겠어요", history={"turns": [{"student": "음", "coach": tk.STUCK_PROBE}]})
        self.assertEqual(result["follow_up_question"], tk.STUCK_PROBE_NEXT)

    def test_general_probes_do_not_repeat(self):
        # Nothing in the student's words to build on (only filler words): the stock probes, never the same twice.
        history = {"turns": [{"student": "자기 이해가 왜 필요할까?", "coach": tk.GENERAL_PROBES[0]}]}
        self.assertEqual(run(None, "그런데 어떻게 그런지 정말로 그런가요", history=history)["follow_up_question"],
                         tk.GENERAL_PROBES[1])

    def test_turns_are_capped_to_first_and_latest_seven(self):
        history = {"turns": [{"student": f"발화 {i}", "coach": f"질문 {i}?"} for i in range(12)]}
        turns = tk.turns_of(history)
        self.assertEqual(len(turns), tk.MAX_TURNS)
        self.assertEqual(turns[0]["student"], "발화 0")
        self.assertEqual(turns[-1]["student"], "발화 11")


class GroundingAndPathTests(unittest.TestCase):
    """Reviewer objections: grounded only when the seed was offered, level optional but never guessed,
    path/grounding recorded per turn, selected passage reaches the model, version follows content."""

    def setUp(self):
        self.model = lesson()
        self.terms, self.seeds = ids(self.model)

    def test_seed_not_offered_this_turn_is_not_grounded(self):
        # Nothing in the student's words matches the model, so no seed is offered: nothing is grounded.
        result = run(gateway_of(answer(reflection="날씨가 왜 좋은지 궁금하군요.",
                                          thread={"stage": "reason", "probe": {"seed_id": self.seeds["counterexample"]}})),
                     "오늘 날씨가 좋네요, 왜 그럴까요?", model=self.model)
        self.assertEqual(result["thread"]["probe"], {"seed_id": None, "grounded": False})
        self.assertEqual(result["grounding_state"], "unmatched")

    def test_missing_level_keeps_the_dialogue_and_is_not_guessed(self):
        body = json.loads(answer().text)
        body.pop("question_level")
        g = gateway_of(SimpleNamespace(text=json.dumps(body, ensure_ascii=False), provider="m", model="m"))
        result = run(g, "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?", model=self.model)
        self.assertEqual(result["mode"], "MODEL_VALIDATED", result.get("model_errors"))
        self.assertIsNone(result["question_level"])
        self.assertEqual((result["level_source"], result["path"]), ("missing", "model"))
        odd = json.loads(answer().text)
        odd["question_level"] = "excellent"
        result = run(gateway_of(SimpleNamespace(text=json.dumps(odd, ensure_ascii=False), provider="m", model="m")),
                     "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?", model=self.model)
        self.assertEqual(result["mode"], "MODEL_VALIDATED")
        self.assertIsNone(result["question_level"])

    def test_path_distinguishes_retry_and_fallback_and_no_model(self):
        bad = SimpleNamespace(text="not json", provider="m", model="m")
        retried = run(gateway_of(bad, answer()), "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?")
        self.assertEqual((retried["path"], retried["grounding_state"]), ("model_retry", "none"))
        failed = run(gateway_of(bad, bad), "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?", model=self.model)
        self.assertEqual((failed["path"], failed["grounding_state"]), ("fallback", "unmatched"))
        self.assertTrue(failed["fail"])

    def test_selected_passage_reaches_the_model_and_grounds_the_turn(self):
        g = gateway_of(answer(reflection="왜 그런지 궁금하군요."))
        result = run(g, "왜 그런가요?", model=self.model)  # nothing to ground without the passage
        self.assertEqual(result["grounding_state"], "unmatched")
        g = gateway_of(answer(reflection="왜 그런지 궁금하군요."))
        with patch.object(engine, "signed_evidence_coach", return_value={"evidence": EVIDENCE[:1]}), \
             patch.object(engine, "verify_signed_evidence", return_value=EVIDENCE):
            result = engine.run_coaching(Path(TEMP.name), "왜 그런가요?", "PERMITTED", True, "s" * 40, "student", g,
                                         lesson_model=self.model, thinking=True,
                                         anchor={"page": 12, "quote": "양육 태도의 일관성에 영향을 준다"})
        sent = json.loads(g.generate.call_args.args[1])
        self.assertEqual(sent["selected_passage"], {"page": 12, "quote": "양육 태도의 일관성에 영향을 준다"})
        self.assertEqual(result["grounding_state"], "matched")

    def test_model_version_follows_generated_content(self):
        other = json.loads(json.dumps(self.model))
        other["concepts"][0]["summary"] = "다르게 다시 생성된 설명"
        self.assertNotEqual(lm.model_version(self.model, []), lm.model_version(other, []))


STUCK_REFLECTION = "모르겠다고 솔직하게 말해 주었군요."


class DialogueSprintTests(unittest.TestCase):
    """The seven dialogue problems: origin, misconceptions, repeated asks, adaptive support,
    real progress, closing reframe, separated feedback."""
    FIRST = "부모가 되기 전에 자기 이해가 필요한 이유는 무엇일까?"
    COACHES = ["자기 이해가 있을 때와 없을 때 자녀를 대하는 태도는 어떻게 다를까요?",
               "그 생각이 맞으려면 어떤 조건이 필요할까요?",
               "그 생각에 들어맞지 않는 경우도 있을까요?"]

    def setUp(self):
        self.model = lesson()
        self.terms, self.seeds = ids(self.model)

    def history(self, count=1, **extra):
        turns = [{"student": self.FIRST, "coach": self.COACHES[0]}]
        for i in range(1, count):
            turns.append({"student": f"자기 이해가 태도를 바꾼다고 생각해요 {i}", "coach": self.COACHES[min(i, 2)]})
        return {"turns": turns, "stages": ["reason"] * count, **extra}

    def thread(self, **extra):
        base = {"stage": "hypothesis", "claims": [], "grounding": {"concepts": [], "relations": []},
                "shift": "", "probe": {"seed_id": None, "grounded": False}}
        base.update(extra)
        return base

    def say(self, **extra):
        extra.setdefault("reflection", "자기 이해가 태도를 바꾼다고 보는군요.")
        extra.setdefault("follow_up_question", "그 생각을 평소 아는 부모의 장면에 대어 보면 어떻게 될까요?")
        return answer(**extra)

    TEXT = "자기 이해가 태도를 바꾼다고 생각해요"

    def test_origin_is_sent_from_the_second_turn_and_drift_is_hinted(self):
        g = gateway_of(self.say(thread=self.thread()))
        run(g, self.TEXT, history=self.history(), model=self.model)
        sent = json.loads(g.generate.call_args.args[1])
        self.assertEqual(sent["origin"]["first_question"], self.FIRST)
        self.assertIn("부모의 자기 이해", sent["origin"]["concepts"])
        g = gateway_of(self.say(reflection="점심으로 김밥을 먹었군요.", thread=self.thread(stage="reason")))
        run(g, "점심으로 김밥을 먹었어요 아주 맛있었습니다", history=self.history(), model=self.model)
        self.assertTrue(json.loads(g.generate.call_args.args[1])["origin"]["maybe_drifted"])
        g = gateway_of(answer())
        run(g, self.FIRST, model=self.model)
        self.assertNotIn("origin", json.loads(g.generate.call_args.args[1]))  # the first utterance has no origin yet

    def test_drifting_follow_up_is_retried_then_returns_to_the_first_question(self):
        drift = answer(reflection="점심으로 김밥을 먹었군요.", thread=self.thread(stage="reason", concern="drift"),
                       follow_up_question="그 김밥에는 어떤 재료가 들어갔나요?")
        back = answer(reflection="점심으로 김밥을 먹었군요.", thread=self.thread(stage="reason", concern="drift"),
                      follow_up_question="그 이야기가 처음에 궁금했던 부모의 자기 이해와 어떻게 이어질까요?")
        result = run(gateway_of(drift, back), "점심으로 김밥을 먹었어요 아주 맛있었습니다",
                     history=self.history(), model=self.model)
        self.assertEqual((result["mode"], result["path"], result["drift"]), ("MODEL_VALIDATED", "model_retry", True))
        self.assertNotIn("soft_flags", result)
        # Both attempts drift: accepted on the last attempt but logged, never a dead end.
        stubborn = run(gateway_of(drift, drift), "점심으로 김밥을 먹었어요 아주 맛있었습니다",
                       history=self.history(), model=self.model)
        self.assertEqual(stubborn["mode"], "MODEL_VALIDATED")
        self.assertIn("guardrail_off_origin", stubborn["soft_flags"])

    def test_a_reworded_repeat_is_a_soft_signal(self):
        again = answer(thread=self.thread(), follow_up_question="그 생각이 맞으려면 어떤 조건이 필요한가요?",
                       reflection="자기 이해가 태도를 바꾼다고 보는군요.")
        fresh = answer(thread=self.thread(), reflection="자기 이해가 태도를 바꾼다고 보는군요.",
                       follow_up_question="주변에서 비슷한 상황을 겪은 부모의 사례를 하나 떠올릴 수 있을까요?")
        history = self.history(2)
        result = run(gateway_of(again, fresh), self.TEXT, history=history, model=self.model)
        self.assertEqual(result["path"], "model_retry")
        self.assertEqual(tk.similarity("그 생각이 맞으려면 어떤 조건이 필요할까요?", "그 생각이 맞으려면 어떤 조건이 필요할까요"), 1.0)
        # Not the same question: a different one passes without any flag.
        ok = run(gateway_of(fresh), self.TEXT, history=history, model=self.model)
        self.assertEqual(ok["path"], "model")
        self.assertNotIn("soft_flags", ok)

    def test_same_kind_of_thinking_again_is_retried_and_activities_are_sent(self):
        history = self.history(3, activities=["counterexample", "counterexample"])
        g = gateway_of(self.say(thread=self.thread(activities=["counterexample"])),
                       self.say(thread=self.thread(activities=["example"]),
                                follow_up_question="평소 아는 부모를 떠올려 한 가지 사례를 적어 볼까요?"))
        result = run(g, self.TEXT, history=history, model=self.model)
        sent = json.loads(g.generate.call_args_list[0].args[1])
        self.assertEqual(sent["done_activities"], ["counterexample", "counterexample"])
        self.assertNotIn("counterexample", sent["next_activities"])
        self.assertEqual((result["path"], result["thread"]["activities"]), ("model_retry", ["example"]))

    def test_closing_reframe_after_a_few_follow_ups(self):
        history = self.history(3)
        self.assertTrue(tk.reframe_due(history))
        self.assertFalse(tk.reframe_due({**history, "reframed": True}))
        self.assertFalse(tk.reframe_due(self.history(2)))
        g = gateway_of(self.say(thread=self.thread(reframe=True),
                                follow_up_question="지금 알게 된 것으로 처음 질문을 내 말로 다시 써 볼까요?"))
        result = run(g, self.TEXT, history=history, model=self.model)
        self.assertTrue(json.loads(g.generate.call_args.args[1])["reframe"]["due"])
        self.assertEqual(result["reframe"], {"asked": True, "first": self.FIRST})
        # The model does not take the step: it is taken for it, after one retry.
        stubborn = self.say(thread=self.thread())
        forced = run(gateway_of(stubborn, stubborn), self.TEXT, history=history, model=self.model)
        self.assertEqual(forced["follow_up_question"], tk.REFRAME_PROBE)
        self.assertIn("reframe_forced", forced["soft_flags"])
        self.assertTrue(forced["thread"]["reframe"])
        # A student who already wrote the final question is not asked again.
        done = run(gateway_of(self.say(thread=self.thread(stage="final"),
                                       follow_up_question="이 질문을 교수님께 전달해 볼까요?")),
                   self.TEXT, history=history, model=self.model)
        self.assertNotIn("reframe", done)
        # No model at all: the conversation still closes.
        fallback = run(None, self.TEXT, history=history)
        self.assertEqual((fallback["follow_up_question"], fallback["reframe"]["asked"]), (tk.REFRAME_PROBE, True))

    def test_support_is_limited_by_how_stuck_the_student_is(self):
        self.assertEqual(tk.support_allowed({}, 0, matched=True), ["hint", "compare", "example"])
        self.assertEqual(tk.support_allowed({}, 2, matched=True), ["hint", "compare", "example", "explain"])
        self.assertEqual(tk.support_allowed({"concern_streak": 1}, 0, matched=True)[-1], "explain")
        self.assertNotIn("explain", tk.support_allowed({}, 3, matched=False))  # nothing signed to explain from
        g = gateway_of(self.say(thread=self.thread(stage="reason"), reflection=STUCK_REFLECTION,
                               support={"type": "example", "text": "예를 들어 아이가 속상해 하는 장면을 하나 떠올려 보세요.",
                                        "evidence_ids": []}))
        result = run(g, "모르겠어요", history=self.history(), model=self.model)
        self.assertEqual(result["support"], {"type": "example",
                         "text": "예를 들어 아이가 속상해 하는 장면을 하나 떠올려 보세요.", "evidence_refs": []})
        self.assertEqual(json.loads(g.generate.call_args.args[1])["scaffold"], {"level": 1,
                         "allowed": ["hint", "compare", "example"]})

    def test_explanation_needs_a_real_problem_and_a_signed_page(self):
        text = "양육 태도의 일관성은 자녀가 부모의 마음을 헤아리도록 돕는다고 교안에 나와 있어요."
        explain = {"type": "explain", "text": text, "evidence_ids": ["p12:b0034"]}
        # Not earned on the first stuck turn: dropped, the dialogue goes on.
        early = run(gateway_of(self.say(thread=self.thread(stage="reason"), support=explain, reflection=STUCK_REFLECTION)),
                    "모르겠어요", history=self.history(), model=self.model)
        self.assertEqual((early["mode"], early.get("support")), ("MODEL_VALIDATED", None))
        self.assertEqual(early["support_dropped"], "support_type_not_allowed")
        # Second stuck turn in a row: allowed, tied to a signed page.
        late = run(gateway_of(self.say(thread=self.thread(stage="reason"), support=explain, reflection=STUCK_REFLECTION)),
                   "모르겠어요", history=self.history(2, stuck_streak=1), model=self.model)
        self.assertEqual(late["support"]["type"], "explain")
        self.assertEqual(late["support"]["evidence_refs"], [{"id": "p12:b0034", "page": 12}])
        # An explanation without a cited page, or with an unapproved one, never reaches the student.
        for bad in ({**explain, "evidence_ids": []}, {**explain, "evidence_ids": ["p99:zzz"]}):
            result = run(gateway_of(self.say(thread=self.thread(stage="reason"), support=bad, reflection=STUCK_REFLECTION)),
                         "모르겠어요", history=self.history(2, stuck_streak=1), model=self.model)
            self.assertIsNone(result.get("support"))
            self.assertTrue(result["support_dropped"])

    def test_support_that_tells_the_lesson_or_asks_is_dropped(self):
        for bad, reason in (
                ({"type": "hint", "text": "부모의 자기 이해는 양육 태도의 일관성에 영향을 줘요.", "evidence_ids": []}, "support_tells_lesson"),
                ({"type": "hint", "text": "어떤 사례가 있을까요?", "evidence_ids": []}, "support_shape"),
                ({"type": "hint", "text": "정답은 일관성이에요, 이렇게 생각해 보세요.", "evidence_ids": []}, "support_answer_leak"),
                ({"type": "advice", "text": "이렇게 생각해 보세요, 도움이 될 거예요.", "evidence_ids": []}, "support_type_not_allowed")):
            with self.subTest(reason=reason):
                result = run(gateway_of(self.say(thread=self.thread(), support=bad)), self.TEXT,
                             history=self.history(), model=self.model)
                self.assertEqual(result["mode"], "MODEL_VALIDATED")
                self.assertIsNone(result.get("support"))
                self.assertEqual(result["support_dropped"], reason)

    def test_misconceptions_confirmed_by_faculty_reach_the_model(self):
        model = json.loads(json.dumps(self.model))
        cid = self.terms["양육 태도의 일관성"]
        model["misconceptions"] = [{"concept_id": cid, "note": "일관성을 엄격함과 같은 뜻으로 오해함", "status": "confirmed"}]
        g = gateway_of(self.say(thread=self.thread(concern="misconception")))
        result = run(g, "일관된 태도는 엄격하게 대하는 거라고 생각해요", history=self.history(), model=model)
        sent = json.loads(g.generate.call_args.args[1])
        self.assertEqual(sent["confirmed_misconceptions"][0]["concept"], "양육 태도의 일관성")
        self.assertEqual(result["thread"]["concern"], "misconception")

    def test_progress_is_read_by_criteria_and_odd_values_are_not_fatal(self):
        good = {"accuracy": "ok", "relevance": "ok", "logic": "partial", "depth": "weak", "change": "improved"}
        result = run(gateway_of(self.say(thread=self.thread(progress=good))), self.TEXT,
                     history=self.history(), model=self.model)
        self.assertEqual(result["thread"]["progress"], good)
        odd = run(gateway_of(self.say(thread=self.thread(progress={"accuracy": "great", "change": "wow"}))), self.TEXT,
                  history=self.history(), model=self.model)
        self.assertEqual(odd["mode"], "MODEL_VALIDATED")
        self.assertEqual(odd["thread"]["progress"]["accuracy"], "unknown")
        self.assertIsNone(odd["thread"]["progress"]["change"])

    def test_a_question_is_not_proposed_while_a_misconception_stands_or_when_it_got_worse(self):
        final = self.thread(stage="final")
        ok = run(gateway_of(self.say(thread={**final, "progress": {"change": "improved"}},
                                     follow_up_question="이 질문을 교수님께 전달해 볼까요?")),
                 self.TEXT, history=self.history(2), model=self.model)
        self.assertTrue(ok["final_proposal"])
        for extra in ({"concern": "misconception"}, {"progress": {"change": "regressed"}}):
            result = run(gateway_of(self.say(thread={**final, **extra}, follow_up_question="이 질문을 교수님께 전달해 볼까요?")),
                         self.TEXT, history=self.history(2), model=self.model)
            self.assertFalse(result["final_proposal"], extra)


    def test_student_view_and_turn_log_for_the_new_fields(self):
        from learningx import classroom
        coaching = {"mode": "MODEL_VALIDATED", "question_level": None, "follow_up_question": "이 사례에서는 어떨까요?",
                    "reflection": "자기 이해를 짚었군요.", "growth_summary": "이유 탐색 → 가설 형성",
                    "thread": {"stage": "hypothesis", "activities": ["example"], "concern": "misconception",
                               "progress": {"accuracy": "weak", "change": "same"}, "reframe": True,
                               "probe": {"seed_id": "s_x", "grounded": True}},
                    "support": {"type": "explain", "text": "교안에 나온 내용이에요.",
                                "evidence_refs": [{"id": "p12:b0034", "page": 12}]},
                    "reframe": {"asked": True, "first": "처음 질문"}, "drift": True, "soft_flags": ["reframe_forced"]}
        view = classroom._student_coaching(coaching)
        self.assertEqual(view["support"], {"type": "explain", "text": "교안에 나온 내용이에요.", "pages": [12]})
        self.assertEqual(view["reframe"], {"asked": True, "first": "처음 질문"})
        self.assertEqual(view["thread"]["change"], "same")
        text = json.dumps(view, ensure_ascii=False)
        for secret in ("p12:b0034", "s_x", "misconception", "soft_flags", "accuracy"):
            self.assertNotIn(secret, text)
        with SessionLocal() as db:
            entry = classroom._with_turn(db, SimpleNamespace(material_id=None), coaching, None)["turn_log"][-1]
        self.assertEqual((entry["act"], entry["concern"], entry["chg"], entry["sup"], entry["reframe"], entry["drift"]),
                         (["example"], "misconception", "same", "explain", True, True))
        history = classroom._thinking_history(["처음 질문", "두 번째"], {"turn_log": [
            {"follow_up": "a?", "act": ["compare"], "concern": "misconception"},
            {"follow_up": "b?", "act": ["example"], "concern": "misconception", "reframe": True}]})
        self.assertEqual((history["activities"], history["concern_streak"], history["reframed"]),
                         (["compare", "example"], 2, True))


class EndpointTests(unittest.TestCase):
    """The classroom: server-built turns, hidden levels, lesson model in the decision key, API."""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)

    def setUp(self):
        folder = Path(TEMP.name) / ("lesson-" + uid())
        folder.mkdir(parents=True)
        (folder / "document.json").write_text(json.dumps({"pages": [{"page": 1, "blocks": []}]}))
        with SessionLocal() as db:
            faculty = User(email=f"th-{uid()}@test.local", role="faculty")
            db.add(faculty)
            db.flush()
            course = Course(title="부모 교육", policy="PERMITTED", teacher_approved=True, created_by=faculty.id)
            db.add(course)
            db.flush()
            db.add(Member(course_id=course.id, user_id=faculty.id, role="faculty"))
            material = Material(course_id=course.id, filename="lesson.pdf", sha256="7" * 64,
                                out_dir=str(folder), ingested_by=faculty.id)
            db.add(material)
            db.commit()
            self.course_id, self.material_id, self.faculty_id = course.id, material.id, faculty.id
        self.faculty = issue_token(self.faculty_id)
        with patch.object(nit, "verified_count", return_value=1):
            opened = self.client.post(f"/v1/courses/{self.course_id}/sessions", json={"material_id": self.material_id},
                                      headers=self.h(self.faculty)).json()
        self.sid = opened["id"]
        self.client.put(f"/v1/sessions/{self.sid}/chat", json={"open": True}, headers=self.h(self.faculty))
        self.student = self.client.post("/v1/join", json={"code": opened["join_code"]}).json()["access_token"]

    @staticmethod
    def h(token):
        return {"Authorization": "Bearer " + token}

    def store_model(self):
        model = lesson()
        with SessionLocal() as db:
            record = lesson_models.LessonModelRecord(material_id=self.material_id, status=lesson_models.READY,
                                                     requested_by=self.faculty_id,
                                                     evidence_fingerprint=model["evidence_fingerprint"],
                                                     generation_policy=model["generation_policy"],
                                                     model_json=json.dumps(model, ensure_ascii=False))
            db.add(record)
            db.flush()
            lesson_models._point(db, self.material_id, record)
            db.commit()
        return model

    def engine_coach(self, responses):
        """coach_question running the real engine with a scripted model; returns the calls made."""
        g = gateway_of(*responses)
        calls = []

        def coach(out, student, text, policy, approved, *, use_model=True, objective=None, history=None,
                  lesson_model=None, thinking=False):
            calls.append({"history": history, "lesson_model": lesson_model, "thinking": thinking})
            # The scripted model answers whenever it has answers left (the suitability check is
            # left without a model so it decides by its rules).
            return run(g if responses else None, text, history=history, model=lesson_model)
        return coach, calls

    def test_a_stuck_one_word_reply_reaches_the_coach_and_is_not_rejected(self):
        coach, calls = self.engine_coach([answer(), answer(
            thread={"stage": "reason", "claims": [], "grounding": {"concepts": [], "relations": []}, "shift": "",
                    "probe": {"seed_id": None, "grounded": False}},
            reflection="모르겠다고 솔직하게 말해 주었군요.", follow_up_question="어느 부분이 가장 헷갈리나요?",
            support={"type": "example", "text": "아이가 속상해 하는 장면을 하나 떠올려 보세요.", "evidence_ids": []})])
        with patch.object(nit, "coach_question", side_effect=coach), patch.object(nit, "model_gateway", return_value=object()):
            body = self.client.post(f"/v1/sessions/{self.sid}/questions",
                                    json={"question": "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?"},
                                    headers=self.h(self.student)).json()
            stuck = self.client.post(f"/v1/session-questions/{body['id']}/revisions", json={"text": "모르겠어요"},
                                     headers=self.h(self.student)).json()
        self.assertEqual(len(calls), 2)  # the second turn was coached, not blocked
        self.assertNotEqual(stuck["coaching"]["mode"], "suitability_blocked")
        self.assertEqual(stuck["coaching"]["support"]["type"], "example")
        # A first question of one word still needs substance.
        with patch.object(nit, "coach_question", side_effect=coach), patch.object(nit, "model_gateway", return_value=object()):
            first = self.client.post(f"/v1/sessions/{self.sid}/questions", json={"question": "모르겠어요"},
                                     headers=self.h(self.student))
        self.assertEqual(len(calls), 2)
        self.assertIn(first.status_code, (200, 201, 422))

    def test_conversation_turns_come_from_the_server_and_levels_stay_hidden(self):
        model = self.store_model()
        terms, seeds = ids(model)
        coach, calls = self.engine_coach([
            answer(),
            answer(follow_up_question="부모가 항상 엄격한 태도를 일관되게 유지해도 관계가 좋아질까요?",
                   reflection="자기 이해와 일관적인 태도를 연결했네요.",
                   thread={"stage": "hypothesis", "claims": ["자기 이해 → 일관적인 태도"],
                           "grounding": {"concepts": [terms["부모의 자기 이해"]]},
                           "probe": {"seed_id": seeds["counterexample"], "grounded": True}}),
            answer(question_level="evaluate", follow_up_question="이 질문을 교수자에게 전달해 볼까요?",
                   reflection="처음엔 이유를 물었지만 이제는 원인을 구분할 기준을 묻고 있어요.",
                   thread={"stage": "final", "probe": {"seed_id": None}}),
        ])
        fingerprint = model["evidence_fingerprint"]
        with patch.object(nit, "coach_question", side_effect=coach), \
             patch.object(nit, "evidence_fingerprint", return_value=fingerprint), \
             patch.object(nit, "model_gateway", return_value=object()):
            body = self.client.post(f"/v1/sessions/{self.sid}/questions",
                                    json={"question": "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?"},
                                    headers=self.h(self.student)).json()
            revised = self.client.post(f"/v1/session-questions/{body['id']}/revisions",
                                       json={"text": "부모가 자신을 알면 일관적인 태도를 보일 수 있을 것 같아요."},
                                       headers=self.h(self.student)).json()
        self.assertTrue(all(c["thinking"] for c in calls))
        self.assertIsNotNone(calls[0]["lesson_model"])
        history = calls[1]["history"]
        self.assertEqual(history["turns"][0], {"student": "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?",
                                               "coach": answer and json.loads(answer().text)["follow_up_question"]})
        self.assertEqual(history["stages"], ["reason"])
        coaching = revised["coaching"]
        for hidden in ("question_level", "level", "level_reason"):
            self.assertIsNone(coaching[hidden], hidden)
        self.assertIsNone(revised["level"])
        self.assertEqual(coaching["question_frames"], [])
        self.assertEqual(coaching["reflection"], "자기 이해와 일관적인 태도를 연결했네요.")
        self.assertEqual(coaching["thread"], {"stage": "hypothesis", "stage_label": "가설 형성", "shift": None, "change": None})
        self.assertEqual(coaching["growth_summary"], "이유 탐색 → 가설 형성")
        text = json.dumps(revised, ensure_ascii=False)
        for secret in ("seed_id", "grounding", "claims", seeds["counterexample"], "turn_log"):
            self.assertNotIn(secret, text)
        # Claims are thinking steps; the student's own final question is what reaches faculty.
        final = "관계가 나빠진 사례에서 부모의 자기 이해 부족과 자녀 이해 부족의 영향을 어떤 기준으로 구분할 수 있을까요?"
        with patch.object(nit, "coach_question", side_effect=coach), \
             patch.object(nit, "evidence_fingerprint", return_value=fingerprint), \
             patch.object(nit, "model_gateway", return_value=None):
            last = self.client.post(f"/v1/session-questions/{body['id']}/revisions", json={"text": final},
                                    headers=self.h(self.student)).json()
        # A real question waits for the suitability check; the student's list shows its coaching after.
        mine = self.client.get(f"/v1/sessions/{self.sid}/mine", headers=self.h(self.student)).json()
        item = next(i for i in mine["items"] if i["id"] == last["id"])
        self.assertIsNone(item["level"])
        self.assertTrue(item["coaching"]["final_proposal"], item)
        self.assertEqual(item["coaching"]["journey"]["final"], final)
        self.assertEqual(calls[2]["history"]["stages"], ["reason", "hypothesis"])
        # The faculty board still filters by the internal level.
        sent = self.client.post(f"/v1/session-questions/{body['id']}/submit", headers=self.h(self.student))
        self.assertEqual(sent.status_code, 200, sent.text)
        board = self.client.get(f"/v1/sessions/{self.sid}/board?level=mid", headers=self.h(self.faculty)).json()
        self.assertIn(body["id"], json.dumps(board))
        with SessionLocal() as db:
            counts = dict(db.query(lesson_models.LessonModelCount.key, lesson_models.LessonModelCount.count)
                          .filter_by(material_id=self.material_id).all())
        self.assertEqual(counts.get("seed_asked:" + seeds["counterexample"]), 1)
        self.assertNotIn("부모", json.dumps(counts, ensure_ascii=False))  # counts only, never student text

    def test_faculty_sees_how_turns_were_answered(self):
        coach, _ = self.engine_coach([])
        with patch.object(nit, "coach_question", side_effect=coach), patch.object(nit, "model_gateway", return_value=None):
            self.client.post(f"/v1/sessions/{self.sid}/questions",
                             json={"question": "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?"},
                             headers=self.h(self.student))
        paths = self.client.get(f"/v1/sessions/{self.sid}/coaching-paths", headers=self.h(self.faculty)).json()
        self.assertEqual(paths["turns"], 1)
        self.assertEqual(paths["paths"], {"fallback": 1})
        self.assertTrue(paths["fallback_reasons"])
        self.assertEqual(self.client.get(f"/v1/sessions/{self.sid}/coaching-paths",
                                         headers=self.h(self.student)).status_code, 403)

    def test_faculty_sees_which_rules_turned_attempts_away_and_the_retry_names_the_rule(self):
        question = "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?"
        # the first attempt hands the student's own question back (a content rule: still turned away)
        g = gateway_of(answer(follow_up_question="부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까요?"), answer())

        def coach(out, student, text, policy, approved, *, use_model=True, objective=None, history=None,
                  lesson_model=None, thinking=False):
            return run(g, text, history=history, model=lesson_model)
        with patch.object(nit, "coach_question", side_effect=coach), patch.object(nit, "model_gateway", return_value=object()):
            body = self.client.post(f"/v1/sessions/{self.sid}/questions", json={"question": question},
                                    headers=self.h(self.student)).json()
        self.assertEqual(g.generate.call_count, 2)
        retry = g.generate.call_args_list[1].args[1]
        self.assertIn("guardrail_echoes_student", retry)             # the rule is named
        self.assertIn("그대로 되돌리지", retry)                       # and what to change
        paths = self.client.get(f"/v1/sessions/{self.sid}/coaching-paths", headers=self.h(self.faculty)).json()
        self.assertEqual(paths["rules"], {"guardrail_echoes_student": {"turns": 1, "rate": 1.0}})
        self.assertEqual((paths["model_turns"], paths["retry_recovered"], paths["fallback_rate"]), (1, 1, 0.0))
        self.assertNotIn("rejected", body["coaching"])               # ops only, never on the student's screen

    def test_form_repairs_and_contextual_fallbacks_are_counted_for_operators_only(self):
        wrapped = SimpleNamespace(text="아래와 같습니다.\n" + json.dumps(
            {"follow_up_question": "자기 이해가 있을 때와 없을 때 자녀를 대하는 태도는 어떻게 다를까요?", "extra_note": "x"},
            ensure_ascii=False), provider="mock", model="mock")
        g = gateway_of(wrapped)

        def coach(out, student, text, policy, approved, *, use_model=True, objective=None, history=None,
                  lesson_model=None, thinking=False):
            return run(g, text, history=history, model=lesson_model)
        with patch.object(nit, "coach_question", side_effect=coach), patch.object(nit, "model_gateway", return_value=object()):
            body = self.client.post(f"/v1/sessions/{self.sid}/questions",
                                    json={"question": "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?"},
                                    headers=self.h(self.student)).json()
        self.assertEqual(body["coaching"]["mode"], "MODEL_VALIDATED")   # read, not thrown away
        for hidden in ("repairs", "schema_keys", "contextual", "rejected"):
            self.assertNotIn(hidden, body["coaching"])
        paths = self.client.get(f"/v1/sessions/{self.sid}/coaching-paths", headers=self.h(self.faculty)).json()
        self.assertEqual(paths["paths"], {"model": 1})
        self.assertGreaterEqual(paths["repairs"].get("json_extracted", 0), 1)
        self.assertIn("extra:extra_note", paths["schema_keys"])
        self.assertIn("missing:thread", paths["schema_keys"])
        self.assertEqual(paths["contextual_fallbacks"], 0)

    def test_levels_return_with_the_transition_flag(self):
        coach, _ = self.engine_coach([answer()])
        with patch.dict(os.environ, {"NIT_STUDENT_LEVEL_VISIBLE": "1"}), \
             patch.object(nit, "coach_question", side_effect=coach), \
             patch.object(nit, "model_gateway", return_value=object()):
            body = self.client.post(f"/v1/sessions/{self.sid}/questions",
                                    json={"question": "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?"},
                                    headers=self.h(self.student)).json()
        self.assertEqual(body["level"], "mid")

    def test_without_a_model_the_class_still_answers(self):
        coach, _ = self.engine_coach([])
        with patch.object(nit, "coach_question", side_effect=coach), patch.object(nit, "model_gateway", return_value=None):
            response = self.client.post(f"/v1/sessions/{self.sid}/questions",
                                        json={"question": "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?"},
                                        headers=self.h(self.student))
        self.assertEqual(response.status_code, 201, response.text)
        question = response.json()["coaching"]["follow_up_question"]
        self.assertNotIn(question, tk.GENERAL_PROBES)   # not a stock sentence: it is built from the student's words
        self.assertTrue(question.endswith("?") and "\u2018" in question, question)

    def test_lesson_model_review_api(self):
        self.store_model()
        with patch.object(nit, "evidence_fingerprint", return_value=lm.evidence_fingerprint_of(EVIDENCE)):
            view = self.client.get(f"/v1/materials/{self.material_id}/lesson-model", headers=self.h(self.faculty)).json()
            self.assertFalse(view["stale"])
            self.assertEqual(len(view["items"]["concepts"]), 4)
            concept = view["items"]["concepts"][0]["id"]
            ok = self.client.post(f"/v1/materials/{self.material_id}/lesson-model/reviews",
                                  json={"expected_version": view["version"],
                                        "items": [{"item_id": concept, "decision": "confirm"}]},
                                  headers=self.h(self.faculty))
            self.assertEqual(ok.status_code, 200, ok.text)
            self.assertNotEqual(ok.json()["version"], view["version"])
            stale = self.client.post(f"/v1/materials/{self.material_id}/lesson-model/reviews",
                                     json={"expected_version": view["version"],
                                           "items": [{"item_id": concept, "decision": "reject"}]},
                                     headers=self.h(self.faculty))
            self.assertEqual(stale.status_code, 409)
            self.assertEqual(self.client.get(f"/v1/materials/{self.material_id}/lesson-model",
                                             headers=self.h(self.student)).status_code, 403)
        with patch.object(nit, "evidence_fingerprint", return_value="other"):
            view = self.client.get(f"/v1/materials/{self.material_id}/lesson-model", headers=self.h(self.faculty)).json()
            self.assertTrue(view["stale"], "a re-approval makes the stored model stale")

    def test_build_without_a_model_provider_fails_cleanly(self):
        with SessionLocal() as db:
            record = lesson_models.LessonModelRecord(material_id=self.material_id, requested_by=self.faculty_id)
            db.add(record)
            db.commit()
            record_id = record.id
        with patch.object(nit, "signed_evidence", return_value=EVIDENCE), \
             patch.object(nit, "lesson_gateway", return_value=None):
            lesson_models.build(record_id)
        with SessionLocal() as db:
            record = db.get(lesson_models.LessonModelRecord, record_id)
            self.assertEqual((record.status, record.error), ("FAILED", "model_unavailable"))
        g = Mock()
        g.generate.return_value = SimpleNamespace(text=json.dumps(PROPOSAL, ensure_ascii=False))
        with SessionLocal() as db:
            record = lesson_models.LessonModelRecord(material_id=self.material_id, requested_by=self.faculty_id)
            db.add(record)
            db.commit()
            record_id = record.id
        with patch.object(nit, "signed_evidence", return_value=EVIDENCE), \
             patch.object(nit, "lesson_gateway", return_value=g):
            lesson_models.build(record_id)
        with SessionLocal() as db:
            record = db.get(lesson_models.LessonModelRecord, record_id)
            self.assertEqual(record.status, "READY")
            self.assertEqual(db.get(lesson_models.LessonModelCurrent, self.material_id).record_id, record_id)


EXPANSIONS = {"expansions": [
    {"type": "boundary_condition", "anchor": ["양육 태도의 일관성"],
     "hint": "일관성이 오히려 자녀의 변화 요구를 막는 경우는 언제일까요?",
     "basis": "발달 단계에 따라 같은 양육 태도가 다르게 작용한다는 분야 논의에 기댄 질문", "note_ids": ["n1", "n9"]},
    {"type": "counterexample", "anchor": ["긍정적 관계"],
     "hint": "가까운 관계인데도 갈등이 커지는 사례는 어떻게 설명할 수 있을까요?",
     "basis": "관계의 질과 갈등의 양이 반드시 반비례하지 않는다는 관점", "note_ids": []},
    {"type": "counterexample", "anchor": ["긍정적 관계"],
     "hint": "친밀함이 오히려 부담이 되는 상황이 있다면 어떤 조건일까요?",
     "basis": "친밀도가 높아도 자율성 요구와 부딪힐 수 있다는 관점", "note_ids": []},
    {"type": "missing_factor", "anchor": ["긍정적 관계"],            # a third one for the same concept
     "hint": "관계에서 빠진 요인이 있다면 무엇부터 점검해 볼 수 있을까요?",
     "basis": "관계 만족도에는 소통 방식과 같은 다른 요인이 함께 작용한다는 관점", "note_ids": []},
    {"type": "counterexample", "anchor": ["자녀에 대한 이해"],
     "hint": "2019년 연구에서 이해가 중요하다고 밝혀졌다는데 맞을까요?",   # states a fact with a year
     "basis": "특정 연도의 연구 결과를 인용한 질문", "note_ids": []},
    {"type": "counterexample", "anchor": ["없는 개념"],
     "hint": "이 개념이 항상 성립할까요 아니면 조건이 있을까요?",
     "basis": "임의의 개념에 대한 질문입니다", "note_ids": []},
    {"type": "counterexample", "anchor": ["자녀에 대한 이해"],
     "hint": "자녀를 이해한다는 것은 어디까지를 말하는 것일까요?", "basis": "", "note_ids": []},
]}


class FakeResearcher:
    def notes(self, terms, topic=""):
        return [{"id": "n1", "term": "양육 태도의 일관성", "title": "양육 일관성 개관",
                 "url": "https://example.org/parenting", "snippet": "일관성의 효과는 발달 단계에 따라 달라질 수 있다는 개관 자료"}]


def expanded(researcher=None, payload=EXPANSIONS):
    reply = SimpleNamespace(text=json.dumps(payload, ensure_ascii=False), provider="mock", model="mock")
    return lm.expand(lesson(), gateway_of(reply), researcher)


class ExternalExpansionTests(unittest.TestCase):
    def test_external_seeds_are_questions_anchored_to_signed_evidence(self):
        model, stats = expanded(FakeResearcher())
        external = [s for s in model["inquiry_seeds"] if s.get("origin") == "external"]
        self.assertEqual(stats["added"], 3)
        self.assertEqual(len(external), 3)
        concepts = {c["id"]: c for c in model["concepts"]}
        for seed in external:
            self.assertEqual(seed["status"], "inferred")           # unconfirmed until faculty confirm
            self.assertTrue(seed["hint"].endswith("?"))
            self.assertEqual(seed["evidence_ids"], concepts[seed["anchor"][0]]["evidence_ids"])
            self.assertTrue(seed["id"].startswith("s_"))
        cited = next(s for s in external if s["hint"].startswith("일관성이"))
        self.assertEqual(cited["basis_kind"], "web")
        self.assertEqual(cited["sources"], [{"title": "양육 일관성 개관", "url": "https://example.org/parenting"}])
        self.assertEqual(next(s for s in external if s["hint"].startswith("가까운"))["basis_kind"], "model")

    def test_bad_proposals_are_dropped_by_rule(self):
        _, stats = expanded()
        self.assertEqual(stats["dropped"], {"external_concept_limit": 1, "external_hint_has_fact": 1,
                                            "external_anchor_unknown": 1, "external_basis_missing": 1})
        self.assertEqual(stats["notes"], 0)

    def test_a_note_the_search_did_not_return_is_never_cited(self):
        model, _ = expanded(FakeResearcher())
        urls = {x["url"] for s in model["inquiry_seeds"] for x in s.get("sources", [])}
        self.assertEqual(urls, {"https://example.org/parenting"})

    def test_failures_never_break_the_model(self):
        broken = Mock()
        broken.generate.side_effect = RuntimeError("provider text must not leak")
        before = lesson()
        model, stats = lm.expand(before, broken)
        self.assertEqual(model["inquiry_seeds"], before["inquiry_seeds"])
        self.assertEqual((stats["added"], stats["failed_calls"]), (0, 1))
        self.assertNotIn("leak", json.dumps(stats))
        self.assertEqual(lm.expand(before, None)[0], before)

    def test_old_seeds_and_ids_stay_the_same(self):
        before = lesson()
        model, _ = expanded()
        self.assertTrue({s["id"] for s in before["inquiry_seeds"]} <= {s["id"] for s in model["inquiry_seeds"]})

    def test_a_course_uses_only_confirmed_external_seeds_and_only_when_it_allows_them(self):
        model, _ = expanded()
        external = [s["id"] for s in model["inquiry_seeds"] if s.get("origin") == "external"]
        confirmed = lm.apply_reviews(model, [{"item_id": external[0], "decision": "confirm"}])

        def used(m, allow):
            return {s["id"] for s in lm.for_course(m, allow)["inquiry_seeds"]} & set(external)

        self.assertEqual(used(confirmed, False), set())
        self.assertEqual(used(model, True), set())                 # unconfirmed stays out
        self.assertEqual(used(confirmed, True), {external[0]})
        self.assertIs(lm.for_course(lesson(), True) is not None, True)

    def test_selection_hands_the_model_the_basis_only_for_external_seeds(self):
        model, _ = expanded()
        external = [s for s in model["inquiry_seeds"] if s.get("origin") == "external"]
        model = lm.apply_reviews(model, [{"item_id": s["id"], "decision": "confirm"} for s in external])
        slice_ = lm.select(model, ["양육 태도의 일관성이 중요하다고 생각해요"], stage="hypothesis")
        by_id = {s["id"]: s for s in slice_["seeds"]}
        picked = [s for s in by_id.values() if s.get("origin") == "external"]
        self.assertTrue(picked)
        self.assertTrue(all(s["basis"] for s in picked))
        self.assertTrue(all("basis" not in s for s in by_id.values() if s.get("origin") != "external"))

    def test_the_coach_gets_the_basis_but_may_not_copy_it(self):
        model, _ = expanded()
        external = [s for s in model["inquiry_seeds"] if s.get("origin") == "external"]
        model = lm.apply_reviews(model, [{"item_id": s["id"], "decision": "confirm"} for s in external])
        g = gateway_of(answer())
        run(g, "양육 태도의 일관성이 왜 중요한지 궁금해요", model=model)
        sent = json.loads(g.generate.call_args[0][1])
        self.assertTrue(any(s.get("basis") for s in sent["lesson_model"]["seeds"]))
        self.assertIn("basis", engine.SYSTEM_THINKING)
        with self.assertRaises(engine.InvalidModelOutput):
            engine.validate_model_response(answer(follow_up_question="발달 단계에 따라 같은 양육 태도가 다르게 작용한다는 분야 논의가 있을까요?").text,
                                           [], ["발달 단계에 따라 같은 양육 태도가 다르게 작용한다는 분야 논의가 있을까요?"], thinking=True)


class SearchResearcherTests(unittest.TestCase):
    def reply(self, results):
        body = json.dumps({"results": results}).encode()
        response = Mock()
        response.read.return_value = body
        response.__enter__ = lambda s: response
        response.__exit__ = lambda *a: False
        return response

    def test_notes_keep_only_https_sources_with_text(self):
        import runtime.research as research
        opener = Mock(return_value=self.reply([
            {"title": "좋은 자료", "url": "https://example.org/a", "content": "분야의 다른 관점을 정리한 충분히 긴 요약 문장입니다"},
            {"title": "평문", "url": "http://example.org/b", "content": "http 주소는 버립니다 http 주소는 버립니다"},
            {"title": "짧음", "url": "https://example.org/c", "content": "짧다"}]))
        notes = research.SearchResearcher("https://search.example/api", "k", opener=opener).notes(["일관성"], "부모 교육")
        self.assertEqual([n["url"] for n in notes], ["https://example.org/a"])
        sent = json.loads(opener.call_args[0][0].data)
        self.assertIn("부모 교육 일관성", sent["query"])

    def test_firecrawl_shape_and_request(self):
        import runtime.research as research
        response = Mock()
        response.read.return_value = json.dumps({"success": True, "data": {"web": [
            {"title": "개관", "url": "https://example.org/f", "description": "분야의 다른 관점을 정리한 충분히 긴 설명 문장입니다"}]}}).encode()
        response.__enter__ = lambda s: response
        response.__exit__ = lambda *a: False
        opener = Mock(return_value=response)
        notes = research.SearchResearcher("https://api.firecrawl.dev/v2/search", "k", opener=opener).notes(["일관성"])
        self.assertEqual([n["url"] for n in notes], ["https://example.org/f"])
        request = opener.call_args[0][0]
        self.assertEqual(json.loads(request.data), {"query": "일관성", "limit": 2})
        self.assertEqual(request.get_header("Authorization"), "Bearer k")

    def test_a_failed_search_is_skipped_and_the_budget_stops_the_rest(self):
        import runtime.research as research
        import urllib.error
        opener = Mock(side_effect=urllib.error.URLError("down"))
        self.assertEqual(research.SearchResearcher("https://s.example", "k", opener=opener).notes(["a", "b"]), [])
        ticks = iter([0, 0, 100, 100])
        slow = Mock(return_value=self.reply([]))
        research.SearchResearcher("https://s.example", "k", opener=slow, budget=10, clock=lambda: next(ticks)).notes(["a", "b", "c"])
        self.assertEqual(slow.call_count, 1)

    def test_configuration_and_modes(self):
        import runtime.research as research
        with self.assertRaises(ValueError):
            research.SearchResearcher("http://insecure.example", "k")
        with patch.dict(os.environ, {"NIT_RESEARCH_MODE": "search", "NIT_SEARCH_URL": "", "NIT_SEARCH_API_KEY": ""}):
            self.assertIsNone(research.researcher())
        with patch.dict(os.environ, {"NIT_RESEARCH_MODE": "bogus"}):
            self.assertEqual(research.mode(), "model")


class ExternalEndpointTests(unittest.TestCase):
    setUpClass = classmethod(EndpointTests.setUpClass.__func__)
    tearDownClass = classmethod(EndpointTests.tearDownClass.__func__)
    setUp = EndpointTests.setUp
    h = staticmethod(EndpointTests.h)
    engine_coach = EndpointTests.engine_coach

    def store(self, confirmed):
        model, _ = expanded()
        for seed in model["inquiry_seeds"]:
            if seed.get("origin") == "external" and confirmed:
                seed["status"] = "confirmed"
        with SessionLocal() as db:
            record = lesson_models.LessonModelRecord(material_id=self.material_id, status=lesson_models.READY,
                requested_by=self.faculty_id, evidence_fingerprint=model["evidence_fingerprint"],
                generation_policy=model["generation_policy"], model_json=json.dumps(model, ensure_ascii=False))
            db.add(record)
            db.flush()
            lesson_models._point(db, self.material_id, record)
            db.commit()
        return model

    def seen_by_the_coach(self, model):
        coach, calls = self.engine_coach([answer()])
        with patch.object(nit, "coach_question", side_effect=coach), \
             patch.object(nit, "evidence_fingerprint", return_value=model["evidence_fingerprint"]), \
             patch.object(nit, "model_gateway", return_value=object()):
            self.client.post(f"/v1/sessions/{self.sid}/questions",
                             json={"question": "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?"},
                             headers=self.h(self.student))
        return [s for s in calls[0]["lesson_model"]["inquiry_seeds"] if s.get("origin") == "external"]

    def test_the_course_switch_is_faculty_only_and_off_by_default(self):
        url = f"/v1/courses/{self.course_id}/research"
        self.assertFalse(self.client.get(url, headers=self.h(self.faculty)).json()["enabled"])
        self.assertEqual(self.client.put(url, json={"enabled": True}, headers=self.h(self.student)).status_code, 403)
        on = self.client.put(url, json={"enabled": True}, headers=self.h(self.faculty)).json()
        self.assertTrue(on["enabled"])
        self.assertTrue(self.client.get(url, headers=self.h(self.faculty)).json()["enabled"])

    def test_external_seeds_reach_coaching_only_when_on_and_confirmed(self):
        model = self.store(confirmed=True)
        self.assertEqual(self.seen_by_the_coach(model), [])        # the course has not allowed them
        self.client.put(f"/v1/courses/{self.course_id}/research", json={"enabled": True}, headers=self.h(self.faculty))
        with patch("runtime.research.SearchResearcher.notes", side_effect=AssertionError("no search during a turn")):
            self.assertEqual(len(self.seen_by_the_coach(model)), 3)

    def test_unconfirmed_external_seeds_never_reach_coaching(self):
        model = self.store(confirmed=False)
        self.client.put(f"/v1/courses/{self.course_id}/research", json={"enabled": True}, headers=self.h(self.faculty))
        self.assertEqual(self.seen_by_the_coach(model), [])

    def test_build_adds_external_seeds_once_and_a_failure_keeps_the_model(self):
        reply = SimpleNamespace(text=json.dumps(EXPANSIONS, ensure_ascii=False), provider="mock", model="mock")
        base = lesson()
        stats = lesson_models._expand(base, gateway_of(reply), None)
        self.assertEqual((stats["mode"], stats["added"]), ("model", 3))
        before = lesson()
        failed = lesson_models._expand(before, gateway_of(), None)   # an exhausted mock raises inside expand
        self.assertEqual(before["inquiry_seeds"], lesson()["inquiry_seeds"])
        self.assertEqual(failed["added"], 0)
        with patch.dict(os.environ, {"NIT_RESEARCH_MODE": "off"}):
            self.assertEqual(lesson_models._expand(lesson(), gateway_of(), None), {"mode": "off"})


if __name__ == "__main__":
    unittest.main()


class HybridDefineTests(unittest.TestCase):
    def _check(self, text, question='공포 소구가 뭐예요?', ids=()):
        import runtime.thinking as tk
        return tk.check_support({'type': 'define', 'text': text, 'evidence_ids': list(ids)},
                                allowed=['hint', 'compare', 'example', 'define'], allowed_ids=['p1:b1'],
                                evidence_texts=[], thread={}, history={}, streak=0, model=None, said=[question])

    def test_short_definition_of_the_students_term_passes(self):
        support, dropped = self._check('공포 소구는 위험이나 불안을 보여 주어 행동을 이끄는 광고 방식을 말해요.')
        self.assertIsNone(dropped)
        self.assertEqual(support['type'], 'define')

    def test_reasons_and_effects_are_not_definitions(self):
        for text in ('공포 소구는 불안을 자극하기 때문에 효과가 커요.',
                     '공포 소구는 구매 의도에 영향을 주는 방식이에요.'):
            self.assertEqual(self._check(text)[1], 'support_define_reasoning')

    def test_definition_must_be_about_what_the_student_said(self):
        self.assertEqual(self._check('유머 소구는 웃음을 이용해 호감을 얻는 방식이에요.')[1], 'support_define_off_term')

    def test_shape_limits(self):
        self.assertEqual(self._check('공포 소구는 불안을 보여 주는 방식이에요. 광고에서 자주 써요.')[1], 'support_define_shape')
        self.assertEqual(self._check('공포 소구는 ' + '아주 ' * 40 + '방식이에요.')[1], 'support_define_shape')
