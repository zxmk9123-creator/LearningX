"""Faculty analysis of a class: distance and depth statistics, 정·반·합, confusion by slide page, per-student views."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TEMP = tempfile.TemporaryDirectory(prefix="learningx-analysis-")
os.environ.setdefault("DATABASE_URL", "sqlite:///" + str(Path(TEMP.name) / "test.sqlite3"))
os.environ.setdefault("NIT_JWT_SECRET", "test-only-signing-key-12345678901234567890")
os.environ.setdefault("NIT_STORAGE_DIR", str(Path(TEMP.name) / "private"))

from fastapi.testclient import TestClient

from learningx import engine_adapter as nit
from learningx import faculty_analysis as fa
from learningx import question_categories as qc
from learningx import classroom
from learningx.api import app
from learningx.live_slides import QuestionSlide
from learningx.neon_identity import UserProfile, student_ticket
from learningx.security import issue_token
from learningx.storage import Course, Material, Member, SessionLocal, User, uid
try:
    from judge_stub import judged_as
except ImportError:  # run as tests.test_x (CI)
    from tests.judge_stub import judged_as


class StatisticsTests(unittest.TestCase):
    def test_mean_median_mode_and_spread(self):
        d = fa.describe([300, 300, 500, 600, 1000], width=100, low=0, high=3000)
        self.assertEqual((d["mean"], d["median"], d["min"], d["max"]), (540.0, 500.0, 300.0, 1000.0))
        self.assertEqual(d["mode"], {"bins": [{"from": 300.0, "to": 400.0}], "count": 2, "tied": False})
        self.assertEqual(sum(b["count"] for b in d["histogram"]), 5)
        self.assertEqual(len(d["histogram"]), 31, "0..3000 in 100 m bins, the ceiling included")
        self.assertEqual(d["sd"], 257.68)

    def test_ties_are_listed_not_picked(self):
        d = fa.describe([100, 100, 500, 500], width=100, low=0, high=3000)
        self.assertTrue(d["mode"]["tied"])
        self.assertEqual([b["from"] for b in d["mode"]["bins"]], [100.0, 500.0])

    def test_small_classes_are_labelled_and_get_no_curve(self):
        few = fa.describe([100, 200, 300], width=100, low=0, high=3000)
        self.assertEqual(few["sample"], {"n": 3, "small": True, "reference_only": True})
        self.assertIsNone(few["normal"])
        some = fa.describe([100, 200, 300, 400, 500, 600], width=100, low=0, high=3000)
        self.assertFalse(some["sample"]["small"])
        self.assertTrue(some["normal"]["reference_only"], "under 30 students the curve is a guide only")
        many = fa.describe(list(range(100, 3100, 100)), width=100, low=0, high=3000)
        self.assertFalse(many["normal"]["reference_only"])

    def test_no_spread_no_curve_and_nobody_no_numbers(self):
        self.assertIsNone(fa.describe([300] * 6, width=100, low=0, high=3000)["normal"])
        empty = fa.describe([], width=100, low=0, high=3000)
        self.assertEqual((empty["sample"]["n"], empty["mean"], empty["mode"], empty["histogram"]), (0, None, None, []))

    def test_normal_curve_peaks_at_the_mean_and_matches_the_histogram_scale(self):
        values = [1000, 1100, 1200, 1300, 1400, 1500, 1600, 1700, 1800]
        d = fa.describe(values, width=100, low=0, high=3000)
        peak = max(d["normal"]["points"], key=lambda p: p["y"])
        self.assertTrue(1300 <= peak["x"] <= 1500)
        self.assertAlmostEqual(sum(p["y"] for p in d["normal"]["points"]), len(values), delta=0.6)

    def test_depth_bins_and_level_names(self):
        d = fa.describe([1.0, 2.0, 2.0, 3.0, 2.5], width=fa.DEPTH_BIN, low=1, high=3)
        self.assertEqual(sum(b["count"] for b in d["histogram"]), 5)
        self.assertEqual([fa.level_name(x) for x in (1.0, 1.4, 1.6, 2.4, 2.6, 3.0)],
                         ["shallow", "shallow", "mid", "mid", "deep", "deep"])


def coached():
    return {"mode": "MODEL_VALIDATED", "question_level": "analyze", "follow_up_question": "그럼 그 이유는 무엇일까요?",
            "evidence_refs": [{"id": "p1:b1", "page": 1}]}


class AnalysisApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)

    def req(self, method, path, token=None, **kw):
        headers = {"Authorization": "Bearer " + token} if token else {}
        return self.client.request(method, path, headers=headers, **kw)

    def setUp(self):
        self.enterContext(patch.object(classroom, "SEND_ONE_DEEP", False))  # these tests seed many sent questions
        folder = Path(TEMP.name) / ("lesson-" + uid())
        folder.mkdir(parents=True)
        (folder / "document.json").write_text(json.dumps({"pages": [{"page": 1, "blocks": []}]}))
        with SessionLocal() as db:
            faculty = User(email=f"an-{uid()}@test.local", role="faculty")
            db.add(faculty)
            db.flush()
            course = Course(title="분석", policy="PERMITTED", teacher_approved=True, created_by=faculty.id)
            db.add(course)
            db.flush()
            db.add(Member(course_id=course.id, user_id=faculty.id, role="faculty"))
            material = Material(course_id=course.id, filename="lesson.pdf", sha256="a" * 64,
                                out_dir=str(folder), ingested_by=faculty.id)
            db.add(material)
            db.commit()
            course_id, material_id = course.id, material.id
        self.faculty = issue_token(faculty.id)
        with patch.object(nit, "verified_count", return_value=1):
            opened = self.req("POST", f"/v1/courses/{course_id}/sessions", self.faculty,
                              json={"material_id": material_id}).json()
        self.sid, self.code = opened["id"], opened["join_code"]
        self.req("PUT", f"/v1/sessions/{self.sid}/chat", self.faculty, json={"open": True})

    def anonymous(self):
        return self.client.post("/v1/join", json={"code": self.code}).json()["access_token"]

    def school(self, name):
        with SessionLocal() as db:
            user = User(email=f"{uid()}@school.test", role="student", active=True)
            db.add(user)
            db.flush()
            db.add(UserProfile(user_id=user.id, display_name=name))
            db.commit()
            uid_ = user.id
        return self.client.post("/v1/join", json={"code": self.code},
                                headers={"Authorization": "Bearer " + student_ticket(uid_)}).json()["access_token"]

    def ask(self, student, turns, page=None, send=True):
        """turns: [(text, category)] — the first asks, the rest revise the same question."""
        (text, category), *rest = turns
        with judged_as(category), patch.object(nit, "coach_question", return_value=coached()):
            asked = self.req("POST", f"/v1/sessions/{self.sid}/questions", student, json={"question": text})
        self.assertEqual(asked.status_code, 201, asked.text)
        row_id = asked.json()["id"]
        for text, category in rest:
            with judged_as(category), patch.object(nit, "coach_question", return_value=coached()):
                self.assertEqual(self.req("POST", f"/v1/session-questions/{row_id}/revisions", student,
                                          json={"text": text}).status_code, 201)
        with SessionLocal() as db:
            if page is None:       # the server records the slide on screen; "no page" means that record is gone
                db.query(QuestionSlide).filter_by(question_id=row_id).delete()
            else:
                db.merge(QuestionSlide(question_id=row_id, page=page))
            db.commit()
        if send:
            done = self.req("POST", f"/v1/session-questions/{row_id}/submit", student)
            self.assertEqual(done.status_code, 200, (done.text, turns))
        return row_id

    def analysis(self, path=""):
        got = self.req("GET", f"/v1/sessions/{self.sid}/analysis{path}", self.faculty)
        self.assertEqual(got.status_code, 200, got.text)
        return got.json()

    def class_of_six(self):
        """Six students. Page 2 has a gap word and a question rewritten without getting deeper; page 3 drew the most."""
        s = [self.school("김하늘"), self.school("이도윤"), self.anonymous(), self.anonymous(), self.school("박서연"),
             self.anonymous()]
        self.ask(s[0], [("광합성이 뭐예요?", "definition"), ("빛이 세지면 왜 빨라지지 않나요?", "causal_antecedent"),
                        ("그 기준은 어떻게 세우나요?", "judgmental")], page=3)                  # 100+200+300 = 600
        self.ask(s[1], [("엽록체가 뭐예요?", "definition"), ("엽록체가 무슨 일을 하는지 잘 이해가 안 돼요", "lack_of_understanding"),
                        ("엽록체와 미토콘드리아는 무엇이 다른가요?", "concept_completion")], page=2)             # 100+0+100 = 200
        self.ask(s[2], [("엽록소는 무슨 색인가요?", "verification")], page=2)                   # 100
        self.ask(s[3], [("호흡과 뭐가 다른가요?", "comparison"), ("그냥 알려 주세요", "request"),
                        ("호흡과 광합성은 무엇이 다른가요?", "comparison")], page=3)           # 200+0+200 = 400
        self.ask(s[4], [("왜 어긋났을까요?", "expectational")], page=3)                        # 300
        self.ask(s[5], [("기공이 뭐예요?", "definition"), ("기공이 닫히면 어떻게 되나요?", "causal_consequence")])  # 300
        return s

    def test_distance_statistics_match_what_each_student_rode(self):
        self.class_of_six()
        body = self.analysis()
        d = body["distance"]
        self.assertEqual(sorted(h["count"] for h in d["histogram"] if h["count"]), [1, 1, 1, 1, 2])
        self.assertEqual((d["sample"]["n"], d["min"], d["max"]), (6, 100.0, 600.0))
        self.assertEqual(d["median"], 300.0)
        self.assertEqual(d["mean"], 316.67)
        self.assertEqual(d["mode"]["bins"], [{"from": 300.0, "to": 400.0}])
        self.assertEqual(d["arrived"], {"students": 0, "of": 6})
        self.assertEqual(d["ceiling"]["max_m"], 3000)
        self.assertFalse(d["sample"]["small"])
        self.assertTrue(d["sample"]["reference_only"] and d["normal"]["reference_only"])

    def test_depth_statistics(self):
        self.class_of_six()
        depth = self.analysis()["depth"]
        q = depth["questions"]
        self.assertEqual(q["counts"], {"shallow": 5, "mid": 4, "deep": 2})
        self.assertEqual((q["n"], q["median"], q["mode"]), (11, "mid", ["shallow"]))
        self.assertEqual(q["mean"], 1.73)
        self.assertEqual(depth["students"]["sample"]["n"], 6)

    def test_three_part_summary_is_counted_per_question(self):
        self.class_of_six()
        syn = self.analysis()["synthesis"]
        self.assertEqual(syn["questions"], 6)
        self.assertEqual(syn["thesis"]["first_level"], {"shallow": 4, "mid": 1, "deep": 1, "none": 0})
        self.assertEqual(syn["antithesis"]["reasons"]["understanding_gap"], 1)
        self.assertEqual(syn["antithesis"]["reasons"]["request"], 1)
        self.assertEqual(syn["antithesis"]["stalled_turns"], 2)
        self.assertEqual(syn["synthesis"]["movement"], {"deeper": 2, "same": 4, "shallower": 0, "unknown": 0})
        self.assertIn("확인하는 질문으로 시작", syn["thesis"]["headline"])

    def test_pages_ranked_by_confusion_and_curiosity(self):
        self.class_of_six()
        pages = self.analysis()["pages"]
        by = {p["page"]: p for p in pages["pages"]}
        self.assertEqual(sorted(p for p in by if p is not None), [2, 3])
        self.assertEqual(by[2]["understanding_gap"], 1)
        self.assertEqual(by[2]["stuck_questions"], 1, "rewritten twice, never got deeper")
        self.assertEqual(by[2]["confusion_score"], 3, "a gap word (counted twice) plus a question rewritten but not deeper")
        self.assertEqual(by[3]["stuck_questions"], 1)
        self.assertEqual(by[3]["stalled"], 1)
        self.assertEqual(by[3]["confusion_score"], 2)
        self.assertEqual(by[3]["rewrites"], 4, "rewrites are shown, but a rewrite that deepened is not confusion")
        self.assertEqual(pages["order"]["confusion"][:2], [2, 3])
        self.assertEqual(pages["order"]["curiosity"][0], 3, "page 3 drew the most questions")
        self.assertEqual(by[3]["deep_questions"], 2)
        self.assertEqual(by[3]["students"], 3)
        self.assertIn("이해 부족", pages["confusion_rule"])

    def test_a_question_with_no_slide_goes_to_the_unknown_bucket_last(self):
        s = self.school("김하늘")
        row = self.ask(s, [("광합성이 뭐예요?", "definition")], page=2)
        other = self.ask(s, [("엽록체가 뭐예요?", "definition")], page=5)
        with SessionLocal() as db:
            db.query(QuestionSlide).filter_by(question_id=other).delete()
            db.commit()
        pages = self.analysis()["pages"]
        self.assertEqual([p["page"] for p in pages["pages"]], [2, None])

    def test_one_pages_questions_with_who_asked_and_how_they_moved(self):
        self.class_of_six()
        got = self.analysis("/pages/3")
        self.assertEqual(got["page"], 3)
        self.assertEqual([q["number"] for q in got["questions"]], [1, 4, 5])
        first = got["questions"][0]
        self.assertEqual((first["name"], first["first"], first["final"], first["rewrites"]),
                         ("김하늘", "광합성이 뭐예요?", "그 기준은 어떻게 세우나요?", 2))
        self.assertEqual((first["first_level"], first["final_level"], first["movement"]), ("shallow", "deep", "deeper"))
        self.assertIsNone(got["questions"][1]["name"], "a code-joined student has no name")
        self.assertEqual(got["questions"][1]["stalled"], 1, "the 'request' turn did not move")
        self.assertNotIn("coach", str(got).lower())

    def test_questions_the_student_did_not_send_are_only_counted(self):
        self.class_of_six()
        quiet = self.school("최예린")
        self.ask(quiet, [("비밀스러운 보내지 않은 질문이에요?", "comparison")], page=3, send=False)
        got = self.analysis("/pages/3")
        self.assertEqual([q["number"] for q in got["questions"]], [1, 4, 5], "only sent questions have words and a name")
        self.assertEqual(got["not_sent"], 1)
        self.assertNotIn("비밀스러운", str(got))
        self.assertNotIn("최예린", str(got))
        pages = {p["page"]: p for p in self.analysis()["pages"]["pages"]}
        self.assertEqual(pages[3]["questions"], 4, "the class numbers still count every question")

    def test_questions_with_no_recorded_page_are_asked_for_as_unknown(self):
        self.class_of_six()
        got = self.analysis("/pages/unknown")
        self.assertIsNone(got["page"])
        self.assertEqual([q["number"] for q in got["questions"]], [6])
        self.assertEqual(self.analysis("/pages/9")["questions"], [], "a page nobody asked on is an empty list")

    def test_a_bad_page_is_not_found_and_students_are_refused(self):
        s = self.school("김하늘")
        self.assertEqual(self.req("GET", f"/v1/sessions/{self.sid}/analysis/pages/abc", self.faculty).status_code, 404)
        self.assertEqual(self.req("GET", f"/v1/sessions/{self.sid}/analysis/pages/0", self.faculty).status_code, 404)
        self.assertIn(self.req("GET", f"/v1/sessions/{self.sid}/analysis/pages/3", s).status_code, (401, 403))

    def test_student_list_names_only_school_accounts(self):
        self.class_of_six()
        got = self.analysis("/students")["students"]
        self.assertEqual([s["number"] for s in got], [1, 2, 3, 4, 5, 6])
        self.assertEqual([s["name"] for s in got], ["김하늘", "이도윤", None, None, "박서연", None])
        first = got[0]
        self.assertEqual((first["distance_m"], first["questions"], first["depth_level"], first["movement"]),
                         (600, 1, "mid", "deeper"))
        self.assertEqual([s["distance_m"] for s in got], [600, 200, 100, 400, 300, 300])
        self.assertTrue(got[2]["email"] is None)

    def test_student_detail_has_first_and_final_wording_but_not_the_dialogue(self):
        self.class_of_six()
        got = self.analysis("/students/1")
        self.assertEqual(got["student"]["name"], "김하늘")
        q = got["questions"][0]
        self.assertEqual((q["first"], q["final"], q["rewrites"]), ("광합성이 뭐예요?", "그 기준은 어떻게 세우나요?", 2))
        self.assertEqual((q["first_level"], q["final_level"], q["movement"], q["page"]), ("shallow", "deep", "deeper", 3))
        self.assertEqual([k["label"] for k in q["kinds"]], ["정의", "원인", "판단"])
        self.assertNotIn("그럼 그 이유는 무엇일까요?", json.dumps(got, ensure_ascii=False), "no coach dialogue")
        self.assertNotIn("빛이 세지면 왜 빨라지지", json.dumps(got, ensure_ascii=False), "no in-between wording")
        self.assertEqual(self.req("GET", f"/v1/sessions/{self.sid}/analysis/students/99", self.faculty).status_code, 404)

    def test_the_students_own_rating_comes_with_their_detail(self):
        students = self.class_of_six()
        self.req("PUT", f"/v1/sessions/{self.sid}/state", self.faculty, json={"status": "CLOSED"})
        self.req("POST", f"/v1/sessions/{self.sid}/feedback", students[0], json={"rating": 4, "comment": "재미있었어요"})
        got = self.analysis("/students/1")
        self.assertEqual(got["feedback"], {"rating": 4, "comment": "재미있었어요"})
        self.assertIsNone(self.analysis("/students/2")["feedback"])

    def test_class_numbers_count_every_question_even_while_open(self):
        s = self.school("김하늘")
        self.ask(s, [("광합성이 뭐예요?", "definition")], send=True)
        self.ask(s, [("엽록체가 뭐예요?", "definition")], send=False)
        # Class numbers use every question; one student's own detail still lists only what was sent while the class is open.
        self.assertEqual(self.analysis("/students")["students"][0]["questions"], 2)
        self.assertEqual(self.analysis()["analysed"]["questions"], 2)
        self.assertEqual(len(self.analysis("/students/1")["questions"]), 1)
        self.req("PUT", f"/v1/sessions/{self.sid}/state", self.faculty, json={"status": "CLOSED"})
        self.assertEqual(self.analysis("/students")["students"][0]["questions"], 2)
        self.assertEqual(len(self.analysis("/students/1")["questions"]), 2)

    def test_arrival_is_counted_after_ten_questions(self):
        s = self.school("김하늘")
        for i in range(10):
            self.ask(s, [(f"질문 {i}번 광합성은 왜 그런가요?", "causal_antecedent")], page=3)
        d = self.analysis()["distance"]
        self.assertEqual((d["arrived"], d["max"]), ({"students": 1, "of": 1}, 2000.0))

    def test_an_empty_class_answers_without_numbers(self):
        self.anonymous()
        body = self.analysis()
        self.assertEqual((body["distance"]["sample"]["n"], body["distance"]["mean"], body["pages"]["pages"]), (0, None, []))
        self.assertEqual(body["joined"], 1)
        self.assertEqual(self.analysis("/students")["students"][0]["questions"], 0)

    def test_only_this_courses_faculty_can_read_it(self):
        student = self.school("김하늘")
        self.ask(student, [("광합성이 뭐예요?", "definition")])
        with SessionLocal() as db:
            other = User(email=f"o-{uid()}@test.local", role="faculty")
            db.add(other)
            db.commit()
            stranger = issue_token(other.id)
        for path in ("", "/students", "/students/1"):
            url = f"/v1/sessions/{self.sid}/analysis{path}"
            self.assertEqual(self.req("GET", url, student).status_code, 403, path)
            self.assertEqual(self.req("GET", url, stranger).status_code, 403, path)
            self.assertEqual(self.req("GET", url).status_code in (401, 403), True, path)


if __name__ == "__main__":
    unittest.main()
