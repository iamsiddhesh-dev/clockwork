"""What each provider's answer is taken to mean.

The bodies and headers are copied from real replies (2026-12-22), shortened.
"""

import json
import time
import unittest

import httpx

from clockwork.llm import client
from clockwork.llm.client import NO_SIGNATURE, send
from clockwork.llm.errors import ProviderError
from clockwork.llm.providers import Budget, Candidate
from clockwork.retry import is_tool_use_failure

GROQ = Candidate("groq", "groq/openai/gpt-oss-20b", (0, 0), Budget("g"))
GEMINI = Candidate("gemini", "gemini/gemini-3.1-flash-lite", (0, 0), Budget("m"))
OPENROUTER = Candidate("openrouter", "openrouter/z-ai/glm-5.3:free", (0, 0), Budget("o"))

HELLO = [{"role": "user", "content": "hello"}]
OK = {
    "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 127, "completion_tokens": 47, "total_tokens": 174},
}
GROQ_HEADERS = {
    "x-ratelimit-limit-requests": "100",
    "x-ratelimit-remaining-requests": "73",
    "x-ratelimit-limit-tokens": "8000",
    "x-ratelimit-remaining-tokens": "7529",
}


def gemini_quota(quota_id: str, value: str) -> list:
    return [{"error": {
        "code": 429,
        "message": "You exceeded your current quota.",
        "status": "RESOURCE_EXHAUSTED",
        "details": [
            {"@type": "type.googleapis.com/google.rpc.QuotaFailure",
             "violations": [{"quotaId": quota_id, "quotaValue": value}]},
            {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "38s"},
        ],
    }}]


class ClientTest(unittest.TestCase):
    def send(self, candidate, answer, messages=HELLO, **kw):
        def handler(request):
            self.request = request
            if isinstance(answer, Exception):
                raise answer
            return answer

        with httpx.Client(transport=httpx.MockTransport(handler)) as http:
            return send(candidate, messages, http=http, **kw)

    def refused(self, candidate, status, body, headers=None) -> ProviderError:
        with self.assertRaises(ProviderError) as caught:
            self.send(candidate, httpx.Response(status, json=body, headers=headers))
        return caught.exception


class TestReply(ClientTest):
    def test_a_reply_with_what_it_cost_and_what_is_left(self):
        reply = self.send(GROQ, httpx.Response(200, json=OK, headers=GROQ_HEADERS))
        self.assertEqual((reply.text, reply.input_tokens, reply.output_tokens), ("ok", 127, 47))
        self.assertEqual(reply.observed, {
            "requests_day": {"capacity": 100, "remaining": 73},
            "tokens_minute": {"capacity": 8000, "remaining": 7529},
        })
        self.assertEqual(self.request.headers["authorization"], "Bearer test-groq-key")
        self.assertEqual(json.loads(self.request.content)["model"], "openai/gpt-oss-20b")

    def test_a_page_that_is_not_a_reply_is_an_outage(self):
        for body in (b"<html>bad gateway</html>", b"{}", b"[]", b'{"choices": []}'):
            with self.subTest(body), self.assertRaises(ProviderError) as caught:
                self.send(GROQ, httpx.Response(200, content=body))
            self.assertEqual(caught.exception.kind, "down")

    def test_a_reply_that_never_ends_is_cut_off(self):
        def drip():
            while True:
                time.sleep(0.01)
                yield b" "

        started = time.monotonic()
        with self.assertRaises(ProviderError) as caught:
            self.send(GROQ, httpx.Response(200, content=drip()), timeout=0.1)
        self.assertEqual(caught.exception.kind, "timeout")
        self.assertLess(time.monotonic() - started, 5)


class TestRefusals(ClientTest):
    def test_groq_says_which_limit_and_how_much_is_used(self):
        exc = self.refused(GROQ, 429, {"error": {
            "message": "Rate limit reached for model `openai/gpt-oss-20b` in organization `org` service "
            "tier `on_demand` on tokens per day (TPD): Limit 200000, Used 199500, Requested 900. "
            "Please try again in 2m52s.",
            "type": "tokens", "code": "rate_limit_exceeded",
        }}, GROQ_HEADERS | {"retry-after": "173"})
        self.assertEqual((exc.kind, exc.retry_after), ("limited", 173))
        self.assertEqual(exc.observed["tokens_day"], {"capacity": 200000, "remaining": 500})
        self.assertEqual(exc.observed["requests_day"]["remaining"], 73)

    def test_groq_calls_an_oversized_request_a_rate_limit(self):
        """With a Retry-After, though no wait would ever make it fit."""
        exc = self.refused(GROQ, 413, {"error": {
            "message": "Request too large ... on tokens per minute (TPM): Limit 8000, Requested 9092",
            "type": "tokens", "code": "rate_limit_exceeded",
        }}, GROQ_HEADERS | {"retry-after": "44"})
        self.assertEqual((exc.kind, exc.retry_after), ("too_large", 0))

    def test_gemini_names_the_quota_in_the_body(self):
        exc = self.refused(
            GEMINI, 429, gemini_quota("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "15")
        )
        self.assertEqual((exc.kind, exc.retry_after), ("limited", 38))
        self.assertEqual(exc.observed, {"requests_minute": {"capacity": 15, "remaining": 0}})
        for quota, metric in (
            ("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "requests_day"),
            ("GenerateContentInputTokensPerModelPerMinute-FreeTier", "tokens_minute"),
        ):
            exc = self.refused(GEMINI, 429, gemini_quota(quota, "500"))
            self.assertEqual(exc.observed, {metric: {"capacity": 500, "remaining": 0}})

    def test_openrouter_waits(self):
        exc = self.refused(OPENROUTER, 429, {"error": {"code": 429}}, {"retry-after": "5"})
        self.assertEqual(exc.retry_after, 5)
        reset = str(int((time.time() + 3600) * 1000))
        exc = self.refused(OPENROUTER, 429, {"error": {"code": 429}}, {"x-ratelimit-reset": reset})
        self.assertAlmostEqual(exc.retry_after, 3600, delta=5)
        exc = self.refused(OPENROUTER, 429, {"error": {"code": 429}}, {"x-ratelimit-reset": "12"})
        self.assertEqual(exc.retry_after, client.DEFAULT_WAIT_SECONDS)

    def test_openrouter_fails_with_a_200(self):
        exc = self.refused(OPENROUTER, 200, {"error": {"code": 429, "message": "slow down"}})
        self.assertEqual(exc.kind, "limited")
        exc = self.refused(OPENROUTER, 200, {"error": {"code": "server_error", "message": "x"}})
        self.assertEqual(exc.kind, "down")

    def test_every_other_status(self):
        for status, kind in ((401, "unusable"), (402, "unusable"), (404, "unusable"), (408, "down"),
                             (500, "down"), (503, "down"), (400, "rejected"), (422, "rejected")):
            with self.subTest(status):
                self.assertEqual(self.refused(GROQ, status, {"error": {"message": "x"}}).kind, kind)

    def test_gemini_answers_a_bad_key_with_a_400(self):
        exc = self.refused(GEMINI, 400, [{"error": {"code": 400, "message": "Please pass a valid API key"}}])
        self.assertEqual(exc.kind, "unusable")

    def test_a_bad_tool_call_is_still_recognised(self):
        exc = self.refused(GROQ, 400, {"error": {"message": "m" * 2000, "code": "tool_use_failed"}})
        self.assertEqual(exc.kind, "rejected")
        self.assertTrue(is_tool_use_failure(exc))

    def test_a_dead_line_and_a_silence(self):
        for error, kind in ((httpx.ConnectError("refused"), "down"), (httpx.ReadTimeout("slow"), "timeout")):
            with self.assertRaises(ProviderError) as caught:
                self.send(GROQ, error)
            self.assertEqual(caught.exception.kind, kind)


class TestSignatures(ClientTest):
    """A tool call moves between providers with the transcript."""

    def calls_sent(self, candidate, *calls):
        messages = [*HELLO, {"role": "assistant", "tool_calls": list(calls)}]
        self.send(candidate, httpx.Response(200, json=OK), messages)
        self.assertEqual(messages[1]["tool_calls"], list(calls), "the caller's copy was changed")
        return json.loads(self.request.content)["messages"][1]["tool_calls"]

    def test_gemini_gets_its_own_signature_back(self):
        signed = {"id": "1", "extra_content": {"google": {"thought_signature": "abc"}}}
        self.assertEqual(self.calls_sent(GEMINI, signed, {"id": "2"}), [signed, {"id": "2"}])

    def test_gemini_is_told_when_there_is_none(self):
        first, second = self.calls_sent(GEMINI, {"id": "1"}, {"id": "2"})
        self.assertEqual(first["extra_content"]["google"]["thought_signature"], NO_SIGNATURE)
        self.assertNotIn("extra_content", second)

    def test_the_others_never_see_one(self):
        signed = {"id": "1", "extra_content": {"google": {"thought_signature": "abc"}}}
        self.assertEqual(self.calls_sent(GROQ, signed), [{"id": "1"}])


if __name__ == "__main__":
    unittest.main()
