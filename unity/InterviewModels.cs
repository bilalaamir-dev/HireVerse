using System;

namespace Hireverse
{
    [Serializable]
    public class StartInterviewRequest
    {
        public string job_role;
        public string job_level = "junior";
        public int total_questions = 3;
        public int max_followups_per_question = 1;
    }

    [Serializable]
    public class AnswerRequest
    {
        public string question_id;
        public string answer_text;
    }

    [Serializable]
    public class InterviewQuestion
    {
        public string id;
        public string text;
        public string topic;
        public int number;
        public bool is_followup;
    }

    [Serializable]
    public class AnswerEvaluation
    {
        public int score;
        public string feedback;
        public string[] strengths;
        public string[] improvements;
        public string follow_up_question;
    }

    [Serializable]
    public class InterviewSummary
    {
        public float overall_score;
        public string feedback;
        public string[] strengths;
        public string[] improvements;
        public string hiring_recommendation;
    }

    [Serializable]
    public class InterviewTurn
    {
        public InterviewQuestion question;
        public string answer_text;
        public AnswerEvaluation evaluation;
        public string answered_at;
    }

    [Serializable]
    public class InterviewSession
    {
        public string id;
        public string job_role;
        public string job_level;
        public int total_questions;
        public int max_followups_per_question;
        public string status;
        public InterviewQuestion current_question;
        public int questions_asked;
        public int current_followups;
        public InterviewTurn[] turns;
        public InterviewSummary summary;
        public string created_at;
        public string updated_at;
    }

    [Serializable]
    public class AnswerResponse
    {
        public string interview_id;
        public string status;
        public string transcript;
        public AnswerEvaluation evaluation;
        public InterviewQuestion next_question;
    }
}
