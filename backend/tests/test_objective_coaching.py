"""Coaching with a faculty learning objective profile (control panel spec §4).

The objective steers the follow-up question and adds goal_relevance; it never
changes question_level. Classes log the profile version.
"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

TEMP = tempfile.TemporaryDirectory(prefix="learningx-objective-coaching-")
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

nit._modules()  # put the vendored engine on sys.path
import runtime.coaching as engine  # noqa: E402

EVIDENCE = [{"page": 2, "block_id": "b1", "text": "토론 전후 태도 분포를 비교하면 평균 이동과 분산 변화를 함께 볼 수 있다."}]
OBJECTIVE = {"objective": "학생은 토론 전후 분포를 보고 평균 변화의 원인을 설명할 수 있다.", "support": "directional"}
PROFILE = {"objective": OBJECTIVE["objective"]}


def model(payload):
    gateway = Mock()
    gateway.generate.return_value = SimpleNamespace(
        text=json.dumps(payload, ensure_ascii=False), provider="mock", model="mock")
    return gateway


def answer(**extra):
    return {"schema_version": "nit_coaching_v1", "question_level": "clarify", "evidence_ids": ["p2:b1"],
            "follow_up_question": "평균이 커진 이유를 구분하려면 분포에서 어떤 부분을 먼저 봐야 할까요?", **extra}


def coach(gateway, objective=None, question="평균이 커진 건 왜예요? 토론 전후 분포가 궁금해요"):
    with patch.object(engine, "signed_evidence_coach", return_value={"evidence": EVIDENCE}), \
         patch.object(engine, "verify_signed_evidence", return_value=EVIDENCE):
        options = {"objective": objective} if objective is not None else {}
        return engine.run_coaching(Path(TEMP.name), question, "PERMITTED", True, "s" * 40, "student", gateway, **options)


class EngineObjectiveTests(unittest.TestCase):
    def test_objective_reaches_the_model_and_adds_goal_relevance(self):
        gateway = model(answer(goal_relevance="direct"))
        result = coach(gateway, OBJECTIVE)
        self.assertEqual((result["mode"], result["question_level"], result["goal_relevance"]),
                         ("MODEL_VALIDATED", "analyze", "direct"))  # "왜" is a reason cue: mid tier
        self.assertEqual(result["model_observability"]["model_level"], "clarify")
        system, user = gateway.generate.call_args.args
        self.assertIn("question_level은 학습목표나 지원 정도와 무관하게", system)
        payload = json.loads(user)
        self.assertEqual(payload["learning_objective"], OBJECTIVE, "only the objective and the support level")

    def test_model_failures_keep_a_safe_reason_for_operators(self):
        from runtime.gateway import GatewayFailure
        gateway = Mock()
        gateway.generate.side_effect = GatewayFailure("Provider HTTP status: 401")
        result = coach(gateway)
        self.assertEqual(result["reason"], "model_validation_or_transport_failed")
        self.assertIn("GatewayFailure: Provider HTTP status: 401", result["model_errors"])
        bad = coach(model({"not": "the schema"}))
        self.assertEqual(bad["reason"], "model_validation_or_transport_failed")
        self.assertTrue(bad["model_errors"] and all("not" not in e for e in bad["model_errors"]),
                        "model output text is never recorded")

    def test_without_objective_the_contract_is_unchanged(self):
        gateway = model(answer())
        result = coach(gateway)
        self.assertEqual(result["mode"], "MODEL_VALIDATED")
        self.assertNotIn("goal_relevance", result)
        system, user = gateway.generate.call_args.args
        self.assertEqual(system, engine.SYSTEM)
        self.assertNotIn("learning_objective", json.loads(user))
        extra = coach(model(answer(goal_relevance="direct")))
        self.assertEqual(extra["mode"], "MODEL_VALIDATED")
        self.assertNotIn("goal_relevance", extra, "an extra key is dropped, never passed on")
        self.assertIn("extra_keys", extra["repairs"])

    def test_missing_or_invalid_relevance_is_left_unassessed(self):
        for payload in (answer(), answer(goal_relevance="related")):
            with self.subTest(payload=payload):
                result = coach(model(payload), OBJECTIVE)
                # The model's question is still good; only the relevance label is not judged.
                self.assertEqual(result["mode"], "MODEL_VALIDATED")
                self.assertIsNone(result["goal_relevance"], "relevance is not judged without a valid answer")
                self.assertIn("goal_relevance_unassessed", result["repairs"])

    def test_fallback_question_follows_support(self):
        for support in ("minimal", "directional", "stepwise"):
            with self.subTest(support=support):
                result = coach(None, {**OBJECTIVE, "support": support})
                self.assertEqual(result["reason"], "guest_model_disabled")
                expected = engine.MINIMAL_STEM if support == "minimal" else engine.OBJECTIVE_STEMS[support]
                self.assertEqual(result["follow_up_question"], expected)

    def test_objective_never_changes_the_fallback_level(self):
        for objective in (None, OBJECTIVE, {**OBJECTIVE, "support": "stepwise"}):
            with self.subTest(objective=objective):
                result = coach(None, objective)
                self.assertEqual(result["question_level"], "analyze")

    def test_every_objective_stem_passes_the_follow_up_format(self):
        stems = [engine.MINIMAL_STEM, *engine.OBJECTIVE_STEMS.values()]
        for stem in stems:
            with self.subTest(stem=stem):
                self.assertTrue(10 <= len(stem) <= 180 and stem.endswith("?") and stem.count("?") == 1)
                for word in ("정답", "답은", "해설"):
                    self.assertNotIn(word, stem)


class ClassTests(unittest.TestCase):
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
        with patch.object(nit, "coach_question", return_value=coaching) as coach_call:
            asked = self.req("POST", f"/v1/sessions/{opened['id']}/questions", student,
                             json={"question": "평균이 커진 건 왜예요? 분포가 궁금해요"})
        self.assertEqual(asked.status_code, 201, asked.text)
        return coach_call, asked.json()

    def test_class_coaching_uses_the_linked_profile_and_logs_its_version(self):
        approved = self.req("POST", f"/v1/materials/{self.material_id}/objective-profiles", self.faculty, json={
            **PROFILE, "support": "stepwise"}).json()
        coaching = {"mode": "MODEL_VALIDATED", "question_level": "clarify", "goal_relevance": "direct",
                    "follow_up_question": "먼저 두 자료에서 같은 점 하나와 다른 점 하나를 찾아볼까요?",
                    "feedback": "f", "evidence_refs": []}
        coach_call, body = self.open_and_ask(coaching)
        objective = coach_call.call_args.kwargs["objective"]
        self.assertEqual(objective, {"objective": PROFILE["objective"], "support": "stepwise"})
        with SessionLocal() as db:
            row = db.get(SessionQuestion, body["id"])
            stored = json.loads(row.latest_coaching_json)
            first = json.loads(db.get(Question, row.question_id).feedback_json)
        for log in (stored, first):
            self.assertEqual(log["objective_profile"], {"id": approved["id"], "version": 1})
            self.assertEqual(log["goal_relevance"], "direct")
        self.assertNotIn("goal_relevance", body["coaching"])
        self.assertNotIn("objective_profile", body["coaching"])

    def test_class_without_profile_keeps_the_default_coaching_call(self):
        coach_call, _ = self.open_and_ask({"mode": "MODEL_VALIDATED", "question_level": "apply",
                                           "follow_up_question": "어떤 사례에 적용할 수 있을까요?", "evidence_refs": []})
        self.assertNotIn("objective", coach_call.call_args.kwargs)


if __name__ == "__main__":
    unittest.main()
