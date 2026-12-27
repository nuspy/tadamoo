"use strict";
/* Speech recognition in this browser, with Cohere Transcribe 2 Nano (ONNX, q4f16) on WebGPU. The model and the runtime are read from this server
   (api/voice/stt-web/, serve/voice_stt_web.py) once and kept by the browser; the audio is recognized here and goes nowhere. `LocalStt.transcribe(pcm, lang,
   onLoading)` takes the 16 kHz mono samples and the language code of the page's choice ("" lets the model detect it) and answers the text, or throws an Error
   that says what is missing: no WebGPU, the files not installed, a language the model does not know. */
(function () {
  const LANGUAGES = ["en", "fr", "de", "it", "es", "pt", "el", "nl", "pl", "zh", "ja", "ko", "vi", "ar"];
  const root = () => new URL("api/voice/stt-web", document.baseURI).href;
  let recognizer = null, loading = null;

  async function load(onLoading) {
    if (recognizer) return recognizer;
    if (!loading) {
      loading = (async () => {
        if (!navigator.gpu) throw new Error(T("lstt.nowebgpu"));
        const r = await fetch(root(), { cache: "no-store", headers: authHeaders() });
        const info = r.ok ? await r.json() : null;
        if (!info || !info.installed) throw Object.assign(new Error(T("lstt.notinstalled")), { component: "stt-web" });
        if (onLoading) onLoading();
        const tf = await import(new URL("web/vendor/transformers.min.js", document.baseURI).href);
        tf.env.allowLocalModels = false;                                     // the files are read from this server as if it were the model hub
        tf.env.allowRemoteModels = true;
        tf.env.remoteHost = root() + "/";
        tf.env.remotePathTemplate = "{model}/";
        tf.env.backends.onnx.wasm.wasmPaths = { mjs: root() + "/" + info.runtime + "/ort-wasm-simd-threaded.asyncify.mjs", wasm: root() + "/" + info.runtime + "/ort-wasm-simd-threaded.asyncify.wasm" };
        recognizer = await tf.pipeline("automatic-speech-recognition", info.model, { device: "webgpu", dtype: info.dtype });
        return recognizer;
      })();
      loading.catch(() => { loading = null; });
    }
    return loading;
  }

  async function transcribe(pcm, lang, onLoading) {
    const code = String(lang || "").trim().toLowerCase().split("-")[0];
    if (code && !LANGUAGES.includes(code)) throw new Error(T("lstt.nolang", code));
    const asr = await load(onLoading);
    const out = await asr(pcm, code ? { language: code } : {});
    return String((Array.isArray(out) ? out[0] : out).text || "").trim();
  }

  window.LocalStt = { transcribe, LANGUAGES };
})();
