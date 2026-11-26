from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def start(client, **kwargs):
    response = client.post(
        "/api/interviews/start", json={"job_role": "Backend Developer", **kwargs}
    )
    assert response.status_code == 201, response.text
    return response.json()


def answer(client, session, question=None):
    question = question or session["current_question"]
    return client.post(
        f"/api/interviews/{session['id']}/answer",
        json={"question_id": question["id"], "answer_text": "An index speeds up lookup."},
    )


def test_full_interview_and_cached_summary_survive_app_restart(backend):
    client, repo, ai, audio = backend
    session = start(client, total_questions=1)
    result = answer(client, session)
    assert result.status_code == 200
    assert result.json()["status"] == "completed"
    assert result.json()["next_question"] is None
    summary_url = f"/api/interviews/{session['id']}/summary"
    assert client.get(summary_url).status_code == 200
    assert client.get(summary_url).status_code == 200
    assert ai.summaries == 1
    with TestClient(create_app(Settings(), repo, ai, audio)) as restarted:
        resumed = restarted.get(f"/api/interviews/{session['id']}").json()
        assert resumed["turns"][0]["evaluation"]["score"] == 6
        assert resumed["summary"]["overall_score"] == 6
        assert restarted.get(summary_url).status_code == 200
        assert ai.summaries == 1
    assert answer(client, session).status_code == 409


def test_followup_limit_then_advances_to_next_main_question(backend):
    client, _, ai, _ = backend
    ai.followup = "When would an index make writes slower?"
    session = start(client, total_questions=2, max_followups_per_question=1)
    first = answer(client, session).json()
    assert first["next_question"]["is_followup"] is True
    assert first["next_question"]["number"] == 1
    second = answer(client, session, first["next_question"]).json()
    assert second["next_question"]["is_followup"] is False
    assert second["next_question"]["number"] == 2
    third = answer(client, session, second["next_question"]).json()
    fourth = answer(client, session, third["next_question"]).json()
    assert fourth["status"] == "completed"
    stored = client.get(f"/api/interviews/{session['id']}").json()
    assert len(stored["turns"]) == 4


def test_repeated_old_question_is_rejected_without_duplicate_turn(backend):
    client, *_ = backend
    session = start(client, total_questions=2, max_followups_per_question=0)
    assert answer(client, session).status_code == 200
    assert answer(client, session).status_code == 409
    stored = client.get(f"/api/interviews/{session['id']}").json()
    assert len(stored["turns"]) == 1


def test_failure_generating_next_question_does_not_commit_partial_answer(backend):
    client, _, ai, _ = backend
    session = start(client, total_questions=2)
    ai.fail_question = True
    assert answer(client, session).status_code == 502
    stored = client.get(f"/api/interviews/{session['id']}").json()
    assert stored["turns"] == []
    assert stored["current_question"]["id"] == session["current_question"]["id"]


def test_summary_rejected_while_active(backend):
    client, _, ai, _ = backend
    session = start(client)
    assert client.get(f"/api/interviews/{session['id']}/summary").status_code == 409
    assert ai.summaries == 0


def test_input_validation_and_missing_session(backend):
    client, *_ = backend
    for body in [
        {"job_role": "  "},
        {"job_role": "Developer", "total_questions": 0},
        {"job_role": "Developer", "max_followups_per_question": 3},
    ]:
        assert client.post("/api/interviews/start", json=body).status_code == 422
    assert client.get(f"/api/interviews/{uuid4()}").status_code == 404
    session = start(client)
    for body in [
        {"answer_text": "an answer"},
        {"question_id": session["current_question"]["id"], "answer_text": "  "},
    ]:
        assert client.post(f"/api/interviews/{session['id']}/answer", json=body).status_code == 422


def test_audio_is_transcribed_and_saved_in_same_flow(backend):
    client, _, _, audio = backend
    session = start(client, total_questions=1)
    response = client.post(
        f"/api/interviews/{session['id']}/answer-audio",
        data={"question_id": session["current_question"]["id"]},
        files={"file": ("answer.wav", b"fake recording", "audio/wav")},
    )
    assert response.status_code == 200, response.text
    assert "index accelerates" in response.json()["transcript"]
    assert audio.calls == 1
    stored = client.get(f"/api/interviews/{session['id']}").json()
    assert stored["turns"][0]["answer_text"] == response.json()["transcript"]


def test_empty_oversize_and_stale_audio_do_not_invoke_stt(backend):
    client, _, _, audio = backend
    session = start(client)
    url = f"/api/interviews/{session['id']}/answer-audio"
    for content, question_id, status in [
        (b"", session["current_question"]["id"], 422),
        (b"x" * (1024 * 1024 + 1), session["current_question"]["id"], 413),
        (b"audio", str(uuid4()), 409),
    ]:
        response = client.post(
            url,
            data={"question_id": question_id},
            files={"file": ("answer.wav", content, "audio/wav")},
        )
        assert response.status_code == status, response.text
    assert audio.calls == 0


def test_mp3_playback_and_standalone_tts(backend):
    client, *_ = backend
    session = start(client)
    response = client.get(f"/api/interviews/{session['id']}/current-question-audio")
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/mpeg"
    assert response.headers["cache-control"] == "no-store"
    assert client.post("/api/interviews/tts", json={"text": "Welcome"}).content == b"fake-mp3"


def test_cors_allows_configured_browser_origin_and_rejects_others(backend):
    client, *_ = backend
    for origin, status in [("http://localhost:8080", 200), ("https://unknown.test", 400)]:
        response = client.options(
            "/api/interviews/start",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert response.status_code == status
        if status == 200:
            assert response.headers["access-control-allow-origin"] == origin
        else:
            assert "access-control-allow-origin" not in response.headers


def test_errors_also_have_cors_headers(backend):
    client, *_ = backend
    result = client.get(f"/api/interviews/{uuid4()}", headers={"Origin": "http://localhost:8080"})
    assert result.status_code == 404
    assert result.headers["access-control-allow-origin"] == "http://localhost:8080"


def test_missing_supabase_config_is_explicit_and_does_not_fall_back_to_memory():
    with TestClient(create_app(Settings())) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/health/ready").status_code == 503
        response = client.post("/api/interviews/start", json={"job_role": "Developer"})
        assert response.status_code == 503
        assert "SUPABASE" in response.json()["detail"]


def test_stale_revision_cannot_overwrite_a_saved_answer(backend):
    import asyncio

    from app.core.errors import InterviewConflict

    client, repo, *_ = backend
    session = start(client)
    stale = asyncio.run(repo.get(UUID(session["id"])))
    assert answer(client, session).status_code == 200
    try:
        asyncio.run(repo.save(stale.session, stale.revision))
    except InterviewConflict:
        pass
    else:
        raise AssertionError("A stale write must fail")


def test_concurrent_summary_requests_return_the_persisted_winner(backend):
    import asyncio

    client, repo, ai, _ = backend
    session = start(client, total_questions=1)
    assert answer(client, session).status_code == 200
    original_summarize = ai.summarize

    async def run():
        arrived = 0
        both_arrived = asyncio.Event()

        async def competing_summaries(interview):
            nonlocal arrived
            arrived += 1
            ordinal = arrived
            if arrived == 2:
                both_arrived.set()
            await asyncio.wait_for(both_arrived.wait(), timeout=2)
            result = await original_summarize(interview)
            result.feedback = f"Report {ordinal}"
            return result

        ai.summarize = competing_summaries
        service = client.app.state.interviews
        first, second = await asyncio.gather(
            service.summary(UUID(session["id"])), service.summary(UUID(session["id"]))
        )
        persisted = (await repo.get(UUID(session["id"]))).session.summary
        assert first == second == persisted

    asyncio.run(run())
