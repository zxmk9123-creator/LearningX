"""A coaching turn waits for the model for at most one time budget: a first call, and after a timeout one
more call within what is left (the router has put the slow provider on cooldown by then)."""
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
from runtime.gateway import (FIRST_TIMEOUT_S, TURN_BUDGET_S, GatewayTimeout, GatewayFailure,  # noqa: E402
                             OpenAICompatibleGateway)


def ok(model="m"):
    body = json.dumps({"choices": [{"message": {"content": "{}"}}], "model": model}).encode()
    cm = Mock()
    cm.__enter__ = Mock(return_value=io.BytesIO(body))
    cm.__exit__ = Mock(return_value=False)
    return cm


def slow():
    return socket.timeout("timed out")


def server_error():
    return urllib.error.HTTPError("https://example.test", 503, "down", {}, None)


def gateway(opener, **kw):
    return OpenAICompatibleGateway(base_url="https://example.test/v1", api_key="k", model="auto", opener=opener, **kw)


def timeouts(opener):
    return [call.kwargs["timeout"] for call in opener.call_args_list]


class TimeBudgetTests(unittest.TestCase):
    def test_defaults_are_45_seconds_for_the_first_call_and_75_in_all(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NIT_LLM_TIMEOUT", None)
            os.environ.pop("NIT_LLM_BUDGET", None)
            g = gateway(Mock())
        self.assertEqual((g.timeout, g.budget), (FIRST_TIMEOUT_S, TURN_BUDGET_S))
        self.assertEqual((FIRST_TIMEOUT_S, TURN_BUDGET_S), (45, 75))

    def test_the_time_limits_can_be_set_by_environment(self):
        with patch.dict(os.environ, {"NIT_LLM_TIMEOUT": "20", "NIT_LLM_BUDGET": "50"}):
            g = gateway(Mock())
        self.assertEqual((g.timeout, g.budget), (20, 50))
        with patch.dict(os.environ, {"NIT_LLM_TIMEOUT": "soon", "NIT_LLM_BUDGET": ""}):
            g = gateway(Mock())
        self.assertEqual((g.timeout, g.budget), (FIRST_TIMEOUT_S, TURN_BUDGET_S))

    def test_a_timeout_gets_one_more_call_and_the_answer_is_kept(self):
        opener = Mock(side_effect=[slow(), ok("served-by-another")])
        result = gateway(opener).generate("s", "u")
        self.assertEqual(result.model, "served-by-another")
        self.assertTrue(result.timeout_retried)
        first, second = timeouts(opener)
        self.assertEqual(first, FIRST_TIMEOUT_S)
        self.assertLessEqual(second, 30)         # the second call never gets the whole remainder
        self.assertGreaterEqual(second, 8)

    def test_an_answer_on_the_first_call_is_not_retried(self):
        opener = Mock(return_value=ok())
        result = gateway(opener).generate("s", "u")
        self.assertFalse(result.timeout_retried)
        self.assertEqual(opener.call_count, 1)
        self.assertGreaterEqual(result.elapsed_ms, 0)

    def test_two_timeouts_end_the_turn_with_a_timeout(self):
        opener = Mock(side_effect=[slow(), slow(), ok()])
        with self.assertRaises(GatewayTimeout):
            gateway(opener).generate("s", "u")
        self.assertEqual(opener.call_count, 2)    # never a third call

    def test_a_long_job_is_never_called_again_after_a_timeout(self):
        opener = Mock(side_effect=[slow(), ok()])
        with self.assertRaises(GatewayTimeout):
            gateway(opener, budget=0).generate("s", "u")
        self.assertEqual(opener.call_count, 1)

    def test_too_little_time_left_means_no_second_call(self):
        opener = Mock(side_effect=[slow(), ok()])
        with self.assertRaises(GatewayTimeout):
            gateway(opener, budget=5).generate("s", "u")
        self.assertEqual(opener.call_count, 1)

    def test_the_second_call_never_runs_past_the_budget(self):
        opener = Mock(side_effect=[slow(), ok()])
        gateway(opener, timeout=45, budget=60).generate("s", "u")
        self.assertLessEqual(timeouts(opener)[1], 60)

    def test_other_failures_are_not_called_again_here(self):
        opener = Mock(side_effect=[server_error(), ok()])
        with self.assertRaises(GatewayFailure) as caught:
            gateway(opener).generate("s", "u")
        self.assertNotIsInstance(caught.exception, GatewayTimeout)
        self.assertEqual(opener.call_count, 1)    # the router in front already tried its other providers

    def test_the_seed_retry_still_works_inside_the_budget(self):
        rejected = urllib.error.HTTPError("https://example.test", 400, "bad", {}, None)
        opener = Mock(side_effect=[rejected, ok()])
        result = gateway(opener, seed=11).generate("s", "u")
        self.assertFalse(result.timeout_retried)
        self.assertNotIn("seed", json.loads(opener.call_args_list[1].args[0].data))


if __name__ == "__main__":
    unittest.main()
