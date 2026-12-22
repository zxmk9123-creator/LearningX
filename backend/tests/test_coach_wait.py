"""A coaching turn must not pin a database connection while it waits for the model, must be bounded to one wait
for the judgment and the reply together, and must leave the judgment stored when only the reply fails."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

TEMP = tempfile.TemporaryDirectory(prefix="learningx-wait-")
os.environ.setdefault("DATABASE_URL", "sqlite:///" + str(Path(TEMP.name) / "test.sqlite3"))
os.environ.setdefault("NIT_JWT_SECRET", "test-only-signing-key-12345678901234567890")
os.environ.setdefault("NIT_STORAGE_DIR", str(Path(TEMP.name) / "private"))

from fastapi.testclient import TestClient

from learningx import classroom, judgments
from learningx import engine_adapter as nit
from learningx.api import app
from learningx.security import issue_token
from learningx.storage import Course, Material, Member, SessionLocal, User, engine, uid
from nit_engine.runtime import categories


nit._modules()
import runtime.gateway as gateway_module  # noqa: E402  (the module the adapter itself uses)


def decision(code):
    c = categories.CATEGORIES[code]
    return {"category": code, "tier": c.level, "advance": c.advances, "reason": c.reason, "meters": c.meters}


def validated():
    return {"mode": "MODEL_VALIDATED", "reply": {"gist": "짚어 보았어요.", "answer": "", "follow_up": "더 궁금한 점이 있나요?"},
            "evidence_refs": [{"page": 1}], "soft_flags": [], "path": "model"}


class Watcher:
    """Stands in for the judge and the reply and records what the server holds while the model would be running."""

    def __init__(self, fail_reply=False):
        self.fail_reply, self.judge_calls, self.seen = fail_reply, 0, []

    def observe(self, step):
        left = gateway_module._DEADLINE.get()
        self.seen.append({"step": step, "checked_out": engine.pool.checkedout(),
                          "deadline_in": None if left is None else left - time.monotonic()})

    def judge(self, question, history=(), quote=None, *, gateway=None):
        self.judge_calls += 1
        self.observe("judge")
        return decision("causal_antecedent"), {"ms": 7, "calls": 1}

    def coach(self, *args, **kwargs):
        self.observe("reply")
        if self.fail_reply:
            raise nit.ReplyUnavailable("reply_model_timeout", attempts=3, elapsed_ms=60000)
        return validated()


class CoachWaitTests(unittest.TestCase):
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
            faculty = User(email=f"wait-{uid()}@test.local", role="faculty")
            db.add(faculty)
            db.flush()
            course = Course(title="대기 시간", policy="PERMITTED", teacher_approved=True, created_by=faculty.id)
            db.add(course)
            db.flush()
            db.add(Member(course_id=course.id, user_id=faculty.id, role="faculty"))
            material = Material(course_id=course.id, filename="lesson.pdf", sha256="d" * 64,
                                out_dir=str(folder), ingested_by=faculty.id)
            db.add(material)
            db.commit()
            course_id, material_id = course.id, material.id
        self.faculty = issue_token(faculty.id)
        with patch.object(nit, "verified_count", return_value=1):
            opened = self.req("POST", f"/v1/courses/{course_id}/sessions", self.faculty, json={"material_id": material_id}).json()
        self.session_id, self.code = opened["id"], opened["join_code"]
        self.req("PUT", f"/v1/sessions/{self.session_id}/chat", self.faculty, json={"open": True})
        self.student = self.req("POST", "/v1/join", json={"code": self.code}).json()["access_token"]

    def req(self, method, path, token=None, **kw):
        headers = {"Authorization": "Bearer " + token} if token else {}
        return self.client.request(method, path, headers=headers, **kw)

    def ask(self, watcher, text):
        with patch.object(nit, "model_gateway", return_value=object()), \
                patch.object(nit, "coach_question", watcher.coach), patch.object(nit, "judge_question", watcher.judge):
            return self.req("POST", f"/v1/sessions/{self.session_id}/questions", self.student, json={"question": text})

    def test_no_database_connection_is_held_while_the_model_runs(self):
        watcher = Watcher()
        response = self.ask(watcher, f"소금물은 왜 더 늦게 어나요 {uid()[:6]}?")
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual([s["step"] for s in watcher.seen], ["judge", "reply"])
        self.assertEqual([s["checked_out"] for s in watcher.seen], [0, 0], "the pooled connection is back during each model wait")

    def test_the_judgment_and_the_reply_share_one_minute(self):
        watcher = Watcher()
        self.ask(watcher, f"한 턴의 대기 시간 {uid()[:6]}?")
        for seen in watcher.seen:
            self.assertIsNotNone(seen["deadline_in"], "the turn deadline is in force during each model call")
            self.assertLessEqual(seen["deadline_in"], classroom.COACH_TURN_S)
        self.assertEqual(classroom.COACH_TURN_S, 60)
        self.assertIsNone(gateway_module._DEADLINE.get(), "the deadline does not leak out of the turn")

    def test_a_failed_reply_keeps_the_judgment_so_the_resend_skips_the_judge(self):
        text = f"답이 실패해도 판정은 남아요 {uid()[:6]}?"
        first = Watcher(fail_reply=True)
        response = self.ask(first, text)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(first.judge_calls, 1)
        again = Watcher()
        response = self.ask(again, text)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(again.judge_calls, 0, "the stored judgment is reused: the resend only needs the reply")
        self.assertEqual([s["step"] for s in again.seen], ["reply"])

    def test_pending_writes_are_never_committed_early(self):
        class Db:
            new, dirty, deleted = [object()], [], []
            committed = False

            def commit(self):
                self.committed = True
        db = Db()
        classroom._free_connection(db)
        self.assertFalse(db.committed)


if __name__ == "__main__":
    unittest.main()
