"""Question categories (v3 ch.12) and the distance they earn (v3 ch.5).

One table, read by the judgment (step 1~2 of the v3 rebuild plan) and by the dashboards.
The model picks one of 20 categories; the server derives everything else from it:

- level: shallow / mid / deep for the 16 question categories, none for the 4 non-question ones
- distance: +100 m / +200 m / +300 m per question; non-questions do not move
- arrival: the 10th question that moves arrives; non-questions are not counted
- reason code: why a turn did not move (the screen shows a fixed notice for it)

Category codes are the ones of the team's answer key (tests/fixtures/question_category_eval.jsonl,
PR #130). Reason codes are the names of the rebuild plan.
"""
from __future__ import annotations

# code -> (Korean label, level). Order: shallow, mid, deep questions, then non-questions.
CATEGORIES: dict[str, tuple[str, str | None]] = {
    "verification": ("확인", "shallow"),
    "disjunctive": ("택일", "shallow"),
    "concept_completion": ("개념 완성", "shallow"),
    "feature_specification": ("특성 명시", "shallow"),
    "quantification": ("수량", "shallow"),
    "definition": ("정의", "shallow"),
    "example": ("예시", "mid"),
    "comparison": ("비교", "mid"),
    "causal_antecedent": ("원인", "mid"),
    "causal_consequence": ("결과", "mid"),
    "interpretation": ("해석", "deep"),
    "goal_orientation": ("목표", "deep"),
    "instrumental_procedural": ("절차", "deep"),
    "enablement": ("가능 조건", "deep"),
    "expectational": ("기대 불일치", "deep"),
    "judgmental": ("판단", "deep"),
    # Not questions: never move, never counted toward arrival.
    "lack_of_understanding": ("이해 부족", None),
    "assertion": ("진술", None),
    "request": ("요청", None),
    "off_topic": ("해당 없음", None),
}

QUESTION_CATEGORIES = tuple(code for code, (_, level) in CATEGORIES.items() if level)
NON_QUESTION_CATEGORIES = tuple(code for code, (_, level) in CATEGORIES.items() if not level)

LEVELS = ("shallow", "mid", "deep")
LEVEL_RANK = {"shallow": 1, "mid": 2, "deep": 3}
LEVEL_LABEL = {"shallow": "얕음", "mid": "중간", "deep": "깊음", None: "없음"}
STRIDE_M = {"shallow": 100, "mid": 200, "deep": 300}
ARRIVAL_QUESTIONS = 10

# Why a turn did not move. The four non-question categories, plus a turn the judgment could not
# decide (model failure, fallback, a record from before the v3 judgment).
REASON_OF = {"assertion": "statement", "request": "request",
             "lack_of_understanding": "understanding_gap", "off_topic": "off_topic"}
UNJUDGED = "unjudged"
REASON_CODES = (*REASON_OF.values(), UNJUDGED)

# Team decision ③: one notice for every reason code (the screen may show it next to the distance).
NO_ADVANCE_NOTICE = "질문으로 판정되지 않아 전진하지 못했습니다"

# Stored in session_questions.level (decision ①: no new column values, so older code never breaks).
UNASSESSED = "unassessed"


def level_of(category: str | None) -> str | None:
    entry = CATEGORIES.get(category or "")
    return entry[1] if entry else None


def label_of(category: str | None) -> str | None:
    entry = CATEGORIES.get(category or "")
    return entry[0] if entry else None


def stored_level(category: str | None) -> str:
    """Value for the level column: the derived level, or 'unassessed' for anything that does not move."""
    return level_of(category) or UNASSESSED


def judge_turn(category: str | None) -> dict:
    """What one turn earns. Unknown or missing categories never move."""
    level = level_of(category)
    if level:
        return {"category": category, "level": level, "advanced": True, "gain_m": STRIDE_M[level],
                "reason_code": None}
    known = category in CATEGORIES
    return {"category": category if known else None, "level": None, "advanced": False, "gain_m": 0,
            "reason_code": REASON_OF.get(category or "", UNJUDGED)}


def turn_log_fields(coaching: dict) -> dict:
    """Compact fields the turn log keeps for the dashboards: the category code only (never text).

    The v3 judgment puts its category in coaching["category"]; older coaching has none and
    adds nothing, so the log stays as it was.
    """
    category = coaching.get("category") if isinstance(coaching, dict) else None
    return {"cat": category} if isinstance(category, str) and category in CATEGORIES else {}


def walk(categories: list[str | None]) -> dict:
    """The ride of one conversation, turn by turn.

    Returns each turn's result with the distance after it, the number of questions that
    moved, whether and at which turn the 10th question arrived, and the longest run of
    turns that did not move (an operations signal, v3 ch.12).
    """
    turns, distance, counted, arrived_at = [], 0, 0, None
    streak = longest = 0
    for index, category in enumerate(categories, 1):
        result = judge_turn(category)
        if result["advanced"] and arrived_at is None:
            distance += result["gain_m"]
            counted += 1
            if counted == ARRIVAL_QUESTIONS:
                arrived_at = index
        elif result["advanced"]:
            # After arrival the ride is over; later questions are kept but add nothing.
            result = {**result, "gain_m": 0}
        streak = 0 if result["advanced"] else streak + 1
        longest = max(longest, streak)
        turns.append({**result, "distance_m": distance})
    return {"turns": turns, "distance_m": distance, "questions": counted, "goal": ARRIVAL_QUESTIONS,
            "arrived": arrived_at is not None, "arrived_at_turn": arrived_at,
            "longest_no_advance": longest, "trailing_no_advance": streak}


# ---------- level guide (a small side card on the dashboard, hover for the reason) ----------
# One short line per level and per category, shown as a tooltip. Source: v3 ch.12 and the answer key.

GUIDE_VERSION = "v3-ch12"

LEVEL_TIP = {"shallow": "답이 하나로 정해진 질문",
             "mid": "두 가지를 이어 보는 질문",
             "deep": "스스로 따지고 판단하는 질문"}

CATEGORY_TIP = {
    "verification": "맞다·아니다로 답이 끝나요",
    "disjunctive": "답이 주어진 보기 안에 있어요",
    "concept_completion": "누가·언제·어디 같은 빈칸 하나를 채워요",
    "feature_specification": "이미 있는 특징을 꺼내 나열해요",
    "quantification": "숫자 하나가 답이에요",
    "definition": "뜻 한 문장으로 답이 정해져요",
    "example": "개념을 실제 장면에 옮겨 봐야 해요",
    "comparison": "두 대상을 나란히 놓고 기준을 세워요",
    "causal_antecedent": "현상과 그 이유를 이어야 해요",
    "causal_consequence": "바뀐 조건 뒤에 올 일을 추론해요",
    "interpretation": "자료를 읽고 의미를 스스로 세워요",
    "goal_orientation": "드러나지 않은 의도를 짐작해요",
    "instrumental_procedural": "목표까지 가는 단계를 설계해요",
    "enablement": "무엇이 있어야 되는지 따져요",
    "expectational": "내 예상을 세우고 어긋남을 따져야 해요",
    "judgmental": "기준을 세워 스스로 평가해요",
    "lack_of_understanding": "묻는 대상이 없어 질문으로 세지 않아요",
    "assertion": "주장은 질문으로 세지 않아요",
    "request": "부탁은 질문으로 세지 않아요",
    "off_topic": "수업과 상관없는 말이에요",
}

# What the student did in a turn, said to them (journey: "why did this turn move?").
CATEGORY_DID = {
    "verification": "맞는지 확인했어요", "disjunctive": "둘 중 무엇인지 물었어요",
    "concept_completion": "빈칸 하나를 물었어요", "feature_specification": "특징을 물었어요",
    "quantification": "수치를 물었어요", "definition": "뜻을 물었어요",
    "example": "실제 예를 물었어요", "comparison": "둘을 견줘 물었어요",
    "causal_antecedent": "이유를 물었어요", "causal_consequence": "그 뒤에 올 일을 물었어요",
    "interpretation": "자료의 의미를 물었어요", "goal_orientation": "숨은 의도를 물었어요",
    "instrumental_procedural": "방법과 순서를 물었어요", "enablement": "필요한 조건을 물었어요",
    "expectational": "예상과 어긋난 이유를 물었어요", "judgmental": "더 나은지 따져 물었어요",
    "lack_of_understanding": "모르는 곳을 말했어요", "assertion": "내 생각을 말했어요",
    "request": "알려 달라고 부탁했어요", "off_topic": "수업 밖 이야기를 했어요",
}
UNJUDGED_BASIS = {"did": "이번 말은 판정하지 못했어요", "why": "다시 한 번 질문으로 적어 보세요"}


def basis(category: str | None) -> dict:
    """Why a turn moved (or did not): its category, its level, what the student did and why it counts."""
    if category not in CATEGORIES:
        return {"label": None, "level": None, **UNJUDGED_BASIS}
    label, level = CATEGORIES[category]
    return {"label": label, "level": level, "did": CATEGORY_DID[category], "why": CATEGORY_TIP[category]}


CENTER_TIP = "질문이 여러 개 섞이면 가장 깊은 쪽으로 봐요"
OUTSIDE_TIP = "질문이 아니라서 전진하지 않아요"


def level_guide() -> dict:
    """Three circles with their categories, one hover line each; non-questions outside."""
    def item(code):
        label, level = CATEGORIES[code]
        return {"code": code, "label": label, "tip": CATEGORY_TIP[code]}

    return {
        "version": GUIDE_VERSION,
        "levels": [{"level": level, "label": LEVEL_LABEL[level], "gain_m": STRIDE_M[level], "tip": LEVEL_TIP[level],
                    "categories": [item(c) for c in QUESTION_CATEGORIES if level_of(c) == level]}
                   for level in LEVELS],
        "center_tip": CENTER_TIP,
        "outside": {"tip": OUTSIDE_TIP, "categories": [item(c) for c in NON_QUESTION_CATEGORIES]},
    }
