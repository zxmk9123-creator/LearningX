"""Shared test setup.

Rebuild stage 2: every question first goes to the category judgment (a model call). Tests never call a
model, so by default `judge_question` is replaced by an offline stand-in that sorts a remark by the old
level cues (the regex rubric) into a category of the matching tier. A test that cares about the category
patches `judge_question` itself; that patch replaces this default.
"""
import pytest

from learningx import engine_adapter as nit
from nit_engine.runtime import categories, level_rules

_STAND_IN = {"shallow": "feature_specification", "mid": "causal_antecedent", "deep": "judgmental"}


def offline_judge(question, history=(), quote=None, *, gateway=None):
    tier, _ = level_rules.rule_tier(question)
    category = categories.CATEGORIES[_STAND_IN.get(tier, "feature_specification")]
    code = _STAND_IN.get(tier, "feature_specification")
    decision = {"category": code, "tier": category.level, "advance": category.advances,
                "reason": category.reason, "meters": category.meters}
    return decision, {"ms": 0, "calls": 1}


@pytest.fixture(autouse=True)
def offline_category_judge(monkeypatch):
    monkeypatch.setattr(nit, "judge_question", offline_judge)
