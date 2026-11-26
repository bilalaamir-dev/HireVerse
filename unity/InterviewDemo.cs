using UnityEngine;

namespace Hireverse
{
    public class InterviewDemo : MonoBehaviour
    {
        [SerializeField] private InterviewClient client;
        [SerializeField] private InterviewMicrophone microphone;
        [SerializeField] private string jobRole = "Backend Developer";
        [SerializeField] private string jobLevel = "junior";
        [SerializeField, Range(1, 20)] private int totalQuestions = 3;
        [SerializeField, TextArea] private string answerText;

        public void StartSession() { client.StartInterview(jobRole, jobLevel, totalQuestions); }
        public void SetAnswerText(string text) { answerText = text; }
        public void SubmitText() { client.SubmitAnswer(answerText); }
        public void PlayQuestion() { client.PlayCurrentQuestion(); }
        public void BeginRecording() { microphone.BeginRecording(); }
        public void SubmitRecording() { microphone.StopAndSubmit(); }
        public void RefreshSession() { client.RefreshInterview(); }
        public void ShowReport() { client.FetchSummary(); }
    }
}
