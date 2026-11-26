using System;

namespace Hireverse
{
    [Serializable]
    public class LiveKitConnectionDetails
    {
        public string interview_id;
        public string server_url;
        public string room_name;
        public string participant_identity;
        public string participant_token;
        public int expires_in_seconds;
    }

    [Serializable]
    public class RealtimeInterviewEvent
    {
        public string type;
        public string interview_id;
        public string question_id;
        public InterviewQuestion question;
        public AnswerEvaluation evaluation;
        public InterviewSummary summary;
        public string transcript;
        public string message;
        public bool enabled;
    }
}
