"""Thinking-development dialogue (spec §6, §7): turns, thinking state and its checks.

The model reads the conversation and proposes a thinking state (stage, claims, grounding,
shift, probe) and a reflection sentence. Everything here is deterministic: it shapes the
conversation the model sees and accepts or rejects what the model wrote. The thinking
state is recomputed from the stored turns every time; nothing about a student is learned.
"""
import re

from .guardrails import _squash, copied_span, followup_violation, grounded_in, similarity
from . import lesson_model as lm

STAGES = ('reason', 'hypothesis', 'counterexample', 'application', 'final')
STAGE_LABELS = {'reason': '이유 탐색', 'hypothesis': '가설 형성', 'counterexample': '반례 검토',
                'application': '사례 적용', 'final': '최종 질문'}
MAX_TURNS = 8          # spec §11: at most 8 turns; over that, the first and the latest 7
TURN_TEXT = 400
MAX_CLAIMS = 3

# General probes when no model or no knowledge model can choose (spec §7.1, §11).
GENERAL_PROBES = ('그렇게 생각한 이유는 무엇인가요?',
                  '그 생각이 맞으려면 어떤 조건이 필요할까요?',
                  '그 생각에 들어맞지 않는 경우도 있을까요?',
                  '지금까지의 생각을 바탕으로 교수님께 묻고 싶은 질문을 직접 만들어 볼까요?')
# Thinking activities the coach can ask for (problem 3: do not ask the same kind of thing twice).
ACTIVITIES = ('reason', 'compare', 'counterexample', 'example', 'condition', 'criterion', 'rewrite')
PROGRESS_KEYS = ('accuracy', 'relevance', 'logic', 'depth')   # Paul-Elder criteria (problem 5)
PROGRESS_VALUES = ('ok', 'partial', 'weak')
CHANGES = ('first', 'improved', 'same', 'regressed')
CONCERNS = ('misconception', 'drift')
SUPPORT_TYPES = ('hint', 'compare', 'example', 'explain', 'define')
DEFINE_TEXT = 100      # a short definition of a term the student used, before the next question
SUPPORT_TEXT = 140
REFRAME_AFTER = 3      # coach questions already asked before the student is asked to rewrite the first question
SIMILAR_AT = 0.8       # bigram overlap above which a follow-up is the same question reworded (soft signal)
REFRAME_PROBE = '처음 질문을 지금 알게 된 생각으로 다시 써 본다면 어떻게 달라질까요?'
ORIGIN_PROBE = '처음에 가장 알고 싶었던 점과 지금 이야기가 어떻게 이어질까요?'
STUCK_PROBE = '어느 부분이 가장 헷갈리나요?'
STUCK_PROBE_NEXT = '지금 떠오르는 낱말이나 장면 하나만 적어 볼까요?'


_STUCK_WORDS = re.compile(r'모르겠|잘\s*모르|모름|몰라|글쎄|헷갈|어려워|어렵네|막혔|생각이\s*안|^\s*(?:네|예|응|음+|아니요?|ㅇㅇ|ㅠ+|ㅜ+|\.+|\?+)\s*$')


def is_stuck(text):
    """Stuck, no answer or a very short answer (spec §7.2, last rows)."""
    squashed = _squash(text)
    if len(squashed) < 5:
        return True
    return len(squashed) < 20 and bool(_STUCK_WORDS.search(str(text or '')))


# ---------- conversation from the server's records ----------

def turns_of(history):
    """[{'student', 'coach'}] pairs from a server-built history, capped (first + latest 7)."""
    if not isinstance(history, dict) or not isinstance(history.get('turns'), list):
        return []
    turns = []
    for item in history['turns'][:200]:
        if not isinstance(item, dict):
            continue
        student = ' '.join(str(item.get('student') or '').split())[:TURN_TEXT]
        coach = ' '.join(str(item.get('coach') or '').split())[:TURN_TEXT]
        if student:
            turns.append({'student': student, **({'coach': coach} if coach else {})})
    if len(turns) > MAX_TURNS:
        turns = turns[:1] + turns[-(MAX_TURNS - 1):]
    return turns


def all_student_texts(history):
    """Every earlier student utterance (uncapped list for grounding; capped length each)."""
    if not isinstance(history, dict) or not isinstance(history.get('turns'), list):
        return []
    return [' '.join(str(t.get('student') or '').split())[:TURN_TEXT] for t in history['turns'][:200]
            if isinstance(t, dict) and t.get('student')]


def coach_questions(history):
    if not isinstance(history, dict) or not isinstance(history.get('turns'), list):
        return []
    return [str(t['coach']) for t in history['turns'][:200] if isinstance(t, dict) and t.get('coach')]


def stages_of(history):
    if not isinstance(history, dict):
        return []
    return [s for s in (history.get('stages') or [])[:200] if s in STAGES]


def explored_of(history):
    if not isinstance(history, dict):
        return []
    return [s for s in dict.fromkeys(history.get('explored') or []) if isinstance(s, str)][:100]


def stuck_streak(history, text):
    """Stuck turns in a row, counting this one."""
    if not is_stuck(text):
        return 0
    previous = history.get('stuck_streak', 0) if isinstance(history, dict) else 0
    return (previous if isinstance(previous, int) and 0 <= previous < 100 else 0) + 1


def activities_of(history):
    """Thinking activities asked so far, oldest first (flat, from the server's turn log)."""
    if not isinstance(history, dict):
        return []
    return [a for a in (history.get('activities') or [])[:300] if a in ACTIVITIES]


def next_activities(history):
    """Activities not asked in the last three asks (rewrite is only for the closing reframe)."""
    recent = set(activities_of(history)[-3:])
    fresh = [a for a in ACTIVITIES if a != 'rewrite' and a not in recent]
    return fresh or [a for a in ACTIVITIES if a != 'rewrite']


def concern_streak(history):
    """Turns in a row, ending at the previous one, where the coach flagged a misconception."""
    value = history.get('concern_streak', 0) if isinstance(history, dict) else 0
    return value if isinstance(value, int) and 0 <= value < 100 else 0


def reframe_due(history):
    """After a few follow-ups the student is asked once to rewrite the first question."""
    if isinstance(history, dict) and history.get('reframed'):
        return False
    return len(coach_questions(history)) >= REFRAME_AFTER


def support_allowed(history, streak, *, matched):
    """Which support types may be used this turn. Direct explanation needs a stuck or repeated
    problem and signed lesson evidence to explain from (problem 2, 4)."""
    allowed = ['hint', 'compare', 'example']
    if matched and (streak >= 2 or concern_streak(history) >= 1):
        allowed.append('explain')
    return allowed


def similar_to_previous(question, history):
    return any(similarity(question, q) >= SIMILAR_AT for q in coach_questions(history)[-4:])


def origin_terms(history, model=None):
    """The first question and the lesson concept names in it: what a drifting talk is tied back to."""
    texts = all_student_texts(history)
    if not texts:
        return ''
    terms = [c['term'] for c in lm.ground(model, texts[0])][:6] if model else []
    return ' '.join([texts[0], *terms])


def drifted(history, text, model=None, strict=False):
    """The student's words share nothing with the first question (a hint; the model also judges).
    strict (no model to judge): the previous answer has to have left it too."""
    origin = _roots(origin_terms(history, model))
    if not origin or is_stuck(text) or origin & _roots(text):
        return False
    if strict:
        texts = all_student_texts(history)
        return len(texts) >= 2 and not (origin & _roots(texts[-1]))
    return True


def touches_origin(question, history, model=None):
    origin = _roots(origin_terms(history, model))
    return not origin or bool(origin & _roots(question))


def growth_summary(stages, current=None):
    """'이유 탐색 → 가설 형성': the stages the student went through, repeats collapsed."""
    path = []
    for stage in [*stages, current]:
        if stage in STAGES and (not path or path[-1] != stage):
            path.append(stage)
    return ' → '.join(STAGE_LABELS[s] for s in path) if path else None


def general_probe(history, text):
    """A general probe that was not asked before in this conversation (no-model path)."""
    asked = {_squash(q) for q in coach_questions(history)}
    if is_stuck(text):
        for probe in (STUCK_PROBE, STUCK_PROBE_NEXT):
            if _squash(probe) not in asked:
                return probe
    for probe in GENERAL_PROBES:
        if _squash(probe) not in asked:
            return probe
    return GENERAL_PROBES[-1]


# ---------- a question made from the student's own words (when the model's answer cannot be used) ----------

# Words that are predicates or fillers, not something to ask about.
_PREDICATE_END = re.compile(r'(?:요|다|까|면|서|고|지|네|죠|데|며|나|게|듯|도록|으면|는데|니까|적인|스러운|하는|있는|없는|같은|되는|되어|해서|하면)$')
_PARTICLE_END = re.compile(r'(?:으로|에서|에게|하고|은|는|이|가|을|를|의|에|도|과|와|로)$')

# Each ends in one question mark, tells nothing of the lesson and names no relation. Particles that
# depend on the last sound (과/와, 이라/라) are chosen per word by _has_final.
FOCUS_PROBES = (
    '\u2018{w}\u2019에 대해 지금 어떻게 생각하는지, 그 생각의 이유와 함께 말해 줄래요?',
    '\u2018{w}\u2019 중에서 어느 부분이 가장 궁금하거나 헷갈리나요?',
    '\u2018{w}\u2019{wa} 관련해 직접 겪었거나 떠올릴 수 있는 장면이 있나요?',
    '\u2018{w}\u2019{ira}는 말을 쓸 때, 항상 그렇다고 할 수 있을까요, 아니면 달라지는 경우도 있을까요?',
)


def _has_final(word):
    """Whether the word is read with a final consonant (받침), which picks 과/이라 over 와/라."""
    last = str(word or ' ')[-1]
    if '가' <= last <= '힣':
        return (ord(last) - 0xAC00) % 28 != 0
    # Latin letters and digits as read aloud in Korean: L(엘) M(엠) N(엔) R(알), 0(영) 1(일) 3(삼) 6(육) 7(칠) 8(팔).
    return last.upper() in 'LMNR013678'


def _fill(template, word):
    final = _has_final(word)
    return template.format(w=word, wa='과' if final else '와', ira='이라' if final else '라')


def _focus_word(text, model):
    """The one thing in the student's words to ask about: a lesson concept they named, else their
    longest noun-like word. None when they wrote nothing to build on."""
    if model:
        found = lm.ground(model, text)
        if found:
            return min((c['term'] for c in found), key=lambda t: (len(t) > 14, -len(t)))[:20]
    best = ''
    for word in _TOKEN.findall(str(text or '')):
        if word in _STOP or word[:2] in _FUNCTION_ROOTS or _PREDICATE_END.search(word):
            continue
        stem = _PARTICLE_END.sub('', word) if len(word) >= 3 else word
        if stem in _STOP or stem[:2] in _FUNCTION_ROOTS or word.rstrip('로') in _STOP:
            continue
        if len(stem) >= 2 and len(stem) > len(best):
            best = stem
    return best[:14] or None


def contextual_probe(history, text, model=None, evidence_texts=()):
    """A follow-up built from what the student just wrote, for when no model answer can be used.

    It passes the same safety rules as a model's question (copying, echo, relation told) and is never one
    already asked. None when the student gave nothing to build on; the caller then uses a general probe."""
    word = _focus_word(text, model)
    if not word:
        return None
    asked = {_squash(q) for q in coach_questions(history)}
    said = [*all_student_texts(history), str(text or '')]
    for template in FOCUS_PROBES:
        question = _fill(template, word)
        if _squash(question) in asked or similar_to_previous(question, history):
            continue
        if followup_violation(question, text) or copied_span(question, evidence_texts) or lm.reveal(question, model, said):
            continue
        return question
    return None


# ---------- checks on the model's answer ----------

_PRAISE = re.compile(r'좋은\s*(?:질문|생각|시도|출발)|훌륭|멋진|멋져|대단|잘\s*했|잘했|완벽|정말\s*좋')
_LEAK = re.compile(r'정답|답은|답:|해설|결론은')
_BREAK = re.compile(r'[.!。]\s+\S')
_POLITE_END = re.compile(r'(?:요|네요|군요|어요|아요|에요|예요)[.!]?$')
_TOKEN = re.compile(r'[가-힣A-Za-z0-9]{2,}')
_STOP = frozenset(('그리고', '그런데', '그래서', '하지만', '것이', '것은', '것을', '무엇', '어떻게', '이유',
                   '생각', '같아요', '같은', '있을', '있는', '없는', '하는', '해야', '정말', '조금', '너무'))


def _roots(text):
    return {t[:2] for t in _TOKEN.findall(str(text or '').lower()) if t not in _STOP}


# Opening letters of words that carry no topic (그런가요, 어떻게, 우리는, ...). Sharing one of them says
# nothing about whether the reflection heard the student.
_FUNCTION_ROOTS = frozenset(('그런', '이런', '저런', '어떤', '어떻', '어떠', '무슨', '어느', '이게', '그게', '이거', '그거',
                             '이것', '그것', '저것', '여기', '거기', '우리', '저는', '제가', '나는', '내가', '이렇',
                             '그렇', '어쩌', '때문', '경우', '정도', '대한', '통해', '위해'))


def echoes_student(reflection, student_text):
    """True when the reflection takes up a topic word the student wrote.

    Compares the opening two letters of words, as before, but words that carry no topic (그런, 어떻, 우리,
    ...) do not count. When the student wrote no topic word at all (왜 그런가요?) there is nothing to
    echo and the check passes.
    """
    wanted = {t[:2] for t in _TOKEN.findall(str(student_text or '').lower()) if t not in _STOP} - _FUNCTION_ROOTS
    if not wanted:
        return True
    heard = {t[:2] for t in _TOKEN.findall(str(reflection or '').lower()) if t not in _STOP}
    return bool(wanted & heard)


class ThreadError(ValueError):
    """Carries only our own rule code, never model text."""


def check_reflection(value, student_text, model=None, student_texts=(), coach_texts=()):
    """One 해요체 sentence that picks up what the student just said (spec §7 '반드시')."""
    if not isinstance(value, str):
        raise ThreadError('reflection_missing')
    text = ' '.join(value.split())
    if not (6 <= len(text) <= 100) or '?' in text or '\n' in text or _BREAK.search(text):
        raise ThreadError('reflection_not_one_sentence')
    if not _POLITE_END.search(text):
        raise ThreadError('reflection_not_polite')
    if _PRAISE.search(text):
        raise ThreadError('reflection_generic_praise')
    if _LEAK.search(text):
        raise ThreadError('reflection_answer_leak')
    if followup_violation(text + '?', student_text) in ('guardrail_not_korean', 'guardrail_model_meta'):
        raise ThreadError('reflection_not_korean')
    if not echoes_student(text, student_text):
        raise ThreadError('reflection_ignores_student')
    # Naming a lesson concept for the student's own paraphrase is fine (spec Appendix A, turn 1);
    # stating how two concepts relate is telling the lesson.
    # Words already on the table (the student's, and the coach's earlier questions) are not new: a student
    # often paraphrases the very concept the coach named, and the reflection only echoes what the student
    # said. The follow-up question and support messages do not get this allowance (see check_follow_up).
    if model and lm.reveal(text, model, [*student_texts, *coach_texts, student_text]):
        raise ThreadError('reflection_tells_lesson')
    return text


def default_thread(stage):
    """A neutral thinking state for when the model's own was unusable. It claims nothing about the student."""
    return {'stage': stage if stage in STAGES else 'reason', 'claims': [],
            'grounding': {'concepts': [], 'relations': []}, 'shift': '',
            'probe': {'seed_id': None, 'grounded': False}, 'activities': [], 'concern': None,
            'progress': None, 'reframe': False}


def _first_sentence(text):
    text = ' '.join(str(text or '').split())
    parts = re.split(r'(?<=[.!。])\s+', text, maxsplit=1)
    return parts[0].replace('?', '').strip()


def settle_reflection(value, student_text, model=None, student_texts=(), coach_texts=()):
    """(reflection or None, flag). A reflection off form is trimmed to its first sentence once; if it
    still breaks a rule it is left out. The question is never lost for it, and nothing that failed a
    rule (an answer hint, a lesson relation, praise, another language) ever reaches the student."""
    try:
        return check_reflection(value, student_text, model, student_texts, coach_texts), None
    except ThreadError as first:
        code = str(first)
    if code in ('reflection_not_one_sentence', 'reflection_not_polite'):
        trimmed = _first_sentence(value)
        if trimmed and trimmed != ' '.join(str(value or '').split()):
            try:
                return check_reflection(trimmed, student_text, model, student_texts, coach_texts), 'reflection_trimmed'
            except ThreadError as second:
                code = str(second)
    return None, 'reflection_dropped:' + code


def check_follow_up(question, student_text, history, model=None):
    """Thinking-mode extras on top of the existing follow-up validation."""
    if _BREAK.search(question):
        raise ThreadError('guardrail_multiple_sentences')
    if _squash(question) in {_squash(q) for q in coach_questions(history)}:
        raise ThreadError('guardrail_repeats_follow_up')
    code = lm.reveal(question, model, [*all_student_texts(history), student_text])
    if code:
        raise ThreadError(code)
    return question


def check_thread(value, *, model=None, slice_=None, explored=()):
    """The model's thinking state with IDs checked against the knowledge model (spec §9)."""
    if not isinstance(value, dict):
        raise ThreadError('thread_missing')
    stage = value.get('stage')
    if stage not in STAGES:
        raise ThreadError('thread_stage_invalid')
    claims = [' '.join(c.split())[:120] for c in (value.get('claims') or [])[:MAX_CLAIMS]
              if isinstance(c, str) and c.strip()] if isinstance(value.get('claims'), list) else []
    known = lm.item_ids(model) if model else {'concepts': set(), 'relations': set(), 'inquiry_seeds': set()}
    grounding = value.get('grounding') if isinstance(value.get('grounding'), dict) else {}
    concepts = [c for c in dict.fromkeys(grounding.get('concepts') or []) if c in known['concepts']][:8] \
        if isinstance(grounding.get('concepts'), list) else []
    relations = [r for r in dict.fromkeys(grounding.get('relations') or []) if r in known['relations']][:8] \
        if isinstance(grounding.get('relations'), list) else []
    shift = ' '.join(value['shift'].split())[:100] if isinstance(value.get('shift'), str) else ''
    probe = value.get('probe') if isinstance(value.get('probe'), dict) else {}
    seed = probe.get('seed_id')
    if isinstance(seed, str) and seed in set(explored):
        raise ThreadError('guardrail_repeats_seed')
    offered = {s['id'] for s in (slice_ or {}).get('seeds', [])}
    # Grounded only when the seed was actually offered for this turn (none offered: nothing is grounded).
    if not (isinstance(seed, str) and seed in known['inquiry_seeds'] and seed in offered):
        seed = None
    activities = [a for a in dict.fromkeys(value.get('activities') or []) if a in ACTIVITIES][:2] \
        if isinstance(value.get('activities'), list) else []
    concern = value.get('concern') if value.get('concern') in CONCERNS else None
    return {'stage': stage, 'claims': claims, 'grounding': {'concepts': concepts, 'relations': relations},
            'shift': shift, 'probe': {'seed_id': seed, 'grounded': seed is not None},
            # Lenient on purpose: a missing or odd value is simply not recorded, never fatal.
            'activities': activities, 'concern': concern, 'progress': clean_progress(value.get('progress')),
            'reframe': value.get('reframe') is True}


def clean_progress(value):
    """Paul-Elder reading of the student's words and whether they actually moved (problem 5)."""
    if not isinstance(value, dict):
        return None
    out = {key: value.get(key) if value.get(key) in PROGRESS_VALUES else 'unknown' for key in PROGRESS_KEYS}
    out['change'] = value.get('change') if value.get('change') in CHANGES else None
    return out


_NORMAL = re.compile(r'\s+')


def check_support(value, *, allowed, allowed_ids, evidence_texts, thread, history, streak, model, said, evidence_by_id=None):
    """One short, validated support message, or (None, reason). A bad support never fails the turn.

    hint / compare / example give a direction, a thing to compare or a concrete case and must not tell the
    lesson. explain tells the lesson, only from cited signed evidence, only when the server allowed it and
    the problem really repeats.
    """
    if value is None:
        return None, None
    if not isinstance(value, dict):
        return None, 'support_not_object'
    kind = value.get('type')
    if kind not in SUPPORT_TYPES or kind not in allowed:
        return None, 'support_type_not_allowed'
    text = ' '.join(str(value.get('text') or '').split())
    if not (10 <= len(text) <= SUPPORT_TEXT) or '?' in text or '\n' in text or '```' in text or 'http' in text:
        return None, 'support_shape'
    if not _POLITE_END.search(text):
        return None, 'support_not_polite'
    if followup_violation(text + '?', '') in ('guardrail_not_korean', 'guardrail_model_meta'):
        return None, 'support_not_korean'
    ids = value.get('evidence_ids') if isinstance(value.get('evidence_ids'), list) else []
    ids = [i for i in dict.fromkeys(ids) if isinstance(i, str)]
    if not set(ids) <= set(allowed_ids):
        return None, 'support_unapproved_evidence'
    if copied_span(text, evidence_texts):
        return None, 'support_copies_source'
    if kind == 'define':
        # Hybrid reply: the meaning of a term the student used, in one sentence, then the question.
        # Never a reason, a conclusion or how two concepts relate.
        if len(text) > DEFINE_TEXT or _BREAK.search(text):
            return None, 'support_define_shape'
        if _LEAK.search(text) or _REASONING.search(text):
            return None, 'support_define_reasoning'
        if not student_term_in(text, said[-1] if said else ''):
            return None, 'support_define_off_term'
        if model and lm.reveal(text, model, said):
            return None, 'support_tells_lesson'
    elif kind == 'explain':
        repeated = (thread or {}).get('concern') == 'misconception' and concern_streak(history) >= 1
        if not ids or not (repeated or streak >= 2):
            return None, 'support_explain_not_earned'
        if evidence_by_id is not None:
            # Citing an ID is not enough: the sentence must be made of the cited blocks' wording, and any
            # relation it states must be one those blocks (or the teacher) actually give.
            cited = [evidence_by_id[i] for i in ids if i in evidence_by_id]
            if not grounded_in(text, cited):
                return None, 'support_explain_ungrounded'
            for relation in lm.revealed_relations(text, model, said):
                if relation.get('status') == 'inferred' or not set(relation.get('evidence_ids') or ()) & set(ids):
                    return None, 'support_explain_unsupported_relation'
    else:
        if _LEAK.search(text):
            return None, 'support_answer_leak'
        if model and lm.reveal(text, model, said):
            return None, 'support_tells_lesson'
    return {'type': kind, 'text': text, 'evidence_ids': ids[:3]}, None


_REASONING = re.compile(r'때문|이므로|그래서|따라서|그러므로|결과적으로|원인은|이유는|영향을\s*(?:주|미치|받)')


_DEFINED = re.compile(r'^(.{2,20}?)(?:이란|란|이라는\s*것은|라는\s*것은|은|는)\s')


def student_term_in(text, student_text):
    """Whether the text defines a term from what the student just wrote. When the sentence has a topic
    ("X는 ..."), X itself must appear in the student's words; otherwise any of their words must appear."""
    said = re.sub(r'\s+', '', str(student_text or ''))
    subject = _DEFINED.match(' '.join(str(text or '').split()))
    if subject:
        term = re.sub(r'[\s\u2018\u2019\'"]+', '', subject.group(1))
        return len(term) >= 2 and term in said
    squashed = re.sub(r'\s+', '', str(text or ''))
    for word in _TOKEN.findall(str(student_text or '')):
        stem = _PARTICLE_END.sub('', word) if len(word) >= 3 else word
        if len(stem) >= 2 and stem not in _STOP and stem in squashed:
            return True
    return False


def student_thread(thread):
    """What a student may see of the thinking state: the stage, the change and whether the thinking
    really moved (never IDs, claims or the grounding)."""
    if not isinstance(thread, dict) or thread.get('stage') not in STAGES:
        return None
    progress = thread.get('progress') if isinstance(thread.get('progress'), dict) else {}
    change = progress.get('change')
    return {'stage': thread['stage'], 'stage_label': STAGE_LABELS[thread['stage']],
            'shift': thread.get('shift') or None, 'change': change if change in CHANGES else None}
