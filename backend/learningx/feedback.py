"""Class rating and review, left by students after a class has ended.

Product decisions (faculty dashboard rebuild, 2026-12):
- Only students signed in with a school (Google) account can rate. A student who joined anonymously with the
  code has no name to attach, so that student has no rating step and goes straight to the dashboard.
- The star rating (1..5) is required; the review text is optional (500 characters).
- A rating can only be left after the class has ended, once per student per class. Sending again edits it:
  only the last values count.
- Faculty see each review with the student's name and school email, shown directly on the dashboard.
- The average is never stored. It is computed from the rating rows on every read, so a new or edited rating
  is in the next response.

A review is student text. Nothing here logs it, audits it or puts it in an error message.
New table only (create_all adds tables, not columns).
"""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Text, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from . import classroom as room
from .classroom import ClassSession, SessionParticipant
from .security import actor, require_course, session
from .storage import Base, User

router = APIRouter(prefix="/v1")

COMMENT_MAX = 500
REVIEW_LIMIT = 500          # reviews returned to faculty for one class
SESSION_LIMIT = 200         # classes listed in a course's ratings
ANONYMOUS_SUFFIX = "@join.question-up.local"


def now():
    return datetime.now(timezone.utc)


class SessionFeedback(Base):
    __tablename__ = "session_feedback"
    session_id: Mapped[str] = mapped_column(ForeignKey("class_sessions.id"), primary_key=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)
    __table_args__ = (CheckConstraint("rating between 1 and 5", name="ck_session_feedback_rating"),)


class FeedbackIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: Annotated[str, StringConstraints(strip_whitespace=True, max_length=COMMENT_MAX)] | None = None


def can_rate(user: User) -> bool:
    """A student signed in with a school account. Anonymous code joins have no name to attach."""
    return user.role == "student" and not user.email.endswith(ANONYMOUS_SUFFIX)


def _iso(value):
    return value.isoformat() if value else None


def _average(total, count):
    return round(float(total) / count, 2) if count else None


# ---------- student ----------

@router.post("/sessions/{session_id}/feedback")
def leave_feedback(session_id: str, data: FeedbackIn, response: Response, db: Session = Depends(session),
                   user: User = Depends(actor)):
    s = room._participant_session(db, session_id, user)
    response.headers["Cache-Control"] = "no-store"
    if not can_rate(user):
        raise HTTPException(403, "Only students signed in with a school account can rate a class")
    if s.status != "CLOSED":
        raise HTTPException(409, "The class has not ended yet")
    comment = data.comment or None
    row = db.get(SessionFeedback, (s.id, user.id))
    edited = row is not None
    if row is None:
        db.add(SessionFeedback(session_id=s.id, student_id=user.id, rating=data.rating, comment=comment))
        room._audit(db, user.id, s.course_id, "session_rated", s.material_id)   # no text: who and when only
        try:
            db.commit()
        except IntegrityError:   # two taps at once: the other one won, so this one edits it
            db.rollback()
            row, edited = db.get(SessionFeedback, (s.id, user.id)), True
    if row is not None:
        row.rating, row.comment, row.updated_at = data.rating, comment, now()
        db.commit()
    return {"submitted": True, "edited": edited, "rating": data.rating, "comment": comment}


@router.get("/sessions/{session_id}/feedback/me")
def my_feedback(session_id: str, response: Response, db: Session = Depends(session), user: User = Depends(actor)):
    """Where this student stands: may they rate, and have they. `required` means the rating screen comes
    before the dashboard (a class that has ended, a school-account student, no rating yet)."""
    s = room._participant_session(db, session_id, user)
    response.headers["Cache-Control"] = "no-store"
    eligible = can_rate(user)
    row = db.get(SessionFeedback, (s.id, user.id)) if eligible else None
    closed = s.status == "CLOSED"
    return {"eligible": eligible, "closed": closed, "submitted": row is not None,
            "required": eligible and closed and row is None,
            "rating": row.rating if row else None, "comment": row.comment if row else None}


# ---------- faculty ----------

@router.get("/sessions/{session_id}/feedback")
def class_feedback(session_id: str, response: Response, db: Session = Depends(session),
                   user: User = Depends(actor)):
    """Faculty only: the class's average rating, how the stars are spread, how many of the school-account
    students rated, and the reviews with the student's name and school email."""
    s = room._faculty_session(db, session_id, user)
    response.headers["Cache-Control"] = "no-store"
    stars = dict(db.query(SessionFeedback.rating, func.count()).filter_by(session_id=s.id)
                 .group_by(SessionFeedback.rating).all())
    count = sum(stars.values())
    eligible = (db.query(func.count(SessionParticipant.id))
                .join(User, User.id == SessionParticipant.user_id)
                .filter(SessionParticipant.session_id == s.id, User.role == "student",
                        ~User.email.like("%" + ANONYMOUS_SUFFIX)).scalar() or 0)
    written = (db.query(SessionFeedback.student_id, SessionFeedback.rating, SessionFeedback.comment,
                        SessionFeedback.created_at, SessionFeedback.updated_at)
               .filter(SessionFeedback.session_id == s.id, SessionFeedback.comment.isnot(None))
               .order_by(SessionFeedback.updated_at.desc()).limit(REVIEW_LIMIT).all())
    people = room._google_students(db, [SimpleNamespace(student_id=r.student_id) for r in written])
    return {
        "session": {"id": s.id, "status": s.status, "created_at": _iso(s.created_at), "closed_at": _iso(s.closed_at)},
        "rating": {"average": _average(sum(k * v for k, v in stars.items()), count), "count": count,
                   "distribution": {str(k): stars.get(k, 0) for k in range(5, 0, -1)}},
        "students": {"eligible": eligible, "rated": count,
                     "response_rate": round(count / eligible, 3) if eligible else None},
        "reviews": [{"rating": r.rating, "text": r.comment, "at": _iso(r.updated_at), "edited": (r.updated_at - r.created_at).total_seconds() > 1,
                     "name": (people.get(r.student_id) or {}).get("name"),
                     "email": (people.get(r.student_id) or {}).get("email")} for r in written],
        "truncated": len(written) >= REVIEW_LIMIT,
    }


@router.get("/courses/{course_id}/ratings")
def course_ratings(course_id: str, response: Response, db: Session = Depends(session),
                   user: User = Depends(actor)):
    """Faculty only: each class of the course with its rating, and the course's rating over all of them
    (every rating counts once, so a class with more answers weighs more)."""
    require_course(db, course_id, user, "faculty")
    response.headers["Cache-Control"] = "no-store"
    rows = (db.query(ClassSession.id, ClassSession.status, ClassSession.created_at, ClassSession.closed_at,
                     func.count(SessionFeedback.student_id), func.sum(SessionFeedback.rating))
            .outerjoin(SessionFeedback, SessionFeedback.session_id == ClassSession.id)
            .filter(ClassSession.course_id == course_id).group_by(ClassSession.id)
            .order_by(ClassSession.created_at.desc()).limit(SESSION_LIMIT).all())
    count = sum(r[4] for r in rows)
    total = sum(r[5] or 0 for r in rows)
    return {"course": {"average": _average(total, count), "count": count},
            "sessions": [{"id": r[0], "status": r[1], "created_at": _iso(r[2]), "closed_at": _iso(r[3]),
                          "count": r[4], "average": _average(r[5] or 0, r[4])} for r in rows],
            "truncated": len(rows) >= SESSION_LIMIT}
