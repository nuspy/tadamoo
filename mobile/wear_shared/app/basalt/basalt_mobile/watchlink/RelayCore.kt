package app.basalt.basalt_mobile.watchlink

import org.json.JSONObject

/** Where the phone sends frames for the watch. */
interface WatchSink {
    fun send(type: Int, payload: ByteArray = ByteArray(0))
}

/** The phone's connection to the PC's voice gateway (serve/voice_gateway_relay.py); `ensureOpen` asks for one when it is not up. */
interface GatewaySink {
    fun ensureOpen()
    fun sendText(text: String)
    fun sendBytes(bytes: ByteArray)
}

/**
 * What the phone does between the watch and the voice gateway: it carries the voice, it does not touch it. The watch's microphone goes to the
 * gateway as it arrives and the gateway's voice goes to the watch as it arrives; the speech recognition, the answer and the synthesis are the PC's.
 * The protocol is the one voice/callbridge/voice_gateway.py documents; the states follow mobile/lib/src/gateway_client.dart.
 */
class RelayCore(private val watch: WatchSink, private val gateway: GatewaySink) {
    /** What the phone's settings say; blank means the watch's own language. */
    var lang = ""
    private var watchLang = "it"
    var brain = ""
    var persona = ""

    var link = "offline"
        private set
    var phase = "idle"
        private set
    var voice = false
        private set
    var problem = ""
        private set
    private var pending = 0
    private var replyOpen = false

    private fun json(vararg pairs: Pair<String, Any?>) = JSONObject(mapOf(*pairs)).toString().toByteArray(Charsets.UTF_8)

    fun pushState() = watch.send(
        Wire.STATE,
        json("link" to link, "phase" to phase, "voice" to voice, "problem" to problem)
    )

    private fun set(newLink: String = link, newPhase: String = phase, newProblem: String = problem) {
        if (newLink == link && newPhase == phase && newProblem == problem) return
        link = newLink
        phase = newPhase
        problem = newProblem
        pushState()
    }

    private fun gatewayJson(vararg pairs: Pair<String, Any?>) = gateway.sendText(JSONObject(mapOf(*pairs)).toString())

    // ---- the watch

    fun onWatchFrame(frame: Frame) {
        when (frame.type) {
            Wire.HELLO -> {
                readLang(frame.payload)
                gateway.ensureOpen()
                pushState()
            }
            Wire.TALK -> talk(frame.payload)
            Wire.MIC -> if (phase == "listening") gateway.sendBytes(frame.payload)
            Wire.STOP -> if (phase == "listening") {
                set(newPhase = "thinking")
                gatewayJson("type" to "end")
            }
            Wire.INTERRUPT -> interrupt()
        }
    }

    private fun readLang(payload: ByteArray) {
        val v = try { JSONObject(String(payload, Charsets.UTF_8)).optString("lang", "") } catch (_: Exception) { "" }
        if (v.isNotBlank()) watchLang = v
    }

    private fun talk(payload: ByteArray) {
        readLang(payload)
        if (link != "ready") {
            gateway.ensureOpen()
            set(newProblem = "gateway_offline")
            return
        }
        if (!voice) {
            set(newProblem = "voice_not_loaded")
            return
        }
        if (phase == "speaking" || phase == "thinking") watch.send(Wire.FLUSH)
        replyOpen = false
        pending++
        set(newPhase = "listening", newProblem = "")
        gatewayJson("type" to "start", "mode" to "hold", "lang" to lang.ifBlank { watchLang }, "sample_rate" to 16000)
    }

    private fun interrupt() {
        if (phase != "speaking" && phase != "thinking") return
        gatewayJson("type" to "interrupt")
        watch.send(Wire.FLUSH)
    }

    // ---- the gateway

    fun onGatewayConnecting() = set(newLink = "connecting", newPhase = "idle")

    /** The socket is open: the first message says who this is and that no avatar is drawn here, so the PC sends the voice only. */
    fun onGatewayOpen() {
        gatewayJson("type" to "auth", "device" to "watch", "render_modes" to emptyList<String>())
    }

    fun onGatewayClosed(why: String) {
        pending = 0
        replyOpen = false
        voice = false
        set(newLink = "offline", newPhase = "idle", newProblem = why)
    }

    fun onGatewayBinary(bytes: ByteArray) {
        if (phase == "listening") return
        var at = 0
        while (at < bytes.size) {
            val n = minOf(CHUNK, bytes.size - at)
            watch.send(Wire.SPEECH, bytes.copyOfRange(at, at + n))
            at += n
        }
    }

    fun onGatewayText(text: String) {
        val m = try { JSONObject(text) } catch (_: Exception) { return }
        when (m.optString("type")) {
            "ready" -> {
                voice = m.optBoolean("voice")
                if (brain.isNotBlank()) gatewayJson("type" to "brain", "brain" to brain)
                if (persona.isNotBlank()) gatewayJson("type" to "persona", "persona" to persona)
                set(newLink = "ready", newProblem = if (voice) "" else "voice_not_loaded")
            }
            "state" -> {
                voice = m.optBoolean("voice")
                set(newProblem = if (voice) (if (problem == "voice_not_loaded") "" else problem) else "voice_not_loaded")
            }
            "transcript" -> {
                val said = m.optString("text").trim()
                if (said.isNotEmpty()) {
                    watch.send(Wire.TEXT, json("who" to "you", "text" to said, "delta" to false))
                    replyOpen = false
                    if (phase != "listening") set(newPhase = "thinking")
                }
            }
            "reply" -> {
                replyOpen = true
                watch.send(Wire.TEXT, json("who" to "reply", "text" to m.optString("chunk"), "delta" to true))
            }
            "reply_reset" -> {
                if (replyOpen) watch.send(Wire.TEXT, json("who" to "reply", "text" to m.optString("text"), "delta" to false))
                watch.send(Wire.FLUSH)
            }
            "audio_start" -> if (phase != "listening") {
                set(newPhase = "speaking")
                watch.send(Wire.SPEECH_START, json("rate" to m.optInt("sample_rate", 24000)))
            }
            "audio_end" -> if (phase != "listening") watch.send(Wire.SPEECH_END)
            "done", "turn_done" -> {
                if (pending > 0) pending--
                replyOpen = false
                if (pending == 0) set(newPhase = "idle")
            }
            "interrupt" -> {
                replyOpen = false
                watch.send(Wire.FLUSH)
            }
            "duck" -> watch.send(Wire.DUCK, json("level" to m.optDouble("level", 1.0).coerceIn(0.0, 1.0)))
            "error" -> {
                val code = m.optString("code")
                if (code in IGNORED_ERRORS) return
                set(newProblem = code.ifBlank { "gateway_error" })
            }
        }
    }

    companion object {
        const val CHUNK = 16384
        private val IGNORED_ERRORS = setOf("render_mode_unavailable", "render_modes_rate_limited", "bad_render_modes")
    }
}
