import { Room, RoomEvent } from 'https://cdn.jsdelivr.net/npm/livekit-client@2.25.0/+esm';

const element = (id) => document.getElementById(id);
const decoder = new TextDecoder();
let room = null;
let busy = false;
let generation = 0;
let configured = false;
const status = (text) => { element('status').textContent = text; };
const showError = (error) => { element('error').textContent = error.message || String(error); };

async function api(path, body, method = 'POST') {
  const options = { method, headers: {} };
  if (body !== undefined) {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${response.status}`);
  return data;
}

function controls() {
  const connected = Boolean(room?.state === 'connected');
  element('start').disabled = !configured || busy || connected;
  element('resume').disabled = !configured || busy || connected;
  element('disconnect').disabled = !room;
  element('repeat').disabled = !connected;
}

async function disconnect() {
  generation++;
  const previous = room;
  room = null;
  if (previous) await previous.disconnect();
  element('remote-audio').replaceChildren();
  busy = false;
  controls();
  status('Disconnected. You can resume using the saved interview ID.');
}

function receiveEvent(payload, participant, kind, topic) {
  if (topic !== 'hireverse.events') return;
  try {
    const message = JSON.parse(decoder.decode(payload));
    if (message.interview_id !== element('interview-id').value.trim()) return;
    switch (message.type) {
      case 'question': element('question').textContent = message.question.text; break;
      case 'evaluating': status('Evaluating your answer…'); break;
      case 'answer_evaluated':
        element('transcript').textContent = message.transcript;
        element('feedback').textContent = `${message.evaluation.score}/10: ${message.evaluation.feedback}`;
        break;
      case 'listening': status(message.enabled ? 'Listening. Speak your answer.' : 'Interviewer speaking…'); break;
      case 'completed':
        status('Interview completed and saved.');
        element('report').textContent = message.summary ? JSON.stringify(message.summary, null, 2) : message.message;
        room?.localParticipant.setMicrophoneEnabled(false).catch(showError);
        break;
      case 'error': showError(new Error(message.message)); break;
    }
  } catch (error) { showError(error); }
}

async function connect(createNew) {
  if (busy) return;
  await disconnect();
  busy = true;
  const attemptGeneration = ++generation;
  const attempt = new Room({ adaptiveStream: true, dynacast: true });
  room = attempt;
  // Unlock audio within the user's click gesture, before network requests.
  attempt.startAudio().catch(() => {});
  element('error').textContent = '';
  controls();
  try {
    status('Preparing your interview…');
    if (createNew) {
      const session = await api('/api/interviews/start', {
        job_role: element('role').value,
        job_level: element('level').value,
        total_questions: Number(element('count').value),
        max_followups_per_question: 1,
      });
      element('interview-id').value = session.id;
      element('question').textContent = session.current_question.text;
      element('transcript').textContent = '';
      element('feedback').textContent = '';
      element('report').textContent = '';
    }
    if (attemptGeneration !== generation) return;
    const id = element('interview-id').value.trim();
    if (!id) throw new Error('Enter an interview ID to resume.');
    localStorage.setItem('hireverse.interviewId', id);
    const details = await api(`/api/interviews/${encodeURIComponent(id)}/livekit-token`);
    if (attemptGeneration !== generation) return;
    attempt.on(RoomEvent.DataReceived, receiveEvent);
    attempt.on(RoomEvent.TrackSubscribed, (track) => {
      if (track.kind === 'audio') element('remote-audio').append(track.attach());
    });
    attempt.on(RoomEvent.TrackUnsubscribed, (track) => track.detach().forEach((node) => node.remove()));
    attempt.on(RoomEvent.Disconnected, () => {
      if (room === attempt) {
        room = null;
        element('remote-audio').replaceChildren();
        status('Disconnected. Resume to reconnect.');
        controls();
      }
    });
    await attempt.connect(details.server_url, details.participant_token);
    if (attemptGeneration !== generation) { await attempt.disconnect(); return; }
    await attempt.localParticipant.setMicrophoneEnabled(true, {
      echoCancellation: true, noiseSuppression: true, autoGainControl: true,
    });
    if (attemptGeneration !== generation) { await attempt.disconnect(); return; }
    await attempt.startAudio();
    status('Connected. Waiting for the interviewer.');
  } catch (error) {
    if (attemptGeneration === generation) {
      showError(error);
      await disconnect();
    }
  } finally {
    if (attemptGeneration === generation) busy = false;
    controls();
  }
}

element('start-form').addEventListener('submit', (event) => { event.preventDefault(); connect(true); });
element('resume').addEventListener('click', () => connect(false));
element('disconnect').addEventListener('click', () => disconnect().catch(showError));
element('audio').addEventListener('click', () => room?.startAudio().catch(showError));
element('repeat').addEventListener('click', () => {
  room?.localParticipant.publishData(new TextEncoder().encode('{"type":"repeat_question"}'), {
    reliable: true, topic: 'hireverse.control',
  }).catch(showError);
});
element('report-button').addEventListener('click', async () => {
  try {
    const id = element('interview-id').value.trim();
    if (!id) throw new Error('Enter an interview ID first.');
    const report = await api(`/api/interviews/${encodeURIComponent(id)}/summary`, undefined, 'GET');
    element('report').textContent = JSON.stringify(report, null, 2);
  } catch (error) { showError(error); }
});
element('interview-id').value = localStorage.getItem('hireverse.interviewId') || '';
api('/api/realtime/status', undefined, 'GET').then((configuration) => {
  configured = configuration.livekit_configured && configuration.deepgram_configured;
  controls();
  status(configured
    ? 'Ready. Start the interview worker, then connect.'
    : 'Add LiveKit and Deepgram credentials in .env, then restart the API and worker.');
}).catch(showError);
controls();
