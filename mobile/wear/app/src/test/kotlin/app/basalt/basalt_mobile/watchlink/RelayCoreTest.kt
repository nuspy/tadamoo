package app.basalt.basalt_mobile.watchlink

import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RelayCoreTest {
    private class Watch : WatchSink {
        val frames = mutableListOf<Frame>()
        override fun send(type: Int, payload: ByteArray) {
            frames.add(Frame(type, payload))
        }

        fun of(type: Int) = frames.filter { it.type == type }
        fun lastState() = JSONObject(String(frames.last { it.type == Wire.STATE }.payload))
    }

    private class Gateway : GatewaySink {
        val texts = mutableListOf<JSONObject>()
        val bytes = mutableListOf<ByteArray>()
        var opened = 0
        override fun ensureOpen() { opened++ }
        override fun sendText(text: String) { texts.add(JSONObject(text)) }
        override fun sendBytes(bytes: ByteArray) { this.bytes.add(bytes) }
        fun types() = texts.map { it.getString("type") }
    }

    private val watch = Watch()
    private val gateway = Gateway()
    private val core = RelayCore(watch, gateway)

    private fun ready(voice: Boolean = true) {
        core.onGatewayOpen()
        core.onGatewayText("""{"type":"ready","voice":$voice,"missing":[],"avatar":false}""")
    }

    private fun frame(type: Int, text: String = "") = Frame(type, text.toByteArray())

    @Test
    fun the_gateway_is_told_this_is_a_watch_with_no_avatar_to_draw() {
        core.onGatewayOpen()
        val auth = gateway.texts.single()
        assertEquals("auth", auth.getString("type"))
        assertEquals("watch", auth.getString("device"))
        assertEquals(0, auth.getJSONArray("render_modes").length())
    }

    @Test
    fun a_hello_asks_for_the_connection_and_gets_the_state() {
        core.onWatchFrame(frame(Wire.HELLO, """{"lang":"en"}"""))
        assertEquals(1, gateway.opened)
        assertEquals("offline", watch.lastState().getString("link"))
    }

    @Test
    fun a_turn_goes_from_the_watch_microphone_to_the_gateway_and_back() {
        ready()
        core.onWatchFrame(frame(Wire.TALK, """{"lang":"en"}"""))
        val start = gateway.texts.last()
        assertEquals("start", start.getString("type"))
        assertEquals("hold", start.getString("mode"))
        assertEquals("en", start.getString("lang"))
        assertEquals(16000, start.getInt("sample_rate"))
        assertEquals("listening", core.phase)

        val pcm = ByteArray(1600) { it.toByte() }
        core.onWatchFrame(Frame(Wire.MIC, pcm))
        assertArrayEquals(pcm, gateway.bytes.single())

        core.onWatchFrame(frame(Wire.STOP))
        assertEquals("end", gateway.texts.last().getString("type"))
        assertEquals("thinking", core.phase)

        core.onGatewayText("""{"type":"transcript","text":"ciao"}""")
        core.onGatewayText("""{"type":"reply","chunk":"Buon"}""")
        core.onGatewayText("""{"type":"reply","chunk":"giorno"}""")
        core.onGatewayText("""{"type":"audio_start","sample_rate":24000,"segment":0}""")
        assertEquals("speaking", core.phase)
        assertEquals(24000, JSONObject(String(watch.of(Wire.SPEECH_START).single().payload)).getInt("rate"))

        val voice = ByteArray(40000) { 1 }
        core.onGatewayBinary(voice)
        val sent = watch.of(Wire.SPEECH)
        assertEquals(40000, sent.sumOf { it.payload.size })
        assertTrue(sent.all { it.payload.size <= RelayCore.CHUNK && it.payload.size % 2 == 0 })

        core.onGatewayText("""{"type":"audio_end"}""")
        core.onGatewayText("""{"type":"done"}""")
        assertEquals("idle", core.phase)
        assertEquals(1, watch.of(Wire.SPEECH_END).size)
        val texts = watch.of(Wire.TEXT).map { JSONObject(String(it.payload)) }
        assertEquals("you", texts[0].getString("who"))
        assertEquals("ciao", texts[0].getString("text"))
        assertEquals("Buon", texts[1].getString("text"))
        assertTrue(texts[1].getBoolean("delta"))
    }

    @Test
    fun the_microphone_is_not_forwarded_outside_a_turn() {
        ready()
        core.onWatchFrame(Frame(Wire.MIC, ByteArray(100)))
        assertTrue(gateway.bytes.isEmpty())
    }

    @Test
    fun the_voice_of_the_pc_is_not_forwarded_while_the_person_speaks() {
        ready()
        core.onWatchFrame(frame(Wire.TALK))
        core.onGatewayBinary(ByteArray(100))
        core.onGatewayText("""{"type":"audio_start","sample_rate":24000}""")
        assertTrue(watch.of(Wire.SPEECH).isEmpty())
        assertTrue(watch.of(Wire.SPEECH_START).isEmpty())
        assertEquals("listening", core.phase)
    }

    @Test
    fun a_new_turn_over_a_reply_stops_the_reply_first() {
        ready()
        core.onGatewayText("""{"type":"audio_start","sample_rate":24000}""")
        assertEquals("speaking", core.phase)
        core.onWatchFrame(frame(Wire.TALK))
        assertEquals(1, watch.of(Wire.FLUSH).size)
        assertEquals("listening", core.phase)
    }

    @Test
    fun an_interrupt_is_sent_to_the_gateway_only_when_there_is_a_reply_to_stop() {
        ready()
        core.onWatchFrame(frame(Wire.INTERRUPT))
        assertFalse(gateway.types().contains("interrupt"))
        core.onGatewayText("""{"type":"audio_start","sample_rate":24000}""")
        core.onWatchFrame(frame(Wire.INTERRUPT))
        assertEquals("interrupt", gateway.texts.last().getString("type"))
        assertEquals(1, watch.of(Wire.FLUSH).size)
    }

    @Test
    fun a_turn_is_refused_with_the_reason_when_the_pc_or_its_voice_is_not_there() {
        core.onWatchFrame(frame(Wire.TALK))
        assertEquals("gateway_offline", watch.lastState().getString("problem"))
        assertFalse(gateway.types().contains("start"))

        ready(voice = false)
        assertEquals("voice_not_loaded", watch.lastState().getString("problem"))
        core.onWatchFrame(frame(Wire.TALK))
        assertFalse(gateway.types().contains("start"))
        assertEquals("idle", core.phase)

        core.onGatewayText("""{"type":"state","voice":true,"missing":[]}""")
        assertEquals("", watch.lastState().getString("problem"))
        core.onWatchFrame(frame(Wire.TALK))
        assertEquals("start", gateway.texts.last().getString("type"))
    }

    @Test
    fun a_lost_connection_ends_the_turn_and_says_why() {
        ready()
        core.onWatchFrame(frame(Wire.TALK))
        core.onGatewayClosed("unauthorized")
        assertEquals("offline", core.link)
        assertEquals("idle", core.phase)
        assertEquals("unauthorized", watch.lastState().getString("problem"))
        core.onWatchFrame(Frame(Wire.MIC, ByteArray(10)))
        assertTrue(gateway.bytes.isEmpty())
    }

    @Test
    fun the_phone_settings_choose_the_language_the_brain_and_the_personality() {
        core.lang = "fr"
        core.brain = "harness"
        core.persona = "shan"
        core.onGatewayOpen()
        core.onGatewayText("""{"type":"ready","voice":true}""")
        assertEquals(listOf("auth", "brain", "persona"), gateway.types())
        assertEquals("harness", gateway.texts[1].getString("brain"))
        assertEquals("shan", gateway.texts[2].getString("persona"))
        core.onWatchFrame(frame(Wire.TALK, """{"lang":"it"}"""))
        assertEquals("fr", gateway.texts.last().getString("lang"))
    }

    @Test
    fun the_pc_asking_for_a_lower_voice_and_an_interrupt_reach_the_speaker() {
        ready()
        core.onGatewayText("""{"type":"duck","level":0.25}""")
        assertEquals(0.25, JSONObject(String(watch.of(Wire.DUCK).single().payload)).getDouble("level"), 0.001)
        core.onGatewayText("""{"type":"interrupt"}""")
        assertEquals(1, watch.of(Wire.FLUSH).size)
    }

    @Test
    fun errors_about_drawing_an_avatar_are_not_the_business_of_the_watch() {
        ready()
        core.onGatewayText("""{"type":"error","code":"render_mode_unavailable","message":"x"}""")
        assertEquals("", watch.lastState().getString("problem"))
        core.onGatewayText("""{"type":"error","code":"voice_busy","message":"x"}""")
        assertEquals("voice_busy", watch.lastState().getString("problem"))
    }
}
