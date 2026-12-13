package com.example.scrollpause.data

import android.content.Context
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class LocalStore(context: Context) {
    private val prefs = context.getSharedPreferences("scrollpause_local", Context.MODE_PRIVATE)
    private val day: String get() = SimpleDateFormat("yyyy-MM-dd", Locale.US).format(Date())

    init {
        if (!prefs.contains(KEY_SELECTED)) {
            prefs.edit().putStringSet(KEY_SELECTED, REQUIRED_TARGET_PACKAGES).apply()
        }
        if (prefs.getInt(KEY_BROWSER_CONSENT_VERSION, 0) < 3) {
            val retained = prefs.getStringSet(KEY_SELECTED, emptySet())?.toMutableSet().orEmpty() - BROWSER_PACKAGES
            prefs.edit()
                .putStringSet(KEY_SELECTED, retained)
                .putStringSet(KEY_BROWSER_CONSENTS, emptySet())
                .putInt(KEY_BROWSER_CONSENT_VERSION, 3)
                .remove(KEY_CHROME_CONSENT_LEGACY)
                .apply()
        }
    }

    fun selectedApps(): Set<String> = (prefs.getStringSet(KEY_SELECTED, emptySet())?.toSet().orEmpty() + REQUIRED_TARGET_PACKAGES)
    fun setSelected(packageName: String, selected: Boolean) {
        if (!selected && packageName in REQUIRED_TARGET_PACKAGES) return
        val next = selectedApps().toMutableSet().apply { if (selected) add(packageName) else remove(packageName) }
        prefs.edit().putStringSet(KEY_SELECTED, next).apply()
    }
    fun dailyLimitMinutes(): Int = DAILY_LIMIT_MINUTES
    fun browserDetectionAccepted(packageName: String): Boolean =
        prefs.getStringSet(KEY_BROWSER_CONSENTS, emptySet())?.contains(packageName) == true
    fun acceptBrowserDetection(packageName: String) {
        val next = (prefs.getStringSet(KEY_BROWSER_CONSENTS, emptySet())?.toMutableSet() ?: mutableSetOf()).apply { add(packageName) }
        prefs.edit().putStringSet(KEY_BROWSER_CONSENTS, next).apply()
    }
    fun browserSiteMillis(): Long = prefs.getLong(browserTimeKey(), 0L)
    fun addBrowserSiteMillis(value: Long) {
        if (value > 0) prefs.edit().putLong(browserTimeKey(), browserSiteMillis() + value).apply()
    }
    fun observedForegroundMillis(packageName: String): Long = prefs.getLong(foregroundKey(packageName), 0L)
    fun addObservedForegroundMillis(packageName: String, value: Long) {
        if (value > 0) prefs.edit().putLong(foregroundKey(packageName), observedForegroundMillis(packageName) + value).apply()
    }

    fun scrollCount(packageName: String): Int = prefs.getInt(scrollKey(packageName), 0)
    fun recordScroll(packageName: String) { prefs.edit().putInt(scrollKey(packageName), scrollCount(packageName) + 1).apply() }
    fun clearToday() {
        val prefix = "scroll_${day}_"
        prefs.edit().apply { prefs.all.keys.filter { it.startsWith(prefix) }.forEach(::remove) }.apply()
    }
    fun clearUsageHistory() {
        val dataKeys = prefs.all.keys.filter {
            it.startsWith("scroll_") || it.startsWith("browser_site_ms_") || it.startsWith("foreground_ms_")
        }
        prefs.edit().apply { dataKeys.forEach(::remove) }.apply()
    }
    private fun scrollKey(packageName: String) = "scroll_${day}_$packageName"
    private fun browserTimeKey() = "browser_site_ms_$day"
    private fun foregroundKey(packageName: String) = "foreground_ms_${day}_$packageName"

    companion object {
        private const val KEY_SELECTED = "selected_apps"
        private const val KEY_CHROME_CONSENT_LEGACY = "browser_detection_consent"
        private const val KEY_BROWSER_CONSENTS = "browser_detection_consents"
        private const val KEY_BROWSER_CONSENT_VERSION = "browser_detection_consent_version"
    }
}
