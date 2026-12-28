package app.basalt.basalt_mobile

import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import java.util.concurrent.Executors
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

/**
 * Writing what is said with Cohere Transcribe 2 Nano on the phone: the microphone is listened to until `stop`, a pause of [PAUSE_MS] after speech closes
 * a stretch, and each stretch is recognized (NanoStt) and told as a `segment`, like the segmented session of the phone's own recognizer; `stop` recognizes
 * what is left and tells `ended`. The language is the app's (empty: the model hears which). Events: kind, text, error.
 */
class NanoRecognizer(private val model: String, private val lang: String, private val send: (String, String, String) -> Unit) {
    @Volatile private var wanted = true
    @Volatile private var gone = false          // cancelled: nothing more is recognized or told
    private var capture: Thread? = null
    private val worker = Executors.newSingleThreadExecutor()

    fun start(): Boolean {
        val least = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_FLOAT)
        if (least <= 0) return false
        val rec = try {
            AudioRecord(MediaRecorder.AudioSource.MIC, RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_FLOAT, max(least, RATE * 4))
        } catch (e: Exception) {
            return false
        }
        if (rec.state != AudioRecord.STATE_INITIALIZED) {
            rec.release()
            return false
        }
        capture = Thread({ listen(rec) }, "nano-stt-capture").also { it.start() }
        return true
    }

    /** The microphone is closed, what was said last is recognized, then the session is over. */
    fun stop() {
        wanted = false
    }

    fun cancel() {
        wanted = false
        gone = true
        capture?.interrupt()
        worker.shutdownNow()
    }

    private fun listen(rec: AudioRecord) {
        val chunk = FloatArray(RATE / 10)
        val speech = ArrayList<FloatArray>()
        val pre = ArrayDeque<FloatArray>()
        var started = false
        var quietMs = 0
        var voiced = 0
        var floor = 0f
        var speechMs = 0
        try {
            rec.startRecording()
            while (true) {
                val got = rec.read(chunk, 0, chunk.size, AudioRecord.READ_BLOCKING)
                if (got <= 0) break
                val x = chunk.copyOf(got)
                var s = 0f
                for (v in x) s += v * v
                val rms = sqrt(s / got)
                floor = if (floor == 0f) rms else min(rms, floor * 1.05f)
                val threshold = max(0.01f, min(floor * 3f, 0.12f))
                val loud = rms > threshold
                if (started) {
                    speech.add(x)
                    speechMs += CHUNK_MS
                    quietMs = if (loud) 0 else quietMs + CHUNK_MS
                    if (quietMs >= PAUSE_MS || speechMs >= MAX_SEGMENT_MS) {
                        close(speech)
                        started = false
                        quietMs = 0
                        voiced = 0
                        speechMs = 0
                    }
                } else {
                    pre.addLast(x)
                    if (pre.size > PREROLL_CHUNKS) pre.removeFirst()
                    voiced = if (loud) voiced + 1 else 0
                    if (voiced >= 2) {
                        started = true
                        speech.addAll(pre)
                        pre.clear()
                        speechMs = speech.size * CHUNK_MS
                    }
                }
                if (!wanted) break
            }
        } catch (e: Exception) {
            if (!gone) send("error", "", "error_audio_error")
            return
        } finally {
            try { rec.stop() } catch (e: Exception) { /* it was not recording */ }
            rec.release()
        }
        if (gone) return
        try {
            if (started && speech.isNotEmpty()) close(speech)
            worker.execute { send("ended", "", "") }          // after the stretches before it: one queue
            worker.shutdown()
        } catch (e: java.util.concurrent.RejectedExecutionException) { /* cancelled while it closed */ }
    }

    private fun close(parts: ArrayList<FloatArray>) {
        val pcm = FloatArray(parts.sumOf { it.size })
        var at = 0
        for (p in parts) {
            System.arraycopy(p, 0, pcm, at, p.size)
            at += p.size
        }
        parts.clear()
        worker.execute {
            if (gone) return@execute
            try {
                val text = NanoStt.transcribe(model, pcm, lang)
                if (text.isNotEmpty() && !gone) send("segment", text, "")
            } catch (e: Throwable) {            // also a library that cannot load or a model that cannot open: the app goes on, the person is told
                if (!gone) send("error", "", if ((e.message ?: "").startsWith("language")) "error_language_unsupported" else "error_nano (${e.message})")
            }
        }
    }

    private companion object {
        const val RATE = 16000
        const val CHUNK_MS = 100
        const val PAUSE_MS = 1500
        const val MAX_SEGMENT_MS = 30000
        const val PREROLL_CHUNKS = 3
    }
}
