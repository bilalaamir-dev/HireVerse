# Chunk 1 — Supabase storage

**Code delivered:** backend configuration, database migration, persistent repository,
text/audio interview API, and Ollama integration.

**Manual setup remaining:** create/select your Supabase project, apply the migration,
and supply your own project URL and backend secret in `.env`. No Supabase project has
been created or modified by this repository's setup.

## 1. Configure the database

In your Supabase project's SQL Editor, run
[`202611190001_create_interviews.sql`](../supabase/migrations/202611190001_create_interviews.sql)
once. Keep the Data API enabled with the `public` schema exposed.

The `interviews` table stores one row per session:

| Column | Purpose |
| --- | --- |
| `id` | UUID returned to Unity |
| `state` | Complete interview JSON, including history and report |
| `revision` | Compare-and-swap version for preventing lost updates |
| `created_at`, `updated_at` | Database timestamps |

JSON snapshots keep each answer, its evaluation, and its next question in a single atomic
write. The application updates only when the database revision still matches the version
it read. A competing writer gets 409. This also works across multiple API processes.
There are no application-local dictionaries holding the authoritative state.

RLS is enabled, access for `anon` and `authenticated` is revoked, and only `service_role`
gets the operations the backend needs. This chunk uses the backend's administrative
credential; it does not implement candidate logins or per-user ownership.

## 2. Configure environment values

Copy `.env.example` to `.env` if you have not already. Edit locally:

```dotenv
SUPABASE_URL=https://YOUR_PROJECT.supabase.co
SUPABASE_SECRET_KEY=YOUR_BACKEND_SECRET
```

Use a Supabase backend secret (`sb_secret_...`) or legacy `service_role` key, rather than
a publishable/anon key. Keep it in the backend `.env`; Unity only calls FastAPI. The
repository sends modern secrets in the `apikey` header and also sends a bearer header
for legacy JWT service keys.

Reference: [Supabase API keys](https://supabase.com/docs/guides/getting-started/api-keys)
and [Data API grants and RLS](https://supabase.com/docs/guides/api/securing-your-api).

## 3. Install and run

Follow the Python and Ollama commands in [README](../README.md). Run commands from the
project root, using the `.venv` environment you created there.

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
Invoke-RestMethod http://127.0.0.1:8000/health/ready
```

A successful readiness check returns `status: ready`. A 503 means credentials, table
access, the migration, project availability, or network connectivity needs attention.

## 4. Try one question

```powershell
$session = Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/api/interviews/start `
  -ContentType application/json `
  -Body '{"job_role":"Backend Developer","job_level":"junior","total_questions":1,"max_followups_per_question":0}'
$session.current_question

$answerBody = @{
  question_id = $session.current_question.id
  answer_text = "Replace this with your answer to the generated question."
} | ConvertTo-Json

Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/api/interviews/$($session.id)/answer" `
  -ContentType application/json -Body $answerBody

Invoke-RestMethod "http://127.0.0.1:8000/api/interviews/$($session.id)/summary"
```

Inspect the row in the Supabase Table Editor. Restart the API and retrieve the same
session with `GET /api/interviews/{id}` to verify real persistence.

Ollama's API is used with a JSON schema for structured question/evaluation/report output.
Known exact nonanswers such as “I don't know” receive 1/10 without an LLM call; the prompt
handles broader evasive or irrelevant answers. General evaluation quality still depends
on the small model. Reference: [Ollama chat API](https://docs.ollama.com/api/chat).

Proceed to [chunk 2](02-cors.md) after the live save/reload check succeeds.
