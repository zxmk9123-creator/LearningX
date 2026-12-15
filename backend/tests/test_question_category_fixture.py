"""Integrity checks for the question-category evaluation set.

The set (fixtures/question_category_eval.jsonl) holds 100 synthetic questions whose
category is the value four labelers agreed on (the answer key of the shared sheet).
It is a fixture for a later accuracy / reproducibility runner; nothing in the
engine reads it yet, so these tests only guard the file itself.
"""
import json
import unittest
from collections import Counter
from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures" / "question_category_eval.jsonl"

# 16 question categories followed by 4 non-question labels, grouped by level tier.
TIER_OF = {
    "확인": "얕음", "택일": "얕음", "개념 완성": "얕음", "특성 명시": "얕음", "수량": "얕음", "정의": "얕음",
    "예시": "중간", "비교": "중간", "원인": "중간", "결과": "중간",
    "해석": "깊음", "판단": "깊음", "목표": "깊음", "절차": "깊음", "가능 조건": "깊음", "기대 불일치": "깊음",
    "진술": "없음", "요청": "없음", "이해 부족": "없음", "해당 없음": "없음",
}
NON_QUESTION = {"진술", "요청", "이해 부족", "해당 없음"}


def load():
    return [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip()]


class QuestionCategoryFixtureTest(unittest.TestCase):
    def setUp(self):
        self.rows = load()

    def test_size_and_ids(self):
        self.assertEqual(len(self.rows), 100)
        ids = [r["id"] for r in self.rows]
        self.assertEqual(len(set(ids)), 100)
        self.assertEqual(ids, [f"Q{i:03d}" for i in range(1, 101)])

    def test_every_row_has_text_category_and_matching_tier(self):
        codes = {}
        for r in self.rows:
            self.assertTrue(r["text"].strip(), r["id"])
            self.assertIn(r["category_ko"], TIER_OF, r["id"])
            self.assertEqual(r["tier"], TIER_OF[r["category_ko"]], r["id"])
            self.assertEqual(codes.setdefault(r["category_ko"], r["category"]), r["category"], r["id"])
        self.assertEqual(len(codes), 20)
        self.assertEqual(len(set(codes.values())), 20)

    def test_composition(self):
        kinds = Counter(r["kind"] for r in self.rows)
        self.assertEqual(kinds, {"기본": 48, "표현 변형": 16, "경계": 20, "질문 밖": 16})
        # Every one of the 16 question categories appears, so none can go unmeasured.
        present = {r["category_ko"] for r in self.rows}
        self.assertEqual(present, set(TIER_OF))

    def test_order_is_shuffled(self):
        rows = self.rows
        for a, b in zip(rows, rows[1:]):
            self.assertNotEqual(a["category"], b["category"], f"{a['id']} {b['id']}")
        pos = {r["id"]: i for i, r in enumerate(rows)}
        for r in rows:
            if r["paraphrase_of"]:
                self.assertGreaterEqual(abs(pos[r["id"]] - pos[r["paraphrase_of"]]), 10, r["id"])

    def test_paraphrase_keeps_category(self):
        # Q084 asks "삼투 현상 보이는 예 뭐 있어요" (a question, 예시) while its source Q037 was agreed
        # as 요청 ("...예를 하나만 알려 주세요"). The team agreed both, so the pair is a known split:
        # reproducibility is measured per row, and this pair must not be read as a flaky category.
        known_split = {"Q084": "Q037"}
        by_id = {r["id"]: r for r in self.rows}
        split = {}
        for r in self.rows:
            src = r["paraphrase_of"]
            if src and r["category"] != by_id[src]["category"]:
                split[r["id"]] = src
        self.assertEqual(split, known_split)

    def test_non_question_rows_do_not_advance(self):
        for r in self.rows:
            self.assertEqual(r["tier"] == "없음", r["category_ko"] in NON_QUESTION, r["id"])


if __name__ == "__main__":
    unittest.main()
