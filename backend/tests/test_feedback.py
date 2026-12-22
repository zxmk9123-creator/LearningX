"""Class rating and review after the class has ended (faculty dashboard rebuild, PR 1)."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TEMP = tempfile.TemporaryDirectory(prefix="learningx-feedback-")
os.environ.setdefault("DATABASE_URL", "sqlite:///" + str(Path(TEMP.name) / "test.sqlite3"))
os.environ.setdefault("NIT_JWT_SECRET", "test-only-signing-key-12345678901234567890")
os.environ.setdefault("NIT_STORAGE_DIR", str(Path(TEMP.name) / "private"))

import json

from fastapi.testclient import TestClient

from learningx import engine_adapter as nit
from learningx.api import app
from learningx.neon_identity import UserProfile, student_ticket
from learningx.security import issue_token
from learningx.storage import Audit, Course, Material, Member, SessionLocal, User, uid


class FeedbackTests(unittest.TestCase):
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
        folder = Path(TEMP.name) / ("lesson-" + uid())
        folder.mkdir(parents=True)
        (folder / "document.json").write_text(json.dumps({"pages": [{"page": 1, "blocks": []}]}))
        with SessionLocal() as db:
            faculty = User(email=f"fb-{uid()}@test.local", role="faculty")
            db.add(faculty)
            db.flush()
            course = Course(title="평가", policy="PERMITTED", teacher_approved=True, created_by=faculty.id)
            db.add(course)
            db.flush()
            db.add(Member(course_id=course.id, user_id=faculty.id, role="faculty"))
            material = Material(course_id=course.id, filename="lesson.pdf", sha256="e" * 64,
                                out_dir=str(folder), ingested_by=faculty.id)
            db.add(material)
            db.commit()
            self.course_id, material_id, self.faculty_id = course.id, material.id, faculty.id
        self.faculty = issue_token(self.faculty_id)
        self.open_class()
        self.sid, self.code = self.last["id"], self.last["join_code"]

    def open_class(self):
        with patch.object(nit, "verified_count", return_value=1):
            with SessionLocal() as db:
                material_id = db.query(Material.id).filter_by(course_id=self.course_id).scalar()
            opened = self.req("POST", f"/v1/courses/{self.course_id}/sessions", self.faculty,
                              json={"material_id": material_id})
        self.assertEqual(opened.status_code, 201, opened.text)
        self.last = opened.json()

    def google_student(self, name):
        with SessionLocal() as db:
            user = User(email=f"{uid()}@school.test", role="student", active=True)
            db.add(user)
            db.flush()
            db.add(UserProfile(user_id=user.id, display_name=name))
            db.commit()
            user_id = user.id
        return self.join(student_ticket(user_id), self.sid, self.code)

    def join(self, ticket, sid, code):
        headers = {"Authorization": "Bearer " + ticket} if ticket else {}
        joined = self.client.post("/v1/join", json={"code": code}, headers=headers)
        self.assertEqual(joined.status_code, 200, joined.text)
        return joined.json()["access_token"]

    def anonymous(self):
        return self.join(None, self.sid, self.code)

    def close(self, sid=None):
        done = self.req("PUT", f"/v1/sessions/{sid or self.sid}/state", self.faculty, json={"status": "CLOSED"})
        self.assertEqual(done.status_code, 200, done.text)

    def rate(self, token, rating=5, comment=None, sid=None):
        body = {"rating": rating}
        if comment is not None:
            body["comment"] = comment
        return self.req("POST", f"/v1/sessions/{sid or self.sid}/feedback", token, json=body)

    def test_rating_needs_a_closed_class(self):
        student = self.google_student("김하늘")
        early = self.rate(student)
        self.assertEqual(early.status_code, 409)
        state = self.req("GET", f"/v1/sessions/{self.sid}/feedback/me", student).json()
        self.assertEqual((state["eligible"], state["closed"], state["required"]), (True, False, False))

    def test_rating_is_required_and_within_one_to_five(self):
        student = self.google_student("김하늘")
        self.close()
        for bad in ({}, {"rating": 0}, {"rating": 6}, {"rating": "많이"}, {"comment": "좋았어요"}):
            self.assertEqual(self.req("POST", f"/v1/sessions/{self.sid}/feedback", student, json=bad).status_code,
                             422, bad)
        self.assertEqual(self.rate(student, 3, "x" * 501).status_code, 422, "review stops at 500 characters")
        self.assertEqual(self.rate(student, 3, "x" * 500).status_code, 200)

    def test_rating_gate_until_rated_then_open(self):
        student = self.google_student("김하늘")
        self.close()
        gate = self.req("GET", f"/v1/sessions/{self.sid}/feedback/me", student).json()
        self.assertEqual((gate["eligible"], gate["closed"], gate["submitted"], gate["required"]),
                         (True, True, False, True))
        done = self.rate(student, 4)
        self.assertEqual(done.status_code, 200, done.text)
        self.assertEqual((done.json()["edited"], done.json()["comment"]), (False, None))
        after = self.req("GET", f"/v1/sessions/{self.sid}/feedback/me", student).json()
        self.assertEqual((after["submitted"], after["required"], after["rating"]), (True, False, 4))

    def test_anonymous_students_cannot_rate_and_are_not_gated(self):
        anon = self.anonymous()
        self.close()
        state = self.req("GET", f"/v1/sessions/{self.sid}/feedback/me", anon).json()
        self.assertEqual((state["eligible"], state["required"]), (False, False))
        self.assertEqual(self.rate(anon).status_code, 403)

    def test_sending_again_edits_the_one_row(self):
        student = self.google_student("김하늘")
        self.close()
        self.assertEqual(self.rate(student, 2, "어려웠어요").json()["edited"], False)
        first = self.req("GET", f"/v1/sessions/{self.sid}/feedback", self.faculty).json()
        self.assertFalse(first["reviews"][0]["edited"], "a review written once is not marked edited (created/updated differ by microseconds)")
        again = self.rate(student, 5, "  다시 보니 좋았어요  ")
        from datetime import timedelta
        from learningx.feedback import SessionFeedback
        with SessionLocal() as db:   # an edit made later than the first send
            row = db.query(SessionFeedback).filter_by(session_id=self.sid).one()
            row.updated_at = row.created_at + timedelta(minutes=5)
            db.commit()
        self.assertEqual((again.json()["edited"], again.json()["comment"]), (True, "다시 보니 좋았어요"))
        body = self.req("GET", f"/v1/sessions/{self.sid}/feedback", self.faculty).json()
        self.assertEqual(body["rating"]["count"], 1)
        self.assertEqual(body["rating"]["average"], 5)
        self.assertEqual(body["reviews"][0]["text"], "다시 보니 좋았어요")
        self.assertTrue(body["reviews"][0]["edited"])
        cleared = self.rate(student, 5, "   ")
        self.assertIsNone(cleared.json()["comment"], "an empty review is no review")
        self.assertEqual(self.req("GET", f"/v1/sessions/{self.sid}/feedback", self.faculty).json()["reviews"], [])

    def test_faculty_sees_average_spread_rate_and_named_reviews(self):
        a, b, c = (self.google_student(n) for n in ("김하늘", "이도윤", "박서연"))
        self.anonymous()
        self.close()
        self.rate(a, 5, "속도감이 좋았어요")
        self.rate(b, 4)
        self.rate(c, 2, "조금 빨랐어요")
        body = self.req("GET", f"/v1/sessions/{self.sid}/feedback", self.faculty).json()
        self.assertEqual(body["rating"]["count"], 3)
        self.assertEqual(body["rating"]["average"], 3.67)
        self.assertEqual(body["rating"]["distribution"], {"5": 1, "4": 1, "3": 0, "2": 1, "1": 0})
        self.assertEqual(body["students"], {"eligible": 3, "rated": 3, "response_rate": 1.0},
                         "anonymous students are not counted as able to rate")
        reviews = {r["name"]: r for r in body["reviews"]}
        self.assertEqual(set(reviews), {"김하늘", "박서연"}, "ratings without text are not listed as reviews")
        self.assertTrue(reviews["김하늘"]["email"].endswith("@school.test"))
        self.assertEqual(reviews["박서연"]["rating"], 2)

    def test_average_follows_new_ratings(self):
        a, b = self.google_student("김하늘"), self.google_student("이도윤")
        self.close()
        self.rate(a, 5)
        first = self.req("GET", f"/v1/sessions/{self.sid}/feedback", self.faculty).json()["rating"]["average"]
        self.rate(b, 1)
        second = self.req("GET", f"/v1/sessions/{self.sid}/feedback", self.faculty).json()["rating"]["average"]
        self.assertEqual((first, second), (5, 3))

    def test_no_ratings_yet_has_no_average(self):
        body = self.req("GET", f"/v1/sessions/{self.sid}/feedback", self.faculty).json()
        self.assertEqual((body["rating"]["average"], body["rating"]["count"], body["students"]["response_rate"]),
                         (None, 0, None))

    def test_only_this_courses_faculty_read_it(self):
        student = self.google_student("김하늘")
        self.close()
        self.rate(student, 5, "좋아요")
        with SessionLocal() as db:
            other = User(email=f"o-{uid()}@test.local", role="faculty")
            db.add(other)
            db.commit()
            stranger = issue_token(other.id)
        for path in (f"/v1/sessions/{self.sid}/feedback", f"/v1/courses/{self.course_id}/ratings"):
            self.assertEqual(self.req("GET", path, stranger).status_code, 403, path)
            self.assertEqual(self.req("GET", path, student).status_code, 403, "a student is not faculty")
            self.assertEqual(self.req("GET", path).status_code in (401, 403), True)

    def test_a_student_of_another_class_cannot_rate_it(self):
        student = self.google_student("김하늘")
        self.close()
        self.open_class()
        other_sid = self.last["id"]
        self.close(other_sid)
        self.assertEqual(self.rate(student, 5, sid=other_sid).status_code, 403, "token is bound to its own class")

    def test_course_rating_counts_every_rating_once(self):
        a, b = self.google_student("김하늘"), self.google_student("이도윤")
        self.close()
        self.rate(a, 5)
        self.rate(b, 4)
        first = self.sid
        self.open_class()
        self.sid, self.code = self.last["id"], self.last["join_code"]
        c = self.google_student("박서연")
        self.close()
        self.rate(c, 1)
        body = self.req("GET", f"/v1/courses/{self.course_id}/ratings", self.faculty).json()
        self.assertEqual(body["course"], {"average": 3.33, "count": 3})
        by_id = {s["id"]: s for s in body["sessions"]}
        self.assertEqual((by_id[first]["average"], by_id[first]["count"]), (4.5, 2))
        self.assertEqual((by_id[self.sid]["average"], by_id[self.sid]["count"]), (1, 1))

    def test_review_text_never_reaches_the_audit_log(self):
        student = self.google_student("김하늘")
        self.close()
        self.rate(student, 5, "비밀스러운후기문장")
        with SessionLocal() as db:
            rows = [(a.action, a.detail) for a in db.query(Audit).filter_by(course_id=self.course_id).all()]
        self.assertIn("session_rated", [a for a, _ in rows])
        self.assertNotIn("비밀스러운후기문장", json.dumps(rows, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
