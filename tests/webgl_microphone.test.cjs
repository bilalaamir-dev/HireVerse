const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function bridge({ deny = false, pending = false } = {}) {
  const messages = [];
  const tracks = [{ stopped: false, stop() { this.stopped = true; } }];
  let resolvePermission;
  const stream = { getTracks: () => tracks };
  class Recorder {
    static isTypeSupported(type) { return type.startsWith('audio/webm'); }
    constructor(_stream, options) {
      this.mimeType = options.mimeType;
      this.state = 'inactive';
    }
    start() { this.state = 'recording'; }
    stop() {
      if (this.state === 'inactive') return;
      this.state = 'inactive';
      this.ondataavailable({ data: new Blob(['audio'], { type: this.mimeType }) });
      this.onstop();
    }
  }
  class Reader {
    readAsDataURL() {
      queueMicrotask(() => {
        this.result = 'data:audio/webm;base64,YXVkaW8=';
        this.onloadend();
      });
    }
  }
  const context = {
    Module: {}, LibraryManager: { library: {} },
    mergeInto: Object.assign, UTF8ToString: value => value,
    SendMessage: (...values) => messages.push(values),
    navigator: { mediaDevices: { getUserMedia() {
      if (deny) return Promise.reject(new Error('Permission denied'));
      if (pending) return new Promise(resolve => { resolvePermission = resolve; });
      return Promise.resolve(stream);
    } } },
    MediaRecorder: Recorder, FileReader: Reader, Blob,
    setTimeout, clearTimeout, JSON,
  };
  vm.runInNewContext(fs.readFileSync(
    path.join(__dirname, '..', 'unity', 'HireverseMicrophone.jslib'), 'utf8'), context);
  return {
    library: context.LibraryManager.library, context, messages, tracks,
    grant: () => resolvePermission(stream),
  };
}

const settle = () => new Promise(resolve => setImmediate(resolve));

test('recording is finalized, released, and delivered as multipart-ready bytes', async () => {
  const env = bridge();
  env.library.Hireverse_StartRecording('HireverseInterview', 120);
  await settle();
  env.library.Hireverse_StopRecording();
  await settle();
  assert.equal(env.messages.length, 1);
  assert.equal(env.messages[0][1], 'OnBrowserRecording');
  const payload = JSON.parse(env.messages[0][2]);
  assert.equal(Buffer.from(payload.data, 'base64').toString(), 'audio');
  assert.equal(payload.filename, 'answer.webm');
  assert.ok(env.tracks.every(track => track.stopped));
  assert.equal(env.context.Module.hireverseMic, null);
});

test('permission denial reports an error and frees the recording slot', async () => {
  const env = bridge({ deny: true });
  env.library.Hireverse_StartRecording('HireverseInterview', 120);
  await settle();
  assert.equal(env.messages[0][1], 'OnBrowserRecordingError');
  assert.match(env.messages[0][2], /Permission denied/);
  assert.equal(env.context.Module.hireverseMic, null);
});

test('cancelling while permission is pending releases later-granted tracks', async () => {
  const env = bridge({ pending: true });
  env.library.Hireverse_StartRecording('HireverseInterview', 120);
  env.library.Hireverse_CancelRecording();
  env.grant();
  await settle();
  assert.ok(env.tracks.every(track => track.stopped));
  assert.equal(env.messages.length, 0);
});

test('cancelling finalized audio before its reader callback prevents submission', async () => {
  const env = bridge();
  env.library.Hireverse_StartRecording('HireverseInterview', 120);
  await settle();
  env.library.Hireverse_StopRecording();
  env.library.Hireverse_CancelRecording();
  await settle();
  assert.equal(env.messages.length, 0);
  assert.ok(env.tracks.every(track => track.stopped));
});
