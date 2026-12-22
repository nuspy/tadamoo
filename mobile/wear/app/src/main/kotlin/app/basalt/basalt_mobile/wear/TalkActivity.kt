package app.basalt.basalt_mobile.wear

import android.Manifest
import android.app.Activity
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.os.Build
import android.os.Bundle
import android.os.IBinder
import android.text.TextUtils
import android.view.Gravity
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.LinearLayout
import android.widget.TextView

/**
 * The only screen of the watch: one round button and what the conversation is doing. A press on the button starts a turn; a quick tap keeps
 * the microphone on until the next tap, a press held longer than HOLD_MS speaks only while it is held. A tap while the PC is thinking or
 * speaking stops the reply.
 */
class TalkActivity : Activity() {
    private lateinit var button: TalkView
    private lateinit var status: TextView
    private lateinit var words: TextView
    private var service: VoiceLinkService? = null
    private var ignoreRelease = false
    private var bound = false

    private val connection = object : ServiceConnection {
        override fun onServiceConnected(name: ComponentName, binder: IBinder) {
            val s = (binder as VoiceLinkService.LocalBinder).service
            service = s
            s.stay()
            s.onUi = { draw(it) }
            draw(s.ui)
        }

        override fun onServiceDisconnected(name: ComponentName) {
            service = null
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val d = resources.displayMetrics.density
        button = TalkView(this).apply {
            onPress = { pressed() }
            onRelease = { held -> released(held) }
        }
        status = TextView(this).apply {
            setTextColor(Color.WHITE)
            textSize = 15f
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
            maxLines = 2
            ellipsize = TextUtils.TruncateAt.END
        }
        words = TextView(this).apply {
            setTextColor(Color.rgb(0xc8, 0xc8, 0xc8))
            textSize = 12f
            gravity = Gravity.CENTER
            maxLines = 3
            ellipsize = TextUtils.TruncateAt.END
        }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.BLACK)
            setPadding((22 * d).toInt(), (16 * d).toInt(), (22 * d).toInt(), (22 * d).toInt())
            addView(button, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))
            addView(status, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
            addView(words, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        }
        setContentView(root)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        status.text = getString(R.string.tap_to_talk)
    }

    override fun onStart() {
        super.onStart()
        if (granted()) begin() else requestPermissions(wanted(), REQUEST)
    }

    override fun onStop() {
        service?.onUi = null
        service?.leave()
        if (bound) {
            unbindService(connection)
            bound = false
        }
        service = null
        super.onStop()
    }

    private fun wanted() = if (Build.VERSION.SDK_INT >= 33) arrayOf(Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS) else arrayOf(Manifest.permission.RECORD_AUDIO)

    private fun granted() = checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (granted()) begin() else status.text = getString(R.string.mic_denied)
    }

    /** The service starts only with the microphone allowed: a microphone service started without it is refused by Android. */
    private fun begin() {
        startForegroundService(Intent(this, VoiceLinkService::class.java))
        bound = bindService(Intent(this, VoiceLinkService::class.java), connection, Context.BIND_AUTO_CREATE)
    }

    private fun pressed() {
        val s = service ?: return
        val ui = s.ui
        ignoreRelease = false
        when {
            ui.talking -> {
                s.stopTalking()
                ignoreRelease = true
            }
            ui.phase == "speaking" || ui.phase == "thinking" -> {
                s.interrupt()
                ignoreRelease = true
            }
            else -> if (!s.talk()) ignoreRelease = true
        }
    }

    private fun released(heldMs: Long) {
        if (ignoreRelease) return
        if (heldMs >= HOLD_MS) service?.stopTalking()
    }

    private fun draw(ui: VoiceLinkService.Ui) {
        val problem = ui.problem.isNotEmpty()
        button.show(ui.phase, ui.talking, problem)
        status.text = when {
            problem -> problemText(ui.problem)
            ui.talking -> getString(R.string.listening)
            ui.link != "ready" -> getString(R.string.connecting)
            ui.phase == "thinking" -> getString(R.string.thinking)
            ui.phase == "speaking" -> getString(R.string.speaking)
            else -> getString(R.string.tap_to_talk)
        }
        words.text = if (ui.reply.isNotEmpty()) ui.reply else ui.you
    }

    private fun problemText(code: String): String {
        val id = resources.getIdentifier(code, "string", packageName)
        return if (id != 0) getString(id) else getString(R.string.gateway_error)
    }

    private companion object {
        const val REQUEST = 41
        const val HOLD_MS = 500L
    }
}
