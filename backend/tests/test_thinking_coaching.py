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
from learningx.api import app  # noqa: E402
from learningx.security import issue_token  # noqa: E402
from learningx.storage import Course, Material, Member, SessionLocal, User, uid  # noqa: E402
try:
    from judge_stub import model_judges  # noqa: F401  (also installs the offline default judgment for the tests)
except ImportError:  # run as tests.test_x (CI)
    from tests.judge_stub import model_judges  # noqa: F401

nit._modules()
import runtime.coaching as engine  # noqa: E402
import runtime.thinking as tk  # noqa: E402

EVIDENCE = [
    {"page": 12, "block_id": "b0034", "text": "부모의 자기 이해는 양육 태도의 일관성에 영향을 준다."},
    {"page": 12, "block_id": "b0036", "text": "양육 태도의 일관성은 자녀가 부모의 마음을 이해하는 데 도움이 된다."},
    {"page": 13, "block_id": "b0040", "text": "자녀에 대한 이해는 부모와 자녀의 긍정적 관계의 바탕이다."},
]
def answer(**extra):
    body = {"schema_version": "nit_coaching_v1", "question_level": "analyze", "evidence_ids": [],
            "follow_up_question": "자기 이해가 있을 때와 없을 때 자녀를 대하는 태도는 어떻게 다를까요?",
            "thread": {"stage": "reason", "claims": [], "grounding": {"concepts": [], "relations": []},
                       "shift": "", "probe": {"seed_id": None, "grounded": False}},
            "reflection": "부모의 자기 이해가 왜 필요한지 궁금하군요."}
    body.update(extra)
    return SimpleNamespace(text=json.dumps(body, ensure_ascii=False), provider="mock", model="mock")


def run(gateway, question, history=None):
    with patch.object(engine, "signed_evidence_coach", return_value={"evidence": EVIDENCE[:1]}), \
         patch.object(engine, "verify_signed_evidence", return_value=EVIDENCE):
        return engine.run_coaching(Path(TEMP.name), question, "PERMITTED", True, "s" * 40, "student", gateway,
                                   history=history, thinking=True)


def gateway_of(*responses):
    g = Mock()
    g.generate.side_effect = list(responses)
    return g


class GuardrailTests(unittest.TestCase):
    def check(self, **extra):
        return run(gateway_of(answer(**extra), answer(**extra)), "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?")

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
        result = run(gateway_of(raw), "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?")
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
        result = run(g, "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?")
        self.assertEqual(result["path"], "model_retry")
        self.assertIn("사유 코드: unsafe_followup_format", g.generate.call_args_list[1].args[1])

    def test_an_answer_hint_in_the_question_still_falls_back(self):
        """The platform's purpose is not relaxed: a question that gives the answer never reaches a student."""
        bad = answer(follow_up_question="자기 이해가 핵심이라는 결론은 맞다고 보시나요?")
        result = run(gateway_of(bad, bad), "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?")
        self.assertEqual(result["mode"], "DETERMINISTIC_FALLBACK")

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


STUCK_REFLECTION = "모르겠다고 솔직하게 말해 주었군요."


class DialogueSprintTests(unittest.TestCase):
    """The seven dialogue problems: origin, misconceptions, repeated asks, adaptive support,
    real progress, closing reframe, separated feedback."""
    FIRST = "부모가 되기 전에 자기 이해가 필요한 이유는 무엇일까?"
    COACHES = ["자기 이해가 있을 때와 없을 때 자녀를 대하는 태도는 어떻게 다를까요?",
               "그 생각이 맞으려면 어떤 조건이 필요할까요?",
               "그 생각에 들어맞지 않는 경우도 있을까요?"]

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
        run(g, self.TEXT, history=self.history())
        sent = json.loads(g.generate.call_args.args[1])
        self.assertEqual(sent["origin"], {"first_question": self.FIRST})
        g = gateway_of(self.say(reflection="점심으로 김밥을 먹었군요.", thread=self.thread(stage="reason")))
        run(g, "점심으로 김밥을 먹었어요 아주 맛있었습니다", history=self.history())
        self.assertTrue(json.loads(g.generate.call_args.args[1])["origin"]["maybe_drifted"])
        g = gateway_of(answer())
        run(g, self.FIRST)
        self.assertNotIn("origin", json.loads(g.generate.call_args.args[1]))  # the first utterance has no origin yet

    def test_drifting_follow_up_is_retried_then_returns_to_the_first_question(self):
        drift = answer(reflection="점심으로 김밥을 먹었군요.", thread=self.thread(stage="reason", concern="drift"),
                       follow_up_question="그 김밥에는 어떤 재료가 들어갔나요?")
        back = answer(reflection="점심으로 김밥을 먹었군요.", thread=self.thread(stage="reason", concern="drift"),
                      follow_up_question="그 이야기가 처음에 궁금했던 부모의 자기 이해와 어떻게 이어질까요?")
        result = run(gateway_of(drift, back), "점심으로 김밥을 먹었어요 아주 맛있었습니다",
                     history=self.history())
        self.assertEqual((result["mode"], result["path"], result["drift"]), ("MODEL_VALIDATED", "model_retry", True))
        self.assertNotIn("soft_flags", result)
        # Both attempts drift: accepted on the last attempt but logged, never a dead end.
        stubborn = run(gateway_of(drift, drift), "점심으로 김밥을 먹었어요 아주 맛있었습니다",
                       history=self.history())
        self.assertEqual(stubborn["mode"], "MODEL_VALIDATED")
        self.assertIn("guardrail_off_origin", stubborn["soft_flags"])

    def test_a_reworded_repeat_is_a_soft_signal(self):
        again = answer(thread=self.thread(), follow_up_question="그 생각이 맞으려면 어떤 조건이 필요한가요?",
                       reflection="자기 이해가 태도를 바꾼다고 보는군요.")
        fresh = answer(thread=self.thread(), reflection="자기 이해가 태도를 바꾼다고 보는군요.",
                       follow_up_question="주변에서 비슷한 상황을 겪은 부모의 사례를 하나 떠올릴 수 있을까요?")
        history = self.history(2)
        result = run(gateway_of(again, fresh), self.TEXT, history=history)
        self.assertEqual(result["path"], "model_retry")
        self.assertEqual(tk.similarity("그 생각이 맞으려면 어떤 조건이 필요할까요?", "그 생각이 맞으려면 어떤 조건이 필요할까요"), 1.0)
        # Not the same question: a different one passes without any flag.
        ok = run(gateway_of(fresh), self.TEXT, history=history)
        self.assertEqual(ok["path"], "model")
        self.assertNotIn("soft_flags", ok)

    def test_same_kind_of_thinking_again_is_retried_and_activities_are_sent(self):
        history = self.history(3, activities=["counterexample", "counterexample"])
        g = gateway_of(self.say(thread=self.thread(activities=["counterexample"])),
                       self.say(thread=self.thread(activities=["example"]),
                                follow_up_question="평소 아는 부모를 떠올려 한 가지 사례를 적어 볼까요?"))
        result = run(g, self.TEXT, history=history)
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
        result = run(g, self.TEXT, history=history)
        self.assertTrue(json.loads(g.generate.call_args.args[1])["reframe"]["due"])
        self.assertEqual(result["reframe"], {"asked": True, "first": self.FIRST})
        # The model does not take the step: it is taken for it, after one retry.
        stubborn = self.say(thread=self.thread())
        forced = run(gateway_of(stubborn, stubborn), self.TEXT, history=history)
        self.assertEqual(forced["follow_up_question"], tk.REFRAME_PROBE)
        self.assertIn("reframe_forced", forced["soft_flags"])
        self.assertTrue(forced["thread"]["reframe"])
        # A student who already wrote the final question is not asked again.
        done = run(gateway_of(self.say(thread=self.thread(stage="final"),
                                       follow_up_question="이 질문을 교수님께 전달해 볼까요?")),
                   self.TEXT, history=history)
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
        result = run(g, "모르겠어요", history=self.history())
        self.assertEqual(result["support"], {"type": "example",
                         "text": "예를 들어 아이가 속상해 하는 장면을 하나 떠올려 보세요.", "evidence_refs": []})
        self.assertEqual(json.loads(g.generate.call_args.args[1])["scaffold"], {"level": 1,
                         "allowed": ["hint", "compare", "example"]})

    def test_explanation_needs_a_real_problem_and_a_signed_page(self):
        text = "양육 태도의 일관성은 자녀가 부모의 마음을 헤아리도록 돕는다고 교안에 나와 있어요."
        explain = {"type": "explain", "text": text, "evidence_ids": ["p12:b0034"]}
        # Not earned on the first stuck turn: dropped, the dialogue goes on.
        early = run(gateway_of(self.say(thread=self.thread(stage="reason"), support=explain, reflection=STUCK_REFLECTION)),
                    "모르겠어요", history=self.history())
        self.assertEqual((early["mode"], early.get("support")), ("MODEL_VALIDATED", None))
        self.assertEqual(early["support_dropped"], "support_type_not_allowed")
        # Second stuck turn in a row: allowed, tied to a signed page.
        late = run(gateway_of(self.say(thread=self.thread(stage="reason"), support=explain, reflection=STUCK_REFLECTION)),
                   "모르겠어요", history=self.history(2, stuck_streak=1))
        self.assertEqual(late["support"]["type"], "explain")
        self.assertEqual(late["support"]["evidence_refs"], [{"id": "p12:b0034", "page": 12}])
        # An explanation without a cited page, or with an unapproved one, never reaches the student.
        for bad in ({**explain, "evidence_ids": []}, {**explain, "evidence_ids": ["p99:zzz"]}):
            result = run(gateway_of(self.say(thread=self.thread(stage="reason"), support=bad, reflection=STUCK_REFLECTION)),
                         "모르겠어요", history=self.history(2, stuck_streak=1))
            self.assertIsNone(result.get("support"))
            self.assertTrue(result["support_dropped"])

    def test_support_that_tells_the_lesson_or_asks_is_dropped(self):
        for bad, reason in (
                ({"type": "hint", "text": "어떤 사례가 있을까요?", "evidence_ids": []}, "support_shape"),
                ({"type": "hint", "text": "정답은 일관성이에요, 이렇게 생각해 보세요.", "evidence_ids": []}, "support_answer_leak"),
                ({"type": "advice", "text": "이렇게 생각해 보세요, 도움이 될 거예요.", "evidence_ids": []}, "support_type_not_allowed")):
            with self.subTest(reason=reason):
                result = run(gateway_of(self.say(thread=self.thread(), support=bad)), self.TEXT,
                             history=self.history())
                self.assertEqual(result["mode"], "MODEL_VALIDATED")
                self.assertIsNone(result.get("support"))
                self.assertEqual(result["support_dropped"], reason)

    def test_progress_is_read_by_criteria_and_odd_values_are_not_fatal(self):
        good = {"accuracy": "ok", "relevance": "ok", "logic": "partial", "depth": "weak", "change": "improved"}
        result = run(gateway_of(self.say(thread=self.thread(progress=good))), self.TEXT,
                     history=self.history())
        self.assertEqual(result["thread"]["progress"], good)
        odd = run(gateway_of(self.say(thread=self.thread(progress={"accuracy": "great", "change": "wow"}))), self.TEXT,
                  history=self.history())
        self.assertEqual(odd["mode"], "MODEL_VALIDATED")
        self.assertEqual(odd["thread"]["progress"]["accuracy"], "unknown")
        self.assertIsNone(odd["thread"]["progress"]["change"])

    def test_a_question_is_not_proposed_while_a_misconception_stands_or_when_it_got_worse(self):
        final = self.thread(stage="final")
        ok = run(gateway_of(self.say(thread={**final, "progress": {"change": "improved"}},
                                     follow_up_question="이 질문을 교수님께 전달해 볼까요?")),
                 self.TEXT, history=self.history(2))
        self.assertTrue(ok["final_proposal"])
        for extra in ({"concern": "misconception"}, {"progress": {"change": "regressed"}}):
            result = run(gateway_of(self.say(thread={**final, **extra}, follow_up_question="이 질문을 교수님께 전달해 볼까요?")),
                         self.TEXT, history=self.history(2))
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

    def engine_coach(self, responses):
        """coach_question running the real engine with a scripted model; returns the calls made."""
        g = gateway_of(*responses)
        calls = []

        def coach(out, student, text, policy, approved, *, use_model=True, objective=None, history=None,
                  thinking=False, **_):
            calls.append({"history": history, "thinking": thinking})
            # The scripted model answers whenever it has answers left (the suitability check is
            # left without a model so it decides by its rules).
            return run(g if responses else None, text, history=history)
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
        coach, calls = self.engine_coach([
            answer(),
            answer(follow_up_question="부모가 항상 엄격한 태도를 일관되게 유지해도 관계가 좋아질까요?",
                   reflection="자기 이해와 일관적인 태도를 연결했네요.",
                   thread={"stage": "hypothesis", "claims": ["자기 이해 → 일관적인 태도"],
                           "grounding": {"concepts": ["c1"]},
                           "probe": {"seed_id": "s1", "grounded": True}}),
            answer(question_level="evaluate", follow_up_question="이 질문을 교수자에게 전달해 볼까요?",
                   reflection="처음엔 이유를 물었지만 이제는 원인을 구분할 기준을 묻고 있어요.",
                   thread={"stage": "final", "probe": {"seed_id": None}}),
        ])
        with patch.object(nit, "coach_question", side_effect=coach), \
             patch.object(nit, "model_gateway", return_value=object()):
            body = self.client.post(f"/v1/sessions/{self.sid}/questions",
                                    json={"question": "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?"},
                                    headers=self.h(self.student)).json()
            revised = self.client.post(f"/v1/session-questions/{body['id']}/revisions",
                                       json={"text": "부모가 자신을 알면 일관적인 태도를 보일 수 있을 것 같아요."},
                                       headers=self.h(self.student)).json()
        self.assertTrue(all(c["thinking"] for c in calls))
        self.assertNotIn("lesson_model", calls[0])  # the knowledge model is retired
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
        for secret in ("seed_id", "grounding", "claims", "turn_log"):
            self.assertNotIn(secret, text)
        # Claims are thinking steps; the student's own final question is what reaches faculty.
        final = "관계가 나빠진 사례에서 부모의 자기 이해 부족과 자녀 이해 부족의 영향을 어떤 기준으로 구분할 수 있을까요?"
        with patch.object(nit, "coach_question", side_effect=coach), model_judges("analyze"):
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
                  thinking=False, **_):
            return run(g, text, history=history)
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
                  thinking=False, **_):
            return run(g, text, history=history)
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

    def test_model_waiting_time_and_retries_are_counted_for_operators_only(self):
        waited = SimpleNamespace(text=json.dumps({"follow_up_question": "자기 이해가 있을 때와 없을 때 자녀를 대하는 태도는 어떻게 다를까요?"},
                                                 ensure_ascii=False),
                                 provider="mock", model="router-model-x", elapsed_ms=52_000, timeout_retried=True, attempts=3)
        g = gateway_of(waited)

        def coach(out, student, text, policy, approved, *, use_model=True, objective=None, history=None,
                  thinking=False, **_):
            return run(g, text, history=history)
        with patch.object(nit, "coach_question", side_effect=coach), patch.object(nit, "model_gateway", return_value=object()):
            body = self.client.post(f"/v1/sessions/{self.sid}/questions",
                                    json={"question": "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?"},
                                    headers=self.h(self.student)).json()
        self.assertEqual(body["coaching"]["mode"], "MODEL_VALIDATED")
        for hidden in ("model_observability", "elapsed_ms", "calls"):
            self.assertNotIn(hidden, body["coaching"])
        paths = self.client.get(f"/v1/sessions/{self.sid}/coaching-paths", headers=self.h(self.faculty)).json()
        self.assertEqual(paths["latency_ms"], {"n": 1, "p50": 52_000, "p90": 52_000, "max": 52_000})
        self.assertEqual((paths["model_retries"], paths["extra_model_calls"]), (1, 2))
        self.assertEqual(paths["timeouts_lost"], 0)
        self.assertEqual(paths["served_models"], {"router-model-x": 1})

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

class HybridDefineTests(unittest.TestCase):
    def _check(self, text, question='공포 소구가 뭐예요?', ids=()):
        import runtime.thinking as tk
        return tk.check_support({'type': 'define', 'text': text, 'evidence_ids': list(ids)},
                                allowed=['hint', 'compare', 'example', 'define'], allowed_ids=['p1:b1'],
                                evidence_texts=[], thread={}, history={}, streak=0, said=[question])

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


class SimpleDefinitionTests(unittest.TestCase):
    """A plain "what is X?" question gets the meaning and the core idea (two sentences), then the question."""
    ASK = "자기 이해가 뭐예요?"
    TWO = "자기 이해는 자신의 생각과 감정을 스스로 알아차리는 일을 말해요. 자신을 돌아보는 힘의 하나로 볼 수 있어요."

    def _check(self, text, simple=True, question=ASK):
        return tk.check_support({"type": "define", "text": text, "evidence_ids": []},
                                allowed=["hint", "define"], allowed_ids=[], evidence_texts=[], thread={},
                                history={}, streak=0, said=[question], simple=simple)

    def test_detects_only_plain_meaning_questions(self):
        for yes in ("공포 소구가 뭐예요?", "소구는 무엇인가요?", "공포 소구의 뜻이 뭐야?", "자기 이해의 의미가 뭘까요?"):
            self.assertTrue(tk.simple_definition_question(yes), yes)
        for no in ("공포 소구는 왜 효과가 있어요?", "공포 소구와 유머 소구의 차이가 뭐예요?", "뭐예요?",
                   "부모가 되기 전에 나를 이해해야 하는 이유는 무엇일까?", "공포 소구는 어떻게 쓰나요?", "", None):
            self.assertFalse(tk.simple_definition_question(no), no)

    def test_two_sentences_pass_only_for_simple_questions(self):
        support, dropped = self._check(self.TWO)
        self.assertEqual((support["type"], dropped), ("define", None))
        self.assertEqual(self._check(self.TWO, simple=False)[1], "support_define_shape")

    def test_still_no_reasons_relations_or_a_third_sentence(self):
        self.assertEqual(self._check("자기 이해는 나를 아는 일이에요. 그래서 양육 태도가 일관돼요.")[1], "support_define_reasoning")
        self.assertEqual(self._check("자기 이해는 나를 아는 일이에요. 자신을 돌아보는 힘이에요. 누구나 길러 갈 수 있어요.")[1],
                         "support_define_shape")
        self.assertEqual(self._check("자기 이해는 나를 아는 일이에요. 결론은 정답이에요.")[1], "support_define_reasoning")
        self.assertEqual(self._check("유머 소구는 웃음을 이용하는 방식이에요. 호감을 얻는 데 써요.")[1], "support_define_off_term")

    def test_length_limit_is_200(self):
        self.assertEqual(self._check("자기 이해는 " + "아주 " * 70 + "일이에요.")[1], "support_shape")      # over 200
        self.assertIsNone(self._check("자기 이해는 " + "아주 " * 40 + "일이에요. 자신을 돌아보는 힘이에요.")[1])  # about 150

    def test_the_model_is_told_and_asked_again_when_the_definition_is_missing(self):
        good = answer(support={"type": "define", "text": self.TWO, "evidence_ids": []})
        g = gateway_of(answer(), good)
        result = run(g, self.ASK)
        sent = json.loads(g.generate.call_args_list[0].args[1])
        self.assertEqual(sent["define"], {"allowed": True, "simple": True, "max_chars": 200, "sentences": 2})
        self.assertEqual(g.generate.call_count, 2)
        self.assertEqual(result["support"]["type"], "define")
        self.assertEqual(result["support"]["text"], self.TWO)

    def test_a_thinking_question_is_not_treated_as_simple(self):
        g = gateway_of(answer())
        run(g, "자기 이해가 왜 양육 태도에 영향을 주는지 궁금해요")
        self.assertEqual(json.loads(g.generate.call_args.args[1])["define"], {"allowed": True})
        self.assertEqual(g.generate.call_count, 1)
