import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, Field, SecretStr, field_validator

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseModel):
    supabase_url: str = ""
    supabase_secret_key: SecretStr = SecretStr("")
    llm_provider: Literal["ollama"] = "ollama"
    llm_max_concurrent_requests: int = Field(default=2, ge=1, le=16)
    llm_queue_timeout_seconds: float = Field(default=10, gt=0, le=120)
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:3b"
    ollama_timeout_seconds: float = Field(default=120, gt=0)
    ollama_keep_alive: str = Field(default="10m", min_length=1, max_length=32)
    llm_question_max_tokens: int = Field(default=256, ge=64, le=4096)
    llm_evaluation_max_tokens: int = Field(default=768, ge=128, le=8192)
    llm_summary_max_tokens: int = Field(default=1536, ge=128, le=8192)
    cors_origins: list[str] = ["http://localhost:8080", "http://127.0.0.1:8080"]
    whisper_model: str = "base"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    tts_voice: str = "en-US-GuyNeural"
    audio_provider: Literal["local", "deepgram"] = "local"
    deepgram_api_key: SecretStr = SecretStr("")
    deepgram_stt_model: str = "nova-3"
    deepgram_tts_model: str = "aura-2-thalia-en"
    deepgram_language: str = "en"
    deepgram_timeout_seconds: float = Field(default=60, gt=0, le=300)
    livekit_url: str = ""
    livekit_api_key: SecretStr = SecretStr("")
    livekit_api_secret: SecretStr = SecretStr("")
    livekit_agent_name: str = "hireverse-interviewer"
    livekit_token_ttl_seconds: int = Field(default=600, ge=60, le=3600)
    realtime_endpointing_seconds: float = Field(default=1.2, ge=0.3, le=5)
    max_audio_mb: int = Field(default=10, ge=1, le=50)
    max_audio_seconds: int = Field(default=120, ge=1, le=600)

    @field_validator("livekit_url")
    @classmethod
    def websocket_url(cls, value: str) -> str:
        from urllib.parse import urlsplit

        if not value:
            return value
        parsed = urlsplit(value)
        if parsed.scheme not in {"ws", "wss"} or not parsed.hostname or parsed.username:
            raise ValueError("LIVEKIT_URL must be a ws:// or wss:// server URL")
        if parsed.query or parsed.fragment or parsed.path.strip("/"):
            raise ValueError("LIVEKIT_URL must not contain a path, query, or fragment")
        return value.rstrip("/")

    @field_validator("cors_origins")
    @classmethod
    def explicit_origins(cls, values: list[str]) -> list[str]:
        from urllib.parse import urlsplit

        for value in values:
            parsed = urlsplit(value)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.netloc
                or parsed.path
                or parsed.query
                or parsed.fragment
                or parsed.username
                or "*" in value
            ):
                raise ValueError("CORS_ORIGINS must contain explicit HTTP(S) origins without paths")
        return values


@lru_cache
def get_settings() -> Settings:
    load_dotenv(ROOT / ".env")
    fields = Settings.model_fields
    values = {name: os.environ[name.upper()] for name in fields if name.upper() in os.environ}
    if "cors_origins" in values:
        values["cors_origins"] = json.loads(values["cors_origins"])
    return Settings.model_validate(values)
