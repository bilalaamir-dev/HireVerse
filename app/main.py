from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.interviews import router
from app.api.realtime import router as realtime_router
from app.core.config import Settings, get_settings
from app.core.errors import ServiceError
from app.repositories.interviews import SupabaseInterviewRepository
from app.services.ai_service import AIService
from app.services.audio_service import AudioService
from app.services.deepgram_service import DeepgramAudioService
from app.services.interview_service import InterviewService
from app.services.livekit_service import LiveKitService


def create_app(
    settings: Settings | None = None,
    repository=None,
    ai=None,
    audio=None,
    livekit_gateway=None,
) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        async with httpx.AsyncClient(timeout=30) as client:
            repo = (
                repository
                if repository is not None
                else SupabaseInterviewRepository(client, settings)
            )
            model = ai if ai is not None else AIService(client, settings)
            application.state.repository = repo
            application.state.interviews = InterviewService(repo, model)
            application.state.audio = (
                audio
                if audio is not None
                else (
                    DeepgramAudioService(client, settings)
                    if settings.audio_provider == "deepgram"
                    else AudioService(settings)
                )
            )
            application.state.realtime = LiveKitService(
                settings, application.state.interviews, livekit_gateway
            )
            application.state.settings = settings
            yield

    application = FastAPI(title="Hireverse VR Interview API", version="0.1.0", lifespan=lifespan)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "Authorization"],
    )

    @application.exception_handler(ServiceError)
    async def service_error_handler(request: Request, exc: ServiceError):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    @application.get("/health", tags=["health"])
    async def health():
        return {"status": "ok", "storage": "supabase"}

    @application.get("/health/ready", tags=["health"])
    async def ready(request: Request):
        await request.app.state.repository.ping()
        return {"status": "ready", "storage": "supabase"}

    application.include_router(router)
    application.include_router(realtime_router)
    static = Path(__file__).resolve().parent / "static"
    application.mount("/voice-assets", StaticFiles(directory=static), name="voice-assets")

    @application.get("/voice", include_in_schema=False)
    async def voice_demo():
        return FileResponse(static / "voice.html")

    return application


app = create_app()
