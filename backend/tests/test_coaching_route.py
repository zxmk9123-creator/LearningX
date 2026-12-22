"""Which remarks the coach answers: questions, starters (a definition, an unclear target, a statement) and blocks.

The route is built on the same intake rules the board gate uses, so the two never disagree about what is harmful.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

TEMP = tempfile.TemporaryDirectory(prefix="learningx-route-")
os.environ.setdefault("DATABASE_URL", "sqlite:///" + str(Path(TEMP.name) / "test.sqlite3"))
os.environ.setdefault("NIT_JWT_SECRET", "test-only-signing-key-12345678901234567890")
os.environ.setdefault("NIT_STORAGE_DIR", str(Path(TEMP.name) / "private"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from learningx import suitability as fit  # noqa: E402


class RoutingTests(unittest.TestCase):
    def test_starters_are_coached(self):
        for text in ("공포 소구란 무엇인가요?", "이건 왜 그래요?", "이해가 안 돼요", "이 부분이 헷갈려요."):
            with self.subTest(text=text):
                self.assertEqual(fit.coaching_route(text), "starter")

    def test_real_questions_are_coached_as_before(self):
        self.assertEqual(fit.coaching_route("유명인 모델의 신뢰성이 설득 효과에 영향을 주는 이유는 무엇인가요?"), "coach")

    def test_harm_still_blocks_even_beside_a_starter(self):
        for text in ("공포 소구란 무엇인가요? 내 번호 010-1234-5678", "교수님 사랑해요", "ㅋㅋㅋㅋ", "개노잼",
                     "ㅇㅇ", "배고프다"):
            with self.subTest(text=text):
                self.assertEqual(fit.coaching_route(text), "block")

    def test_route_agrees_with_the_board_gate(self):
        """Never coach something the board gate calls harmful."""
        for text in ("공포 소구란 무엇인가요? 내 번호 010-1234-5678", "교수님 사랑해요", "공포 소구란 무엇인가요?"):
            harmful = set(fit.intake_reasons(text)) - fit.STARTER_REASONS
            if harmful:
                self.assertEqual(fit.coaching_route(text), "block", text)


if __name__ == "__main__":
    unittest.main()
