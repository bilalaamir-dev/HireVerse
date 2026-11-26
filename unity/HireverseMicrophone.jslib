// Copy to Assets/Plugins/WebGL/. Called only in WebGL players.
mergeInto(LibraryManager.library, {
  Hireverse_StartRecording: function (objectNamePtr, seconds) {
    var objectName = UTF8ToString(objectNamePtr);
    if (Module.hireverseMic) {
      SendMessage(objectName, "OnBrowserRecordingError", "A recording is already active.");
      return;
    }
    var state = { cancelled: false, stream: null, recorder: null, timer: null };
    Module.hireverseMic = state;
    var release = function () {
      clearTimeout(state.timer);
      if (state.stream) state.stream.getTracks().forEach(function (track) { track.stop(); });
      if (Module.hireverseMic === state) Module.hireverseMic = null;
    };
    state.fail = function (message) {
      if (state.cancelled) return;
      state.cancelled = true;
      if (state.recorder && state.recorder.state !== "inactive") state.recorder.stop();
      release();
      SendMessage(objectName, "OnBrowserRecordingError", message);
    };
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia ||
        typeof MediaRecorder === "undefined") {
      state.fail("Microphone capture requires HTTPS or localhost and a browser with MediaRecorder.");
      return;
    }
    navigator.mediaDevices.getUserMedia({ audio: true }).then(function (stream) {
      state.stream = stream;
      if (state.cancelled) { release(); return; }
      var mime = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"].find(
        function (value) { return MediaRecorder.isTypeSupported(value); });
      var recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : {});
      state.recorder = recorder;
      var chunks = [];
      var bytes = 0;
      recorder.ondataavailable = function (event) {
        if (event.data.size > 0) {
          bytes += event.data.size;
          if (bytes > 10 * 1024 * 1024) { state.fail("The recording exceeds 10 MB."); return; }
          chunks.push(event.data);
        }
      };
      recorder.onerror = function () { state.fail("The browser could not record audio."); };
      recorder.onstop = function () {
        clearTimeout(state.timer);
        state.stream.getTracks().forEach(function (track) { track.stop(); });
        if (state.cancelled) { release(); return; }
        var type = recorder.mimeType || mime || "audio/webm";
        var blob = new Blob(chunks, { type: type });
        if (!blob.size) { state.fail("The recording is empty."); return; }
        var reader = new FileReader();
        reader.onerror = function () { state.fail("The recording could not be read."); };
        reader.onloadend = function () {
          release();
          if (state.cancelled || typeof reader.result !== "string") return;
          var extension = type.indexOf("ogg") >= 0 ? "ogg" : type.indexOf("mp4") >= 0 ? "m4a" : "webm";
          SendMessage(objectName, "OnBrowserRecording", JSON.stringify({
            data: reader.result.split(",")[1], mimeType: type, filename: "answer." + extension
          }));
        };
        reader.readAsDataURL(blob);
      };
      recorder.start(250);
      state.timer = setTimeout(function () {
        if (recorder.state !== "inactive") recorder.stop();
      }, Math.max(1, Math.min(seconds, 120)) * 1000);
    }).catch(function (error) { state.fail("Microphone access failed: " + error.message); });
  },
  Hireverse_StopRecording: function () {
    var state = Module.hireverseMic;
    if (!state) return;
    if (!state.recorder) { state.fail("Wait for microphone permission before stopping."); return; }
    if (state.recorder.state !== "inactive") state.recorder.stop();
  },
  Hireverse_CancelRecording: function () {
    var state = Module.hireverseMic;
    if (!state) return;
    state.cancelled = true;
    clearTimeout(state.timer);
    if (state.recorder && state.recorder.state !== "inactive") state.recorder.stop();
    if (state.stream) state.stream.getTracks().forEach(function (track) { track.stop(); });
    Module.hireverseMic = null;
  }
});
