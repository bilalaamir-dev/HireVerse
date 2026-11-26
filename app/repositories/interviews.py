from dataclasses import dataclass
from uuid import UUID

import httpx
from pydantic import ValidationError

from app.core.config import Settings
from app.core.errors import (
    ConfigurationError,
    InterviewConflict,
    InterviewNotFound,
    StorageError,
)
from app.schemas.interview import InterviewSession


@dataclass
class StoredInterview:
    session: InterviewSession
    revision: int


class SupabaseInterviewRepository:
    """Use Supabase's PostgREST Data API; each write is one atomic row mutation."""

    def __init__(self, client: httpx.AsyncClient, settings: Settings):
        self.client = client
        self.url = settings.supabase_url.rstrip("/") + "/rest/v1/interviews"
        self.key = settings.supabase_secret_key.get_secret_value()
        self.configured = bool(settings.supabase_url and self.key)

    async def _request(self, method: str, **kwargs) -> list[dict]:
        if not self.configured:
            raise ConfigurationError()
        headers = {"apikey": self.key, "Prefer": "return=representation"}
        # New sb_secret_ keys go in apikey only; legacy JWT service_role keys also use Bearer.
        if self.key.startswith("eyJ"):
            headers["Authorization"] = f"Bearer {self.key}"
        try:
            response = await self.client.request(method, self.url, headers=headers, **kwargs)
            response.raise_for_status()
            rows = response.json()
            if not isinstance(rows, list):
                raise ValueError("Unexpected database response")
            return rows
        except (httpx.HTTPError, ValueError) as exc:
            # Do not send response bodies or credentials to the API caller.
            raise StorageError() from exc

    @staticmethod
    def _decode(row: dict) -> StoredInterview:
        try:
            session = InterviewSession.model_validate(row["state"])
            if str(session.id) != row["id"]:
                raise ValueError("Stored interview id mismatch")
            return StoredInterview(session, int(row["revision"]))
        except (KeyError, TypeError, ValueError, ValidationError) as exc:
            raise StorageError() from exc

    async def create(self, session: InterviewSession) -> None:
        rows = await self._request(
            "POST",
            json={"id": str(session.id), "state": session.model_dump(mode="json"), "revision": 0},
        )
        if len(rows) != 1:
            raise StorageError()

    async def get(self, interview_id: UUID) -> StoredInterview:
        rows = await self._request(
            "GET", params={"id": f"eq.{interview_id}", "select": "id,state,revision", "limit": "1"}
        )
        if not rows:
            raise InterviewNotFound()
        return self._decode(rows[0])

    async def save(self, session: InterviewSession, revision: int) -> None:
        rows = await self._request(
            "PATCH",
            params={"id": f"eq.{session.id}", "revision": f"eq.{revision}"},
            json={"state": session.model_dump(mode="json"), "revision": revision + 1},
        )
        if not rows:
            raise InterviewConflict()

    async def ping(self) -> None:
        await self._request("GET", params={"select": "id", "limit": "1"})
