from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile

from app.core.errors import InvalidTransition
from app.schemas.interview import (
    AnswerRequest,
    AnswerResponse,
    InterviewSession,
    InterviewSummary,
    StartInterview,
    TTSRequest,
)

router = APIRouter(prefix="/api/interviews", tags=["interviews"])


@router.post("/start", response_model=InterviewSession, status_code=201)
async def start_interview(body: StartInterview, request: Request):
    return await request.app.state.interviews.start(body)


@router.post("/tts", response_class=Response)
async def text_to_speech(body: TTSRequest, request: Request):
    data = await request.app.state.audio.synthesize(body.text)
    return Response(data, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


@router.get("/{interview_id}", response_model=InterviewSession)
async def get_interview(interview_id: UUID, request: Request):
    return await request.app.state.interviews.get(interview_id)


@router.post("/{interview_id}/answer", response_model=AnswerResponse)
async def answer_interview(interview_id: UUID, body: AnswerRequest, request: Request):
    return await request.app.state.interviews.answer(interview_id, body)


@router.post("/{interview_id}/answer-audio", response_model=AnswerResponse)
async def answer_audio(
    interview_id: UUID,
    request: Request,
    question_id: Annotated[UUID, Form()],
    file: Annotated[UploadFile, File()],
):
    # Validate state before spending time on speech recognition.
    session = await request.app.state.interviews.get(interview_id)
    if (
        session.status != "active"
        or session.current_question is None
        or session.current_question.id != question_id
    ):
        raise InvalidTransition()
    try:
        data = await file.read(request.app.state.settings.max_audio_mb * 1024 * 1024 + 1)
    finally:
        await file.close()
    if not data:
        raise HTTPException(422, "The recording is empty.")
    if len(data) > request.app.state.settings.max_audio_mb * 1024 * 1024:
        raise HTTPException(413, "The recording exceeds MAX_AUDIO_MB.")
    transcript = await request.app.state.audio.transcribe(data)
    if len(transcript) > 20000:
        raise HTTPException(422, "The transcript exceeds 20000 characters.")
    return await request.app.state.interviews.answer(
        interview_id, AnswerRequest(question_id=question_id, answer_text=transcript)
    )


@router.get("/{interview_id}/current-question-audio", response_class=Response)
async def current_question_audio(interview_id: UUID, request: Request):
    session = await request.app.state.interviews.get(interview_id)
    if session.current_question is None:
        raise InvalidTransition()
    data = await request.app.state.audio.synthesize(session.current_question.text)
    return Response(data, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


@router.get("/{interview_id}/summary", response_model=InterviewSummary)
async def get_summary(interview_id: UUID, request: Request):
    return await request.app.state.interviews.summary(interview_id)
