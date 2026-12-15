"use strict";
/* What the voice cards share to take a voice sample from this PC: a recording from the microphone as a 16-bit mono WAV, and the upload of a file to a
   route of this server as multipart/form-data. `VoiceRec.start(maxSeconds, onLimit)` answers a recording or null when there is no microphone;
   `rec.stop(minSeconds)` ends it and answers the WAV file, or null when it holds less than `minSeconds`. Used by the ZONOS3-Mini card
   (voicezonos.js) and the cloning card (voiceclone.js). Nothing the server says goes into HTML. */
(function () {
  async function start(maxSeconds, onLimit) {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !AC) return null;
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    const ctx = new AC(), src = ctx.createMediaStreamSource(stream), proc = ctx.createScriptProcessor(4096, 1, 1), chunks = [];
    const rec = { stopped: false, stop };
    proc.onaudioprocess = e => {
      chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
      if (chunks.length * 4096 / ctx.sampleRate >= maxSeconds && onLimit) onLimit();
    };
    src.connect(proc); proc.connect(ctx.destination);
    function stop(minSeconds) {
      if (rec.stopped) return null;
      rec.stopped = true;
      try { proc.disconnect(); stream.getTracks().forEach(t => t.stop()); } catch (e) { /* already stopped */ }
      const rate = ctx.sampleRate;
      ctx.close();
      const n = chunks.reduce((a, c) => a + c.length, 0), all = new Float32Array(n);
      let o = 0;
      for (const c of chunks) { all.set(c, o); o += c.length; }
      if (n / rate < (minSeconds || 0)) return null;
      return new File([wav(all, rate)], "microphone.wav", { type: "audio/wav" });
    }
    return rec;
  }

  function wav(x, rate) {
    const buf = new ArrayBuffer(44 + x.length * 2), v = new DataView(buf), w = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
    w(0, "RIFF"); v.setUint32(4, 36 + x.length * 2, true); w(8, "WAVE"); w(12, "fmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true);
    v.setUint16(22, 1, true); v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
    w(36, "data"); v.setUint32(40, x.length * 2, true);
    for (let i = 0; i < x.length; i++) v.setInt16(44 + i * 2, Math.max(-1, Math.min(1, x[i])) * 32767, true);
    return buf;
  }

  /* the file (and the other fields) of a route of this server: {ok, status, data} */
  function upload(blob, url, fields) {
    return new Promise(resolve => {
      const x = new XMLHttpRequest(), form = new FormData();
      for (const k of Object.keys(fields || {})) form.append(k, fields[k]);
      form.append("file", blob, blob.name || "clip.wav");
      x.open("POST", url);
      const h = authHeaders();
      Object.keys(h).forEach(k => x.setRequestHeader(k, h[k]));
      x.onload = () => { let data = {}; try { data = JSON.parse(x.responseText); } catch (e) { /* no body */ } resolve({ ok: x.status >= 200 && x.status < 300, status: x.status, data }); };
      x.onerror = () => resolve({ ok: false, status: 0, data: {} });
      x.send(form);
    });
  }

  window.VoiceRec = { start, upload };
})();
