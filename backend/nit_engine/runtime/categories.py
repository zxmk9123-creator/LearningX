"""The 20 question categories of the v3 policy and everything that follows from a category.

One table decides, from the category code alone: the stored level, whether the student moves on, how many
meters, and (for the four non-question labels) the reason code the screen shows. The model only names the
category; level, advance and meters are never asked of it (rebuild spec 4.1).

Nothing calls this module yet. Stage 2 switches the coaching path to it.
"""
import re
import unicodedata
from typing import NamedTuple

# Bump when the category set or its rules change, so a stored judgment can be told from an older policy.
JUDGE_POLICY_VERSION = 'question-category-v3'

SHALLOW, MID, DEEP, UNASSESSED = 'shallow', 'mid', 'deep', 'unassessed'
METERS = {SHALLOW: 100, MID: 200, DEEP: 300, UNASSESSED: 0}


class Category(NamedTuple):
    ko: str
    level: str          # the value stored in the row's `level`: shallow / mid / deep / unassessed
    advances: bool      # a question moves the student; the four non-question labels do not
    meters: int
    reason: str | None  # non-question reason code for the screen; None for questions


def _question(ko, level):
    return Category(ko, level, True, METERS[level], None)


def _non_question(ko, reason):
    return Category(ko, UNASSESSED, False, 0, reason)


# Shallow -> mid -> deep, then the four non-question labels (spec 4.1). The order is the order the
# judgment instruction lists them in.
CATEGORIES = {
    'verification': _question('확인', SHALLOW),
    'disjunctive': _question('택일', SHALLOW),
    'concept_completion': _question('개념 완성', SHALLOW),
    'feature_specification': _question('특성 명시', SHALLOW),
    'quantification': _question('수량', SHALLOW),
    'definition': _question('정의', SHALLOW),
    'example': _question('예시', MID),
    'comparison': _question('비교', MID),
    'causal_antecedent': _question('원인', MID),
    'causal_consequence': _question('결과', MID),
    'interpretation': _question('해석', DEEP),
    'goal_orientation': _question('목표', DEEP),
    'instrumental_procedural': _question('절차', DEEP),
    'enablement': _question('가능 조건', DEEP),
    'expectational': _question('기대 불일치', DEEP),
    'judgmental': _question('판단', DEEP),
    'lack_of_understanding': _non_question('이해 부족', 'understanding_gap'),
    'assertion': _non_question('진술', 'statement'),
    'request': _non_question('요청', 'request'),
    'off_topic': _non_question('해당 없음', 'off_topic'),
}
NON_QUESTION = frozenset(code for code, c in CATEGORIES.items() if not c.advances)
REASONS = frozenset(c.reason for c in CATEGORIES.values() if c.reason)


def is_category(code):
    return isinstance(code, str) and code in CATEGORIES


def normalize(question):
    """Canonical form for comparing the same question (spacing/width/trailing marks).

    A copy of level_rules.normalize. The old file is removed in stage 4; until then a test keeps the two
    outputs identical.
    """
    text = unicodedata.normalize('NFKC', str(question or ''))
    text = re.sub(r'\s+', ' ', text).strip()
    return re.sub(r'[\s?？!.。…~]+$', '', text)
