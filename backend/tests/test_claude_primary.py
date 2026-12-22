"""Claude is asked first when ANTHROPIC_API_KEY is set; the OpenAI-compatible provider is the fallback."""
import io
import json
import os
import socket
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nit_engine"))
import runtime.gateway as gw  # noqa: E402
from runtime.gateway import GatewayFailure, OpenAICompatibleGateway  # noqa: E402

CLAUDE_KEY = "claude-test-key"
FREE_KEY = "free-test-key"
FREE = {"NIT_LLM_BASE_URL": "https://llm.test/v1", "NIT_LLM_API_KEY": FREE_KEY, "NIT_LLM_MODEL": "auto"}
BOTH = {**FREE, "ANTHROPIC_API_KEY": CLAUDE_KEY}


def response(body):
    cm = Mock()
    cm.__enter__ = Mock(return_value=io.BytesIO(json.dumps(body).encode()))
    cm.__exit__ = Mock(return_value=False)
    return cm


def claude(text="{}", **extra):
    return response({"content": [{"type": "text", "text": text}], "model": "claude-haiku-5-5",
                     "stop_reason": "end_turn", **extra})


def free(text="{}"):
    return response({"choices": [{"message": {"content": text}}], "model": "free-model"})


def http_error(code):
    return urllib.error.HTTPError("https://example.test", code, "x", {}, None)


class ClaudePrimaryTests(unittest.TestCase):
    def setUp(self):
        sleep = patch.object(gw.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def make(self, opener, env=BOTH, **kw):
        with patch.dict(os.environ, env, clear=True):
            return OpenAICompatibleGateway(opener=opener, **kw)

    def test_claude_is_asked_first_in_its_own_format(self):
        opener = Mock(return_value=claude("답"))
        result = self.make(opener, json_mode=False).generate("시스템", "질문")
        self.assertEqual((result.text, result.provider, result.attempts), ("답", "anthropic", 1))
        self.assertEqual(opener.call_count, 1)
        request = opener.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.anthropic.com/v1/messages")
        self.assertEqual(request.get_header("X-api-key"), CLAUDE_KEY)
        self.assertEqual(request.get_header("Anthropic-version"), "2026-10-21")
        self.assertEqual(json.loads(request.data), {
            "model": "claude-haiku-5-5", "max_tokens": 650,
            "system": [{"type": "text", "text": "시스템", "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": "질문"}], "thinking": {"type": "disabled"}})

    def test_every_kind_of_failure_goes_to_the_fallback(self):
        failures = [http_error(c) for c in (400, 401, 402, 403, 404, 429, 500, 529)]
        failures += [socket.timeout("slow"), urllib.error.URLError("reset"),
                     claude(stop_reason="refusal"), claude(""), claude("분류: {}"), response({"content": None}), response([])]
        for patient in (False, True):
            for failure in failures[:10] if patient else failures:
                with self.subTest(failure=repr(failure), patient=patient), \
                        self.assertLogs("uvicorn.error", "WARNING") as logs:
                    opener = Mock(side_effect=[failure, free("예비")])
                    result = self.make(opener, patient=patient).generate("s", "학생의 말")
                    self.assertEqual((result.text, result.provider, result.attempts), ("예비", "openai_compatible", 2))
                    line = "".join(logs.output)
                    for secret in (CLAUDE_KEY, FREE_KEY, "학생의 말"):
                        self.assertNotIn(secret, line)

    def test_each_key_only_goes_to_its_own_provider(self):
        opener = Mock(side_effect=[http_error(401), free()])
        with self.assertLogs("uvicorn.error", "WARNING"):
            self.make(opener).generate("s", "u")
        first, second = (c.args[0] for c in opener.call_args_list)
        self.assertNotIn(FREE_KEY, str(first.header_items()))
        self.assertEqual(second.full_url, "https://llm.test/v1/chat/completions")
        self.assertNotIn(CLAUDE_KEY, str(second.header_items()))

    def test_time_spent_on_claude_counts_against_the_ceiling(self):
        clock = [0.0]

        def slow(*a, **k):
            clock[0] += k["timeout"]
            raise socket.timeout("slow")
        opener = Mock(side_effect=slow)
        with patch.object(gw.time, "monotonic", side_effect=lambda: clock[0]), \
                self.assertLogs("uvicorn.error", "WARNING"), self.assertRaises(GatewayFailure):
            self.make(opener, env={**BOTH, "NIT_LLM_COACH_CEILING": "60"}, patient=True).generate("s", "u")
        self.assertEqual(opener.call_args_list[0].kwargs["timeout"], 15)
        self.assertLessEqual(clock[0], 60)

    def test_claude_never_outlives_the_turn_deadline(self):
        clock = [0.0]
        opener = Mock(return_value=claude())
        with patch.object(gw.time, "monotonic", side_effect=lambda: clock[0]):
            g = self.make(opener, patient=True)
            with gw.turn_deadline(5):
                g.generate("s", "u")
                self.assertEqual(opener.call_args.kwargs["timeout"], 5)
                clock[0] = 6.0
                with self.assertLogs("uvicorn.error", "WARNING"), self.assertRaises(gw.GatewayTimeout):
                    g.generate("s", "u")
        self.assertEqual(opener.call_count, 1)

    def test_a_code_fence_is_dropped_only_in_json_mode(self):
        fenced = '```json\n{"category":"definition"}\n```'
        self.assertEqual(self.make(Mock(return_value=claude(fenced))).generate("s", "u").text,
                         '{"category":"definition"}')
        self.assertEqual(self.make(Mock(return_value=claude(fenced)), json_mode=False).generate("s", "u").text, fenced)

    def test_a_model_that_always_thinks_gets_room_and_low_effort(self):
        body = response({"content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": "답"}]})
        opener = Mock(return_value=body)
        result = self.make(opener, env={**BOTH, "NIT_CLAUDE_MODEL": "claude-sonnet-5-6"}, json_mode=False, max_tokens=128).generate("s", "u")
        payload = json.loads(opener.call_args.args[0].data)
        self.assertEqual(result.text, "답")
        self.assertNotIn("thinking", payload)
        self.assertEqual((payload["output_config"], payload["max_tokens"]), ({"effort": "low"}, 128 + 2048))

    def test_nothing_the_compatible_api_would_reject_is_sent(self):
        for temperature in (0, 0.7):
            opener = Mock(return_value=claude())
            self.make(opener, temperature=temperature, seed=7).generate("s", "u")
            payload = json.loads(opener.call_args.args[0].data)
            for name in ("temperature", "top_p", "seed", "response_format"):
                self.assertNotIn(name, payload)

    def test_the_judge_and_the_suitability_check_hold_claude_to_a_schema(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from runtime import judge
        from learningx import suitability
        opener = Mock(return_value=claude('{"category":"definition"}'))
        with patch.dict(os.environ, BOTH, clear=True):
            judge.make_gateway(opener=opener).generate("s", "u")
        sent = json.loads(opener.call_args.args[0].data)["output_config"]["format"]
        self.assertEqual(sent, {"type": "json_schema", "schema": judge.CATEGORY_SCHEMA})
        self.assertEqual(set(judge.CATEGORY_SCHEMA["properties"]["category"]["enum"]), set(judge.CATEGORIES))
        self.assertEqual(suitability.MODEL_SCHEMA["properties"]["reason_codes"]["items"]["enum"],
                         list(suitability.MODEL_REASONS))

    def test_a_rejected_schema_gets_one_call_without_it(self):
        opener = Mock(side_effect=[http_error(400), claude()])
        with self.assertLogs("uvicorn.error", "WARNING"):
            result = self.make(opener, schema={"type": "object"}).generate("s", "u")
        self.assertEqual(result.provider, "anthropic")
        self.assertNotIn("output_config", json.loads(opener.call_args.args[0].data))

    def test_the_fallback_never_sees_the_schema(self):
        opener = Mock(side_effect=[http_error(529), free()])
        with self.assertLogs("uvicorn.error", "WARNING"):
            self.make(opener, schema={"type": "object"}).generate("s", "u")
        payload = json.loads(opener.call_args.args[0].data)
        self.assertEqual(payload["response_format"], {"type": "json_object"})
        self.assertNotIn("output_config", payload)

    def test_claude_in_the_compatible_settings_is_called_natively(self):
        wrong = [
            {**FREE, "NIT_LLM_BASE_URL": "https://api.anthropic.com/v1", "NIT_LLM_API_KEY": "sk-ant-x"},
            {**FREE, "NIT_LLM_API_KEY": "sk-ant-x"},      # a Claude key next to another provider's address
        ]
        for env in wrong:
            for failing in (False, True):
                with self.subTest(env=env["NIT_LLM_BASE_URL"], failing=failing):
                    opener = Mock(side_effect=[http_error(500)] if failing else [claude()])
                    with self.assertLogs("uvicorn.error", "WARNING") as logs:
                        g = self.make(opener, env=env)
                        if failing:
                            with self.assertRaises(GatewayFailure):
                                g.generate("s", "u")
                        else:
                            g.generate("s", "u")
                    self.assertEqual([c.args[0].full_url for c in opener.call_args_list], [gw.CLAUDE_URL])
                    self.assertNotIn("sk-ant-x", "".join(logs.output))
        with self.assertRaises(GatewayFailure):
            self.make(Mock(), base_url="https://api.anthropic.com/v1", api_key="k", model="m")

    def test_token_counts_are_logged_without_any_text(self):
        body = claude("답", usage={"input_tokens": 9, "cache_read_input_tokens": 1800, "output_tokens": 5})
        with self.assertLogs("uvicorn.error", "INFO") as logs:
            self.make(Mock(return_value=body), json_mode=False).generate("s", "학생의 말")
        line = "".join(logs.output)
        self.assertIn("cache_read=1800", line)
        for secret in ("학생의 말", "답", CLAUDE_KEY):
            self.assertNotIn(secret, line)

    def test_without_the_key_nothing_changes(self):
        opener = Mock(return_value=free())
        self.assertEqual(self.make(opener, env=FREE).generate("s", "u").provider, "openai_compatible")
        self.assertEqual(opener.call_count, 1)

    def test_claude_alone_works_and_reports_its_own_failure(self):
        only = {"ANTHROPIC_API_KEY": CLAUDE_KEY}
        self.assertEqual(self.make(Mock(return_value=claude("답")), env=only, json_mode=False).generate("s", "u").text, "답")
        with self.assertLogs("uvicorn.error", "WARNING"), self.assertRaises(GatewayFailure) as caught:
            self.make(Mock(side_effect=http_error(401)), env=only).generate("s", "u")
        self.assertEqual(caught.exception.status, 401)

    def test_an_explicit_provider_is_never_replaced_by_claude(self):
        opener = Mock(return_value=free())
        g = self.make(opener, base_url="https://named.test/v1", api_key="k", model="m")
        self.assertEqual(g.generate("s", "u").provider, "openai_compatible")


if __name__ == "__main__":
    unittest.main()
