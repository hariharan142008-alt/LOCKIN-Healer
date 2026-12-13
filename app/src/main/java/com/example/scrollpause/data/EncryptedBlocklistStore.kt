package com.example.scrollpause.data

import android.content.Context
import android.net.Uri
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.nio.charset.StandardCharsets
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** Local, authenticated encryption for manually entered browser host rules. */
class EncryptedBlocklistStore(context: Context) {
    private val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
    @Volatile private var unreadable = false

    @Synchronized
    fun domains(): Set<String> {
        val blob = prefs.getString(KEY_CIPHERTEXT, null) ?: return emptySet()
        return try {
            decrypt(blob).lineSequence().filter { it.isNotBlank() }.mapNotNull(::normalizeDomain).toSet().also { unreadable = false }
        } catch (_: Exception) {
            unreadable = true
            emptySet()
        }
    }

    @Synchronized
    fun add(input: String): String {
        val domain = normalizeDomain(input) ?: throw IllegalArgumentException("Enter a valid website URL or domain.")
        val current = domains().toMutableSet()
        if (unreadable) throw IllegalStateException("The encrypted list could not be opened. No rule was changed.")
        current.add(domain)
        val plaintext = current.sorted().joinToString("\n")
        prefs.edit().putString(KEY_CIPHERTEXT, encrypt(plaintext)).apply()
        unreadable = false
        return domain
    }

    fun isBlocked(host: String): Boolean {
        val cleanHost = host.lowercase().trimEnd('.')
        val rules = domains()
        if (unreadable) return true
        return rules.any { cleanHost == it || cleanHost.endsWith(".$it") }
    }

    fun hasUnreadableRules(): Boolean = unreadable

    private fun encrypt(value: String): String {
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, secretKey())
        cipher.updateAAD(AAD)
        val ciphertext = cipher.doFinal(value.toByteArray(StandardCharsets.UTF_8))
        return Base64.encodeToString(cipher.iv + ciphertext, Base64.NO_WRAP)
    }

    private fun decrypt(encoded: String): String {
        val bytes = Base64.decode(encoded, Base64.NO_WRAP)
        require(bytes.size > IV_LENGTH)
        val iv = bytes.copyOfRange(0, IV_LENGTH)
        val ciphertext = bytes.copyOfRange(IV_LENGTH, bytes.size)
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.DECRYPT_MODE, secretKey(), GCMParameterSpec(TAG_BITS, iv))
        cipher.updateAAD(AAD)
        return String(cipher.doFinal(ciphertext), StandardCharsets.UTF_8)
    }

    private fun secretKey(): SecretKey {
        val keyStore = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (keyStore.getKey(KEY_ALIAS, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(
            KeyGenParameterSpec.Builder(KEY_ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .setRandomizedEncryptionRequired(true)
                .build()
        )
        return generator.generateKey()
    }

    private fun normalizeDomain(input: String): String? {
        val value = input.trim().removePrefix("//")
        if (value.isEmpty() || value.any { it == '\n' || it == '\r' || it.isWhitespace() }) return null
        val normalized = if (value.contains("://")) value else "https://$value"
        val host = runCatching { Uri.parse(normalized).host?.lowercase()?.trimEnd('.') }.getOrNull() ?: return null
        val domain = host.removePrefix("www.")
        if (domain.length > 253 || !domain.contains('.') || domain.startsWith('.') || domain.endsWith('.')) return null
        if (domain.any { !(it.isLetterOrDigit() || it == '.' || it == '-') }) return null
        return domain
    }

    companion object {
        private const val PREFS_NAME = "encrypted_site_rules"
        private const val KEY_CIPHERTEXT = "rules_aes_gcm_v1"
        private const val KEY_ALIAS = "scrollpause_site_rules_aes_v1"
        private const val TRANSFORMATION = "AES/GCM/NoPadding"
        private const val IV_LENGTH = 12
        private const val TAG_BITS = 128
        private val AAD = "com.example.scrollpause.site-rules.v1".toByteArray(StandardCharsets.UTF_8)
    }
}
