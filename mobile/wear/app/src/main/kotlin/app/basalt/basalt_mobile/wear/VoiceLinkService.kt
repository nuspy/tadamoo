package app.basalt.basalt_mobile.wear

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Binder
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.util.Log
import app.basalt.basalt_mobile.watchlink.Frame
import app.basalt.basalt_mobile.watchlink.FrameReader
import app.basalt.basalt_mobile.watchlink.FrameWriter
import app.basalt.basalt_mobile.watchlink.Wire
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.Wearable
import org.json.JSONObject
import java.util.Locale

/**
 * The voice link of the watch: the microphone goes to the phone and the phone's voice comes to the speaker, over one Wearable channel. The phone
 * carries it to the PC and back; nothing is recognised or spoken on the watch. The link keeps itself up while the app is open: when the channel
 * drops it asks again after 1, 2, 4, 8 and then every 15 seconds.
 */
class VoiceLinkService : Service() {
    data class Ui(
        val link: String = "offline",
        val phase: String = "idle",
        val voice: Boolean = false,
        val problem: String = "",
        val talking: Boolean = false,
        val you: String = "",
        val reply: String = "",
    )

    inner class LocalBinder : Binder() {
        val service: VoiceLinkService get() = this@VoiceLinkService
    }

    private val binder = LocalBinder()
    private val main = Handler(Looper.getMainLooper())
    private val speaker = Speaker()
    private var mic: Mic? = null

    @Volatile var ui = Ui()
        private set
    var onUi: ((Ui) -> Unit)? = null

    @Volatile private var wanted = false
    @Volatile private var writer: FrameWriter? = null
    @Volatile private var lastState = 0L
    private var thread: Thread? = null

    override fun onBind(intent: Intent?): IBinder = binder

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startForeground(NOTE_ID, notification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
        open()
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        close()
        speaker.release()
        super.onDestroy()
    }

    private fun notification(): Notification {
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel(CHANNEL, getString(R.string.app_name), NotificationManager.IMPORTANCE_LOW))
        return Notification.Builder(this, CHANNEL).setContentTitle(getString(R.string.notification_title)).setSmallIcon(R.mipmap.ic_launcher).setOngoing(true).build()
    }

    // ---- what the person does

    /** The first tap or the button went down: a turn begins and the microphone goes to the phone. */
    fun talk(): Boolean {
        val w = writer
        if (w == null || ui.link != "ready") {
            set { copy(problem = if (w == null) "no_phone" else ui.problem.ifEmpty { "gateway_offline" }) }
            return false
        }
        if (ui.talking) return true
        val m = Mic { chunk -> try { writer?.write(Wire.MIC, chunk) } catch (_: Exception) { stopMic() } }
        speaker.flush()
        w.write(Wire.TALK, hello())
        if (!m.start()) {
            w.write(Wire.STOP)
            set { copy(problem = "mic_failed") }
            return false
        }
        mic = m
        set { copy(talking = true, problem = "") }
        return true
    }

    /** The turn ended: the PC transcribes and answers. */
    fun stopTalking() {
        if (!ui.talking) return
        stopMic()
        try { writer?.write(Wire.STOP) } catch (_: Exception) {}
    }

    fun interrupt() {
        speaker.flush()
        try { writer?.write(Wire.INTERRUPT) } catch (_: Exception) {}
    }

    fun micDenied() = set { copy(problem = "mic_denied") }

    /** The app is in front: the link stays. */
    fun stay() = main.removeCallbacks(leaveCheck)

    /** The app left the screen: the link goes when nothing is being said, after a while. */
    fun leave() {
        main.removeCallbacks(leaveCheck)
        main.postDelayed(leaveCheck, LEAVE_MS)
    }

    private val leaveCheck = object : Runnable {
        override fun run() {
            if (ui.phase == "idle" && !ui.talking) stopSelf() else main.postDelayed(this, LEAVE_MS)
        }
    }

    private fun stopMic() {
        mic?.stop()
        mic = null
        set { copy(talking = false) }
    }

    // ---- the channel

    private fun hello() = JSONObject(mapOf("lang" to Locale.getDefault().language)).toString()

    private fun open() {
        if (wanted) return
        wanted = true
        thread = Thread({ loop() }, "tadamoo-link").also { it.start() }
    }

    private fun close() {
        wanted = false
        stopMic()
        thread?.interrupt()
    }

    private fun loop() {
        var attempt = 0
        while (wanted) {
            try {
                val nodes = Tasks.await(Wearable.getNodeClient(this).connectedNodes)
                val node = nodes.firstOrNull { it.isNearby } ?: nodes.firstOrNull()
                if (node == null) {
                    set { copy(link = "offline", problem = "no_phone") }
                } else {
                    set { copy(link = "connecting", problem = "") }
                    val channels = Wearable.getChannelClient(this)
                    val channel = Tasks.await(channels.openChannel(node.id, Wire.PATH))
                    val w = FrameWriter(Tasks.await(channels.getOutputStream(channel)))
                    val r = FrameReader(Tasks.await(channels.getInputStream(channel)))
                    writer = w
                    lastState = 0
                    w.write(Wire.HELLO, hello())
                    watchSilence()
                    attempt = 0
                    while (wanted) {
                        val frame = r.read() ?: break
                        onFrame(frame)
                    }
                    channels.close(channel)
                }
            } catch (_: InterruptedException) {
                break
            } catch (e: Exception) {
                Log.w(TAG, "link: ${e.message}")
            }
            writer = null
            stopMic()
            speaker.flush()
            set { copy(link = "offline", phase = "idle", voice = false, problem = problem.ifEmpty { "no_phone" }) }
            try { Thread.sleep(BACKOFF[minOf(attempt, BACKOFF.size - 1)] * 1000L) } catch (_: InterruptedException) { break }
            attempt++
        }
    }

    /** A phone whose TaDaMoo is not running opens the channel to nobody: when no state comes, the person is told what to do. */
    private fun watchSilence() {
        main.postDelayed({
            if (wanted && writer != null && lastState == 0L) set { copy(link = "offline", problem = "phone_silent") }
        }, SILENCE_MS)
    }

    private fun onFrame(frame: Frame) {
        when (frame.type) {
            Wire.STATE -> {
                lastState = System.currentTimeMillis()
                val m = json(frame)
                val phase = m.optString("phase", "idle")
                set { copy(link = m.optString("link", "offline"), phase = phase, voice = m.optBoolean("voice"), problem = m.optString("problem")) }
                if (phase != "listening" && ui.talking) stopMic()
            }
            Wire.SPEECH_START -> speaker.begin(json(frame).optInt("rate", 24000))
            Wire.SPEECH -> speaker.add(frame.payload)
            Wire.SPEECH_END -> speaker.end()
            Wire.FLUSH -> speaker.flush()
            Wire.DUCK -> speaker.duck(json(frame).optDouble("level", 1.0).toFloat())
            Wire.TEXT -> {
                val m = json(frame)
                val text = m.optString("text")
                if (m.optString("who") == "you") set { copy(you = text.take(MAX_TEXT), reply = "") }
                else set { copy(reply = (if (m.optBoolean("delta")) reply + text else text).takeLast(MAX_TEXT)) }
            }
        }
    }

    private fun json(frame: Frame) = try { JSONObject(String(frame.payload, Charsets.UTF_8)) } catch (_: Exception) { JSONObject() }

    private fun set(change: Ui.() -> Ui) {
        val next = synchronized(this) { ui.change().also { ui = it } }
        main.post { onUi?.invoke(next) }
    }

    private companion object {
        const val TAG = "tadamoo-watch"
        const val CHANNEL = "voice"
        const val NOTE_ID = 7242
        const val SILENCE_MS = 5000L
        const val LEAVE_MS = 15000L
        const val MAX_TEXT = 400
        val BACKOFF = intArrayOf(1, 2, 4, 8, 15)
    }
}
