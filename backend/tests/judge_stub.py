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
from nit_engine.runtime import categories

CATEGORY_OF = {"clarify": "feature_specification", "apply": "causal_antecedent", "analyze": "causal_antecedent",
               "evaluate": "judgmental", "create": "judgmental"}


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
