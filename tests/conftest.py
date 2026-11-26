import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import InterviewConflict, InterviewNotFound
from app.main import create_app
from app.repositories.interviews import StoredInterview
from app.schemas.interview import Evaluation, GeneratedQuestion, InterviewSummary


class MemoryRepository:
    """Test double only; the running application always uses Supabase."""

    configured = True

    def __init__(self):
        self.rows = {}

    async def create(self, session):
        self.rows[session.id] = StoredInterview(session.model_copy(deep=True), 0)

    async def get(self, interview_id):
        if interview_id not in self.rows:
            raise InterviewNotFound()
        row = self.rows[interview_id]
        return StoredInterview(row.session.model_copy(deep=True), row.revision)

    async def save(self, session, revision):
        if self.rows[session.id].revision != revision:
            raise InterviewConflict()
        self.rows[session.id] = StoredInterview(session.model_copy(deep=True), revision + 1)

    async def ping(self):
        pass


class FakeAI:
    def __init__(self):
        self.followup = None
        self.summaries = 0
        self.fail_question = False

    async def question(self, session):
        from app.core.errors import AIError

        if self.fail_question:
            raise AIError()
        return GeneratedQuestion(text="Explain a database index.", topic="databases")

    async def evaluate(self, session, question, answer_text):
        return Evaluation(
            score=6,
            feedback="Give a specific example.",
            strengths=["Relevant"],
            improvements=["Add detail"],
            follow_up_question=self.followup,
        )

    async def summarize(self, session):
        self.summaries += 1
        return InterviewSummary(
            overall_score=6,
            feedback="Practice examples.",
            strengths=["Relevant"],
            improvements=["Depth"],
            hiring_recommendation="promising",
        )


class FakeAudio:
    def __init__(self):
        self.calls = 0

    async def transcribe(self, data):
        self.calls += 1
        return "An index accelerates lookup at the cost of storage and writes."

    async def synthesize(self, text):
        return b"fake-mp3"


@pytest.fixture
def backend():
    repo = MemoryRepository()
    ai = FakeAI()
    audio = FakeAudio()
    settings = Settings(cors_origins=["http://localhost:8080"], max_audio_mb=1)
    with TestClient(create_app(settings, repo, ai, audio)) as client:
        yield client, repo, ai, audio
