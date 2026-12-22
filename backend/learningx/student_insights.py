"""What a student's own questions add up to: patterns, build-up, good points and gaps, next-class actions.

Everything here is computed from the walked ride (`question_categories.walk`) and the student's own words,
with fixed rules and no model call, so it costs no round trip, never changes between two reads, and says nothing
about other students. The numbers in every sentence are counted from the ride, never estimated.

Principles the review is read against (the product's own: the student writes the question, the coach only
points a direction; a question grows from the student's own thinking and goes past checking a fact):
  키워 가기 (build-up) · 이해를 넘어서기 · 내 생각에서 출발하기 · 질문으로 묻기 · 다양하게 묻기
"""
from __future__ import annotations

from collections import Counter

from . import question_categories as qc

RANK = qc.LEVEL_RANK
QUOTE_CHARS = 40
MIN_FOR_PATTERN = 3        # question turns needed before habits are read from them
STEP_LIMIT = 80            # build-up bars drawn at most

# ---------- the tag next to a question's journey and the growth card ----------

# (change, level kept/reached) -> short tag. A question is only "kept" at a depth the student actually held:
# the tag never claims a depth for a question that was sent once, or that stayed a plain check.
CHANGE_LABEL = {
    ("deeper", None): "더 깊어졌어요",
    ("shallower", None): "범위를 좁혔어요",
    ("same", "deep"): "깊이를 지켰어요",
    ("same", "mid"): "같은 깊이에서 다듬었어요",
    ("same", "shallow"): "아직 확인하는 질문이에요",
}
GROWTH_MESSAGE = {
    ("deeper", None): "처음 질문보다 한 걸음 더 깊이 들어갔어요.",
    ("shallower", None): "마지막에는 범위를 좁혀서 분명하게 물었어요.",
    ("same", "deep"): "처음부터 깊이 따지는 질문이었고, 마지막까지 그 깊이를 지켰어요.",
    ("same", "mid"): "처음 질문과 같은 깊이에서 표현을 다듬었어요.",
    ("same", "shallow"): "처음과 마지막 모두 답이 정해진 질문이었어요. 이유나 비교로 한 걸음 더 나아갈 여지가 있어요.",
    ("single", None): "질문 하나를 한 번에 정리했어요. 고쳐 쓰면 깊이가 어떻게 달라지는지 볼 수 있어요.",
}


def change_of(turns: list[dict]) -> tuple[str, str | None]:
    """How a run of turns ended up compared with where it began, and the depth it ended at.

    "unknown": nothing judged, or the run ended on something that is not a question (so no depth is claimed).
    "single": only one question was asked, so there is nothing to compare.
    """
    asked = [t for t in turns if t["level"]]
    if not asked or not turns or not turns[-1]["level"]:
        return "unknown", None
    last = turns[-1]["level"]
    if len(asked) == 1:
        return "single", last
    delta = RANK[last] - RANK[asked[0]["level"]]
    return ("deeper" if delta > 0 else "shallower" if delta < 0 else "same"), last


def peak_of(turns: list[dict]) -> int:
    """The deepest rank any question in the run reached (0 when none was a question)."""
    return max((RANK[t["level"]] for t in turns if t["level"]), default=0)


def _lookup(table, change, level):
    return table.get((change, level)) or table.get((change, None))


def _dipped(change, level, peak):
    """Began and ended at the same depth, but went deeper in between: neither "kept" nor "stayed"."""
    return change == "same" and level is not None and bool(peak) and peak > RANK[level]


def change_label(change: str, level: str | None, peak: int = 0) -> str | None:
    if _dipped(change, level, peak):
        return "중간에 깊어졌다 돌아왔어요"
    return _lookup(CHANGE_LABEL, change, level)


def growth_message(change: str, level: str | None, peak: int = 0) -> str | None:
    if _dipped(change, level, peak):
        return "처음과 마지막은 같은 깊이였지만, 중간에는 더 깊이 들어간 질문도 있었어요."
    return _lookup(GROWTH_MESSAGE, change, level)


# ---------- sentence frames for kinds the student can try next (blanks, never lesson content) ----------

CATEGORY_FRAME = {
    "example": "…의 실제 예를 하나 들면 무엇인가요?",
    "comparison": "…와 …는 무엇이 다른가요?",
    "causal_antecedent": "…는 왜 …가 되나요?",
    "causal_consequence": "…가 바뀌면 그 뒤에 무엇이 달라지나요?",
    "interpretation": "이 자료는 …라는 뜻으로 읽히는데, 왜 그렇게 볼 수 있나요?",
    "goal_orientation": "…는 무엇을 위해 …했을까요?",
    "instrumental_procedural": "…를 하려면 어떤 순서로 해야 하나요?",
    "enablement": "…가 가능하려면 무엇이 갖춰져야 하나요?",
    "expectational": "…일 거라 예상했는데 …였어요. 왜 어긋났을까요?",
    "judgmental": "…와 …중 …기준으로 무엇이 더 나은가요?",
}
# What to try next at each level, in the order that is the easiest step up.
NEXT_KINDS = {
    "mid": ("causal_antecedent", "comparison", "example", "causal_consequence"),
    "deep": ("expectational", "interpretation", "enablement", "judgmental", "instrumental_procedural",
             "goal_orientation"),
}


def quote(text: str, limit: int = QUOTE_CHARS) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _label(code: str) -> str:
    return qc.label_of(code) or code


def _unused(level: str, used: Counter) -> str | None:
    return next((c for c in NEXT_KINDS[level] if not used.get(c)), None)


# ---------- the analysis ----------

def build(turns: list[dict], texts: list[str], groups: list[tuple[int, int]], ride: dict) -> dict | None:
    """turns: the walked turns; texts: the student's words per turn; groups: (start, length) per question;
    ride: the `walk` result (arrival, longest run without moving)."""
    if not turns:
        return None
    asked = [(i, t) for i, t in enumerate(turns) if t["level"]]
    n_all, n_q = len(turns), len(asked)
    seq = [RANK[t["level"]] for _, t in asked]
    kinds = Counter(t["category"] for _, t in asked)
    non = Counter(t["category"] for t in turns if not t["level"] and t["category"])
    share = lambda level: sum(1 for s in seq if s == RANK[level]) / n_q if n_q else 0.0

    buildup = _buildup(turns, asked, seq)
    group_views = _group_views(turns, groups)
    stalls = ride.get("longest_no_advance", 0)
    assertions = [i for i, t in enumerate(turns) if t["category"] == "assertion"]
    followed = [i for i in assertions if i + 1 < n_all and turns[i + 1]["advanced"]]
    stalled = [i for i in assertions if i not in followed]
    top_kind, top_count = kinds.most_common(1)[0] if kinds else (None, 0)
    ctx = dict(turns=turns, texts=texts, asked=asked, seq=seq, kinds=kinds, non=non, share=share, buildup=buildup,
               groups=group_views, stalls=stalls, assertions=assertions, followed=followed, stalled=stalled,
               top_kind=top_kind, top_count=top_count, n_all=n_all, n_q=n_q, arrived=ride.get("arrived", False))
    return {
        "sample": {"questions": n_q, "turns": n_all, "small": n_q < MIN_FOR_PATTERN},
        "patterns": _patterns(ctx),
        "buildup": buildup,
        "review": {"strengths": _strengths(ctx), "gaps": _gaps(ctx)},
        "actions": _actions(ctx),
    }


def _buildup(turns, asked, seq) -> dict:
    """The climb in question order: one bar per turn (a non-question is a flat stop), and how it trended."""
    ups = sum(1 for a, b in zip(seq, seq[1:]) if b > a)
    downs = sum(1 for a, b in zip(seq, seq[1:]) if b < a)
    if len(seq) < MIN_FOR_PATTERN:
        trend = "few"
    elif seq[-1] > seq[0] and ups >= downs:
        trend = "rising"
    elif seq[-1] < seq[0] and downs > ups:
        trend = "falling"
    elif not ups and not downs:
        trend = "flat"
    else:
        trend = "wavy"
    first_deep = next((i + 1 for i, t in asked if t["level"] == "deep"), None)
    stairs = max((_run(seq, lambda a, b: b == a + 1)), default=0)
    steps = [{"turn": i + 1, "level": t["level"], "label": qc.label_of(t["category"]) or "판정 보류"}
             for i, t in enumerate(turns)][:STEP_LIMIT]
    return {"trend": trend, "ups": ups, "downs": downs, "stairs": stairs, "first_deep_turn": first_deep,
            "peak": max(seq) if seq else 0, "steps": steps,
            "message": _buildup_message(trend, seq, ups, downs, first_deep)}


def _buildup_message(trend, seq, ups, downs, first_deep) -> str:
    if trend == "few":
        return f"질문이 {MIN_FOR_PATTERN}개 이상 모이면 깊이가 어떻게 쌓였는지 보여 드려요."
    reach = f" 가장 깊은 질문은 {first_deep}번째 말에서 처음 나왔어요." if first_deep else ""
    if trend == "rising":
        return f"깊이가 {ups}번 올라가며 쌓였어요.{reach}"
    if trend == "falling":
        return f"깊이가 {downs}번 내려갔어요. 앞에서 세운 깊이를 이어 가면 더 멀리 가요.{reach}"
    if trend == "flat":
        return f"모든 질문이 {_name(seq[0])}으로 같은 깊이였어요."
    return f"올라간 걸음 {ups}번, 내려간 걸음 {downs}번이에요.{reach}"


def _run(seq, ok) -> list[int]:
    """Lengths of the unbroken runs where each step satisfies `ok` (a run of 2 rising steps = 3 questions)."""
    runs, current = [], 0
    for a, b in zip(seq, seq[1:]):
        if ok(a, b):
            current += 1
        else:
            if current:
                runs.append(current)
            current = 0
    if current:
        runs.append(current)
    return runs


def _group_views(turns, groups) -> list[dict]:
    out = []
    for start, length in groups:
        part = turns[start:start + length]
        asked = [t for t in part if t["level"]]
        change, level = change_of(part)
        out.append({"start": start, "length": length, "change": change, "level": level,
                    "opener": asked[0]["level"] if asked else None, "asked": len(asked)})
    return out


# ---------- patterns: how this student asks ----------

def _patterns(c) -> list[dict]:
    n_q, n_all = c["n_q"], c["n_all"]
    out = []

    def add(code, title, detail):
        out.append({"code": code, "title": title, "detail": detail})

    if n_q < MIN_FOR_PATTERN:
        add("few", "아직 패턴을 읽기엔 질문이 적어요",
            f"질문으로 인정된 말이 {n_q}번이에요. {MIN_FOR_PATTERN}번 이상 모이면 질문하는 습관을 읽어 드려요.")
        return out
    trend = c["buildup"]["trend"]
    seq = c["seq"]
    if trend == "rising":
        add("rising", "뒤로 갈수록 깊어졌어요", f"첫 질문은 {_name(seq[0])}, 마지막 질문은 {_name(seq[-1])}이었어요.")
    elif trend == "falling":
        add("falling", "뒤로 갈수록 가벼워졌어요", f"첫 질문은 {_name(seq[0])}, 마지막 질문은 {_name(seq[-1])}이었어요.")
    elif trend == "wavy":
        add("wavy", "깊이가 오르락내리락했어요",
            f"올라간 걸음 {c['buildup']['ups']}번, 내려간 걸음 {c['buildup']['downs']}번이었어요.")
    shallow, deep, mid = c["share"]("shallow"), c["share"]("deep"), c["share"]("mid")
    if shallow >= 0.6:
        add("mostly_shallow", "확인하는 질문이 많아요",
            f"질문 {n_q}개 중 {round(shallow * n_q)}개가 뜻·사실을 확인하는 질문이었어요.")
    elif deep >= 0.4:
        add("deep_heavy", "스스로 따지는 질문이 많아요", f"질문 {n_q}개 중 {round(deep * n_q)}개가 따져 묻는 질문이었어요.")
    elif mid >= 0.5:
        add("mid_heavy", "이유와 비교를 자주 물어요", f"질문 {n_q}개 중 {round(mid * n_q)}개가 두 가지를 이어 보는 질문이었어요.")
    openers = [g["opener"] for g in c["groups"] if g["opener"]]
    if len(openers) >= 2 and sum(1 for o in openers if o == "shallow") / len(openers) >= 0.6 and shallow < 0.6:
        add("opens_shallow", "확인으로 시작하는 편이에요",
            f"질문 {len(openers)}개 중 {sum(1 for o in openers if o == 'shallow')}개가 확인하는 질문으로 시작했어요.")
    if _one_kind(c):
        add("one_kind", "한 종류를 반복해요", f"'{_label(c['top_kind'])}' 질문이 {n_q}개 중 {c['top_count']}개였어요.")
    if c["followed"] and len(c["followed"]) / len(c["assertions"]) >= 0.5:
        add("thinks_first", "내 생각을 먼저 말해요",
            f"생각을 말한 {len(c['assertions'])}번 중 {len(c['followed'])}번은 곧바로 질문으로 이어졌어요.")
    elif len(c["stalled"]) >= 2:
        add("says_and_stops", "생각을 말하고 멈춰요",
            f"생각을 말한 {len(c['assertions'])}번 중 {len(c['stalled'])}번은 질문으로 이어지지 못했어요.")
    if c["stalls"] >= 3:
        add("stalls", "전진이 멈춘 구간이 있었어요", f"질문으로 인정되지 않은 말이 연달아 {c['stalls']}번 이어진 때가 있었어요.")
    revised = [g for g in c["groups"] if g["change"] == "deeper"]
    one_shot = [g for g in c["groups"] if g["length"] == 1]
    if revised:
        add("revises_up", "고쳐 쓰며 키워요", f"질문 {len(c['groups'])}개 중 {len(revised)}개는 고쳐 쓰는 동안 더 깊어졌어요.")
    elif len(c["groups"]) >= 2 and len(one_shot) / len(c["groups"]) >= 0.7:
        add("one_shot", "한 번에 정리해 보내는 편이에요", f"질문 {len(c['groups'])}개 중 {len(one_shot)}개는 고쳐 쓰지 않았어요.")
    gaps = c["non"].get("lack_of_understanding", 0)
    if gaps:
        add("says_unknown", "모르는 곳을 말로 꺼내요", f"'모르겠다'는 말이 {gaps}번 있었어요.")
    return out[:4]


def _one_kind(c) -> bool:
    """One kind makes up half the questions, and at least three of them (two of four is not a habit)."""
    return c["n_q"] >= 4 and c["top_count"] >= 3 and c["top_count"] / c["n_q"] >= 0.5


def _name(rank: int) -> str:
    return {1: "확인하는 질문", 2: "이유·비교를 묻는 질문", 3: "따져 묻는 질문"}[rank]


# ---------- good points and gaps, read against the principles ----------

def _strengths(c) -> list[dict]:
    turns, texts, n_q, n_all = c["turns"], c["texts"], c["n_q"], c["n_all"]
    out = []

    def add(principle, title, detail, index=None):
        out.append({"principle": principle, "title": title, "detail": detail,
                    "quote": quote(texts[index]) if index is not None else None,
                    "turn": index + 1 if index is not None else None})

    grew = [g for g in c["groups"] if g["change"] == "deeper"]
    if grew:
        last_turn = grew[-1]["start"] + grew[-1]["length"] - 1
        add("키워 가기", "처음 질문에서 출발해 키워 냈어요",
            f"고쳐 쓰는 동안 더 깊어진 질문이 {len(grew)}개 있어요.", last_turn)
    elif c["buildup"]["stairs"] >= 2:
        add("키워 가기", "한 계단씩 올라갔어요", f"깊이가 {c['buildup']['stairs']}번 연달아 올라갔어요.")
    held = max(_run(c["seq"], lambda a, b: a == b == 3), default=0)
    if held >= 1:
        add("키워 가기", "깊은 질문을 이어 갔어요", f"따져 묻는 질문이 {held + 1}번 연달아 이어졌어요.")
    beyond = [i for i, t in c["asked"] if t["level"] in ("mid", "deep")]
    if beyond:
        add("이해를 넘어서기", "확인에서 멈추지 않고 파고들었어요", f"이유·비교·따져 묻기 질문이 {len(beyond)}번 있었어요.", beyond[0])
    own = [i for i in c["followed"]] + [i for i, t in c["asked"] if t["category"] == "expectational"]
    if own:
        add("내 생각에서 출발하기", "내 생각을 먼저 세우고 질문을 꺼냈어요", "생각이나 예상을 말한 뒤 질문으로 이어 갔어요.", min(own))
    if n_all >= 4 and (n_all - n_q) / n_all <= 0.15:
        add("질문으로 묻기", "말한 거의 모두가 질문이었어요", f"{n_all}번 중 {n_q}번이 질문으로 인정됐어요.")
    kinds = c["kinds"]
    if len(kinds) >= 4 and c["top_count"] / n_q < 0.5:
        names = "·".join(_label(k) for k, _ in kinds.most_common(4))
        add("다양하게 묻기", "여러 종류의 질문을 써 봤어요", f"{len(kinds)}가지 종류를 썼어요 ({names}).")
    if c["arrived"]:
        add("키워 가기", "도착까지 질문을 이어 갔어요", f"질문 {qc.ARRIVAL_QUESTIONS}번을 채워 도착했어요.")
    return out[:4]


def _gaps(c) -> list[dict]:
    turns, texts, n_q, n_all = c["turns"], c["texts"], c["n_q"], c["n_all"]
    out = []

    def add(principle, title, detail, why, index=None):
        out.append({"principle": principle, "title": title, "detail": detail, "why": why,
                    "quote": quote(texts[index]) if index is not None else None,
                    "turn": index + 1 if index is not None else None})

    stuck = [g for g in c["groups"] if g["change"] == "same" and g["level"] == "shallow" and g["asked"] >= 2]
    if stuck:
        last_turn = stuck[-1]["start"] + stuck[-1]["length"] - 1
        add("키워 가기", "고쳐 썼지만 같은 확인 질문에 머물렀어요",
            f"고쳐 쓴 질문 {len(stuck)}개가 처음과 같은 깊이로 끝났어요.",
            "코치가 되묻는 이유나 비교를 질문에 넣으면 깊이가 올라가요.", last_turn)
    elif c["buildup"]["trend"] == "falling":
        add("키워 가기", "뒤로 갈수록 질문이 가벼워졌어요",
            f"내려간 걸음이 {c['buildup']['downs']}번, 올라간 걸음이 {c['buildup']['ups']}번이었어요.",
            "앞에서 세운 깊이를 다음 질문에서 이어 가면 훨씬 멀리 가요.")
    if n_q >= 2 and not any(t["level"] in ("mid", "deep") for _, t in c["asked"]):
        add("이해를 넘어서기", "뜻을 확인하는 질문에서 더 나아가지 못했어요",
            f"질문 {n_q}번이 모두 답이 정해진 질문이었어요.",
            "'왜', '무엇이 다른가'를 붙이면 확인이 이유를 따지는 질문으로 바뀌어요.")
    if c["stalled"]:
        index = c["stalled"][0]
        add("내 생각에서 출발하기", "생각을 말하고 질문으로 잇지 못한 곳이 있어요",
            f"생각을 말한 {len(c['assertions'])}번 중 {len(c['stalled'])}번은 다음 말이 질문이 아니었어요.",
            "생각 뒤에 '그런데 …는 왜 …인가요?'를 붙이면 내 생각이 질문의 출발점이 돼요.", index)
    elif n_q >= 4 and not c["assertions"] and not c["kinds"].get("expectational"):
        add("내 생각에서 출발하기", "내 생각을 먼저 세운 흔적이 없어요",
            "질문 앞에 내 생각이나 예상을 말한 적이 없었어요.",
            "예상을 한 문장 먼저 쓰면 질문이 어긋난 지점을 정확히 짚어요.")
    quiet = n_all - n_q
    if n_all >= 4 and quiet / n_all >= 0.35:
        top = c["non"].most_common(1)
        what = f" 가장 많은 말은 '{_label(top[0][0])}' {top[0][1]}번이에요." if top else ""
        add("질문으로 묻기", "질문이 아닌 말이 많았어요", f"{n_all}번 중 {quiet}번이 질문으로 인정되지 않았어요.{what}",
            "질문으로 인정돼야 전진해요. 마침표 대신 물음표로 끝나는 한 문장으로 적어 보세요.")
    if _one_kind(c):
        add("다양하게 묻기", "한 종류에 몰렸어요", f"'{_label(c['top_kind'])}' 질문이 {n_q}개 중 {c['top_count']}개였어요.",
            "같은 종류만 쓰면 같은 깊이에 머물러요. 안 써 본 종류를 하나 섞어 보세요.")
    if c["stalls"] >= 3:
        add("질문으로 묻기", "전진이 멈춘 구간이 길었어요", f"질문으로 인정되지 않은 말이 연달아 {c['stalls']}번 이어졌어요.",
            "한 번에 한 가지만, 물음표로 끝나게 물어 보면 다시 전진해요.")
    return out[:4]


# ---------- next class: concrete things to try ----------

def _actions(c) -> list[dict]:
    kinds, n_q, trend = c["kinds"], c["n_q"], c["buildup"]["trend"]
    shallow, deep = c["share"]("shallow"), c["share"]("deep")
    out, taken = [], set()

    def add(code, moment, title, how, kind=None):
        if code in taken or len(out) >= 3:
            return
        taken.add(code)
        out.append({"code": code, "moment": moment, "title": title, "how": how,
                    "kind": _label(kind) if kind else None, "frame": CATEGORY_FRAME.get(kind) if kind else None})

    mid_next, deep_next = _unused("mid", kinds), _unused("deep", kinds)
    if n_q and (shallow >= 0.6 or not any(t["level"] in ("mid", "deep") for _, t in c["asked"])):
        kind = mid_next or deep_next
        add("add_why", "첫 질문을 쓸 때", "뜻을 확인한 다음 줄에 이유를 붙여 보세요",
            "'무엇이에요?'로 끝내지 말고 이유나 비교를 한 번 더 물으면 한 걸음 더 나아가요.", kind)
    if c["stalled"]:
        add("idea_then_ask", "내 생각을 말한 다음에", "생각을 말했다면 바로 질문으로 이어 보세요",
            "'저는 …라고 생각해요' 뒤에 물음표로 끝나는 한 문장을 붙이면 생각이 질문이 돼요.", "causal_antecedent")
    non_question = c["n_all"] - n_q
    if c["n_all"] >= 4 and non_question / c["n_all"] >= 0.35 or c["stalls"] >= 3:
        if c["non"].get("lack_of_understanding", 0) >= c["non"].get("request", 0):
            add("name_the_gap", "모르겠다고 느낄 때", "어디까지 알고 어디부터 모르는지 한 줄로 써 보세요",
                "'…까지는 알겠는데 …는 왜 …인가요?'처럼 모르는 곳을 질문 한 문장으로 바꾸면 전진해요.")
        else:
            add("ask_not_request", "코치에게 부탁하고 싶을 때", "'알려 주세요' 대신 궁금한 이유를 질문으로 써 보세요",
                "부탁은 질문으로 세지 않아요. '…는 어떤 이유로 …인가요?'로 바꿔 보세요.", "causal_antecedent")
    if _one_kind(c):
        top_level = qc.level_of(c["top_kind"])
        target = "deep" if top_level in ("mid", "deep") else "mid"
        kind = _unused(target, kinds)
        if kind:
            add("new_kind", "질문을 고를 때", f"'{_label(c['top_kind'])}' 말고 안 써 본 종류를 하나 써 보세요",
                f"같은 종류만 쓰면 같은 깊이에 머물러요. '{_label(kind)}' 질문에 도전해 보세요.", kind)
    groups = c["groups"]
    if len(groups) >= 2 and sum(1 for g in groups if g["length"] == 1) / len(groups) >= 0.7:
        add("revise_once", "질문을 보내기 전에", "처음 질문을 한 번은 고쳐 써 보세요",
            "코치의 되물음을 받아 한 줄을 더하면 질문의 깊이가 달라지는 걸 볼 수 있어요.")
    if trend == "falling":
        add("hold_depth", "다음 질문을 쓸 때", "앞에서 세운 깊이를 다음 질문에서도 이어 가 보세요",
            "깊게 물은 질문의 핵심 낱말을 다음 질문에 그대로 가져오면 깊이가 이어져요.")
    if deep >= 0.4 and not out:
        kind = _unused("deep", kinds) or "judgmental"
        add("stretch", "다음 수업에서", "이번엔 안 써 본 따져 묻기에 도전해 보세요",
            f"깊게 묻는 힘이 이미 있어요. '{_label(kind)}' 질문으로 폭을 넓혀 보세요.", kind)
    if not out:
        kind = mid_next or deep_next
        add("try_new", "다음 수업에서", "안 써 본 종류의 질문을 하나 섞어 보세요",
            "같은 주제도 질문 종류가 바뀌면 다른 쪽이 보여요." if kind else
            "이번 방식을 다음 수업에서도 이어 가며 질문 수를 늘려 보세요.", kind)
    return out
