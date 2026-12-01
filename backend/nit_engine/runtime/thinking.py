"""Thinking-development dialogue (spec §6, §7): turns, thinking state and its checks.

The model reads the conversation and proposes a thinking state (stage, claims, grounding,
shift, probe) and a reflection sentence. Everything here is deterministic: it shapes the
conversation the model sees and accepts or rejects what the model wrote. The thinking
state is recomputed from the stored turns every time; nothing about a student is learned.
"""
import os
import re

from .guardrails import _squash, followup_violation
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
STUCK_PROBE = '어느 부분이 가장 헷갈리나요?'
STUCK_PROBE_NEXT = '지금 떠오르는 낱말이나 장면 하나만 적어 볼까요?'


def stuck_frames_after():
    """How many stuck turns in a row before question frames are offered (spec §16, open)."""
    try:
        return max(1, int(os.environ.get('NIT_STUCK_FRAMES_AFTER', '2')))
    except ValueError:
        return 2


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
    if not (_roots(text) & _roots(student_text)):
        raise ThreadError('reflection_ignores_student')
    # Naming a lesson concept for the student's own paraphrase is fine (spec Appendix A, turn 1);
    # stating how two concepts relate is telling the lesson.
    # Words already on the table (the student's, and the coach's earlier questions) are not new.
    if model and lm.reveal(text, model, [*student_texts, *coach_texts, student_text]):
        raise ThreadError('reflection_tells_lesson')
    return text


def check_follow_up(question, student_text, history, model=None):
    """Thinking-mode extras on top of the existing follow-up validation."""
    if _BREAK.search(question):
        raise ThreadError('guardrail_multiple_sentences')
    if _squash(question) in {_squash(q) for q in coach_questions(history)}:
        raise ThreadError('guardrail_repeats_follow_up')
    code = lm.reveal(question, model, [*all_student_texts(history), *coach_questions(history), student_text])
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
    # A seed that is not in the knowledge model (or not offered for this turn) is not grounded.
    if not (isinstance(seed, str) and seed in known['inquiry_seeds'] and (not offered or seed in offered)):
        seed = None
    return {'stage': stage, 'claims': claims, 'grounding': {'concepts': concepts, 'relations': relations},
            'shift': shift, 'probe': {'seed_id': seed, 'grounded': seed is not None}}


def student_thread(thread):
    """What a student may see of the thinking state: the stage and the change, never IDs."""
    if not isinstance(thread, dict) or thread.get('stage') not in STAGES:
        return None
    return {'stage': thread['stage'], 'stage_label': STAGE_LABELS[thread['stage']],
            'shift': thread.get('shift') or None}
