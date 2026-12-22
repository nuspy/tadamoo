package app.basalt.basalt_mobile

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.drawable.Icon
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.util.Log
import app.basalt.basalt_mobile.watchlink.Frame
import app.basalt.basalt_mobile.watchlink.FrameReader
import app.basalt.basalt_mobile.watchlink.FrameWriter
import app.basalt.basalt_mobile.watchlink.GatewaySink
import app.basalt.basalt_mobile.watchlink.RelayCore
import app.basalt.basalt_mobile.watchlink.WatchSink
import app.basalt.basalt_mobile.watchlink.Wire
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.ChannelClient
import com.google.android.gms.wearable.Wearable
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import java.util.concurrent.TimeUnit

/**
 * The phone's half of the watch link. It accepts the watch's channel and keeps one WebSocket to the PC's voice gateway (the same one the Avatar
 * tab uses, with the same key); what it does with them is `RelayCore`: the watch's microphone goes to the gateway and the gateway's voice goes
 * to the watch, and nothing is recognised or spoken here. It runs as a foreground service so that the link works with the screen off and the
 * phone in a pocket. The watch's side is mobile/wear.
 */
class WatchRelayService : Service() {
    private val main = Handler(Looper.getMainLooper())
    private lateinit var config: WatchConfig
    private lateinit var channels: ChannelClient
    @Volatile private var socket: WebSocket? = null
    @Volatile private var opening = false
    private var attempt = 0
    @Volatile private var watch: Attached? = null
    private val http = OkHttpClient.Builder().pingInterval(20, TimeUnit.SECONDS).readTimeout(0, TimeUnit.MILLISECONDS).build()

    private class Attached(val channel: ChannelClient.Channel, val writer: FrameWriter)

    private val toWatch = object : WatchSink {
        override fun send(type: Int, payload: ByteArray) {
            val a = watch ?: return
            try {
                a.writer.write(type, payload)
            } catch (e: Exception) {
                Log.w(TAG, "watch write: ${e.message}")
                detach(a.channel)
            }
        }
    }

    private val toGateway = object : GatewaySink {
        override fun ensureOpen() {
            main.post { openGateway() }
        }
        override fun sendText(text: String) {
            socket?.send(text)
        }

        override fun sendBytes(bytes: ByteArray) {
            socket?.send(ByteString.of(*bytes))
        }
    }

    private val core = RelayCore(toWatch, toGateway)

    private val callback = object : ChannelClient.ChannelCallback() {
        override fun onChannelOpened(channel: ChannelClient.Channel) {
            if (channel.path == Wire.PATH) Thread({ serve(channel) }, "tadamoo-watch-in").start()
        }

        override fun onChannelClosed(channel: ChannelClient.Channel, closeReason: Int, appSpecificErrorCode: Int) = detach(channel)
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        config = WatchConfig(this)
        channels = Wearable.getChannelClient(this)
        channels.registerChannelCallback(callback)
        instance = this
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            config.enabled = false
            stopSelf()
            return START_NOT_STICKY
        }
        if (!config.enabled) {
            stopSelf()
            return START_NOT_STICKY
        }
        try {
            startForeground(NOTE_ID, notification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
        } catch (e: Exception) {                  // a restart by the system with the app in the background may not become a foreground service
            Log.w(TAG, "foreground: ${e.message}")
            stopSelf()
            return START_NOT_STICKY
        }
        synchronized(core) {
            core.lang = config.lang
            core.brain = config.brain
            core.persona = config.persona
        }
        return START_STICKY
    }

    override fun onDestroy() {
        instance = null
        channels.unregisterChannelCallback(callback)
        main.removeCallbacksAndMessages(null)
        socket?.cancel()
        socket = null
        watch?.let { detach(it.channel) }
        super.onDestroy()
    }

    private fun notification(): Notification {
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel(CHANNEL, getString(R.string.watch_link_title), NotificationManager.IMPORTANCE_LOW))
        val stop = PendingIntent.getService(this, 0, Intent(this, WatchRelayService::class.java).setAction(ACTION_STOP), PendingIntent.FLAG_IMMUTABLE)
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        return Notification.Builder(this, CHANNEL)
            .setContentTitle(getString(R.string.watch_link_title))
            .setContentText(getString(R.string.watch_link_text))
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentIntent(open)
            .addAction(Notification.Action.Builder(Icon.createWithResource(this, R.mipmap.ic_launcher), getString(R.string.watch_link_stop), stop).build())
            .setOngoing(true)
            .build()
    }

    // ---- the watch

    /** One channel from the watch: frames are read until it ends. A second watch channel replaces the first. */
    private fun serve(channel: ChannelClient.Channel) {
        try {
            val writer = FrameWriter(Tasks.await(channels.getOutputStream(channel)))
            val reader = FrameReader(Tasks.await(channels.getInputStream(channel)))
            watch?.let { detach(it.channel) }
            watch = Attached(channel, writer)
            while (true) {
                val frame: Frame = reader.read() ?: break
                synchronized(core) { core.onWatchFrame(frame) }
            }
        } catch (e: Exception) {
            Log.w(TAG, "watch read: ${e.message}")
        }
        detach(channel)
    }

    private fun detach(channel: ChannelClient.Channel) {
        val a = watch
        if (a != null && a.channel == channel) {
            watch = null
            main.postDelayed({ if (watch == null) closeGateway() }, GONE_MS)
        }
        try { channels.close(channel) } catch (_: Exception) {}
    }

    // ---- the PC

    private fun openGateway() {
        if (socket != null || opening) return
        if (!config.ready) {
            synchronized(core) { core.onGatewayClosed("no_server") }
            return
        }
        opening = true
        synchronized(core) { core.onGatewayConnecting() }
        val request = Request.Builder().url(config.url).header("Authorization", "Bearer ${config.key}").build()
        socket = http.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                opening = false
                attempt = 0
                synchronized(core) { core.onGatewayOpen() }
            }

            override fun onMessage(webSocket: WebSocket, text: String) = synchronized(core) { core.onGatewayText(text) }

            override fun onMessage(webSocket: WebSocket, bytes: ByteString) = synchronized(core) { core.onGatewayBinary(bytes.toByteArray()) }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) = lost(webSocket, "gateway_offline")

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) =
                lost(webSocket, if (response?.code == 401 || response?.code == 403) "unauthorized" else "gateway_offline")
        })
    }

    private fun lost(webSocket: WebSocket, why: String) {
        main.post { lostOnMain(webSocket, why) }
    }

    private fun lostOnMain(webSocket: WebSocket, why: String) {
        if (socket === webSocket) {
            socket = null
            opening = false
            synchronized(core) { core.onGatewayClosed(why) }
            if (watch != null && why != "unauthorized") {
                val wait = BACKOFF[minOf(attempt, BACKOFF.size - 1)] * 1000L
                attempt++
                main.postDelayed({ if (watch != null) openGateway() }, wait)
            }
        }
    }

    private fun closeGateway() {
        socket?.close(1000, "the watch left")
        socket = null
        opening = false
        synchronized(core) { core.onGatewayClosed("") }
    }

    /** The settings changed on the Avatar tab or here. */
    fun reload() {
        synchronized(core) {
            core.lang = config.lang
            core.brain = config.brain
            core.persona = config.persona
        }
    }

    fun snapshot(): Map<String, Any> = synchronized(core) {
        mapOf("running" to true, "watch" to (watch != null), "link" to core.link, "phase" to core.phase, "problem" to core.problem)
    }

    companion object {
        private const val TAG = "tadamoo-watch"
        private const val CHANNEL = "watch_link"
        private const val NOTE_ID = 7243
        private const val GONE_MS = 30_000L
        private const val ACTION_STOP = "app.basalt.basalt_mobile.WATCH_STOP"
        private val BACKOFF = intArrayOf(1, 2, 4, 8, 15)

        @Volatile var instance: WatchRelayService? = null
            private set
    }
}
