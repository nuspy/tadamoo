package app.basalt.basalt_mobile

import android.content.Context
import android.content.Intent
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.MethodChannel

/**
 * The app's side of Settings > Watch link. `apply` hands the service what it needs to reach the PC (the address, the phone's key, the Avatar tab's
 * choices) and starts or stops it; `status` says what the service is doing. The key is stored encrypted by WatchConfig.
 */
class WatchChannel(private val context: Context, messenger: BinaryMessenger) {
    init {
        MethodChannel(messenger, "app.basalt/watch").setMethodCallHandler { call, result ->
            when (call.method) {
                "apply" -> {
                    apply(call.arguments as? Map<*, *> ?: emptyMap<String, Any>())
                    result.success(null)
                }
                "status" -> result.success(status())
                else -> result.notImplemented()
            }
        }
    }

    private fun apply(args: Map<*, *>) {
        val config = WatchConfig(context)
        (args["url"] as? String)?.let { config.url = it }
        (args["key"] as? String)?.takeIf { it.isNotEmpty() }?.let { config.key = it }
        config.lang = args["lang"] as? String ?: ""
        config.brain = args["brain"] as? String ?: ""
        config.persona = args["persona"] as? String ?: ""
        config.enabled = args["enabled"] == true
        val service = Intent(context, WatchRelayService::class.java)
        if (config.enabled) {
            context.startForegroundService(service)
            WatchRelayService.instance?.reload()
        } else {
            context.stopService(service)
        }
    }

    private fun status(): Map<String, Any> {
        val config = WatchConfig(context)
        val live = WatchRelayService.instance?.snapshot()
        return live?.plus("configured" to config.ready)
            ?: mapOf("running" to false, "watch" to false, "link" to "offline", "phase" to "idle", "problem" to "", "configured" to config.ready)
    }
}
