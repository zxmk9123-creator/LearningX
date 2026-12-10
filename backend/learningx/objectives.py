"""Unit learning objective profiles.

A faculty member sets, per material, one representative learning objective and
the coaching support level. Each approval creates an immutable version. Opening
a class links the material's latest approved version; classes without a link
keep the existing coaching flow. The profile never widens evidence approval or
replaces the AI coaching consent; both stay separate.

Columns from the retired fields (process, evidence, knowledge type, application
context, other items) stay in the table so the schema is unchanged; new versions
store neutral values in them and nothing reads them.
"""
import re
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, Session, mapped_column

from .security import actor, require_course, session
from .storage import Audit, Base, Material, User, uid

router = APIRouter(prefix="/v1")

SUPPORT_LEVELS = ("minimal", "directional", "stepwise")
SUPPORT_LABEL = {"minimal": "힌트 최소", "directional": "방향 제시", "stepwise": "단계별 안내"}
_RETIRED_PROCESS = "analyze"  # NOT NULL column kept from the retired process field


def now():
    return datetime.now(timezone.utc)


class ObjectiveProfile(Base):
    __tablename__ = "objective_profiles"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=uid)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id"), nullable=False, index=True)
    material_id: Mapped[str] = mapped_column(ForeignKey("materials.id"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    process: Mapped[str] = mapped_column(String(16), nullable=False, default=_RETIRED_PROCESS)
    evidence: Mapped[str] = mapped_column(Text, nullable=False, default="")
    support: Mapped[str] = mapped_column(String(16), nullable=False)
    knowledge_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    application_context: Mapped[str | None] = mapped_column(String(16), nullable=True)
    other_raw: Mapped[str | None] = mapped_column(Text, nullable=True)
    other_items: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    approved_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)
    __table_args__ = (UniqueConstraint("material_id", "version", name="uq_objective_profile_version"),)


class SessionObjectiveProfile(Base):
    """Which approved profile version a class uses. A separate table keeps the
    existing class_sessions schema unchanged (create_all adds tables, not columns)."""
    __tablename__ = "session_objective_profiles"
    session_id: Mapped[str] = mapped_column(ForeignKey("class_sessions.id"), primary_key=True)
    profile_id: Mapped[str] = mapped_column(ForeignKey("objective_profiles.id"), nullable=False)


_VAGUE = re.compile(r"(이해한다|이해할\s*수\s*있다|안다|알\s*수\s*있다|생각한다|생각할\s*수\s*있다|느낀다|익힌다|감상한다|비판적으로\s*사고|역량을?\s*(기른다|높인다|강화)|인식을?\s*(높인다|개선)|관심을?\s*(갖는다|높인다))")
_OBSERVABLE = re.compile(r"(설명|구분|구별|비교|식별|제시|계산|판단|정당화|제안|찾|고르|선택|분류|예시|예를|말한다|말할|쓴다|쓸|적는다|적을|나눈다|나눌|대조|연결|요약|정의|측정|해석)")


def objective_warnings(objective: str) -> list[str]:
    return ["objective_not_observable"] if _VAGUE.search(objective) and not _OBSERVABLE.search(objective) else []


class ProfileIn(BaseModel):
    objective: str = Field(min_length=5, max_length=300)
    support: Literal["minimal", "directional", "stepwise"] = "directional"

    @field_validator("objective")
    @classmethod
    def strip(cls, value):
        return value.strip()


def _material(db, material_id, user):
    material = db.get(Material, material_id)
    if not material:
        raise HTTPException(404, "Material not found")
    require_course(db, material.course_id, user, "faculty")
    return material


def public_profile(profile: ObjectiveProfile | None) -> dict | None:
    if profile is None:
        return None
    return {
        "id": profile.id, "material_id": profile.material_id, "version": profile.version,
        "objective": profile.objective,
        "support": profile.support, "support_label": SUPPORT_LABEL[profile.support],
        "approved_at": profile.approved_at.isoformat() if profile.approved_at else None,
    }


def coaching_payload(profile) -> dict:
    """What coaching receives: the objective and the support level only."""
    return {"objective": profile.objective, "support": profile.support}


def latest_profile(db, material_id) -> ObjectiveProfile | None:
    return (db.query(ObjectiveProfile).filter_by(material_id=material_id)
            .order_by(ObjectiveProfile.version.desc()).first())


def session_profile(db, session_id) -> ObjectiveProfile | None:
    # One round trip for the class's link and the profile version it points to.
    return (db.query(ObjectiveProfile).join(SessionObjectiveProfile,
                                            SessionObjectiveProfile.profile_id == ObjectiveProfile.id)
            .filter(SessionObjectiveProfile.session_id == session_id).first())


def link_latest_profile(db, session_id, material_id) -> ObjectiveProfile | None:
    """Called when a class opens: the class keeps this version for its lifetime."""
    profile = latest_profile(db, material_id)
    if profile is not None:
        db.add(SessionObjectiveProfile(session_id=session_id, profile_id=profile.id))
    return profile


@router.get("/materials/{material_id}/objective-profiles")
def list_profiles(material_id: str, db: Session = Depends(session), user: User = Depends(actor)):
    material = _material(db, material_id, user)
    rows = (db.query(ObjectiveProfile).filter_by(material_id=material.id)
            .order_by(ObjectiveProfile.version.desc()).limit(50).all())
    return {"material_id": material.id, "items": [public_profile(row) for row in rows],
            "latest": public_profile(rows[0]) if rows else None}


@router.post("/materials/{material_id}/objective-profiles", status_code=201)
def approve_profile(material_id: str, data: ProfileIn, db: Session = Depends(session),
                    user: User = Depends(actor)):
    # Lock the material row so two approvals cannot claim the same version.
    material = db.query(Material).filter_by(id=material_id).with_for_update().first()
    if not material:
        raise HTTPException(404, "Material not found")
    require_course(db, material.course_id, user, "faculty")
    version = (db.query(func.max(ObjectiveProfile.version))
               .filter(ObjectiveProfile.material_id == material.id).scalar() or 0) + 1
    profile = ObjectiveProfile(course_id=material.course_id, material_id=material.id, version=version,
                               objective=data.objective, support=data.support, approved_by=user.id)
    db.add(profile)
    db.add(Audit(actor_id=user.id, course_id=material.course_id, action="objective_profile_approved",
                 material_id=material.id, detail=f"version={version}"))
    db.commit()
    return {**public_profile(profile), "warnings": objective_warnings(data.objective)}


@router.get("/sessions/{session_id}/objective-profile")
def class_profile(session_id: str, db: Session = Depends(session), user: User = Depends(actor)):
    from .classroom import ClassSession  # imported lazily to avoid a module cycle

    current = db.get(ClassSession, session_id)
    if not current:
        raise HTTPException(404, "Session not found")
    require_course(db, current.course_id, user, "faculty")
    return {"session_id": current.id, "profile": public_profile(session_profile(db, current.id))}
