"""Live classroom sessions: join codes, anonymous students, question board.

Scope (Question-up redesign MVP):
- Faculty opens a session for one faculty-signed material and gets a 6-char join code.
- Students join anonymously with the code; no name or email is collected.
- Students ask, revise (re-coached each time) and submit questions inside the session.
- Faculty sees submitted questions only, anonymised, can filter, hide and project them.
- Faculty exports the session as CSV without any student identifier.

Live slide snapshots and slide-linked question indexes use the same session permissions.
"""
import csv
import hashlib
import io
import json
import os
import secrets
import time
from types import SimpleNamespace
import logging
from typing import Annotated
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, and_, case, func, literal, select, true, union_all
from sqlalchemy.orm import Mapped, Session, mapped_column, undefer

from . import engine_adapter as nit
from . import presence, private_store
from .guest import is_guest
from .live_slides import LiveSlide, LiveTransition, QuestionSlide, build_snapshot, cached_live_page, notify, page_pdf, prepare_shared_page, revision, require_preview, source_pdf, visible_pages, wait_for_update, warm_live_pages
from .live_timing import LiveTimingRoute, record_phase
from .objectives import ObjectiveProfile, SessionObjectiveProfile, coaching_payload, link_latest_profile, session_profile
from . import suitability as fit
from . import judgments
from . import question_categories as qc
from .security import ANCHORS, CHAT_HINT, PARTICIPANT, actor, decode_token, issue_token, keep, require_course, scheme, session
from .storage import Audit, Base, Course, CourseDeletion, Material, Member, Question, Revision, LiveReadSession, PublishSession, User, publish_engine, uid

router = APIRouter(prefix="/v1", route_class=LiveTimingRoute)

JOIN_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I
JOIN_LENGTH = 6
LIVE_PAGE_CONTENT_TYPE = "application/vnd.question-up.live-page"
MAX_INLINE_PAGE_BYTES = 2 * 1024 * 1024
STUDENT_TOKEN_MINUTES = 240
LEVEL_MAP = {"clarify": "shallow", "apply": "mid", "analyze": "mid",
             "evaluate": "deep", "create": "deep"}
# A level exists only when the model's judgment passed schema and policy checks.
# Fallback coaching (no matching approved evidence, model timeout or failure,
# guest classes without a model) is recorded as unassessed, never as a level.
# Its reason stays in the stored coaching JSON (mode, reason).
UNASSESSED = "unassessed"
TIERS = ("shallow", "mid", "deep")
# Spec 4.6 (v3 draft wording, the team decides the final sentence): the remark could not be judged, so
# nothing is stored and nothing is added to the student's distance; the student sends it again.
JUDGE_FAILED_MESSAGE = "잠시 응답이 늦어지고 있어요."
REPLY_FAILED_MESSAGE = JUDGE_FAILED_MESSAGE  # one wording for both failures until the team decides (spec 11, U8)
_log = logging.getLogger(__name__)
LEVEL_LABEL = {"shallow": "얕은", "mid": "중간", "deep": "깊은", UNASSESSED: "판정 보류"}


def thinking_enabled() -> bool:
    """Thinking-development coaching (spec v2) is the default; 'legacy' keeps the v5 flow."""
    return os.getenv("NIT_COACHING_MODE", "thinking").strip().lower() != "legacy"


def level_visible() -> bool:
    """Question levels are internal (faculty board filter only). NIT_STUDENT_LEVEL_VISIBLE=1 shows
    them to students again during the transition (spec §10)."""
    return os.getenv("NIT_STUDENT_LEVEL_VISIBLE", "0") == "1"


def now():
    return datetime.now(timezone.utc)


class ClassSession(Base):
    __tablename__ = "class_sessions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=uid)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id"), nullable=False, index=True)
    material_id: Mapped[str] = mapped_column(ForeignKey("materials.id"), nullable=False)
    join_code: Mapped[str] = mapped_column(String(12), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="OPEN")
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    projected_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class SessionChatAccess(Base):
    """Whether students may use the question chat. Faculty hold this switch: a class
    opens with the chat locked and the teacher unlocks it when the question time
    starts. No row means locked. A separate table keeps class_sessions unchanged
    (create_all adds tables, not columns)."""
    __tablename__ = "session_chat_access"
    session_id: Mapped[str] = mapped_column(ForeignKey("class_sessions.id"), primary_key=True)
    open: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    changed_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)


CHAT_LOCKED = "CHAT_LOCKED"


def chat_open(db, session_id: str) -> bool:
    row = db.get(SessionChatAccess, session_id)
    return bool(row and row.open)


LIVE_FLAGS = "learningx_live_flags"  # (session id, chat open, browse pages) read with a live poll's access check


def chat_open_early(db, session_id: str) -> bool:
    """The chat switch as read with the request's access check; only for skipping work early.
    Every write re-reads it under the session lock (_lock_open)."""
    hint = db.info.get(CHAT_HINT)
    if hint and hint[0] == session_id:
        return hint[1]
    return chat_open(db, session_id)


class SessionPageAccess(Base):
    """Pages of the class material students may open on their own, apart from the
    page being shared live. Faculty choose them; no row means none. A separate
    table keeps class_sessions unchanged (create_all adds tables, not columns)."""
    __tablename__ = "session_page_access"
    session_id: Mapped[str] = mapped_column(ForeignKey("class_sessions.id"), primary_key=True)
    pages: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    changed_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)


MAX_BROWSE_PAGES = 2000


def browse_pages(db, session_id: str) -> list[int]:
    row = db.get(SessionPageAccess, session_id)
    return json.loads(row.pages) if row else []


class SessionParticipant(Base):
    __tablename__ = "session_participants"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=uid)
    session_id: Mapped[str] = mapped_column(ForeignKey("class_sessions.id"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)
    __table_args__ = (UniqueConstraint("session_id", "user_id", name="uq_session_participant"),)


class SessionQuestion(Base):
    __tablename__ = "session_questions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=uid)
    session_id: Mapped[str] = mapped_column(ForeignKey("class_sessions.id"), nullable=False, index=True)
    question_id: Mapped[str] = mapped_column(ForeignKey("questions.id"), unique=True, nullable=False)
    student_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    level: Mapped[str] = mapped_column(String(12), nullable=False, default="shallow")
    first_level: Mapped[str] = mapped_column(String(12), nullable=False, default="shallow")
    latest_text: Mapped[str] = mapped_column(Text, nullable=False)
    latest_coaching_json: Mapped[str] = mapped_column(Text, nullable=False)
    submitted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    projected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)


# "헷갈려요" reactions were removed from the product (faculty interview, 2026-11): the tables stay
# so data already recorded is kept, but nothing writes or reads them any more.
class SlideConfusion(Base):
    __tablename__ = "slide_confusions"
    session_id: Mapped[str] = mapped_column(ForeignKey("class_sessions.id"), primary_key=True)
    page: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    x: Mapped[int | None] = mapped_column(Integer)
    y: Mapped[int | None] = mapped_column(Integer)


class SlideConfusionArea(Base):
    __tablename__ = "slide_confusion_areas"
    session_id: Mapped[str] = mapped_column(ForeignKey("class_sessions.id"), primary_key=True)
    page: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    rectangles: Mapped[str] = mapped_column(Text)


class SlideConfusionGeneration(Base):
    __tablename__ = "slide_confusion_generations"
    session_id: Mapped[str] = mapped_column(ForeignKey("class_sessions.id"), primary_key=True)
    page: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    tag_id: Mapped[str] = mapped_column(String(64), nullable=False)


class QuestionAnchor(Base):
    __tablename__ = "question_anchors"
    question_id: Mapped[str] = mapped_column(ForeignKey("session_questions.id"), primary_key=True)
    location: Mapped[str] = mapped_column(Text)



# ---------- schemas ----------

class OpenSession(BaseModel):
    material_id: str = Field(min_length=1, max_length=64)


class SessionState(BaseModel):
    status: Literal["OPEN", "PAUSED", "CLOSED"]


class ChatAccess(BaseModel):
    open: bool


class PageAccess(BaseModel):
    pages: list[Annotated[int, Field(ge=1, le=100000)]] = Field(default_factory=list, max_length=MAX_BROWSE_PAGES)
    all: bool = False
    # Every visible page from the first up to the page being shared live right now.
    upto_current: bool = False


class JoinRequest(BaseModel):
    code: str = Field(min_length=JOIN_LENGTH, max_length=JOIN_LENGTH)


class ShareSlide(BaseModel):
    page: int | None = Field(default=None, ge=1)
    pages: list[Annotated[int, Field(ge=1)]] | None = Field(default=None, min_length=1, max_length=16)
    expected_version: str | None = Field(default=None, max_length=64)
    batch_id: str | None = Field(default=None, pattern=r"^[0-9a-f-]{36}$")

    @model_validator(mode="after")
    def check_source(self):
        if (self.page is None) == (self.pages is None):
            raise ValueError("Provide either a page or pages")
        return self


class SlideRectangle(BaseModel):
    left: float = Field(ge=0, le=1)
    top: float = Field(ge=0, le=1)
    right: float = Field(ge=0, le=1)
    bottom: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def check_area(self):
        if self.left >= self.right or self.top >= self.bottom:
            raise ValueError("Selection rectangle must have a positive area")
        return self


class SlideAnchor(BaseModel):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    quote: str = Field(default="", max_length=240)
    rects: list[SlideRectangle] = Field(default_factory=list, max_length=2048)


class SessionAsk(BaseModel):
    slide_page: int | None = Field(default=None, ge=1)
    anchor: SlideAnchor | None = None
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    # Optional client key: a network retransmission returns the first question.
    request_id: str | None = Field(default=None, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class SessionRevise(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class SuitabilityRecheck(BaseModel):
    revision_id: str = Field(min_length=1, max_length=64)


class SubmitRef(BaseModel):
    question_id: str = Field(min_length=1, max_length=64)
    revision_id: str = Field(min_length=1, max_length=64)


class SubmitBatchIn(BaseModel):
    request_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    items: list[SubmitRef] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def unique(self):
        if len({item.question_id for item in self.items}) != len(self.items):
            raise ValueError("duplicate question ids")
        return self


class SingleSubmit(BaseModel):
    revision_id: str | None = Field(default=None, min_length=1, max_length=64)


# ---------- helpers ----------

def _audit(db, who, course, action, material=None, detail=""):
    db.add(Audit(actor_id=who, course_id=course, action=action, material_id=material, detail=detail[:400]))


def _session_or_404(db, session_id) -> ClassSession:
    s = db.get(ClassSession, session_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return s


def _faculty_session(db, session_id, user) -> ClassSession:
    s = _session_or_404(db, session_id)
    require_course(db, s.course_id, user, "faculty")
    return s


def _participant_session(db, session_id, user) -> ClassSession:
    s = _session_or_404(db, session_id)
    require_course(db, s.course_id, user, "student")
    if db.info.get(PARTICIPANT) != (s.id, user.id) and \
            not db.query(SessionParticipant).filter_by(session_id=s.id, user_id=user.id).first():
        raise HTTPException(403, "Not a participant of this session")
    return s


def _new_code(db) -> str:
    for _ in range(20):
        code = "".join(secrets.choice(JOIN_ALPHABET) for _ in range(JOIN_LENGTH))
        if not db.query(ClassSession).filter_by(join_code=code).first():
            return code
    raise HTTPException(503, "Could not allocate a join code")


def _level(coaching: dict) -> str:
    """The level a turn is stored with. A turn judged by the category judgment (rebuild stage 2) carries its
    tier: shallow, mid, deep, or unassessed for a remark that is not a question. A turn without a "judgment"
    key is a row stored before the switch: its old question_level still reads the old way."""
    if "judgment" in coaching:
        judgment = coaching.get("judgment")
        tier = judgment.get("tier") if isinstance(judgment, dict) else None
        return tier if tier in TIERS else UNASSESSED
    if coaching.get("mode") != "MODEL_VALIDATED":
        return UNASSESSED
    return LEVEL_MAP.get(str(coaching.get("question_level", "")), UNASSESSED)


def _student_thread(thread):
    return nit.thinking_module().student_thread(thread)


def _student_support(coaching):
    """A short support message with the lesson pages it rests on; never IDs or model metadata."""
    support = coaching.get("support")
    if coaching.get("mode") != "MODEL_VALIDATED" or not isinstance(support, dict):
        return None
    kind = support.get("type")
    text = support.get("text")
    if kind not in ("hint", "compare", "example", "explain") or not isinstance(text, str):
        return None
    pages = sorted({r.get("page") for r in support.get("evidence_refs") or [] if isinstance(r, dict)
                    and isinstance(r.get("page"), int)})
    return {"type": kind, "text": text, "pages": pages}


def _student_reframe(coaching):
    reframe = coaching.get("reframe")
    if not isinstance(reframe, dict) or not reframe.get("asked"):
        return None
    first = reframe.get("first")
    return {"asked": True, "first": first if isinstance(first, str) else None}


def _reply_fields(coaching: dict) -> dict:
    """What the screen gets of the category judgment and the three-slot reply (rebuild spec 4.5): the reply slots
    (an empty slot is an empty string), the category, whether the turn moved, why not, the meters gained this turn,
    the ride so far in this class, and a status (None when all is well). The older fields stay beside these until
    stage 4. Only codes and numbers are added, never model metadata."""
    reply = coaching.get("reply") if isinstance(coaching.get("reply"), dict) else None
    judgment = coaching.get("judgment") if isinstance(coaching.get("judgment"), dict) else None
    ride = coaching.get("ride") if isinstance(coaching.get("ride"), dict) else None
    older = coaching.get("journey") if isinstance(coaching.get("journey"), dict) else None
    fields = {
        "reply": {slot: reply[slot] if isinstance(reply.get(slot), str) else ""
                  for slot in ("gist", "answer", "follow_up")} if reply else None,
        "category": judgment.get("category") if judgment else None,
        "advanced": bool(judgment.get("advance")) if judgment else None,
        "reason": judgment.get("reason") if judgment else None,
        "meters_gained": int(coaching.get("gained_m") or 0) if judgment else None,
        "status": coaching.get("status"),
    }
    journey = {}
    if older and coaching.get("mode") == "MODEL_VALIDATED":
        # The old before-and-after pair of a row stored before the category judgment, as it always was.
        journey.update(first=older.get("first"), final=older.get("final"))
    if ride:
        journey.update(meters=ride.get("distance_m"), **{k: ride.get(k) for k in ("questions", "goal", "arrived")})
    fields["journey"] = journey or None
    return fields


def _student_coaching(coaching: dict) -> dict:
    """Only fields a student screen needs; never model metadata, never knowledge-model content.

    Spec §10: levels, level reasons and default question frames are hidden; the student sees the
    reflection on what they said, one question, and how their thinking moved.
    """
    if not level_visible():
        validated = coaching.get("mode") == "MODEL_VALIDATED"
        return {
            **_reply_fields(coaching),
            "mode": coaching.get("mode"),
            "question_level": None, "level": None, "level_visible": False, "level_reason": None,
            "follow_up_question": coaching.get("follow_up_question"),
            "feedback": None,
            "reflection": coaching.get("reflection") if validated else None,
            "thread": _student_thread(coaching.get("thread")) if validated else None,
            "growth_summary": coaching.get("growth_summary"),
            "support": _student_support(coaching), "reframe": _student_reframe(coaching),
            "final_proposal": bool(validated and coaching.get("final_proposal")),
            # The engine adds frames only to the first question of a conversation.
            "question_frames": [f for f in coaching.get("question_frames") or [] if isinstance(f, str)][:2],
            "evidence_refs": [{"page": r.get("page")} for r in coaching.get("evidence_refs", []) if isinstance(r, dict)],
        }
    level = _level(coaching)
    return {
        **_reply_fields(coaching),
        "mode": coaching.get("mode"),
        "question_level": None if level == UNASSESSED else coaching.get("question_level"),
        "level": level,
        "follow_up_question": coaching.get("follow_up_question"),
        "feedback": coaching.get("feedback"),
        # Why the level, and fill-in frames for the next question: only from a validated model
        # decision (an unassessed question has no level to explain).
        "level_reason": coaching.get("level_reason") if level != UNASSESSED else None,
        "question_frames": [f for f in coaching.get("question_frames") or [] if isinstance(f, str)][:2]
                           if level != UNASSESSED else [],
        "evidence_refs": [{"page": r.get("page")} for r in coaching.get("evidence_refs", []) if isinstance(r, dict)],
        "level_visible": True,
        "reflection": coaching.get("reflection"), "thread": _student_thread(coaching.get("thread")),
        "growth_summary": coaching.get("growth_summary"),
    }


def _student_level(level):
    return level if level_visible() else None


def _coaching_history(db, row: SessionQuestion) -> dict:
    """Earlier turns of the question being revised, from the server's own records only."""
    try:
        before = json.loads(row.latest_coaching_json or "{}")
    except ValueError:
        before = {}
    # One round trip for every student utterance of this question, first-asked text first.
    first_q = select(Question.text.label("text"), literal(0).label("o"), Question.created_at.label("at"),
                     literal("").label("rid")).where(Question.id == row.question_id)
    revisions = select(Revision.text, literal(1), Revision.created_at, Revision.id).where(
        Revision.question_id == row.question_id)
    texts = [r[0] for r in db.execute(union_all(first_q, revisions).order_by("o", "at", "rid")).all()]
    if not texts:
        texts = [row.latest_text]
    first, turns = texts[0], len(texts) - 1
    history = {"first_question": first or row.latest_text, "previous_question": row.latest_text,
               "turn": turns + 2}
    if isinstance(before, dict) and before.get("mode") == "MODEL_VALIDATED":
        history["previous_follow_up"] = before.get("follow_up_question")
        history["previous_level"] = before.get("question_level")
    if thinking_enabled():
        history.update(_thinking_history(texts, before))
    # Turns in a row, up to now, that the judgment read as "lack of understanding" (the reply may help more each time).
    lack = 0
    for entry in reversed(_turn_log(before)):
        if entry.get("cat") != "lack_of_understanding":
            break
        lack += 1
    history["lack_streak"] = lack
    return {k: v for k, v in history.items() if v}


TURN_LOG_LIMIT = 60


def _turn_log(coaching) -> list:
    log = coaching.get("turn_log") if isinstance(coaching, dict) else None
    return [t for t in log if isinstance(t, dict)][-TURN_LOG_LIMIT:] if isinstance(log, list) else []


def _thinking_history(texts: list[str], latest: dict) -> dict:
    """Spec §11: the whole conversation as turns (student words, coach question), from the
    server's own records only: questions/revisions for the student's words and the turn log kept
    in the stored coaching for what the coach did. Older rows without a log still get their texts."""
    log = _turn_log(latest)
    offset = len(texts) - len(log)  # log entries belong to the latest turns
    turns, stages, activities = [], [], []
    reframed = False
    for index, text in enumerate(texts):
        entry = log[index - offset] if 0 <= index - offset < len(log) else {}
        coach = entry.get("follow_up")
        if coach is None and index == len(texts) - 1 and isinstance(latest, dict):
            coach = latest.get("follow_up_question")
        turns.append({"student": text, **({"coach": coach} if coach else {})})
        if entry.get("stage"):
            stages.append(entry["stage"])
        activities.extend(a for a in entry.get("act") or [] if isinstance(a, str))
        reframed = reframed or bool(entry.get("reframe"))
    streak = 0
    for entry in reversed(log):
        if not entry.get("stuck"):
            break
        streak += 1
    concern = 0  # trailing turns in which the coach flagged a misconception
    for entry in reversed(log):
        if entry.get("concern") != "misconception":
            break
        concern += 1
    return {"turns": turns, "stages": stages, "stuck_streak": streak,
            "activities": activities, "concern_streak": concern, "reframed": reframed}


def _with_journey(db, s: ClassSession, coaching: dict, student_id: str | None, row_id: str | None) -> dict:
    """The ride of this student in this class so far, with this turn on it (spec 4.5): every turn of every one of
    their questions in this class, in the order they were asked, walked turn by turn. A question turn adds its
    meters and one to the question count; a non-question turn adds nothing; after the 10th question nothing is
    added. Turns are read from the stored `turns` lists, so no column is needed. One query for the other rows.
    A turn without a judgment has no ride and adds nothing."""
    turns = coaching.get("turns")
    if not isinstance(coaching.get("judgment"), dict) or not turns or student_id is None:
        return coaching
    others = db.query(SessionQuestion.latest_coaching_json).filter(
        SessionQuestion.session_id == s.id, SessionQuestion.student_id == student_id)
    if row_id is not None:
        others = others.filter(SessionQuestion.id != row_id)
    categories = []
    for (raw,) in others.order_by(SessionQuestion.created_at, SessionQuestion.id):
        try:
            stored = json.loads(raw or "{}")
        except ValueError:
            continue
        earlier = stored.get("turns") if isinstance(stored, dict) else None
        if isinstance(earlier, list):
            categories += [t.get("category") for t in earlier if isinstance(t, dict)]
    ride = qc.walk(categories + [t.get("category") for t in turns])
    return {**coaching, "gained_m": ride["turns"][-1]["gain_m"],
            "ride": {"distance_m": ride["distance_m"], "questions": ride["questions"], "goal": ride["goal"],
                     "arrived": ride["arrived"]}}


def _with_turn(db, s: ClassSession, coaching: dict, previous: dict | None, student_id: str | None = None,
               row_id: str | None = None) -> dict:
    """Append this turn to the coach's turn log (stored with the coaching, one query for the ride).
    Only stages and the coach's own question are kept."""
    coaching = _with_judged_turn(coaching, previous)
    coaching = _with_journey(db, s, coaching, student_id, row_id)
    if not thinking_enabled():
        return coaching
    log = _turn_log(previous)
    validated = coaching.get("mode") == "MODEL_VALIDATED"
    thread = coaching.get("thread") if validated and isinstance(coaching.get("thread"), dict) else None
    entry = {"follow_up": coaching.get("follow_up_question"), "stage": (thread or {}).get("stage"),
             "stuck": bool(coaching.get("stuck_support")),
             # How this turn's answer came about: model / model_retry / fallback / ledger, and why it fell back.
             "path": coaching.get("path"),
             "ground": coaching.get("grounding_state"), "fail": coaching.get("fail"),
             "ctx": bool(coaching.get("contextual"))}
    # What the category judgment said and where it came from: codes and numbers only (spec 4.7).
    judgment = coaching.get("judgment")
    if isinstance(judgment, dict):
        entry.update({"cat": judgment.get("category"), "tier": judgment.get("tier"),
                      "adv": bool(judgment.get("advance")), "jsrc": coaching.get("judge_source")})
        spent = coaching.get("judge_seen")
        if isinstance(spent, dict) and isinstance(spent.get("ms"), int):
            entry["jms"] = min(max(spent["ms"], 0), 600_000)
            entry["jcalls"] = min(max(int(spent.get("calls") or 0), 0), 9)
    # The reply call (spec 4.7): its time, calls and model are the model_observability keys below; here its
    # soft-flag codes and a status when the turn has no reply. Codes and numbers only.
    if isinstance(coaching.get("soft_flags"), list):
        entry["sf"] = [f for f in coaching["soft_flags"] if isinstance(f, str)][:8]
    if isinstance(coaching.get("status"), str):
        entry["status"] = coaching["status"][:24]
    # Every rule that turned an attempt away this turn, also when the retry passed (a replayed decision
    # carries the original turn's codes, so it is not counted again).
    # Form slips that were repaired, and the names of keys the model left out or added (never values).
    if isinstance(coaching.get("repairs"), list):
        entry["rp"] = [r for r in coaching["repairs"] if isinstance(r, str)][:8]
    keys = coaching.get("schema_keys")
    if isinstance(keys, dict):
        entry["sk"] = [f"{kind}:{name}" for kind in ("missing", "extra") for name in (keys.get(kind) or [])
                       if isinstance(name, str)][:8]
    rejected = coaching.get("rejected")
    if entry["path"] != "ledger" and isinstance(rejected, list):
        entry["rej"] = [r for r in rejected if isinstance(r, str)][:4]
    # How long the model took, whether a timeout was retried, and which model answered (operators only).
    seen = coaching.get("model_observability")
    if entry["path"] != "ledger" and isinstance(seen, dict):
        if isinstance(seen.get("ms"), int) and seen["ms"] > 0:
            entry["ms"] = min(seen["ms"], 600_000)
        if isinstance(seen.get("calls"), int) and seen["calls"] > 1:
            entry["calls"] = min(seen["calls"], 999)   # the model was called again after a timeout or a transient error
        if isinstance(seen.get("model"), str) and seen["model"] not in ("", "unknown"):
            entry["mdl"] = seen["model"][:40]
    if validated and thread:
        progress = thread.get("progress") if isinstance(thread.get("progress"), dict) else {}
        support = coaching.get("support") if isinstance(coaching.get("support"), dict) else {}
        entry.update({"act": thread.get("activities"), "concern": thread.get("concern"),
                      "chg": progress.get("change"), "reframe": bool(thread.get("reframe")),
                      "sup": support.get("type"), "sup_no": coaching.get("support_dropped"),
                      "drift": bool(coaching.get("drift")), "soft": coaching.get("soft_flags")})
    elif coaching.get("reframe") or coaching.get("drift"):  # a fallback still closes / returns to the first question
        entry.update({"reframe": bool(coaching.get("reframe")), "drift": bool(coaching.get("drift"))})
    return {**coaching, "turn_log": (log + [{k: v for k, v in entry.items() if v}])[-TURN_LOG_LIMIT:]}


def _stored_anchor(db, row) -> dict | None:
    """The passage the student picked when asking, for a revision (already loaded by has_anchor)."""
    if not fit.has_anchor(db, row.id):  # answered once per request; a missing anchor costs no second query
        return None
    found = db.get(QuestionAnchor, row.id)
    try:
        quote = json.loads(found.location).get("quote", "").strip() if found else ""
    except ValueError:
        quote = ""
    return {"page": None, "quote": quote} if quote else None


def _judge_history(history: dict | None) -> list[tuple[str, str]]:
    """Earlier turns as (speaker, text) pairs for the judgment call, from the server's own records only."""
    if not history:
        return []
    turns = history.get("turns")
    pairs = []
    if isinstance(turns, list):
        for turn in turns:
            if isinstance(turn, dict):
                pairs += [(who, turn[key]) for who, key in (("학생", "student"), ("코치", "coach"))
                          if isinstance(turn.get(key), str) and turn[key].strip()]
        return pairs
    for who, key in (("학생", "previous_question"), ("코치", "previous_follow_up")):
        if isinstance(history.get(key), str) and history[key].strip():
            pairs.append((who, history[key]))
    return pairs


def _with_judged_turn(coaching: dict, previous: dict | None) -> dict:
    """Append this turn's {category, advanced} to the turns list stored with the coaching (spec 4.5).
    Stored only: the distance is added up and shown in a later stage. A turn without a judgment adds nothing."""
    earlier = previous.get("turns") if isinstance(previous, dict) else None
    turns = [t for t in earlier if isinstance(t, dict)] if isinstance(earlier, list) else []
    judgment = coaching.get("judgment")
    if isinstance(judgment, dict):
        turns = turns + [{"category": judgment.get("category"), "advanced": bool(judgment.get("advance"))}]
    return {**coaching, "turns": turns} if turns else coaching


def _coach(db, s: ClassSession, user: User, text: str, history: dict | None = None, anchor: dict | None = None) -> dict:
    # One round trip for the material, the course and its owner; kept for the rest of the
    # request so the suitability check reads them from the identity map.
    found = (db.query(Material, Course, User)
             .select_from(Material)
             .join(Course, Course.id == s.course_id)
             .outerjoin(User, User.id == Course.created_by)
             .filter(Material.id == s.material_id).first())
    if not found:
        raise HTTPException(404, "Session material not found")
    m, c, owner = found
    keep(db, m, c, owner)
    profile = session_profile(db, s.id)
    objective = coaching_payload(profile) if profile else None
    with private_store.material_workspace(m) as out:
        fingerprint = nit.evidence_fingerprint(out)
        context = {"material": m.id, "material_sha256": m.sha256, "evidence": fingerprint}
        if anchor and anchor.get("quote"):
            # Same words, different selected passage: a different decision.
            context["passage"] = hashlib.sha256(f"{anchor.get('page')}|{anchor['quote']}".encode()).hexdigest()[:24]
        if history:
            # The same revision after a different conversation is a different decision.
            context["conversation"] = hashlib.sha256(json.dumps(history, ensure_ascii=False, sort_keys=True)
                                                     .encode()).hexdigest()[:32]
        # Judgment first (rebuild stage 2): which of the 20 categories this remark is. An identical remark in the
        # same context gets the recorded judgment without a model call. A guest class, or a deployment without a
        # model, has no judgment ("판정 보류"): nothing is recorded and the row keeps the unassessed level.
        # If the model cannot judge it, nothing is stored and the student sends it again (spec 4.6).
        guest_class = bool(owner and is_guest(owner))
        judge_policy = judgments.judgment_policy()
        # Context of a judgment (spec 4.3): the lesson (material and its signed evidence), the passage the student
        # picked, and the conversation. Course policy and objective profile do not change which category it is.
        judge_key = judgments.key_for(judgments.JUDGMENT, judge_policy, context, text)
        verdict = judgments.recall(db, judge_key)
        judge_source = "ledger" if verdict is not None else None
        judge_seen = None
        use_model = not guest_class and nit.model_gateway() is not None
        if verdict is None and use_model:
            try:
                decision, judge_seen = nit.judge_question(text, _judge_history(history), anchor.get("quote") if anchor else None)
            except nit.JudgeUnavailable as exc:
                # Codes and counts only: never the student's words (invariant 3).
                _log.warning("judge_failed code=%s calls=%s ms=%s", exc.code, exc.attempts, exc.elapsed_ms)
                raise HTTPException(503, JUDGE_FAILED_MESSAGE) from None
            proposal = judgments.judgment_decision(decision)
            verdict = judgments.record(db, judge_key, judgments.JUDGMENT, judge_policy, proposal)
            judge_source = "model" if verdict == proposal else "ledger"
        try:
            options = {"objective": objective} if objective else {}
            if history:
                options["history"] = history
            if thinking_enabled():
                options["thinking"] = True
            if anchor and anchor.get("quote"):
                options["anchor"] = anchor
            coaching = nit.coach_question(out, user.id, text, c.policy, c.teacher_approved, use_model=use_model,
                                          judgment=verdict, spent_ms=(judge_seen or {}).get("ms", 0), **options)
        except nit.ReplyUnavailable as exc:
            if exc.code != "reply_no_model":
                # The judgment above is already recorded (it holds whatever happens to the reply), but this turn
                # moves nothing: the student sends it again. Codes and counts only (invariant 3).
                _log.warning("reply_failed code=%s calls=%s ms=%s", exc.code, exc.attempts, exc.elapsed_ms)
                raise HTTPException(503, REPLY_FAILED_MESSAGE) from None
            # No model (a guest class, or a deployment without one): no reply is made up. The turn carries a status
            # and no sentence of the coach; the screen words it (spec 4.6 and 8.3, U4 assumed).
            coaching = {"mode": "NO_MODEL", "status": "no_model", "reply": None, "follow_up_question": None}
    coaching = {**coaching, "judgment": verdict, "judge_policy": judge_policy,
                "judge_source": judge_source, "judge_seen": judge_seen, "reply_policy": nit.reply_policy_version()}
    if profile:
        # Coaching logs record the profile version so results can be reviewed with the same settings.
        coaching = {**coaching, "objective_profile": {"id": profile.id, "version": profile.version}}
    return coaching


def _iso(dt):
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _public_session(db, s: ClassSession, faculty=False) -> dict:
    return _public_sessions(db, [s], faculty)[0]


def _public_sessions(db, sessions, faculty=False) -> list[dict]:
    """Session summaries with a fixed number of queries, however many questions exist."""
    if not sessions:
        return []
    ids = [s.id for s in sessions]
    titles = dict(db.query(Course.id, Course.title)
                  .filter(Course.id.in_({s.course_id for s in sessions})).all())
    stats = {}
    if faculty:
        participants = dict(db.query(SessionParticipant.session_id, func.count())
                            .filter(SessionParticipant.session_id.in_(ids))
                            .group_by(SessionParticipant.session_id).all())
        submitted = SessionQuestion.submitted.is_(True)

        def submitted_where(condition):
            return func.coalesce(func.sum(case((and_(submitted, condition), 1), else_=0)), 0)

        # A question whose original row is missing counts as unrevised, as before.
        rows = (db.query(SessionQuestion.session_id,
                         submitted_where(true()),
                         submitted_where(SessionQuestion.level == "deep"),
                         submitted_where(and_(Question.id.isnot(None),
                                              SessionQuestion.latest_text != Question.text)),
                         submitted_where(SessionQuestion.projected_at.isnot(None)))
                .outerjoin(Question, Question.id == SessionQuestion.question_id)
                .filter(SessionQuestion.session_id.in_(ids))
                .group_by(SessionQuestion.session_id).all())
        counts = {row[0]: [int(value) for value in row[1:]] for row in rows}
        for session_id in ids:
            total, deep, revised, projected = counts.get(session_id, (0, 0, 0, 0))
            stats[session_id] = {"participants": participants.get(session_id, 0),
                                 "questions_submitted": total, "questions_deep": deep,
                                 "questions_revised": revised, "questions_projected": projected}
    opened = {row.session_id for row in db.query(SessionChatAccess.session_id)
              .filter(SessionChatAccess.session_id.in_(ids), SessionChatAccess.open.is_(True))}
    browsable = dict(db.query(SessionPageAccess.session_id, SessionPageAccess.pages)
                     .filter(SessionPageAccess.session_id.in_(ids)))
    # The learning objective the faculty approved for this class (the version the class opened with):
    # the sentence only, shown to students above the lesson. Evidence, support and guidelines stay private.
    objectives = dict(db.query(SessionObjectiveProfile.session_id, ObjectiveProfile.objective)
                      .join(ObjectiveProfile, ObjectiveProfile.id == SessionObjectiveProfile.profile_id)
                      .filter(SessionObjectiveProfile.session_id.in_(ids)))
    result = []
    for s in sessions:
        data = {"id": s.id, "course_id": s.course_id, "course_title": titles.get(s.course_id, ""),
                "status": s.status, "chat_open": s.status != "CLOSED" and s.id in opened,
                "browse_pages": json.loads(browsable.get(s.id, "[]")) if s.status != "CLOSED" else [],
                "learning_objective": objectives.get(s.id),
                "created_at": _iso(s.created_at), "closed_at": _iso(s.closed_at)}
        if faculty:
            item = stats[s.id]
            data.update({
                "join_code": s.join_code if s.status != "CLOSED" else None,
                "material_id": s.material_id,
                "participants": item["participants"],
                "questions_submitted": item["questions_submitted"],
                "questions_deep": item["questions_deep"],
                "questions_revised": item["questions_revised"],
                "questions_projected": item["questions_projected"],
                "projected_id": s.projected_id,
            })
        result.append(data)
    return result


def _original_text(db, row: SessionQuestion) -> str:
    return _original_texts(db, [row])[row.question_id]


def _original_texts(db, rows) -> dict[str, str]:
    """First-asked text for each question, read in bounded batches instead of per row."""
    wanted = list({row.question_id for row in rows})
    found = {}
    for start in range(0, len(wanted), 500):
        found.update(db.query(Question.id, Question.text)
                     .filter(Question.id.in_(wanted[start:start + 500])).all())
    return {row.question_id: found.get(row.question_id, row.latest_text) for row in rows}


def _board_item(db, row: SessionQuestion, originals: dict[str, str] | None = None) -> dict:
    original = (originals if originals is not None else _original_texts(db, [row]))[row.question_id]
    return {"id": row.id, "level": row.level, "level_label": LEVEL_LABEL[row.level],
            "text": row.latest_text,
            "original": original if original != row.latest_text else None,
            "submitted_at": _iso(row.submitted_at), "hidden": row.hidden,
            "projected": row.projected_at is not None}


# ---------- join throttling (per-process, best effort) ----------

_FAILED_JOINS: dict[str, deque] = defaultdict(deque)
JOIN_FAIL_WINDOW = 60.0
JOIN_FAIL_LIMIT = 10


def _throttle(request: Request):
    key = request.client.host if request.client else "unknown"
    q = _FAILED_JOINS[key]
    t = time.monotonic()
    while q and t - q[0] > JOIN_FAIL_WINDOW:
        q.popleft()
    if len(q) >= JOIN_FAIL_LIMIT:
        raise HTTPException(429, "Too many attempts; wait a minute")
    return key, q


# ---------- faculty endpoints ----------

@router.post("/courses/{course_id}/sessions", status_code=201)
def open_session(course_id: str, data: OpenSession, background_tasks: BackgroundTasks, db: Session = Depends(session), user: User = Depends(actor)):
    require_course(db, course_id, user, "faculty")
    c = db.get(Course, course_id)
    m = db.get(Material, data.material_id)
    if not c or not m or m.course_id != course_id:
        raise HTTPException(404, "Material not found")
    if c.policy == "PROHIBITED" or (c.policy != "PERMITTED" and not c.teacher_approved):
        raise HTTPException(409, "Allow AI question coaching for this course before opening a session")
    with private_store.material_workspace(m) as out:
        if nit.verified_count(out) <= 0:
            raise HTTPException(409, "Approve evidence for this material before opening a session")
    require_preview(m)
    pages = visible_pages(m)
    if not pages:
        raise HTTPException(422, "No visible pages are available")
    first = pages[0]
    total, content = build_snapshot(m, first)
    db.expunge(m)
    for old in db.query(ClassSession).filter(ClassSession.course_id == course_id,
                                             ClassSession.status != "CLOSED").all():
        old.status = "CLOSED"
        old.closed_at = now()
    s = ClassSession(course_id=course_id, material_id=m.id, join_code=_new_code(db), created_by=user.id)
    db.add(s)
    db.flush()
    first_slide = LiveSlide(session_id=s.id, page=first, total=total, version=uid(), content=json.dumps(content))
    db.add(first_slide)
    # The class keeps the material's latest approved objective profile version;
    # without one, coaching follows the existing default flow.
    profile = link_latest_profile(db, s.id, m.id)
    fit.fix_policy(db, s.id)
    _audit(db, user.id, course_id, "session_opened", m.id,
           detail=f"objective_profile_version={profile.version}" if profile else "")
    db.commit()
    background_tasks.add_task(warm_live_pages, m, pages)
    return {**_public_session(db, s, faculty=True),
            "objective_profile": {"id": profile.id, "version": profile.version} if profile else None,
            "initial_live": {"status": s.status, "slide": {**_slide_metadata(first_slide), "visible_pages": pages},
                             "index": []}}


@router.delete("/courses/{course_id}")
def delete_course(course_id: str, db: Session = Depends(session), user: User = Depends(actor)):
    """Faculty remove a course from 내 수업. Open classes end first; rows are kept."""
    require_course(db, course_id, user, "faculty")
    if not db.get(Course, course_id):
        raise HTTPException(404, "Course not found")
    ended = []
    for s in (db.query(ClassSession).filter(ClassSession.course_id == course_id, ClassSession.status != "CLOSED")
              .with_for_update().all()):
        s.status, s.closed_at = "CLOSED", now()
        ended.append(s.id)
    db.add(CourseDeletion(course_id=course_id, deleted_by=user.id))
    _audit(db, user.id, course_id, "course_deleted", detail=f"closed_sessions={len(ended)}")
    db.commit()
    for session_id in ended:
        notify(session_id)
    return {"deleted": True, "closed_sessions": len(ended)}


@router.get("/courses/{course_id}/sessions")
def list_sessions(course_id: str, db: Session = Depends(session), user: User = Depends(actor)):
    require_course(db, course_id, user, "faculty")
    rows = (db.query(ClassSession).filter_by(course_id=course_id)
            .order_by(ClassSession.created_at.desc()).limit(50).all())
    return {"items": _public_sessions(db, rows, faculty=True)}


@router.get("/sessions/{session_id}")
def get_session(session_id: str, db: Session = Depends(session), user: User = Depends(actor)):
    s = _session_or_404(db, session_id)
    member = db.query(Member).filter_by(course_id=s.course_id, user_id=user.id).first()
    if not member:
        raise HTTPException(403, "Course access denied")
    return _public_session(db, s, faculty=member.role == "faculty")


@router.put("/sessions/{session_id}/state")
def set_state(session_id: str, data: SessionState, db: Session = Depends(session), user: User = Depends(actor)):
    s = _faculty_session(db, session_id, user)
    db.refresh(s, with_for_update=True)
    if s.status == "CLOSED":
        raise HTTPException(409, "Session already closed")
    s.status = data.status
    if data.status == "CLOSED":
        s.closed_at = now()
        presence.forget_session(s.id)
    _audit(db, user.id, s.course_id, "session_" + data.status.lower(), s.material_id)
    db.commit()
    notify(s.id)
    return _public_session(db, s, faculty=True)


@router.put("/sessions/{session_id}/chat")
def set_chat_access(session_id: str, data: ChatAccess, db: Session = Depends(session), user: User = Depends(actor)):
    """Faculty unlock or lock the students' question chat for this class."""
    s = _faculty_session(db, session_id, user)
    db.refresh(s, with_for_update=True)
    if s.status == "CLOSED":
        raise HTTPException(409, "Session already closed")
    row = db.get(SessionChatAccess, s.id)
    if row is None:
        row = SessionChatAccess(session_id=s.id, open=data.open, changed_by=user.id)
        db.add(row)
    elif row.open != data.open:
        row.open, row.changed_by, row.changed_at = data.open, user.id, now()
    _audit(db, user.id, s.course_id, "chat_opened" if data.open else "chat_locked", s.material_id)
    db.commit()
    notify(s.id)
    return _public_session(db, s, faculty=True)


@router.put("/sessions/{session_id}/browse")
def set_browse_pages(session_id: str, data: PageAccess, db: Session = Depends(session), user: User = Depends(actor)):
    """Faculty choose which material pages students may open apart from the live page."""
    s = _faculty_session(db, session_id, user)
    material = db.get(Material, s.material_id)
    visible = visible_pages(material)
    db.refresh(s, with_for_update=True)
    if s.status == "CLOSED":
        raise HTTPException(409, "Session already closed")
    if data.upto_current:
        slide = db.get(LiveSlide, s.id)
        if slide is None:
            raise HTTPException(409, "No page is being shared yet")
        pages = [page for page in visible if page <= slide.page]
    else:
        pages = visible if data.all else sorted(set(data.pages))
    outside = sorted(set(pages) - set(visible))
    if outside:
        raise HTTPException(422, {"code": "PAGES_NOT_AVAILABLE", "pages": outside[:20]})
    row = db.get(SessionPageAccess, s.id)
    if row is None:
        db.add(SessionPageAccess(session_id=s.id, pages=json.dumps(pages), changed_by=user.id))
    else:
        row.pages, row.changed_by, row.changed_at = json.dumps(pages), user.id, now()
    _audit(db, user.id, s.course_id, "browse_pages_set", s.material_id, detail=f"pages={len(pages)}")
    db.commit()
    notify(s.id)
    return {**_public_session(db, s, faculty=True), "visible_pages": visible}


@router.get("/sessions/{session_id}/browse/{page}")
def browse_page(session_id: str, page: int, db: Session = Depends(session),
                credentials: HTTPAuthorizationCredentials | None = Depends(scheme)):
    """One page a student may open on their own; faculty may open any visible page."""
    _, current, faculty = _live_reader(db, credentials, session_id)
    if current.status == "CLOSED":
        raise HTTPException(409, "Class has ended")
    material = db.get(Material, current.material_id)
    allowed = visible_pages(material) if faculty else browse_pages(db, session_id)
    if page not in allowed:
        raise HTTPException(403, "This page is not open for browsing")
    db.expunge(material)
    db.rollback()
    return _pdf_response(page_pdf(material, page))


def _live_reader(db, credentials, session_id, *, include_page=False):
    claims = decode_token(credentials)
    # One round trip for access and everything a poll shows besides the question index:
    # the live slide, the chat switch and the pages open for browsing.
    query = (
        select(User, ClassSession, Member.role, SessionParticipant.user_id,
               SessionChatAccess.open, SessionPageAccess.pages, LiveSlide)
        .select_from(User)
        .outerjoin(ClassSession, ClassSession.id == session_id)
        .outerjoin(Member, (Member.course_id == ClassSession.course_id) & (Member.user_id == User.id))
        .outerjoin(SessionParticipant,
                   (SessionParticipant.session_id == ClassSession.id) & (SessionParticipant.user_id == User.id))
        .outerjoin(SessionChatAccess, SessionChatAccess.session_id == ClassSession.id)
        .outerjoin(SessionPageAccess, SessionPageAccess.session_id == ClassSession.id)
        .outerjoin(LiveSlide, LiveSlide.session_id == ClassSession.id)
        .options(undefer(LiveSlide.content))
        .where(User.id == claims["sub"])
    )
    if include_page:
        query = (query.add_columns(Material)
                 .outerjoin(Material, Material.id == ClassSession.material_id))
    row = db.execute(query).one_or_none()
    if row is None or not row[0].active:
        raise HTTPException(401, "Inactive or unknown user")
    user, current, member_role, participant, chat, pages, slide, *material = row
    keep(db, slide)  # _snapshot reads it from the identity map
    db.info[LIVE_FLAGS] = (session_id, bool(chat), json.loads(pages) if pages else [])
    page_data = (slide, *material) if include_page else ()
    scoped = claims.get("scope") is not None or user.email.endswith("@join.question-up.local")
    if scoped:
        if claims.get("scope") != "classroom" or not claims.get("session_id"):
            raise HTTPException(403, "Session-scoped authentication required")
        if claims["session_id"] != session_id:
            raise HTTPException(403, "Token belongs to a different session")
        if participant is None:
            raise HTTPException(403, "Not a participant of this session")
    if current is None:
        raise HTTPException(404, "Session not found")
    faculty = member_role == "faculty"
    if not faculty:
        if member_role is None or (member_role != "student" and user.role != "admin"):
            raise HTTPException(403, "Course access denied")
        if participant is None:
            raise HTTPException(403, "Not a participant of this session")
    return user, current, faculty, *page_data


def _read_live(request, credentials, session_id, version, cursor, queued, *, access_only=False, inline_page=False, partial_page=False):
    # Keep checkout, authorization and release on one worker. A parked poll must
    # not hold a connection while it queues for a worker to build its response.
    record_phase(request, "worker_queue", queued)
    started = time.perf_counter()
    with LiveReadSession() as db:
        try:
            user, current, faculty, *page_data = _live_reader(db, credentials, session_id, include_page=inline_page)
        except DBAPIError as exc:
            # Delivery pools are not pre-pinged; replace a connection the server closed.
            if not exc.connection_invalidated:
                raise
            db.close()
            user, current, faculty, *page_data = _live_reader(db, credentials, session_id, include_page=inline_page)
        record_phase(request, "auth", started)
        if not faculty and current.status != "CLOSED":
            presence.touch(session_id, user.id)  # in memory: costs no query
        started = time.perf_counter()
        if access_only:
            return
        if partial_page and not faculty and current.status == "OPEN" and page_data:
            current_slide, material = page_data
            if current_slide is not None and current_slide.version != version:
                slide = _student_slide(_slide_metadata(current_slide, version))
                prepared = cached_live_page(material, slide["page"]) if slide.get("pdf") else None
                if prepared and len(prepared) <= MAX_INLINE_PAGE_BYTES:
                    record_phase(request, "partial_page", started)
                    return {"status": current.status, "slide": slide, "partial": True}, prepared
        result = _snapshot(db, current, user, faculty, version, cursor)
        record_phase(request, "snapshot", started)
        slide = result["slide"]
        if inline_page and not faculty and slide and slide["version"] != version and slide.get("pdf"):
            _, material = page_data
            prepared = cached_live_page(material, slide["page"])
            if prepared is not None and len(prepared) <= MAX_INLINE_PAGE_BYTES:
                return result, prepared
        return result, None


@router.get("/sessions/{session_id}/live")
async def live_snapshot(session_id: str, request: Request, response: Response, version: str = "",
                        after: str | None = None, index_version: str = "", cursor: str | None = None,
                        inline_page: bool = False, partial_page: bool = False,
                        credentials: HTTPAuthorizationCredentials | None = Depends(scheme)):
    if after is not None and after == revision(session_id) and (cursor is None or cursor == version):
        await run_in_threadpool(_read_live, request, credentials, session_id, version, cursor, time.perf_counter(), access_only=True)
        started = time.perf_counter()
        await wait_for_update(session_id, after)
        record_phase(request, "poll_wait", started)
    stamp = revision(session_id)
    snapshot, pdf = await run_in_threadpool(
        _read_live, request, credentials, session_id, version, cursor, time.perf_counter(), inline_page=inline_page,
        partial_page=partial_page and inline_page and bool(version) and after is not None and cursor is None,
    )
    response.headers["Cache-Control"] = "no-store"
    result = {**snapshot, "revision": stamp}
    if "index" in snapshot:
        index_stamp = hashlib.sha256(json.dumps(snapshot["index"], ensure_ascii=False).encode()).hexdigest()
        if index_version == index_stamp:
            del result["index"]
        result["index_version"] = index_stamp
    if pdf is not None:
        metadata = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode()
        # Four-byte big-endian metadata length, UTF-8 JSON, then one raw PDF page.
        return Response(b"".join((len(metadata).to_bytes(4, "big"), metadata, pdf)),
                        media_type=LIVE_PAGE_CONTENT_TYPE,
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
    return result


# Students receive only what the current page needs. Neighbour page numbers and
# past transitions are faculty navigation data; text/image are the current
# page's legacy non-PDF content.
STUDENT_SLIDE_FIELDS = frozenset({"page", "total", "version", "sequence", "pdf", "text", "image"})


def _student_slide(metadata):
    if metadata is None:
        return None
    return {key: value for key, value in metadata.items() if key in STUDENT_SLIDE_FIELDS}


def _slide_metadata(slide, version=""):
    if slide is None:
        return None
    metadata = {"page": slide.page, "total": slide.total, "version": slide.version}
    content = json.loads(slide.content)
    if version != slide.version:
        metadata.update(content)
    elif "sequence" in content:
        metadata["sequence"] = content["sequence"]
    return metadata


def _snapshot(db, current, user, faculty, version, cursor=None):
    session_id = current.id
    if current.status == "CLOSED":
        return {"status": current.status, "chat_open": False, "browse_pages": [], "slide": None, "index": []}
    slide = db.get(LiveSlide, session_id, options=[undefer(LiveSlide.content)])
    query = db.query(SessionQuestion.id, SessionQuestion.level, QuestionSlide.page,
                     SessionQuestion.latest_text, QuestionAnchor.location).join(
        QuestionSlide, QuestionSlide.question_id == SessionQuestion.id
    ).outerjoin(QuestionAnchor, QuestionAnchor.question_id == SessionQuestion.id).filter(
        SessionQuestion.session_id == session_id, SessionQuestion.level != UNASSESSED,
    )
    if faculty:
        query = query.filter(SessionQuestion.submitted.is_(True), SessionQuestion.hidden.is_(False))
    else:
        query = query.filter(SessionQuestion.student_id == user.id)
    order_time = SessionQuestion.submitted_at if faculty else SessionQuestion.created_at
    index = [{"id": row.id, "level": row.level if faculty or level_visible() else None,
              "page": row.page, "text": row.latest_text,
              "anchor": json.loads(row.location) if row.location else None}
             for row in query.order_by(order_time, SessionQuestion.id).limit(500)]
    snapshot = _slide_metadata(slide, version)
    if not faculty:
        snapshot = _student_slide(snapshot)
    if faculty and snapshot and snapshot.get("pdf"):
        snapshot["visible_pages"] = visible_pages(db.get(Material, current.material_id))
    transitions = []
    # Past transitions let the presenter's view catch up; students follow the current page only.
    if faculty and cursor and slide and cursor != slide.version:
        history = db.query(LiveTransition).filter_by(session_id=session_id)
        prior = history.filter_by(version=cursor).first()
        latest = history.filter_by(version=slide.version).first()
        if prior and latest:
            transitions = [_slide_metadata(item) for item in history.filter(
                LiveTransition.position > prior.position,
                LiveTransition.position <= latest.position,
            ).order_by(LiveTransition.position).limit(32)]
    flags = db.info.get(LIVE_FLAGS)
    chat, browse = (flags[1], flags[2]) if flags and flags[0] == session_id else \
        (chat_open(db, session_id), browse_pages(db, session_id))
    return {"status": current.status, "chat_open": chat,
            "browse_pages": browse, "slide": snapshot, "index": index,
            "transitions": transitions}


@router.get("/sessions/{session_id}/live/document")
def live_document(session_id: str, db: Session = Depends(session), user: User = Depends(actor)):
    current = _faculty_session(db, session_id, user)
    if current.status == "CLOSED":
        raise HTTPException(409, "Class has ended")
    material = db.get(Material, current.material_id)
    pdf = source_pdf(material)
    slide = db.get(LiveSlide, session_id)
    # Bring sessions opened before automatic sharing onto the same page format.
    if slide is None or "after" not in json.loads(slide.content):
        db.refresh(current, with_for_update=True)
        if current.status == "CLOSED":
            raise HTTPException(409, "Class has ended")
        slide = db.get(LiveSlide, session_id, populate_existing=True)
        if slide is None or "after" not in json.loads(slide.content):
            pages = visible_pages(material)
            if not pages:
                raise HTTPException(422, "No visible pages are available")
            number = slide.page if slide and slide.page in pages else pages[0]
            total, content = build_snapshot(material, number)
            db.merge(LiveSlide(session_id=session_id, page=number, total=total, version=uid(),
                               content=json.dumps(content)))
            db.commit()
            notify(session_id)
    return _pdf_response(pdf)


@router.get("/sessions/{session_id}/live/page/{version}")
def live_page(session_id: str, version: str, request: Request, page: int | None = None,
              db: Session = Depends(session),
              credentials: HTTPAuthorizationCredentials | None = Depends(scheme)):
    started = time.perf_counter()
    _, current, faculty, slide, material = _live_reader(db, credentials, session_id, include_page=True)
    record_phase(request, "auth", started)
    started = time.perf_counter()
    if current.status == "CLOSED" or not slide:
        raise HTTPException(409, "This page is no longer being shared")
    historical = slide.version != version
    if historical and not faculty:
        # Students receive the page being shared now; a stale version refetches the latest state.
        raise HTTPException(409, "This page is no longer being shared")
    if historical:
        slide = db.query(LiveTransition).filter_by(session_id=session_id, version=version).first()
        if not slide:
            raise HTTPException(409, "This page is no longer being shared")
    content = json.loads(slide.content)
    if not content.get("pdf"):
        raise HTTPException(404, "No PDF for this page")
    target = slide.page if page is None else page
    if faculty and not historical:
        allowed = (slide.page, content.get("before"), content.get("after"))
    else:
        allowed = (slide.page,)
    if target not in allowed:
        raise HTTPException(403, "This page is outside the active slide window")
    db.expunge(material)
    db.rollback()
    record_phase(request, "lookup", started)
    started = time.perf_counter()
    # One cache read decides both the hit and the bytes returned: checking and
    # then reading again could miss after an eviction and skip the re-check.
    content = cached_live_page(material, target)
    if content is not None:
        record_phase(request, "pdf", started)
        return _pdf_response(content)
    content = page_pdf(material, target)
    record_phase(request, "pdf", started)
    if not faculty:
        # Loading or splitting an uncached page can take long enough for the
        # presenter to move on or for access to be revoked. Re-check before
        # returning bytes; the cached path above answers within the same instant.
        started = time.perf_counter()
        _, current, _, slide, _ = _live_reader(db, credentials, session_id, include_page=True)
        db.rollback()
        if current.status == "CLOSED" or not slide or slide.version != version:
            raise HTTPException(409, "This page is no longer being shared")
        record_phase(request, "recheck", started)
    return _pdf_response(content)


def _pdf_response(content):
    """A PDF from memory (one page) or straight from disk (the whole lesson)."""
    if isinstance(content, (str, os.PathLike)):
        return FileResponse(content, media_type="application/pdf",
                            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                     "Content-Disposition": 'attachment; filename="lesson.pdf"'})
    return Response(content, media_type="application/pdf",
                    headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                             "Content-Disposition": 'attachment; filename="lesson.pdf"'})


# ---------- live publish ----------
# share_slide checks access with a read-only lookup, prepares the page, then
# writes under a row lock on the session. PostgreSQL writes in two pipelined
# round trips; other databases use the ORM. Both write paths re-run the same
# rules below inside the lock, so a class closed or a permission revoked
# after the lookup still blocks the write.

def _require_publisher(claims, active, email, user_role, member_role):
    """Identity and role rules shared by the lookup and both write paths."""
    if not active:
        raise HTTPException(401, "Inactive or unknown user")
    if claims.get("scope") is not None or email.endswith("@join.question-up.local"):
        raise HTTPException(403, "Session token cannot access this endpoint")
    if member_role is None or (member_role != "faculty" and user_role != "admin"):
        raise HTTPException(403, "Course access denied")


def _require_open(status):
    if status == "CLOSED":
        raise HTTPException(409, "Class has ended")


def _replayed_result(previous, snapshots):
    """Return the stored result for a batch already written, or 409 if it was used for other pages.

    `previous` holds the batch's (position, version, page, total, content) rows in position order.
    """
    if [item[2] for item in previous] != [page for page, _, _ in snapshots]:
        raise HTTPException(409, "Batch identifier already used")
    position, version, page, total, content = previous[-1]
    return {"page": page, "total": total, "version": version, **json.loads(content), "sequence": position}


def _require_expected_version(current_version, expected_version):
    if expected_version is not None and (current_version is None or current_version != expected_version):
        raise HTTPException(409, "The shared page changed. Refresh before publishing again.")


def _plan_publish(batch_id, snapshots, last_position, initial):
    """Transition rows to insert and the new live slide, from the locked current state.

    `initial` is the current live slide as (version, page, total, content), or None.
    The first publish also records the opening slide as position 1 so history starts there.
    Returns (rows, slide): rows are (position, version, page, total, encoded content);
    slide is (page, total, version, content dict, encoded content).
    """
    position = last_position or 0
    rows = []
    if position == 0 and initial is not None:
        position = 1
        version, page, total, content = initial
        rows.append((1, version, page, total, content))
    for offset, (page, total, content) in enumerate(snapshots):
        version = f"{batch_id}:{offset}"
        content = {**content, "sequence": position + offset + 1}
        encoded = json.dumps(content, ensure_ascii=False)
        rows.append((position + offset + 1, version, page, total, encoded))
    return rows, (page, total, version, content, encoded)


def _publish_response(slide):
    page, total, version, content, _ = slide
    return {"page": page, "total": total, "version": version, **content}


def _publisher(db, credentials, session_id):
    """Read-only access lookup before the page is prepared; the write re-checks under lock."""
    claims = decode_token(credentials)
    row = db.execute(
        select(User, Member.role, ClassSession, Material)
        .select_from(User)
        .outerjoin(ClassSession, ClassSession.id == session_id)
        .outerjoin(Member, (Member.course_id == ClassSession.course_id) & (Member.user_id == User.id))
        .outerjoin(Material, Material.id == ClassSession.material_id)
        .where(User.id == claims["sub"])
    ).one_or_none()
    if row is None:
        raise HTTPException(401, "Inactive or unknown user")
    user, member_role, current, material = row
    if not user.active:
        raise HTTPException(401, "Inactive or unknown user")
    if claims.get("scope") is not None or user.email.endswith("@join.question-up.local"):
        raise HTTPException(403, "Session token cannot access this endpoint")
    if current is None:
        raise HTTPException(404, "Session not found")
    _require_publisher(claims, user.active, user.email, user.role, member_role)
    return current, material


def _notify_published_page(session_id, material, page, prepared):
    # An in-flight preparation may be queued behind other pages even though
    # this page is already served from cache. Do not delay those students.
    try:
        if cached_live_page(material, page) is None:
            prepared.result(timeout=1.5)
    except Exception:
        pass  # Never hold the notification on a slow storage read.
    notify(session_id)


_PUBLISH_LOCK = "select id from class_sessions where id = %s for update"
_PUBLISH_READ = """
select cs.status, u.active, u.email, u.role, m.role, ls.page, ls.total, ls.version, ls.content,
       (select max(t.position) from live_transitions t where t.session_id = cs.id),
       (select count(*) from live_transitions t
         where t.session_id = cs.id and left(t.version, length(%s)) = %s)
from class_sessions cs
join users u on u.id = %s
left join members m on m.course_id = cs.course_id and m.user_id = u.id
left join live_slides ls on ls.session_id = cs.id
where cs.id = %s"""
_PUBLISH_REPLAYED = ("select position, version, page, total, content from live_transitions "
                     "where session_id = %s and left(version, length(%s)) = %s order by position")
_TRANSITION_INSERT = ("insert into live_transitions (session_id, position, version, page, total, content) "
                      "values (%s, %s, %s, %s, %s, %s)")


def _publish_pipelined(session_id, claims, batch_id, snapshots, expected_version):
    """PostgreSQL publish in two round trips: lock+read, then write+commit.

    The lock statement is queued before the read so the read's snapshot
    follows any earlier publisher.
    """
    import psycopg

    for attempt in (0, 1):
        raw = publish_engine.raw_connection()
        conn = raw.driver_connection
        sent_writes = False
        try:
            # Explicit BEGIN/COMMIT on an autocommit connection: psycopg otherwise
            # waits for its implicit BEGIN, adding a round trip.
            conn.autocommit = True
            with conn.pipeline() as pipe:
                prefix = batch_id + ":"
                conn.execute("begin")
                lock = conn.execute(_PUBLISH_LOCK, (session_id,))
                read = conn.execute(_PUBLISH_READ, (prefix, prefix, claims["sub"], session_id))
                pipe.sync()
                if lock.fetchone() is None:
                    raise HTTPException(404, "Session not found")
                row = read.fetchone()
                if row is None:
                    raise HTTPException(401, "Inactive or unknown user")
                (status, active, email, user_role, member_role,
                 page0, total0, version0, content0, last_position, replayed) = row
                _require_publisher(claims, active, email, user_role, member_role)
                _require_open(status)
                if replayed:
                    previous = conn.execute(_PUBLISH_REPLAYED, (session_id, prefix, prefix)).fetchall()
                    result = _replayed_result(previous, snapshots)
                    conn.execute("rollback")
                    return result, False
                _require_expected_version(version0, expected_version)
                initial = None if version0 is None else (version0, page0, total0, content0)
                rows, slide = _plan_publish(batch_id, snapshots, last_position, initial)
                for position, version, page, total, content in rows:
                    conn.execute(_TRANSITION_INSERT, (session_id, position, version, page, total, content))
                page, total, version, _, encoded = slide
                if initial is None:
                    conn.execute("insert into live_slides (session_id, page, total, version, content) "
                                 "values (%s, %s, %s, %s, %s)", (session_id, page, total, version, encoded))
                else:
                    conn.execute("update live_slides set page = %s, total = %s, version = %s, content = %s "
                                 "where session_id = %s", (page, total, version, encoded, session_id))
                sent_writes = True
                conn.execute("commit")
            return _publish_response(slide), True
        except psycopg.OperationalError:
            # A pooled connection the server dropped fails before any write is sent.
            raw.invalidate()
            if attempt or sent_writes:
                raise
        except BaseException:
            if not conn.closed and conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                conn.execute("rollback")
            raise
        finally:
            if not conn.closed:
                conn.autocommit = False
            raw.close()


def _publish_orm(session_id, claims, batch_id, snapshots, expected_version):
    """Publish through the ORM (SQLite and any non-PostgreSQL database)."""
    with PublishSession() as db:
        transitions = select(LiveTransition).where(LiveTransition.session_id == ClassSession.id)
        last_position = transitions.with_only_columns(func.max(LiveTransition.position)).scalar_subquery()
        replayed = transitions.with_only_columns(func.count()).where(
            LiveTransition.version.startswith(batch_id + ":")).scalar_subquery()
        # Acquire the lock before reading the slide and history so PostgreSQL
        # takes their statement snapshot after any concurrent publisher commits.
        locked = db.execute(select(ClassSession.id).where(ClassSession.id == session_id)
                            .with_for_update()).scalar_one_or_none()
        if locked is None:
            raise HTTPException(404, "Session not found")
        row = db.execute(
            select(ClassSession, User, Member.role, LiveSlide, last_position, replayed)
            .select_from(ClassSession)
            .join(User, User.id == claims["sub"])
            .outerjoin(Member, (Member.course_id == ClassSession.course_id) & (Member.user_id == User.id))
            .outerjoin(LiveSlide, LiveSlide.session_id == ClassSession.id)
            .where(ClassSession.id == session_id)
            .options(undefer(LiveSlide.content))
        ).one_or_none()
        if row is None:
            raise HTTPException(401, "Inactive or unknown user")
        current, user, member_role, initial, position, replayed = row
        _require_publisher(claims, user.active, user.email, user.role, member_role)
        _require_open(current.status)
        if replayed:
            previous = (db.query(LiveTransition).filter_by(session_id=session_id)
                        .filter(LiveTransition.version.startswith(batch_id + ":"))
                        .order_by(LiveTransition.position).all())
            return _replayed_result([(item.position, item.version, item.page, item.total, item.content)
                                     for item in previous], snapshots), False
        _require_expected_version(initial.version if initial else None, expected_version)
        state = None if initial is None else (initial.version, initial.page, initial.total, initial.content)
        rows, slide = _plan_publish(batch_id, snapshots, position, state)
        for sequence, version, page, total, content in rows:
            db.add(LiveTransition(session_id=session_id, position=sequence, version=version,
                                  page=page, total=total, content=content))
        page, total, version, _, encoded = slide
        if initial is None:
            db.add(LiveSlide(session_id=session_id, page=page, total=total, version=version, content=encoded))
        else:
            initial.page, initial.total, initial.version, initial.content = page, total, version, encoded
        db.commit()
    return _publish_response(slide), True


@router.put("/sessions/{session_id}/live")
def share_slide(session_id: str, data: ShareSlide, request: Request,
                credentials: HTTPAuthorizationCredentials | None = Depends(scheme)):
    started = time.perf_counter()
    with LiveReadSession() as db:
        current, material = _publisher(db, credentials, session_id)
        _require_open(current.status)
        db.expunge(material)
    record_phase(request, "lookup", started)
    started = time.perf_counter()
    snapshots = [(page, *build_snapshot(material, page)) for page in (data.pages or [data.page])]
    record_phase(request, "prepare", started)
    last_page, _, last_content = snapshots[-1]
    # Students fetch the page bytes from memory the moment they are notified.
    prepared = prepare_shared_page(material, last_page, last_content.get("before"), last_content.get("after"))
    started = time.perf_counter()
    batch_id = data.batch_id or uid()
    claims = decode_token(credentials)
    write = _publish_pipelined if publish_engine.dialect.name == "postgresql" else _publish_orm
    result, wrote = write(session_id, claims, batch_id, snapshots, data.expected_version)
    record_phase(request, "write", started)
    if wrote:
        _notify_published_page(session_id, material, last_page, prepared)
    return result


@router.get("/sessions/{session_id}/board")
def board(session_id: str, level: Literal["all", "shallow", "mid", "deep", "unassessed"] = "all",
          include_hidden: bool = False, db: Session = Depends(session), user: User = Depends(actor)):
    s = _faculty_session(db, session_id, user)
    q = db.query(SessionQuestion).filter_by(session_id=s.id, submitted=True)
    rows = q.order_by(SessionQuestion.submitted_at, SessionQuestion.id).all()
    counts = {"all": 0, "shallow": 0, "mid": 0, "deep": 0, UNASSESSED: 0}
    selected = []
    for r in rows:
        if r.hidden and not include_hidden:
            continue
        if not r.hidden:
            counts["all"] += 1
            counts[r.level] += 1
        if level == "all" or r.level == level:
            selected.append(r)
    originals = _original_texts(db, selected)
    students = _google_students(db, selected)
    # Only this faculty board carries who asked; the projector and CSV use _board_item alone.
    items = [{**_board_item(db, r, originals),
              **({"student": students[r.student_id]} if r.student_id in students else {})} for r in selected]
    return {"session": _public_session(db, s, faculty=True), "counts": counts, "items": items}


@router.get("/sessions/{session_id}/presence")
def session_presence(session_id: str, roster: bool = False, response: Response = None,
                     db: Session = Depends(session), user: User = Depends(actor)):
    """Faculty only: students connected right now, and optionally the roster with who is in or out."""
    s = _faculty_session(db, session_id, user)
    response.headers["Cache-Control"] = "no-store"
    here = presence.online(s.id)
    if not roster:
        joined = db.query(func.count(SessionParticipant.id)).filter_by(session_id=s.id).scalar()
        return {"online": len(here), "joined": joined}
    known = _ROSTERS.get(s.id)
    # Names never change after joining, so reuse the stored roster (a few seconds old at most)
    # unless somebody online is missing from it; "online" always comes from memory.
    if known and time.monotonic() - known[0] < _ROSTER_TTL and here <= {i["user_id"] for i in known[1]}:
        base = known[1]
    else:
        rows = (db.query(SessionParticipant.user_id).filter_by(session_id=s.id)
                .order_by(SessionParticipant.joined_at, SessionParticipant.id).all())
        students = _google_students(db, [SimpleNamespace(student_id=r.user_id) for r in rows])
        base = []
        for number, row in enumerate(rows, 1):
            identity = students.get(row.user_id)
            base.append({"user_id": row.user_id, "number": number,
                         "name": identity["name"] if identity else None,
                         "email": identity["email"] if identity else None})
        if len(_ROSTERS) > 200:
            _ROSTERS.clear()
        _ROSTERS[s.id] = (time.monotonic(), base)
    items = [{"number": i["number"], "online": i["user_id"] in here, "name": i["name"], "email": i["email"]}
             for i in base]
    return {"online": len(here), "joined": len(items), "roster": items}


_ROSTERS: dict = {}
_ROSTER_TTL = 5.0


def _percentiles(values):
    """Median, 90th percentile and maximum of the model waiting times (ms); None when there are none."""
    if not values:
        return None
    ordered = sorted(values)
    pick = lambda q: ordered[min(len(ordered) - 1, int(q * len(ordered)))]
    return {"n": len(ordered), "p50": pick(0.5), "p90": pick(0.9), "max": ordered[-1]}


@router.get("/sessions/{session_id}/coaching-paths")
def coaching_paths(session_id: str, response: Response = None,
                   db: Session = Depends(session), user: User = Depends(actor)):
    """Faculty only: how this class's coach turns were answered (model, retried model, fallback, replayed
    decision), whether lesson evidence was available, and why fallbacks happened. Counts only."""
    s = _faculty_session(db, session_id, user)
    response.headers["Cache-Control"] = "no-store"
    paths, ground, fails = {}, {}, {}
    signals = {}
    rule_hits, repairs, schema_keys, served = {}, {}, {}, {}
    latencies = []
    turns = model_turns = recovered = contextual = model_retries = extra_calls = timeouts_lost = 0
    for (raw,) in db.query(SessionQuestion.latest_coaching_json).filter_by(session_id=s.id).limit(2000):
        try:
            log = _turn_log(json.loads(raw or "{}"))
        except ValueError:
            continue
        for entry in log:
            turns += 1
            path = entry.get("path") or "unknown"
            paths[path] = paths.get(path, 0) + 1
            if entry.get("ground"):
                ground[entry["ground"]] = ground.get(entry["ground"], 0) + 1
            if path == "fallback" and entry.get("fail"):
                fails[entry["fail"]] = fails.get(entry["fail"], 0) + 1
            if path != "ledger":
                model_turns += 1
                rules = {r for r in entry.get("rej") or [] if isinstance(r, str)}
                for rule in rules:
                    rule_hits[rule] = rule_hits.get(rule, 0) + 1
                if rules and path != "fallback":
                    recovered += 1
                if entry.get("ctx"):
                    contextual += 1
                if isinstance(entry.get("ms"), int):
                    latencies.append(entry["ms"])
                if isinstance(entry.get("calls"), int):
                    model_retries += 1
                    extra_calls += entry["calls"] - 1
                if isinstance(entry.get("mdl"), str):
                    served[entry["mdl"]] = served.get(entry["mdl"], 0) + 1
                if path == "fallback" and entry.get("fail") == "model_timeout":
                    timeouts_lost += 1
                for name in entry.get("rp") or []:
                    repairs[name] = repairs.get(name, 0) + 1
                for name in entry.get("sk") or []:
                    schema_keys[name] = schema_keys.get(name, 0) + 1
            # How the dialogue itself went: returns to the first question, misconceptions, support, closing.
            for key in ("drift", "reframe"):
                if entry.get(key):
                    signals[key] = signals.get(key, 0) + 1
            for key, value in (("concern", entry.get("concern")), ("change", entry.get("chg")),
                               ("support", entry.get("sup")), ("support_dropped", entry.get("sup_no"))):
                if value:
                    signals[f"{key}:{value}"] = signals.get(f"{key}:{value}", 0) + 1
            for flag in entry.get("soft") or []:
                if isinstance(flag, str):
                    signals[f"soft:{flag}"] = signals.get(f"soft:{flag}", 0) + 1
    # "ground": none = no lesson model, unmatched = a model but nothing in the student's words matched it.
    # Per rule: in how many model turns it turned an attempt away (once per turn, however often it fired),
    # and that as a share of those turns. The fallback rate and how many rejected turns a retry rescued
    # show whether a rule is costing students their answer or only a second try.
    fallbacks = paths.get("fallback", 0)
    rules = {rule: {"turns": count, "rate": round(count / model_turns, 3)}
             for rule, count in sorted(rule_hits.items(), key=lambda kv: (-kv[1], kv[0]))}
    return {"turns": turns, "paths": paths, "ground": ground, "fallback_reasons": fails, "signals": signals,
            "model_turns": model_turns, "fallback_rate": round(fallbacks / model_turns, 3) if model_turns else None,
            "retry_recovered": recovered, "contextual_fallbacks": contextual, "rules": rules,
            # What the model got wrong in form but the turn still went through: the repairs made and the
            # names of the keys it left out or added.
            "repairs": repairs, "schema_keys": schema_keys,
            # Model waiting time of the turns that reached it (ms), the turns that needed another call after a
            # timeout or a transient error and how many extra calls that was, the turns that still ended in the
            # default question because the wait ran out, and who answered.
            "latency_ms": _percentiles(latencies), "model_retries": model_retries, "extra_model_calls": extra_calls,
            "timeouts_lost": timeouts_lost, "served_models": dict(sorted(served.items(), key=lambda kv: -kv[1])[:8])}


@router.post("/sessions/{session_id}/presence/leave", status_code=204)
def presence_leave(session_id: str, db: Session = Depends(session), user: User = Depends(actor)):
    """A student's page is closing: drop them from the live count without waiting for the timeout."""
    s = _participant_session(db, session_id, user)
    presence.leave(s.id, user.id)


def _google_students(db, rows) -> dict:
    """Name and school email of students who joined with Google, in one query.
    Anonymous joins (and anything else without a school account) stay anonymous."""
    from .neon_identity import UserProfile
    ids = {r.student_id for r in rows}
    if not ids:
        return {}
    found = (db.query(User.id, User.email, UserProfile.display_name)
             .outerjoin(UserProfile, UserProfile.user_id == User.id)
             .filter(User.id.in_(ids), User.role == "student", ~User.email.like("%@join.question-up.local")).all())
    out = {}
    for uid_, email, name in found:
        local, _, domain = email.partition("@")
        shown_email = local.split("+", 1)[0] + "@" + domain  # a master's working account shows its school email
        out[uid_] = {"name": name or local.split("+", 1)[0], "email": shown_email}
    return out


def _faculty_row(db, row_id, user):
    row = db.get(SessionQuestion, row_id)
    if not row:
        raise HTTPException(404, "Question not found")
    s = _faculty_session(db, row.session_id, user)
    return row, s


@router.post("/session-questions/{row_id}/hide")
def hide(row_id: str, db: Session = Depends(session), user: User = Depends(actor)):
    row, s = _faculty_row(db, row_id, user)
    row.hidden = True
    if s.projected_id == row.id:
        s.projected_id = None
    _audit(db, user.id, s.course_id, "session_question_hidden", s.material_id)
    db.commit()
    notify(s.id)
    return {"id": row.id, "hidden": True}


@router.post("/session-questions/{row_id}/unhide")
def unhide(row_id: str, db: Session = Depends(session), user: User = Depends(actor)):
    row, s = _faculty_row(db, row_id, user)
    row.hidden = False
    db.commit()
    notify(s.id)
    return {"id": row.id, "hidden": False}


class ProjectQuestions(BaseModel):
    displayed_ids: list[str] = Field(default_factory=list, max_length=100)


@router.post("/session-questions/{row_id}/project")
def project(row_id: str, data: ProjectQuestions | None = None, db: Session = Depends(session),
            user: User = Depends(actor)):
    row, s = _faculty_row(db, row_id, user)
    if not row.submitted or row.hidden:
        raise HTTPException(409, "Only visible submitted questions can be projected")
    stamp = now()
    row.projected_at = row.projected_at or stamp
    if data and data.displayed_ids:
        (db.query(SessionQuestion)
         .filter(SessionQuestion.session_id == s.id, SessionQuestion.id.in_(data.displayed_ids),
                 SessionQuestion.submitted.is_(True), SessionQuestion.hidden.is_(False),
                 SessionQuestion.projected_at.is_(None))
         .update({SessionQuestion.projected_at: stamp}, synchronize_session=False))
    s.projected_id = row.id
    db.commit()
    return {"session_id": s.id, "projected": _board_item(db, row)}


@router.get("/sessions/{session_id}/projected")
def projected(session_id: str, db: Session = Depends(session), user: User = Depends(actor)):
    s = _faculty_session(db, session_id, user)
    row = db.get(SessionQuestion, s.projected_id) if s.projected_id else None
    previous = nxt = None
    if row:
        visible = (db.query(SessionQuestion.id)
                   .filter(SessionQuestion.session_id == s.id, SessionQuestion.submitted.is_(True),
                           SessionQuestion.hidden.is_(False))
                   .order_by(SessionQuestion.submitted_at, SessionQuestion.id).all())
        ids = [item.id for item in visible]
        if len(ids) > 1 and row.id in ids:
            current = ids.index(row.id)
            previous = ids[(current - 1) % len(ids)]
            nxt = ids[(current + 1) % len(ids)]
    return {"session": _public_session(db, s, faculty=True),
            "item": _board_item(db, row) if row else None, "previous_id": previous, "next_id": nxt}


def _csv_cell(text):
    # Spreadsheet applications evaluate leading formulas even in quoted CSV cells.
    if text.startswith(("\t", "\r", "\n")) or text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


@router.get("/sessions/{session_id}/export")
def export(session_id: str, db: Session = Depends(session), user: User = Depends(actor)):
    s = _faculty_session(db, session_id, user)
    rows = (db.query(SessionQuestion).filter_by(session_id=s.id, submitted=True, hidden=False)
            .order_by(SessionQuestion.submitted_at).all())
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["제출 시각", "질문 수준", "처음 질문", "다시 쓴 질문", "화면에 띄움"])
    originals = _original_texts(db, rows)
    for r in rows:
        original = originals[r.question_id]
        w.writerow([_iso(r.submitted_at), LEVEL_LABEL[r.level], _csv_cell(original),
                    _csv_cell(r.latest_text) if r.latest_text != original else "",
                    "예" if r.projected_at else ""])
    _audit(db, user.id, s.course_id, "session_exported", s.material_id)
    db.commit()
    body = "﻿" + buf.getvalue()
    return Response(content=body.encode("utf-8"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="question-up-{s.id[:8]}.csv"',
                             "Cache-Control": "no-store"})


# ---------- student endpoints ----------

def _google_student(db, credentials):
    """The Google student behind an optional join ticket, or None for an anonymous join."""
    if credentials is None:
        return None
    claims = decode_token(credentials)
    if claims.get("scope") != "student_account":
        raise HTTPException(403, "Join with a student account ticket or anonymously")
    user = db.get(User, claims["sub"])
    if not user or not user.active or user.role != "student":
        raise HTTPException(403, "Student account is not active")
    return user


@router.post("/join")
def join(data: JoinRequest, request: Request, response: Response, db: Session = Depends(session),
         credentials: HTTPAuthorizationCredentials | None = Depends(scheme)):
    key, failures = _throttle(request)
    code = data.code.strip().upper()
    s = db.query(ClassSession).filter_by(join_code=code).first() if all(ch in JOIN_ALPHABET for ch in code) else None
    if not s or s.status == "CLOSED":
        failures.append(time.monotonic())
        raise HTTPException(404, "No open class with this code")
    if s.status == "PAUSED":
        raise HTTPException(423, "The class is not taking questions right now")
    student = _google_student(db, credentials)
    if student is None:
        student = User(email=f"anon+{uid()}@join.question-up.local", role="student", active=True)
        db.add(student)
        db.flush()
    member = db.query(Member).filter_by(course_id=s.course_id, user_id=student.id).first()
    if member is None:
        db.add(Member(course_id=s.course_id, user_id=student.id, role="student"))
    elif member.role != "student":
        raise HTTPException(409, "This account already has another role in the course")
    if not db.query(SessionParticipant).filter_by(session_id=s.id, user_id=student.id).first():
        db.add(SessionParticipant(session_id=s.id, user_id=student.id))
    # Other students and the faculty board never see who asked: questions stay anonymous on screen.
    _audit(db, student.id, s.course_id,
           "student_joined_with_google" if credentials else "student_joined_anonymously", s.material_id)
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"access_token": issue_token(student.id, minutes=STUDENT_TOKEN_MINUTES, session_id=s.id),
            "session": _public_session(db, s),
            "initial_live": {"status": s.status, "slide": _student_slide(_slide_metadata(db.get(LiveSlide, s.id))),
                             "index": []}}


def _lock_open(db, s):
    """Share the session-row lock with state changes so a close and a write are ordered."""
    # One round trip: lock the session row (re-read) and read the chat switch fresh.
    _, chat = db.execute(
        select(ClassSession, SessionChatAccess.open)
        .outerjoin(SessionChatAccess, SessionChatAccess.session_id == ClassSession.id)
        .where(ClassSession.id == s.id).with_for_update(of=ClassSession)
        .execution_options(populate_existing=True)).one()
    if s.status != "OPEN":
        raise HTTPException(423, "The class is not taking questions right now")
    if not chat:
        raise HTTPException(423, CHAT_LOCKED)


def _dispatch_check(background_tasks, row_id, revision_id):
    # The Northflank worker polls queued checks; without it, run after the response.
    if not fit.worker_dispatches():
        background_tasks.add_task(fit.process, row_id, revision_id)


def _question_response(db, row):
    head, check = fit.current(db, row.id)
    state = fit.effective_check(row.latest_text, check, check.policy_version,
                                anchored=fit.has_anchor(db, row.id)) if check else None
    coaching = json.loads(row.latest_coaching_json)
    # A starter (definition, unclear target, statement) is coached but stays off the board
    # until the student rewrites it; anything harmful is still answered with the rejection only.
    starter = fit.is_starter(state, coaching)
    blocked = state and state["status"] == "needs_revision" and not starter
    waiting = state and state["status"] == "pending"
    return {"id": row.id, "level": None if blocked or waiting else _student_level(row.level),
            "coaching": None if blocked or waiting else _student_coaching(coaching),
            "message": fit.REJECTION_MESSAGE if blocked else None, "starter": starter,
            "revision_id": head.revision_id if head else None, "suitability": state}


@router.post("/sessions/{session_id}/questions", status_code=201)
def session_ask(session_id: str, data: SessionAsk, background_tasks: BackgroundTasks,
                db: Session = Depends(session), user: User = Depends(actor)):
    s = _participant_session(db, session_id, user)
    if s.status != "OPEN":
        raise HTTPException(423, "The class is not taking questions right now")
    if not chat_open_early(db, s.id):  # checked again under the row lock; this skips coaching early
        raise HTTPException(423, CHAT_LOCKED)
    if data.request_id:
        seen = db.get(fit.AskRequest, (s.id, user.id, data.request_id))
        if seen:
            return _question_response(db, db.get(SessionQuestion, seen.session_question_id))
    slide = db.get(LiveSlide, session_id)
    page = slide.page if slide else None
    if data.slide_page is not None and (slide is None or data.slide_page > slide.total):
        raise HTTPException(422, "Invalid question slide")
    page = data.slide_page or page
    if data.anchor and (data.slide_page is None or page not in visible_pages(db.get(Material, s.material_id))):
        raise HTTPException(422, "Invalid question anchor")
    anchored = bool(data.anchor and data.anchor.quote.strip())
    coaching = ({"mode": "suitability_blocked"} if fit.coaching_route(data.question, anchored=anchored) == "block"
                else _coach(db, s, user, data.question,
                            anchor={"page": page, "quote": data.anchor.quote.strip()} if anchored else None))
    _lock_open(db, s)
    coaching = _with_turn(db, s, coaching, None, user.id)
    q = Question(course_id=s.course_id, material_id=s.material_id, student_id=user.id,
                 text=data.question, feedback_json=json.dumps(coaching, ensure_ascii=False))
    db.add(q)
    db.flush()
    lvl = _level(coaching)
    row = SessionQuestion(session_id=s.id, question_id=q.id, student_id=user.id, level=lvl, first_level=lvl,
                          latest_text=data.question, latest_coaching_json=json.dumps(coaching, ensure_ascii=False))
    db.add(row)
    db.flush()
    if data.request_id:
        db.add(fit.AskRequest(session_id=s.id, student_id=user.id, request_id=data.request_id,
                              session_question_id=row.id))
    if page is not None:
        db.add(QuestionSlide(question_id=row.id, page=page))
        if data.anchor:
            db.add(QuestionAnchor(question_id=row.id, location=data.anchor.model_dump_json(exclude_unset=True)))
    if not data.anchor:
        db.info.setdefault(ANCHORS, {})[row.id] = False  # no anchor was sent, so none exists
    head, check, queued = fit.new_draft(db, row, s, data.question, new_row=True)
    _audit(db, user.id, s.course_id, "session_question_coached", s.material_id, detail=str(coaching.get("mode")))
    try:
        db.commit()
    except IntegrityError:
        # Two copies of the same retransmitted request: the first one wins.
        db.rollback()
        seen = db.get(fit.AskRequest, (s.id, user.id, data.request_id)) if data.request_id else None
        if not seen:
            raise
        return _question_response(db, db.get(SessionQuestion, seen.session_question_id))
    if queued:
        _dispatch_check(background_tasks, row.id, head.revision_id)
    notify(s.id)
    return _question_response(db, row)


def _own_row(db, row_id, user):
    row = db.get(SessionQuestion, row_id)
    if not row or row.student_id != user.id:
        raise HTTPException(404, "Question not found")
    s = _participant_session(db, row.session_id, user)
    return row, s


@router.post("/session-questions/{row_id}/revisions", status_code=201)
def session_revise(row_id: str, data: SessionRevise, background_tasks: BackgroundTasks,
                   db: Session = Depends(session), user: User = Depends(actor)):
    row, s = _own_row(db, row_id, user)
    if s.status != "OPEN":
        raise HTTPException(423, "The class is not taking questions right now")
    if not chat_open_early(db, s.id):  # checked again under the row lock; this skips coaching early
        raise HTTPException(423, CHAT_LOCKED)
    if row.submitted:
        raise HTTPException(409, "Question already submitted")
    route = fit.coaching_route(data.text, anchored=fit.has_anchor(db, row.id), dialogue=thinking_enabled())
    history = None if route == "block" else _coaching_history(db, row)
    coaching = ({"mode": "suitability_blocked"} if route == "block"
                else _coach(db, s, user, data.text, history=history, anchor=_stored_anchor(db, row)))
    _lock_open(db, s)
    db.refresh(row, with_for_update=True)  # same order as submits: session row, then question rows
    if row.submitted:
        raise HTTPException(409, "Question already submitted")
    db.add(Revision(question_id=row.question_id, student_id=user.id, text=data.text))
    coaching = _with_turn(db, s, coaching, json.loads(row.latest_coaching_json or "{}"), row.student_id, row.id)
    row.latest_text = data.text
    row.level = _level(coaching)
    if row.first_level == UNASSESSED and row.level != UNASSESSED:
        row.first_level = row.level  # spec 4.5 (assumed): the first remark that was a question sets the starting level
    row.latest_coaching_json = json.dumps(coaching, ensure_ascii=False)
    head, check, queued = fit.new_draft(db, row, s, data.text)
    _audit(db, user.id, s.course_id, "session_question_revised", s.material_id)
    db.commit()
    if queued:
        _dispatch_check(background_tasks, row.id, head.revision_id)
    notify(s.id)
    return _question_response(db, row)


@router.post("/session-questions/{row_id}/suitability/check")
def recheck_suitability(row_id: str, data: SuitabilityRecheck, background_tasks: BackgroundTasks,
                        db: Session = Depends(session), user: User = Depends(actor)):
    row, s = _own_row(db, row_id, user)
    _lock_open(db, s)
    db.refresh(row, with_for_update=True)
    if row.submitted:
        raise HTTPException(409, {"code": "already_submitted"})
    policy = fit.fix_policy(db, s.id)
    head, check = fit.ensure_head(db, row, policy)
    if head.revision_id != data.revision_id:
        db.rollback()
        raise HTTPException(409, {"code": "stale_revision"})
    queued = False
    # Decided results and a check already running are returned as they are (no duplicate runs).
    if check.status == "pending" and not fit.in_flight(check):
        queued = fit.evaluate(db, row, s, check, row.latest_text)
    db.commit()
    if queued:
        _dispatch_check(background_tasks, row.id, head.revision_id)
    if check.status != "pending" or queued:
        notify(s.id)
    return {"id": row.id, "revision_id": head.revision_id, "suitability": fit.effective_check(row.latest_text, check, policy, anchored=fit.has_anchor(db, row.id))}


def _submit_problem(db, row, revision_id, policy):
    """Validate the current revision using the same decision exposed to students."""
    if row.submitted:
        return "already_submitted"
    head, check = fit.current(db, row.id)
    current_revision = head.revision_id if head else fit.legacy_revision(row.id)
    if revision_id is not None and revision_id != current_revision:
        return "stale_revision"
    state = fit.effective_check(row.latest_text, check, policy, anchored=fit.has_anchor(db, row.id))
    if state["status"] == "needs_revision":
        return "not_eligible"
    if state["status"] != "eligible":
        return "check_pending"
    if state["policy_version"] != policy:
        return "policy_changed"
    return None


def _mark_submitted(db, s, user, row):
    row.submitted = True
    row.submitted_at = now()
    _audit(db, user.id, s.course_id, "session_question_submitted", s.material_id)


@router.post("/session-questions/{row_id}/submit")
def session_submit(row_id: str, data: SingleSubmit | None = None,
                   db: Session = Depends(session), user: User = Depends(actor)):
    row, s = _own_row(db, row_id, user)
    if s.status != "OPEN":
        raise HTTPException(423, "The class is not taking questions right now")
    if not chat_open_early(db, s.id):  # checked again under the row lock; this skips coaching early
        raise HTTPException(423, CHAT_LOCKED)
    _lock_open(db, s)
    db.refresh(row, with_for_update=True)
    if not row.submitted:
        revision_id = data.revision_id if data else None
        problem = _submit_problem(db, row, revision_id, fit.fix_policy(db, s.id))
        if problem:
            db.rollback()
            raise HTTPException(409, {"code": problem})
        _mark_submitted(db, s, user, row)
        db.commit()
        notify(s.id)
    head, _ = fit.current(db, row.id)
    return {"id": row.id, "submitted": True, "level": _student_level(row.level), "text": row.latest_text,
            "original": _original_text(db, row), "revision_id": head.revision_id if head else None,
            "submitted_at": _iso(row.submitted_at)}


@router.post("/sessions/{session_id}/questions/submit-batch")
def submit_batch(session_id: str, data: SubmitBatchIn, db: Session = Depends(session), user: User = Depends(actor)):
    s = _participant_session(db, session_id, user)
    _lock_open(db, s)
    items = [[item.question_id, item.revision_id] for item in data.items]
    replay = db.get(fit.SubmitBatch, (s.id, user.id, data.request_id))
    if replay:
        if json.loads(replay.items_json) != items:
            raise HTTPException(409, {"code": "request_id_reused"})
        return json.loads(replay.response_json)
    ids = sorted(item.question_id for item in data.items)
    rows = {r.id: r for r in db.query(SessionQuestion).filter(SessionQuestion.id.in_(ids))
            .order_by(SessionQuestion.id).with_for_update()}
    # Another student's or another class's id rejects the whole batch without saying which.
    if len(rows) != len(ids) or any(r.student_id != user.id or r.session_id != s.id for r in rows.values()):
        db.rollback()
        raise HTTPException(404, "Question not found")
    policy = fit.fix_policy(db, s.id)
    problems = [{"question_id": qid, "code": code} for qid, rid in items
                if (code := _submit_problem(db, rows[qid], rid, policy))]
    if problems:
        db.rollback()
        raise HTTPException(409, {"code": "batch_not_submitted", "items": problems})
    for qid, _ in items:
        _mark_submitted(db, s, user, rows[qid])
    response = {"request_id": data.request_id,
                "submitted": [{"question_id": qid, "revision_id": rid, "submitted_at": _iso(rows[qid].submitted_at)}
                              for qid, rid in items]}
    db.add(fit.SubmitBatch(session_id=s.id, student_id=user.id, request_id=data.request_id,
                           items_json=json.dumps(items), response_json=json.dumps(response)))
    db.commit()
    notify(s.id)  # one live update per batch
    return response


@router.get("/sessions/{session_id}/mine")
def mine(session_id: str, db: Session = Depends(session), user: User = Depends(actor)):
    s = _participant_session(db, session_id, user)
    rows = (db.query(SessionQuestion).filter_by(session_id=s.id, student_id=user.id)
            .order_by(SessionQuestion.created_at.desc(), SessionQuestion.id.desc()).all())
    pages = dict(db.query(QuestionSlide.question_id, QuestionSlide.page).join(
        SessionQuestion, SessionQuestion.id == QuestionSlide.question_id
    ).filter(SessionQuestion.session_id == session_id, SessionQuestion.student_id == user.id).all())
    originals = _original_texts(db, rows)
    policy = fit.fix_policy(db, s.id)
    # Unsent questions written before checks existed show as pending with a check path;
    # sent ones keep their state and get no converted result.
    drafts = fit.drafts_for(db, rows, policy)
    db.commit()  # the class's policy row on first read
    items = []
    for row in rows:
        revision_id, state = drafts[row.id]
        blocked = not row.submitted and state["status"] == "needs_revision"
        waiting = not row.submitted and state["status"] == "pending"
        show_coaching = not (blocked or waiting)
        items.append({
            "id": row.id, "slide_page": pages.get(row.id),
            "level": _student_level(row.level) if show_coaching else None,
            "level_label": LEVEL_LABEL[row.level] if show_coaching and level_visible() else None,
            "text": row.latest_text if not blocked else None,
            "original": originals[row.question_id] if not blocked else None,
            "submitted": row.submitted, "submitted_at": _iso(row.submitted_at),
            "revision_id": revision_id, "suitability": state,
            "message": fit.REJECTION_MESSAGE if blocked else None,
            "coaching": _student_coaching(json.loads(row.latest_coaching_json)) if show_coaching else None,
        })
    return {"session": _public_session(db, s),
            "suitability": {"enforced": True, "policy_version": policy}, "items": items}
