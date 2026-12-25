"""Faculty analysis of one class: how far students went, how deep they asked, where they were curious or lost.

Read-only and rule-based: everything is counted from the turn logs the category judgment already writes
(`classroom._with_turn`) and the walked ride (`question_categories.walk`). No model call, no new table.

What faculty can read, by endpoint:
- `GET /v1/sessions/{id}/analysis`                  the class: distance and depth statistics (mean, median, mode, spread,
                                                     histogram, a normal curve for reference), the 정·반·합 summary, and
                                                     the slide pages ranked by confusion and by curiosity. Counts only.
- `GET /v1/sessions/{id}/analysis/students`         one row per student who joined (join number; name and school email
                                                     only for students who signed in with a school account).
- `GET /v1/sessions/{id}/analysis/students/{n}`     one student's questions: first and final wording, how each moved, the
                                                     kinds of every turn, the class rating. Never the coach's dialogue.

A student's distance is the same ride the student sees on their own dashboard: every question of theirs, walked one
after the other (an open class counts sent questions only; a closed class counts all of them).

Small classes are labelled, never hidden: under SMALL_N students the numbers are "표본 적음"; under REFERENCE_N the
normal curve is "참고용". Distance has a ceiling (ARRIVAL_QUESTIONS questions, deepest 300 m each), so the class
curve is bunched against it and the normal curve is only a guide to the shape.
"""
from __future__ import annotations

import math
import statistics
from collections import Counter, defaultdict

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func
from sqlalchemy.orm import Session

from . import classroom as room
from . import question_categories as qc
from .classroom import SessionParticipant, SessionQuestion
from .dashboard import (BATCH, ROW_LIMIT, _log_categories, _movement, _first_question, _revision_counts,
                        _texts_by_question)
from .live_slides import QuestionSlide
from .security import actor, session
from .storage import User

router = APIRouter(prefix="/v1")

SMALL_N = 5            # under this many students the statistics are marked "표본 적음"
REFERENCE_N = 30       # under this many students the normal curve is marked "참고용"
BIN_M = 100            # distance histogram bin (one shallow question)
MAX_M = qc.ARRIVAL_QUESTIONS * qc.STRIDE_M["deep"]
DEPTH_BIN = 0.5
RANK = qc.LEVEL_RANK
NAME_OF_RANK = {1: "shallow", 2: "mid", 3: "deep"}


# ---------- statistics (pure) ----------

def _round(value, digits=2):
    return None if value is None else round(float(value), digits)


def histogram(values, width, low, high):
    """Counts per bin of `width` from `low` up to and including `high` (the last bin is closed)."""
    count = max(1, math.ceil((high - low) / width) + (1 if (high - low) % width == 0 else 0))
    bins = [{"from": _round(low + i * width), "to": _round(low + (i + 1) * width), "count": 0} for i in range(count)]
    for v in values:
        bins[min(count - 1, max(0, int((v - low) // width)))]["count"] += 1
    return bins


def describe(values, *, width, low, high, unit_digits=2):
    """Mean, median, mode (the fullest bin; ties are listed), spread, quartiles, min/max and the histogram."""
    n = len(values)
    sample = {"n": n, "small": n < SMALL_N, "reference_only": n < REFERENCE_N}
    if not n:
        return {"sample": sample, "mean": None, "median": None, "mode": None, "sd": None, "min": None, "max": None,
                "q1": None, "q3": None, "histogram": [], "normal": None}
    bins = histogram(values, width, low, high)
    top = max(b["count"] for b in bins)
    modes = [b for b in bins if b["count"] == top]
    q1 = q3 = None
    if n >= 2:
        q1, _, q3 = statistics.quantiles(values, n=4, method="inclusive")
    sd = statistics.pstdev(values) if n >= 2 else 0.0
    return {"sample": sample, "mean": _round(statistics.fmean(values), unit_digits),
            "median": _round(statistics.median(values), unit_digits),
            "mode": {"bins": [{"from": b["from"], "to": b["to"]} for b in modes], "count": top, "tied": len(modes) > 1},
            "sd": _round(sd, unit_digits), "min": _round(min(values), unit_digits), "max": _round(max(values), unit_digits),
            "q1": _round(q1, unit_digits), "q3": _round(q3, unit_digits),
            "histogram": bins, "normal": _normal(values, bins, width, sd)}


def _normal(values, bins, width, sd):
    """A normal curve with the sample's mean and spread, drawn on the histogram's scale. For comparing the
    shape only: it needs a few students and a spread, and it is not drawn without them."""
    n = len(values)
    if n < SMALL_N or sd <= 0:
        return None
    mean = statistics.fmean(values)
    points = []
    for b in bins:
        x = (b["from"] + b["to"]) / 2
        pdf = math.exp(-0.5 * ((x - mean) / sd) ** 2) / (sd * math.sqrt(2 * math.pi))
        points.append({"x": _round(x), "y": _round(n * width * pdf)})
    return {"points": points, "reference_only": n < REFERENCE_N}


def level_name(rank_value):
    """The level a mean or median rank is closest to."""
    return NAME_OF_RANK[min(3, max(1, int(rank_value + 0.5)))]


# ---------- loading ----------

class Roster:
    """Join order is the student's number, as the live roster shows it. Names only for school-account students."""

    def __init__(self, db, s):
        from types import SimpleNamespace
        rows = (db.query(SessionParticipant.user_id, SessionParticipant.joined_at).filter_by(session_id=s.id)
                .order_by(SessionParticipant.joined_at, SessionParticipant.id).all())
        who = room._google_students(db, [SimpleNamespace(student_id=r.user_id) for r in rows])
        self.items = [{"user_id": r.user_id, "number": i, "joined_at": room._iso(r.joined_at),
                       "name": (who.get(r.user_id) or {}).get("name"), "email": (who.get(r.user_id) or {}).get("email")}
                      for i, r in enumerate(rows, 1)]
        self.by_user = {i["user_id"]: i for i in self.items}


def _load(db, s):
    """Question rows (own words not read), their turn counts and slide pages: three queries plus one per 500."""
    rows = (db.query(SessionQuestion.id, SessionQuestion.question_id, SessionQuestion.student_id,
                     SessionQuestion.submitted, SessionQuestion.hidden, SessionQuestion.latest_coaching_json)
            .filter_by(session_id=s.id).order_by(SessionQuestion.created_at, SessionQuestion.id)
            .limit(ROW_LIMIT).all())
    # Class averages and distributions use every student's every question, sent or not, open class or closed.
    # Nothing here shows one student's words: individual cases stay on the teacher's board (sent questions only).
    counts = _revision_counts(db, [r.question_id for r in rows])
    pages = dict(db.query(QuestionSlide.question_id, QuestionSlide.page).join(
        SessionQuestion, SessionQuestion.id == QuestionSlide.question_id).filter(SessionQuestion.session_id == s.id).all())
    return rows, counts, pages


def _rides(rows, counts, pages):
    """Walk every student's questions as one ride (in the order they asked) and every question on its own."""
    by_student = defaultdict(list)
    legacy = 0
    for row in rows:
        cats, _, is_legacy = _log_categories(row, 1 + counts.get(row.question_id, 0))
        if is_legacy:
            legacy += 1
            continue
        by_student[row.student_id].append((row, cats))
    students = {}
    for student_id, items in by_student.items():
        all_cats = [c for _, cats in items for c in cats]
        ride = qc.walk(all_cats)
        questions, at = [], 0
        for row, cats in items:
            turns = ride["turns"][at:at + len(cats)]
            first, last = _first_question(turns), turns[-1] if turns else None
            questions.append({"row": row, "page": pages.get(row.id), "turns": turns, "cats": cats,
                              "first": first, "last": last, "movement": _movement(first, last),
                              "distance_after": turns[-1]["distance_m"] if turns else 0})
            at += len(cats)
        students[student_id] = {"ride": ride, "questions": questions}
    return students, legacy


def _mean_rank(turns):
    ranks = [RANK[t["level"]] for t in turns if t["level"]]
    return statistics.fmean(ranks) if ranks else None


def _student_row(entry, data):
    ride, questions = data["ride"], data["questions"]
    turns = ride["turns"]
    first, last = _first_question(turns), turns[-1] if turns else None
    depth = _mean_rank(turns)
    return {"number": entry["number"], "name": entry["name"], "email": entry["email"],
            "questions": len(questions), "submitted": sum(1 for q in questions if q["row"].submitted),
            "turns": len(turns), "counted": ride["questions"], "distance_m": ride["distance_m"],
            "arrived": ride["arrived"], "mean_depth": _round(depth),
            "depth_level": level_name(depth) if depth is not None else None,
            "first_level": first["level"] if first else None, "final_level": last["level"] if last else None,
            "movement": _movement(first, last), "longest_no_advance": ride["longest_no_advance"]}


# ---------- class analysis ----------

def _pages(students):
    """Per slide page: what was asked, where the words stalled, and two rankings (confusion, curiosity)."""
    acc = defaultdict(lambda: {"questions": 0, "who": set(), "turns": 0, "gap": 0, "rewrites": 0, "stalled": 0,
                               "stuck": 0, "asked": 0, "rank_sum": 0, "deep": 0})
    for student_id, data in students.items():
        for q in data["questions"]:
            a = acc[q["page"]]
            a["questions"] += 1
            a["who"].add(student_id)
            rewrites = max(0, len(q["turns"]) - 1)
            a["rewrites"] += rewrites
            a["stuck"] += rewrites > 0 and q["movement"] != "deeper"   # rewritten, and still no deeper than it began
            for t in q["turns"]:
                a["turns"] += 1
                a["gap"] += t["category"] == "lack_of_understanding"
                a["stalled"] += not t["advanced"]
                if t["level"]:
                    a["asked"] += 1
                    a["rank_sum"] += RANK[t["level"]]
                    a["deep"] += t["level"] == "deep"
    items = []
    for page, a in acc.items():
        # A gap word is also a stalled word, so it counts twice. Rewriting alone is not confusion (the coach asks
        # for it): only a question rewritten without getting any deeper counts.
        score = a["gap"] + a["stalled"] + a["stuck"]
        items.append({"page": page, "questions": a["questions"], "students": len(a["who"]), "turns": a["turns"],
                      "understanding_gap": a["gap"], "rewrites": a["rewrites"], "stalled": a["stalled"],
                      "stuck_questions": a["stuck"],
                      "question_turns": a["asked"], "deep_questions": a["deep"],
                      "mean_depth": _round(a["rank_sum"] / a["asked"]) if a["asked"] else None,
                      "confusion_score": score, "thin": a["questions"] < 3})
    in_page_order = sorted(items, key=lambda i: (i["page"] is None, i["page"] or 0))
    confusion = sorted((i for i in items if i["confusion_score"] > 0),
                       key=lambda i: (-i["confusion_score"], -i["students"], i["page"] is None, i["page"] or 0))
    curiosity = sorted(items, key=lambda i: (-i["questions"], -(i["mean_depth"] or 0), i["page"] is None, i["page"] or 0))
    return {"pages": in_page_order,
            "order": {"confusion": [i["page"] for i in confusion], "curiosity": [i["page"] for i in curiosity]},
            "confusion_rule": "혼란 점수 = 이해 부족 말(두 번 셈) + 전진하지 못한 말 + 고쳐 썼는데도 더 깊어지지 않은 질문"}


def _synthesis(students):
    """정 (how they opened) · 반 (what held them back) · 합 (where they ended up), per question."""
    first, final, movement = Counter(), Counter(), Counter()
    reasons, runs = Counter(), Counter()
    turns_total = stalled = 0
    for data in students.values():
        for q in data["questions"]:
            first[q["first"]["level"] if q["first"] else "none"] += 1
            final[q["last"]["level"] if q["last"] and q["last"]["level"] else "none"] += 1
            movement[q["movement"]] += 1
            streak = longest = 0
            for t in q["turns"]:
                turns_total += 1
                if not t["advanced"]:
                    stalled += 1
                    reasons[t["reason_code"]] += 1
                streak = 0 if t["advanced"] else streak + 1
                longest = max(longest, streak)
            runs[min(longest, 3)] += 1
    n = sum(first.values())
    levels = lambda c: {k: c.get(k, 0) for k in (*qc.LEVELS, "none")}
    pct = lambda part, whole: round(100 * part / whole) if whole else None
    arrived = sum(1 for d in students.values() if d["ride"]["arrived"])
    deeper = movement.get("deeper", 0)
    return {
        "questions": n,
        "thesis": {"first_level": levels(first), "shallow_share": pct(first.get("shallow", 0), n),
                   "headline": f"질문 {n}개 중 {first.get('shallow', 0)}개가 확인하는 질문으로 시작했어요." if n else None},
        "antithesis": {"stalled_turns": stalled, "turns": turns_total, "stalled_share": pct(stalled, turns_total),
                       "reasons": {c: reasons.get(c, 0) for c in qc.REASON_CODES},
                       "longest_no_advance_run": {str(k) if k < 3 else "3+": runs.get(k, 0) for k in range(4)},
                       "headline": f"전체 {turns_total}번 중 {stalled}번은 질문으로 인정되지 않아 전진하지 못했어요." if turns_total else None},
        "synthesis": {"final_level": levels(final), "movement": {k: movement.get(k, 0) for k in ("deeper", "same", "shallower", "unknown")},
                      "deeper_share": pct(deeper, n), "arrived_students": arrived,
                      "headline": f"질문 {n}개 중 {deeper}개는 고쳐 쓰는 동안 더 깊어졌어요." if n else None},
    }


def class_analysis(db, s, roster=None):
    rows, counts, pages = _load(db, s)
    students, legacy = _rides(rows, counts, pages)
    distances = [d["ride"]["distance_m"] for d in students.values()]
    depths = [m for m in (_mean_rank(d["ride"]["turns"]) for d in students.values()) if m is not None]
    asked = [RANK[t["level"]] for d in students.values() for t in d["ride"]["turns"] if t["level"]]
    kinds = Counter(t["level"] for d in students.values() for t in d["ride"]["turns"] if t["level"])
    ceiling = {"max_m": MAX_M, "questions": qc.ARRIVAL_QUESTIONS,
               "note": f"질문 {qc.ARRIVAL_QUESTIONS}개에서 도착하고 끝나므로 {MAX_M}m가 상한이에요. 상한 근처에 몰리면 정규분포 모양과 달라져요."}
    distance = describe(distances, width=BIN_M, low=0, high=MAX_M)
    distance["arrived"] = {"students": sum(1 for d in students.values() if d["ride"]["arrived"]), "of": len(students)}
    distance["ceiling"] = ceiling
    top = kinds.most_common()
    depth_questions = {"counts": {k: kinds.get(k, 0) for k in qc.LEVELS}, "n": len(asked),
                       "mean": _round(statistics.fmean(asked)) if asked else None,
                       "median": level_name(statistics.median(asked)) if asked else None,
                       "mode": [lv for lv, c in top if c == top[0][1]] if top else []}
    depth_students = describe(depths, width=DEPTH_BIN, low=1, high=3)
    return {
        "session": {"id": s.id, "status": s.status},
        "joined": len(roster.items) if roster else None,
        "analysed": {"students": len(students), "questions": sum(len(d["questions"]) for d in students.values()),
                     "legacy_rows": legacy, "counted_questions": "open class: sent only; closed class: all"},
        "distance": distance,
        "depth": {"questions": depth_questions, "students": depth_students},
        "synthesis": _synthesis(students),
        "pages": _pages(students),
        "truncated": len(rows) >= ROW_LIMIT,
    }


@router.get("/sessions/{session_id}/analysis")
def analysis(session_id: str, response: Response, db: Session = Depends(session), user: User = Depends(actor)):
    """Faculty only: the class's distance and depth statistics, the 정·반·합 summary, and confusion by slide page."""
    s = room._faculty_session(db, session_id, user)
    response.headers["Cache-Control"] = "no-store"
    joined = db.query(func.count(SessionParticipant.id)).filter_by(session_id=s.id).scalar()
    body = class_analysis(db, s)
    body["joined"] = joined
    return body


# ---------- students ----------

@router.get("/sessions/{session_id}/analysis/students")
def analysis_students(session_id: str, response: Response, db: Session = Depends(session),
                      user: User = Depends(actor)):
    """Faculty only: every student who joined, with the ride they made. Name and school email only for students
    who signed in with a school account; the rest are known by their join number."""
    s = room._faculty_session(db, session_id, user)
    response.headers["Cache-Control"] = "no-store"
    roster = Roster(db, s)
    rows, counts, pages = _load(db, s)
    students, legacy = _rides(rows, counts, pages)
    out = []
    for entry in roster.items:
        data = students.get(entry["user_id"])
        out.append(_student_row(entry, data) if data else
                   {"number": entry["number"], "name": entry["name"], "email": entry["email"], "questions": 0,
                    "submitted": 0, "turns": 0, "counted": 0, "distance_m": 0, "arrived": False, "mean_depth": None,
                    "depth_level": None, "first_level": None, "final_level": None, "movement": "unknown",
                    "longest_no_advance": 0})
    return {"session": {"id": s.id, "status": s.status}, "students": out, "legacy_rows": legacy,
            "truncated": len(rows) >= ROW_LIMIT}


@router.get("/sessions/{session_id}/analysis/students/{number}")
def analysis_student(session_id: str, number: int, response: Response, db: Session = Depends(session),
                     user: User = Depends(actor)):
    """Faculty only: one student's questions — first and final wording, how each moved, the kind of every turn.
    The coach's dialogue and the words in between are not returned."""
    from .feedback import SessionFeedback
    s = room._faculty_session(db, session_id, user)
    response.headers["Cache-Control"] = "no-store"
    roster = Roster(db, s)
    entry = next((i for i in roster.items if i["number"] == number), None)
    if not entry:
        raise HTTPException(404, "Student not found")
    rows = (db.query(SessionQuestion.id, SessionQuestion.question_id, SessionQuestion.student_id,
                     SessionQuestion.submitted, SessionQuestion.hidden, SessionQuestion.latest_coaching_json)
            .filter_by(session_id=s.id, student_id=entry["user_id"])
            .order_by(SessionQuestion.created_at, SessionQuestion.id).limit(ROW_LIMIT).all())
    if s.status != "CLOSED":
        rows = [r for r in rows if r.submitted]
    counts = _revision_counts(db, [r.question_id for r in rows])
    pages = dict(db.query(QuestionSlide.question_id, QuestionSlide.page).join(
        SessionQuestion, SessionQuestion.id == QuestionSlide.question_id)
        .filter(SessionQuestion.session_id == s.id, SessionQuestion.student_id == entry["user_id"]).all())
    students, legacy = _rides(rows, counts, pages)
    data = students.get(entry["user_id"])
    texts = _texts_by_question(db, [r.question_id for r in rows])
    questions = []
    for q in (data["questions"] if data else []):
        words = texts.get(q["row"].question_id) or [""]
        questions.append({
            "id": q["row"].id, "page": q["page"], "submitted": bool(q["row"].submitted), "hidden": bool(q["row"].hidden),
            "first": words[0], "final": words[-1], "rewrites": max(0, len(words) - 1),
            "first_level": q["first"]["level"] if q["first"] else None,
            "final_level": q["last"]["level"] if q["last"] else None, "movement": q["movement"],
            "kinds": [{"label": qc.label_of(t["category"]) or "판정 보류", "level": t["level"], "advanced": t["advanced"]}
                      for t in q["turns"]],
            "distance_m": q["distance_after"]})
    feedback = db.get(SessionFeedback, (s.id, entry["user_id"]))
    return {"session": {"id": s.id, "status": s.status},
            "student": {k: entry[k] for k in ("number", "name", "email", "joined_at")},
            "ride": _student_row(entry, data) if data else None,
            "questions": questions, "legacy_rows": legacy,
            "feedback": {"rating": feedback.rating, "comment": feedback.comment} if feedback else None}


# ---------- one slide page ----------

@router.get("/sessions/{session_id}/analysis/pages/{page}")
def analysis_page(session_id: str, page: str, response: Response, db: Session = Depends(session),
                  user: User = Depends(actor)):
    """Faculty only: the questions asked on one slide page (`unknown` = questions with no recorded page), each with
    who asked, the first and final wording and how it moved. The coach's dialogue and in-between words are not returned.
    Questions the student did not send are not listed (no words, no name): only their number is, as `not_sent`."""
    s = room._faculty_session(db, session_id, user)
    if page == "unknown":
        wanted = None
    elif page.isdigit() and 0 < int(page) < 100000:
        wanted = int(page)
    else:
        raise HTTPException(404, "Page not found")
    response.headers["Cache-Control"] = "no-store"
    roster = Roster(db, s)
    rows, counts, pages = _load(db, s)
    students, legacy = _rides(rows, counts, pages)
    on_page = [(student_id, q) for student_id, data in students.items() for q in data["questions"] if q["page"] == wanted]
    # Only questions the student sent to the teacher are shown with words and a name; the others are counted.
    picked = [(student_id, q) for student_id, q in on_page if q["row"].submitted]
    not_sent = len(on_page) - len(picked)
    texts = _texts_by_question(db, [q["row"].question_id for _, q in picked])
    out = []
    for student_id, q in picked:
        entry = roster.by_user.get(student_id) or {"number": None, "name": None}
        words = texts.get(q["row"].question_id) or [""]
        out.append({
            "id": q["row"].id, "number": entry["number"], "name": entry["name"],
            "submitted": bool(q["row"].submitted), "hidden": bool(q["row"].hidden),
            "first": words[0], "final": words[-1], "rewrites": max(0, len(words) - 1),
            "first_level": q["first"]["level"] if q["first"] else None,
            "final_level": q["last"]["level"] if q["last"] else None, "movement": q["movement"],
            "stalled": sum(1 for t in q["turns"] if not t["advanced"])})
    out.sort(key=lambda x: ((x["number"] is None), x["number"] or 0, x["id"]))
    return {"session": {"id": s.id, "status": s.status}, "page": wanted, "questions": out, "not_sent": not_sent,
            "legacy_rows": legacy,
            "truncated": len(rows) >= ROW_LIMIT}
