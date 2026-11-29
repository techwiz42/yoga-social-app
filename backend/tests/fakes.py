import json
from types import SimpleNamespace

from social_app.claude import Claude, TransientModelError


def text_reply(text: str, input_tokens: int = 100, output_tokens: int = 50):
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens),
    )


class FakeMessages:
    """Stands in for the Anthropic messages API. Each item in `script` is a reply to return or an
    exception to raise, in order."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def create(self, *, model, system, messages, max_tokens, timeout):
        self.calls.append({"model": model, "system": system, "messages": messages,
                           "max_tokens": max_tokens, "timeout": timeout})
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def make_claude(session_factory, script, *, limit=1_000_000, max_attempts=3):
    api = FakeMessages(script)
    claude = Claude(api, session_factory, model="test-model", daily_token_limit=limit,
                    max_attempts=max_attempts, sleep=lambda _seconds: None)
    return claude, api


def batch_json(*posts):
    return json.dumps({"posts": list(posts)})


def draft_post(**overrides):
    post = {
        "platforms": ["instagram"],
        "scheduled_at": "2026-12-01T17:00:00-08:00",
        "media_ids": [1],
        "caption": "Join us on the lawn this Wednesday.",
        "hashtags": ["yoga"],
        "class_date": "2026-12-02",
        "post_type": "class_reminder",
    }
    post.update(overrides)
    return post


__all__ = ["TransientModelError", "text_reply", "make_claude", "batch_json", "draft_post"]
