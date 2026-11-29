import base64
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy.orm import sessionmaker

from .claude import BudgetExhausted, tokens_used_since
from .db import utcnow
from .models import AuditEntry

TOGETHER_URL = "https://api.together.xyz/v1/chat/completions"


class TogetherError(Exception):
    pass


@dataclass(frozen=True)
class TogetherReply:
    text: str
    model: str
    input_tokens: int
    output_tokens: int


def image_part(data: bytes, mime: str) -> dict[str, Any]:
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"}}


class TogetherClient:
    """Vision and text calls to TogetherAI, the cheaper model for scanned documents. Tries the default model, then the
    fallback. Each call is audited with its model and token counts, and counts against the same daily budget."""

    def __init__(self, http: httpx.Client, api_key: str, models: list[str], session_factory: sessionmaker,
                 daily_token_limit: int, *, max_attempts: int = 3, timeout_seconds: float = 60.0,
                 sleep: Callable[[float], None] = time.sleep):
        if not api_key or not models:
            raise ValueError("TogetherAI needs an API key and at least one model")
        self._http = http
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._models = models
        self._sessions = session_factory
        self._limit = daily_token_limit
        self._max_attempts = max_attempts
        self._timeout = timeout_seconds
        self._sleep = sleep

    def complete(self, *, prompt: str, prompt_version: str, system: str, content: list[dict[str, Any]],
                 max_tokens: int, refs: dict[str, Any]) -> TogetherReply:
        start_of_day = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        with self._sessions() as session:
            used = tokens_used_since(session, start_of_day)
        if used >= self._limit:
            raise BudgetExhausted(f"daily model budget of {self._limit} tokens is used up ({used} used)")

        last_error: Exception | None = None
        for model in self._models:
            for attempt in range(1, self._max_attempts + 1):
                try:
                    reply = self._post(model, system, content, max_tokens)
                except (httpx.HTTPError, TogetherError) as exc:
                    last_error = exc
                    if attempt < self._max_attempts:
                        self._sleep(2 ** attempt)
                    continue
                self._audit(prompt, prompt_version, reply, refs)
                return reply
        raise TogetherError(f"every TogetherAI model failed; last error: {last_error}")

    def _post(self, model: str, system: str, content: list[dict[str, Any]], max_tokens: int) -> TogetherReply:
        response = self._http.post(TOGETHER_URL, headers=self._headers, timeout=self._timeout, json={
            "model": model, "max_tokens": max_tokens, "temperature": 0,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
        })
        if response.status_code == 429 or response.status_code >= 500:
            raise TogetherError(f"{model} answered {response.status_code}")
        if response.status_code >= 400:
            raise TogetherError(f"{model} refused the request ({response.status_code})")
        try:
            body = response.json()
            message = body["choices"][0]["message"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise TogetherError(f"{model} answered in an unexpected shape: {exc}") from exc
        text = message.get("content") or ""
        if not text.strip():
            raise TogetherError(f"{model} answered with no text")
        usage = body.get("usage") or {}
        return TogetherReply(text=text, model=model, input_tokens=int(usage.get("prompt_tokens", 0)),
                             output_tokens=int(usage.get("completion_tokens", 0)))

    def _audit(self, prompt: str, prompt_version: str, reply: TogetherReply, refs: dict[str, Any]) -> None:
        with self._sessions() as session:
            session.add(AuditEntry(actor="system", action="model_call", target=f"prompt:{prompt}",
                                   detail_json={"provider": "together", "model": reply.model,
                                                "prompt_version": prompt_version,
                                                "input_tokens": reply.input_tokens,
                                                "output_tokens": reply.output_tokens, "refs": refs}))
            session.commit()
