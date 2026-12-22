"""The new judgment module (stage 1), tested with fake model answers only. Nothing calls the module yet."""
import io
import json
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "nit_engine"))

from nit_engine.runtime import categories as cat  # noqa: E402
from nit_engine.runtime import judge as jd  # noqa: E402
from nit_engine.runtime.gateway import (GatewayFailure, GatewayTimeout, ModelResult,  # noqa: E402
                                        OpenAICompatibleGateway)

FIXTURE = BACKEND / "tests" / "fixtures" / "question_category_eval.jsonl"
SECRET = "고유한학생문장XYZ"


def says(code):
    return json.dumps({"category": code})


class Fake:
    """A gateway that plays back answers (text) or raises exceptions, and remembers what it was asked."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def generate(self, system, user):
        self.calls.append((system, user))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return ModelResult(reply, "fake")


class CategoryTableTest(unittest.TestCase):
    def test_codes_are_the_twenty_of_the_evaluation_set(self):
        rows = [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(set(cat.CATEGORIES), {r["category"] for r in rows})
        self.assertEqual(len(cat.CATEGORIES), 20)
        for r in rows:
            self.assertEqual(cat.CATEGORIES[r["category"]].ko, r["category_ko"], r["id"])

    def test_levels_meters_and_advance(self):
        levels = {"shallow": 6, "mid": 4, "deep": 6, "unassessed": 4}
        counted = {}
        for c in cat.CATEGORIES.values():
            counted[c.level] = counted.get(c.level, 0) + 1
        self.assertEqual(counted, levels)
        for code, c in cat.CATEGORIES.items():
            self.assertEqual(c.meters, {"shallow": 100, "mid": 200, "deep": 300, "unassessed": 0}[c.level], code)
            self.assertEqual(c.advances, c.level != "unassessed", code)
            self.assertEqual(c.reason is None, c.advances, code)

    def test_non_question_reason_codes(self):
        self.assertEqual({code: cat.CATEGORIES[code].reason for code in cat.NON_QUESTION},
                         {"lack_of_understanding": "understanding_gap", "assertion": "statement",
                          "request": "request", "off_topic": "off_topic"})
        self.assertEqual(cat.REASONS, {"understanding_gap", "statement", "request", "off_topic"})

    def test_policy_version_is_set(self):
        self.assertEqual(cat.JUDGE_POLICY_VERSION, "question-category-v3")


class InstructionAndInputTest(unittest.TestCase):
    def test_the_answer_format_line_has_no_placeholder_for_a_model_to_copy(self):
        """A model on the FreeLLMAPI router answered {"category": "<code>"} word for word (213 of 300 calls
        failed in the first real run), so the format line describes the answer and shows no template."""
        text = jd.build_instruction()
        self.assertNotIn("<", text)
        self.assertNotIn(">", text)
        self.assertNotIn('{"category"', text)
        self.assertIn('"category"의 값은 아래 목록에 있는 영문 코드 하나', text)
        self.assertEqual(jd.JUDGE_PROMPT_VERSION, "judge-prompt-v3")

    def test_a_remark_of_several_sentences_is_read_as_a_whole_not_from_its_first_sentence(self):
        """A statement of the student's own idea followed by the real question was judged as a statement, so the
        ride did not move. The instruction now says the closing question decides, and the whole remark is sent."""
        text = jd.build_instruction()
        self.assertIn("첫 문장만 보지 말고 말 전체의 흐름으로 봅니다", text)
        self.assertIn("말을 맺는 문장이 묻는 말이면 그 문장으로 범주를 고르고", text)
        self.assertIn("묻거나 부탁하는 말이 끝까지 없을 때만 진술이나 이해 부족입니다", text)
        self.assertIn("한 말에 질문 범주가 둘 이상이면(문장이 여럿이어도)", text)
        remark = ("모던한 이미지를 차용해 전문적인 인상을 전달하려는 것 같습니다. "
                  "그런데 이미지만으로는 공신력을 얻기 어려울 것 같은데 이를 위해 어떤 것들이 요구되나요?")
        sent = jd.build_user_message(remark)
        self.assertTrue(sent.endswith("[학생의 마지막 말]\n" + remark), "both sentences reach the model, uncut")

    def test_instruction_lists_every_code_once_and_no_level_names(self):
        text = jd.build_instruction()
        for code, c in cat.CATEGORIES.items():
            self.assertEqual(text.count(f"- {code} {c.ko} — "), 1, code)
        for word in ("얕음", "중간", "깊음", "shallow", "deep", "unassessed", "meters", "100m"):
            self.assertNotIn(word, text)

    def test_input_is_the_last_remark_alone_by_default(self):
        self.assertEqual(jd.build_user_message("  왜 그래요?  "), "[학생의 마지막 말]\n왜 그래요?")

    def test_input_adds_recent_turns_and_the_quote(self):
        history = [("학생", "a"), ("코치", "b"), ("학생", "c"), ("코치", "d"), ("학생", "e")]
        msg = jd.build_user_message("예를 들면요?", history, "교안의 한 문장")
        self.assertEqual(msg, "[직전 대화]\n학생: c\n코치: d\n학생: e\n\n[학생이 고른 인용문]\n교안의 한 문장\n\n"
                              "[학생의 마지막 말]\n예를 들면요?")

    def test_long_turns_and_quotes_are_cut_and_empty_ones_dropped(self):
        msg = jd.build_user_message("q", [("학생", "x" * 500), ("코치", "  ")], "y" * 900)
        self.assertEqual(msg.count("x"), jd.HISTORY_CHARS)
        self.assertEqual(msg.count("y"), jd.QUOTE_CHARS)
        self.assertNotIn("코치:", msg)

    def test_the_question_is_not_normalized(self):
        self.assertTrue(jd.build_user_message("  엔트로피？ ").endswith("엔트로피？"))


class ParseTest(unittest.TestCase):
    def test_one_field_is_trusted(self):
        self.assertEqual(jd.parse_category(says("example")), "example")
        self.assertEqual(jd.parse_category('{"category": "example", "level": "deep", "meters": 900}'), "example")

    def test_one_object_over_several_lines_is_fine(self):
        self.assertEqual(jd.parse_category('{\n  "category": "definition"\n}\n'), "definition")

    def test_two_values_are_a_format_error_even_when_the_first_is_good(self):
        self.assertIsNone(jd.parse_category('{"category": "definition"}\n{"category": "example"}'))
        self.assertIsNone(jd.parse_category('{"category": "definition"} {"category": "example"}'))

    def test_format_errors(self):
        for bad in ("", "  ", None, 5, "example", "[]", "{}", '{"category": "unknown"}', '{"category": ""}',
                    '{"category": null}', '{"category": 3}', '{"category": ["example"]}', '{"category": "example"',
                    '{"category": "example"}\n{"category": "definition"}', 'sure: {"category": "example"}'):
            self.assertIsNone(jd.parse_category(bad), repr(bad))


class JudgeTest(unittest.TestCase):
    def test_a_good_answer_is_one_call(self):
        gw = Fake(says("causal_consequence"))
        j = jd.judge(gw, "금리가 오르면 어떻게 돼요?")
        self.assertEqual((j.category, j.level, j.advances, j.meters, j.reason, j.attempts),
                         ("causal_consequence", "mid", True, 200, None, 1))
        self.assertEqual(j.policy, cat.JUDGE_POLICY_VERSION)
        self.assertEqual(len(gw.calls), 1)

    def test_non_question_does_not_advance(self):
        j = jd.judge(Fake(says("assertion")), "제 생각엔 이래요")
        self.assertEqual((j.level, j.advances, j.meters, j.reason), ("unassessed", False, 0, "statement"))

    def test_the_model_cannot_set_level_or_meters(self):
        raw = '{"category": "definition", "level": "deep", "advance": false, "meters": 900}'
        j = jd.judge(Fake(raw), "엔트로피가 뭐예요?")
        self.assertEqual((j.level, j.advances, j.meters), ("shallow", True, 100))

    def test_one_format_error_is_asked_again_with_the_same_input(self):
        gw = Fake("not json", says("definition"))
        j = jd.judge(gw, "엔트로피가 뭐예요?", [("코치", "이전")], "인용")
        self.assertEqual((j.category, j.attempts), ("definition", 2))
        self.assertEqual(len(gw.calls), 2)
        self.assertEqual(gw.calls[0], gw.calls[1])

    def test_two_format_errors_fail_the_judgment(self):
        gw = Fake('{"category": "nope"}', "")
        with self.assertRaises(jd.JudgeFailed) as ctx:
            jd.judge(gw, "질문")
        self.assertEqual((ctx.exception.code, ctx.exception.attempts), (jd.FORMAT_ERROR, 2))
        self.assertEqual(len(gw.calls), 2)

    def test_a_timeout_fails_at_once_without_asking_again(self):
        gw = Fake(GatewayTimeout("slow"), says("definition"))
        with self.assertRaises(jd.JudgeFailed) as ctx:
            jd.judge(gw, "질문")
        self.assertEqual((ctx.exception.code, ctx.exception.attempts), (jd.MODEL_TIMEOUT, 1))
        self.assertEqual(len(gw.calls), 1)

    def test_an_empty_remark_is_a_caller_bug_and_never_reaches_the_model(self):
        for blank in (None, "", "  \n "):
            gw = Fake(says("definition"))
            with self.assertRaises(ValueError):
                jd.judge(gw, blank)
            self.assertEqual(gw.calls, [])

    def test_any_exception_from_the_gateway_is_a_model_error(self):
        for exc in (RuntimeError("boom"), TypeError("x"), ConnectionResetError("reset")):
            with self.assertRaises(jd.JudgeFailed) as ctx:
                jd.judge(Fake(exc), "질문")
            self.assertEqual((ctx.exception.code, ctx.exception.attempts), (jd.MODEL_ERROR, 1))

    def test_a_model_error_fails_at_once(self):
        gw = Fake(GatewayFailure("Provider HTTP status: 503"), says("definition"))
        with self.assertRaises(jd.JudgeFailed) as ctx:
            jd.judge(gw, "질문")
        self.assertEqual((ctx.exception.code, ctx.exception.attempts), (jd.MODEL_ERROR, 1))

    def test_an_error_after_a_format_error_counts_both_calls(self):
        with self.assertRaises(jd.JudgeFailed) as ctx:
            jd.judge(Fake("bad", GatewayTimeout("slow")), "질문")
        self.assertEqual((ctx.exception.code, ctx.exception.attempts), (jd.MODEL_TIMEOUT, 2))

    def test_failures_never_carry_the_students_words(self):
        for replies in ((f"{SECRET} 형식 아님", SECRET), (GatewayFailure(SECRET),), (GatewayTimeout(SECRET),)):
            with self.assertRaises(jd.JudgeFailed) as ctx:
                jd.judge(Fake(*replies), SECRET)
            e = ctx.exception
            self.assertNotIn(SECRET, str(e) + repr(e) + e.code + repr(e.args))
            self.assertIsNone(e.__cause__)

    def test_the_instruction_and_input_reach_the_model(self):
        gw = Fake(says("example"))
        jd.judge(gw, "예를 들면요?", [("학생", "앞 질문")])
        system, user = gw.calls[0]
        self.assertEqual(system, jd.build_instruction())
        self.assertIn("[직전 대화]\n학생: 앞 질문", user)
        self.assertTrue(user.endswith("[학생의 마지막 말]\n예를 들면요?"))


class GatewayTemperatureTest(unittest.TestCase):
    @staticmethod
    def response():
        body = json.dumps({"choices": [{"message": {"content": "{}"}}], "model": "m"}).encode()
        cm = Mock()
        cm.__enter__ = Mock(return_value=io.BytesIO(body))
        cm.__exit__ = Mock(return_value=False)
        return cm

    def payload(self, **kw):
        opener = Mock(return_value=self.response())
        OpenAICompatibleGateway(base_url="https://example.test/v1", api_key="k", model="auto", opener=opener,
                                **kw).generate("s", "u")
        return json.loads(opener.call_args.args[0].data)

    def test_default_is_greedy_with_the_seed_as_before(self):
        p = self.payload(seed=11)
        self.assertEqual((p["temperature"], p["seed"]), (0, 11))
        self.assertEqual(json.dumps(p["temperature"]), "0")

    def test_a_free_temperature_is_sent_without_a_seed(self):
        p = self.payload(seed=11, temperature=0.7)
        self.assertEqual(p["temperature"], 0.7)
        self.assertNotIn("seed", p)

    def test_temperature_out_of_range_is_refused(self):
        for bad in (-0.1, 2.5):
            with self.assertRaises(GatewayFailure):
                OpenAICompatibleGateway(base_url="https://example.test/v1", api_key="k", model="auto",
                                        temperature=bad)

    def test_the_judge_gateway_is_set_up_for_judging(self):
        g = jd.make_gateway(base_url="https://example.test/v1", api_key="k", model="auto")
        self.assertEqual((g.max_tokens, g.json_mode, g.patient, g.temperature), (jd.MAX_TOKENS, True, True, 0))


class OnlyTheAdapterCallsItTest(unittest.TestCase):
    """Stage 2: the judgment is reached through learningx/engine_adapter.py (which also reads categories.normalize
    for the ledger key) and nowhere else, so the call settings live in one place."""

    # The reply call (stage 3a) reads the category table to name the category and its hint in its input.
    ALLOWED = {"learningx/engine_adapter.py", "nit_engine/runtime/reply.py"}

    def test_only_the_adapter_imports_the_new_modules(self):
        pattern = re.compile(r"(?:runtime\.|from\s+\.|from\s+runtime\s+import\s+|import\s+)(?:judge|categories)\b")
        offenders = []
        roots = [BACKEND / "nit_engine", BACKEND / "learningx", BACKEND / "app.py"]
        for root in roots:
            files = [root] if root.is_file() else root.rglob("*.py")
            for f in files:
                if f.name in ("judge.py", "categories.py"):
                    continue
                if pattern.search(f.read_text(encoding="utf-8")):
                    offenders.append(str(f.relative_to(BACKEND)))
        self.assertEqual(sorted(set(offenders) - self.ALLOWED), [])
        self.assertEqual(sorted(set(offenders) & self.ALLOWED), sorted(self.ALLOWED), "the adapter does use them")


if __name__ == "__main__":
    unittest.main()
