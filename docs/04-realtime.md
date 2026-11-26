# Chunk 4 — LiveKit and Deepgram

The real-time flow is:

```text
Unity / browser microphone → LiveKit room → local interview worker
  → Deepgram Nova-3 streaming transcription
  → existing InterviewService → local Ollama evaluation and next question
  → Supabase saves the answer, evaluation and next question
  → Deepgram Aura-2 speech → LiveKit room → Unity / browser speaker
```

The worker runs on your PC so it can reach your local Ollama installation. LiveKit
transports audio and interview events; Deepgram transcribes and speaks. Supabase and
Ollama continue to handle storage and interview reasoning. Silence ends each answer;
the worker pauses microphone processing while evaluating and speaking the next question.
Use headphones to reduce speaker audio leaking into answers.

Spoken questions use Deepgram's 32 kbps MP3 endpoint. Each sentence is downloaded
before playback and decoded locally, so a network slowdown adds a wait before speech
rather than repeatedly interrupting audio already playing. This uses about one twelfth
of the Deepgram-to-worker bandwidth of 24 kHz PCM. Speech recognition remains streaming;
its socket tolerates up to 30 seconds without a received message before reconnecting.

## 1. Create the accounts

1. Open [Deepgram Console](https://console.deepgram.com/) and sign up or sign in.
   Select your project, open **Settings → API Keys**, and create a server API key
   with permission to use speech transcription and synthesis. Copy it into the
   `DEEPGRAM_API_KEY` field in your local `.env`. See the official
   [API key guide](https://developers.deepgram.com/docs/create-additional-api-keys).
2. Open [LiveKit Cloud](https://cloud.livekit.io/), sign up or sign in, and create a
   project named **Hireverse**. If an organization name is requested, use
   **Hireverse**. In project settings/API keys, copy the project WebSocket URL
   (`wss://…livekit.cloud`), API key, and API secret into the fields below. See
   [LiveKit Cloud setup](https://docs.livekit.io/intro/cloud/).
3. Keep your existing Supabase and Ollama settings. Fill these four fields without
   sharing their values in chat or placing the secret keys in Unity:

```dotenv
DEEPGRAM_API_KEY=your-deepgram-key
LIVEKIT_URL=wss://your-project.livekit.cloud
LIVEKIT_API_KEY=your-livekit-api-key
LIVEKIT_API_SECRET=your-livekit-api-secret
```

Defaults already provided in `.env.example`:

```dotenv
LIVEKIT_AGENT_NAME=hireverse-interviewer
DEEPGRAM_STT_MODEL=nova-3
DEEPGRAM_TTS_MODEL=aura-2-thalia-en
DEEPGRAM_LANGUAGE=en
REALTIME_ENDPOINTING_SECONDS=1.2
```

The API and worker must use the same `.env` and agent name. Restart both processes
after changing credentials. Account credentials must allow the selected models;
provider usage is subject to your account's quota and billing settings.

## 2. Install and run

Run from `C:\Users\User\OneDrive\Desktop\Hireverse` using the existing Python 3.13
environment. Dependencies are installed in this workspace; these commands also work
when reproducing the setup:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[audio,realtime,dev]"
.\.venv\Scripts\python.exe -m livekit.agents download-files
```

The second command prepares plugin assets. Ollama must be running with
`qwen2.5:3b` available, and the existing Supabase migration must be applied.

**Terminal 1 — API:**

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

**Terminal 2 — interview worker:**

```powershell
.\.venv\Scripts\python.exe -m app.realtime.worker dev
```

Leave both terminals open. Start one API process on the selected port. If Windows
rejects port 8000, use `--port 8765` and use that port in browser/Unity URLs.
The worker connects outward to LiveKit; it does not listen on the API port.

## 3. Try a browser interview first

Open <http://127.0.0.1:8000/voice>, set the role and number of questions, and click
**Start voice interview**. Allow microphone access. Use **Enable speaker** if browser
autoplay blocks sound. Wait until **Listening** before answering, then pause when
finished. **Repeat question** requests the persisted current question without
creating an answer. The page shows transcripts, scores and the saved final report.

The page stores only the interview ID in browser local storage. Save that ID to
resume an interrupted interview. Resume retrieves a fresh short-lived room token;
the worker reads the current question from Supabase. Allow an old disconnected job
to shut down before resuming. If a finished job briefly appears active, retry Resume.
The same interview should have one candidate client connected at a time.

The page loads the pinned LiveKit JavaScript client from jsDelivr. Microphone access
requires localhost or HTTPS; see [CORS/device setup](02-cors.md) for other devices.
`GET /api/realtime/status` reports whether required fields are present. It does not
validate credentials, quota, worker availability or external service connectivity.

## 4. Connect Unity (native Editor/desktop/Android/iOS)

The new component targets the official native
[LiveKit Unity SDK](https://github.com/livekit/client-sdk-unity). In Unity 2022.3+
Package Manager, choose **Add package from git URL** and use this reviewed SDK snapshot:

```text
https://github.com/livekit/client-sdk-unity.git#5fd84ee12d76fe522b32ec42636ef2e78ca66c94
```

1. Copy `unity/InterviewModels.cs`, `unity/RealtimeModels.cs`, and
   `unity/LiveKitInterviewClient.cs` into `Assets/Hireverse/Scripts/`.
2. In Player Settings → Other Settings → Scripting Define Symbols, add
   `HIREVERSE_LIVEKIT` for the target platform. Install the SDK before enabling it.
3. Add `LiveKitInterviewClient` to a GameObject. Set **API Base URL** to the PC API
   address; a headset uses your PC's LAN address, not `127.0.0.1`.
4. Connect buttons to `StartVoiceInterview()`, `RepeatQuestion()`, and
   `DisconnectVoice()`. Save `onInterviewStarted`'s ID and pass it to
   `ResumeVoiceInterview(string)` to resume.
5. Bind `onQuestion`, `onTranscript`, `onFeedback`, `onState`, `onSummaryJson` and
   `onError` to your UI. The component creates microphone and speaker objects.
6. Enable microphone permissions and platform networking according to your target's
   requirements. Disable the older `InterviewMicrophone` component for this scene
   so only this component captures and submits answers.

No provider secrets belong in the scene. The backend returns a candidate-only token
for one room, with microphone publication, audio subscription and data messages.
It expires after 600 seconds by default; established sessions can continue, while a
reconnection requests a new token.

The native SDK excludes WebGL. This component is compiled out for WebGL builds.
For Unity WebGL, keep the existing [REST/WebGL client](03-unity.md), or integrate
LiveKit's separate WebGL SDK in your Unity project. The new `/voice` page is a working
browser client, independent of Unity. This workspace contains no Unity project;
Editor compilation, scene wiring and headset testing remain project-side validation.

## 5. API and event contract

Start with the existing `POST /api/interviews/start`. Then call
`POST /api/interviews/{id}/livekit-token`. Its response includes `server_url`,
`participant_token`, `room_name`, `participant_identity`, and `expires_in_seconds`.
The API creates/reuses the room and dispatches `hireverse-interviewer` to the local
worker. Connect with the returned URL/token and publish a microphone track.

Reliable data messages on topic `hireverse.events` include `interview_id` and:

| Type | Data |
| --- | --- |
| `question` | `question` (existing question DTO) |
| `listening` | `enabled` |
| `evaluating` | Answer evaluation is in progress |
| `answer_evaluated` | `transcript`, `evaluation` |
| `completed` | Saved `summary`, or a message explaining report retry |
| `error` | User-readable `message` |

Send `{"type":"repeat_question"}` as a reliable message on topic
`hireverse.control` to hear the saved current question again. The worker accepts
control messages only from the candidate identity for that interview. Answers are
bound to the question active when the speech turn began; stale/overlapping writes
use the existing optimistic concurrency protection.

If report generation fails after the final answer was saved, retry the existing
`GET /api/interviews/{id}/summary` endpoint (or **Show saved report** on the browser page).
The final answer remains persisted. A single API process and one development worker
are the intended local setup; dispatch creation is serialized within that API process.

## Optional: Deepgram for the older HTTP audio flow

The LiveKit worker always uses Deepgram. The older upload/MP3 routes retain their
existing local audio configuration. To use Deepgram there as well, change:

```dotenv
AUDIO_PROVIDER=deepgram
```

Restart the API. `answer-audio` normalizes uploaded audio to bounded mono WAV before
sending it to Deepgram; `current-question-audio` and `/tts` return Deepgram MP3 audio.
`AUDIO_PROVIDER=local` uses faster-whisper + Edge TTS for those HTTP routes.

## Validation and troubleshooting

Automated tests use mocked providers to verify room/token restrictions, dispatch
reuse, interview persistence, duplicate/stale turn handling and audio adapter errors.
They require no paid calls. Real microphone, cloud connection and Unity builds require
the configured accounts and the target device/project.

- **503 from token route:** fill the four fields and install the realtime extra.
- **502 from token route:** check LiveKit URL/key/secret and network access.
- **Connected but no interviewer:** run the worker, check its registration output,
  and ensure `LIVEKIT_AGENT_NAME` matches in both processes.
- **Speech errors:** check Deepgram key permissions, selected models, quota and worker output.
- **Long wait after answering:** local Ollama inference is still used; confirm the
  model is loaded and available at `OLLAMA_URL`.

Official references: [agent dispatch](https://docs.livekit.io/agents/server/agent-dispatch/),
[Deepgram STT plugin](https://docs.livekit.io/agents/models/stt/plugins/deepgram/),
[Deepgram TTS plugin](https://docs.livekit.io/agents/models/tts/plugins/deepgram/).
