package app.basalt.basalt_mobile.watchlink

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.fail
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.EOFException
import java.io.IOException
import java.io.InputStream

class FramesTest {
    private fun wire(vararg frames: Pair<Int, ByteArray>): ByteArray {
        val out = ByteArrayOutputStream()
        val w = FrameWriter(out)
        for ((type, payload) in frames) w.write(type, payload)
        return out.toByteArray()
    }

    @Test
    fun frames_come_back_as_they_were_written() {
        val pcm = ByteArray(1280) { (it * 7).toByte() }
        val r = FrameReader(ByteArrayInputStream(wire(Wire.TALK to "{\"lang\":\"it\"}".toByteArray(), Wire.MIC to pcm, Wire.STOP to ByteArray(0))))
        assertEquals(Wire.TALK, r.read()!!.type)
        val mic = r.read()!!
        assertEquals(Wire.MIC, mic.type)
        assertArrayEquals(pcm, mic.payload)
        val stop = r.read()!!
        assertEquals(Wire.STOP, stop.type)
        assertEquals(0, stop.payload.size)
        assertNull(r.read())
    }

    @Test
    fun a_stream_that_gives_one_byte_at_a_time_still_reads_whole_frames() {
        val bytes = wire(Wire.SPEECH to ByteArray(300) { it.toByte() })
        val slow = object : InputStream() {
            var at = 0
            override fun read() = if (at < bytes.size) bytes[at++].toInt() and 0xff else -1
            override fun read(b: ByteArray, off: Int, len: Int): Int {
                if (at >= bytes.size) return -1
                b[off] = bytes[at++]
                return 1
            }
        }
        assertEquals(300, FrameReader(slow).read()!!.payload.size)
    }

    @Test
    fun the_largest_payload_goes_through_and_a_larger_one_is_refused() {
        val big = ByteArray(Wire.MAX_PAYLOAD)
        assertEquals(Wire.MAX_PAYLOAD, FrameReader(ByteArrayInputStream(wire(Wire.SPEECH to big))).read()!!.payload.size)
        try {
            FrameWriter(ByteArrayOutputStream()).write(Wire.SPEECH, ByteArray(Wire.MAX_PAYLOAD + 1))
            fail("a payload over the limit was written")
        } catch (_: IllegalArgumentException) {
        }
        val forged = byteArrayOf(Wire.SPEECH.toByte(), 0x7f, 0, 0)
        try {
            FrameReader(ByteArrayInputStream(forged)).read()
            fail("a frame that claims more than the limit was read")
        } catch (_: IOException) {
        }
    }

    @Test
    fun a_stream_cut_inside_a_frame_is_an_error_and_between_frames_is_the_end() {
        val bytes = wire(Wire.MIC to ByteArray(100))
        try {
            FrameReader(ByteArrayInputStream(bytes.copyOf(50))).read()
            fail("a cut frame was read")
        } catch (_: EOFException) {
        }
        try {
            FrameReader(ByteArrayInputStream(bytes.copyOf(2))).read()
            fail("a cut header was read")
        } catch (_: EOFException) {
        }
    }
}
