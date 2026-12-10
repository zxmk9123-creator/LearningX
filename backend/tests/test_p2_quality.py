"""P2 quality checks: does the reflection hear the student, is the student's own question handed back,
and does a retry say which rule failed."""
import os
import tempfile
import unittest
from pathlib import Path

TEMP = tempfile.TemporaryDirectory(prefix="learningx-p2-")
os.environ.setdefault("DATABASE_URL", "sqlite:///" + str(Path(TEMP.name) / "test.sqlite3"))
os.environ.setdefault("NIT_JWT_SECRET", "test-only-signing-key-12345678901234567890")
os.environ.setdefault("NIT_STORAGE_DIR", str(Path(TEMP.name) / "private"))

from learningx import engine_adapter as nit  # noqa: E402

nit._modules()
import runtime.coaching as engine  # noqa: E402
import runtime.guardrails as guardrails  # noqa: E402
import runtime.thinking as tk  # noqa: E402


class ReflectionEchoTests(unittest.TestCase):
    STUDENT = "부모가 자신을 알면 일관적인 태도를 보일 수 있을 것 같아요."

    def test_a_reflection_that_uses_a_student_word_passes(self):
        self.assertTrue(tk.echoes_student("일관적인 태도를 연결했네요.", self.STUDENT))
        self.assertTrue(tk.echoes_student("부모의 마음을 짚었네요.", self.STUDENT))

    def test_a_reflection_about_something_else_fails(self):
        self.assertFalse(tk.echoes_student("점심으로 김밥을 먹었군요.", self.STUDENT))

    def test_a_shared_function_word_is_not_hearing_the_student(self):
        # 그런 / 어떻 open both sentences but say nothing about the student's topic
        self.assertFalse(tk.echoes_student("그런지 어떻게 될지 궁금하군요.", self.STUDENT))

    def test_nothing_to_echo_when_the_student_wrote_no_topic_word(self):
        self.assertTrue(tk.echoes_student("왜 그런지 궁금하군요.", "왜 그런가요?"))


class EchoedQuestionTests(unittest.TestCase):
    ASKED = "부모가 되기 전에 자기 이해가 필요한 이유는 무엇일까?"

    def test_a_slightly_reworded_copy_of_the_question_is_an_echo(self):
        reworded = "부모가 되기 전에 자기 이해가 필요한 이유는 무엇일까요?"
        self.assertEqual(guardrails.followup_violation(reworded, self.ASKED), "guardrail_echoes_student")

    def test_a_new_question_on_the_same_topic_passes(self):
        coach = "자기 이해가 있을 때와 없을 때 자녀를 대하는 태도는 어떻게 다를까요?"
        self.assertIsNone(guardrails.followup_violation(coach, self.ASKED))

    def test_very_short_student_questions_are_not_compared_by_overlap(self):
        self.assertIsNone(guardrails.followup_violation("어느 부분이 가장 헷갈리나요?", "왜요?"))


class RetryNoteTests(unittest.TestCase):
    def test_the_note_names_the_rule_and_what_to_change(self):
        note = engine.retry_note("source_text_leakage")
        self.assertIn("source_text_leakage", note)
        self.assertIn("자기 말로", note)

    def test_an_unlisted_rule_is_still_named_and_no_rule_keeps_the_old_note(self):
        self.assertIn("guardrail_something_new", engine.retry_note("guardrail_something_new"))
        self.assertNotIn("사유 코드", engine.retry_note(None))
        self.assertIn("JSON", engine.retry_note(None))


if __name__ == "__main__":
    unittest.main()
