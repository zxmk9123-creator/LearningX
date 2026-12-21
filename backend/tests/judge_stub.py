"""Test helper: a configured model whose category judgment names the tier an old stubbed coaching asked for.

Older tests stub the coaching with a `question_level` (clarify, apply, analyze, evaluate, create) and expect
that level to be stored. Since rebuild stage 2 the level comes from the category judgment, so those tests
run the same stubbed coaching inside `model_judges(question_level)`: the model is "configured" and the judgment
answers a category of the matching tier. A level the old pipeline did not know gets no model, so no level.
The suitability model check stays off, as it was in those tests (they never had a model); the judgment is the
only model call this helper stands in for.
"""
from contextlib import contextmanager
from unittest.mock import patch

from learningx import engine_adapter as nit
from nit_engine.runtime import categories, level_rules

CATEGORY_OF = {"clarify": "feature_specification", "apply": "causal_antecedent", "analyze": "causal_antecedent",
               "evaluate": "judgmental", "create": "judgmental"}


REAL_JUDGE_QUESTION = nit.judge_question  # kept for the tests of the real function; captured before the default below
_STAND_IN = {"shallow": "feature_specification", "mid": "causal_antecedent", "deep": "judgmental"}


def decision(code):
    c = categories.CATEGORIES[code]
    return {"category": code, "tier": c.level, "advance": c.advances, "reason": c.reason, "meters": c.meters}


@contextmanager
def model_judges(question_level):
    code = CATEGORY_OF.get(question_level)
    if code is None:
        with patch.object(nit, "model_gateway", return_value=None):
            yield
        return
    with patch.object(nit, "model_gateway", return_value=object()), \
            patch("learningx.suitability.uses_model", return_value=False), \
            patch.object(nit, "judge_question", lambda *a, **k: (decision(code), {"ms": 0, "calls": 1})):
        yield


@contextmanager
def judged_as(category):
    """A configured model whose category judgment answers `category` (the dashboard tests feed categories)."""
    with patch.object(nit, "model_gateway", return_value=object()), \
            patch("learningx.suitability.uses_model", return_value=False), \
            patch.object(nit, "judge_question", lambda *a, **k: (decision(category), {"ms": 0, "calls": 1})):
        yield


def offline_judge(question, history=(), quote=None, *, gateway=None):
    """Default for every test: no model is called. A remark is sorted by the old level cues (the regex rubric)
    into a category of the matching tier. A test that cares patches `judge_question` itself (or uses
    `model_judges`); that patch replaces this default while it lasts."""
    tier, _ = level_rules.rule_tier(question)
    return decision(_STAND_IN.get(tier, "feature_specification")), {"ms": 0, "calls": 1}


# Importing this module installs the default for the whole test process. It works the same under pytest,
# `unittest discover -s tests` and `unittest tests.test_x` (CI runs the last two), which a conftest fixture would not.
nit.judge_question = offline_judge
