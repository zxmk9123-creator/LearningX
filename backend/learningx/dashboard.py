"""Dashboards on the v3 question judgment: one for the student after submitting, one for faculty.

Data contract (v3 rebuild plan, steps 2~3a):
- Each coach turn is in the turn log of session_questions.latest_coaching_json. The category judgment
  (classroom._with_turn) adds its category code as "cat"; the coach's closing question stays under
  "follow_up". Nothing else is needed and no student text is logged.
- The student's own words come from questions / revisions, as the coach history already does.
- Rows written before the v3 judgment have no category. They are reported as legacy and never
  given a distance, an arrival or highlights they did not earn.

Student dashboard (after the question is submitted): today's growth (first vs final question),
the question journey turn by turn with the reason each turn moved, the riding picture, and what
went well (one coach-voiced line per criterion of a good question, with a short quote; criteria
with nothing to praise are left out). Team decision: the dashboard shows students the kind of
each question and the level guide; the coaching screen still shows distance only.

Level guide: a small side card of the student dashboard (also served on its own for faculty).
Three circles with their categories; hovering a level or category shows one short reason.

Faculty dashboard: counts only. Category and level distributions, how questions moved from the
first to the final one, arrivals, and why turns did not move. No student text, no identity.
"""
from __future__ import annotations

import json
from collections import Counter

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func
from sqlalchemy.orm import Session

from . import classroom as room
from . import question_categories as qc
from . import student_insights as insights
from .classroom import SessionParticipant, SessionQuestion
from .live_slides import QuestionSlide
from .security import actor, session
from .storage import Member, Question, Revision, User

router = APIRouter(prefix="/v1")

QUOTE_CHARS = 40
ROW_LIMIT = 2000
BATCH = 500


# ---------- turns of a conversation ----------

def _texts_by_question(db, question_ids) -> dict[str, list[str]]:
    """Every student utterance of each question, first-asked text first (two queries per batch)."""
    wanted = list(dict.fromkeys(question_ids))
    texts: dict[str, list[str]] = {}
    for start in range(0, len(wanted), BATCH):
        chunk = wanted[start:start + BATCH]
        for qid, text in db.query(Question.id, Question.text).filter(Question.id.in_(chunk)):
            texts[qid] = [text]
        for qid, text in (db.query(Revision.question_id, Revision.text)
                          .filter(Revision.question_id.in_(chunk))
                          .order_by(Revision.question_id, Revision.created_at, Revision.id)):
            texts.setdefault(qid, []).append(text)
    return texts


def _coaching(row) -> dict:
    try:
        value = json.loads(row.latest_coaching_json or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _log_categories(row, turn_count: int | None = None) -> tuple[list, list, bool]:
    """Categories and coach questions per turn, aligned with the student's turns.

    The turn log keeps the latest turns; when a row has more utterances than log entries,
    the earliest turns have no entry (no category, no coach line).
    """
    log = room._turn_log(_coaching(row))
    count = len(log) if turn_count is None else turn_count
    offset = count - len(log)
    categories, coach = [], []
    for index in range(count):
        entry = log[index - offset] if 0 <= index - offset < len(log) else {}
        category = entry.get("cat")
        categories.append(category if category in qc.CATEGORIES else None)
        coach.append(entry.get("follow_up") if isinstance(entry.get("follow_up"), str) else None)
    legacy = count > 0 and not any(categories)
    return categories, coach, legacy


def _first_question(turns):
    return next((t for t in turns if t["level"]), None)


def _movement(first, last) -> str:
    if not first or not last or not last["level"]:
        return "unknown"
    delta = qc.LEVEL_RANK[last["level"]] - qc.LEVEL_RANK[first["level"]]
    return "deeper" if delta > 0 else "shallower" if delta < 0 else "same"


# ---------- student dashboard ----------

def _quote(text: str) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= QUOTE_CHARS else text[:QUOTE_CHARS - 1].rstrip() + "…"


def _highlights(texts, ride) -> list[dict]:
    """One coach-voiced line per good-question criterion, only where the student earned it.

    Each criterion quotes a different turn where it can, so the section does not repeat one sentence.
    """
    turns = ride["turns"]
    used: set[int] = set()

    def pick(candidates):
        candidates = [i for i in candidates if i is not None]
        if not candidates:
            return None
        index = next((i for i in candidates if i not in used), candidates[0])
        used.add(index)
        return index

    found = []
    first, last = _first_question(turns), turns[-1] if turns else None
    # 1. The question grew beyond the first one (quotes the final question).
    if _movement(first, last) == "deeper":
        found.append(("grew", pick([len(turns) - 1]), "처음 질문에서 출발해 여기까지 키워 냈어요."))
    # 2. Beyond plain understanding: the first time the student asked a mid or deep question.
    beyond = [i for i, t in enumerate(turns) if t["level"] in ("mid", "deep")]
    if beyond:
        found.append(("beyond_understanding", pick(beyond), "뜻을 확인하는 데서 멈추지 않고 한 번 더 파고들었어요."))
    # 3. Grounded in the student's own thinking: their own view stated before asking, or an
    #    expectation that failed.
    own = [i for i, t in enumerate(turns[:-1]) if t["category"] == "assertion" and turns[i + 1]["advanced"]]
    own += [i for i, t in enumerate(turns) if t["category"] == "expectational"]
    if own:
        found.append(("own_thinking", pick(own), "내 생각을 먼저 세우고, 거기서 질문을 꺼냈어요."))
    return [{"criterion": name, "quote": _quote(texts[index]), "message": message}
            for name, index, message in found]


def _ride(journey) -> dict:
    """The small riding picture: one road segment per question that moved, in turn order.

    Positions are fractions of today's ride (0 = start, 1 = where the bike stopped), so the
    screen needs no distances; a deeper question draws a longer segment. A turn that did not
    move is a stop at the point reached so far.
    """
    total = sum(t["gain_m"] for t in journey if t["advanced"]) or 1
    done, stops = 0, []
    for t in journey:
        start = done
        if t["advanced"]:
            done += t["gain_m"]
        stops.append({"turn": t["turn"], "advanced": bool(t["advanced"]), "label": t["basis"]["label"],
                      "level": t["basis"]["level"],
                      "from": round(start / total, 4), "to": round(done / total, 4)})
    return {"stops": stops}


def _student_view(row, texts: list[str]) -> dict:
    texts = texts or [row.latest_text]
    categories, coach, legacy = _log_categories(row, len(texts))
    base = {"id": row.id, "submitted": bool(row.submitted), "submitted_at": room._iso(row.submitted_at),
            "legacy": legacy}
    if legacy:
        # Judged before v3: show the words only, never a distance it did not earn.
        return {**base, "growth": {"first": texts[0], "final": texts[-1], "change": "unknown", "message": None},
                "journey": [{"turn": i + 1, "text": t, "coach": coach[i], "advanced": None, "gain_m": None,
                             "distance_m": None, "notice": None} for i, t in enumerate(texts)],
                "ride": None, "arrival": None, "highlights": []}
    ride = qc.walk(categories)
    turns = ride["turns"]
    change, held = insights.change_of(turns)
    journey = [{"turn": i + 1, "text": text, "coach": coach[i], "advanced": turn["advanced"],
                "gain_m": turn["gain_m"], "distance_m": turn["distance_m"],
                "notice": None if turn["advanced"] else qc.NO_ADVANCE_NOTICE,
                "reason_code": turn["reason_code"],
                # Why this turn moved or not, shown instead of the metres: the kind of question
                # (matching a chip of the level guide), what the student did, and the one-line reason.
                "basis": qc.basis(turn["category"])}
               for i, (text, turn) in enumerate(zip(texts, turns))]
    return {**base,
            "growth": {"first": texts[0], "final": texts[-1], "change": change, "level": held,
                       "change_label": insights.change_label(change, held, insights.peak_of(turns)),
                       "message": insights.growth_message(change, held, insights.peak_of(turns))},
            "journey": journey,
            "ride": _ride(journey),
            "arrival": {"arrived": ride["arrived"], "questions": ride["questions"], "goal": ride["goal"],
                        "distance_m": ride["distance_m"], "arrived_at_turn": ride["arrived_at_turn"]},
            "highlights": _highlights(texts, ride)}


@router.get("/session-questions/{row_id}/dashboard")
def question_dashboard(row_id: str, response: Response, db: Session = Depends(session),
                       user: User = Depends(actor)):
    """The student's own dashboard for one question, once it is submitted. When the teacher ends the class
    first, a question that could no longer be sent keeps its dashboard: it is the student's own journey, built
    from the turns already coached, and nothing more is sent to the teacher ("submitted" says which it is)."""
    row, s = room._own_row(db, row_id, user)
    if not row.submitted and s.status != "CLOSED":
        raise HTTPException(409, {"code": "not_submitted"})
    response.headers["Cache-Control"] = "no-store"
    texts = _texts_by_question(db, [row.question_id]).get(row.question_id)
    return {**_student_view(row, texts), "guide": qc.level_guide()}


@router.get("/sessions/{session_id}/dashboard/me")
def my_class_dashboard(session_id: str, response: Response, db: Session = Depends(session),
                       user: User = Depends(actor)):
    """The student's submitted questions of this class, each with its journey summary. Once the class is
    closed, questions that were not sent in time are listed too (submitted: false)."""
    s = room._participant_session(db, session_id, user)
    response.headers["Cache-Control"] = "no-store"
    query = db.query(SessionQuestion).filter_by(session_id=s.id, student_id=user.id)
    if s.status != "CLOSED":
        query = query.filter_by(submitted=True)
    rows = query.order_by(func.coalesce(SessionQuestion.submitted_at, SessionQuestion.created_at),
                          SessionQuestion.id).all()
    texts = _texts_by_question(db, [r.question_id for r in rows])
    items = []
    for row in rows:
        view = _student_view(row, texts.get(row.question_id))
        items.append({"id": view["id"], "submitted": view["submitted"], "submitted_at": view["submitted_at"],
                      "legacy": view["legacy"],
                      "first": view["growth"]["first"], "final": view["growth"]["final"],
                      "change": view["growth"]["change"], "arrival": view["arrival"],
                      "highlights": len(view["highlights"])})
    return {"session": room._public_session(db, s), "items": items}


def _overview_view(rows, texts: dict[str, list[str]], pages: dict) -> dict:
    """One analysis over everything the student asked in this class, in the order they asked it.

    It is the same ride the coaching screen draws (`classroom._with_journey`): every turn of every question
    walked one after the other, so the 10th question that moved is the arrival, and turn numbers run on from one
    question to the next. Questions judged before v3 are listed as words only and never walked.
    """
    groups, categories, all_texts, legacy_rows, spans = [], [], [], 0, []
    for row in rows:
        utterances = texts.get(row.question_id) or [row.latest_text]
        cats, coach, legacy = _log_categories(row, len(utterances))
        group = {"id": row.id, "slide_page": pages.get(row.id), "submitted": bool(row.submitted),
                 "submitted_at": room._iso(row.submitted_at), "legacy": legacy,
                 "first": utterances[0], "final": utterances[-1], "turns": []}
        if legacy:
            legacy_rows += 1
            group["turns"] = [{"text": t, "coach": coach[i]} for i, t in enumerate(utterances)]
        else:
            group["_from"] = len(categories)
            categories += cats
            all_texts += utterances
            group["_coach"] = coach
        groups.append(group)

    ride = qc.walk(categories)
    walked = ride["turns"]
    journey = []
    for group in groups:
        if group["legacy"]:
            continue
        coach = group.pop("_coach")
        start = group.pop("_from")
        for i, text in enumerate(all_texts[start:start + len(coach)]):
            turn = walked[start + i]
            entry = {"turn": start + i + 1, "text": text, "coach": coach[i], "advanced": turn["advanced"],
                     "gain_m": turn["gain_m"], "distance_m": turn["distance_m"],
                     "notice": None if turn["advanced"] else qc.NO_ADVANCE_NOTICE,
                     "reason_code": turn["reason_code"], "basis": qc.basis(turn["category"])}
            group["turns"].append(entry)
            journey.append(entry)
        group["change"], group["level"] = insights.change_of(walked[start:start + len(coach)])
        group["change_label"] = insights.change_label(group["change"], group["level"],
                                                      insights.peak_of(walked[start:start + len(coach)]))
        spans.append((start, len(coach)))
        group["moved"] = sum(1 for t in group["turns"] if t["advanced"])
    levels = Counter(_level_key(t) for t in walked)
    kinds = Counter((t["basis"]["label"], t["basis"]["level"]) for t in journey)
    change, held = insights.change_of(walked)
    return {
        "groups": groups,
        "legacy_rows": legacy_rows,
        "summary": {"questions": len(groups) - legacy_rows, "turns": len(walked),
                    "moved": sum(1 for t in walked if t["advanced"]),
                    "arrived": ride["arrived"], "counted": ride["questions"], "goal": ride["goal"]},
        "growth": ({"first": all_texts[0], "final": all_texts[-1], "change": change, "level": held,
                    "change_label": insights.change_label(change, held, insights.peak_of(walked)),
                    "message": insights.growth_message(change, held, insights.peak_of(walked))} if walked else None),
        "mix": {"levels": {k: levels.get(k, 0) for k in ("shallow", "mid", "deep", "none")},
                "kinds": [{"label": label or "판정 보류", "level": level, "count": count}
                          for (label, level), count in sorted(kinds.items(), key=lambda kv: (-kv[1], kv[0][0] or ""))]},
        "ride": _ride(journey) if journey else None,
        "highlights": _highlights(all_texts, ride) if walked else [],
        # Patterns, build-up, good points and gaps, and what to try next class: counted from the ride, no model.
        "insights": insights.build(walked, all_texts, spans, ride) if walked else None,
    }


@router.get("/sessions/{session_id}/dashboard/me/overview")
def my_class_overview(session_id: str, response: Response, db: Session = Depends(session),
                      user: User = Depends(actor)):
    """The student's whole analysis for this class on one page: every question they sent (once the class has
    closed, also those that could not be sent) walked as one ride, with the mix of question kinds, the highlights
    and the level guide. Nothing about other students."""
    s = room._participant_session(db, session_id, user)
    response.headers["Cache-Control"] = "no-store"
    query = db.query(SessionQuestion).filter_by(session_id=s.id, student_id=user.id)
    if s.status != "CLOSED":
        query = query.filter_by(submitted=True)
    rows = query.order_by(SessionQuestion.created_at, SessionQuestion.id).all()
    texts = _texts_by_question(db, [r.question_id for r in rows])
    pages = dict(db.query(QuestionSlide.question_id, QuestionSlide.page).join(
        SessionQuestion, SessionQuestion.id == QuestionSlide.question_id
    ).filter(SessionQuestion.session_id == s.id, SessionQuestion.student_id == user.id).all())
    return {"session": room._public_session(db, s), **_overview_view(rows, texts, pages), "guide": qc.level_guide()}


# ---------- level guide (students and faculty) ----------

@router.get("/sessions/{session_id}/dashboard/guide")
def level_guide(session_id: str, response: Response, db: Session = Depends(session),
                user: User = Depends(actor)):
    """How questions are sorted into levels and why: the same rules for everyone, no one's data."""
    s = room._session_or_404(db, session_id)
    member = db.query(Member).filter_by(course_id=s.course_id, user_id=user.id).first()
    if not (member and member.role == "faculty") and user.role != "admin":
        room._participant_session(db, session_id, user)
    response.headers["Cache-Control"] = "private, max-age=3600"
    return qc.level_guide()


# ---------- faculty dashboard ----------

def _level_key(turn) -> str:
    return turn["level"] if turn and turn["level"] else "none"


@router.get("/sessions/{session_id}/dashboard")
def class_dashboard(session_id: str, response: Response, db: Session = Depends(session),
                    user: User = Depends(actor)):
    """Faculty only: how this class's questions were judged and how they moved. Counts only."""
    s = room._faculty_session(db, session_id, user)
    response.headers["Cache-Control"] = "no-store"
    rows = (db.query(SessionQuestion.id, SessionQuestion.question_id, SessionQuestion.student_id,
                     SessionQuestion.submitted, SessionQuestion.hidden, SessionQuestion.latest_coaching_json)
            .filter_by(session_id=s.id).order_by(SessionQuestion.created_at, SessionQuestion.id)
            .limit(ROW_LIMIT).all())
    # Utterance counts only (to align the turn log); the words themselves are never read here.
    counts = _revision_counts(db, [r.question_id for r in rows])

    categories = Counter()
    reasons = Counter()
    first_levels, final_levels, movement = Counter(), Counter(), Counter()
    distances, arrivals = [], 0
    longest_runs = Counter()
    turns_total = judged = legacy_rows = 0
    asked, submitted_by = set(), set()
    submitted = unsent = 0
    for row in rows:
        asked.add(row.student_id)
        cats, _, legacy = _log_categories(row, 1 + counts.get(row.question_id, 0))
        if legacy:
            legacy_rows += 1
            continue
        ride = qc.walk(cats)
        for turn in ride["turns"]:
            turns_total += 1
            if turn["category"]:
                judged += 1
                categories[turn["category"]] += 1
            if not turn["advanced"]:
                reasons[turn["reason_code"]] += 1
        longest_runs[min(ride["longest_no_advance"], 3)] += 1
        if not row.submitted:
            unsent += 1   # asked and coached, never sent (a class that ends mid-way leaves some)
        if not row.submitted or row.hidden:
            continue
        submitted += 1
        submitted_by.add(row.student_id)
        first, last = _first_question(ride["turns"]), ride["turns"][-1] if ride["turns"] else None
        first_levels[_level_key(first)] += 1
        final_levels[_level_key(last)] += 1
        movement[_movement(first, last)] += 1
        distances.append(ride["distance_m"])
        arrivals += ride["arrived"]

    def levels(counter):
        return {key: counter.get(key, 0) for key in (*qc.LEVELS, "none")}

    joined = db.query(func.count(SessionParticipant.id)).filter_by(session_id=s.id).scalar()
    return {
        "session": room._public_session(db, s, faculty=True),
        "students": {"joined": joined, "asked": len(asked), "submitted": len(submitted_by)},
        # Every coach turn of the class, submitted or not.
        "turns": {"total": turns_total, "judged": judged,
                  "categories": [{"code": code, "label": label, "level": level,
                                  "level_label": qc.LEVEL_LABEL[level], "count": categories.get(code, 0)}
                                 for code, (label, level) in qc.CATEGORIES.items()],
                  "levels": {key: sum(categories.get(c, 0) for c in qc.QUESTION_CATEGORIES
                                      if qc.level_of(c) == key) for key in qc.LEVELS},
                  "no_advance": {code: reasons.get(code, 0) for code in qc.REASON_CODES},
                  # Conversations by their longest run of turns that did not move (3 = three or more).
                  "longest_no_advance_run": {str(k) if k < 3 else "3+": longest_runs.get(k, 0) for k in range(4)}},
        # Submitted questions that are not hidden from the board.
        "questions": {"submitted": submitted, "unsent": unsent, "arrived": arrivals,
                      "first_level": levels(first_levels), "final_level": levels(final_levels),
                      "movement": {key: movement.get(key, 0) for key in ("deeper", "same", "shallower", "unknown")},
                      "distance_m": room._percentiles(distances)},
        "legacy_rows": legacy_rows,
        "truncated": len(rows) >= ROW_LIMIT,
    }


def _revision_counts(db, question_ids) -> dict[str, int]:
    found = {}
    for start in range(0, len(question_ids), BATCH):
        found.update(db.query(Revision.question_id, func.count())
                     .filter(Revision.question_id.in_(question_ids[start:start + BATCH]))
                     .group_by(Revision.question_id).all())
    return found
