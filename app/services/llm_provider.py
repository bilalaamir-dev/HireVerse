"""Provider-specific transport; interview prompts and rules stay in AIService."""

import asyncio
import json
import logging
from time import perf_counter
from typing import Protocol, TypeVar

import httpx
from pydantic import BaseModel

from app.core.config import Settings
from app.core.errors import AIBusyError, AIError

ModelT = TypeVar("ModelT", bound=BaseModel)
logger = logging.getLogger(__name__)


class LLMProvider(Protocol):
    async def generate(
        self, schema: type[ModelT], system: str, task: str, context: dict, *, max_tokens: int
    ) -> ModelT: ...


class OllamaProvider:
    def __init__(self, client: httpx.AsyncClient, settings: Settings):
        self.client = client
        self.settings = settings
        # Per provider instance/process. This is not a cross-worker admission limit.
        self._slots = asyncio.Semaphore(settings.llm_max_concurrent_requests)

    async def generate(
        self, schema: type[ModelT], system: str, task: str, context: dict, *, max_tokens: int
    ) -> ModelT:
        started = perf_counter()
        try:
            await asyncio.wait_for(
                self._slots.acquire(), timeout=self.settings.llm_queue_timeout_seconds
            )
        except TimeoutError as exc:
            logger.info(
                "llm_request provider=ollama task=%s outcome=busy queue_ms=%.1f",
                schema.__name__,
                (perf_counter() - started) * 1000,
            )
            raise AIBusyError() from exc
        queued_ms = (perf_counter() - started) * 1000
        outcome = "error"
        try:
            response = await self.client.post(
                self.settings.ollama_url.rstrip("/") + "/api/chat",
                json={
                    "model": self.settings.ollama_model,
                    "stream": False,
                    "format": schema.model_json_schema(),
                    "keep_alive": self.settings.ollama_keep_alive,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": task + "\n" + json.dumps(context)},
                    ],
                    "options": {"temperature": 0.2, "num_predict": max_tokens},
                },
                timeout=self.settings.ollama_timeout_seconds,
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or payload.get("done_reason") == "length":
                raise ValueError("Incomplete model output")
            result = schema.model_validate_json(payload["message"]["content"])
            outcome = "ok"
            return result
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise AIError() from exc
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        finally:
            self._slots.release()
            # Never log prompts, transcripts, provider response bodies, or credentials.
            logger.info(
                "llm_request provider=ollama task=%s outcome=%s queue_ms=%.1f total_ms=%.1f",
                schema.__name__,
                outcome,
                queued_ms,
                (perf_counter() - started) * 1000,
            )


def create_llm_provider(client: httpx.AsyncClient, settings: Settings) -> LLMProvider:
    # Settings currently accepts only Ollama. Add Gemini here when its adapter is ready.
    return OllamaProvider(client, settings)
