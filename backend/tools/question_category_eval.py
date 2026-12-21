#!/usr/bin/env python3
"""Stage 0 runner: how well does a judgment call sort student remarks into the 20 categories?

Reads the evaluation set (backend/tests/fixtures/question_category_eval.jsonl), asks the model for the
category of every remark `--repeats` times (default 3) and prints aggregate rates.

What this file does NOT do (rebuild spec, 6.1 and 10):
  * It never prints, logs or saves a question text, a model answer text or the answer key. The summary and
    the optional --json file hold counts, rates, category codes and item ids of disagreements only.
  * It does not touch the engine's coaching path. The instruction and the category table now live in
    nit_engine/runtime/judge.py and categories.py (stage 1); this tool only measures them.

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

from nit_engine.runtime.categories import CATEGORIES, NON_QUESTION  # noqa: E402
from nit_engine.runtime.judge import GUIDE, build_instruction, build_user_message, parse_category  # noqa: E402,F401


def prompt_overlap_ids(rows):
    """Ids of evaluation items whose text is quoted word for word in the instruction (the v3 sentences carry
    some). Such an item measures memory, not judgment. Only ids are returned, never the texts."""
    import re
    quoted = {q.strip() for q in re.findall(r'"([^"]+)"', build_instruction())}
    return [r["id"] for r in rows if r["text"].strip() in quoted]


def load_rows(path):
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def run(rows, call, repeats=3, stats=None, progress=None):
    """call(system, user) -> raw model text. Returns {item id: [code or None, ...]} with one entry per try.
    None marks a call that failed or answered in a form the parser does not accept.
    stats (a Counter) gets 'model_error' and 'format_error' counts; progress(done, total) is called per item."""
    system = build_instruction()
    results = {}
    for done, row in enumerate(rows, 1):
        tries = []
        for _ in range(repeats):
            try:
                raw = call(system, build_user_message(row["text"]))
            except Exception:  # a failed call counts as "no answer"; its text is never kept
                tries.append(None)
                if stats is not None:
                    stats["model_error"] += 1
                continue
            code = parse_category(raw)
            tries.append(code)
            if code is None and stats is not None:
                stats["format_error"] += 1
        results[row["id"]] = tries
        if progress:
            progress(done, len(rows))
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
        g_level = CATEGORIES[g].level
        for p in tries:
            calls += 1
            if p is None:
                invalid += 1
                confusion[g]["(no valid answer)"] += 1
            else:
                confusion[g][p] += 1
                category_ok += p == g
                level_ok += CATEGORIES[p].level == g_level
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
        f"items {m['items']}, calls {m['calls']}, calls without a valid answer {m['invalid_calls']}"
        + (f" (model errors {m['model_error_calls']}, format errors {m['format_error_calls']})"
           if "model_error_calls" in m else ""),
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
    from nit_engine.runtime.judge import make_gateway as make_judge_gateway
    return make_judge_gateway(seed=seed, patient=False)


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
    stats = Counter()

    def progress(done, total):
        if done % 10 == 0 or done == total:
            print(f"  {done}/{total} items", file=sys.stderr, flush=True)

    results = run(rows, lambda system, user: gateway.generate(system, user).text, args.repeats, stats, progress)
    m = measure(rows, results)
    m["model_error_calls"] = stats["model_error"]
    m["format_error_calls"] = stats["format_error"]
    print(format_summary(m))
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(m, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
