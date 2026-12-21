"""Stage 3a through the classroom: one judgment per question, one reply per turn, the ride (journey) with its
meters, the lack-of-understanding streak, and the turn without a model. Fake answers only; no model is called."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TEMP = tempfile.TemporaryDirectory(prefix="learningx-reply-flow-")
os.environ.setdefault("DATABASE_URL", "sqlite:///" + str(Path(TEMP.name) / "test.sqlite3"))
os.environ.setdefault("NIT_JWT_SECRET", "test-only-signing-key-12345678901234567890")
os.environ.setdefault("NIT_STORAGE_DIR", str(Path(TEMP.name) / "private"))

from fastapi.testclient import TestClient  # noqa: E402

from learningx import engine_adapter as nit  # noqa: E402
from learningx.api import app  # noqa: E402
from learningx.security import issue_token  # noqa: E402
from learningx.storage import Course, Material, Member, SessionLocal, User, uid  # noqa: E402
try:
    from judge_stub import decision  # noqa: E402
except ImportError:  # run as tests.test_x (CI)
    from tests.judge_stub import decision  # noqa: E402

SECRET = "고유한학생문장XYZ"


def made(n=1):
    return {"mode": "MODEL_VALIDATED", "path": "model",
            "reply": {"gist": f"짚기 {n}", "answer": "", "follow_up": f"역질문 {n}?"},
            "evidence_refs": [], "soft_flags": []}


class Flow(unittest.TestCase):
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
            faculty = User(email=f"rf-{uid()}@test.local", role="faculty")
            db.add(faculty)
            db.flush()
            course = Course(title="광합성", policy="PERMITTED", teacher_approved=True, created_by=faculty.id)
            db.add(course)
            db.flush()
            db.add(Member(course_id=course.id, user_id=faculty.id, role="faculty"))
            material = Material(course_id=course.id, filename="lesson.pdf", sha256="8" * 64,
                                out_dir=str(folder), ingested_by=faculty.id)
            db.add(material)
            db.commit()
            ids = (course.id, material.id, faculty.id)
        self.faculty = issue_token(ids[2])
        with patch.object(nit, "verified_count", return_value=1):
            opened = self.client.post(f"/v1/courses/{ids[0]}/sessions", json={"material_id": ids[1]},
                                      headers=self.h(self.faculty)).json()
        self.sid = opened["id"]
        self.client.put(f"/v1/sessions/{self.sid}/chat", json={"open": True}, headers=self.h(self.faculty))
        self.student = self.client.post("/v1/join", json={"code": opened["join_code"]}).json()["access_token"]
        self.judged, self.coached = [], []

    @staticmethod
    def h(token):
        return {"Authorization": "Bearer " + token}

    def ask(self, text, category, *, revise=None, reply=None):
        """One turn: the judge answers `category`, the coach answers `reply` (a fake)."""
        def judge(question, *a, **k):
            self.judged.append(question)
            return decision(category), {"ms": 5, "calls": 1}

        def coach(out, student, question, policy, approved, **k):
            self.coached.append(k)
            return reply if reply is not None else made(len(self.coached))
        with patch.object(nit, "model_gateway", return_value=object()), \
                patch("learningx.suitability.uses_model", return_value=False), \
                patch.object(nit, "judge_question", judge), patch.object(nit, "coach_question", coach):
            if revise:
                return self.client.post(f"/v1/session-questions/{revise}/revisions", json={"text": text},
                                        headers=self.h(self.student))
            return self.client.post(f"/v1/sessions/{self.sid}/questions", json={"question": text},
                                    headers=self.h(self.student))

    def test_the_reply_fields_arrive_and_no_old_field_does(self):
        r = self.ask("빛이 세면 광합성이 왜 빨라지나요?", "causal_antecedent")
        self.assertEqual(r.status_code, 201, r.text)
        c = r.json()["coaching"]
        self.assertEqual(c["reply"], {"gist": "짚기 1", "answer": "", "follow_up": "역질문 1?"})
        self.assertEqual((c["category"], c["advanced"], c["meters_gained"]), ("causal_antecedent", True, 200))
        self.assertEqual(c["journey"], {"meters": 200, "questions": 1, "goal": 10, "arrived": False})
        old = {"reflection", "follow_up_question", "support", "thread", "growth_summary", "reframe", "final_proposal",
               "question_frames", "question_level", "level", "level_visible", "level_reason", "feedback"}
        self.assertTrue(old.isdisjoint(c), sorted(old & set(c)))
        self.assertNotIn("level", r.json())

    def test_the_same_question_again_reuses_the_judgment_but_not_the_reply(self):
        text = "빛이 세면 광합성이 왜 빨라지나요?"
        first = self.ask(text, "causal_antecedent").json()
        again = self.ask(text, "judgmental").json()   # a new row with the same words and the same context
        self.assertEqual(len(self.judged), 1, "the judge is asked once for the same question")
        self.assertEqual(len(self.coached), 2, "the reply is made every turn")
        self.assertEqual(first["coaching"]["category"], again["coaching"]["category"])
        self.assertEqual(again["coaching"]["reply"]["follow_up"], "역질문 2?")
        self.assertEqual(self.coached[1]["judgment"]["category"], "causal_antecedent")

    def test_every_question_turn_adds_to_the_ride_even_a_repeat_u3(self):
        first = self.ask("빛이 세면 광합성이 왜 빨라지나요?", "causal_antecedent").json()
        second = self.ask("빛이 세면 광합성이 왜 빨라지나요?", "causal_antecedent", revise=first["id"]).json()
        self.assertEqual(second["coaching"]["journey"]["questions"], 2)
        self.assertEqual(second["coaching"]["journey"]["meters"], 400)
        other = self.ask("광합성이 일어나는 장소는 어디인가요?", "feature_specification").json()
        self.assertEqual((other["coaching"]["journey"]["questions"], other["coaching"]["journey"]["meters"]),
                         (3, 500))
        self.assertEqual(other["coaching"]["meters_gained"], 100)

    def test_a_non_question_adds_nothing(self):
        first = self.ask("빛이 세면 광합성이 왜 빨라지나요?", "causal_antecedent").json()
        said = self.ask("잘 모르겠어요", "lack_of_understanding", revise=first["id"]).json()["coaching"]
        self.assertEqual((said["advanced"], said["meters_gained"]), (False, 0))
        self.assertEqual((said["journey"]["questions"], said["journey"]["meters"]), (1, 200))

    def test_earlier_turns_reach_the_reply_input_as_student_and_coach_pairs(self):
        first = self.ask("광합성이 뭔가요?", "definition").json()
        self.ask("빛이 세면 왜 빨라지나요?", "causal_antecedent", revise=first["id"])
        turns = (self.coached[1].get("history") or {}).get("turns")
        # The turn being answered is the question itself; the history holds the turns before it.
        self.assertEqual(turns, [{"student": "광합성이 뭔가요?", "coach": "역질문 1?"}])

    def test_lack_of_understanding_streak_reaches_the_reply_input(self):
        first = self.ask("광합성이 뭔가요?", "definition").json()
        self.ask("모르겠어요", "lack_of_understanding", revise=first["id"])
        self.ask("그래도 모르겠어요", "lack_of_understanding", revise=first["id"])
        streak = [(k.get("history") or {}).get("lack_streak", 0) for k in self.coached]
        self.assertEqual(streak, [0, 0, 1])

    def test_a_failed_reply_is_a_503_with_no_text_and_nothing_stored(self):
        def fail(*a, **k):
            raise nit.ReplyUnavailable("reply_format", 2, 800)
        with patch.object(nit, "model_gateway", return_value=object()), \
                patch("learningx.suitability.uses_model", return_value=False), \
                patch.object(nit, "judge_question", lambda *a, **k: (decision("definition"), {"ms": 5, "calls": 1})), \
                patch.object(nit, "coach_question", fail), self.assertLogs("learningx.classroom", "WARNING") as logs:
            r = self.client.post(f"/v1/sessions/{self.sid}/questions", json={"question": SECRET + " 는 무엇인가요?"},
                                 headers=self.h(self.student))
        self.assertEqual(r.status_code, 503)
        self.assertNotIn(SECRET, r.text + "\n".join(logs.output))
        self.assertIn("reply_format", "\n".join(logs.output))
        mine = self.client.get(f"/v1/sessions/{self.sid}/mine", headers=self.h(self.student)).json()
        self.assertEqual(mine["items"], [])

    def test_without_a_model_the_turn_is_held_with_a_status(self):
        with patch.object(nit, "model_gateway", return_value=None):
            r = self.client.post(f"/v1/sessions/{self.sid}/questions", json={"question": "광합성이 뭔가요?"},
                                 headers=self.h(self.student))
        self.assertEqual(r.status_code, 201, r.text)
        c = r.json()["coaching"]
        self.assertEqual((c["status"], c["reply"], c["category"]), ("no_model", None, None))
        self.assertIsNone(c.get("follow_up_question"))


if __name__ == "__main__":
    unittest.main()
