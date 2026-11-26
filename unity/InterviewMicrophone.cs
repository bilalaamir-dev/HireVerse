using System;
using System.Collections;
using UnityEngine;

namespace Hireverse
{
    public class InterviewMicrophone : MonoBehaviour
    {
        [SerializeField] private InterviewClient client;
        [SerializeField, Range(1, 120)] private int maxSeconds = 120;
        [SerializeField] private int sampleRate = 16000;
        private AudioClip recording;
        private string device;
        private string questionId;
        private float startedAt;
        private bool requestingPermission;

#if UNITY_WEBGL && !UNITY_EDITOR
        private bool browserRecording;
        [System.Runtime.InteropServices.DllImport("__Internal")]
        private static extern void Hireverse_StartRecording(string objectName, int seconds);
        [System.Runtime.InteropServices.DllImport("__Internal")]
        private static extern void Hireverse_StopRecording();
        [System.Runtime.InteropServices.DllImport("__Internal")]
        private static extern void Hireverse_CancelRecording();

        [Serializable]
        private class BrowserRecording
        {
            public string data;
            public string mimeType;
            public string filename;
        }

        // Called by HireverseMicrophone.jslib after MediaRecorder has finalized its container.
        public void OnBrowserRecording(string json)
        {
            browserRecording = false;
            try
            {
                var result = JsonUtility.FromJson<BrowserRecording>(json);
                client.SubmitRecording(Convert.FromBase64String(result.data), questionId,
                    result.filename, result.mimeType);
            }
            catch (Exception exception) { client.onError.Invoke(exception.Message); }
        }

        public void OnBrowserRecordingError(string message)
        {
            browserRecording = false;
            client.onError.Invoke(message);
        }
#endif

        public void BeginRecording()
        {
#if UNITY_WEBGL && !UNITY_EDITOR
            if (browserRecording || client == null || client.IsBusy || client.Session == null ||
                client.Session.status != "active" || client.Session.current_question == null) return;
            questionId = client.Session.current_question.id;
            client.StopVoice();
            browserRecording = true;
            Hireverse_StartRecording(gameObject.name, maxSeconds);
#else
            if (recording != null || requestingPermission) return;
            StartCoroutine(BeginWithPermission());
#endif
        }

        private IEnumerator BeginWithPermission()
        {
#if UNITY_WEBGL && !UNITY_EDITOR
            yield break;
#else
            if (client == null || client.IsBusy || client.Session == null ||
                client.Session.status != "active" || client.Session.current_question == null)
                yield break;
            requestingPermission = true;
            try
            {
#if UNITY_ANDROID && !UNITY_EDITOR
                if (!UnityEngine.Android.Permission.HasUserAuthorizedPermission(
                    UnityEngine.Android.Permission.Microphone))
                {
                    var callbacks = new UnityEngine.Android.PermissionCallbacks();
                    bool permissionAnswered = false;
                    callbacks.PermissionGranted += _ => permissionAnswered = true;
                    callbacks.PermissionDenied += _ => permissionAnswered = true;
                    UnityEngine.Android.Permission.RequestUserPermission(
                        UnityEngine.Android.Permission.Microphone, callbacks);
                    float deadline = Time.realtimeSinceStartup + 60f;
                    while (!permissionAnswered && Time.realtimeSinceStartup < deadline) yield return null;
                    if (!UnityEngine.Android.Permission.HasUserAuthorizedPermission(
                        UnityEngine.Android.Permission.Microphone))
                    {
                        client.onError.Invoke("Microphone permission was denied.");
                        yield break;
                    }
                }
#else
                if (!Application.HasUserAuthorization(UserAuthorization.Microphone))
                    yield return Application.RequestUserAuthorization(UserAuthorization.Microphone);
                if (!Application.HasUserAuthorization(UserAuthorization.Microphone))
                {
                    client.onError.Invoke("Microphone permission was denied.");
                    yield break;
                }
#endif
                if (client.IsBusy || client.Session == null || client.Session.status != "active" ||
                    client.Session.current_question == null) yield break;
                if (Microphone.devices.Length == 0)
                {
                    client.onError.Invoke("No microphone was found.");
                    yield break;
                }
                client.StopVoice();
                questionId = client.Session.current_question.id;
                device = Microphone.devices[0];
                startedAt = Time.realtimeSinceStartup;
                recording = Microphone.Start(device, false, maxSeconds, sampleRate);
                if (recording == null) client.onError.Invoke("The microphone could not start.");
            }
            finally { requestingPermission = false; }
#endif
        }

        public void StopAndSubmit()
        {
#if UNITY_WEBGL && !UNITY_EDITOR
            if (browserRecording) Hireverse_StopRecording();
#else
            if (recording == null) return;
            int frames = Microphone.GetPosition(device);
            if (Time.realtimeSinceStartup - startedAt >= maxSeconds)
                frames = recording.samples;
            Microphone.End(device);
            try
            {
                byte[] wav = WavEncoder.Encode(recording, frames);
                client.SubmitWav(wav, questionId);
            }
            catch (Exception exception) { client.onError.Invoke(exception.Message); }
            finally
            {
                Destroy(recording);
                recording = null;
            }
#endif
        }

        private void Update()
        {
            if (recording != null && Time.realtimeSinceStartup - startedAt >= maxSeconds)
                StopAndSubmit();
        }

        private void OnDisable()
        {
            StopAllCoroutines();
            requestingPermission = false;
#if UNITY_WEBGL && !UNITY_EDITOR
            Hireverse_CancelRecording();
            browserRecording = false;
#else
            if (recording != null)
            {
                Microphone.End(device);
                Destroy(recording);
                recording = null;
            }
#endif
        }
    }
}
