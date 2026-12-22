package app.basalt.basalt_mobile

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * What the watch link needs to reach the PC when the app's screen is not open: the address, the phone's key and the choices of the Avatar tab.
 * The key is kept encrypted with a key of the Android Keystore that never leaves it; the rest is not secret.
 */
class WatchConfig(context: Context) {
    private val prefs = context.getSharedPreferences("watch_link", Context.MODE_PRIVATE)

    var enabled: Boolean
        get() = prefs.getBoolean("enabled", false)
        set(v) = prefs.edit().putBoolean("enabled", v).apply()

    /** The gateway's WebSocket address, ws:// or wss://. */
    var url: String
        get() = prefs.getString("url", "") ?: ""
        set(v) = prefs.edit().putString("url", v).apply()

    var lang: String
        get() = prefs.getString("lang", "") ?: ""
        set(v) = prefs.edit().putString("lang", v).apply()

    var brain: String
        get() = prefs.getString("brain", "") ?: ""
        set(v) = prefs.edit().putString("brain", v).apply()

    var persona: String
        get() = prefs.getString("persona", "") ?: ""
        set(v) = prefs.edit().putString("persona", v).apply()

    /** The phone's key, or "" when none was stored or it cannot be read. */
    var key: String
        get() = try {
            val raw = prefs.getString("key", null)?.let { Base64.decode(it, Base64.NO_WRAP) }
            if (raw == null || raw.size <= IV_BYTES) "" else decrypt(raw)
        } catch (_: Exception) {
            ""
        }
        set(v) = prefs.edit().putString("key", if (v.isEmpty()) null else Base64.encodeToString(encrypt(v), Base64.NO_WRAP)).apply()

    val ready: Boolean get() = url.isNotEmpty() && key.isNotEmpty()

    private fun secret(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        gen.init(
            KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return gen.generateKey()
    }

    private fun encrypt(text: String): ByteArray {
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.ENCRYPT_MODE, secret())
        return c.iv + c.doFinal(text.toByteArray(Charsets.UTF_8))
    }

    private fun decrypt(raw: ByteArray): String {
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.DECRYPT_MODE, secret(), GCMParameterSpec(128, raw, 0, IV_BYTES))
        return String(c.doFinal(raw, IV_BYTES, raw.size - IV_BYTES), Charsets.UTF_8)
    }

    private companion object {
        const val ALIAS = "tadamoo_watch_link"
        const val IV_BYTES = 12
    }
}
