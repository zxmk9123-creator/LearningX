"""Root decision ledger: the platform, not the model, owns every judgment.

A model only proposes. Once a proposal passes the root guardrails it is written
here, and every later request with the same normalized question in the same
context returns that decision without calling a model again, whichever model
the provider routes to and even while the provider is down.

Key = kind + root policy version + context fingerprint + normalized question.
Changing a policy (rubric, prompt, suitability rules) bumps its version and
starts a fresh ledger; context changes (material, objective profile version,
course policy, anchor) give a different fingerprint. Fallbacks are never stored.
See docs/ROOT_GUARDRAILS.md.
"""
import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import DateTime, String, Text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from .storage import Base

COACHING = "coaching"
SUITABILITY = "suitability"
JUDGMENT = "judgment"
# A recorded judgment holds these values only (rebuild spec 4.3); never a reply sentence.
JUDGMENT_FIELDS = ("category", "tier", "advance", "reason", "meters")
# Fields of a coaching decision replayed to later identical questions. Model
# observability is per call and is not replayed.
COACHING_FIELDS = ("mode", "question_level", "follow_up_question", "feedback", "evidence_refs",
                   "student_must_write_revision", "validation", "goal_relevance", "level_basis", "level_rubric",
                   "level_reason", "question_frames", "evidence_mode",
                   # Thinking-development dialogue (spec v2 §9).
                   "thinking", "thread", "reflection", "growth_summary", "stuck_support", "final_proposal",
                   "journey", "support", "reframe", "drift", "soft_flags", "support_dropped")


def now():
    return datetime.now(timezone.utc)


class RootJudgment(Base):
    __tablename__ = "root_judgments"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(96), nullable=False)
    decision_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)


def _normalizer():
    from .engine_adapter import level_rubric  # noqa: PLC0415  (engine path set up lazily)
    return level_rubric()


def judgment_policy() -> str:
    """Policy string of the category judgment (table + prompt version): a new one starts a new ledger."""
    from .engine_adapter import judge_policy_version  # noqa: PLC0415
    return judge_policy_version()


def judgment_decision(decision) -> dict | None:
    """The value to record for a fresh judgment, or None when it is not a complete one."""
    if not isinstance(decision, dict) or any(f not in decision for f in JUDGMENT_FIELDS):
        return None
    return {f: decision[f] for f in JUDGMENT_FIELDS}


def coaching_policy() -> str:
    from .engine_adapter import coaching_policy_version  # noqa: PLC0415
    return coaching_policy_version()


def key_for(kind: str, policy: str, context: dict, question: str) -> str:
    _, normalize = _normalizer()
    raw = json.dumps([kind, policy, context, normalize(question)], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def recall(db, key: str):
    row = db.get(RootJudgment, key)
    return json.loads(row.decision_json) if row else None


def recall_many(db, keys) -> dict:
    """Several decisions in one round trip: {key: decision} for the keys that have one."""
    rows = db.query(RootJudgment).filter(RootJudgment.key.in_(list(keys))).all()
    return {row.key: json.loads(row.decision_json) for row in rows}


def record(db, key: str, kind: str, policy: str, decision: dict) -> dict:
    """Store a decision; if an identical request stored one first, that one wins.

    One round trip: INSERT ... ON CONFLICT DO NOTHING instead of a savepoint around an
    insert. The earlier decision is read only when the key was already taken.
    """
    values = dict(key=key, kind=kind, policy_version=policy[:96], created_at=now(),
                  decision_json=json.dumps(decision, ensure_ascii=False, sort_keys=True))
    dialect = db.get_bind().dialect.name
    if dialect in ("postgresql", "sqlite"):
        if dialect == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
        else:
            from sqlalchemy.dialects.sqlite import insert
        stored = db.execute(insert(RootJudgment).values(**values)
                            .on_conflict_do_nothing(index_elements=["key"]).returning(RootJudgment.key)).first()
        return decision if stored else (recall(db, key) or decision)
    try:
        with db.begin_nested():
            db.add(RootJudgment(**values))
    except IntegrityError:
        return recall(db, key) or decision
    return decision


def coaching_decision(coaching: dict) -> dict | None:
    """The replayable part of a coaching answer, or None when it is not a root decision."""
    if coaching.get("mode") != "MODEL_VALIDATED" or not coaching.get("question_level"):
        return None
    return {k: coaching[k] for k in COACHING_FIELDS if k in coaching}
