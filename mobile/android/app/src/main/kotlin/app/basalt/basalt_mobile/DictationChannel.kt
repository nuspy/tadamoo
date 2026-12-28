package app.basalt.basalt_mobile

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel

/**
 * The channel `app.basalt/dictation`: writing what is said with the phone's own recognizer. From Android 13 the recognizer is asked for a
 * segmented session, which goes on through the pauses and ends only when it is stopped; before that, or when the recognizer ends a session
 * by itself, the Dart side starts another. Events go to Dart as one call, `event`, with a `kind`. Dart side: voice.dart.
 */
class DictationChannel(private val activity: Activity, messenger: BinaryMessenger) : MethodChannel.MethodCallHandler {
    private val channel = MethodChannel(messenger, "app.basalt/dictation")
    private var recognizer: SpeechRecognizer? = null
    private var nano: NanoRecognizer? = null
    private var generation = 0
    private val main = Handler(Looper.getMainLooper())

    init {
        channel.setMethodCallHandler(this)
    }

    override fun onMethodCall(call: MethodCall, result: MethodChannel.Result) {
        try {
            when (call.method) {
                "start" -> result.success(start(call.argument<String>("locale") ?: "", call.argument<String>("engine") ?: "system"))
                "nano" -> result.success(mapOf("dir" to activity.filesDir.absolutePath, "file" to NanoStt.FILE, "have" to NanoStt.file(activity.filesDir).isFile))
                "stop" -> {
                    recognizer?.stopListening()
                    nano?.stop()
                    result.success(null)
                }
                "cancel" -> {
                    drop()
                    result.success(null)
                }
                else -> result.notImplemented()
            }
        } catch (e: Exception) {
            result.error("dictation", e.message, null)
        }
    }

    private fun start(locale: String, engine: String): Map<String, Any> {
        if (activity.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            return mapOf("ok" to false, "problem" to "error_permission")
        }
        if (engine == "nano") return startNano(locale)
        if (!SpeechRecognizer.isRecognitionAvailable(activity)) return mapOf("ok" to false, "problem" to "error_no_recognizer")
        drop()
        val mine = ++generation
        val segmented = Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
        val made = SpeechRecognizer.createSpeechRecognizer(activity)
        made.setRecognitionListener(Listener(mine))
        recognizer = made
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            if (locale.isNotEmpty()) putExtra(RecognizerIntent.EXTRA_LANGUAGE, locale)
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
            putExtra(RecognizerIntent.EXTRA_CALLING_PACKAGE, activity.packageName)
            // how long a silence closes a segment; the session itself goes on
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, if (segmented) SEGMENT_SILENCE_MS else LONG_SILENCE_MS)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS, if (segmented) SEGMENT_SILENCE_MS else LONG_SILENCE_MS)
            if (segmented) putExtra(RecognizerIntent.EXTRA_SEGMENTED_SESSION, RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS)
        }
        made.startListening(intent)
        return mapOf("ok" to true, "segmented" to segmented)
    }

    /** Cohere Transcribe 2 Nano, on this phone: the model file is the one voice.dart fetched from the PC. */
    private fun startNano(locale: String): Map<String, Any> {
        val file = NanoStt.file(activity.filesDir)
        if (!file.isFile) return mapOf("ok" to false, "problem" to "error_no_model")
        drop()
        val mine = ++generation
        val language = locale.substringBefore('-').substringBefore('_').lowercase()
        val made = NanoRecognizer(file.absolutePath, language) { kind, text, error -> if (mine == generation) send(kind, text, error) }
        nano = made
        if (!made.start()) {
            nano = null
            return mapOf("ok" to false, "problem" to "error_audio_error")
        }
        return mapOf("ok" to true, "segmented" to true)
    }

    private fun drop() {
        nano?.cancel()
        nano = null
        generation++
        recognizer?.let {
            it.setRecognitionListener(null)
            it.cancel()
            it.destroy()
        }
        recognizer = null
    }

    fun release() = drop()

    /** The recognizer of Nano works on threads of its own, and a channel is spoken to only from the main one. */
    private fun send(kind: String, text: String = "", error: String = "") {
        val tell = { channel.invokeMethod("event", mapOf("kind" to kind, "text" to text, "error" to error)) }
        if (Looper.myLooper() == Looper.getMainLooper()) tell() else main.post(tell)
    }

    private fun words(bundle: Bundle?): String = bundle?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull() ?: ""

    private fun errorName(code: Int): String = when (code) {
        SpeechRecognizer.ERROR_AUDIO -> "error_audio_error"
        SpeechRecognizer.ERROR_CLIENT -> "error_client"
        SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "error_permission"
        SpeechRecognizer.ERROR_NETWORK -> "error_network"
        SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> "error_network_timeout"
        SpeechRecognizer.ERROR_NO_MATCH -> "error_no_match"
        SpeechRecognizer.ERROR_RECOGNIZER_BUSY -> "error_busy"
        SpeechRecognizer.ERROR_SERVER -> "error_server"
        SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "error_speech_timeout"
        else -> "error_unknown ($code)"
    }

    /** What one recognizer says; a session that was dropped or replaced says nothing more. */
    private inner class Listener(private val mine: Int) : RecognitionListener {
        private fun live() = mine == generation

        override fun onReadyForSpeech(params: Bundle?) {}
        override fun onBeginningOfSpeech() {}
        override fun onRmsChanged(rmsdB: Float) {}
        override fun onBufferReceived(buffer: ByteArray?) {}
        override fun onEndOfSpeech() {}
        override fun onEvent(eventType: Int, params: Bundle?) {}

        override fun onPartialResults(partialResults: Bundle?) {
            if (live()) send("partial", words(partialResults))
        }

        override fun onSegmentResults(segmentResults: Bundle) {
            if (live()) send("segment", words(segmentResults))
        }

        override fun onEndOfSegmentedSession() {
            if (live()) send("ended")
        }

        override fun onResults(results: Bundle?) {
            if (live()) send("final", words(results))
        }

        override fun onError(error: Int) {
            if (live()) send("error", error = errorName(error))
        }
    }

    private companion object {
        const val SEGMENT_SILENCE_MS = 1500L
        const val LONG_SILENCE_MS = 30000L
    }
}
