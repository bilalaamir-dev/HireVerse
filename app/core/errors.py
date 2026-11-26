class ServiceError(Exception):
    status_code = 503
    message = "An external service is unavailable."


class StorageError(ServiceError):
    message = "Supabase is unavailable. Check the project settings and database migration."


class ConfigurationError(ServiceError):
    message = "Set SUPABASE_URL and SUPABASE_SECRET_KEY in .env before starting an interview."


class InterviewNotFound(ServiceError):
    status_code = 404
    message = "Interview not found."


class InterviewConflict(ServiceError):
    status_code = 409
    message = "The interview changed. Reload it before submitting another answer."


class AIError(ServiceError):
    status_code = 502
    message = "The AI service could not produce a valid response. Check the model and try again."


class AIBusyError(ServiceError):
    message = "The AI service is busy. Wait briefly and retry after checking interview state."


class AudioError(ServiceError):
    status_code = 502
    message = "The audio service is unavailable. Check the audio dependencies and configuration."


class InvalidAudio(ServiceError):
    status_code = 422
    message = "The recording could not be decoded or contained no speech."


class InvalidTransition(ServiceError):
    status_code = 409
    message = "The interview is not in the required state for this operation."


class DeepgramConfigurationError(ServiceError):
    message = "Set DEEPGRAM_API_KEY in .env to use Deepgram speech services."


class DeepgramError(AudioError):
    message = "Deepgram is unavailable. Check the API key, model, quota, and connectivity."


class RealtimeConfigurationError(ServiceError):
    message = (
        "Set LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET, and DEEPGRAM_API_KEY "
        "in .env and install the realtime extra before starting a voice room."
    )


class RealtimeError(ServiceError):
    status_code = 502
    message = "LiveKit is unavailable. Check the server URL, credentials, and agent worker."
