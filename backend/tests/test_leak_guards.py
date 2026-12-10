"""P1 hotfix: three ways a coach reply could still carry the lesson's answer.

1. A piece of a lesson block copied word for word and wrapped in the coach's own words.
2. A concept the coach itself introduced earlier counted as "already said" by the student.
3. A direct-explanation help message that only cited an evidence ID, whatever it said.
"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

TEMP = tempfile.TemporaryDirectory(prefix="learningx-leak-guards-")
os.environ.setdefault("DATABASE_URL", "sqlite:///" + str(Path(TEMP.name) / "test.sqlite3"))
os.environ.setdefault("NIT_JWT_SECRET", "test-only-signing-key-12345678901234567890")
os.environ.setdefault("NIT_STORAGE_DIR", str(Path(TEMP.name) / "private"))

from learningx import engine_adapter as nit  # noqa: E402

nit._modules()
import runtime.coaching as engine  # noqa: E402
import runtime.guardrails as guardrails  # noqa: E402
import runtime.lesson_model as lm  # noqa: E402
import runtime.thinking as tk  # noqa: E402

LONG_BLOCK = ("애착은 생애 초기 양육자와의 상호작용에서 형성되며 이후 대인 관계의 기본 틀로 작동한다고 "
              "알려져 있다. 부모의 자기 이해는 양육 태도의 일관성에 영향을 준다.")
EVIDENCE = [
    {"page": 12, "block_id": "b0034", "text": "부모의 자기 이해는 양육 태도의 일관성에 영향을 준다."},
    {"page": 12, "block_id": "b0036", "text": "양육 태도의 일관성은 자녀가 부모의 마음을 이해하는 데 도움이 된다."},
    {"page": 13, "block_id": "b0040", "text": "자녀에 대한 이해는 부모와 자녀의 긍정적 관계의 바탕이다."},
]
PROPOSAL = {
    "concepts": [
        {"term": "부모의 자기 이해", "aliases": ["자기 이해"], "summary": "부모가 자신을 아는 것", "evidence_ids": ["p12:b0034"]},
        {"term": "양육 태도의 일관성", "aliases": ["일관성"], "summary": "양육 태도가 한결같음", "evidence_ids": ["p12:b0034", "p12:b0036"]},
        {"term": "자녀에 대한 이해", "evidence_ids": ["p13:b0040"], "summary": "자녀를 아는 것"},
    ],
    "relations": [
        {"type": "influences", "from": "부모의 자기 이해", "to": "양육 태도의 일관성", "evidence_ids": ["p12:b0034"]},
        {"type": "prerequisite_of", "from": "자녀에 대한 이해", "to": "양육 태도의 일관성", "evidence_ids": []},
    ],
    "inquiry_seeds": [],
}


def lesson():
    items, dropped = lm.validate_items([PROPOSAL], EVIDENCE)
    return {"schema_version": lm.SCHEMA, "evidence_fingerprint": lm.evidence_fingerprint_of(EVIDENCE),
            "generation_policy": lm.GENERATION_POLICY_VERSION, **items, "misconceptions": [], "counts": {},
            "stats": {"dropped": dropped}}


def raw(question, **extra):
    body = {"schema_version": "nit_coaching_v1", "question_level": "analyze", "evidence_ids": [],
            "follow_up_question": question}
    body.update(extra)
    return json.dumps(body, ensure_ascii=False)


class CopiedSpanTests(unittest.TestCase):
    def test_a_copied_run_is_found_inside_the_coach_s_own_words(self):
        copied = "애착은 생애 초기 양육자와의 상호작용에서 형성되며 이후 대인 관계의 기본 틀로 작동한다"
        wrapped = f"교안에서 말하듯 {copied} 고 하는데, 여러분 생각은 어떤가요?"
        self.assertTrue(guardrails.copied_span(wrapped, [LONG_BLOCK]))
        # whole-sentence containment, the old rule, does not see it
        self.assertNotIn(guardrails._squash(wrapped), guardrails._squash(LONG_BLOCK))

    def test_spacing_punctuation_and_case_do_not_hide_a_copy(self):
        self.assertTrue(guardrails.copied_span("애착은, 생애 초기 양육자와의 상호작용에서 형성되며 이후 대인-관계의  기본 틀로 작동한다!!", [LONG_BLOCK]))

    def test_own_wording_and_short_overlaps_pass(self):
        self.assertFalse(guardrails.copied_span("자기 이해가 있을 때와 없을 때 자녀를 대하는 태도는 어떻게 다를까요?", [LONG_BLOCK]))
        self.assertFalse(guardrails.copied_span("부모의 자기 이해가 왜 중요할까요?", [LONG_BLOCK]))  # a term, not a copy

    def test_validator_rejects_a_wrapped_copy_from_a_long_block(self):
        q = "교안 설명처럼 애착은 생애 초기 양육자와의 상호작용에서 형성되며 이후 대인 관계의 기본 틀로 작동한다면, 그 이유는 무엇일까요?"
        with self.assertRaises(engine.InvalidModelOutput) as caught:
            engine.validate_model_response(raw(q), ["p12:b0034"], [LONG_BLOCK], student_question="왜 그럴까요")
        self.assertEqual(str(caught.exception), "source_text_leakage")
        ok = "자기 이해가 달라지면 자녀를 대하는 방식은 어떻게 달라질 수 있을까요?"
        self.assertEqual(engine.validate_model_response(raw(ok), ["p12:b0034"], [LONG_BLOCK],
                                                        student_question="왜 그럴까요")["follow_up_question"], ok)


class RelationRevealTests(unittest.TestCase):
    def setUp(self):
        self.model = lesson()

    def test_words_the_coach_introduced_are_not_the_student_s(self):
        """Turn 1 the coach slips in 일관성; turn 2 it states how 자기 이해 and 일관성 relate."""
        history = {"turns": [{"student": "부모가 자기 이해를 하면 좋을 것 같아요.",
                              "coach": "그럴 때 양육 태도의 일관성은 어떻게 될까요?"}], "stages": ["reason"]}
        question = "부모의 자기 이해가 양육 태도의 일관성을 높일까요?"
        with self.assertRaises(tk.ThreadError) as caught:
            tk.check_follow_up(question, "잘 모르겠어요", history, self.model)
        self.assertEqual(str(caught.exception), "guardrail_reveals_relation")

    def test_the_student_s_own_words_still_allow_the_relation(self):
        history = {"turns": [{"student": "부모의 자기 이해가 양육 태도의 일관성과 이어질 것 같아요.", "coach": "왜 그렇게 보나요?"}],
                   "stages": ["reason"]}
        question = "부모의 자기 이해와 양육 태도의 일관성이 이어지지 않는 경우는 없을까요?"
        self.assertEqual(tk.check_follow_up(question, "그럴 것 같아요", history, self.model), question)

    def test_revealed_relations_lists_the_pair(self):
        found = lm.revealed_relations("자기 이해는 일관성과 이어져요.", self.model, ["모르겠어요"])
        self.assertEqual([r["type"] for r in found], ["influences"])
        self.assertEqual(lm.revealed_relations("자기 이해는 일관성과 이어져요.", self.model,
                                               ["자기 이해와 일관성이 관련 있나요"]), [])


class ExplainSupportTests(unittest.TestCase):
    def setUp(self):
        self.model = lesson()
        self.by_id = {"p12:b0034": EVIDENCE[0]["text"], "p12:b0036": EVIDENCE[1]["text"], "p13:b0040": EVIDENCE[2]["text"]}
        self.texts = list(self.by_id.values())

    def check(self, text, ids, said=("모르겠어요",)):
        return tk.check_support({"type": "explain", "text": text, "evidence_ids": ids}, allowed=["hint", "explain"],
                                allowed_ids=list(self.by_id), evidence_texts=self.texts, thread={"concern": "misconception"},
                                history={"turns": [], "stages": []}, streak=2, model=self.model, said=list(said),
                                evidence_by_id=self.by_id)

    def test_text_about_something_else_is_dropped_even_with_a_cited_id(self):
        support, reason = self.check("연구에 따르면 아이의 수면 시간이 길수록 학업 성취가 올라간다고 해요.", ["p12:b0034"])
        self.assertEqual((support, reason), (None, "support_explain_ungrounded"))

    def test_a_relation_the_cited_block_does_not_give_is_dropped(self):
        # 자녀에 대한 이해 → 일관성 is only inferred; the cited block says nothing like it
        support, reason = self.check("자녀에 대한 이해는 양육 태도의 일관성의 바탕이라고 교안에 나와 있어요.", ["p13:b0040"])
        self.assertEqual((support, reason), (None, "support_explain_unsupported_relation"))
        # a relation stated by a block the sentence does not cite
        support, reason = self.check("부모의 자기 이해는 양육 태도의 일관성에 영향을 준다고 교안에 나와 있어요.", ["p12:b0036"])
        self.assertEqual(reason, "support_explain_unsupported_relation")

    def test_a_grounded_explanation_that_cites_its_block_passes(self):
        support, reason = self.check("부모의 자기 이해는 양육 태도의 일관성에 영향을 준다고 교안에 나와 있어요.", ["p12:b0034"])
        self.assertIsNone(reason)
        self.assertEqual(support["evidence_ids"], ["p12:b0034"])

    def test_copying_a_block_still_fails_first(self):
        long_by_id = {"p12:b0034": LONG_BLOCK}
        support, reason = tk.check_support(
            {"type": "explain", "text": "애착은 생애 초기 양육자와의 상호작용에서 형성되며 이후 대인 관계의 기본 틀로 작동한다고 해요.",
             "evidence_ids": ["p12:b0034"]}, allowed=["explain"], allowed_ids=["p12:b0034"], evidence_texts=[LONG_BLOCK],
            thread={"concern": "misconception"}, history={"turns": [], "stages": []}, streak=2, model=self.model,
            said=["모르겠어요"], evidence_by_id=long_by_id)
        self.assertEqual(reason, "support_copies_source")

    def test_hints_and_older_callers_are_unchanged(self):
        support, reason = tk.check_support(
            {"type": "explain", "text": "연구에 따르면 아이의 수면 시간이 길수록 학업 성취가 올라간다고 해요.", "evidence_ids": ["p12:b0034"]},
            allowed=["explain"], allowed_ids=list(self.by_id), evidence_texts=self.texts, thread={"concern": "misconception"},
            history={"turns": [], "stages": []}, streak=2, model=self.model, said=["모르겠어요"])
        self.assertIsNone(reason)  # no evidence_by_id given: the earlier behaviour


if __name__ == "__main__":
    unittest.main()
