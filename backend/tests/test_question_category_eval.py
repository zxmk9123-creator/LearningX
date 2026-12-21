"""The stage-0 evaluation runner, tested without a model (fake answers only)."""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import question_category_eval as ev  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "question_category_eval.jsonl"
LEVEL_WORDS = ("얕음", "중간", "깊음", "shallow", "deep", "unassessed")


def rows():
    return ev.load_rows(FIXTURE)


class InstructionTest(unittest.TestCase):
    def test_lists_all_twenty_codes_once(self):
        text = ev.build_instruction()
        self.assertEqual(len(ev.CATEGORIES), 20)
        for code, category in ev.CATEGORIES.items():
            self.assertEqual(text.count(f"- {code} {category.ko} — "), 1, code)

    def test_codes_match_the_evaluation_set(self):
        self.assertEqual({r["category"] for r in rows()}, set(ev.CATEGORIES))
        for r in rows():
            self.assertEqual(r["category_ko"], ev.CATEGORIES[r["category"]].ko, r["id"])

    def test_levels_match_the_evaluation_set(self):
        names = {"얕음": "shallow", "중간": "mid", "깊음": "deep", "없음": "unassessed"}
        for r in rows():
            self.assertEqual(names[r["tier"]], ev.CATEGORIES[r["category"]].level, r["id"])

    def test_level_names_stay_out_of_the_instruction(self):
        text = ev.build_instruction()
        for word in LEVEL_WORDS:
            self.assertNotIn(word, text)

    def test_four_non_question_codes(self):
        self.assertEqual(ev.NON_QUESTION, {"lack_of_understanding", "assertion", "request", "off_topic"})

    def test_user_message_carries_only_the_remark(self):
        self.assertEqual(ev.build_user_message("  왜요?  "), "[학생의 마지막 말]\n왜요?")


class ParseTest(unittest.TestCase):
    def test_accepts_one_known_code(self):
        self.assertEqual(ev.parse_category('{"category": "example"}'), "example")
        self.assertEqual(ev.parse_category(' {"category":"off_topic"} \n'), "off_topic")
        # one field is trusted; a model that adds more does not break the judgment
        self.assertEqual(ev.parse_category('{"category": "example", "level": "mid"}'), "example")

    def test_rejects_everything_else(self):
        for bad in ("", "   ", None, 7, "example", "[]", '{"category": "unknown"}', '{"category": ""}',
                    '{"category": 3}', '{"level": "mid"}',
                    '{"category": "example"}\n{"category": "definition"}', '{"category": "example"',
                    'ok {"category": "example"}'):
            self.assertIsNone(ev.parse_category(bad), repr(bad))


class RunAndMeasureTest(unittest.TestCase):
    def setUp(self):
        self.rows = [
            {"id": "A", "text": "정의 질문", "category": "definition"},
            {"id": "B", "text": "원인 질문", "category": "causal_antecedent"},
            {"id": "C", "text": "제 생각엔 이래요", "category": "assertion"},
            {"id": "D", "text": "그냥 알려 주세요", "category": "request"},
        ]

    def _answers(self, table):
        def call(_system, user):
            remark = user.split("\n", 1)[1]
            reply = table[remark].pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        return call

    def test_perfect_run(self):
        gold = {r["text"]: [json.dumps({"category": r["category"]})] * 3 for r in self.rows}
        m = ev.measure(self.rows, ev.run(self.rows, self._answers(gold)))
        self.assertEqual(m["calls"], 12)
        self.assertEqual(m["category_match"], 1.0)
        self.assertEqual(m["level_match"], 1.0)
        self.assertEqual(m["question_seen_as_non_question"], 0.0)
        self.assertEqual(m["non_question_seen_as_question"], 0.0)
        self.assertEqual(m["same_answer_every_try"], 1.0)
        self.assertEqual(m["unstable_item_ids"], [])

    def test_mistakes_are_counted_in_each_direction(self):
        c = lambda code: json.dumps({"category": code})
        table = {
            "정의 질문": [c("definition"), c("assertion"), c("definition")],
            "원인 질문": [c("goal_orientation")] * 3,
            "제 생각엔 이래요": [c("assertion"), c("judgmental"), c("assertion")],
            "그냥 알려 주세요": ["not json", RuntimeError("boom"), c("request")],
        }
        m = ev.measure(self.rows, ev.run(self.rows, self._answers(table)))
        self.assertEqual(m["calls"], 12)
        self.assertEqual(m["invalid_calls"], 2)
        # category: A 2 + B 0 + C 2 + D 1
        self.assertEqual(m["category_match"], round(5 / 12, 4))
        # A: definition,definition ok; assertion is unassessed -> 2.  B: deep vs mid -> 0.
        # C: assertion,assertion ok; judgmental deep -> 2.  D: only the valid request -> 1.
        self.assertEqual(m["level_match"], round(5 / 12, 4))
        self.assertEqual(m["question_seen_as_non_question"], round(1 / 6, 4))
        self.assertEqual(m["non_question_seen_as_question"], round(1 / 6, 4))
        self.assertEqual(m["same_answer_every_try"], 0.25)   # only B answered the same, valid code three times
        self.assertEqual(m["unstable_item_ids"], ["A", "C", "D"])
        self.assertEqual(m["confusion"]["request"], {"(no valid answer)": 2, "request": 1})
        self.assertEqual(m["confusion"]["definition"], {"definition": 2, "assertion": 1})

    def test_summary_never_holds_a_remark(self):
        c = lambda code: json.dumps({"category": code})
        table = {r["text"]: [c(r["category"])] * 3 for r in self.rows}
        m = ev.measure(self.rows, ev.run(self.rows, self._answers(table)))
        blob = ev.format_summary(m) + json.dumps(m, ensure_ascii=False)
        for r in self.rows:
            self.assertNotIn(r["text"], blob)

    def test_error_kinds_are_counted_apart_and_progress_is_reported(self):
        from collections import Counter
        replies = iter(['{"category": "definition"}', "garbage", RuntimeError("down"), '{"category": "definition"}'])

        def call(_s, _u):
            r = next(replies)
            if isinstance(r, Exception):
                raise r
            return r

        stats, seen = Counter(), []
        ev.run(self.rows[:2], call, repeats=2, stats=stats, progress=lambda d, t: seen.append((d, t)))
        self.assertEqual((stats["model_error"], stats["format_error"]), (1, 1))
        self.assertEqual(seen, [(1, 2), (2, 2)])

    def test_repeat_count_is_honoured(self):
        calls = []
        ev.run(self.rows[:1], lambda s, u: calls.append(1) or '{"category": "definition"}', repeats=5)
        self.assertEqual(len(calls), 5)


class FixtureInstructionOverlapTest(unittest.TestCase):
    def test_examples_in_the_instruction_are_not_evaluation_questions(self):
        """An example the model has already been shown would measure memory, not judgment."""
        remarks = {r["text"].strip() for r in rows()}
        shown = [ex for _guide, ex in ev.GUIDE.values() if ex]
        overlap = [ex for ex in shown if ex in remarks]
        self.assertEqual(overlap, [])


class PromptOverlapTest(unittest.TestCase):
    def test_overlap_is_reported_as_ids_only(self):
        """The v3 sentences quote some evaluation questions word for word. The runner says which items, so the
        headline rate can be read both with and without them. (Known today: 7 items.)"""
        ids = ev.prompt_overlap_ids(rows())
        self.assertEqual(len(ids), 7)
        m = ev.measure(self.rows_for_overlap(), {i: ["definition"] * 3 for i in ids})
        self.assertEqual(m["prompt_overlap_item_ids"], sorted(ids))

    def rows_for_overlap(self):
        wanted = set(ev.prompt_overlap_ids(rows()))
        return [r for r in rows() if r["id"] in wanted]

    def test_rate_without_overlap_uses_the_other_items_only(self):
        sample = [{"id": "X", "text": "이거 맞아요?", "category": "verification"},
                  {"id": "Y", "text": "겹치지 않는 말", "category": "definition"}]
        res = {"X": ["definition"] * 3, "Y": ["definition"] * 3}
        m = ev.measure(sample, res)
        self.assertEqual(m["prompt_overlap_item_ids"], ["X"])
        self.assertEqual(m["category_match"], 0.5)
        self.assertEqual(m["category_match_without_prompt_overlap"], 1.0)


class CommandLineTest(unittest.TestCase):
    def test_stops_with_a_clear_message_without_model_settings(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("NIT_LLM_")}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), redirect_stdout(out), redirect_stderr(err):
            code = ev.main([])
        self.assertEqual(code, 2)
        self.assertIn("NIT_LLM_BASE_URL", err.getvalue())
        self.assertEqual(out.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
