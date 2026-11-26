using System;
using System.Collections;
using System.Collections.Generic;
using System.Text;
using UnityEngine;
using UnityEngine.Events;
using UnityEngine.Networking;

namespace Hireverse
{
    public class InterviewClient : MonoBehaviour
    {
        [SerializeField] private string apiBaseUrl = "http://127.0.0.1:8000";
        [SerializeField] private AudioSource interviewerVoice;
        [SerializeField] private int requestTimeoutSeconds = 300;

        public UnityEvent<string> onQuestion = new UnityEvent<string>();
        public UnityEvent<string> onFeedback = new UnityEvent<string>();
        public UnityEvent<string> onTranscript = new UnityEvent<string>();
        public UnityEvent<string> onSummaryJson = new UnityEvent<string>();
        public UnityEvent<string> onError = new UnityEvent<string>();
        public UnityEvent<bool> onBusyChanged = new UnityEvent<bool>();

        public InterviewSession Session { get; private set; }
        public bool IsBusy { get; private set; }
        private AudioClip downloadedClip;

        public void StartInterview(string jobRole, string jobLevel = "junior", int questions = 3)
        {
            if (!BeginRequest()) return;
            var body = new StartInterviewRequest
            {
                job_role = jobRole, job_level = jobLevel, total_questions = questions
            };
            StartCoroutine(SendJson<InterviewSession>(
                JsonPost("/api/interviews/start", body), AcceptSession));
        }

        public void ResumeInterview(string interviewId)
        {
            if (string.IsNullOrWhiteSpace(interviewId))
            {
                onError.Invoke("Enter an interview ID to resume.");
                return;
            }
            if (!BeginRequest()) return;
            StartCoroutine(SendJson<InterviewSession>(UnityWebRequest.Get(
                Url("/api/interviews/" + UnityWebRequest.EscapeURL(interviewId))), AcceptSession));
        }

        public void RefreshInterview()
        {
            if (Session == null) { onError.Invoke("Start an interview first."); return; }
            ResumeInterview(Session.id);
        }

        public void SubmitAnswer(string answerText)
        {
            if (!CanAnswer()) return;
            if (string.IsNullOrWhiteSpace(answerText))
            {
                onError.Invoke("Enter an answer first.");
                return;
            }
            if (!BeginRequest()) return;
            StopVoice();
            var body = new AnswerRequest
            {
                question_id = Session.current_question.id, answer_text = answerText
            };
            StartCoroutine(SendJson<AnswerResponse>(
                JsonPost("/api/interviews/" + Session.id + "/answer", body), AcceptAnswer));
        }

        // The recording component passes the ID captured when recording STARTED.
        public void SubmitWav(byte[] wav, string recordedQuestionId)
        {
            SubmitRecording(wav, recordedQuestionId, "answer.wav", "audio/wav");
        }

        public void SubmitRecording(byte[] data, string recordedQuestionId, string filename, string mimeType)
        {
            if (!CanAnswer()) return;
            if (Session.current_question.id != recordedQuestionId)
            {
                onError.Invoke("The question changed during recording. Record a new answer.");
                return;
            }
            if (data == null || data.Length == 0)
            {
                onError.Invoke("The recording is empty.");
                return;
            }
            if (!BeginRequest()) return;
            StopVoice();
            var form = new List<IMultipartFormSection>
            {
                new MultipartFormDataSection("question_id", recordedQuestionId),
                new MultipartFormFileSection("file", data, filename, mimeType)
            };
            var request = UnityWebRequest.Post(
                Url("/api/interviews/" + Session.id + "/answer-audio"), form);
            StartCoroutine(SendJson<AnswerResponse>(request, AcceptAnswer));
        }

        public void FetchSummary()
        {
            if (Session == null || Session.status != "completed")
            {
                onError.Invoke("Complete the interview before requesting its report.");
                return;
            }
            if (!BeginRequest()) return;
            StartCoroutine(SendJson<InterviewSummary>(UnityWebRequest.Get(
                Url("/api/interviews/" + Session.id + "/summary")), report =>
                {
                    Session.summary = report;
                    onSummaryJson.Invoke(JsonUtility.ToJson(report, true));
                }));
        }

        public void PlayCurrentQuestion()
        {
            if (!CanAnswer()) return;
            if (interviewerVoice == null)
            {
                onError.Invoke("Assign an AudioSource to InterviewClient.");
                return;
            }
            if (!BeginRequest()) return;
            StartCoroutine(DownloadQuestionAudio());
        }

        private IEnumerator DownloadQuestionAudio()
        {
            using (var request = UnityWebRequestMultimedia.GetAudioClip(
                Url("/api/interviews/" + Session.id + "/current-question-audio"), AudioType.MPEG))
            {
                request.timeout = requestTimeoutSeconds;
                try
                {
                    yield return request.SendWebRequest();
                    if (request.result != UnityWebRequest.Result.Success)
                    {
                        onError.Invoke("Question audio failed: " + request.error);
                        yield break;
                    }
                    StopVoice();
                    if (downloadedClip != null) Destroy(downloadedClip);
                    downloadedClip = DownloadHandlerAudioClip.GetContent(request);
                    interviewerVoice.clip = downloadedClip;
                    interviewerVoice.Play();
                }
                finally { EndRequest(); }
            }
        }

        private IEnumerator SendJson<T>(UnityWebRequest request, Action<T> onSuccess) where T : class
        {
            using (request)
            {
                request.timeout = requestTimeoutSeconds;
                try
                {
                    yield return request.SendWebRequest();
                    if (request.result != UnityWebRequest.Result.Success)
                    {
                        string detail = request.downloadHandler != null
                            ? request.downloadHandler.text : request.error;
                        if (string.IsNullOrWhiteSpace(detail)) detail = request.error;
                        onError.Invoke("HTTP " + request.responseCode + ": " + detail +
                            "\nIf an answer timed out or returned 409, refresh before retrying.");
                        yield break;
                    }
                    T data = null;
                    try { data = JsonUtility.FromJson<T>(request.downloadHandler.text); }
                    catch (Exception exception) { onError.Invoke(exception.Message); }
                    if (data == null) onError.Invoke("The API returned invalid JSON.");
                    else onSuccess(data);
                }
                finally { EndRequest(); }
            }
        }

        private void AcceptSession(InterviewSession session)
        {
            StopVoice();
            Session = session;
            // JsonUtility may materialize JSON null object fields as empty objects.
            if (session.status == "completed") Session.current_question = null;
            if (session.summary != null && string.IsNullOrEmpty(session.summary.feedback))
                Session.summary = null;
            if (Session.current_question != null && !string.IsNullOrEmpty(Session.current_question.id))
                onQuestion.Invoke(Session.current_question.text);
        }

        private void AcceptAnswer(AnswerResponse answer)
        {
            Session.status = answer.status;
            Session.current_question = answer.status == "active" ? answer.next_question : null;
            // Fetch RefreshInterview() when the complete persisted turns/history is needed.
            onTranscript.Invoke(answer.transcript);
            onFeedback.Invoke(answer.evaluation.score + "/10: " + answer.evaluation.feedback);
            if (Session.current_question != null) onQuestion.Invoke(Session.current_question.text);
        }

        private bool CanAnswer()
        {
            if (Session != null && Session.status == "active" && Session.current_question != null)
                return true;
            onError.Invoke("There is no active interview question.");
            return false;
        }

        private bool BeginRequest()
        {
            if (IsBusy) { onError.Invoke("Wait for the current request to finish."); return false; }
            IsBusy = true;
            onBusyChanged.Invoke(true);
            return true;
        }

        private void EndRequest()
        {
            IsBusy = false;
            onBusyChanged.Invoke(false);
        }

        private string Url(string path) { return apiBaseUrl.TrimEnd('/') + path; }

        private UnityWebRequest JsonPost(string path, object body)
        {
            var request = new UnityWebRequest(Url(path), "POST");
            request.uploadHandler = new UploadHandlerRaw(Encoding.UTF8.GetBytes(JsonUtility.ToJson(body)));
            request.downloadHandler = new DownloadHandlerBuffer();
            request.SetRequestHeader("Content-Type", "application/json");
            return request;
        }

        public void StopVoice()
        {
            if (interviewerVoice != null) interviewerVoice.Stop();
        }

        private void OnDisable()
        {
            StopAllCoroutines();
            StopVoice();
            EndRequest();
        }

        private void OnDestroy()
        {
            if (downloadedClip != null) Destroy(downloadedClip);
        }
    }
}
