"""Rebuild stage 2: the category judgment decides the level of every turn.

The model is never called here: `judge_question` is replaced by a counting stand-in, so what is checked is
the flow around it (record lookup before any call, nothing stored when judging fails, the level from the
tier, the turns list, guest and no-model classes) and not the model's accuracy.
"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TEMP = tempfile.TemporaryDirectory(prefix="learningx-judgment-")
os.environ.setdefault("DATABASE_URL", "sqlite:///" + str(Path(TEMP.name) / "test.sqlite3"))
os.environ.setdefault("NIT_JWT_SECRET", "test-only-signing-key-12345678901234567890")
os.environ.setdefault("NIT_STORAGE_DIR", str(Path(TEMP.name) / "private"))

from fastapi.testclient import TestClient

from learningx import classroom, judgments
from learningx import engine_adapter as nit
from learningx.api import app
from learningx.classroom import SessionQuestion
from learningx.security import issue_token
from learningx.storage import Course, Material, Member, SessionLocal, User, uid
try:
    from judge_stub import REAL_JUDGE_QUESTION  # the real function; the stub module replaces it by an offline default
except ImportError:  # run as tests.test_x (CI)
    from tests.judge_stub import REAL_JUDGE_QUESTION
from nit_engine.runtime import categories, judge as judge_module

SECRET = "비밀스러운학생문장"


def decision(code):
    c = categories.CATEGORIES[code]
    return {"category": code, "tier": c.level, "advance": c.advances, "reason": c.reason, "meters": c.meters}


class Judge:
    """A stand-in for nit.judge_question that answers from a script and remembers every call."""

    def __init__(self, *codes):
        self.codes = list(codes)
        self.calls = []

    def __call__(self, question, history=(), quote=None, *, gateway=None):
        self.calls.append({"question": question, "history": list(history), "quote": quote})
        code = self.codes.pop(0) if len(self.codes) > 1 else self.codes[0]
        if code is None:
            raise nit.JudgeUnavailable("judge_format_error", attempts=2, elapsed_ms=5)
        return decision(code), {"ms": 7, "calls": 1}


def validated():
    return {"mode": "MODEL_VALIDATED", "question_level": "analyze", "feedback": "좋아요.",
            "follow_up_question": "어떤 근거가 있을까요?", "evidence_refs": [{"id": "p1:b1", "page": 1}]}


class JudgmentSwitchTests(unittest.TestCase):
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
            faculty = User(email=f"jdg-{uid()}@test.local", role="faculty")
            db.add(faculty)
            db.flush()
            course = Course(title="판정 전환", policy="PERMITTED", teacher_approved=True, created_by=faculty.id)
            db.add(course)
            db.flush()
            db.add(Member(course_id=course.id, user_id=faculty.id, role="faculty"))
            material = Material(course_id=course.id, filename="lesson.pdf", sha256="e" * 64,
                                out_dir=str(folder), ingested_by=faculty.id)
            db.add(material)
            db.commit()
            course_id, material_id = course.id, material.id
        self.faculty = issue_token(faculty.id)
        with patch.object(nit, "verified_count", return_value=1):
            opened = self.req("POST", f"/v1/courses/{course_id}/sessions", self.faculty,
                              json={"material_id": material_id}).json()
        self.session_id, self.code = opened["id"], opened["join_code"]
        self.req("PUT", f"/v1/sessions/{self.session_id}/chat", self.faculty, json={"open": True})
        self.student = self.req("POST", "/v1/join", json={"code": self.code}).json()["access_token"]

    def req(self, method, path, token=None, **kw):
        headers = {"Authorization": "Bearer " + token} if token else {}
        return self.client.request(method, path, headers=headers, **kw)

    def ask(self, judge, text, token=None, **extra):
        with patch.object(nit, "model_gateway", return_value=object()), \
                patch.object(nit, "coach_question", return_value=validated()), \
                patch.object(nit, "judge_question", judge):
            return self.req("POST", f"/v1/sessions/{self.session_id}/questions", token or self.student,
                            json={"question": text, **extra})

    def revise(self, judge, row_id, text, token=None):
        with patch.object(nit, "model_gateway", return_value=object()), \
                patch.object(nit, "coach_question", return_value=validated()), \
                patch.object(nit, "judge_question", judge):
            return self.req("POST", f"/v1/session-questions/{row_id}/revisions", token or self.student, json={"text": text})

    def stored(self, row_id):
        with SessionLocal() as db:
            row = db.get(SessionQuestion, row_id)
            return row.level, row.first_level, json.loads(row.latest_coaching_json)

    def judgment_records(self):
        with SessionLocal() as db:
            return db.query(judgments.RootJudgment).filter_by(kind=judgments.JUDGMENT).count()

    # ---- the level comes from the category's tier

    def test_the_level_is_the_tier_of_the_category(self):
        for code, tier in [("feature_specification", "shallow"), ("comparison", "mid"), ("judgmental", "deep")]:
            with self.subTest(code=code):
                judge = Judge(code)
                body = self.ask(judge, f"{code} 질문이에요 {uid()[:6]}?").json()
                level, first, coaching = self.stored(body["id"])
                self.assertEqual((level, first), (tier, tier))
                self.assertEqual(coaching["judgment"], decision(code))
                self.assertEqual(coaching["turns"], [{"category": code, "advanced": True}])

    def test_a_remark_that_is_not_a_question_is_unassessed_and_does_not_advance(self):
        body = self.ask(Judge("assertion"), "저는 삼투가 에너지 이동이라고 생각해요").json()
        level, first, coaching = self.stored(body["id"])
        self.assertEqual((level, first), ("unassessed", "unassessed"))
        self.assertEqual(coaching["judgment"], {"category": "assertion", "tier": "unassessed", "advance": False,
                                                 "reason": "statement", "meters": 0})
        self.assertEqual(coaching["turns"], [{"category": "assertion", "advanced": False}])

    def test_the_old_coaching_level_no_longer_decides(self):
        """The stubbed old coaching says analyze (mid); the judgment says shallow, and shallow is stored."""
        body = self.ask(Judge("definition"), "삼투가 뭐예요?").json()
        self.assertEqual(self.stored(body["id"])[0], "shallow")

    # ---- the record: looked up first, holds values only

    def test_an_identical_question_is_answered_from_the_record_without_a_model_call(self):
        first = Judge("causal_antecedent")
        self.ask(first, "소금물은 왜 더 늦게 어나요?")
        self.assertEqual(len(first.calls), 1)
        second = Judge("judgmental")  # would disagree, if it were asked
        other = self.req("POST", "/v1/join", json={"code": self.code}).json()["access_token"]
        body = self.ask(second, "소금물은 왜 더 늦게 어나요?", token=other).json()
        self.assertEqual(second.calls, [], "the recorded judgment is used and the model is not called")
        self.assertEqual(self.stored(body["id"])[2]["judgment"]["category"], "causal_antecedent")
        self.assertEqual(self.stored(body["id"])[2]["judge_source"], "ledger")

    def test_the_record_holds_only_judgment_values(self):
        text = f"기록 모양 확인 {uid()[:8]}?"
        self.ask(Judge("example"), text)
        with SessionLocal() as db:
            rows = db.query(judgments.RootJudgment).filter_by(kind=judgments.JUDGMENT).all()
            mine = [json.loads(r.decision_json) for r in rows]
        self.assertTrue(mine)
        for value in mine:
            self.assertEqual(sorted(value), sorted(judgments.JUDGMENT_FIELDS))
        self.assertTrue(all(r.policy_version == judgments.judgment_policy() for r in rows))

    def test_the_policy_version_names_the_table_the_prompt_and_its_fingerprint(self):
        policy = judgments.judgment_policy()
        self.assertTrue(policy.startswith(categories.JUDGE_POLICY_VERSION + "+" + judge_module.JUDGE_PROMPT_VERSION + "+"))
        nit.judge_policy_version()  # puts the engine on sys.path; the adapter reads its own copy of the module
        import importlib
        engine_judge = importlib.import_module("runtime.judge")
        with patch.object(engine_judge, "_TAIL", engine_judge._TAIL + " 한 줄 더"):
            self.assertNotEqual(judgments.judgment_policy(), policy, "an edited prompt starts a new ledger")
        key_a = judgments.key_for(judgments.JUDGMENT, policy, {}, "삼투가 뭐예요?")
        key_b = judgments.key_for(judgments.JUDGMENT, policy + "x", {}, "삼투가 뭐예요?")
        self.assertNotEqual(key_a, key_b, "old and new policy versions never share a record")
        self.assertEqual(key_a, judgments.key_for(judgments.JUDGMENT, policy, {}, "삼투가  뭐예요 ?"),
                         "spacing and trailing marks do not change the key")

    def test_another_lesson_is_judged_afresh(self):
        text = f"같은 말이어도 다른 교안이면 {uid()[:6]}?"
        self.ask(Judge("definition"), text)
        self.setUp()  # a new class on a new material
        second = Judge("judgmental")
        body = self.ask(second, text).json()
        self.assertEqual(len(second.calls), 1)
        self.assertEqual(self.stored(body["id"])[0], "deep")

    def test_the_picked_passage_and_the_conversation_are_part_of_the_context(self):
        base = Judge("verification")
        text = f"이 문장이 맞나요 {uid()[:6]}?"
        self.ask(base, text)
        anchored = Judge("verification")
        other = self.req("POST", "/v1/join", json={"code": self.code}).json()["access_token"]
        self.ask(anchored, text, token=other, slide_page=1, anchor={"x": 0.1, "y": 0.1, "quote": "고른 교안 문구",
                                                                     "rects": []})
        self.assertEqual(len(anchored.calls), 1, "the same words after a different picked passage is judged again")
        self.assertEqual(anchored.calls[0]["quote"], "고른 교안 문구")

    # ---- failures

    def test_a_remark_that_cannot_be_judged_stores_nothing_and_asks_again(self):
        before = self.judgment_records()
        with self.assertLogs("learningx.classroom", level="WARNING") as logs:
            r = self.ask(Judge(None), f"{SECRET} 라는 말은 무슨 뜻인가요?")
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json()["detail"], classroom.JUDGE_FAILED_MESSAGE)
        self.assertEqual(self.judgment_records(), before, "a failure is never recorded")
        with SessionLocal() as db:
            self.assertEqual(db.query(SessionQuestion).filter_by(session_id=self.session_id).count(), 0,
                             "no question row is left behind")
        text = "\n".join(logs.output)
        self.assertIn("judge_format_error", text)
        self.assertNotIn(SECRET, text, "logs carry codes, never the student's words")
        # The next attempt is judged afresh and can succeed.
        ok = self.ask(Judge("definition"), f"{SECRET} 라는 말은 무슨 뜻인가요?")
        self.assertEqual(ok.status_code, 201, ok.text)

    def test_no_old_coaching_call_is_made_when_the_judgment_fails(self):
        calls = []
        with patch.object(nit, "model_gateway", return_value=object()), \
                patch.object(nit, "coach_question", side_effect=lambda *a, **k: calls.append(1) or validated()), \
                patch.object(nit, "judge_question", Judge(None)):
            r = self.req("POST", f"/v1/sessions/{self.session_id}/questions", self.student, json={"question": "무슨 뜻인가요?"})
        self.assertEqual((r.status_code, calls), (503, []))

    def test_a_failed_revision_keeps_the_row_as_it_was(self):
        body = self.ask(Judge("definition"), f"처음 질문 {uid()[:6]}?").json()
        before = self.stored(body["id"])
        r = self.revise(Judge(None), body["id"], "다시 쓴 질문은 무슨 뜻일까요?")
        self.assertEqual(r.status_code, 503)
        self.assertEqual(self.stored(body["id"]), before)

    def test_without_a_model_the_judgment_is_held_and_nothing_is_recorded(self):
        judge = Judge("definition")
        before = self.judgment_records()
        with patch.object(nit, "model_gateway", return_value=None), \
                patch.object(nit, "coach_question", return_value={"mode": "DETERMINISTIC_FALLBACK", "question_level": "analyze",
                                                                   "follow_up_question": "근거는요?", "evidence_refs": []}), \
                patch.object(nit, "judge_question", judge):
            r = self.req("POST", f"/v1/sessions/{self.session_id}/questions", self.student, json={"question": "무슨 뜻인가요?"})
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(judge.calls, [])
        self.assertEqual(self.judgment_records(), before)
        level, first, coaching = self.stored(r.json()["id"])
        self.assertEqual((level, first), ("unassessed", "unassessed"))
        self.assertIsNone(coaching["judgment"])
        self.assertNotIn("turns", coaching)

    # ---- revisions

    def test_a_revision_adds_a_turn_and_judges_with_the_earlier_turns(self):
        body = self.ask(Judge("definition"), f"삼투가 뭐예요 {uid()[:6]}?").json()
        judge = Judge("causal_antecedent")
        r = self.revise(judge, body["id"], "그럼 왜 물이 이동하나요?")
        self.assertEqual(r.status_code, 201, r.text)
        level, first, coaching = self.stored(body["id"])
        self.assertEqual((level, first), ("mid", "shallow"))
        self.assertEqual([t["category"] for t in coaching["turns"]], ["definition", "causal_antecedent"])
        history = judge.calls[0]["history"]
        self.assertTrue(history and history[0][0] in ("학생", "코치"), "earlier turns reach the judgment as (speaker, text)")

    def test_the_first_remark_that_is_a_question_sets_the_starting_level(self):
        body = self.ask(Judge("request"), f"설명 좀 해 주세요 {uid()[:6]}").json()
        self.assertEqual(self.stored(body["id"])[:2], ("unassessed", "unassessed"))
        self.revise(Judge("interpretation"), body["id"], "이 결과는 무슨 의미로 읽어야 하나요?")
        self.assertEqual(self.stored(body["id"])[:2], ("deep", "deep"))
        self.revise(Judge("definition"), body["id"], "그래서 삼투가 정확히 뭐죠?")
        self.assertEqual(self.stored(body["id"])[:2], ("shallow", "deep"), "later turns never rewrite the starting level")


    # ---- a message that answers the coach's question carries the earlier conversation (server records only)

    def coached(self, token=None, **kw):
        calls = []

        def coach(*args, **options):
            calls.append(options)
            return {**validated(), "follow_up_question": "그렇다면 어떤 경우에 달라질까요?"}
        return calls, coach

    def ask_following(self, judge, text, follows=None, token=None, extra=None):
        calls, coach = self.coached()
        with patch.object(nit, "model_gateway", return_value=object()), \
                patch.object(nit, "coach_question", coach), patch.object(nit, "judge_question", judge):
            r = self.req("POST", f"/v1/sessions/{self.session_id}/questions", token or self.student,
                         json={"question": text, **({"follows": follows} if follows else {}), **(extra or {})})
        return r, calls

    def test_a_reply_to_the_coach_is_coached_with_the_earlier_conversation(self):
        first, _ = self.ask_following(Judge("causal_antecedent"), f"삼투는 왜 일어나나요 {uid()[:6]}?")
        self.assertEqual(first.status_code, 201, first.text)
        judge = Judge("comparison")
        second, calls = self.ask_following(judge, "농도가 같을 때는 달라지지 않을까요?", follows=first.json()["id"])
        self.assertEqual(second.status_code, 201, second.text)
        history = calls[0]["history"]
        self.assertTrue(history["first_question"].startswith("삼투는 왜 일어나나요"))
        self.assertEqual(history["turns"][0]["student"], history["first_question"])
        self.assertEqual(history["turns"][0]["coach"], "그렇다면 어떤 경우에 달라질까요?", "the coach's own question is read from the record")
        self.assertEqual(history["turn"], 2)
        self.assertIn(("코치", "그렇다면 어떤 경우에 달라질까요?"), judge.calls[0]["history"])
        self.assertNotEqual(second.json()["id"], first.json()["id"], "the reply is still a question of its own")

    def test_a_short_answer_is_coached_as_part_of_the_conversation_and_stays_on_the_thread(self):
        first, _ = self.ask_following(Judge("causal_antecedent"), f"삼투는 왜 일어나나요 {uid()[:6]}?")
        short, calls = self.ask_following(Judge("assertion"), "네, 그런 것 같아요", follows=first.json()["id"])
        self.assertEqual(short.status_code, 201, short.text)
        self.assertTrue(short.json()["starter"], "a bare answer is coached, not rejected, and kept off the board")
        self.assertEqual(calls[0]["history"]["turns"][0]["coach"], "그렇다면 어떤 경우에 달라질까요?")
        # the next message rewrites that reply and still sees the whole conversation, not only its own turns
        judge = Judge("causal_antecedent")
        calls2, coach = self.coached()
        with patch.object(nit, "model_gateway", return_value=object()), \
                patch.object(nit, "coach_question", coach), patch.object(nit, "judge_question", judge):
            r = self.req("POST", f"/v1/session-questions/{short.json()['id']}/revisions", self.student,
                         json={"text": "농도 차가 없으면 물이 움직일 이유가 없어서 그런 것 같아요. 그럴까요?"})
        self.assertEqual(r.status_code, 201, r.text)
        turns = calls2[0]["history"]["turns"]
        self.assertEqual([t["student"] for t in turns][:2], [turns[0]["student"], "네, 그런 것 같아요"])
        self.assertTrue(turns[0]["student"].startswith("삼투는 왜 일어나나요"))
        self.assertEqual(calls2[0]["history"]["turn"], 3)

    def test_without_follows_a_new_question_starts_from_nothing(self):
        _, calls = self.ask_following(Judge("comparison"), f"전혀 다른 질문이에요 {uid()[:6]}?")
        self.assertNotIn("history", calls[0])

    def test_another_students_question_cannot_be_followed(self):
        first, _ = self.ask_following(Judge("comparison"), f"내 질문이에요 {uid()[:6]}?")
        other = self.req("POST", "/v1/join", json={"code": self.code}).json()["access_token"]
        _, calls = self.ask_following(Judge("comparison"), f"남의 대화를 엿보려는 질문이에요 {uid()[:6]}?",
                                      follows=first.json()["id"], token=other)
        self.assertNotIn("history", calls[0], "only the student's own earlier question counts")

    def test_the_student_response_never_shows_the_link(self):
        first, _ = self.ask_following(Judge("comparison"), f"먼저 한 질문이에요 {uid()[:6]}?")
        second, _ = self.ask_following(Judge("comparison"), "이어서 묻는 질문이에요?", follows=first.json()["id"])
        self.assertNotIn("thread_of", json.dumps(second.json()))


class LevelFromCoachingTests(unittest.TestCase):
    def test_a_judged_turn_reads_its_tier(self):
        for tier in ("shallow", "mid", "deep", "unassessed"):
            self.assertEqual(classroom._level({"mode": "MODEL_VALIDATED", "question_level": "evaluate",
                                               "judgment": {"tier": tier}}), tier)

    def test_a_held_judgment_is_unassessed_whatever_the_old_coaching_says(self):
        self.assertEqual(classroom._level({"mode": "MODEL_VALIDATED", "question_level": "evaluate", "judgment": None}),
                         "unassessed")

    def test_an_unknown_tier_is_unassessed(self):
        self.assertEqual(classroom._level({"judgment": {"tier": "legend"}}), "unassessed")

    def test_a_row_stored_before_the_switch_still_reads_the_old_way(self):
        self.assertEqual(classroom._level({"mode": "MODEL_VALIDATED", "question_level": "evaluate"}), "deep")
        self.assertEqual(classroom._level({"mode": "DETERMINISTIC_FALLBACK", "question_level": "evaluate"}), "unassessed")

    def test_the_judge_history_is_built_from_the_servers_own_turns(self):
        self.assertEqual(classroom._judge_history(None), [])
        self.assertEqual(classroom._judge_history({"turns": [{"student": "가", "coach": "나"}, {"student": "다"}]}),
                         [("학생", "가"), ("코치", "나"), ("학생", "다")])
        self.assertEqual(classroom._judge_history({"previous_question": "가", "previous_follow_up": "나"}),
                         [("학생", "가"), ("코치", "나")])


class AdapterTests(unittest.TestCase):
    def test_level_rubric_points_to_the_category_normalizer(self):
        version, normalize = nit.level_rubric()
        self.assertEqual(version, categories.JUDGE_POLICY_VERSION)
        self.assertEqual(normalize("삼투가  뭐예요 ?"), categories.normalize("삼투가 뭐예요?"))

    def test_judge_question_returns_the_decision_and_what_the_call_cost(self):
        class Gateway:
            def generate(self, system, user):
                class R:
                    text = '{"category": "comparison", "level": "deep"}'
                return R()
        decided, seen = REAL_JUDGE_QUESTION("둘은 뭐가 달라요?", gateway=Gateway())
        self.assertEqual(decided, decision("comparison"), "the model's own level claim is ignored")
        self.assertEqual(seen["calls"], 1)

    def test_a_judgment_that_fails_raises_a_code_without_the_students_words(self):
        class Gateway:
            def generate(self, system, user):
                class R:
                    text = "not json"
                return R()
        with self.assertRaises(nit.JudgeUnavailable) as caught:
            REAL_JUDGE_QUESTION(SECRET, gateway=Gateway())
        self.assertEqual((caught.exception.code, caught.exception.attempts), ("judge_format_error", 2))
        self.assertNotIn(SECRET, repr(caught.exception) + str(caught.exception))

    def test_an_unconfigured_model_raises_a_code_too(self):
        with patch.dict(os.environ, {"NIT_LLM_BASE_URL": "", "NIT_LLM_API_KEY": "", "NIT_LLM_MODEL": ""}):
            with self.assertRaises(nit.JudgeUnavailable) as caught:
                REAL_JUDGE_QUESTION("무슨 뜻이에요?")
        self.assertEqual(caught.exception.code, "judge_model_error")


if __name__ == "__main__":
    unittest.main()
