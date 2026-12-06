"""Provider-agnostic chat/tool-call interface and OpenAI-compatible adapter."""

import asyncio
import json
from dataclasses import dataclass
from typing import Any, Protocol

import httpx


class ProviderFailure(RuntimeError):
    def __init__(self, code: str, message: str, retryable: bool = False):
        self.code, self.message, self.retryable = code, message, retryable
        super().__init__(message)


@dataclass(frozen=True)
class ProviderToolCall:
    call_id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ProviderTurn:
    text: str | None
    tool_calls: tuple[ProviderToolCall, ...]
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class LLMProvider(Protocol):
    model_identifier: str

    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ProviderTurn: ...

    async def close(self) -> None: ...


class OpenAICompatibleProvider:
    """Functional adapter for OpenAI Chat Completions compatible endpoints."""

    def __init__(self, *, base_url: str, api_key: str, model: str, temperature: float,
                 max_output_tokens: int, timeout_seconds: float, max_retries: int,
                 client: httpx.AsyncClient | None = None):
        if not api_key:
            raise ProviderFailure("provider_error", "LLM API key is not configured")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model_identifier = model
        self.temperature = temperature
        self.max_output_tokens = max_output_tokens
        self.max_retries = max_retries
        self.client = client or httpx.AsyncClient(timeout=timeout_seconds)
        self._owns_client = client is None

    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ProviderTurn:
        body: dict[str, Any] = {
            "model": self.model_identifier,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_output_tokens,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        for attempt in range(self.max_retries + 1):
            try:
                response = await self.client.post(
                    f"{self.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                    json=body,
                )
            except httpx.TimeoutException as exc:
                if attempt >= self.max_retries:
                    raise ProviderFailure("provider_timeout", "LLM provider timed out") from exc
                await asyncio.sleep(min(2 ** attempt, 8))
                continue
            except httpx.RequestError as exc:
                if attempt >= self.max_retries:
                    raise ProviderFailure("provider_error", "LLM provider request failed", True) from exc
                await asyncio.sleep(min(2 ** attempt, 8))
                continue
            if response.status_code == 429:
                if attempt >= self.max_retries:
                    raise ProviderFailure("provider_rate_limit", "LLM provider rate limit exhausted", True)
                delay = response.headers.get("Retry-After", "")
                await asyncio.sleep(min(float(delay) if delay.isdigit() else 2 ** attempt, 15))
                continue
            if response.status_code >= 500 and attempt < self.max_retries:
                await asyncio.sleep(min(2 ** attempt, 8))
                continue
            if response.is_error:
                raise ProviderFailure("provider_error", f"LLM provider returned HTTP {response.status_code}")
            try:
                data = response.json()
                choice = data["choices"][0]["message"]
                calls = tuple(
                    ProviderToolCall(
                        call_id=item["id"],
                        name=item["function"]["name"],
                        arguments=json.loads(item["function"]["arguments"]),
                    )
                    for item in choice.get("tool_calls", [])
                )
                usage = data.get("usage", {})
                return ProviderTurn(
                    text=choice.get("content"),
                    tool_calls=calls,
                    prompt_tokens=usage.get("prompt_tokens"),
                    completion_tokens=usage.get("completion_tokens"),
                )
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise ProviderFailure("invalid_model_response", "LLM provider returned malformed chat data") from exc
        raise ProviderFailure("provider_error", "LLM provider retries exhausted", True)

    async def close(self) -> None:
        if self._owns_client:
            await self.client.aclose()


def provider_from_settings(settings) -> OpenAICompatibleProvider:
    secret = settings.agent_llm_api_key
    return OpenAICompatibleProvider(
        base_url=settings.agent_llm_base_url,
        api_key=secret.get_secret_value() if secret else "",
        model=settings.agent_llm_model,
        temperature=settings.agent_llm_temperature,
        max_output_tokens=settings.agent_llm_max_output_tokens,
        timeout_seconds=settings.agent_llm_timeout_seconds,
        max_retries=settings.agent_llm_max_retries,
    )
