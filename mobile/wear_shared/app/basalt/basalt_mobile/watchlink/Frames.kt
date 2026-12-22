package app.basalt.basalt_mobile.watchlink

import java.io.EOFException
import java.io.InputStream
import java.io.OutputStream

/** The watch link: one Wearable channel between the watch and the phone, carrying frames of a type byte, a 3-byte length and the payload. */
object Wire {
    const val PATH = "/tadamoo/voice"
    const val MAX_PAYLOAD = 1 shl 16

    // watch -> phone
    const val HELLO = 0x01        // json {"lang":"it"}: the watch is there, the phone answers with STATE
    const val TALK = 0x02         // json {"lang":"it"}: a turn begins, MIC frames follow
    const val MIC = 0x03          // PCM16 little-endian mono, 16 kHz
    const val STOP = 0x04         // the turn ended: the PC transcribes and answers
    const val INTERRUPT = 0x05    // stop the reply now

    // phone -> watch
    const val STATE = 0x10        // json {"link":"offline|connecting|ready","phase":"idle|listening|thinking|speaking","voice":bool,"problem":""}
    const val SPEECH_START = 0x11 // json {"rate":24000}
    const val SPEECH = 0x12       // PCM16 little-endian mono at the rate of SPEECH_START
    const val SPEECH_END = 0x13
    const val FLUSH = 0x14        // drop what is queued for the speaker
    const val DUCK = 0x15         // json {"level":0.3}: play at this level (0..1)
    const val TEXT = 0x16         // json {"who":"you|reply","text":"...","delta":bool}
}

class Frame(val type: Int, val payload: ByteArray)

class FrameWriter(private val out: OutputStream) {
    /** One frame, written whole under the lock so that two threads never interleave. */
    fun write(type: Int, payload: ByteArray = ByteArray(0)) {
        require(payload.size <= Wire.MAX_PAYLOAD) { "frame too large" }
        val head = byteArrayOf(type.toByte(), (payload.size ushr 16).toByte(), (payload.size ushr 8).toByte(), payload.size.toByte())
        synchronized(this) {
            out.write(head)
            if (payload.isNotEmpty()) out.write(payload)
            out.flush()
        }
    }

    fun write(type: Int, text: String) = write(type, text.toByteArray(Charsets.UTF_8))
}

class FrameReader(private val input: InputStream) {
    /** The next frame, or null when the stream ended between two frames. A stream that ends inside a frame, or a frame that is too large, throws. */
    fun read(): Frame? {
        val head = ByteArray(4)
        if (!fill(head, allowEmpty = true)) return null
        val size = ((head[1].toInt() and 0xff) shl 16) or ((head[2].toInt() and 0xff) shl 8) or (head[3].toInt() and 0xff)
        if (size > Wire.MAX_PAYLOAD) throw java.io.IOException("frame too large: $size")
        val payload = ByteArray(size)
        if (size > 0) fill(payload, allowEmpty = false)
        return Frame(head[0].toInt() and 0xff, payload)
    }

    private fun fill(buf: ByteArray, allowEmpty: Boolean): Boolean {
        var got = 0
        while (got < buf.size) {
            val n = input.read(buf, got, buf.size - got)
            if (n < 0) {
                if (got == 0 && allowEmpty) return false
                throw EOFException("the link ended inside a frame")
            }
            got += n
        }
        return true
    }
}
