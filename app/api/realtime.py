from uuid import UUID

from fastapi import APIRouter, Request, Response

from app.schemas.realtime import LiveKitConnection, RealtimeStatus

router = APIRouter(tags=["realtime voice"])


@router.get("/api/realtime/status", response_model=RealtimeStatus)
async def realtime_status(request: Request):
    return request.app.state.realtime.status()


@router.post("/api/interviews/{interview_id}/livekit-token", response_model=LiveKitConnection)
async def livekit_connection(interview_id: UUID, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await request.app.state.realtime.connect(interview_id)
