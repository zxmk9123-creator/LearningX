"""Root guardrails on a model's follow-up question, independent of which model wrote it.

Every check here is deterministic. A proposal that fails one is rejected and the
student gets the fixed fallback (judgment pending), never the model's text.
Bump GUARDRAIL_VERSION whenever a check changes: it is part of the root policy
version that keys the decision ledger.
"""
import re
import unicodedata

GUARDRAIL_VERSION = 'guardrails-v5'

_HANGUL = re.compile(r'[가-힣]')
_LETTER = re.compile(r'[^\W\d_]')
_ANSWER_LEAK = re.compile(r'정답|답은|답:|해설|결론은|이므로|때문입니다|입니다\.|라는\s*뜻입니다')
_META = re.compile(r'(?i)\b(?:as an ai|language model|chatgpt|gpt|claude|qwen|llama|gemini)\b|인공지능으로서|언어\s*모델|저는\s*AI')
_COMMAND = re.compile(r'(?:하세요|하십시오|해라|하라)\s*\?$')


def _squash(text):
    return re.sub(r'[\W_]+', '', unicodedata.normalize('NFKC', str(text or ''))).lower()


COPY_SPAN = 28  # a run of this many characters taken word for word from a lesson block counts as copying


def copied_span(text, sources, span=COPY_SPAN):
    """True when any `span`-character run of `text` appears word for word in one of the lesson `sources`.

    Spacing, punctuation and case are ignored. This catches a copied piece even when the coach wraps it in
    its own words, which a whole-sentence comparison does not.
    """
    t = _squash(text)
    if len(t) < span:
        return False
    windows = {t[i:i + span] for i in range(len(t) - span + 1)}
    for source in sources:
        s = _squash(source)
        if len(s) >= span and any(w in s for w in windows):
            return True
    return False


def grounded_in(text, sources, gram=2, floor=0.2):
    """True when enough of `text` is made of wording found in the cited lesson `sources`.

    Compares 2-character pieces, so a paraphrase that keeps the lesson's terms passes and a sentence made
    of outside content does not. A lexical floor, not a judge of meaning: a wrong claim that reuses the
    lesson's terms still passes this check (relation claims are checked separately).
    """
    t = _squash(text)
    grams = {t[i:i + gram] for i in range(len(t) - gram + 1)}
    if not grams:
        return False
    cited = ''.join(_squash(s) for s in sources)
    return sum(1 for g in grams if g in cited) / len(grams) >= floor


ECHO_AT = 0.8  # bigram overlap with the student's own question at or above which the coach is only giving it back


def _bigrams(text):
    squashed = _squash(text)
    return {squashed[i:i + 2] for i in range(len(squashed) - 1)}


def similarity(a, b):
    """Dice overlap of character bigrams: 1.0 for the same sentence, near 0 for unrelated ones."""
    x, y = _bigrams(a), _bigrams(b)
    return 2 * len(x & y) / (len(x) + len(y)) if x and y else 0.0


def followup_violation(follow_up, student_question):
    """Return the violated guardrail code, or None when the follow-up is acceptable."""
    letters = _LETTER.findall(follow_up)
    if not letters or len(_HANGUL.findall(follow_up)) / len(letters) < 0.6:
        return 'guardrail_not_korean'
    if _META.search(follow_up):
        return 'guardrail_model_meta'
    if _ANSWER_LEAK.search(follow_up):
        return 'guardrail_answer_leak'
    if _COMMAND.search(follow_up.strip()):
        return 'guardrail_not_a_question'
    # The student's own question handed back, even reworded a little, is not a coaching question.
    if _squash(follow_up) == _squash(student_question) or \
            (len(_squash(student_question)) >= 8 and similarity(follow_up, student_question) >= ECHO_AT):
        return 'guardrail_echoes_student'
    return None
