# Hireverse VR interview backend

Fresh FastAPI backend based on the supplied project context. Work is organized into three
chunks so you can configure and review each one independently:

1. [Supabase storage and backend setup](docs/01-supabase.md)
2. [CORS and device connectivity](docs/02-cors.md)
3. [Unity interview and voice integration](docs/03-unity.md)
4. [LiveKit rooms and Deepgram real-time voice](docs/04-realtime.md)

The interview flow uses local Ollama (`qwen2.5:3b`), optional local faster-whisper STT,
and optional online Edge TTS. Supabase stores complete interview state, including Q&A,
evaluations, the next question, and the final report. There is no in-memory storage fallback.
The new real-time path uses LiveKit for microphone/speaker transport and a local worker
with Deepgram Nova-3 STT and Aura-2 TTS. It reuses Ollama and Supabase. Follow chunk 4
for account setup, the second worker terminal, the `/voice` browser demo and Unity assets.

## Start with chunk 1

Use Python 3.13 for the full voice backend. The code targets Python 3.11–3.14, subject to
native wheel availability on your platform. Although the text API tests also pass on this
machine's Python 3.15, the full audio installation fails there because ONNX Runtime has no
compatible distribution. Python 3.15 is therefore excluded from the project requirements.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[audio,dev]"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

If `.venv` is already set up, use it directly. This workspace also has a portable runtime
at `.tools\python313\python\python.exe`; use that executable instead of `py -3.13` when
recreating the environment here. It does not change your system Python installation.

Set the Supabase URL and backend secret key in `.env`, then run the SQL migration as
described in chunk 1. Install/start Ollama and download the model:

```powershell
ollama pull qwen2.5:3b
# In another terminal, if Ollama is not already running:
ollama serve
```

Run the API from this directory:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open Swagger at <http://127.0.0.1:8000/docs>. `/health` checks the API process;
`/health/ready` checks access to the Supabase table. The latter does not check Ollama,
Whisper model downloads, or TTS connectivity. Missing database credentials produce a
clear 503 on storage operations while the docs and liveness endpoint remain available.

For text-only development, install `-e ".[dev]"`; audio packages are imported lazily.
Whisper's first use downloads its model unless `WHISPER_MODEL` points to an existing
local model directory. Edge TTS and hosted Supabase require internet access.

## Ollama testing and request limits

`LLM_PROVIDER=ollama` is currently the only supported provider. `AIService` owns interview
prompts and validation contracts; `app/services/llm_provider.py` owns the provider transport.
Both the API and realtime worker use this factory. Gemini can be added later without changing
the Unity API contract; setting `LLM_PROVIDER=gemini` currently fails configuration validation.

The defaults in `.env.example` limit each provider instance to two in-flight model requests.
A request waiting more than `LLM_QUEUE_TIMEOUT_SECONDS=10` for a slot fails with HTTP 503.
This limit is per process: multiple API processes and LiveKit jobs can still issue requests
concurrently. It does not implement distributed locking or deduplicate answer computation.

`OLLAMA_KEEP_ALIVE=10m` requests that the model remain loaded between turns. Output budgets
are separately configurable for questions (256 tokens), evaluations (768), and reports (1536).
These are starting values for testing, not measured performance guarantees. Token-limited or
invalid JSON responses fail safely without committing a partial answer; raise the relevant
budget if representative responses are being cut off. Existing request timeouts still apply.

New main questions receive excerpts from the latest four answers and their evaluations, plus
previous-question excerpts and covered topics. Full answers remain in persisted history.
Follow-up evaluation also receives the original main question. Summary input still uses the
complete interview history; long-session context-window tuning remains future work.

The `app.services.llm_provider` logger emits INFO-level queue and total request durations,
task schema, and outcome. Enable that logger in your application's logging configuration to
collect these measurements. It does not log prompts, transcripts, model output, or secrets.
These timings cover AI calls, not the complete microphone-to-playback latency.

## API contract

| Method | Route | Request / result |
| --- | --- | --- |
| POST | `/api/interviews/start` | Role, level, question count → persisted session, first question |
| GET | `/api/interviews/{id}` | Resume saved state and retrieve history |
| POST | `/api/interviews/{id}/answer` | `question_id`, `answer_text` → evaluation and next question |
| POST | `/api/interviews/{id}/answer-audio` | Multipart `question_id`, `file` → transcript, evaluation, next question |
| GET | `/api/interviews/{id}/current-question-audio` | MP3 bytes for the active question |
| POST | `/api/interviews/tts` | `{ "text": "..." }` → MP3 bytes |
| GET | `/api/interviews/{id}/summary` | Generate once, persist, then return the saved report |
| GET | `/api/realtime/status` | Credential-presence flags, without exposing secrets |
| POST | `/api/interviews/{id}/livekit-token` | Scoped candidate token and room connection details |
| GET | `/voice` | Real-time microphone interview demo |

`total_questions` counts main questions. Each may have up to
`max_followups_per_question` additional questions (default 1, maximum 2). The final
answer returns `status: "completed"` and `next_question: null`. Reports are only available
after completion. The score in a report is the mean of the scores for all answered turns,
including follow-ups. Recommendation labels are feedback for interview practice.

`question_id` is required for both answer endpoints. This is an intentional addition to
the original context's text-answer contract and prevents duplicate submissions from
silently answering the next question. Stale or overlapping writes return 409. After a
timeout or 409, retrieve the session before deciding whether to retry an answer.

## Validation

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
node --test tests/webgl_microphone.test.cjs
```

Python tests use a test-only repository and mocked external transports. They exercise
the API lifecycle, persistence contract, failure atomicity, strict nonanswer scoring,
audio routing, and CORS without contacting paid or external services. Browser bridge
tests mock browser APIs. Live Supabase, local inference, real audio hardware, and Unity
Editor/build validation require the corresponding services and Unity project.

This is a local academic prototype. The FastAPI routes do not yet authenticate users
or enforce per-user interview ownership. Keep it on a trusted development network;
add authentication and ownership checks before a shared public deployment.

## Project layout

```text
app/
  api/interviews.py             Text/audio HTTP routes
  core/                        Environment configuration and service errors
  repositories/interviews.py   Supabase REST persistence with optimistic concurrency
  schemas/interview.py         Validated API and stored-state models
  services/                    Interview orchestration, Ollama, STT, TTS
  realtime/                    LiveKit worker and persisted interview turn controller
  static/                      Browser real-time interview demo
  main.py                      App lifecycle, CORS, health endpoints
supabase/migrations/            Database setup
unity/                         C# client, recording, WAV encoder, WebGL bridge
docs/                          Four setup chunks
tests/                         Isolated API and integration-contract tests
```
