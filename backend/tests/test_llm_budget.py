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
import runtime.gateway as gw  # noqa: E402


def ok(model="m"):
    body = json.dumps({"choices": [{"message": {"content": "{}"}}], "model": model}).encode()
    cm = Mock()
    cm.__enter__ = Mock(return_value=io.BytesIO(body))
    cm.__exit__ = Mock(return_value=False)
    return cm


def slow():
    return socket.timeout("timed out")


def http_error(code):
    return urllib.error.HTTPError("https://example.test", code, "x", {}, None)


def server_error():
    return http_error(503)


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


class PatientTests(unittest.TestCase):
    """Student coaching keeps calling until an answer comes."""

    def setUp(self):
        self.sleep = patch.object(gw.time, "sleep")
        self.slept = self.sleep.start()
        self.addCleanup(self.sleep.stop)

    def test_it_calls_again_after_each_timeout_until_an_answer_comes(self):
        opener = Mock(side_effect=[slow(), slow(), slow(), slow(), ok("finally")])
        result = gateway(opener, patient=True).generate("s", "u")
        self.assertEqual((result.model, result.attempts, result.timeout_retried), ("finally", 5, True))
        self.assertEqual(opener.call_count, 5)

    def test_transient_provider_errors_are_called_again_too(self):
        opener = Mock(side_effect=[http_error(429), server_error(), urllib.error.URLError("reset"), ok()])
        result = gateway(opener, patient=True).generate("s", "u")
        self.assertEqual(result.attempts, 4)

    def test_it_waits_a_little_between_calls_and_the_wait_is_capped(self):
        opener = Mock(side_effect=[server_error()] * 6 + [ok()])
        gateway(opener, patient=True).generate("s", "u")
        self.assertEqual([c.args[0] for c in self.slept.call_args_list], [1, 2, 4, 8, 8, 8])

    def test_an_answer_on_the_first_call_does_not_wait_or_repeat(self):
        opener = Mock(return_value=ok())
        result = gateway(opener, patient=True).generate("s", "u")
        self.assertEqual((result.attempts, result.timeout_retried), (1, False))
        self.slept.assert_not_called()

    def test_a_request_that_can_never_succeed_ends_at_once(self):
        for code in (400, 401, 403, 404, 422):
            opener = Mock(side_effect=[http_error(code), ok()])
            with self.subTest(code=code), self.assertRaises(GatewayFailure):
                gateway(opener, patient=True, seed="off").generate("s", "u")
            self.assertEqual(opener.call_count, 1)

    def test_a_rejected_seed_is_still_retried_without_it(self):
        opener = Mock(side_effect=[http_error(400), ok()])
        result = gateway(opener, patient=True, seed=11).generate("s", "u")
        self.assertNotIn("seed", json.loads(opener.call_args_list[1].args[0].data))
        self.assertEqual(result.attempts, 1)      # the seed retry is inside one attempt

    def test_the_ceiling_ends_the_wait_with_the_last_failure(self):
        clock = [0.0]
        with patch.object(gw.time, "monotonic", side_effect=lambda: clock[0]):
            def slow_then_advance(*a, **k):
                clock[0] += 45
                raise slow()
            opener = Mock(side_effect=slow_then_advance)
            with patch.dict(os.environ, {"NIT_LLM_COACH_CEILING": "120"}):
                g = gateway(opener, patient=True)
            with self.assertRaises(GatewayTimeout):
                g.generate("s", "u")
        self.assertGreaterEqual(opener.call_count, 2)
        self.assertLessEqual(clock[0], 120 + 45)  # never starts a call it cannot finish before the ceiling

    def test_a_ceiling_of_zero_means_no_ceiling(self):
        opener = Mock(side_effect=[slow()] * 40 + [ok()])
        with patch.dict(os.environ, {"NIT_LLM_COACH_CEILING": "0"}):
            g = gateway(opener, patient=True)
        self.assertEqual(g.generate("s", "u").attempts, 41)

    def test_the_default_ceiling_is_one_minute_and_one_call_gets_twenty_seconds(self):
        with patch.dict(os.environ, {}, clear=False):
            for name in ("NIT_LLM_COACH_CEILING", "NIT_LLM_ATTEMPT_TIMEOUT"):
                os.environ.pop(name, None)
            g = gateway(Mock(), patient=True)
        self.assertEqual((g.ceiling, g.attempt_timeout), (60, 20))

    def test_one_call_never_waits_longer_than_its_share(self):
        opener = Mock(side_effect=[slow(), slow(), ok()])
        gateway(opener, patient=True).generate("s", "u")
        self.assertTrue(all(t <= 20 for t in timeouts(opener)), timeouts(opener))

    def test_a_failed_or_slow_call_is_repeated_with_the_next_model(self):
        opener = Mock(side_effect=[slow(), server_error(), ok("c")])
        g = gateway(opener, patient=True, fallback_models="b, c")
        result = g.generate("s", "u")
        sent = [json.loads(call.args[0].data)["model"] for call in opener.call_args_list]
        self.assertEqual(sent, ["auto", "b", "c"])
        self.assertEqual((result.attempts, result.model), (3, "c"))

    def test_the_models_go_round_and_the_primary_is_not_listed_twice(self):
        opener = Mock(side_effect=[slow(), slow(), slow(), ok()])
        g = gateway(opener, patient=True, fallback_models=["auto", "b"])
        self.assertEqual(g.models, ["auto", "b"])
        g.generate("s", "u")
        self.assertEqual([json.loads(c.args[0].data)["model"] for c in opener.call_args_list], ["auto", "b", "auto", "b"])

    def test_the_fallback_models_can_be_set_by_environment_and_default_to_none(self):
        with patch.dict(os.environ, {"NIT_LLM_FALLBACK_MODELS": "x,y"}):
            self.assertEqual(gateway(Mock(), patient=True).models, ["auto", "x", "y"])
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NIT_LLM_FALLBACK_MODELS", None)
            self.assertEqual(gateway(Mock(), patient=True).models, ["auto"])

    def test_a_turn_deadline_is_shared_and_ends_the_wait_without_a_new_call(self):
        clock = [0.0]
        with patch.object(gw.time, "monotonic", side_effect=lambda: clock[0]):
            opener = Mock(side_effect=lambda *a, **k: (clock.__setitem__(0, clock[0] + 25), ok())[1])
            g = gateway(opener, patient=True)
            with gw.turn_deadline(60):
                g.generate("s", "u")          # the judgment takes 25 s
                g.generate("s", "u")          # the reply takes 25 s
                self.assertEqual(opener.call_count, 2)
                clock[0] += 20                # 70 s in: the turn's time is spent
                with self.assertRaises(GatewayTimeout):
                    g.generate("s", "u")
                self.assertEqual(opener.call_count, 2, "no call is started after the deadline")
            self.assertIsNone(gw._DEADLINE.get())

    def test_a_turn_deadline_cuts_the_calls_short_and_an_earlier_one_wins(self):
        clock = [0.0]
        with patch.object(gw.time, "monotonic", side_effect=lambda: clock[0]):
            seen = []

            def slow_call(req, timeout):
                seen.append(timeout)
                clock[0] += timeout
                raise slow()
            g = gateway(Mock(side_effect=slow_call), patient=True)
            with gw.turn_deadline(100), gw.turn_deadline(30):
                with self.assertRaises(GatewayTimeout):
                    g.generate("s", "u")
        self.assertLessEqual(sum(seen), 30, seen)

    def test_other_callers_stay_impatient_but_judging_and_replying_ask_for_a_patient_gateway(self):
        self.assertFalse(gateway(Mock()).patient)     # e.g. the 60 s suitability lease must not be outlived
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from nit_engine.runtime import judge, reply
        env = {"NIT_LLM_BASE_URL": "https://llm.test/v1", "NIT_LLM_API_KEY": "k" * 20, "NIT_LLM_MODEL": "m"}
        with patch.dict(os.environ, env):
            for module in (judge, reply):
                with self.subTest(module=module.__name__):
                    self.assertTrue(module.make_gateway().patient)


if __name__ == "__main__":
    unittest.main()
