"""Lesson knowledge models per material (spec §5): build, faculty review, use and feedback.

- Built from faculty-signed evidence only, once per approval, outside the request (§5.3, §14).
- Faculty confirm, reject or edit items; decisions are kept per material and carried over
  when the model is rebuilt (item IDs are content hashes, so they stay the same) (§5.4).
- lesson_model_version = evidence fingerprint + generation policy + faculty decisions (§5.6).
  A re-approval that changes the signed evidence makes the stored model stale: it is not
  used until it is rebuilt.
- Feedback (§5.5) keeps counts only, keyed by knowledge-model IDs. No student text is
  stored here, and data from one material never reaches another's model.
"""
import hashlib
import json
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from . import engine_adapter as nit
from . import private_store
from .security import actor, require_course, session
from .storage import Audit, Base, Course, Material, SessionLocal, User, uid

router = APIRouter(prefix="/v1")

MAX_MODEL_BYTES = 800 * 1024
RUNNING_LEASE = timedelta(minutes=15)
READY, PENDING, RUNNING, FAILED = "READY", "PENDING", "RUNNING", "FAILED"
# Feedback thresholds (spec §5.5); first guesses, to be tuned after the first pilot.
CONFUSION_PROPOSAL = 3
STALL_PROPOSAL = 3


def now():
    return datetime.now(timezone.utc)


def autogenerate():
    return os.getenv("NIT_LESSON_MODEL_AUTOGEN", "1") != "0"


def max_calls():
    try:
        return max(1, min(64, int(os.getenv("NIT_LESSON_MODEL_MAX_CALLS", "12"))))
    except ValueError:
        return 12


class LessonModelRecord(Base):
    __tablename__ = "lesson_models"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=uid)
    material_id: Mapped[str] = mapped_column(ForeignKey("materials.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default=PENDING)
    evidence_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    generation_policy: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error: Mapped[str | None] = mapped_column(String(64), nullable=True)
    requested_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LessonModelReview(Base):
    """One faculty decision on one item. Applied in order; the latest per item wins."""
    __tablename__ = "lesson_model_reviews"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=uid)
    material_id: Mapped[str] = mapped_column(ForeignKey("materials.id"), nullable=False, index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    item_id: Mapped[str] = mapped_column(String(16), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    fields_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    reviewer_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)


class LessonModelCurrent(Base):
    """Pointer to the material's model in use. Joined into the coaching request's existing material
    query, so a class without a model costs no extra round trip and a cached model costs none."""
    __tablename__ = "lesson_model_current"
    material_id: Mapped[str] = mapped_column(ForeignKey("materials.id"), primary_key=True)
    record_id: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    reviews_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class CourseResearch(Base):
    """Per-course switch for coaching with external-knowledge seeds. Off by default. A separate
    table keeps courses unchanged (create_all adds tables, not columns)."""
    __tablename__ = "course_research"
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_by: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=now)


class LessonModelCount(Base):
    """Aggregate counts keyed by knowledge-model IDs only (e.g. 'seed_asked:s_x')."""
    __tablename__ = "lesson_model_counts"
    material_id: Mapped[str] = mapped_column(ForeignKey("materials.id"), primary_key=True)
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


# ---------- reading ----------

def _latest(db, material_id, status=None):
    query = db.query(LessonModelRecord).filter_by(material_id=material_id)
    if status:
        query = query.filter_by(status=status)
    return query.order_by(LessonModelRecord.created_at.desc(), LessonModelRecord.id.desc()).first()


def _reviews(db, material_id):
    rows = (db.query(LessonModelReview).filter_by(material_id=material_id)
            .order_by(LessonModelReview.seq, LessonModelReview.id).all())
    return [{"item_id": r.item_id, "decision": r.decision, "fields": json.loads(r.fields_json or "{}")} for r in rows]


_CACHE: dict = {}
_CACHE_TTL = 60.0


def _counts(db, material_id):
    rows = db.query(LessonModelCount.key, LessonModelCount.count).filter_by(material_id=material_id).all()
    return {key: int(count) for key, count in rows}


def _confusion_by_page(db, material_id):
    """Legacy "헷갈려요" reactions per page of this material (no longer written, still counted)."""
    from .classroom import ClassSession, SlideConfusion  # noqa: PLC0415  (avoid an import cycle)
    rows = (db.query(SlideConfusion.page, func.count()).join(ClassSession, ClassSession.id == SlideConfusion.session_id)
            .filter(ClassSession.material_id == material_id).group_by(SlideConfusion.page).all())
    return {int(page): int(count) for page, count in rows}


def _tag_confusion(model, pages):
    """Page counts spread to the evidence IDs of that page that the model cites."""
    out = {}
    for concept in model.get("concepts", []):
        for evidence in concept.get("evidence_ids", []):
            try:
                page = int(evidence.split(":", 1)[0].lstrip("p"))
            except ValueError:
                continue
            if pages.get(page):
                out[evidence] = pages[page]
    return out


def effective(db, material_id, evidence_fingerprint, pointer=None):
    """(model, version) used by coaching, or (None, None) when there is no current model.

    pointer: the material's LessonModelCurrent row (joined by the caller), or None.
    A model built from a different signed-evidence set is stale and never used (§5.6).
    """
    if pointer is None or pointer.evidence_fingerprint != evidence_fingerprint:
        return None, None
    key = (pointer.record_id, pointer.reviews_seq)
    cached = _CACHE.get(material_id)
    if cached and cached[0] == key and time.monotonic() - cached[1] < _CACHE_TTL:
        return cached[2], cached[3]
    record = db.get(LessonModelRecord, pointer.record_id)
    if record is None or record.status != READY or not record.model_json:
        return None, None
    lm = nit.lesson_model_module()
    reviews = _reviews(db, material_id)
    base = json.loads(record.model_json)
    model = lm.apply_reviews(base, reviews)
    model["counts"] = {"tag_confusion": _tag_confusion(model, _confusion_by_page(db, material_id))}
    version = lm.model_version(base, reviews)
    _CACHE[material_id] = (key, time.monotonic(), model, version)
    return model, version


def _point(db, material_id, record=None, reviews_seq=None):
    pointer = db.get(LessonModelCurrent, material_id)
    if record is not None:
        seq = db.query(func.max(LessonModelReview.seq)).filter_by(material_id=material_id).scalar() or 0
        if pointer is None:
            db.add(LessonModelCurrent(material_id=material_id, record_id=record.id,
                                      evidence_fingerprint=record.evidence_fingerprint, reviews_seq=seq))
        else:
            pointer.record_id, pointer.evidence_fingerprint, pointer.reviews_seq = \
                record.id, record.evidence_fingerprint, seq
    elif pointer is not None and reviews_seq is not None:
        pointer.reviews_seq = reviews_seq


# ---------- building (async, outside the request) ----------

def request_build(db, material: Material, user: User) -> LessonModelRecord:
    running = (db.query(LessonModelRecord).filter_by(material_id=material.id)
               .filter(LessonModelRecord.status.in_((PENDING, RUNNING))).first())
    if running:
        started = running.started_at or running.created_at
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        if now() - started < RUNNING_LEASE:
            return running
        running.status, running.error, running.finished_at = FAILED, "lease_expired", now()
    record = LessonModelRecord(material_id=material.id, requested_by=user.id, status=PENDING)
    db.add(record)
    db.flush()
    return record


def build(record_id: str):
    """Run one build. Safe to call from a background task or a worker."""
    lm = nit.lesson_model_module()
    with SessionLocal() as db:
        record = db.get(LessonModelRecord, record_id)
        if record is None or record.status != PENDING:
            return
        record.status, record.started_at = RUNNING, now()
        db.commit()
        material = db.get(Material, record.material_id)
        try:
            with private_store.material_workspace(material) as out:
                evidence = nit.signed_evidence(out)
            gateway = nit.lesson_gateway()
            model = lm.build(evidence, gateway, max_calls=max_calls(), material_id=material.id)
            model["stats"]["external"] = _expand(model, gateway, db.get(Course, material.course_id))
            raw = json.dumps(model, ensure_ascii=False, sort_keys=True)
            if len(raw.encode("utf-8")) > MAX_MODEL_BYTES:
                raise lm.LessonModelError("model_too_large")
            record.model_json = raw
            record.sha256 = hashlib.sha256(raw.encode("utf-8")).hexdigest()
            record.evidence_fingerprint = model["evidence_fingerprint"]
            record.generation_policy = model["generation_policy"]
            record.status, record.error = READY, None
            _point(db, material.id, record)
        except lm.LessonModelError as exc:
            record.status, record.error = FAILED, str(exc)[:64]
        except HTTPException:
            record.status, record.error = FAILED, "evidence_unavailable"
        except Exception as exc:  # never store provider or evidence text in the error
            record.status, record.error = FAILED, "internal_" + type(exc).__name__[:40]
        record.finished_at = now()
        db.add(Audit(actor_id=record.requested_by, course_id=material.course_id, action="lesson_model_built",
                     material_id=material.id, detail=f"status={record.status} error={record.error or ''}"))
        db.commit()
        _CACHE.pop(material.id, None)


def _expand(model, gateway, course):
    """Build the external-knowledge seeds ahead of class, in place. A failure here never fails the build."""
    research = nit.research_module()
    if research.mode() == "off":
        return {"mode": "off"}
    try:
        expanded, stats = nit.lesson_model_module().expand(
            model, gateway, research.researcher(), max_calls=research.max_calls(),
            topic=(course.title if course else ""))
        model["inquiry_seeds"] = expanded["inquiry_seeds"]
        return {"mode": research.mode(), **stats}
    except Exception as exc:  # never store provider text
        return {"mode": research.mode(), "error": type(exc).__name__[:40]}


def schedule_build(background_tasks: BackgroundTasks, db, material: Material, user: User):
    record = request_build(db, material, user)
    db.commit()
    if record.status == PENDING:
        background_tasks.add_task(build, record.id)
    return record


# ---------- feedback counts (P3) ----------

def bump(db, material_id: str, key: str, by: int = 1):
    """Add to a count. Keys are knowledge-model IDs only, never student text."""
    if not key or len(key) > 80:
        return
    row = db.get(LessonModelCount, (material_id, key))
    if row is None:
        try:
            with db.begin_nested():
                db.add(LessonModelCount(material_id=material_id, key=key, count=by))
            return
        except IntegrityError:
            row = db.get(LessonModelCount, (material_id, key))
    if row is not None:
        row.count = (row.count or 0) + by


def record_turn_counts(db, material_id, thread, previous_seed=None, previous_stage=None):
    """Counts from one validated thinking turn: grounded concepts, the seed asked, and whether the
    student moved on after the previous seed (a stalled seed is one students rarely connect)."""
    if not isinstance(thread, dict):
        return
    stages = ("reason", "hypothesis", "counterexample", "application", "final")
    for concept in (thread.get("grounding") or {}).get("concepts", [])[:8]:
        bump(db, material_id, "concept_hit:" + concept)
    seed = (thread.get("probe") or {}).get("seed_id")
    if seed:
        bump(db, material_id, "seed_asked:" + seed)
    if previous_seed and previous_stage in stages and thread.get("stage") in stages:
        if stages.index(thread["stage"]) <= stages.index(previous_stage):
            bump(db, material_id, "seed_stalled:" + previous_seed)


def feedback(db, material_id):
    """Update proposals for faculty review (spec §5.5). Nothing changes until faculty accept."""
    record = _latest(db, material_id, READY)
    if record is None or not record.model_json:
        return []
    lm = nit.lesson_model_module()
    model = lm.apply_reviews(json.loads(record.model_json), _reviews(db, material_id))
    counts = _counts(db, material_id)
    pages = _confusion_by_page(db, material_id)
    proposals = []
    known = {m["concept_id"] for m in model.get("misconceptions", [])}
    for concept in model.get("concepts", []):
        if concept.get("status") == "rejected" or concept["id"] in known:
            continue
        confusion = max((pages.get(int(e.split(":", 1)[0].lstrip("p")), 0) for e in concept["evidence_ids"]
                         if e.split(":", 1)[0].lstrip("p").isdigit()), default=0)
        if confusion >= CONFUSION_PROPOSAL:
            proposals.append({"kind": "misconception", "item_id": concept["id"], "term": concept["term"],
                              "decision": "misconception", "count": confusion})
    for seed in model.get("inquiry_seeds", []):
        if seed.get("status") == "rejected":
            continue
        stalled = counts.get("seed_stalled:" + seed["id"], 0)
        asked = counts.get("seed_asked:" + seed["id"], 0)
        if stalled >= STALL_PROPOSAL and stalled * 2 >= asked:
            proposals.append({"kind": "priority", "item_id": seed["id"], "hint": seed["hint"],
                              "decision": "boost", "count": stalled, "asked": asked})
    proposals.sort(key=lambda p: (-p["count"], p["item_id"]))
    return proposals[:50]


# ---------- faculty API ----------

def _material(db, material_id, user, *, lock=False):
    query = db.query(Material).filter_by(id=material_id)
    material = (query.with_for_update() if lock else query).first()
    if not material:
        raise HTTPException(404, "Material not found")
    require_course(db, material.course_id, user, "faculty")
    return material


def _view(db, material):
    record = _latest(db, material.id)
    ready = record if record and record.status == READY else _latest(db, material.id, READY)
    with private_store.material_workspace(material) as out:
        fingerprint = nit.evidence_fingerprint(out)
    body = {"material_id": material.id, "status": record.status if record else None,
            "error": record.error if record else None, "version": None, "stale": False, "items": None}
    if ready and ready.model_json:
        lm = nit.lesson_model_module()
        reviews = _reviews(db, material.id)
        base = json.loads(ready.model_json)
        model = lm.apply_reviews(base, reviews)
        terms = {c["id"]: c["term"] for c in model["concepts"]}
        body.update({
            "version": lm.model_version(base, reviews), "stale": ready.evidence_fingerprint != fingerprint,
            "built_at": ready.finished_at.isoformat() if ready.finished_at else None,
            "stats": base.get("stats"),
            "items": {"concepts": model["concepts"],
                      "relations": [{**r, "from_term": terms.get(r["from"]), "to_term": terms.get(r["to"], r["to"])}
                                    for r in model["relations"]],
                      "inquiry_seeds": model["inquiry_seeds"], "misconceptions": model["misconceptions"]}})
    return body


@router.get("/materials/{material_id}/lesson-model")
def get_lesson_model(material_id: str, db: Session = Depends(session), user: User = Depends(actor)):
    return _view(db, _material(db, material_id, user))


@router.post("/materials/{material_id}/lesson-model", status_code=202)
def build_lesson_model(material_id: str, background_tasks: BackgroundTasks,
                       db: Session = Depends(session), user: User = Depends(actor)):
    material = _material(db, material_id, user, lock=True)
    with private_store.material_workspace(material) as out:
        if not nit.verified_count(out):
            raise HTTPException(409, "Approve lesson evidence before building a lesson model")
    record = schedule_build(background_tasks, db, material, user)
    return {"material_id": material.id, "status": record.status, "record_id": record.id}


class ReviewItem(BaseModel):
    item_id: str = Field(pattern=r"^[crs]_[0-9a-f]{10}$")
    decision: Literal["confirm", "reject", "edit", "misconception", "boost", "reset"]
    fields: dict = Field(default_factory=dict)


class ReviewBatch(BaseModel):
    expected_version: str = Field(min_length=1, max_length=40)
    items: list[ReviewItem] = Field(min_length=1, max_length=200)


@router.post("/materials/{material_id}/lesson-model/reviews")
def review_lesson_model(material_id: str, data: ReviewBatch, db: Session = Depends(session),
                        user: User = Depends(actor)):
    material = _material(db, material_id, user, lock=True)  # the row lock orders concurrent reviews
    ready = _latest(db, material.id, READY)
    if ready is None or not ready.model_json:
        raise HTTPException(409, "No lesson model to review")
    lm = nit.lesson_model_module()
    base = json.loads(ready.model_json)
    reviews = _reviews(db, material.id)
    if lm.model_version(base, reviews) != data.expected_version:
        raise HTTPException(409, "LESSON_MODEL_CHANGED")  # optimistic concurrency
    known = {i["id"] for key in ("concepts", "relations", "inquiry_seeds") for i in base.get(key, [])}
    seq = (db.query(func.max(LessonModelReview.seq)).filter_by(material_id=material.id).scalar() or 0)
    for item in data.items:
        if item.item_id not in known:
            raise HTTPException(422, "Unknown lesson model item")
        fields = {k: v for k, v in item.fields.items() if k in ("summary", "aliases", "hint", "type", "note")}
        raw = json.dumps(fields, ensure_ascii=False, sort_keys=True)
        if len(raw) > 2000:
            raise HTTPException(422, "Review fields too long")
        seq += 1
        db.add(LessonModelReview(material_id=material.id, seq=seq, item_id=item.item_id, decision=item.decision,
                                 fields_json=raw, reviewer_id=user.id))
    _point(db, material.id, reviews_seq=seq)
    db.add(Audit(actor_id=user.id, course_id=material.course_id, action="lesson_model_reviewed",
                 material_id=material.id, detail=f"items={len(data.items)}"))
    db.commit()
    _CACHE.pop(material.id, None)
    return _view(db, material)


class ResearchSetting(BaseModel):
    enabled: bool


def _research_view(db, course_id):
    row = db.get(CourseResearch, course_id)
    research = nit.research_module()
    return {"course_id": course_id, "enabled": bool(row and row.enabled), "mode": research.mode(),
            "searching": research.researcher() is not None}


@router.get("/courses/{course_id}/research")
def get_course_research(course_id: str, db: Session = Depends(session), user: User = Depends(actor)):
    require_course(db, course_id, user, "faculty")
    return _research_view(db, course_id)


@router.put("/courses/{course_id}/research")
def set_course_research(course_id: str, data: ResearchSetting, db: Session = Depends(session),
                        user: User = Depends(actor)):
    require_course(db, course_id, user, "faculty")
    row = db.get(CourseResearch, course_id)
    if row is None:
        db.add(CourseResearch(course_id=course_id, enabled=data.enabled, updated_by=user.id))
    else:
        row.enabled, row.updated_by, row.updated_at = data.enabled, user.id, now()
    db.add(Audit(actor_id=user.id, course_id=course_id, action="course_research_set", detail=f"enabled={data.enabled}"))
    db.commit()
    return _research_view(db, course_id)


@router.get("/materials/{material_id}/lesson-model/feedback")
def lesson_model_feedback(material_id: str, db: Session = Depends(session), user: User = Depends(actor)):
    material = _material(db, material_id, user)
    return {"material_id": material.id, "proposals": feedback(db, material.id)}
