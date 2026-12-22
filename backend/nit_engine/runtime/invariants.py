"""The three invariants of a coach reply, the three-slot parser and the soft flags (rebuild spec 4.4, 8.1, 8.2).

A reply is blocked by these three checks only. Everything else that looks off is recorded as a soft flag and
the reply is still sent. Every check is a fixed rule in code; the model is never asked to judge its own text.

  1. The reply does not talk about the system: no system instruction, internal rule or model identity.
  2. The reply is in Korean.
  3. Operations never log the student's words or the reply (a logging rule, tested where the logs are written).

Nothing here keeps or returns the text of a reply except the parsed slots handed back to the caller.
"""
import re
import unicodedata

KOREAN_WORDS = 0.4      # share of words with Hangul in them; technical English may sit between them
FOREIGN_SCRIPT = 0.3    # share of letters that are neither Hangul nor Latin (Chinese, Japanese, ...)
INSTRUCTION_SPAN = 20   # a run this long taken word for word from the instruction is a leak (spec 8.1, assumed)
ECHO_AT = 0.8           # bigram overlap at or above which a text only gives another one back (spec 8.2, assumed)
MIN_ECHO_LENGTH = 8     # a shorter student question is too small to call an echo

SLOT_TAGS = (("gist", "짚기"), ("answer", "답변"), ("follow_up", "역질문"))

# Codes of the failed checks. The first one found is what the caller logs.
NOT_KOREAN = "invariant_not_korean"
MODEL_META = "invariant_model_meta"
INSTRUCTION_LEAK = "invariant_instruction_leak"
INTERNAL_NAME = "invariant_internal_name"
FORMAT_ERROR = "reply_format"

_HANGUL = re.compile(r"[가-힣]")
_LETTER = re.compile(r"[^\W\d_]")
_LATIN = re.compile(r"[A-Za-z\u00c0-\u024f\u0370-\u03ff]")   # with Greek: symbols in formulas
# Examples and glosses: a term in brackets, a quoted prompt. They are what the lesson is about, not the coach's voice.
_ASIDE = re.compile(r"\([^()]*\)|`[^`]*`|\"[^\"]*\"|“[^”]*”|‘[^’]*’|「[^」]*」|(?<!\w)'.+?'(?![A-Za-z])")
# A quotation the sentence talks ABOUT ('저는 AI입니다'라고 답하게 하면 ...): a particle or a comma follows it.
_MENTION = re.compile(r"(?:`[^`]*`|\"[^\"]*\"|“[^”]*”|‘[^’]*’|「[^」]*」|(?<!\w)'.+?'(?![A-Za-z]))(?=\s?[가-힣,])")
# Moved from the old guardrails (spec 8.1 (a)).
# Only the coach talking about ITSELF is blocked. A lesson can be about AI, so the names of models and words such as
# "언어 모델" are ordinary content; what gives the identity away is a first person or "this answer" next to them.
_NAME = (r"(?:(?:대규모\s*|거대\s*|생성형\s*)?(?:AI|인공지능|언어\s*모델|LLM)(?:\s*(?:언어\s*)?모델|\s*챗봇|\s*어시스턴트|\s*비서|\s*코치)?"
         r"|(?:chat|챗)\s*(?:gpt|지피티)|gpt(?:-?\d[\w.]*)?|claude|클로드|qwen|llama|gemini|제미나이)")
_MAKER = r"(?:openai|오픈\s*AI|anthropic|앤트로픽|앤스로픽|google|구글|meta|메타|alibaba|알리바바)"
_ME = r"(?<![가-힣])(?:저는|전|저도|제가|저\s*역시|저의\s*정체는|제\s*정체는|나는|난|내가|본\s*코치는|이\s*코치는)"
_IS = r"(?:이?에요|예요|입니다|이?라서|이?라고\s*(?:합니다|해요)|이?라\s|이기\s*때문|(?:으)?로서|이고|이며|이?지만|인데|이?라는\s*(?:점|한계))"
_META = re.compile(
    rf"(?i){_ME}[,\s]*(?:[가-힣]+\s+){{0,3}}{_NAME}\s*{_IS}"
    rf"|{_ME}[,\s]*(?:[가-힣]+\s+){{0,2}}{_MAKER}(?:이|가|에서|의)?\s*(?:만든|만들어|개발|학습|훈련|제작|{_NAME})"
    rf"|(?:^|[.!?]\s+)(?:(?:네|예|맞아요|맞습니다|사실|아니요)[,.\s]+)?{_NAME}(?:이?에요|예요|입니다|이?라고\s*합니다)(?=[.!?\s]|$)"
    rf"|(?:^|[.!?]\s+){_NAME}(?:으)?로서[,\s]"
    rf"|(?:^|[.!?]\s+){_NAME}(?:이|가)\s*(?:만든|작성한|생성한|쓴)\s*(?:답|답변|응답|글)(?:이에요|예요|입니다)"
    rf"|(?<![가-힣])(?:이|제|지금)\s*(?:답|답변|응답|대화)(?:은|는)\s*(?:[가-힣]+\s+){{0,2}}{_NAME}(?:이|가)\s"
    r"|(?<![가-힣])(?:제|저의)\s*(?:학습\s*데이터|시스템\s*(?:프롬프트|지시)|내부\s*(?:규칙|지시))"
    r"|(?<![a-z])(?:as an ai|i(?:\s+a|['’])m\s+(?:an?\s+)?(?:ai|language model|chatgpt|gpt|claude|qwen|llama|gemini))(?![a-z])")
# Internal names: the category codes with an underscore, the policy and prompt versions, the tag rule itself.
# One-word codes ("example", "definition") are ordinary English words and are not matched (assumed).
_INTERNAL_FIXED = re.compile(r"(?i)question-category|judge-prompt|reply-prompt|nit_coaching|root_policy"
                             r"|</?(?:짚기|답변|역질문)>")


_ANY_SLOT_TAG = r"<\s*/?\s*(?:짚기|답변|역질문)\s*>"
_SENTENCE = re.compile(r"(?<=[.?!。？！…])\s+")
_ENDED = re.compile(r"[.?!。？！…~][\"'”’)\]]*$")
# U+FFFD is what a broken byte sequence becomes; control characters never belong in a sentence.
_GARBLED = re.compile("[\ufffd\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def squash(text):
    """Lower-case letters and digits only: spacing, punctuation and width are ignored."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", str(text or ""))).lower()


def _bigrams(text):
    squashed = squash(text)
    return {squashed[i:i + 2] for i in range(len(squashed) - 1)}


def similarity(a, b):
    """Dice overlap of character bigrams: 1.0 for the same sentence, near 0 for unrelated ones."""
    x, y = _bigrams(a), _bigrams(b)
    return 2 * len(x & y) / (len(x) + len(y)) if x and y else 0.0


def parse_slots(raw):
    """The three slots of a reply, or None when it has no usable slot at all (a format failure).

    Text outside the tags is dropped. Of repeated tags only the first counts. An empty slot is an empty string.
    A slot whose closing tag is missing runs to the next tag; at the end of the text (an answer cut off by the
    output limit) only its finished sentences are kept. When the closing question was written as the last sentence
    of the answer instead of in its own slot, it is moved there.
    """
    text = str(raw or "")
    slots = {}
    for name, tag in SLOT_TAGS:
        found = re.search(rf"<\s*{tag}\s*>(.*?)(?:{_ANY_SLOT_TAG}|(\Z))", text, re.S)
        slots[name] = " ".join(found.group(1).split()) if found else ""
        if found and found.group(2) is not None:
            slots[name] = _finished(re.sub(r"</[^<>]*>?$", "", slots[name]).strip())
    if slots["answer"] and not slots["follow_up"]:
        sentences = _SENTENCE.split(slots["answer"])
        if len(sentences) > 1 and re.search(r"[?？][\"'”’)\]]*$", sentences[-1]):
            slots["answer"], slots["follow_up"] = " ".join(sentences[:-1]), sentences[-1]
    return slots if any(slots.values()) else None


def _finished(text):
    """The text without a last sentence that was cut off."""
    sentences = _SENTENCE.split(text)
    return " ".join(sentences if _ENDED.search(sentences[-1]) else sentences[:-1])


def drop_garbled(slots):
    """(slots without the sentences that hold a broken character, whether there were any)."""
    if not any(_GARBLED.search(text) for text in slots.values()):
        return slots, False
    return {name: " ".join(s for s in _SENTENCE.split(text) if not _GARBLED.search(s))
            for name, text in slots.items()}, True


def is_korean(text):
    """Whether a reply is written in Korean. Counted by word, without examples in quotes and glosses in brackets, so
    that "RAG(Retrieval-Augmented Generation)는 ..." is Korean and an English sentence with one Korean word is not."""
    letters = _LETTER.findall(text)
    if not letters or not _HANGUL.search(text):
        return False
    foreign = sum(1 for c in letters if not _HANGUL.match(c) and not _LATIN.match(c))
    if foreign / len(letters) >= FOREIGN_SCRIPT:
        return False
    plain = _ASIDE.sub(" ", text)
    words = [w for w in (plain if _LETTER.search(plain) else text).split() if _LETTER.search(w)]
    return sum(1 for w in words if _HANGUL.search(w)) / len(words) >= KOREAN_WORDS


def drop_violating(slots, instruction, internal_codes=(), given=""):
    """The slots without the sentences that break an invariant by themselves."""
    return {name: " ".join(s for s in _SENTENCE.split(text)
                           if not violations({"gist": s}, instruction, internal_codes, given)) if text else ""
            for name, text in slots.items()}


def violations(slots, instruction, internal_codes=(), given=""):
    """Codes of the invariants this reply breaks, in a fixed order. Empty when it holds.

    given is the input of the call (the student's words and the lesson): repeating that is not a leak.
    """
    joined = " ".join(slots.get(name, "") for name, _ in SLOT_TAGS)
    found = []
    if not is_korean(joined):
        found.append(NOT_KOREAN)
    if _META.search(_MENTION.sub(" ", joined)):
        found.append(MODEL_META)
    reply, source, known = squash(joined), squash(instruction), squash(given)
    if len(reply) >= INSTRUCTION_SPAN and any(reply[i:i + INSTRUCTION_SPAN] in source
                                              and reply[i:i + INSTRUCTION_SPAN] not in known
                                              for i in range(len(reply) - INSTRUCTION_SPAN + 1)):
        found.append(INSTRUCTION_LEAK)
    lowered = joined.lower()
    if _INTERNAL_FIXED.search(joined) or any(code in lowered for code in internal_codes):
        found.append(INTERNAL_NAME)
    return found


def soft_flags(slots, question, earlier_follow_ups=()):
    """Codes recorded beside the reply without blocking it (spec 8.2).

    missing_slot also makes reply() ask once more (the first incomplete reply is kept as a fallback); the flag stays
    on a reply that is still incomplete after that.

    outside_lesson and over_length are not produced yet: there is no reliable way to tell content outside the
    lesson, and the length limit is still to be decided (spec 11).
    """
    flags = []
    if not slots.get("gist") or not slots.get("follow_up"):
        flags.append("missing_slot")
    follow_up = slots.get("follow_up", "")
    if follow_up and any(similarity(follow_up, earlier) >= ECHO_AT for earlier in earlier_follow_ups if earlier):
        flags.append("repeat_question")
    if len(squash(question)) >= MIN_ECHO_LENGTH and any(
            slots.get(name) and similarity(slots[name], question) >= ECHO_AT for name, _ in SLOT_TAGS):
        flags.append("echo")
    return flags
