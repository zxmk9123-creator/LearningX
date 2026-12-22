"""The judgment call: one remark of a student in, one category code out.

The model names the category and nothing else. Level, advance and meters follow from the code in
categories.py, so the model cannot say something that disagrees with itself (rebuild spec 4.2, 5.2).

A format error (unknown code, empty, several lines, not JSON) is asked once more with the same input. A second
one, or a model error, raises JudgeFailed; the caller then treats the turn as judge_failed and saves nothing.
Messages and codes of JudgeFailed never contain the student's words.

Stage 2: learningx.engine_adapter.judge_question calls this module for every student remark.
"""
import hashlib
import json
import time
from dataclasses import dataclass

from .categories import CATEGORIES, JUDGE_POLICY_VERSION, is_category
from .gateway import GatewayTimeout, OpenAICompatibleGateway

MAX_TOKENS = 128          # assumed (spec 4.2): the model only answers one JSON line with its category code
HISTORY_TURNS = 3         # assumed: recent turns shown, only to read a short follow-up like "예를 들면요?"
HISTORY_CHARS = 200       # assumed: each shown turn is cut to this many characters
QUOTE_CHARS = 300         # assumed: the quoted passage the student picked is cut to this many characters

# Log codes (spec 4.7): what kind of failure ended a judgment. No text, only the kind.
FORMAT_ERROR = 'judge_format_error'
MODEL_TIMEOUT = 'judge_model_timeout'
MODEL_ERROR = 'judge_model_error'


# The "구별 포인트" sentences are copied word for word from the v3 policy document, chapter 12, and one
# example per category from the same table (spec 5.2.1: at most one). An example that is also an evaluation
# question is left out (None): every v3 example for assertion and off_topic is in the evaluation set.
# Level names are deliberately not part of the text.
GUIDE = {
    "verification": ('사실 여부를 묻는다. "~라서 ~인 게 맞나요"처럼 이유를 함께 말하면 학생의 추론이 들어 있으니 방향 한 줄에서 '
                     '그 추론을 살려 쓴다. "이거 맞아요?"처럼 대상이 빠져도 맞는지를 묻는 말이면 확인이다',
                     "광합성 하면 산소가 나오는 게 맞나요?"),
    "disjunctive": ('둘 중 하나를 고르는 질문이다. 보기가 둘이어도 "왜"를 묻는 말이면 원인으로 본다',
                    "이건 귀납이에요 연역이에요?"),
    "concept_completion": ('빈칸 하나(누가·언제·어디·무엇)를 채우는 질문이다. 낱말의 뜻을 묻는 "무엇"은 정의',
                           "이 실험을 처음 한 사람이 누구예요?"),
    "feature_specification": ("대상의 속성을 나열해 달라는 질문이다. 뜻을 묻으면 정의, 하나만 고르면 개념 완성",
                              "이 금속은 어떤 성질이 있어요?"),
    "quantification": ('수치 하나를 묻는다. 영향의 크기를 묻는 "얼마나 영향이 커요"는 결과 쪽으로 본다',
                       "자유도가 몇이에요?"),
    "definition": ('낱말·용어의 뜻을 묻는다. 모른다는 말만 있고 대상이 없으면 이해 부족. "이게 뭐예요?"처럼 대상이 지시어뿐이어도 '
                   '뜻을 묻는 말이면 정의',
                   "'엔트로피'가 뭐예요?"),
    "example": ("어떤 부류의 실제 사례를 묻는다. 코치에게 예시를 해 달라는 말투면 요청과 겹친다",
                "엔트로피가 커지는 예를 하나 들어 줄 수 있어요?"),
    "comparison": ('둘 이상의 같고 다름을 묻는다. "어느 쪽이 더 나아요"는 판단',
                   "수요와 공급은 뭐가 달라요?"),
    "causal_antecedent": ('사건·현상이 일어난 이유를 묻는다. 행위자의 의도를 묻는 "왜"는 목표. 예상을 말하지 않은 '
                          '"소금물은 왜 0도에서 안 얼어요?"는 원인으로 본다',
                          "물이 끓으면 왜 기포가 생겨요?"),
    "causal_consequence": ("어떤 일 뒤에 무엇이 따르는지를 묻는다",
                           "온도를 올리면 반응 속도가 어떻게 돼요?"),
    "interpretation": ('자료나 글에서 주장을 끌어내려는 질문이다. 낱말 뜻은 정의. "그게 무슨 말이에요?"처럼 앞선 말이나 '
                       '자료의 의미를 묻는 말도 해석',
                       "이 그래프에서 뭘 읽어야 해요?"),
    "goal_orientation": ("행위자의 의도·목적을 묻는다. 현상이 생긴 이유는 원인",
                         "이 단계는 뭘 하려고 하는 거예요?"),
    "instrumental_procedural": ("목표를 이루는 방법·순서를 묻는다",
                                "이 문제는 어떻게 풀어요?"),
    "enablement": ("어떤 행동을 가능하게 하는 도구·자원·조건을 묻는다. 방법과 순서는 절차",
                   "이걸 재려면 어떤 도구가 필요해요?"),
    "expectational": ('예상한 일이 일어나지 않은 이유를 묻는다. 일어난 일의 이유는 원인. 학생이 "분명히 ~인데"처럼 자기 예상을 '
                      '말했을 때만 쓴다',
                      "A면 B가 될 줄 알았는데 왜 안 돼요?"),
    "judgmental": ("가치나 타당성에 대한 평가를 묻는다. 사실 여부는 확인",
                   "이 방법이 더 좋은 방법이에요?"),
    "lack_of_understanding": ('질문이 아니라 이해가 비어 있다는 말이다. 대상 낱말이 있어도("삼투가 헷갈려요") 질문이 아니므로 '
                              "이해 부족이다. 코치는 그 대상을 묻는 쪽으로 이어 간다",
                              "무슨 말인지 하나도 모르겠어요"),
    "assertion": ("학생이 자기 생각이나 답을 말하거나, 어디까지 이해했는지 설명하는 말이다. 질문이 아니므로 전진하지 않고, "
                  "응답은 마스터 규칙으로 다룬다",
                  None),
    "request": ('코치에게 행동을 부탁하는 말이다. "예시 하나만 들어 주세요"처럼 행동을 부탁하면 대상이 있어도 요청이다. '
                '반대로 물음표가 없어도 "삼투 현상 보이는 예 뭐 있어요"처럼 구체적 예시를 묻는 말은 예시 질문이다',
                "그냥 알려 주세요"),
    "off_topic": ('학습과 무관한 말과 내용 없는 반응이다. 질문 형태여도 학습 질문이 아니면 해당 없음이다. '
                  '코치는 "그러셨군요~"처럼 가볍게 받은 뒤 교안 내용으로 돌아오게 한다',
                  None),
}

_HEAD = (
    "당신은 학생이 수업 중 마지막으로 쓴 한 마디를 20개 범주 중 하나로 분류합니다. 답을 만들지 말고 분류만 합니다.\n"
    'JSON 한 줄로만 답하고, "category"의 값은 아래 목록에 있는 영문 코드 하나입니다.\n'
    "표현이 아니라 말의 기능으로 판단합니다. 물음표가 없거나 말끝을 줄여도, 키워드만 있어도 기능을 봅니다.\n"
    '직전 대화는 "예를 들면요?"처럼 짧은 후속 질문을 읽을 때만 씁니다.\n'
)
_TAIL = (
    "[갈리는 경우]\n"
    "- 한 말에 질문 범주가 둘 이상이면(문장이 여럿이어도) 가장 깊은 쪽을 고릅니다.\n"
    "- 문장이 여럿이면 첫 문장만 보지 말고 말 전체의 흐름으로 봅니다. 앞 문장이 자기 생각이나 배경 설명이어도 "
    "뒤에서 실제로 묻거나 부탁하면 그 물음이 이 말의 기능입니다. 말을 맺는 문장이 묻는 말이면 그 문장으로 범주를 고르고, "
    "앞 문장은 무엇을 두고 묻는지 읽는 데 씁니다. 묻거나 부탁하는 말이 끝까지 없을 때만 진술이나 이해 부족입니다.\n"
    '- 요청("알려 주세요"처럼 행동을 부탁하는 말)이 섞이면 대상이 있어도 request입니다.\n'
    "- 관계를 묻는 말은 인과를 묻는 것이면 causal_antecedent나 causal_consequence, 같고 다름을 묻는 것이면 "
    "comparison으로 봅니다. 그 밖은 말의 기능으로 판단합니다.\n"
    "- 질문 형태여도 학습 질문이 아니면 off_topic입니다."
)


def build_instruction():
    lines = ["[범주: 코드 한글 — 뜻과 구별 포인트]"]
    for code, category in CATEGORIES.items():
        guide, example = GUIDE[code]
        lines.append(f'- {code} {category.ko} — {guide}' + (f' (예: "{example}")' if example else ''))
    return _HEAD + "\n" + "\n".join(lines) + "\n\n" + _TAIL


JUDGE_PROMPT_VERSION = 'judge-prompt-v3'


def policy_version():
    """Key of everything a recorded judgment depends on: the category table, the prompt version, and a
    fingerprint of the instruction text itself, so an edited prompt can never read an older prompt's record."""
    fingerprint = hashlib.sha256(build_instruction().encode('utf-8')).hexdigest()[:10]
    return f'{JUDGE_POLICY_VERSION}+{JUDGE_PROMPT_VERSION}+{fingerprint}'


def _cut(text, limit):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def build_user_message(question, history=(), quote=None):
    """The model's input: recent turns (if any), the passage the student picked (if any), the last remark.

    history is a sequence of (speaker, text) pairs, oldest first; speaker is "학생" or "코치".
    The question is not normalized: spacing and endings are part of what the student wrote.
    """
    if not str(question or "").strip():
        raise ValueError("question is empty")  # a caller bug: an empty remark is never sent to the model
    parts = []
    turns = [(who, text) for who, text in list(history)[-HISTORY_TURNS:] if str(text or "").strip()]
    if turns:
        parts.append("[직전 대화]\n" + "\n".join(f"{who}: {_cut(text, HISTORY_CHARS)}" for who, text in turns))
    if quote and str(quote).strip():
        parts.append("[학생이 고른 인용문]\n" + _cut(quote, QUOTE_CHARS))
    parts.append("[학생의 마지막 말]\n" + str(question).strip())
    return "\n\n".join(parts)


def parse_category(raw):
    """Trust one field only: the category. Other fields are ignored. Unknown code, empty, not JSON, or more
    than one JSON value (two lines, two objects) is a format error (None). One object spread over several
    lines is fine: JSON-mode models often pretty-print."""
    if not isinstance(raw, str):
        return None
    body = raw.strip()
    if not body:
        return None
    try:
        data = json.loads(body)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    code = data.get("category")
    return code if is_category(code) else None


@dataclass(frozen=True)
class Judgment:
    category: str
    level: str
    advances: bool
    meters: int
    reason: str | None
    attempts: int          # model calls this judgment made (1, or 2 after a format error)
    elapsed_ms: int
    policy: str = JUDGE_POLICY_VERSION


class JudgeFailed(Exception):
    """The turn has no judgment. `code` is one of FORMAT_ERROR, MODEL_TIMEOUT, MODEL_ERROR."""

    def __init__(self, code, attempts, elapsed_ms=0):
        super().__init__(code)
        self.code = code
        self.attempts = attempts
        self.elapsed_ms = elapsed_ms


def judge(gateway, question, history=(), quote=None):
    """Judge one remark. gateway needs generate(system, user) -> object with a .text string."""
    system = build_instruction()
    user = build_user_message(question, history, quote)
    started = time.monotonic()
    attempts = 0
    for _ in range(2):
        attempts += 1
        try:
            raw = gateway.generate(system, user).text
        except GatewayTimeout:
            raise JudgeFailed(MODEL_TIMEOUT, attempts, _ms(started)) from None
        except Exception:  # GatewayFailure, or anything else a gateway raises: the turn has no judgment
            raise JudgeFailed(MODEL_ERROR, attempts, _ms(started)) from None
        code = parse_category(raw)
        if code is not None:
            c = CATEGORIES[code]
            return Judgment(code, c.level, c.advances, c.meters, c.reason, attempts, _ms(started))
    raise JudgeFailed(FORMAT_ERROR, attempts, _ms(started))


def _ms(started):
    return int((time.monotonic() - started) * 1000)


CATEGORY_SCHEMA = {"type": "object", "properties": {"category": {"type": "string", "enum": list(CATEGORIES)}},
                   "required": ["category"], "additionalProperties": False}


def make_gateway(**kwargs):
    """A gateway set up for judging: greedy decoding, JSON mode, a small answer, patient about timeouts."""
    kwargs.setdefault("max_tokens", MAX_TOKENS)
    kwargs.setdefault("json_mode", True)
    kwargs.setdefault("schema", CATEGORY_SCHEMA)
    kwargs.setdefault("patient", True)
    kwargs.setdefault("temperature", 0)
    return OpenAICompatibleGateway(**kwargs)
