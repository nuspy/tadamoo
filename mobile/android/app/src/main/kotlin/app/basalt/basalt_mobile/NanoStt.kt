package app.basalt.basalt_mobile

import java.io.File

/**
 * Cohere Transcribe 2 Nano on this phone: transcribe.cpp (ggml, CPU) behind `libbasalt_nano_stt.so` (src/main/cpp). The model is a GGUF file the app
 * fetches once from the PC (voice.dart) and keeps in its own files folder; it is loaded on first use and kept. What is said never leaves the phone.
 */
object NanoStt {
    init {
        System.loadLibrary("basalt_nano_stt")
    }

    const val FILE = "cohere-transcribe-2.0-nano-Q4_K_M.gguf"

    private var handle = 0L
    private var loaded = ""

    @JvmStatic private external fun nativeOpen(path: String, threads: Int): Long
    @JvmStatic private external fun nativeRun(handle: Long, pcm: FloatArray, lang: String): String?
    @JvmStatic private external fun nativeClose(handle: Long)

    fun file(dir: File) = File(dir, FILE)

    /** The text of 16 kHz mono samples, in `lang` ("" lets the model hear which); throws when the language is not one the model knows. */
    @Synchronized
    fun transcribe(path: String, pcm: FloatArray, lang: String): String {
        if (handle == 0L || loaded != path) {
            if (handle != 0L) nativeClose(handle)
            handle = 0L
            handle = nativeOpen(path, THREADS)
            loaded = path
        }
        return nativeRun(handle, pcm, lang)?.trim() ?: ""
    }

    @Synchronized
    fun release() {
        if (handle != 0L) nativeClose(handle)
        handle = 0L
        loaded = ""
    }

    private const val THREADS = 4
}
