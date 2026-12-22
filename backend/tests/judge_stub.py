"""Test helper: a configured model whose category judgment names the tier an old stubbed coaching asked for.

Older tests stub the coaching with a `question_level` (clarify, apply, analyze, evaluate, create) and expect
that level to be stored. Since rebuild stage 2 the level comes from the category judgment, so those tests
run the same stubbed coaching inside `model_judges(question_level)`: the model is "configured" and the judgment
answers a category of the matching tier. A level the old pipeline did not know gets no model, so no level.
The suitability model check stays off, as it was in those tests (they never had a model); the judgment is the
only model call this helper stands in for.
"""
import re
from contextlib import contextmanager
from unittest.mock import patch

from learningx import engine_adapter as nit
from nit_engine.runtime import categories

CATEGORY_OF = {"clarify": "feature_specification", "apply": "causal_antecedent", "analyze": "causal_antecedent",
               "evaluate": "judgmental", "create": "judgmental"}


# Test-only: the old regex cues that sorted a remark into a tier (they lived in runtime/level_rules.py, removed in
# stage 4). The offline default judge below uses them so that tests keep getting the tier their wording implies.
_RULES = (
    ('deep', 'compare_options', r'어느\s*(?:쪽|것|방법|전략|방식|안)[이가]?\s*더'),
    ('deep', 'better_than', r'더\s*(?:효과적|적절|타당|나은|낫|좋은|바람직|유리)'),
    ('deep', 'judge_by_criteria', r'(?:기준|근거)으로\s*(?:판단|평가|선택|결정)'),
    ('deep', 'evaluate', r'(?:평가|판단)(?:하|할|해|한다면|하려면)|타당(?:한가|한지|성)|장단점|바람직한가|옳은가|옳은지|정당(?:한가|한지|화)'),
    ('deep', 'design', r'설계|고안|대안|개선(?:하려면|할\s*수|방안|한다면)|새로운\s*\S+\s*(?:만들|제안)'),
    ('mid', 'reason', r'왜|이유|원인|까닭'),
    ('mid', 'effect', r'영향|효과(?:가|는)?\s*(?:있|나타|생기|달라)|결과(?:는|가)\s*(?:무엇|어떻)'),
    ('mid', 'compare', r'차이|비교|공통점|다른\s*점|구분(?:되|하|할)'),
    ('mid', 'relation', r'관계|연관|상관|연결(?:되|하)'),
    ('mid', 'mechanism', r'어떻게\s*(?:작용|작동|일어나|발생|달라|변하)|과정은'),
    ('mid', 'apply', r'적용|활용|사례에\s*(?:서|대입)|실제로\s*\S*\s*어떻게'),
    ('shallow', 'definition', r'정의|뜻|의미|(?:이|가)?란\s*무엇|(?:이|가)?란\s*뭐|개념이\s*(?:뭐|무엇)'),
    ('shallow', 'reference', r'가리키|지칭|무엇을\s*말하|뭘\s*말하'),
    ('shallow', 'composition', r'(?:요소|무엇)으?로\s*(?:구성|이루어)|구성\s*요소'),
    ('shallow', 'fact', r'(?:무엇|뭐)(?:인가요|예요|이에요|인지|일까요|죠|야)|누구|언제|어디|몇\s*(?:개|가지|년|명)'),
)
_COMPILED = tuple((tier, name, re.compile(pattern)) for tier, name, pattern in _RULES)


def normalize(question):
    """Canonical form for comparing the same question (spacing/width/trailing marks)."""
    text = unicodedata.normalize('NFKC', str(question or ''))
    text = re.sub(r'\s+', ' ', text).strip()
    return re.sub(r'[\s?？!.。…~]+$', '', text)


def rule_tier(question):
    """Return (tier, cue) for a question with an explicit level cue, else (None, None)."""
    text = normalize(question)
    for tier, name, pattern in _COMPILED:
        if pattern.search(text):
            return tier, name
    return None, None


def rule_tier(question):
    """Return (tier, cue) for a question with an explicit level cue, else (None, None)."""
    text = categories.normalize(question)
    for tier, name, pattern in _COMPILED:
        if pattern.search(text):
            return tier, name
    return None, None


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
    tier, _ = rule_tier(question)
    return decision(_STAND_IN.get(tier, "feature_specification")), {"ms": 0, "calls": 1}


# Importing this module installs the default for the whole test process. It works the same under pytest,
# `unittest discover -s tests` and `unittest tests.test_x` (CI runs the last two), which a conftest fixture would not.
nit.judge_question = offline_judge
