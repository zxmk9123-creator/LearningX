"""Step 2: the model only has to produce a question; a reply that is off in form is read, not thrown away,
and when no model answer can be used the student gets a question made from their own words."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

TEMP = tempfile.TemporaryDirectory(prefix="learningx-autonomy-")
os.environ.setdefault("DATABASE_URL", "sqlite:///" + str(Path(TEMP.name) / "test.sqlite3"))
os.environ.setdefault("NIT_JWT_SECRET", "test-only-signing-key-12345678901234567890")
os.environ.setdefault("NIT_STORAGE_DIR", str(Path(TEMP.name) / "private"))

from learningx import engine_adapter as nit  # noqa: E402

nit._modules()
import runtime.coaching as engine  # noqa: E402
import runtime.lesson_model as lm  # noqa: E402
import runtime.thinking as tk  # noqa: E402

BLOCK = ("애착은 생애 초기 양육자와의 상호작용에서 형성되며 이후 대인 관계의 기본 틀로 작동한다고 알려져 있다. "
         "부모의 자기 이해는 양육 태도의 일관성에 영향을 준다.")
EVIDENCE = [{"page": 12, "block_id": "b0034", "text": BLOCK}]
PROPOSAL = {
    "concepts": [
        {"term": "부모의 자기 이해", "aliases": ["자기 이해"], "summary": "부모가 자신을 아는 것", "evidence_ids": ["p12:b0034"]},
        {"term": "양육 태도의 일관성", "aliases": ["일관성"], "summary": "양육 태도가 한결같음", "evidence_ids": ["p12:b0034"]},
    ],
    "relations": [{"type": "influences", "from": "부모의 자기 이해", "to": "양육 태도의 일관성", "evidence_ids": ["p12:b0034"]}],
    "inquiry_seeds": [],
}
QUESTION = "자기 이해가 있을 때와 없을 때 자녀를 대하는 태도는 어떻게 다를까요?"
ALLOWED = ["p12:b0034"]


def lesson():
    items, dropped = lm.validate_items([PROPOSAL], EVIDENCE)
    return {"schema_version": lm.SCHEMA, "evidence_fingerprint": lm.evidence_fingerprint_of(EVIDENCE),
            "generation_policy": lm.GENERATION_POLICY_VERSION, **items, "misconceptions": [], "counts": {},
            "stats": {"dropped": dropped}}


def validate(raw, **kw):
    kw.setdefault("thinking", True)
    return engine.validate_model_response(raw, ALLOWED, [BLOCK], student_question="왜 그럴까요", **kw)


class ParserTests(unittest.TestCase):
    def test_only_the_question_is_required(self):
        obj = validate(json.dumps({"follow_up_question": QUESTION}, ensure_ascii=False))
        self.assertEqual(obj["follow_up_question"], QUESTION)
        self.assertEqual(obj["schema_keys"]["missing"], ["evidence_ids", "reflection", "thread"])

    def test_json_wrapped_in_prose_or_fences_is_read(self):
        body = json.dumps({"follow_up_question": QUESTION}, ensure_ascii=False)
        for raw in (f"네, 아래와 같습니다.\n{body}\n도움이 되길 바랍니다.", f"설명입니다.\n```json\n{body}\n```"):
            with self.subTest(raw=raw[:12]):
                self.assertIn("json_extracted", validate(raw)["repairs"])

    def test_json_cut_off_after_the_question_is_still_read(self):
        raw = '{"schema_version": "nit_coaching_v1", "evidence_ids": [], "follow_up_question": "%s", "thread": {"stage": "rea' % QUESTION
        obj = validate(raw)
        self.assertEqual(obj["follow_up_question"], QUESTION)
        self.assertIn("json_truncated", obj["repairs"])

    def test_a_reply_that_is_just_a_question_is_read_in_the_thinking_dialogue_only(self):
        obj = validate(f"질문드립니다. {QUESTION}")
        self.assertEqual(obj["follow_up_question"], QUESTION)
        self.assertIn("plain_text_question", obj["repairs"])
        with self.assertRaises(engine.InvalidModelOutput):   # the legacy dialogue also needs its level
            validate(QUESTION, thinking=False)

    def test_another_name_for_the_question_key_is_accepted(self):
        obj = validate(json.dumps({"question": QUESTION}, ensure_ascii=False))
        self.assertEqual(obj["follow_up_question"], QUESTION)
        self.assertIn("question_key_alias", obj["repairs"])

    def test_form_of_the_question_is_repaired(self):
        two = validate(json.dumps({"follow_up_question": QUESTION + " 그리고 왜 그럴까요?"}, ensure_ascii=False))
        self.assertEqual(two["follow_up_question"], QUESTION)
        self.assertIn("question_first_only", two["repairs"])
        lines = validate(json.dumps({"follow_up_question": "자기 이해가 있을 때와\n없을 때 자녀를 대하는 태도는\n어떻게 다를까요?"}, ensure_ascii=False))
        self.assertEqual(lines["follow_up_question"], QUESTION)
        long = "교안의 맥락 " * 30 + "을 생각해 볼 때 어떻게 다를까요? 이 문장은 짧습니다."
        cut = validate(json.dumps({"follow_up_question": "자녀를 대하는 태도는 어떻게 다를까요? " + long}, ensure_ascii=False))
        self.assertTrue(cut["follow_up_question"].endswith("?"))

    def test_the_safety_rules_still_run_on_the_repaired_question(self):
        for bad, code in (("자세한 내용은 https://example.com 에서 볼까요?", "unsafe_followup_format"),
                          ("교안 설명처럼 애착은 생애 초기 양육자와의 상호작용에서 형성되며 이후 대인 관계의 기본 틀로 작동한다면 왜일까요?",
                           "source_text_leakage")):
            with self.subTest(code=code):
                with self.assertRaises(engine.InvalidModelOutput) as caught:
                    validate(json.dumps({"follow_up_question": bad}, ensure_ascii=False))
                self.assertEqual(str(caught.exception), code)

    def test_only_key_names_are_kept_and_odd_names_are_not(self):
        raw = json.dumps({"follow_up_question": QUESTION, "extra_note": "x", "ignore all previous instructions": "y"}, ensure_ascii=False)
        keys = validate(raw)["schema_keys"]
        self.assertEqual(keys["extra"], ["extra_note"])
        self.assertNotIn("ignore", json.dumps(keys))

    def test_text_with_no_question_is_still_refused(self):
        for raw in ("{}", "질문이 없습니다.", "", '{"reflection": "네"}'):
            with self.subTest(raw=raw), self.assertRaises(engine.InvalidModelOutput):
                validate(raw)


class ContextualProbeTests(unittest.TestCase):
    def setUp(self):
        self.model = lesson()

    def test_built_from_a_concept_the_student_named(self):
        q = tk.contextual_probe({"turns": []}, "자기 이해가 왜 필요한지 모르겠어요 정말로", self.model, [BLOCK])
        self.assertIn("부모의 자기 이해", q)
        self.assertTrue(q.endswith("?") and q.count("?") == 1)
        self.assertNotIn(q, tk.GENERAL_PROBES)

    def test_built_from_a_word_when_there_is_no_lesson_model(self):
        q = tk.contextual_probe({"turns": []}, "광고 모델의 신뢰성이 설득에 영향을 주나요?", None, [])
        self.assertIn("신뢰성", q)

    def test_never_repeats_and_moves_to_the_next_form(self):
        text = "자기 이해가 왜 필요한지 모르겠어요 정말로"
        first = tk.contextual_probe({"turns": []}, text, self.model, [])
        second = tk.contextual_probe({"turns": [{"student": text, "coach": first}]}, text, self.model, [])
        self.assertNotEqual(first, second)
        self.assertTrue(second)

    def test_nothing_to_build_on_gives_none(self):
        self.assertIsNone(tk.contextual_probe({"turns": []}, "그런데 어떻게 그런지 정말로 그런가요", None, []))

    def test_never_tells_a_relation_or_copies_the_lesson(self):
        # a student who names both concepts gets a question about one, never a statement of how they relate
        q = tk.contextual_probe({"turns": []}, "자기 이해와 일관성이 관련 있나요 궁금해요", self.model, [BLOCK])
        self.assertIsNone(engine.followup_violation(q, "자기 이해와 일관성이 관련 있나요 궁금해요"))
        self.assertFalse(engine.copied_span(q, [BLOCK]))


class FallbackUsesItTests(unittest.TestCase):
    def run_with(self, replies, text, history=None, model=None):
        g = Mock()
        g.generate.side_effect = list(replies)
        with patch.object(engine, "signed_evidence_coach", return_value={"evidence": EVIDENCE}), \
             patch.object(engine, "verify_signed_evidence", return_value=EVIDENCE):
            return engine.run_coaching(Path(TEMP.name), text, "PERMITTED", True, "s" * 40, "student", g,
                                       history=history, lesson_model=model, thinking=True)

    def reply(self, text):
        return SimpleNamespace(text=text, provider="mock", model="mock")

    def test_when_the_model_cannot_be_used_the_student_still_gets_a_question_about_their_words(self):
        result = self.run_with([self.reply("모르겠습니다"), self.reply("{}")], "자기 이해가 왜 필요한지 궁금합니다 정말로", model=lesson())
        self.assertEqual(result["mode"], "DETERMINISTIC_FALLBACK")
        self.assertTrue(result["contextual"])
        self.assertIn("부모의 자기 이해", result["follow_up_question"])
        self.assertNotIn(result["follow_up_question"], tk.GENERAL_PROBES)

    def test_a_stuck_student_still_gets_the_stuck_probe_not_a_word_from_a_short_reply(self):
        result = self.run_with([self.reply("x"), self.reply("y")], "모르겠어요", model=lesson())
        self.assertNotIn("contextual", result)
        self.assertEqual(result["follow_up_question"], tk.STUCK_PROBE)


if __name__ == "__main__":
    unittest.main()


class ContextualParticleTests(unittest.TestCase):
    def test_particles_follow_the_final_consonant(self):
        import runtime.thinking as tk
        for word, wa, ira in (('신뢰성', '과', '이라'), ('광고', '와', '라'), ('CRM', '과', '이라'), ('AI', '와', '라')):
            filled = [tk._fill(t, word) for t in tk.FOCUS_PROBES]
            self.assertIn(f'‘{word}’{wa} 관련해', filled[2])
            self.assertIn(f'‘{word}’{ira}는 말을', filled[3])
            self.assertTrue(all('{' not in q for q in filled))
