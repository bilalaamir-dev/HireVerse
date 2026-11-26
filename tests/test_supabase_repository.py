import asyncio
import json
from uuid import uuid4

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import InterviewConflict, InterviewNotFound, StorageError
from app.repositories.interviews import SupabaseInterviewRepository
from app.schemas.interview import InterviewSession


def run_with_transport(handler, operation, key="sb_secret_test"):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            repo = SupabaseInterviewRepository(
                client,
                Settings(supabase_url="https://project.supabase.co", supabase_secret_key=key),
            )
            return await operation(repo)

    return asyncio.run(run())


def test_postgres_create_read_and_compare_and_swap_contract():
    session = InterviewSession(job_role="Developer")
    requests = []

    def handler(request):
        requests.append(request)
        assert request.headers["apikey"] == "sb_secret_test"
        assert "authorization" not in request.headers
        assert request.url.path == "/rest/v1/interviews"
        if request.method == "POST":
            payload = json.loads(request.content)
            assert payload["state"]["id"] == str(session.id)
            return httpx.Response(201, json=[payload])
        if request.method == "GET":
            assert request.url.params["id"] == f"eq.{session.id}"
            return httpx.Response(
                200,
                json=[
                    {
                        "id": str(session.id),
                        "state": session.model_dump(mode="json"),
                        "revision": 3,
                    }
                ],
            )
        assert request.method == "PATCH"
        assert request.url.params["revision"] == "eq.3"
        assert json.loads(request.content)["revision"] == 4
        assert request.headers["prefer"] == "return=representation"
        return httpx.Response(200, json=[])

    async def operation(repo):
        await repo.create(session)
        stored = await repo.get(session.id)
        assert stored.revision == 3
        assert stored.session.id == session.id
        with pytest.raises(InterviewConflict):
            await repo.save(stored.session, stored.revision)

    run_with_transport(handler, operation)
    assert len(requests) == 3


def test_missing_row_and_legacy_service_key():
    def handler(request):
        assert request.headers["Authorization"] == "Bearer eyJ.legacy.test"
        return httpx.Response(200, json=[])

    async def operation(repo):
        with pytest.raises(InterviewNotFound):
            await repo.get(uuid4())

    run_with_transport(handler, operation, key="eyJ.legacy.test")


@pytest.mark.parametrize("status,body", [(401, {"secret": "never expose"}), (200, {}), (200, [{}])])
def test_database_failures_and_corrupt_rows_become_sanitized_errors(status, body):
    async def operation(repo):
        with pytest.raises(StorageError) as failure:
            await repo.get(uuid4())
        assert "secret" not in str(failure.value)

    run_with_transport(lambda request: httpx.Response(status, json=body), operation)
