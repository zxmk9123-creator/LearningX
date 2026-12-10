"""Model-independent transport. No claims about provider model capabilities.

Never put secrets in logs or return provider text without schema/policy checks.
"""
import json
import os
import socket
import time
import urllib.request
import urllib.error
from dataclasses import dataclass


class GatewayFailure(Exception):
    pass


class GatewayTimeout(GatewayFailure):
    """One call ran out of time. The gateway itself makes one more call within its time budget (the router
    in front of it has by then put the slow provider on cooldown); a timeout that reaches the caller means
    the whole budget is spent, and the caller must not call again."""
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


@dataclass(frozen=True)
class ModelResult:
    text: str
    provider: str
    model: str = 'unknown'
    elapsed_ms: int = 0           # time this generate() took, both calls when it timed out once
    timeout_retried: bool = False


class OpenAICompatibleGateway:
    """FreeLLMAPI-compatible when configured to its actual OpenAI-compatible base URL.

    URL/model/key are explicit server configuration, not defaults inferred from a brand.
    """
    def __init__(self, base_url=None, api_key=None, model=None, timeout=None, opener=None,
                 max_tokens=650, json_mode=True, seed=None, budget=None):
        self.base_url = base_url or os.environ.get('NIT_LLM_BASE_URL')
        self.api_key = api_key or os.environ.get('NIT_LLM_API_KEY')
        self.model = model or os.environ.get('NIT_LLM_MODEL')
        # timeout: how long the first call may take. budget: how long generate() may take in all, a second
        # call after a timeout included (0 = never call again after a timeout). Env: NIT_LLM_TIMEOUT, NIT_LLM_BUDGET.
        self.timeout = _seconds('NIT_LLM_TIMEOUT', FIRST_TIMEOUT_S) if timeout is None else timeout
        self.budget = _seconds('NIT_LLM_BUDGET', TURN_BUDGET_S) if budget is None else budget
        self.opener = opener or urllib.request.urlopen
        self.max_tokens = int(max_tokens)
        self.json_mode = bool(json_mode)
        seed = os.environ.get('NIT_LLM_SEED', '7') if seed is None else seed
        self.seed = None if str(seed).strip().lower() in ('', 'off', 'none') else int(seed)
        if not (64 <= self.max_tokens <= 2048):
            raise GatewayFailure('max_tokens must be between 64 and 2048')
        if not (self.base_url and self.api_key and self.model):
            raise GatewayFailure('NIT_LLM_BASE_URL, NIT_LLM_API_KEY, NIT_LLM_MODEL are required')
        if not self.base_url.startswith('https://') and not os.environ.get('NIT_ALLOW_LOCAL_HTTP') == '1':
            raise GatewayFailure('HTTPS base URL required (local HTTP only with explicit development opt-in)')
        self.url = self.base_url.rstrip('/') + '/chat/completions'

    def generate(self, system, user):
        started = time.monotonic()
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
                           int((time.monotonic() - started) * 1000), retried)

    def _generate_once(self, system, user, timeout):
        # Judgments must be reproducible: greedy decoding and a fixed seed where supported.
        payload = {'model': self.model, 'messages': [
            {'role':'system','content':system}, {'role':'user','content':user}],
            'temperature': 0, 'max_tokens': self.max_tokens}
        if self.seed is not None:
            payload['seed'] = self.seed
        if self.json_mode:
            payload['response_format'] = {'type': 'json_object'}
        try:
            return self._post(payload, timeout)
        except GatewayFailure as exc:
            # A provider that rejects the optional seed field gets one call without it.
            if 'seed' in payload and str(exc) in ('Provider HTTP status: 400', 'Provider HTTP status: 422'):
                payload.pop('seed')
                return self._post(payload, timeout)
            raise

    def _post(self, payload, timeout):
        data = json.dumps(payload, ensure_ascii=False).encode()
        req = urllib.request.Request(self.url, data=data, headers={
            'Authorization':'Bearer '+self.api_key, 'Content-Type':'application/json'}, method='POST')
        try:
            with self.opener(req, timeout=timeout) as response:
                body = json.loads(response.read(256 * 1024).decode('utf-8'))
            choice = body['choices'][0]['message']['content']
            if not isinstance(choice, str):
                raise GatewayFailure('Non-string model response')
            return ModelResult(choice, 'openai_compatible', str(body.get('model') or 'unknown'))
        except (TimeoutError, socket.timeout) as exc:
            raise GatewayTimeout('Provider deadline exceeded') from exc
        except urllib.error.HTTPError as exc:
            # Never include response body, URL query, or Authorization header in errors.
            raise GatewayFailure('Provider HTTP status: '+str(exc.code)) from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                raise GatewayTimeout('Provider deadline exceeded') from exc
            raise GatewayFailure('Provider transport error') from exc
        except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise GatewayFailure('Provider error: '+type(exc).__name__) from exc
