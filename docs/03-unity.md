# Chunk 3 — Unity integration

For continuous microphone audio through LiveKit and Deepgram, use the new
[real-time integration guide](04-realtime.md). This chapter describes the existing
HTTP upload/playback client and its WebGL bridge.

**Code delivered:** serializable DTOs, coroutine HTTP client, MP3 question playback,
native microphone-to-WAV recording, and a WebGL browser microphone bridge.

These are source assets to import into your Unity project. No Unity scene, avatar,
XR setup, or device build has been created or verified in this backend workspace.

## 1. Import scripts

Copy these files into `Assets/Hireverse/Scripts/`:

- `InterviewModels.cs`
- `InterviewClient.cs`
- `InterviewMicrophone.cs`
- `WavEncoder.cs`
- `InterviewDemo.cs` (optional development controls)

For WebGL, copy `HireverseMicrophone.jslib` to `Assets/Plugins/WebGL/`.
Keep the `.jslib` file out of the C# scripts folder.

The sample uses built-in `UnityWebRequest`, `JsonUtility`, and `UnityEvent` APIs,
targeting Unity 2022.3+ / Unity 6 without a third-party JSON package.

## 2. Wire a scene

1. Create an empty GameObject named `HireverseInterview`. Keep its name unique, because
   WebGL microphone callbacks use the GameObject name.
2. Add `InterviewClient`, `InterviewMicrophone`, and optionally `InterviewDemo`.
3. Add an AudioSource; disable Play On Awake. Assign it to the client's Interviewer Voice.
4. Assign the client reference on the microphone and demo components.
5. Set API Base URL using [chunk 2](02-cors.md).
6. Bind `onQuestion` to the question UI, `onFeedback` to feedback, `onTranscript` to the
   candidate transcript, `onSummaryJson` to report handling, and `onError` to visible errors.
   Use `onBusyChanged` to show a loading indicator or disable controls.

The demo exposes single-action methods suitable for Button OnClick bindings:
`StartSession`, `SubmitText`, `PlayQuestion`, `BeginRecording`, `SubmitRecording`,
`RefreshSession`, and `ShowReport`. Set its Answer Text in the Inspector or call
`SetAnswerText(string)` from an input field's change event.

## 3. Interview flow

```csharp
client.StartInterview("Backend Developer", "junior", 3);
// Wait for onQuestion / IsBusy == false.
client.PlayCurrentQuestion();
// Let playback finish, then capture the candidate.
microphone.BeginRecording();
microphone.StopAndSubmit();
// Or submit typed text:
client.SubmitAnswer("My answer...");
// After Session.status becomes "completed":
client.FetchSummary();
```

Methods initiate asynchronous coroutines; the lines above describe separate UI actions,
not calls to run consecutively in one frame. Wait for the previous request to finish.
The sample prevents overlapping HTTP requests and stops question playback when recording
begins. Keep start/text/refresh controls disabled while recording to avoid changing the
active question; the recording's captured question ID is checked before upload.

The client provides the latest question and status after an answer. Call `RefreshInterview()`
to reload complete history and counters from Supabase. Store `Session.id` in your app's
own profile/save system, then call `ResumeInterview(savedId)` after reconnecting.

On a request timeout, do not automatically resubmit: the server may already have saved
the answer. Refresh the session first. A 409 means the state/question changed; refreshing
also resolves that case.

## 4. Native recording

In the Editor and standalone players, `InterviewMicrophone` records via Unity's Microphone
API and encodes the used samples as PCM16 WAV. Recordings auto-submit at the duration
limit. The default is 120 seconds at 16 kHz; the backend also limits decoded duration and
uploaded file size. Install the backend's `audio` extra for STT and TTS.

Android/Quest uses runtime microphone permission. Ensure the generated Android manifest
includes `android.permission.RECORD_AUDIO` and Internet access. For local HTTP development,
configure the player's HTTP permission/network security setting as appropriate for your
Unity and Android versions. Prefer HTTPS beyond local development. iOS/macOS builds need
an appropriate microphone usage description and platform permission settings.

## 5. WebGL recording

Unity calls the `.jslib` bridge, which requests `getUserMedia` permission and records with
MediaRecorder. It uses a supported WebM/Opus, Ogg/Opus, or MP4 container, then forwards the
recording to C# and the same multipart FastAPI endpoint. PyAV decodes the container on
the backend. Disable/destroy cancels active recording and releases microphone tracks.

Use an HTTPS page or localhost, click a UI control to start, and grant microphone access.
Browsers vary in recording and MP3 decoding support; verify your actual target browser.
An embedded build also needs the host iframe's microphone permission/Permissions Policy.

References: [Unity browser scripting](https://docs.unity3d.com/6000.0/Documentation/Manual/webgl-interactingwithbrowserscripting.html),
[Unity Microphone](https://docs.unity3d.com/6000.0/Documentation/ScriptReference/Microphone.Start.html),
[Unity audio downloads](https://docs.unity3d.com/6000.0/Documentation/ScriptReference/Networking.UnityWebRequestMultimedia.GetAudioClip.html),
[getUserMedia](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia),
[MediaRecorder](https://developer.mozilla.org/en-US/docs/Web/API/MediaRecorder).

## 6. Live verification checklist

- Start and finish a one-question text interview; display its persisted report.
- Restart FastAPI and resume that interview by ID.
- Play a question, record an answer, and verify the saved transcript and evaluation.
- Try denying microphone access and disconnecting the API; display useful errors.
- Run on the actual headset or WebGL browser with the right base URL and CORS origin.

Avatar lip-sync/animation can listen to your AudioSource and interview events; mapping
those events to your avatar rig belongs in the Unity application.
