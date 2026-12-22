"""The faculty learning objective reaches the coach call, and the class logs the profile version it coached with.

The reply call itself is stubbed here (fake answers only); what is checked is the flow around it.
"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TEMP = tempfile.TemporaryDirectory(prefix="learningx-objective-flow-")
os.environ.setdefault("DATABASE_URL", "sqlite:///" + str(Path(TEMP.name) / "test.sqlite3"))
os.environ.setdefault("NIT_JWT_SECRET", "test-only-signing-key-12345678901234567890")
os.environ.setdefault("NIT_STORAGE_DIR", str(Path(TEMP.name) / "private"))

from fastapi.testclient import TestClient

from learningx import engine_adapter as nit
from learningx.api import app
try:
    from judge_stub import model_judges  # noqa: F401  (also installs the offline default judgment for the tests)
except ImportError:  # run as tests.test_x (CI)
    from tests.judge_stub import model_judges  # noqa: F401
from learningx.classroom import SessionQuestion
from learningx.security import issue_token
from learningx.storage import Course, Material, Member, Question, SessionLocal, User, uid

PROFILE = {"objective": "학생은 토론 전후 분포를 보고 평균 변화의 원인을 설명할 수 있다."}


class ObjectiveFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)

    def setUp(self, email=None):
        folder = Path(TEMP.name) / ("lesson-" + uid())
        folder.mkdir(parents=True)
        (folder / "document.json").write_text(json.dumps({"pages": [{"page": 1, "blocks": []}]}))
        with SessionLocal() as db:
            faculty = User(email=email or f"oc-{uid()}@test.local", role="faculty")
            db.add(faculty)
            db.flush()
            course = Course(title="목표 코칭", policy="PERMITTED", teacher_approved=True, created_by=faculty.id)
            db.add(course)
            db.flush()
            db.add(Member(course_id=course.id, user_id=faculty.id, role="faculty"))
            material = Material(course_id=course.id, filename="lesson.pdf", sha256="c" * 64,
                                out_dir=str(folder), ingested_by=faculty.id)
            db.add(material)
            db.commit()
            self.course_id, self.material_id = course.id, material.id
        self.faculty = issue_token(faculty.id)

    def req(self, method, path, token=None, **kw):
        headers = {"Authorization": "Bearer " + token} if token else {}
        return self.client.request(method, path, headers=headers, **kw)

    def open_and_ask(self, coaching):
        with patch.object(nit, "verified_count", return_value=1):
            opened = self.req("POST", f"/v1/courses/{self.course_id}/sessions", self.faculty,
                              json={"material_id": self.material_id}).json()
        self.req("PUT", f"/v1/sessions/{opened['id']}/chat", self.faculty, json={"open": True})
        student = self.req("POST", "/v1/join", json={"code": opened["join_code"]}).json()["access_token"]
        with model_judges("analyze"), patch.object(nit, "coach_question", return_value=coaching) as coach_call:
            asked = self.req("POST", f"/v1/sessions/{opened['id']}/questions", student,
                             json={"question": "평균이 커진 건 왜예요? 분포가 궁금해요"})
        self.assertEqual(asked.status_code, 201, asked.text)
        return coach_call, asked.json()

    def test_class_coaching_uses_the_linked_profile_and_logs_its_version(self):
        approved = self.req("POST", f"/v1/materials/{self.material_id}/objective-profiles", self.faculty, json={
            **PROFILE, "support": "stepwise"}).json()
        coaching = {"mode": "MODEL_VALIDATED", "path": "model", "evidence_refs": [],
                    "reply": {"gist": "g", "answer": "", "follow_up": "먼저 두 자료에서 같은 점 하나와 다른 점 하나를 찾아볼까요?"}}
        coach_call, body = self.open_and_ask(coaching)
        objective = coach_call.call_args.kwargs["objective"]
        self.assertEqual(objective, {"objective": PROFILE["objective"], "support": "stepwise"})
        with SessionLocal() as db:
            row = db.get(SessionQuestion, body["id"])
            stored = json.loads(row.latest_coaching_json)
            first = json.loads(db.get(Question, row.question_id).feedback_json)
        for log in (stored, first):
            self.assertEqual(log["objective_profile"], {"id": approved["id"], "version": 1})
        self.assertNotIn("objective_profile", body["coaching"])

    def test_class_without_profile_keeps_the_default_coaching_call(self):
        coach_call, _ = self.open_and_ask({"mode": "MODEL_VALIDATED", "path": "model", "evidence_refs": [],
                                           "reply": {"gist": "g", "answer": "", "follow_up": "어떤 사례에 적용할 수 있을까요?"}})
        self.assertNotIn("objective", coach_call.call_args.kwargs)


if __name__ == "__main__":
    unittest.main()
