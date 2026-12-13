from datetime import timedelta

import pytest

from social_app.claude import AnthropicMessages, BudgetExhausted, Claude, TransientModelError, tokens_used_since
from social_app.db import utcnow
from social_app.models import AuditEntry
from tests.fakes import FakeMessages, make_claude, text_reply


def call(claude, text="hello"):
    return claude.complete(prompt="compose_text_post", prompt_version="v1", system="sys",
                           content=[{"type": "text", "text": text}], max_tokens=100, refs={"x": 1})


def test_a_successful_call_returns_its_text_and_is_audited(session_factory):
    claude, api = make_claude(session_factory, [text_reply("done", input_tokens=120, output_tokens=30)])
    reply = call(claude)
    assert reply.text == "done"
    assert api.calls[0]["model"] == "test-model"
    with session_factory() as s:
        entry = s.query(AuditEntry).one()
        assert entry.action == "model_call"
        assert entry.detail_json["prompt_version"] == "v1"
        assert entry.detail_json["input_tokens"] == 120
        assert entry.detail_json["refs"] == {"x": 1}


def test_a_model_name_is_required(session_factory):
    with pytest.raises(ValueError):
        Claude(object(), session_factory, model="", daily_token_limit=1)


def test_transient_failures_are_retried_then_succeed(session_factory):
    sleeps = []
    api = FakeMessages([TransientModelError("busy"), TransientModelError("busy"), text_reply("ok")])
    claude = Claude(api, session_factory, model="m", daily_token_limit=10_000, sleep=sleeps.append)
    assert call(claude).text == "ok"
    assert len(api.calls) == 3
    assert sleeps == [2, 4]


def test_retries_stop_after_the_maximum_and_the_error_is_raised(session_factory):
    claude, api = make_claude(session_factory, [TransientModelError("down")] * 3, max_attempts=3)
    with pytest.raises(TransientModelError):
        call(claude)
    assert len(api.calls) == 3


def test_non_transient_errors_are_not_retried(session_factory):
    claude, api = make_claude(session_factory, [ValueError("bad request")])
    with pytest.raises(ValueError):
        call(claude)
    assert len(api.calls) == 1


def test_the_daily_budget_stops_calls_before_they_are_made(session_factory):
    claude, api = make_claude(session_factory, [text_reply("a", input_tokens=600, output_tokens=400)], limit=1000)
    call(claude)
    with pytest.raises(BudgetExhausted):
        call(claude)
    assert len(api.calls) == 1


def test_usage_from_before_today_does_not_count_against_todays_budget(session_factory):
    with session_factory() as s:
        s.add(AuditEntry(actor="system", action="model_call", target="prompt:x",
                         detail_json={"input_tokens": 999_999, "output_tokens": 0},
                         created_at=utcnow() - timedelta(days=2)))
        s.commit()
    claude, _ = make_claude(session_factory, [text_reply("fine")], limit=1000)
    assert call(claude).text == "fine"


def test_tokens_used_since_sums_only_model_calls(session_factory):
    with session_factory() as s:
        s.add(AuditEntry(actor="system", action="model_call", target="p", detail_json={"input_tokens": 5, "output_tokens": 7}))
        s.add(AuditEntry(actor="system", action="publish", target="p", detail_json={"input_tokens": 500}))
        s.commit()
        assert tokens_used_since(s, utcnow() - timedelta(hours=1)) == 12


def test_the_sdk_rate_limit_error_maps_to_a_retryable_error():
    import anthropic
    import httpx

    class RaisingMessages:
        def create(self, **_kwargs):
            request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
            response = httpx.Response(429, request=request)
            raise anthropic.RateLimitError("slow down", response=response, body=None)

    class Client:
        messages = RaisingMessages()

    with pytest.raises(TransientModelError):
        AnthropicMessages(Client()).create(model="m", system="s", messages=[], max_tokens=1, timeout=1)
