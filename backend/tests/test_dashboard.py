"""Dashboards on the v3 question judgment (20 categories, distance m, reason codes).

The category judgment (rebuild stage 2) writes each turn's category into the stored turn log. These tests
feed it through a stand-in judgment (`judged_as`) and check what the student and faculty dashboards build
from that log.
"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TEMP = tempfile.TemporaryDirectory(prefix="learningx-dashboard-")
os.environ.setdefault("DATABASE_URL", "sqlite:///" + str(Path(TEMP.name) / "test.sqlite3"))
os.environ.setdefault("NIT_JWT_SECRET", "test-only-signing-key-12345678901234567890")
os.environ.setdefault("NIT_STORAGE_DIR", str(Path(TEMP.name) / "private"))

from fastapi.testclient import TestClient

from learningx import engine_adapter as nit
from learningx import question_categories as qc
from learningx import classroom
from learningx.api import app
from learningx.classroom import SessionQuestion
from learningx.security import issue_token
from learningx.storage import Course, Material, Member, SessionLocal, User, uid
try:
    from judge_stub import judged_as
except ImportError:  # run as tests.test_x (CI)
    from tests.judge_stub import judged_as
from nit_engine.runtime import categories as engine_categories

FIXTURE = Path(__file__).parent / "fixtures" / "question_category_eval.jsonl"
TIER = {"얕음": "shallow", "중간": "mid", "깊음": "deep", "없음": None}


def coached(follow_up="그럼 그 이유는 무엇일까요?"):
    # The coach's own answer; the category comes from the judgment, not from here.
    return {"mode": "MODEL_VALIDATED", "question_level": "analyze",
            "follow_up_question": follow_up, "evidence_refs": [{"id": "p1:b1", "page": 1}]}


class CategoryTableTests(unittest.TestCase):
    def test_twenty_categories_sixteen_questions(self):
        self.assertEqual(len(qc.CATEGORIES), 20)
        self.assertEqual(len(qc.QUESTION_CATEGORIES), 16)
        self.assertEqual([qc.level_of(c) for c in qc.QUESTION_CATEGORIES].count("shallow"), 6)
        self.assertEqual([qc.level_of(c) for c in qc.QUESTION_CATEGORIES].count("mid"), 4)
        self.assertEqual([qc.level_of(c) for c in qc.QUESTION_CATEGORIES].count("deep"), 6)

    def test_matches_the_answer_key_when_present(self):
        if not FIXTURE.exists():
            self.skipTest("evaluation set (PR #130) not merged yet")
        for line in FIXTURE.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            self.assertEqual(qc.label_of(row["category"]), row["category_ko"], row["id"])
            self.assertEqual(qc.level_of(row["category"]), TIER[row["tier"]], row["id"])

    def test_non_questions_do_not_move_and_keep_the_old_column_value(self):
        for category, reason in [("assertion", "statement"), ("request", "request"),
                                 ("lack_of_understanding", "understanding_gap"), ("off_topic", "off_topic"),
                                 (None, "unjudged"), ("made_up", "unjudged")]:
            turn = qc.judge_turn(category)
            self.assertEqual((turn["advanced"], turn["gain_m"], turn["reason_code"]), (False, 0, reason))
            self.assertEqual(qc.stored_level(category), "unassessed")
        self.assertEqual(qc.stored_level("judgmental"), "deep")

    def test_tenth_question_arrives_and_non_questions_are_not_counted(self):
        ride = qc.walk(["definition", "request", *["comparison"] * 8, "assertion", "judgmental", "example"])
        self.assertTrue(ride["arrived"])
        self.assertEqual(ride["arrived_at_turn"], 12)
        self.assertEqual(ride["questions"], 10)
        self.assertEqual(ride["distance_m"], 100 + 8 * 200 + 300)
        self.assertEqual(ride["turns"][-1]["gain_m"], 0, "nothing is added after arrival")
        self.assertEqual(ride["longest_no_advance"], 1)

    def test_every_category_has_a_basis(self):
        for code in qc.CATEGORIES:
            b = qc.basis(code)
            self.assertTrue(b["did"] and b["why"] and b["label"], code)
        self.assertEqual(qc.basis(None)["label"], None)

    def test_level_guide_is_one_short_line_each(self):
        guide = qc.level_guide()
        inside = [c["code"] for level in guide["levels"] for c in level["categories"]]
        outside = [c["code"] for c in guide["outside"]["categories"]]
        self.assertEqual(sorted(inside + outside), sorted(qc.CATEGORIES))
        tips = [l["tip"] for l in guide["levels"]] + [c["tip"] for l in guide["levels"] for c in l["categories"]]
        tips += [c["tip"] for c in guide["outside"]["categories"]]
        self.assertTrue(all(tip and len(tip) <= 30 and "\n" not in tip for tip in tips))

    def test_the_dashboards_table_is_the_judgments_table(self):
        """Two copies of one table: codes, order, levels, distances and no-advance reasons must not drift."""
        engine = engine_categories.CATEGORIES
        self.assertEqual(list(qc.CATEGORIES), list(engine))
        for code, (_, level) in qc.CATEGORIES.items():
            tier = engine[code].level
            self.assertEqual(qc.stored_level(code), tier, code)
            self.assertEqual(qc.judge_turn(code)["advanced"], engine[code].advances, code)
            self.assertEqual(qc.judge_turn(code)["gain_m"], engine[code].meters, code)
            self.assertEqual(qc.REASON_OF.get(code), engine[code].reason, code)
        self.assertEqual(qc.STRIDE_M, {k: v for k, v in engine_categories.METERS.items() if v})
        self.assertEqual(qc.UNASSESSED, "unassessed")


class DashboardApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)

    def setUp(self):
        self.enterContext(patch.object(classroom, "SEND_ONE_DEEP", False))  # these tests seed many sent questions
        folder = Path(TEMP.name) / ("lesson-" + uid())
        folder.mkdir(parents=True)
        (folder / "document.json").write_text(json.dumps({"pages": [{"page": 1, "blocks": []}]}))
        with SessionLocal() as db:
            faculty = User(email=f"dash-{uid()}@test.local", role="faculty")
            db.add(faculty)
            db.flush()
            course = Course(title="대시보드", policy="PERMITTED", teacher_approved=True, created_by=faculty.id)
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
            opened = self.req("POST", f"/v1/courses/{course_id}/sessions", self.faculty,
                              json={"material_id": material_id}).json()
        self.session_id = opened["id"]
        self.code = opened["join_code"]
        self.req("PUT", f"/v1/sessions/{self.session_id}/chat", self.faculty, json={"open": True})

    def req(self, method, path, token=None, **kw):
        headers = {"Authorization": "Bearer " + token} if token else {}
        return self.client.request(method, path, headers=headers, **kw)

    def student(self):
        return self.req("POST", "/v1/join", json={"code": self.code}).json()["access_token"]

    def converse(self, student, turns):
        """turns: [(text, category)], first one asks, the rest revise the same question."""
        (text, category), *rest = turns
        with judged_as(category), patch.object(nit, "coach_question", return_value=coached()):
            asked = self.req("POST", f"/v1/sessions/{self.session_id}/questions", student, json={"question": text})
        self.assertEqual(asked.status_code, 201, asked.text)
        row_id = asked.json()["id"]
        for text, category in rest:
            with judged_as(category), patch.object(nit, "coach_question", return_value=coached()):
                revised = self.req("POST", f"/v1/session-questions/{row_id}/revisions", student, json={"text": text})
            self.assertEqual(revised.status_code, 201, revised.text)
        return row_id

    def submit(self, student, row_id):
        done = self.req("POST", f"/v1/session-questions/{row_id}/submit", student)
        self.assertEqual(done.status_code, 200, done.text)

    def test_student_dashboard_after_submit(self):
        student = self.student()
        row_id = self.converse(student, [
            ("광합성이 무슨 뜻인가요?", "definition"),
            ("저는 빛이 세면 광합성이 계속 빨라진다고 생각해요", "assertion"),
            ("빛이 세지면 광합성 속도는 왜 어느 순간 더 이상 빨라지지 않나요?", "causal_antecedent"),
            ("빛이 강하면 계속 빨라질 줄 알았는데 왜 일정해지는 건가요?", "expectational"),
        ])
        early = self.req("GET", f"/v1/session-questions/{row_id}/dashboard", student)
        self.assertEqual(early.status_code, 409, "the dashboard opens only after the final question is submitted")
        self.submit(student, row_id)

        body = self.req("GET", f"/v1/session-questions/{row_id}/dashboard", student).json()
        self.assertFalse(body["legacy"])
        self.assertEqual(body["growth"]["first"], "광합성이 무슨 뜻인가요?")
        self.assertEqual(body["growth"]["change"], "deeper")
        self.assertEqual([t["gain_m"] for t in body["journey"]], [100, 0, 200, 300])
        self.assertEqual(body["journey"][1]["notice"], qc.NO_ADVANCE_NOTICE)
        self.assertEqual(body["journey"][1]["reason_code"], "statement")
        self.assertEqual(body["journey"][0]["coach"], "그럼 그 이유는 무엇일까요?")
        self.assertEqual(body["arrival"], {"arrived": False, "questions": 3, "goal": 10, "distance_m": 600,
                                           "arrived_at_turn": None})
        self.assertEqual([h["criterion"] for h in body["highlights"]],
                         ["grew", "beyond_understanding", "own_thinking"])
        self.assertTrue(all(len(h["quote"]) <= 40 for h in body["highlights"]))
        quotes = [h["quote"] for h in body["highlights"]]
        self.assertEqual(len(set(quotes)), 3, "each criterion quotes a different turn")
        self.assertTrue(quotes[2].startswith("저는 빛이 세면"), "own thinking quotes the student's own view")
        # Each turn says why it moved or not, matching a chip of the level guide.
        self.assertEqual([t["basis"]["label"] for t in body["journey"]], ["정의", "진술", "원인", "기대 불일치"])
        self.assertEqual(body["journey"][2]["basis"]["did"], "이유를 물었어요")
        self.assertEqual(body["journey"][2]["basis"]["why"], qc.CATEGORY_TIP["causal_antecedent"])
        self.assertEqual(body["journey"][1]["basis"]["level"], None)
        chips = {c["label"] for l in body["guide"]["levels"] for c in l["categories"]}
        chips |= {c["label"] for c in body["guide"]["outside"]["categories"]}
        self.assertTrue({t["basis"]["label"] for t in body["journey"]} <= chips)
        self.assertNotIn("causal_antecedent", json.dumps(body["journey"]), "codes stay internal; labels are shown")
        self.assertEqual(len(body["guide"]["levels"]), 3, "the level guide comes with the dashboard")
        # The riding picture: deeper questions draw longer segments; a statement is a stop.
        stops = body["ride"]["stops"]
        self.assertEqual([(s["from"], s["to"]) for s in stops],
                         [(0, 0.1667), (0.1667, 0.1667), (0.1667, 0.5), (0.5, 1.0)])
        self.assertEqual([s["advanced"] for s in stops], [True, False, True, True])
        self.assertEqual(stops[3]["label"], "기대 불일치")

        mine = self.req("GET", f"/v1/sessions/{self.session_id}/dashboard/me", student).json()
        self.assertEqual(len(mine["items"]), 1)
        self.assertEqual(mine["items"][0]["arrival"]["distance_m"], 600)

    def close_class(self):
        done = self.req("PUT", f"/v1/sessions/{self.session_id}/state", self.faculty, json={"status": "CLOSED"})
        self.assertEqual(done.status_code, 200, done.text)

    def test_a_class_that_ends_midway_keeps_every_students_dashboard(self):
        sent, unsent = self.student(), self.student()
        sent_id = self.converse(sent, [("광합성이 무슨 뜻인가요?", "definition"),
                                       ("광합성과 호흡은 무엇이 다른가요?", "comparison")])
        self.submit(sent, sent_id)
        unsent_id = self.converse(unsent, [("광합성이 무슨 뜻인가요?", "definition"),
                                           ("빛이 세지면 광합성 속도는 왜 더 이상 빨라지지 않나요?", "causal_antecedent")])
        self.assertEqual(self.req("GET", f"/v1/session-questions/{unsent_id}/dashboard", unsent).status_code, 409,
                         "while the class is open, only a sent question has a dashboard")
        self.assertEqual(self.req("GET", f"/v1/sessions/{self.session_id}/dashboard/me", unsent).json()["items"], [])

        self.close_class()

        # Sending is over, but the journey the student already made is theirs to see.
        late = self.req("POST", f"/v1/session-questions/{unsent_id}/submit", unsent)
        self.assertEqual(late.status_code, 423)
        body = self.req("GET", f"/v1/session-questions/{unsent_id}/dashboard", unsent).json()
        self.assertFalse(body["submitted"])
        self.assertIsNone(body["submitted_at"])
        self.assertEqual([t["gain_m"] for t in body["journey"]], [100, 200])
        self.assertEqual(body["growth"]["change"], "deeper")
        mine = self.req("GET", f"/v1/sessions/{self.session_id}/dashboard/me", unsent).json()
        self.assertEqual([(i["id"], i["submitted"]) for i in mine["items"]], [(unsent_id, False)])
        self.assertEqual(mine["items"][0]["arrival"]["distance_m"], 300)
        # A question sent before the class ended is unchanged.
        done = self.req("GET", f"/v1/session-questions/{sent_id}/dashboard", sent).json()
        self.assertTrue(done["submitted"])
        self.assertEqual(done["arrival"]["distance_m"], 300)
        # Nobody else's.
        self.assertEqual(self.req("GET", f"/v1/session-questions/{unsent_id}/dashboard", sent).status_code, 404)

        faculty = self.req("GET", f"/v1/sessions/{self.session_id}/dashboard", self.faculty)
        self.assertEqual(faculty.status_code, 200)
        counts = faculty.json()
        self.assertEqual(counts["session"]["status"], "CLOSED")
        self.assertEqual((counts["questions"]["submitted"], counts["questions"]["unsent"]), (1, 1))
        self.assertEqual(counts["turns"]["total"], 4, "every coached turn counts, sent or not")
        self.assertNotIn("광합성", json.dumps(counts, ensure_ascii=False))

    def test_overview_walks_every_question_as_one_ride(self):
        student = self.student()
        first = self.converse(student, [("광합성이 무슨 뜻인가요?", "definition"),
                                        ("그냥 알려 주세요", "request")])
        second = self.converse(student, [("광합성과 호흡은 무엇이 다른가요?", "comparison"),
                                         ("이 그래프에서 무엇을 읽어야 하나요?", "interpretation")])
        self.submit(student, first)
        self.submit(student, second)
        other = self.student()
        self.submit(other, self.converse(other, [("엽록체는 어떤 역할을 하나요?", "goal_orientation")]))

        body = self.req("GET", f"/v1/sessions/{self.session_id}/dashboard/me/overview", student).json()
        self.assertEqual([g["id"] for g in body["groups"]], [first, second], "in the order they were asked")
        self.assertEqual(body["summary"], {"questions": 2, "turns": 4, "moved": 3, "arrived": False,
                                           "counted": 3, "goal": 10})
        self.assertEqual([t["turn"] for g in body["groups"] for t in g["turns"]], [1, 2, 3, 4],
                         "turn numbers run on across questions")
        self.assertEqual([t["gain_m"] for g in body["groups"] for t in g["turns"]], [100, 0, 200, 300])
        self.assertEqual(body["growth"]["first"], "광합성이 무슨 뜻인가요?")
        self.assertEqual(body["growth"]["final"], "이 그래프에서 무엇을 읽어야 하나요?")
        self.assertEqual(body["growth"]["change"], "deeper")
        self.assertEqual(body["groups"][1]["change"], "deeper")
        self.assertEqual(body["groups"][0]["moved"], 1)
        self.assertEqual(body["mix"]["levels"], {"shallow": 1, "mid": 1, "deep": 1, "none": 1})
        self.assertEqual({k["label"]: k["count"] for k in body["mix"]["kinds"]},
                         {"정의": 1, "요청": 1, "비교": 1, "해석": 1})
        self.assertEqual(sum(k["count"] for k in body["mix"]["kinds"]), 4)
        self.assertEqual([(s["turn"], s["advanced"]) for s in body["ride"]["stops"]],
                         [(1, True), (2, False), (3, True), (4, True)])
        self.assertEqual(body["ride"]["stops"][-1]["to"], 1.0)
        self.assertEqual(len(body["guide"]["levels"]), 3)
        self.assertNotIn("엽록체", json.dumps(body, ensure_ascii=False), "nothing of another student")
        self.assertNotIn("distance_m", json.dumps(body["summary"]))

    def test_overview_arrives_at_the_tenth_question_and_stops_counting(self):
        student = self.student()
        words = ["엽록체", "기공", "포도당", "산소", "이산화탄소", "햇빛", "뿌리", "줄기", "잎맥", "물", "엽록소", "세포벽"]
        for word in words:
            self.submit(student, self.converse(student, [(f"{word}은 무엇을 가리키는 말인가요?", "definition")]))
        body = self.req("GET", f"/v1/sessions/{self.session_id}/dashboard/me/overview", student).json()
        self.assertTrue(body["summary"]["arrived"])
        self.assertEqual((body["summary"]["counted"], body["summary"]["turns"]), (10, 12))
        self.assertEqual([g["turns"][0]["gain_m"] for g in body["groups"]][-3:], [100, 0, 0])
        self.assertEqual(body["ride"]["stops"][-1]["to"], 1.0)

    def test_overview_while_open_lists_sent_questions_only_and_after_close_all(self):
        student = self.student()
        sent = self.converse(student, [("광합성이 무슨 뜻인가요?", "definition")])
        self.submit(student, sent)
        unsent = self.converse(student, [("광합성과 호흡은 무엇이 다른가요?", "comparison")])
        url = f"/v1/sessions/{self.session_id}/dashboard/me/overview"
        body = self.req("GET", url, student).json()
        self.assertEqual([g["id"] for g in body["groups"]], [sent])
        self.close_class()
        body = self.req("GET", url, student).json()
        self.assertEqual([(g["id"], g["submitted"]) for g in body["groups"]], [(sent, True), (unsent, False)])
        self.assertEqual(body["session"]["status"], "CLOSED")
        self.assertEqual(body["summary"]["turns"], 2)

    def test_overview_with_nothing_yet_and_with_legacy_rows(self):
        student = self.student()
        url = f"/v1/sessions/{self.session_id}/dashboard/me/overview"
        empty = self.req("GET", url, student).json()
        self.assertEqual((empty["groups"], empty["growth"], empty["ride"], empty["highlights"]), ([], None, None, []))
        self.assertEqual(empty["summary"]["turns"], 0)
        old = {"mode": "MODEL_VALIDATED", "question_level": "analyze",
               "follow_up_question": "어떤 근거가 있을까요?", "evidence_refs": [{"id": "p1:b1", "page": 1}]}
        with patch.object(nit, "coach_question", return_value=old):
            legacy = self.req("POST", f"/v1/sessions/{self.session_id}/questions", student,
                              json={"question": "광합성과 호흡은 어떻게 다른가요?"}).json()["id"]
        self.submit(student, legacy)
        fresh = self.converse(student, [("광합성이 무슨 뜻인가요?", "definition")])
        self.submit(student, fresh)
        body = self.req("GET", url, student).json()
        self.assertEqual(body["legacy_rows"], 1)
        self.assertEqual([(g["id"], g["legacy"]) for g in body["groups"]], [(legacy, True), (fresh, False)])
        self.assertEqual(body["summary"]["turns"], 1, "legacy questions are never walked")
        self.assertEqual(body["groups"][0]["turns"][0]["text"], "광합성과 호흡은 어떻게 다른가요?")
        self.assertEqual(body["groups"][1]["turns"][0]["turn"], 1)

    def test_overview_is_the_students_own_and_needs_a_member_of_the_class(self):
        student = self.student()
        url = f"/v1/sessions/{self.session_id}/dashboard/me/overview"
        self.assertEqual(self.req("GET", url).status_code, 401)
        self.assertEqual(self.req("GET", url, issue_token(self._outsider())).status_code, 403)

    def test_no_praise_that_was_not_earned(self):
        student = self.student()
        row_id = self.converse(student, [("광합성의 정의가 뭐예요?", "definition"),
                                         ("광합성에 필요한 빛의 세기는 몇 정도인가요?", "quantification")])
        self.submit(student, row_id)
        body = self.req("GET", f"/v1/session-questions/{row_id}/dashboard", student).json()
        self.assertEqual(body["growth"]["change"], "same")
        self.assertEqual(body["highlights"], [], "nothing to praise: the screen hides the section")

    def test_depth_tag_follows_what_the_student_actually_did(self):
        student = self.student()
        once = self.converse(student, [("광합성이 무슨 뜻인가요?", "definition")])
        check = self.converse(student, [("엽록체가 뭐예요?", "definition"),
                                        ("엽록체의 크기는 어느 정도인가요?", "quantification")])
        kept = self.converse(student, [("빛이 강하면 광합성은 더 좋은지 따져 볼 수 있나요?", "judgmental"),
                                       ("그 판단 기준은 무엇으로 세워야 하나요?", "expectational")])
        for row in (once, check, kept):
            self.submit(student, row)
        body = self.req("GET", f"/v1/sessions/{self.session_id}/dashboard/me/overview", student).json()
        by_id = {g["id"]: g for g in body["groups"]}
        self.assertEqual((by_id[once]["change"], by_id[once]["change_label"]), ("single", None))
        self.assertEqual(by_id[check]["change_label"], "아직 확인하는 질문이에요")
        self.assertEqual(by_id[kept]["change_label"], "깊이를 지켰어요")
        self.assertNotIn("깊이를 지켰", json.dumps([by_id[once], by_id[check]], ensure_ascii=False))
        # the same words come back with the single question's own dashboard
        single = self.req("GET", f"/v1/session-questions/{check}/dashboard", student).json()
        self.assertEqual(single["growth"]["change_label"], "아직 확인하는 질문이에요")

    def test_overview_carries_the_students_own_insights(self):
        student = self.student()
        rows = [self.converse(student, [("광합성이 무슨 뜻인가요?", "definition")]),
                self.converse(student, [("엽록체가 뭐예요?", "definition"),
                                        ("엽록체와 미토콘드리아는 무엇이 다른가요?", "comparison"),
                                        ("저는 둘 다 에너지를 만든다고 생각해요", "assertion"),
                                        ("그런데 왜 에너지를 만드는 방식이 다른가요?", "causal_antecedent")]),
                self.converse(student, [("엽록소는 무슨 색인가요?", "verification")])]
        for row in rows:
            self.submit(student, row)
        body = self.req("GET", f"/v1/sessions/{self.session_id}/dashboard/me/overview", student).json()
        out = body["insights"]
        self.assertEqual(out["sample"], {"questions": 5, "turns": 6, "small": False})
        self.assertEqual(len(out["buildup"]["steps"]), 6)
        self.assertTrue(out["review"]["strengths"] and out["actions"])
        self.assertTrue(all(a["how"] for a in out["actions"]))
        # nothing about anyone else, and no other student's words
        other = self.student()
        empty = self.req("GET", f"/v1/sessions/{self.session_id}/dashboard/me/overview", other).json()
        self.assertIsNone(empty["insights"])

    def test_other_students_cannot_open_it_and_faculty_use_their_own(self):
        owner, other = self.student(), self.student()
        row_id = self.converse(owner, [("엽록체는 어떤 역할을 하나요?", "goal_orientation")])
        self.submit(owner, row_id)
        self.assertEqual(self.req("GET", f"/v1/session-questions/{row_id}/dashboard", other).status_code, 404)
        self.assertEqual(self.req("GET", f"/v1/sessions/{self.session_id}/dashboard", owner).status_code, 403)

    def test_rows_before_the_v3_judgment_are_legacy(self):
        student = self.student()
        old = {"mode": "MODEL_VALIDATED", "question_level": "analyze",
               "follow_up_question": "어떤 근거가 있을까요?", "evidence_refs": [{"id": "p1:b1", "page": 1}]}
        with patch.object(nit, "coach_question", return_value=old):
            row_id = self.req("POST", f"/v1/sessions/{self.session_id}/questions", student,
                              json={"question": "광합성과 호흡은 어떻게 다른가요?"}).json()["id"]
        self.submit(student, row_id)
        body = self.req("GET", f"/v1/session-questions/{row_id}/dashboard", student).json()
        self.assertTrue(body["legacy"])
        self.assertIsNone(body["arrival"])
        self.assertIsNone(body["ride"])
        self.assertIsNone(body["journey"][0]["gain_m"])
        faculty = self.req("GET", f"/v1/sessions/{self.session_id}/dashboard", self.faculty).json()
        self.assertEqual(faculty["legacy_rows"], 1)
        self.assertEqual(faculty["questions"]["submitted"], 0)

    def test_faculty_dashboard_counts_only(self):
        a, b = self.student(), self.student()
        first = self.converse(a, [("광합성이 무슨 뜻인가요?", "definition"),
                                  ("그냥 알려 주세요", "request"),
                                  ("광합성과 호흡은 무엇이 다른가요?", "comparison")])
        self.submit(a, first)
        second = self.converse(b, [("광합성은 왜 낮에만 일어나나요?", "causal_antecedent"),
                                   ("이 그래프에서 무엇을 읽어야 하나요?", "interpretation")])
        self.submit(b, second)
        self.converse(b, [("점심 뭐 드셨어요?", "off_topic")])  # asked, not submitted

        body = self.req("GET", f"/v1/sessions/{self.session_id}/dashboard", self.faculty).json()
        self.assertEqual(body["students"], {"joined": 2, "asked": 2, "submitted": 2})
        self.assertEqual(body["turns"]["total"], 6)
        self.assertEqual(body["turns"]["judged"], 6)
        counted = {c["code"]: c["count"] for c in body["turns"]["categories"]}
        self.assertEqual(len(counted), 20)
        self.assertEqual((counted["definition"], counted["comparison"], counted["request"]), (1, 1, 1))
        self.assertEqual(body["turns"]["levels"], {"shallow": 1, "mid": 2, "deep": 1})
        self.assertEqual(body["turns"]["no_advance"]["request"], 1)
        self.assertEqual(body["turns"]["no_advance"]["off_topic"], 1)
        self.assertEqual(body["questions"]["submitted"], 2)
        self.assertEqual(body["questions"]["first_level"], {"shallow": 1, "mid": 1, "deep": 0, "none": 0})
        self.assertEqual(body["questions"]["final_level"], {"shallow": 0, "mid": 1, "deep": 1, "none": 0})
        self.assertEqual(body["questions"]["movement"], {"deeper": 2, "same": 0, "shallower": 0, "unknown": 0})
        self.assertEqual(body["questions"]["distance_m"]["n"], 2)
        dumped = json.dumps(body, ensure_ascii=False)
        for words in ("광합성", "점심", "알려 주세요"):
            self.assertNotIn(words, dumped, "no student text on the faculty dashboard")

    def test_level_guide_for_students_and_faculty(self):
        student = self.student()
        for token in (student, self.faculty):
            got = self.req("GET", f"/v1/sessions/{self.session_id}/dashboard/guide", token)
            self.assertEqual(got.status_code, 200, got.text)
            self.assertEqual(len(got.json()["levels"]), 3)
        stranger = issue_token(self._outsider())
        self.assertEqual(self.req("GET", f"/v1/sessions/{self.session_id}/dashboard/guide", stranger).status_code, 403)

    def _outsider(self):
        with SessionLocal() as db:
            user = User(email=f"out-{uid()}@test.local", role="faculty")
            db.add(user)
            db.commit()
            return user.id

    def test_turn_log_records_the_category_code_only(self):
        student = self.student()
        row_id = self.converse(student, [("광합성과 호흡은 무엇이 다른가요?", "comparison")])
        with SessionLocal() as db:
            log = json.loads(db.get(SessionQuestion, row_id).latest_coaching_json)["turn_log"]
        self.assertEqual(log[-1]["cat"], "comparison")


if __name__ == "__main__":
    unittest.main()
