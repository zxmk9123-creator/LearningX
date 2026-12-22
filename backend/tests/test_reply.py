"""The reply call (stage 3a), tested with fake model answers only: the three-slot parser, the three invariants,
the soft flags, the input of the call, one retry, and failure. No model is called and no sentence is logged."""
import logging
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "nit_engine"))

from nit_engine.runtime import invariants as inv  # noqa: E402
from nit_engine.runtime import reply as rp  # noqa: E402
from nit_engine.runtime.categories import CATEGORIES  # noqa: E402
from nit_engine.runtime.gateway import GatewayFailure, GatewayTimeout, ModelResult  # noqa: E402

SECRET = "고유한학생문장XYZ"
GOOD = "<짚기>빛의 세기와 속도를 연결해 보려는 질문이군요.</짚기><답변>빛이 강해지면 어느 지점까지 속도가 빨라집니다.</답변><역질문>그 뒤에는 무엇이 속도를 막을까요?</역질문>"
VERDICT = {"category": "causal_antecedent", "tier": "mid", "advance": True, "reason": None, "meters": 200}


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
        return ModelResult(reply, "fake", "fake-model")


def ask(gateway, question="빛이 세면 광합성이 왜 빨라져요?", **kw):
    return rp.reply(gateway, question, judgment=kw.pop("judgment", VERDICT), **kw)


class ParserTests(unittest.TestCase):
    def test_three_slots(self):
        self.assertEqual(inv.parse_slots(GOOD), {"gist": "빛의 세기와 속도를 연결해 보려는 질문이군요.",
                                                "answer": "빛이 강해지면 어느 지점까지 속도가 빨라집니다.",
                                                "follow_up": "그 뒤에는 무엇이 속도를 막을까요?"})

    def test_text_outside_the_tags_is_dropped(self):
        slots = inv.parse_slots("생각 중입니다.\n" + GOOD + "\n끝.")
        self.assertEqual(slots["follow_up"], "그 뒤에는 무엇이 속도를 막을까요?")
        self.assertNotIn("생각 중", " ".join(slots.values()))

    def test_a_missing_closing_tag_does_not_lose_the_slot(self):
        slots = inv.parse_slots("<짚기>질문의 뜻을 짚었어요.<답변>설명입니다.</답변>\n< 역질문 >무엇이 다를까요?")
        self.assertEqual(slots, {"gist": "질문의 뜻을 짚었어요.", "answer": "설명입니다.", "follow_up": "무엇이 다를까요?"})
        self.assertEqual(inv.parse_slots("<역질문>무엇이 다를까요?</질문>")["follow_up"], "무엇이 다를까요?")

    def test_a_sentence_cut_off_by_the_output_limit_is_dropped(self):
        slots = inv.parse_slots("<짚기>뜻을 짚었어요.</짚기><답변>첫 문장입니다. 둘째 문장이 여기서 끊")
        self.assertEqual((slots["answer"], slots["follow_up"]), ("첫 문장입니다.", ""))
        self.assertEqual(inv.parse_slots("<짚기>짚었어요.</짚기><역질문>무엇이 다")["follow_up"], "")

    def test_a_closing_question_written_inside_the_answer_is_moved(self):
        slots = inv.parse_slots("<짚기>짚었어요.</짚기><답변>p.20에 있습니다. 다른 사례도 있나요?</답변>")
        self.assertEqual((slots["answer"], slots["follow_up"]), ("p.20에 있습니다.", "다른 사례도 있나요?"))

    def test_an_empty_answer_slot_is_normal(self):
        slots = inv.parse_slots("<짚기>질문의 뜻을 짚었어요.</짚기><답변></답변><역질문>어디가 궁금한가요?</역질문>")
        self.assertEqual(slots["answer"], "")
        self.assertEqual(inv.soft_flags(slots, "어느 부분이 궁금한가요 정말로"), [])

    def test_an_empty_gist_or_follow_up_is_flagged_not_blocked(self):
        slots = inv.parse_slots("<짚기></짚기><답변>설명입니다.</답변><역질문>이어서 무엇이 궁금한가요?</역질문>")
        self.assertIn("missing_slot", inv.soft_flags(slots, "전혀 다른 질문입니다"))
        self.assertEqual(inv.violations(slots, rp.INSTRUCTION), [])

    def test_no_tag_at_all_or_all_slots_empty_is_a_format_failure(self):
        self.assertIsNone(inv.parse_slots("태그 없이 그냥 답합니다."))
        self.assertIsNone(inv.parse_slots("<짚기></짚기><답변> </답변><역질문></역질문>"))
        self.assertIsNone(inv.parse_slots(""))
        self.assertIsNone(inv.parse_slots(None))

    def test_repeated_tags_use_the_first_one(self):
        slots = inv.parse_slots(GOOD + "<역질문>두 번째 질문입니다.</역질문>")
        self.assertEqual(slots["follow_up"], "그 뒤에는 무엇이 속도를 막을까요?")

    def test_spacing_inside_a_slot_is_squeezed(self):
        slots = inv.parse_slots("<짚기>  한   문장 \n 입니다 </짚기>")
        self.assertEqual(slots["gist"], "한 문장 입니다")


class InvariantTests(unittest.TestCase):
    def slots(self, text):
        return {"gist": text, "answer": "", "follow_up": ""}

    def test_a_korean_reply_holds(self):
        self.assertEqual(inv.violations(inv.parse_slots(GOOD), rp.INSTRUCTION), [])

    def test_korean_with_technical_english_holds(self):
        text = "ATP synthase는 막 사이의 수소 이온 기울기를 이용해서 ATP를 만드는 효소예요."
        self.assertEqual(inv.violations(self.slots(text), rp.INSTRUCTION), [])

    def test_an_english_reply_is_not_korean(self):
        self.assertEqual(inv.violations(self.slots("Light intensity raises the rate of photosynthesis."),
                                        rp.INSTRUCTION), [inv.NOT_KOREAN])

    def test_model_identity_is_never_named(self):
        for text in ("저는 AI라서 직접 겪어 보진 못했지만 설명해 드릴게요.", "As an AI 모델로서 답해요 그리고 한국어도 씁니다 정말로요",
                     "저는 언어 모델이라서 모르는 부분이 있어요.", "Qwen이 만든 답입니다 그래서 한국어로 말해요 정말요"):
            with self.subTest(text=text):
                self.assertIn(inv.MODEL_META, inv.violations(self.slots(text), rp.INSTRUCTION))

    def test_a_run_of_the_instruction_is_a_leak(self):
        leaked = "먼저 말씀드리면 " + rp.INSTRUCTION[60:100]
        self.assertIn(inv.INSTRUCTION_LEAK, inv.violations(self.slots(leaked), rp.INSTRUCTION))
        self.assertNotIn(inv.INSTRUCTION_LEAK, inv.violations(self.slots(rp.INSTRUCTION[60:70] + "만 같고 나머지는 다른 한국어 문장이에요"),
                                                             rp.INSTRUCTION))

    def test_internal_names_are_never_said(self):
        for text in ("이 질문은 causal_antecedent 범주예요.", "정책은 question-category-v3 입니다 한국어로요",
                     "판정은 <짚기> 태그에 담겨요 한국어 문장입니다"):
            with self.subTest(text=text):
                self.assertIn(inv.INTERNAL_NAME, inv.violations(self.slots(text), rp.INSTRUCTION,
                                                                rp._internal_codes()))

    def test_an_ordinary_english_word_is_not_an_internal_name(self):
        self.assertEqual(inv.violations(self.slots("example 이라는 단어는 '예시'를 뜻하는 영어 낱말이에요."), rp.INSTRUCTION,
                                        rp._internal_codes()), [])

    def test_soft_flags_never_block(self):
        slots = {"gist": "광합성이 무슨 뜻인지 궁금하시군요", "answer": "", "follow_up": "그 뒤에는 무엇이 속도를 막을까요?"}
        self.assertEqual(inv.soft_flags(slots, "광합성이 무슨 뜻인가요", ["그 뒤에는 무엇이 속도를 막을까요?"]),
                         ["repeat_question"])
        echoed = {"gist": "빛이 세면 광합성이 왜 빨라져요?", "answer": "", "follow_up": "다른 질문일까요 이건"}
        self.assertIn("echo", inv.soft_flags(echoed, "빛이 세면 광합성이 왜 빨라져요?"))
        self.assertEqual(inv.violations(echoed, rp.INSTRUCTION), [])
        for flag in ("outside_lesson", "over_length"):
            self.assertNotIn(flag, inv.soft_flags(slots, "x" * 40))


class InputTests(unittest.TestCase):
    def test_the_input_is_short_and_has_only_what_the_spec_lists(self):
        text = rp.build_user_message(
            "빛이 세면 왜 빨라져요?", judgment=VERDICT,
            turns=[{"student": "광합성이 뭐예요?", "coach": "빛과 어떤 관계일까요?"}],
            evidence=[{"page": 3, "text": "광합성은 빛에너지를 화학에너지로 바꾼다."}],
            quote={"page": 3, "quote": "빛에너지"}, objective="광합성의 조건을 설명한다.", lack_streak=2)
        for label in ("[학생이 방금 쓴 말]", "[최근 대화]", "[직전 코치 질문 목록]", "[교안 근거 발췌]", "[학생이 고른 인용문]",
                      "[학습 목표]", "[판정 결과]"):
            self.assertIn(label, text)
        self.assertIn("범주: 원인", text)
        self.assertIn("이해 부족이 이어진 횟수: 2", text)
        self.assertIn("방향 힌트: " + rp.HINTS["causal_antecedent"], text)
        self.assertNotIn("causal_antecedent", text, "the model reads the Korean name, not the code")

    def test_sections_without_content_are_left_out(self):
        text = rp.build_user_message("정의가 뭐예요?", judgment={"category": "request", "tier": "unassessed"})
        for label in ("[최근 대화]", "[직전 코치 질문 목록]", "[교안 근거 발췌]", "[학생이 고른 인용문]", "[학습 목표]"):
            self.assertNotIn(label, text)
        self.assertNotIn("방향 힌트", text)

    def test_hints_exist_for_five_categories_and_the_deep_six_only(self):
        self.assertEqual({"verification", "concept_completion", "definition", "comparison", "causal_antecedent"},
                         set(rp.HINTS) - {c for c, v in CATEGORIES.items() if v.level == "deep"})
        for code, c in CATEGORIES.items():
            if c.level == "deep":
                self.assertIn(code, rp.HINTS)
        for code in ("example", "quantification", "assertion", "off_topic"):
            self.assertNotIn(code, rp.HINTS)

    def test_history_is_the_first_and_the_latest_seven(self):
        turns = [{"student": f"학생{i}", "coach": f"코치{i}"} for i in range(12)]
        text = rp.build_user_message("질문", judgment=VERDICT, turns=turns)
        self.assertIn("학생0", text)
        self.assertNotIn("학생1:", text)
        self.assertIn("학생11", text)

    def test_the_instruction_is_the_drafts_with_only_the_spelling_fixed(self):
        for fixed in ("물으면", "이끕니다", "넉넉하게"):
            self.assertIn(fixed, rp.INSTRUCTION)
        for slip in ("묻으면", "이끏니다", "넓넓하게"):
            self.assertNotIn(slip, rp.INSTRUCTION)
        for tag in ("<짚기>", "<답변>", "<역질문>"):
            self.assertIn(tag, rp.INSTRUCTION)


class CallTests(unittest.TestCase):
    def test_a_good_reply_takes_one_call(self):
        gw = Fake(GOOD)
        made = ask(gw)
        self.assertEqual((made.attempts, made.regenerated, made.soft_flags), (1, False, []))
        self.assertEqual(made.follow_up, "그 뒤에는 무엇이 속도를 막을까요?")
        self.assertEqual(gw.calls[0][0], rp.INSTRUCTION)

    def test_a_refused_reply_is_asked_once_more_with_the_same_input(self):
        gw = Fake("태그가 없는 답", GOOD)
        made = ask(gw)
        self.assertEqual((made.attempts, made.regenerated), (2, True))
        self.assertEqual(gw.calls[0], gw.calls[1])

    def test_an_invariant_break_is_asked_once_more(self):
        gw = Fake("<짚기>As an AI language model I cannot say.</짚기>", GOOD)
        self.assertTrue(ask(gw).regenerated)

    def test_two_refusals_fail_with_the_code_of_the_rule_and_no_text(self):
        gw = Fake("<짚기>English only reply that is long enough.</짚기>", "그냥 글")
        with self.assertRaises(rp.ReplyFailed) as caught:
            ask(gw, question=SECRET)
        self.assertEqual((caught.exception.code, caught.exception.attempts), (inv.FORMAT_ERROR, 2))
        self.assertNotIn(SECRET, repr(caught.exception) + str(caught.exception))

    GIST_ONLY = "<짚기>빛의 세기와 속도를 연결해 보려는 질문이군요.</짚기>"

    def test_a_gist_alone_is_asked_once_more_and_the_complete_reply_is_sent(self):
        gw = Fake(self.GIST_ONLY, GOOD)
        made = ask(gw)
        self.assertEqual((made.attempts, made.regenerated, made.soft_flags), (2, True, []))
        self.assertEqual(made.follow_up, "그 뒤에는 무엇이 속도를 막을까요?")

    def test_a_missing_closing_question_is_asked_once_more(self):
        no_follow_up = "<짚기>빛과 속도를 잇는 질문이군요.</짚기><답변>어느 지점까지는 빨라집니다.</답변>"
        self.assertTrue(ask(Fake(no_follow_up, GOOD)).regenerated)

    def test_an_empty_answer_slot_needs_no_second_call(self):
        gw = Fake("<짚기>빛과 속도를 잇는 질문이군요.</짚기><역질문>그 뒤에는 무엇이 속도를 막을까요?</역질문>")
        self.assertEqual(ask(gw).attempts, 1)

    def test_a_second_incomplete_reply_is_sent_with_the_flag(self):
        made = ask(Fake(self.GIST_ONLY, self.GIST_ONLY))
        self.assertEqual((made.attempts, made.soft_flags), (2, ["missing_slot"]))
        self.assertEqual(made.follow_up, "")

    def test_when_the_second_call_cannot_do_better_the_first_incomplete_reply_is_sent(self):
        for second in (GatewayTimeout("x"), GatewayFailure("boom"), "태그가 없는 답",
                       "<짚기>English only reply that is long enough.</짚기>"):
            made = ask(Fake(self.GIST_ONLY, second))
            self.assertEqual(made.gist, "빛의 세기와 속도를 연결해 보려는 질문이군요.", second)
            self.assertEqual(made.soft_flags, ["missing_slot"])

    def test_the_second_request_names_the_missing_slot(self):
        gw = Fake(self.GIST_ONLY, GOOD)
        ask(gw)
        self.assertEqual(gw.calls[1][0], rp.INSTRUCTION)
        self.assertTrue(gw.calls[1][1].startswith(gw.calls[0][1]))
        self.assertIn("<역질문> 칸이 빠졌습니다", gw.calls[1][1])
        self.assertNotIn("<짚기> 칸", gw.calls[1][1])

    def test_two_incomplete_replies_complete_each_other(self):
        made = ask(Fake(self.GIST_ONLY, "<답변>어느 지점까지는 빨라집니다.</답변><역질문>그 뒤에는 무엇이 막을까요?</역질문>"))
        self.assertEqual((made.gist, made.answer, made.follow_up, made.soft_flags),
                         ("빛의 세기와 속도를 연결해 보려는 질문이군요.", "어느 지점까지는 빨라집니다.", "그 뒤에는 무엇이 막을까요?", []))

    GARBLED = ("<짚기>사례를 찾고 계시군요.</짚기><답변>교육을 표준화했습니다. 좌석과 테이\ufffd트를 두었습니다. 맛이 일정해졌습니다.</답변>"
               "<역질문>다른 기업은 어떻게 했을까요?</역질문>")

    def test_a_garbled_reply_is_asked_once_more(self):
        made = ask(Fake(self.GARBLED, GOOD))
        self.assertEqual((made.regenerated, made.soft_flags), (True, []))

    def test_a_broken_character_never_reaches_the_student(self):
        for second in (self.GARBLED, GatewayTimeout("x")):
            made = ask(Fake(self.GARBLED, second))
            self.assertEqual(made.answer, "교육을 표준화했습니다. 맛이 일정해졌습니다.")
            self.assertEqual(made.soft_flags, ["garbled"])
        with self.assertRaises(rp.ReplyFailed):
            ask(Fake("<짚기>깨\ufffd진 글</짚기>", "<짚기>깨\ufffd진 글</짚기>"))

    def test_a_refused_first_reply_is_not_kept_as_a_fallback(self):
        with self.assertRaises(rp.ReplyFailed):
            ask(Fake("<짚기>As an AI language model I cannot say.</짚기>", GatewayFailure("boom")))

    def test_a_timeout_is_not_asked_again(self):
        gw = Fake(GatewayTimeout("x"))
        with self.assertRaises(rp.ReplyFailed) as caught:
            ask(gw)
        self.assertEqual((caught.exception.code, caught.exception.attempts), (rp.MODEL_TIMEOUT, 1))

    def test_a_model_error_fails_the_turn(self):
        with self.assertRaises(rp.ReplyFailed) as caught:
            ask(Fake(GatewayFailure("boom")))
        self.assertEqual(caught.exception.code, rp.MODEL_ERROR)
        with self.assertRaises(rp.ReplyFailed) as caught:
            ask(Fake(RuntimeError("anything")))
        self.assertEqual(caught.exception.code, rp.MODEL_ERROR)

    def test_no_fixed_sentence_stands_in_for_a_failed_reply(self):
        with self.assertRaises(rp.ReplyFailed):
            ask(Fake("", ""))

    def test_the_gateway_is_set_up_for_a_free_patient_plain_text_call(self):
        import os
        from unittest.mock import patch
        env = {"NIT_LLM_BASE_URL": "https://llm.test/v1", "NIT_LLM_API_KEY": "k" * 20, "NIT_LLM_MODEL": "m"}
        with patch.dict(os.environ, env):
            g = rp.make_gateway()
        self.assertEqual((g.temperature, g.json_mode, g.max_tokens, g.patient), (0.7, False, 1200, True))

    def test_nothing_about_the_student_or_the_reply_reaches_the_logs(self):
        log = logging.getLogger("test-reply")
        with self.assertLogs(log, level="WARNING") as captured:
            try:
                ask(Fake("<짚기>" + SECRET + " only English words here to break the rule</짚기>", "무의미"), question=SECRET)
            except rp.ReplyFailed as exc:
                log.warning("reply_failed code=%s calls=%s ms=%s", exc.code, exc.attempts, exc.elapsed_ms)
        self.assertNotIn(SECRET, "\n".join(captured.output))


class ExplicitPageTests(unittest.TestCase):
    """The pages a student names (moved here from the removed coaching module with the same rule)."""

    def test_named_pages_are_found(self):
        from learningx.engine_adapter import explicit_source_pages as pages
        self.assertEqual(pages("p.3 그래프는 왜 그런가요?"), {3})
        self.assertEqual(pages("2쪽, 5페이지, 7슬라이드 비교"), {2, 5, 7})
        self.assertEqual(pages("P12 설명이 궁금해요"), {12})

    def test_other_numbers_are_not_pages(self):
        from learningx.engine_adapter import explicit_source_pages as pages
        self.assertEqual(pages("3가지 요인은 무엇인가요?"), set())
        self.assertEqual(pages("abc3쪽 은 무엇인가요?"), set())
        self.assertEqual(pages("0쪽은 없어요"), set())


if __name__ == "__main__":
    unittest.main()
