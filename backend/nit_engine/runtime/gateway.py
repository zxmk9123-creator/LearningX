"""Model-independent transport. No claims about provider model capabilities.

Never put secrets in logs or return provider text without schema/policy checks.
"""
import contextlib
import contextvars
import json
import logging
import os
import re
import socket
import time
import urllib.parse
import urllib.request
import urllib.error
from dataclasses import dataclass

_log = logging.getLogger("uvicorn.error")


class GatewayFailure(Exception):
    status = None   # the provider's HTTP status when there was one


class GatewayTimeout(GatewayFailure):
    """One call ran out of time. An ordinary gateway makes one more call within its time budget; a patient one
    (student coaching) calls again until an answer comes. The router in front has by then put the slow provider
    on cooldown, so the next call goes to another one. A timeout that reaches the caller means the whole wait
    is spent, and the caller must not call again."""
    pass


# A coaching turn waits for the model for at most this long in total: a first call, and after a timeout
# one more within what is left. The student's page gives a question 90 s, so the whole turn fits in it.
FIRST_TIMEOUT_S = 45
TURN_BUDGET_S = 75
RETRY_FLOOR_S = 8     # less than this is left: a second call cannot finish, so give up
RETRY_CAP_S = 30


def _seconds(name, default):
    try:
        return max(0, int(os.environ.get(name, default)))
    except ValueError:
        return default


# A patient caller (a student waiting for a coaching answer) keeps calling until an answer comes or the time is
# spent: a timeout or a transient failure waits a little (1 s, doubling to 8 s) and calls again with the NEXT model
# (see NIT_LLM_FALLBACK_MODELS; with none configured the router in front sends the call to another provider). Each
# call gets at most ATTEMPT_TIMEOUT_S so a slow model cannot use up the whole wait. Only a failure that can never
# succeed by waiting ends it: the request itself is wrong or the key is not accepted. NIT_LLM_COACH_CEILING bounds
# one generate() in seconds (default 60; 0 = none) and turn_deadline() bounds a whole coaching turn (the judgment and
# the reply together), so that a router that is down for good cannot hold a server thread or a page for long.
PERMANENT_STATUS = frozenset((400, 401, 403, 404, 405, 413, 422))
BACKOFF_FIRST_S = 1
BACKOFF_CAP_S = 8
COACH_CEILING_S = 60
ATTEMPT_TIMEOUT_S = 20

_DEADLINE = contextvars.ContextVar('nit_turn_deadline', default=None)


@contextlib.contextmanager
def turn_deadline(seconds):
    """Every patient generate() inside this block stops by the same wall-clock moment, `seconds` from now (an earlier
    deadline already in force wins). A judgment and the reply that follows it therefore share one wait."""
    moment = time.monotonic() + seconds
    current = _DEADLINE.get()
    token = _DEADLINE.set(moment if current is None else min(current, moment))
    try:
        yield
    finally:
        _DEADLINE.reset(token)


# First choice: Claude through Anthropic's Messages API, used when ANTHROPIC_API_KEY is set. It gets ONE call of
# at most NIT_CLAUDE_TIMEOUT seconds; any failure (timeout, bad key, no credit, rate limit, overload, refusal)
# hands the turn to the OpenAI-compatible provider (FreeLLMAPI) with the time that is left.
CLAUDE_URL = 'https://api.anthropic.com/v1/messages'
CLAUDE_VERSION = '2026-10-21'      # this version has no temperature, top_p, top_k; there is no seed either
CLAUDE_MODEL = 'claude-haiku-5-5'
CLAUDE_TIMEOUT_S = 15
CLAUDE_THINKING_ROOM = 2048        # extra output tokens for a model that always thinks
_FENCE = re.compile(r'^\s*```(?:json)?\s*(.*?)\s*```\s*$', re.S)


def _is_anthropic(url):
    host = (urllib.parse.urlsplit(url or '').hostname or '').lower()
    return host == 'anthropic.com' or host.endswith('.anthropic.com')


def permanent(exc):
    return not isinstance(exc, GatewayTimeout) and exc.status in PERMANENT_STATUS


@dataclass(frozen=True)
class ModelResult:
    text: str
    provider: str
    model: str = 'unknown'
    elapsed_ms: int = 0           # time this generate() took, every call included
    timeout_retried: bool = False  # True when it needed more than one call
    attempts: int = 1             # model calls this generate() made


class OpenAICompatibleGateway:
    """FreeLLMAPI-compatible when configured to its actual OpenAI-compatible base URL.

    With ANTHROPIC_API_KEY set, generate() asks Claude first and uses this provider as the fallback. A caller
    that names a base URL, key or model itself gets exactly that provider, never Claude.

    URL/model/key are explicit server configuration, not defaults inferred from a brand.
    """
    def __init__(self, base_url=None, api_key=None, model=None, timeout=None, opener=None,
                 max_tokens=650, json_mode=True, seed=None, budget=None, patient=False, temperature=0,
                 fallback_models=None, schema=None):
        explicit = bool(base_url or api_key or model)
        self.claude_key = '' if explicit else os.environ.get('ANTHROPIC_API_KEY', '').strip()
        self.claude_model = os.environ.get('NIT_CLAUDE_MODEL', '').strip() or CLAUDE_MODEL
        self.claude_timeout = _seconds('NIT_CLAUDE_TIMEOUT', CLAUDE_TIMEOUT_S) or CLAUDE_TIMEOUT_S
        self.base_url = base_url or os.environ.get('NIT_LLM_BASE_URL')
        self.api_key = api_key or os.environ.get('NIT_LLM_API_KEY')
        self.model = model or os.environ.get('NIT_LLM_MODEL')
        self.schema = schema     # JSON schema of the answer; only Claude is held to it
        # Claude's OpenAI-compatible endpoint answers 400 to json_object and to a temperature below 1, and it cannot
        # cache. So a Claude address or key placed in NIT_LLM_* is used through the native API instead, and a
        # Claude key is never sent to another provider's address.
        claude_address = _is_anthropic(self.base_url)
        if claude_address or (self.api_key or '').strip().startswith('sk-ant-'):
            if explicit:
                raise GatewayFailure('Use ANTHROPIC_API_KEY for Claude, not the OpenAI-compatible settings')
            _log.warning('llm_config_claude_in_compatible_settings: using the native Claude API, no fallback')
            self.claude_key = self.claude_key or (self.api_key or '').strip()
            if not os.environ.get('NIT_CLAUDE_MODEL', '').strip() and (self.model or '').startswith('claude-'):
                self.claude_model = self.model
            self.base_url = self.api_key = None
        # timeout: how long the first call may take. budget: how long generate() may take in all, a second
        # call after a timeout included (0 = never call again after a timeout). Env: NIT_LLM_TIMEOUT, NIT_LLM_BUDGET.
        self.timeout = _seconds('NIT_LLM_TIMEOUT', FIRST_TIMEOUT_S) if timeout is None else timeout
        self.budget = _seconds('NIT_LLM_BUDGET', TURN_BUDGET_S) if budget is None else budget
        self.patient = bool(patient)
        self.ceiling = _seconds('NIT_LLM_COACH_CEILING', COACH_CEILING_S)
        # A patient call never waits longer than this on one model before it switches (0 = the plain timeout).
        self.attempt_timeout = _seconds('NIT_LLM_ATTEMPT_TIMEOUT', ATTEMPT_TIMEOUT_S)
        # Models to switch to, in order, when a call fails or runs out of time: "a,b" in NIT_LLM_FALLBACK_MODELS.
        # The calls go round the list (primary, a, b, primary, ...). Empty keeps the one configured model.
        extra = os.environ.get('NIT_LLM_FALLBACK_MODELS', '') if fallback_models is None else fallback_models
        if isinstance(extra, str):
            extra = extra.split(',')
        self.models = [self.model] + [m.strip() for m in extra if m and m.strip() and m.strip() != self.model]
        self.opener = opener or urllib.request.urlopen
        self.max_tokens = int(max_tokens)
        # 0 (the default) keeps every existing call identical: greedy decoding and a fixed seed. A free
        # temperature is for text that should vary; a seed is only sent with temperature 0.
        self.temperature = float(temperature)
        if not (0 <= self.temperature <= 2):
            raise GatewayFailure('temperature must be between 0 and 2')
        self.json_mode = bool(json_mode)
        seed = os.environ.get('NIT_LLM_SEED', '7') if seed is None else seed
        self.seed = None if str(seed).strip().lower() in ('', 'off', 'none') else int(seed)
        if not (64 <= self.max_tokens <= 2048):
            raise GatewayFailure('max_tokens must be between 64 and 2048')
        self.url = None
        if not (self.base_url and self.api_key and self.model):
            if self.claude_key:
                return   # Claude alone, without a fallback
            raise GatewayFailure('NIT_LLM_BASE_URL, NIT_LLM_API_KEY, NIT_LLM_MODEL are required')
        if not self.base_url.startswith('https://') and not os.environ.get('NIT_ALLOW_LOCAL_HTTP') == '1':
            raise GatewayFailure('HTTPS base URL required (local HTTP only with explicit development opt-in)')
        self.url = self.base_url.rstrip('/') + '/chat/completions'

    def generate(self, system, user):
        started = time.monotonic()
        if not self.claude_key:
            return self._generate_fallback(system, user, started)
        try:
            timeout = self.claude_timeout
            left = self._time_left(started) if self.patient else None
            if left is not None:
                if left <= 0:
                    raise GatewayTimeout('Turn deadline exceeded')
                timeout = max(1, min(timeout, left))
            result = self._claude_once(system, user, timeout)
        except GatewayFailure as exc:
            # Status or kind only: never the student's words, the provider's text or the key.
            _log.warning('llm_primary_failed provider=anthropic status=%s kind=%s fallback=%s',
                         exc.status, type(exc).__name__, bool(self.url))
            if not self.url:
                raise
            result = self._generate_fallback(system, user, started)
            return ModelResult(result.text, result.provider, result.model,
                               int((time.monotonic() - started) * 1000), True, result.attempts + 1)
        return ModelResult(result.text, result.provider, result.model, int((time.monotonic() - started) * 1000))

    def _claude_once(self, system, user, timeout):
        # The instruction is the same for every student, so it is cached (5 minutes, renewed by each use); the
        # student's words come after it and are never part of the cached prefix. Too short a text is just not cached.
        payload = {'model': self.claude_model, 'max_tokens': self.max_tokens,
                   'system': [{'type': 'text', 'text': system, 'cache_control': {'type': 'ephemeral'}}],
                   'messages': [{'role': 'user', 'content': user}]}
        if self.claude_model.startswith('claude-haiku-5-5'):
            payload['thinking'] = {'type': 'disabled'}   # answers are short and a student is waiting
        else:
            # Newer models always think and reject "disabled": keep it short and leave room for the answer.
            payload['output_config'] = {'effort': 'low'}
            payload['max_tokens'] += CLAUDE_THINKING_ROOM
        if self.json_mode and self.schema:
            payload.setdefault('output_config', {})['format'] = {'type': 'json_schema', 'schema': self.schema}
        headers = {'x-api-key': self.claude_key, 'anthropic-version': CLAUDE_VERSION}
        started = time.monotonic()
        try:
            body = self._send(CLAUDE_URL, headers, payload, timeout)
        except GatewayFailure as exc:
            # A model that rejects the schema gets one call without it: the instruction asks for JSON as well.
            left = timeout - (time.monotonic() - started)
            if exc.status != 400 or 'format' not in payload.get('output_config', {}) or left < 1:
                raise
            _log.warning('llm_primary_schema_rejected provider=anthropic status=400')
            payload['output_config'].pop('format')
            if not payload['output_config']:
                payload.pop('output_config')
            body = self._send(CLAUDE_URL, headers, payload, left)
        try:
            if body.get('stop_reason') == 'refusal':
                raise GatewayFailure('Provider refused')
            text = ''.join(block['text'] for block in body['content'] if block.get('type') == 'text')
        except (AttributeError, KeyError, TypeError) as exc:
            raise GatewayFailure('Provider error: ' + type(exc).__name__) from exc
        if not text.strip():
            raise GatewayFailure('Empty model response')
        if self.json_mode:
            # Without a schema Claude has no JSON mode: drop a code fence, and let the fallback answer
            # when Claude added words around the object.
            fenced = _FENCE.match(text)
            text = fenced.group(1) if fenced else text
            try:
                json.loads(text)
            except ValueError:
                raise GatewayFailure('Non-JSON model response') from None
        usage = body.get('usage') if isinstance(body.get('usage'), dict) else {}
        _log.info('llm_primary_ok provider=anthropic model=%s input=%s cache_read=%s cache_write=%s output=%s',
                  self.claude_model, *(usage.get(k, 0) for k in (
                      'input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens', 'output_tokens')))
        return ModelResult(text, 'anthropic', str(body.get('model') or self.claude_model))

    def _generate_fallback(self, system, user, started):
        if self.patient:
            return self._generate_until_answered(system, user, started)
        try:
            result = self._generate_once(system, user, self.timeout)
            retried = False
        except GatewayTimeout:
            left = self.budget - (time.monotonic() - started)
            if left < RETRY_FLOOR_S:
                raise
            # The router has put the provider that timed out on cooldown, so this call goes to another one.
            result = self._generate_once(system, user, min(left, RETRY_CAP_S))
            retried = True
        return ModelResult(result.text, result.provider, result.model,
                           int((time.monotonic() - started) * 1000), retried, 2 if retried else 1)

    def _time_left(self, started):
        """Seconds this generate() may still use: its own ceiling and the turn's deadline, whichever is sooner."""
        now = time.monotonic()
        limits = []
        if self.ceiling:
            limits.append(self.ceiling - (now - started))
        deadline = _DEADLINE.get()
        if deadline is not None:
            limits.append(deadline - now)
        return min(limits) if limits else None

    def _generate_until_answered(self, system, user, started):
        attempts, wait = 0, BACKOFF_FIRST_S
        while True:
            attempts += 1
            left = self._time_left(started)
            if left is not None and left <= 0:
                raise GatewayTimeout('Turn deadline exceeded')   # the time was spent before this call began
            per_call = self.timeout if left is None else max(1, min(self.timeout, left))
            if self.attempt_timeout:
                per_call = min(per_call, self.attempt_timeout)
            model = self.models[(attempts - 1) % len(self.models)]
            try:
                result = self._generate_once(system, user, per_call, model)
                return ModelResult(result.text, result.provider, result.model,
                                   int((time.monotonic() - started) * 1000), attempts > 1, attempts)
            except GatewayFailure as exc:
                left = self._time_left(started)
                if permanent(exc) or (left is not None and left <= wait + RETRY_FLOOR_S):
                    raise
            time.sleep(wait)
            wait = min(wait * 2, BACKOFF_CAP_S)

    def _generate_once(self, system, user, timeout, model=None):
        # Judgments must be reproducible: greedy decoding and a fixed seed where supported.
        payload = {'model': model or self.model, 'messages': [
            {'role':'system','content':system}, {'role':'user','content':user}],
            'temperature': 0 if self.temperature == 0 else self.temperature, 'max_tokens': self.max_tokens}
        if self.seed is not None and self.temperature == 0:
            payload['seed'] = self.seed
        if self.json_mode:
            payload['response_format'] = {'type': 'json_object'}
        try:
            return self._post(payload, timeout)
        except GatewayFailure as exc:
            # A provider that rejects the optional seed field gets one call without it.
            if 'seed' in payload and exc.status in (400, 422):
                payload.pop('seed')
                return self._post(payload, timeout)
            raise

    def _post(self, payload, timeout):
        body = self._send(self.url, {'Authorization': 'Bearer '+self.api_key}, payload, timeout)
        try:
            choice = body['choices'][0]['message']['content']
            if not isinstance(choice, str):
                raise GatewayFailure('Non-string model response')
            return ModelResult(choice, 'openai_compatible', str(body.get('model') or 'unknown'))
        except (KeyError, IndexError, TypeError) as exc:
            raise GatewayFailure('Provider error: '+type(exc).__name__) from exc

    def _send(self, url, headers, payload, timeout):
        data = json.dumps(payload, ensure_ascii=False).encode()
        try:
            req = urllib.request.Request(url, data=data, headers={
                **headers, 'Content-Type':'application/json'}, method='POST')
            with self.opener(req, timeout=timeout) as response:
                return json.loads(response.read(256 * 1024).decode('utf-8'))
        except (TimeoutError, socket.timeout) as exc:
            raise GatewayTimeout('Provider deadline exceeded') from exc
        except urllib.error.HTTPError as exc:
            # Never include response body, URL query, or Authorization header in errors.
            failure = GatewayFailure('Provider HTTP status: '+str(exc.code))
            failure.status = exc.code
            raise failure from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                raise GatewayTimeout('Provider deadline exceeded') from exc
            raise GatewayFailure('Provider transport error') from exc
        except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise GatewayFailure('Provider error: '+type(exc).__name__) from exc
