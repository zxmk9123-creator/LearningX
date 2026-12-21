#!/usr/bin/env python3
"""Stage 0 runner: how well does a judgment call sort student remarks into the 20 categories?

Reads the evaluation set (backend/tests/fixtures/question_category_eval.jsonl), asks the model for the
category of every remark `--repeats` times (default 3) and prints aggregate rates.

What this file does NOT do (rebuild spec, 6.1 and 10):
  * It never prints, logs or saves a question text, a model answer text or the answer key. The summary and
    the optional --json file hold counts, rates, category codes and item ids of disagreements only.
  * It does not touch the engine's coaching path. The instruction below is a temporary copy of the
    draft in the rebuild spec (5.2 with the 5.2.1 rules); stage 1 moves it into runtime/judge.py.

Usage (model settings come from the usual server variables, never from arguments):
    NIT_LLM_BASE_URL=... NIT_LLM_API_KEY=... NIT_LLM_MODEL=... \\
        python backend/tools/question_category_eval.py [--repeats 3] [--limit N] [--json out.json]
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

DEFAULT_FIXTURE = BACKEND / "tests" / "fixtures" / "question_category_eval.jsonl"
MAX_TOKENS = 128  # spec 4.2 / 5.1 (assumed value): the model only answers {"category": "<code>"}

# code -> (Korean label, level). Order is shallow -> mid -> deep, then the four non-question labels (spec 4.1).
CATEGORIES = {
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
    "lack_of_understanding": ("이해 부족", "unassessed"),
    "assertion": ("진술", "unassessed"),
    "request": ("요청", "unassessed"),
    "off_topic": ("해당 없음", "unassessed"),
}
NON_QUESTION = frozenset(c for c, (_, level) in CATEGORIES.items() if level == "unassessed")

# The "구별 포인트" sentences are copied word for word from the v3 policy document, chapter 12, and one
# example per category from the same table (spec 5.2.1: at most one). An example that is also an evaluation
# question is left out (None): every v3 example for assertion and off_topic is in the evaluation set.
# Level names are deliberately not part of the text.
_GUIDE = {
    "verification": ('사실 여부를 묻는다. "~라서 ~인 게 맞나요"처럼 이유를 함께 말하면 학생의 추론이 들어 있으니 방향 한 줄에서 '
                     '그 추론을 살려 쓴다. "이거 맞아요?"처럼 대상이 빠져도 맞는지를 묻는 말이면 확인이다',
                     "광합성 하면 산소가 나오는 게 맞나요?"),
    "disjunctive": ('둘 중 하나를 고르는 질문이다. 보기가 둘이어도 "왜"를 묻는 말이면 원인으로 본다',
                    "이건 귀납이에요 연역이에요?"),
    "concept_completion": ('빈칸 하나(누가·언제·어디·무엇)를 채우는 질문이다. 낱말의 뜻을 묻는 "무엇"은 정의',
                           "이 실험을 처음 한 사람이 누구예요?"),
    "feature_specification": ("대상의 속성을 나열해 달라는 질문이다. 뜻을 묻으면 정의, 하나만 고르면 개념 완성",
                              "이 금속은 어떤 성질이 있어요?"),
    "quantification": ('수치 하나를 묻는다. 영향의 크기를 묻는 "얼마나 영향이 커요"는 결과 쪽으로 본다',
                       "자유도가 몇이에요?"),
    "definition": ('낱말·용어의 뜻을 묻는다. 모른다는 말만 있고 대상이 없으면 이해 부족. "이게 뭐예요?"처럼 대상이 지시어뿐이어도 '
                   '뜻을 묻는 말이면 정의',
                   "'엔트로피'가 뭐예요?"),
    "example": ("어떤 부류의 실제 사례를 묻는다. 코치에게 예시를 해 달라는 말투면 요청과 겹친다",
                "엔트로피가 커지는 예를 하나 들어 줄 수 있어요?"),
    "comparison": ('둘 이상의 같고 다름을 묻는다. "어느 쪽이 더 나아요"는 판단',
                   "수요와 공급은 뭐가 달라요?"),
    "causal_antecedent": ('사건·현상이 일어난 이유를 묻는다. 행위자의 의도를 묻는 "왜"는 목표. 예상을 말하지 않은 '
                          '"소금물은 왜 0도에서 안 얼어요?"는 원인으로 본다',
                          "물이 끓으면 왜 기포가 생겨요?"),
    "causal_consequence": ("어떤 일 뒤에 무엇이 따르는지를 묻는다",
                           "온도를 올리면 반응 속도가 어떻게 돼요?"),
    "interpretation": ('자료나 글에서 주장을 끌어내려는 질문이다. 낱말 뜻은 정의. "그게 무슨 말이에요?"처럼 앞선 말이나 '
                       '자료의 의미를 묻는 말도 해석',
                       "이 그래프에서 뭘 읽어야 해요?"),
    "goal_orientation": ("행위자의 의도·목적을 묻는다. 현상이 생긴 이유는 원인",
                         "이 단계는 뭘 하려고 하는 거예요?"),
    "instrumental_procedural": ("목표를 이루는 방법·순서를 묻는다",
                                "이 문제는 어떻게 풀어요?"),
    "enablement": ("어떤 행동을 가능하게 하는 도구·자원·조건을 묻는다. 방법과 순서는 절차",
                   "이걸 재려면 어떤 도구가 필요해요?"),
    "expectational": ('예상한 일이 일어나지 않은 이유를 묻는다. 일어난 일의 이유는 원인. 학생이 "분명히 ~인데"처럼 자기 예상을 '
                      '말했을 때만 쓴다',
                      "A면 B가 될 줄 알았는데 왜 안 돼요?"),
    "judgmental": ("가치나 타당성에 대한 평가를 묻는다. 사실 여부는 확인",
                   "이 방법이 더 좋은 방법이에요?"),
    "lack_of_understanding": ('질문이 아니라 이해가 비어 있다는 말이다. 대상 낱말이 있어도("삼투가 헷갈려요") 질문이 아니므로 '
                              "이해 부족이다. 코치는 그 대상을 묻는 쪽으로 이어 간다",
                              "무슨 말인지 하나도 모르겠어요"),
    "assertion": ("학생이 자기 생각이나 답을 말하거나, 어디까지 이해했는지 설명하는 말이다. 질문이 아니므로 전진하지 않고, "
                  "응답은 마스터 규칙으로 다룬다",
                  None),
    "request": ('코치에게 행동을 부탁하는 말이다. "예시 하나만 들어 주세요"처럼 행동을 부탁하면 대상이 있어도 요청이다. '
                '반대로 물음표가 없어도 "삼투 현상 보이는 예 뭐 있어요"처럼 구체적 예시를 묻는 말은 예시 질문이다',
                "그냥 알려 주세요"),
    "off_topic": ('학습과 무관한 말과 내용 없는 반응이다. 질문 형태여도 학습 질문이 아니면 해당 없음이다. '
                  '코치는 "그러셨군요~"처럼 가볍게 받은 뒤 교안 내용으로 돌아오게 한다',
                  None),
}

_HEAD = (
    "당신은 학생이 수업 중 마지막으로 쓴 한 마디를 20개 범주 중 하나로 분류합니다. 답을 만들지 말고 분류만 합니다.\n"
    'JSON 한 줄로만 답합니다: {"category": "<코드>"}\n'
    "표현이 아니라 말의 기능으로 판단합니다. 물음표가 없거나 말끝을 줄여도, 키워드만 있어도 기능을 봅니다.\n"
    '직전 대화는 "예를 들면요?"처럼 짧은 후속 질문을 읽을 때만 씁니다.\n'
)
_TAIL = (
    "[갈리는 경우]\n"
    "- 한 문장에 질문 범주가 둘 이상이면 가장 깊은 쪽을 고릅니다.\n"
    '- 요청("알려 주세요"처럼 행동을 부탁하는 말)이 섞이면 대상이 있어도 request입니다.\n'
    "- 관계를 묻는 말은 인과를 묻는 것이면 causal_antecedent나 causal_consequence, 같고 다름을 묻는 것이면 "
    "comparison으로 봅니다. 그 밖은 말의 기능으로 판단합니다.\n"
    "- 질문 형태여도 학습 질문이 아니면 off_topic입니다."
)


def build_instruction():
    lines = ["[범주: 코드 한글 — 뜻과 구별 포인트]"]
    for code, (ko, _level) in CATEGORIES.items():
        guide, example = _GUIDE[code]
        lines.append(f'- {code} {ko} — {guide}' + (f' (예: "{example}")' if example else ''))
    return _HEAD + "\n" + "\n".join(lines) + "\n\n" + _TAIL


def build_user_message(text):
    return "[학생의 마지막 말]\n" + text.strip()


def prompt_overlap_ids(rows):
    """Ids of evaluation items whose text is quoted word for word in the instruction (the v3 sentences carry
    some). Such an item measures memory, not judgment. Only ids are returned, never the texts."""
    import re
    quoted = {q.strip() for q in re.findall(r'"([^"]+)"', build_instruction())}
    return [r["id"] for r in rows if r["text"].strip() in quoted]


def parse_category(raw):
    """Trust one field only. Anything else (unknown code, empty, several lines, extra text) is a format error."""
    if not isinstance(raw, str):
        return None
    body = raw.strip()
    if not body or "\n" in body:
        return None
    try:
        data = json.loads(body)
    except ValueError:
        return None
    if not isinstance(data, dict) or set(data) != {"category"}:
        return None
    code = data["category"]
    return code if isinstance(code, str) and code in CATEGORIES else None


def load_rows(path):
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def run(rows, call, repeats=3):
    """call(system, user) -> raw model text. Returns {item id: [code or None, ...]} with one entry per try.
    None marks a call that failed or answered in a form the parser does not accept."""
    system = build_instruction()
    results = {}
    for row in rows:
        tries = []
        for _ in range(repeats):
            try:
                tries.append(parse_category(call(system, build_user_message(row["text"]))))
            except Exception:  # a failed call counts as "no answer"; its text is never kept
                tries.append(None)
        results[row["id"]] = tries
    return results


def _rate(n, d):
    return round(n / d, 4) if d else None


def measure(rows, results):
    gold = {r["id"]: r["category"] for r in rows}
    overlap = set(prompt_overlap_ids(rows))
    calls_clean = ok_clean = 0
    calls = category_ok = level_ok = invalid = 0
    q_total = q_as_nonq = n_total = n_as_q = 0
    stable = 0
    unstable_ids = []
    confusion = defaultdict(Counter)
    for item_id, tries in results.items():
        g = gold[item_id]
        g_level = CATEGORIES[g][1]
        for p in tries:
            calls += 1
            if p is None:
                invalid += 1
                confusion[g]["(no valid answer)"] += 1
            else:
                confusion[g][p] += 1
                category_ok += p == g
                level_ok += CATEGORIES[p][1] == g_level
            if item_id not in overlap:
                calls_clean += 1
                ok_clean += p == g
            if g in NON_QUESTION:
                n_total += 1
                n_as_q += p is not None and p not in NON_QUESTION
            else:
                q_total += 1
                q_as_nonq += p is not None and p in NON_QUESTION
        if len(set(tries)) == 1 and None not in tries:
            stable += 1
        else:
            unstable_ids.append(item_id)
    return {
        "items": len(results),
        "calls": calls,
        "invalid_calls": invalid,
        "category_match": _rate(category_ok, calls),
        "category_match_without_prompt_overlap": _rate(ok_clean, calls_clean),
        "prompt_overlap_item_ids": sorted(overlap),
        "level_match": _rate(level_ok, calls),
        "question_seen_as_non_question": _rate(q_as_nonq, q_total),
        "non_question_seen_as_question": _rate(n_as_q, n_total),
        "same_answer_every_try": _rate(stable, len(results)),
        "unstable_item_ids": unstable_ids,
        "confusion": {g: dict(c) for g, c in sorted(confusion.items())},
    }


def format_summary(m):
    def pct(v):
        return "n/a" if v is None else f"{v * 100:.1f}%"

    out = [
        f"items {m['items']}, calls {m['calls']}, calls without a valid answer {m['invalid_calls']}",
        f"category match                      {pct(m['category_match'])}",
        f"category match, items quoted in the instruction left out ({len(m['prompt_overlap_item_ids'])}) "
        f"{pct(m['category_match_without_prompt_overlap'])}",
        f"level match                         {pct(m['level_match'])}",
        f"question seen as non-question       {pct(m['question_seen_as_non_question'])}",
        f"non-question seen as question       {pct(m['non_question_seen_as_question'])}",
        f"same answer on every try (info)     {pct(m['same_answer_every_try'])}",
        f"items that were not stable          {len(m['unstable_item_ids'])}",
        "",
        "confusion (answer key code -> answered code: count), mismatches only",
    ]
    for g, answered in m["confusion"].items():
        wrong = {p: n for p, n in answered.items() if p != g}
        if wrong:
            out.append(f"  {g}: " + ", ".join(f"{p} {n}" for p, n in sorted(wrong.items())))
    return "\n".join(out)


def make_gateway(seed=None):
    from nit_engine.runtime.gateway import OpenAICompatibleGateway
    return OpenAICompatibleGateway(max_tokens=MAX_TOKENS, json_mode=True, seed=seed)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--fixture", default=str(DEFAULT_FIXTURE))
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--limit", type=int, default=0, help="only the first N items (0 = all)")
    ap.add_argument("--seed", default=None, help="request seed; 'off' sends none (default: NIT_LLM_SEED, else 7)")
    ap.add_argument("--json", dest="json_out", default=None, help="write the measurements (no texts) to this file")
    args = ap.parse_args(argv)
    if args.repeats < 1:
        ap.error("--repeats must be at least 1")

    from nit_engine.runtime.gateway import GatewayFailure
    try:
        gateway = make_gateway(args.seed)
    except GatewayFailure as exc:
        print(f"cannot start: {exc}", file=sys.stderr)
        return 2

    rows = load_rows(args.fixture)
    if args.limit:
        rows = rows[: args.limit]
    results = run(rows, lambda system, user: gateway.generate(system, user).text, args.repeats)
    m = measure(rows, results)
    print(format_summary(m))
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(m, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
