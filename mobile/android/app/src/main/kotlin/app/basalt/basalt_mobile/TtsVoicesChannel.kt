package app.basalt.basalt_mobile

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.speech.tts.TextToSpeech
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.MethodChannel

/**
 * The voices of the phone's speech engine, for Settings > Voice: which exist for each language and which of them are on the phone (the others need their data
 * downloaded). Android lets an app list the voices and open the engine's own screens, but not download or delete a voice's data: that is done on the engine's screen,
 * which `install` and `settings` open.
 */
class TtsVoicesChannel(private val context: Context, messenger: BinaryMessenger) {
    init {
        MethodChannel(messenger, "app.basalt/tts").setMethodCallHandler { call, result ->
            when (call.method) {
                "voices" -> voices(result)
                "install" -> result.success(open(Intent(TextToSpeech.Engine.ACTION_INSTALL_TTS_DATA)))
                "settings" -> result.success(open(Intent("com.android.settings.TTS_SETTINGS")))
                else -> result.notImplemented()
            }
        }
    }

    private fun open(intent: Intent): Boolean = try {
        context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        true
    } catch (_: ActivityNotFoundException) {
        false
    }

    private fun voices(result: MethodChannel.Result) {
        var engine: TextToSpeech? = null
        engine = TextToSpeech(context) { status ->
            val tts = engine
            if (status != TextToSpeech.SUCCESS || tts == null) {
                result.error("tts", "the speech engine did not start", null)
                tts?.shutdown()
                return@TextToSpeech
            }
            try {
                val list = (tts.voices ?: emptySet()).map { v ->
                    mapOf(
                        "name" to v.name,
                        "locale" to v.locale.toLanguageTag(),
                        "installed" to !v.features.contains(TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED),
                        "network" to v.isNetworkConnectionRequired,
                        "quality" to v.quality,
                    )
                }
                result.success(mapOf("engine" to (tts.defaultEngine ?: ""), "voices" to list))
            } catch (e: Exception) {
                result.error("tts", e.message, null)
            } finally {
                tts.shutdown()
            }
        }
    }
}
