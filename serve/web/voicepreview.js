"use strict";
/* Hearing a sentence in the page: `VoicePreview.hear(api, {engine, voice, lang, text, params})` asks the voice service for it (POST tts/test, the values of a card
   that are not saved yet go with it for this sentence only) and plays it; it answers {ok, message, seconds, wall}. One sentence at a time: a new one, or
   `VoicePreview.stop()`, ends the one playing. Used by the cards of the speech engines (voicespeech.js) and of the voice cloning (voiceclone.js). */
(function () {
  let audio = null;

  function stop() {
    if (audio) { try { audio.pause(); } catch (e) { /* already ended */ } audio = null; }
  }

  const messageOf = r => {
    const d = r.data || {}, e = d.error;
    if (typeof e === "string") return e;
    return (e && ((LANG === "it" && e.message_it) || e.message)) || d.message || (r.status === 0 ? T("spk.e.offline") : `HTTP ${r.status}`);
  };

  async function hear(api, req) {
    stop();
    const t0 = Date.now();
    const body = { text: req.text, engine: req.engine };
    if (req.voice) body.voice = req.voice;
    if (req.lang) body.lang = req.lang;
    if (req.params) body.params = req.params;
    const r = await api("POST", "tts/test", body);
    if (!r.ok || !r.data || !r.data.audio_b64) return { ok: false, message: messageOf(r) };
    const wall = (Date.now() - t0) / 1000;
    const a = new Audio("data:audio/wav;base64," + r.data.audio_b64);
    audio = a;
    const done = new Promise(resolve => { a.onended = () => resolve(); a.onerror = () => resolve(); });
    try { await a.play(); } catch (e) { return { ok: false, message: T("spk.e.play") }; }
    const seconds = (r.data.duration_ms || 0) / 1000;
    return { ok: true, seconds, wall, finished: done };
  }

  window.VoicePreview = { hear, stop };
})();
