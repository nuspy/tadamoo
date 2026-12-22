package app.basalt.basalt_mobile.wear

import android.annotation.SuppressLint
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import java.util.concurrent.LinkedBlockingQueue

/** The watch's microphone: 16 kHz mono PCM16 in chunks of 50 ms, handed to `onChunk` on its own thread until `stop`. */
class Mic(private val onChunk: (ByteArray) -> Unit) {
    private var record: AudioRecord? = null
    private var thread: Thread? = null
    @Volatile private var live = false

    @SuppressLint("MissingPermission")
    fun start(): Boolean {
        if (live) return true
        val min = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        if (min <= 0) return false
        val r = try {
            AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(min, CHUNK * 4))
        } catch (_: Exception) {
            return false
        }
        if (r.state != AudioRecord.STATE_INITIALIZED) {
            r.release()
            return false
        }
        try {
            r.startRecording()
        } catch (_: Exception) {
            r.release()
            return false
        }
        record = r
        live = true
        thread = Thread({
            val buf = ByteArray(CHUNK)
            while (live) {
                var got = 0
                while (got < CHUNK && live) {
                    val n = r.read(buf, got, CHUNK - got)
                    if (n <= 0) {
                        live = false
                        break
                    }
                    got += n
                }
                if (got == CHUNK) onChunk(buf.copyOf())
            }
        }, "tadamoo-mic").also { it.start() }
        return true
    }

    fun stop() {
        live = false
        thread?.join(500)
        thread = null
        record?.let {
            try { it.stop() } catch (_: Exception) {}
            it.release()
        }
        record = null
    }

    companion object {
        const val RATE = 16000
        const val CHUNK = RATE * 2 / 20       // 50 ms
    }
}

/** The watch's speaker (or the earphones it is connected to): plays the PCM16 the phone sends, in the order it comes. */
class Speaker {
    private class Item(val kind: Int, val epoch: Int, val data: ByteArray = ByteArray(0), val rate: Int = 0)

    private val queue = LinkedBlockingQueue<Item>()
    private var track: AudioTrack? = null
    private var trackRate = 0
    @Volatile private var epoch = 0
    @Volatile private var level = 1f
    @Volatile private var running = true
    private val thread = Thread({ loop() }, "tadamoo-speaker").also { it.start() }

    fun begin(rate: Int) = queue.put(Item(BEGIN, epoch, rate = rate))
    fun add(pcm: ByteArray) = queue.put(Item(DATA, epoch, data = pcm))
    fun end() = queue.put(Item(END, epoch))

    /** What is queued is dropped, and so is what the player already holds. */
    fun flush() {
        epoch++
        queue.clear()
        track?.let {                    // a write that waits for room in the player ends once the player is empty
            it.pause()
            it.flush()
        }
        queue.put(Item(FLUSH, epoch))
    }

    fun duck(value: Float) {
        level = value.coerceIn(0f, 1f)
        track?.setVolume(level)
    }

    fun release() {
        running = false
        queue.put(Item(QUIT, epoch))
        thread.join(1000)
    }

    private fun open(rate: Int) {
        if (track != null && trackRate == rate) return
        track?.release()
        val min = AudioTrack.getMinBufferSize(rate, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT)
        track = AudioTrack.Builder()
            .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANT).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
            .setAudioFormat(AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT).setSampleRate(rate).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
            .setBufferSizeInBytes(maxOf(min, rate))
            .setTransferMode(AudioTrack.MODE_STREAM)
            .build()
        trackRate = rate
        track?.setVolume(level)
    }

    private fun loop() {
        while (running) {
            val item = try { queue.take() } catch (_: InterruptedException) { break }
            when (item.kind) {
                QUIT -> break
                BEGIN -> if (item.epoch == epoch) {
                    open(item.rate)
                    track?.play()
                }
                DATA -> if (item.epoch == epoch) track?.write(item.data, 0, item.data.size)
                END -> if (item.epoch == epoch) track?.stop()
                FLUSH -> track?.let {
                    it.pause()
                    it.flush()
                }
            }
        }
        track?.release()
        track = null
    }

    private companion object {
        const val BEGIN = 1
        const val DATA = 2
        const val END = 3
        const val FLUSH = 4
        const val QUIT = 5
    }
}
