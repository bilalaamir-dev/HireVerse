// Install the LiveKit Unity SDK and add HIREVERSE_LIVEKIT to Scripting Define Symbols.
// The native LiveKit SDK supports Editor/desktop/Android/iOS; WebGL uses a separate SDK.
#if HIREVERSE_LIVEKIT && (!UNITY_WEBGL || UNITY_EDITOR)
using System;
using System.Collections.Generic;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using LiveKit;
using LiveKit.Proto;
using UnityEngine;
using UnityEngine.Events;
using UnityEngine.Networking;

namespace Hireverse
{
    public class LiveKitInterviewClient : MonoBehaviour
    {
        [SerializeField] private string apiBaseUrl = "http://127.0.0.1:8000";
        [SerializeField] private string jobRole = "Backend Developer";
        [SerializeField] private string jobLevel = "junior";
        [SerializeField, Range(1, 20)] private int totalQuestions = 3;
        public UnityEvent<string> onInterviewStarted = new UnityEvent<string>();
        public UnityEvent<string> onQuestion = new UnityEvent<string>();
        public UnityEvent<string> onTranscript = new UnityEvent<string>();
        public UnityEvent<string> onFeedback = new UnityEvent<string>();
        public UnityEvent<string> onSummaryJson = new UnityEvent<string>();
        public UnityEvent<string> onState = new UnityEvent<string>();
        public UnityEvent<string> onError = new UnityEvent<string>();
        public UnityEvent<bool> onBusyChanged = new UnityEvent<bool>();

        public string InterviewId { get; private set; }
        public bool IsBusy { get; private set; }
        private Room room;
        private CancellationTokenSource connectionCancellation;
        private MicrophoneSource microphone;
        private LocalAudioTrack microphoneTrack;
        private GameObject microphoneObject;
        private readonly Dictionary<string, AudioStream> outputs = new Dictionary<string, AudioStream>();
        private readonly Dictionary<string, GameObject> outputObjects = new Dictionary<string, GameObject>();

        public async void StartVoiceInterview() { await ConnectAsync(null); }
        public async void ResumeVoiceInterview(string interviewId) { await ConnectAsync(interviewId); }

        private async Task ConnectAsync(string interviewId)
        {
            if (IsBusy) return;
            DisconnectVoice();
            IsBusy = true;
            onBusyChanged.Invoke(true);
            var cancellation = new CancellationTokenSource();
            connectionCancellation = cancellation;
            var token = cancellation.Token;
            Room attempt = null;
            try
            {
                await RequestMicrophonePermission(token);
                if (Microphone.devices.Length == 0) throw new InvalidOperationException("No microphone found.");
                if (string.IsNullOrWhiteSpace(interviewId))
                {
                    var start = new StartInterviewRequest
                    {
                        job_role = jobRole, job_level = jobLevel, total_questions = totalQuestions
                    };
                    var interview = await PostJson<InterviewSession>("/api/interviews/start", start, token);
                    interviewId = interview.id;
                }
                if (!Guid.TryParse(interviewId, out _)) throw new ArgumentException("Invalid interview ID.");
                InterviewId = interviewId;
                onInterviewStarted.Invoke(interviewId);
                var details = await PostJson<LiveKitConnectionDetails>(
                    "/api/interviews/" + interviewId + "/livekit-token", null, token);
                token.ThrowIfCancellationRequested();
                attempt = new Room();
                room = attempt;
                attempt.TrackSubscribed += OnTrackSubscribed;
                attempt.TrackUnsubscribed += OnTrackUnsubscribed;
                attempt.DataReceived += OnDataReceived;
                attempt.Disconnected += OnDisconnected;
                var connect = attempt.Connect(details.server_url, details.participant_token, new RoomOptions());
                await connect;
                token.ThrowIfCancellationRequested();
                if (connect.IsError) throw new InvalidOperationException("LiveKit could not connect.");

                microphoneObject = new GameObject("Hireverse microphone");
                microphoneObject.transform.SetParent(transform, false);
                microphone = new MicrophoneSource(Microphone.devices[0], microphoneObject,
                    new AudioProcessingOptions
                    {
                        EchoCancellation = true, NoiseSuppression = true, AutoGainControl = true
                    });
                microphoneTrack = LocalAudioTrack.CreateAudioTrack("candidate-microphone", microphone, attempt);
                var publish = attempt.LocalParticipant.PublishTrack(microphoneTrack, new TrackPublishOptions
                {
                    Source = TrackSource.SourceMicrophone,
                    AudioEncoding = new AudioEncoding { MaxBitrate = 64000 }
                });
                await publish;
                token.ThrowIfCancellationRequested();
                if (publish.IsError) throw new InvalidOperationException("Microphone publication failed.");
                microphone.Start();
                onState.Invoke("Connected. Waiting for the interviewer.");
            }
            catch (OperationCanceledException) { }
            catch (Exception error)
            {
                if (this != null) onError.Invoke(error.Message);
                cancellation.Cancel();
            }
            finally
            {
                if (token.IsCancellationRequested)
                {
                    // A pending SDK connect cannot be cancelled on the wire. Close it after it returns.
                    if (ReferenceEquals(room, attempt)) CleanupConnection();
                    else if (attempt != null) { attempt.Disconnect(); attempt.Dispose(); }
                }
                IsBusy = false;
                if (this != null) onBusyChanged.Invoke(false);
            }
        }

        public async void RepeatQuestion()
        {
            if (room == null || !room.IsConnected) return;
            try
            {
                var publish = room.LocalParticipant.PublishData(
                    Encoding.UTF8.GetBytes("{\"type\":\"repeat_question\"}"),
                    reliable: true, topic: "hireverse.control");
                await publish;
                if (publish.IsError) onError.Invoke("Could not request the current question.");
            }
            catch (Exception error) { if (this != null) onError.Invoke(error.Message); }
        }

        private void OnDataReceived(byte[] data, Participant sender, DataPacketKind kind, string topic)
        {
            if (topic != "hireverse.events") return;
            try
            {
                var message = JsonUtility.FromJson<RealtimeInterviewEvent>(Encoding.UTF8.GetString(data));
                if (message.interview_id != InterviewId) return;
                switch (message.type)
                {
                    case "question": onQuestion.Invoke(message.question.text); break;
                    case "evaluating": onState.Invoke("Evaluating your answer..."); break;
                    case "answer_evaluated":
                        onTranscript.Invoke(message.transcript);
                        onFeedback.Invoke(message.evaluation.score + "/10: " + message.evaluation.feedback);
                        break;
                    case "listening": onState.Invoke(message.enabled ? "Listening" : "Speaking"); break;
                    case "completed":
                        microphone?.Stop();
                        onState.Invoke("Interview completed");
                        if (message.summary != null && !string.IsNullOrEmpty(message.summary.feedback))
                            onSummaryJson.Invoke(JsonUtility.ToJson(message.summary, true));
                        break;
                    case "error": onError.Invoke(message.message); break;
                }
            }
            catch (Exception error) { onError.Invoke("Invalid interview event: " + error.Message); }
        }

        private void OnTrackSubscribed(IRemoteTrack track, RemoteTrackPublication publication,
            RemoteParticipant participant)
        {
            if (!(track is RemoteAudioTrack audio) || outputs.ContainsKey(track.Sid)) return;
            var output = new GameObject("Interviewer audio " + track.Sid);
            output.transform.SetParent(transform, false);
            var source = output.AddComponent<AudioSource>();
            source.spatialBlend = 0;
            outputs[track.Sid] = new AudioStream(audio, source);
            outputObjects[track.Sid] = output;
        }

        private void OnTrackUnsubscribed(IRemoteTrack track, RemoteTrackPublication publication,
            RemoteParticipant participant)
        {
            if (outputs.TryGetValue(track.Sid, out var output)) { output.Dispose(); outputs.Remove(track.Sid); }
            if (outputObjects.TryGetValue(track.Sid, out var obj)) { Destroy(obj); outputObjects.Remove(track.Sid); }
        }

        private void OnDisconnected(Room disconnected)
        {
            CleanupConnection();
            onState.Invoke("Disconnected. Resume using the same interview ID.");
        }

        public void DisconnectVoice()
        {
            connectionCancellation?.Cancel();
            CleanupConnection();
        }

        private void CleanupConnection()
        {
            microphone?.Stop();
            microphone?.Dispose();
            microphone = null;
            microphoneTrack = null;
            if (microphoneObject != null) Destroy(microphoneObject);
            microphoneObject = null;
            foreach (var output in outputs.Values) output.Dispose();
            outputs.Clear();
            foreach (var obj in outputObjects.Values) if (obj != null) Destroy(obj);
            outputObjects.Clear();
            if (room != null)
            {
                room.TrackSubscribed -= OnTrackSubscribed;
                room.TrackUnsubscribed -= OnTrackUnsubscribed;
                room.DataReceived -= OnDataReceived;
                room.Disconnected -= OnDisconnected;
                room.Disconnect();
                room.Dispose();
                room = null;
            }
        }

        private async Task<T> PostJson<T>(string path, object body, CancellationToken token)
        {
            using (var request = new UnityWebRequest(apiBaseUrl.TrimEnd('/') + path, "POST"))
            {
                request.timeout = 300;
                request.downloadHandler = new DownloadHandlerBuffer();
                if (body != null)
                {
                    request.uploadHandler = new UploadHandlerRaw(Encoding.UTF8.GetBytes(JsonUtility.ToJson(body)));
                    request.SetRequestHeader("Content-Type", "application/json");
                }
                using (token.Register(request.Abort))
                    await AwaitOperation(request.SendWebRequest(), token);
                token.ThrowIfCancellationRequested();
                if (request.result != UnityWebRequest.Result.Success)
                    throw new InvalidOperationException("HTTP " + request.responseCode + ": " + request.error);
                return JsonUtility.FromJson<T>(request.downloadHandler.text);
            }
        }

        private static async Task AwaitOperation(AsyncOperation operation, CancellationToken token)
        {
            var completion = new TaskCompletionSource<bool>();
            Action<AsyncOperation> done = _ => completion.TrySetResult(true);
            operation.completed += done;
            try
            {
                if (operation.isDone) return;
                using (token.Register(() => completion.TrySetCanceled())) await completion.Task;
            }
            finally { operation.completed -= done; }
        }

        private static async Task RequestMicrophonePermission(CancellationToken token)
        {
#if UNITY_ANDROID && !UNITY_EDITOR
            if (UnityEngine.Android.Permission.HasUserAuthorizedPermission(
                UnityEngine.Android.Permission.Microphone)) return;
            var completion = new TaskCompletionSource<bool>();
            var callbacks = new UnityEngine.Android.PermissionCallbacks();
            callbacks.PermissionGranted += _ => completion.TrySetResult(true);
            callbacks.PermissionDenied += _ => completion.TrySetResult(false);
            callbacks.PermissionDeniedAndDontAskAgain += _ => completion.TrySetResult(false);
            UnityEngine.Android.Permission.RequestUserPermission(
                UnityEngine.Android.Permission.Microphone, callbacks);
            using (token.Register(() => completion.TrySetCanceled()))
                if (!await completion.Task) throw new InvalidOperationException("Microphone permission denied.");
#else
            if (Application.HasUserAuthorization(UserAuthorization.Microphone)) return;
            await AwaitOperation(Application.RequestUserAuthorization(UserAuthorization.Microphone), token);
            if (!Application.HasUserAuthorization(UserAuthorization.Microphone))
                throw new InvalidOperationException("Microphone permission denied.");
#endif
        }

        private void OnDisable() { DisconnectVoice(); }
        private void OnDestroy() { DisconnectVoice(); connectionCancellation?.Dispose(); }
    }
}
#endif
