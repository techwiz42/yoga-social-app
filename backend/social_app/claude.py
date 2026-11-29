import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy.orm import Session, sessionmaker

from .db import utcnow
from .models import AuditEntry


class TransientModelError(Exception):
    """A failure worth retrying: connection trouble, rate limiting, or a server error."""


class BudgetExhausted(Exception):
    """The daily token budget is used up; no model call is made."""


class MessagesAPI(Protocol):
    def create(self, *, model: str, system: str, messages: list[dict[str, Any]], max_tokens: int, timeout: float) -> Any: ...


@dataclass(frozen=True)
class ModelReply:
    text: str
    input_tokens: int
    output_tokens: int


class AnthropicMessages:
    """Adapter over the Anthropic SDK that maps its transient failures to TransientModelError."""

    def __init__(self, client: Any):
        self._client = client

    def create(self, *, model, system, messages, max_tokens, timeout):
        import anthropic

        try:
            return self._client.messages.create(
                model=model, system=system, messages=messages, max_tokens=max_tokens, timeout=timeout)
        except (anthropic.APIConnectionError, anthropic.RateLimitError, anthropic.InternalServerError) as exc:
            raise TransientModelError(str(exc)) from exc


def tokens_used_since(session: Session, since: datetime) -> int:
    rows = session.query(AuditEntry).filter(AuditEntry.action == "model_call", AuditEntry.created_at >= since).all()
    return sum(int(row.detail_json.get("input_tokens", 0)) + int(row.detail_json.get("output_tokens", 0)) for row in rows)


class Claude:
    def __init__(
        self,
        api: MessagesAPI,
        session_factory: sessionmaker,
        model: str,
        daily_token_limit: int,
        *,
        timeout_seconds: float = 60.0,
        max_attempts: int = 3,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if not model:
            raise ValueError("a model name is required; set it in configuration")
        self._api = api
        self._sessions = session_factory
        self._model = model
        self._daily_limit = daily_token_limit
        self._timeout = timeout_seconds
        self._max_attempts = max_attempts
        self._sleep = sleep

    def complete(self, *, prompt: str, prompt_version: str, system: str, content: list[dict[str, Any]],
                 max_tokens: int, refs: dict[str, Any]) -> ModelReply:
        self._check_budget()
        response = self._call_with_retries(system, content, max_tokens)
        text = "".join(block.text for block in response.content if getattr(block, "type", None) == "text")
        reply = ModelReply(text=text, input_tokens=response.usage.input_tokens, output_tokens=response.usage.output_tokens)
        self._audit(prompt, prompt_version, reply, refs)
        return reply

    def _check_budget(self) -> None:
        start_of_day = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        with self._sessions() as session:
            used = tokens_used_since(session, start_of_day)
        if used >= self._daily_limit:
            raise BudgetExhausted(f"daily model budget of {self._daily_limit} tokens is used up ({used} used)")

    def _call_with_retries(self, system: str, content: list[dict[str, Any]], max_tokens: int):
        for attempt in range(1, self._max_attempts + 1):
            try:
                return self._api.create(
                    model=self._model, system=system, messages=[{"role": "user", "content": content}],
                    max_tokens=max_tokens, timeout=self._timeout)
            except TransientModelError:
                if attempt == self._max_attempts:
                    raise
                self._sleep(2 ** attempt)
        raise AssertionError("unreachable")

    def _audit(self, prompt: str, prompt_version: str, reply: ModelReply, refs: dict[str, Any]) -> None:
        with self._sessions() as session:
            session.add(AuditEntry(
                actor="system", action="model_call", target=f"prompt:{prompt}",
                detail_json={
                    "model": self._model,
                    "prompt_version": prompt_version,
                    "input_tokens": reply.input_tokens,
                    "output_tokens": reply.output_tokens,
                    "refs": refs,
                },
            ))
            session.commit()
