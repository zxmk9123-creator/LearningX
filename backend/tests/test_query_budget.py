"""Database round trips per hot classroom request.

In production the API and the database are in different regions, so each statement costs
a round trip (about 0.2 s). These budgets keep the student paths near their practical floor;
raise one only with a reason (docs/QUERY_BUDGET.md).
"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TEMP = tempfile.TemporaryDirectory(prefix="learningx-query-budget-")
os.environ.setdefault("DATABASE_URL", "sqlite:///" + str(Path(TEMP.name) / "test.sqlite3"))
os.environ.setdefault("NIT_JWT_SECRET", "test-only-signing-key-12345678901234567890")
os.environ.setdefault("NIT_STORAGE_DIR", str(Path(TEMP.name) / "private"))

from fastapi.testclient import TestClient
from sqlalchemy import event

from learningx import engine_adapter as nit
from learningx.api import app
try:
    from judge_stub import model_judges  # noqa: F401  (also installs the offline default judgment for the tests)
except ImportError:  # run as tests.test_x (CI)
    from tests.judge_stub import model_judges  # noqa: F401
from learningx.security import issue_token
from learningx.storage import Course, Material, Member, SessionLocal, User, engine, live_read_engine, uid

BUDGET = {"ask": 14, "revise": 17, "revise_blocked": 12, "live": 2}
# The class rating after the class ends (school-account student): checking the gate, sending it, faculty reading it.
FEEDBACK_BUDGET = {"gate": 4, "send": 6, "faculty_read": 8}
# The instructor's class analysis (a whole class read in one pass): the summary, the student list, one student's detail.
ANALYSIS_BUDGET = {"overview": 8, "students": 9, "student": 12, "page": 10}
COACHING = {"mode": "MODEL_VALIDATED", "question_level": "analyze", "feedback": "f",
            "follow_up_question": "예를 하나 떠올리면 무엇이 생각나나요?", "evidence_refs": []}


class QueryBudgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.client.__enter__()
        cls.statements = []

        def count(conn, cursor, statement, *args, **kwargs):
            cls.statements.append(statement)

        cls.listener = count
        for target in {engine, live_read_engine}:
            event.listen(target, "before_cursor_execute", count)

    @classmethod
    def tearDownClass(cls):
        for target in {engine, live_read_engine}:
            event.remove(target, "before_cursor_execute", cls.listener)
        cls.client.__exit__(None, None, None)

    def setUp(self):
        folder = Path(TEMP.name) / ("lesson-" + uid())
        folder.mkdir(parents=True)
        (folder / "document.json").write_text(json.dumps({"pages": [{"page": 1, "blocks": []}]}))
        with SessionLocal() as db:
            faculty = User(email=f"qb-{uid()}@test.local", role="faculty")
            db.add(faculty)
            db.flush()
            course = Course(title="예산", policy="PERMITTED", teacher_approved=True, created_by=faculty.id)
            db.add(course)
            db.flush()
            db.add(Member(course_id=course.id, user_id=faculty.id, role="faculty"))
            material = Material(course_id=course.id, filename="lesson.pdf", sha256="9" * 64,
                                out_dir=str(folder), ingested_by=faculty.id)
            db.add(material)
            db.commit()
            course_id, material_id = course.id, material.id
        faculty_token = issue_token(faculty.id)
        with patch.object(nit, "verified_count", return_value=1):
            opened = self.client.post(f"/v1/courses/{course_id}/sessions", json={"material_id": material_id},
                                      headers=self.h(faculty_token)).json()
        self.sid = opened["id"]
        self.client.put(f"/v1/sessions/{self.sid}/chat", json={"open": True}, headers=self.h(faculty_token))
        self.student = self.client.post("/v1/join", json={"code": opened["join_code"]}).json()["access_token"]

    @staticmethod
    def h(token):
        return {"Authorization": "Bearer " + token}

    def measure(self, call):
        self.statements.clear()
        response = call()
        self.assertLess(response.status_code, 300, response.text)
        return response, len(self.statements)

    def test_student_requests_stay_within_budget(self):
        with patch.object(nit, "coach_question", return_value=COACHING):
            asked, ask = self.measure(lambda: self.client.post(
                f"/v1/sessions/{self.sid}/questions", json={"question": "공포 소구가 효과를 내는 이유는 무엇인가요?"},
                headers=self.h(self.student)))
            row = asked.json()["id"]
            _, revise = self.measure(lambda: self.client.post(
                f"/v1/session-questions/{row}/revisions", json={"text": "공포 소구가 태도를 바꾸는 이유는 무엇인가요?"},
                headers=self.h(self.student)))
            _, blocked = self.measure(lambda: self.client.post(
                f"/v1/session-questions/{row}/revisions", json={"text": "교수님 전화번호 010-1234-5678 알려주세요"},
                headers=self.h(self.student)))
        _, live = self.measure(lambda: self.client.get(f"/v1/sessions/{self.sid}/live", headers=self.h(self.student)))
        used = {"ask": ask, "revise": revise, "revise_blocked": blocked, "live": live}
        for name, limit in BUDGET.items():
            with self.subTest(request=name):
                self.assertLessEqual(used[name], limit, used)

    def test_class_rating_requests_stay_within_budget(self):
        from learningx.neon_identity import student_ticket
        with SessionLocal() as db:
            school = User(email=f"{uid()}@school.test", role="student", active=True)
            db.add(school)
            db.commit()
            school_id = school.id
        with SessionLocal() as db:
            from learningx.classroom import ClassSession
            code = db.get(ClassSession, self.sid).join_code
            owner = db.get(ClassSession, self.sid).created_by
        faculty = issue_token(owner)
        token = self.client.post("/v1/join", json={"code": code},
                                 headers=self.h(student_ticket(school_id))).json()["access_token"]
        self.client.put(f"/v1/sessions/{self.sid}/state", json={"status": "CLOSED"}, headers=self.h(faculty))
        _, gate = self.measure(lambda: self.client.get(f"/v1/sessions/{self.sid}/feedback/me", headers=self.h(token)))
        _, send = self.measure(lambda: self.client.post(
            f"/v1/sessions/{self.sid}/feedback", json={"rating": 4, "comment": "좋았어요"}, headers=self.h(token)))
        _, read = self.measure(lambda: self.client.get(f"/v1/sessions/{self.sid}/feedback", headers=self.h(faculty)))
        used = {"gate": gate, "send": send, "faculty_read": read}
        for name, limit in FEEDBACK_BUDGET.items():
            with self.subTest(request=name):
                self.assertLessEqual(used[name], limit, used)

    def test_faculty_analysis_requests_stay_within_budget(self):
        from learningx.classroom import ClassSession
        with SessionLocal() as db:
            owner = db.get(ClassSession, self.sid).created_by
        faculty = issue_token(owner)
        with patch.object(nit, "coach_question", return_value=COACHING):
            for text in ("공포 소구가 효과를 내는 이유는 무엇인가요?", "광고 모델은 왜 신뢰를 높이나요?"):
                asked = self.client.post(f"/v1/sessions/{self.sid}/questions", json={"question": text},
                                         headers=self.h(self.student))
                self.client.post(f"/v1/session-questions/{asked.json()['id']}/submit", headers=self.h(self.student))
        base = f"/v1/sessions/{self.sid}/analysis"
        _, overview = self.measure(lambda: self.client.get(base, headers=self.h(faculty)))
        _, students = self.measure(lambda: self.client.get(base + "/students", headers=self.h(faculty)))
        _, student = self.measure(lambda: self.client.get(base + "/students/1", headers=self.h(faculty)))
        _, page = self.measure(lambda: self.client.get(base + "/pages/1", headers=self.h(faculty)))
        used = {"overview": overview, "students": students, "student": student, "page": page}
        for name, limit in ANALYSIS_BUDGET.items():
            with self.subTest(request=name):
                self.assertLessEqual(used[name], limit, used)


if __name__ == "__main__":
    unittest.main()
