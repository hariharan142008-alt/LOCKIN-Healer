package com.example.scrollpause.service

import android.accessibilityservice.AccessibilityService
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.usage.UsageStatsManager
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.util.Log
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import androidx.core.app.NotificationCompat
import com.example.scrollpause.BuildConfig
import com.example.scrollpause.data.BROWSER_PACKAGES
import com.example.scrollpause.data.EncryptedBlocklistStore
import com.example.scrollpause.data.LocalStore
import com.example.scrollpause.data.SAMSUNG_INTERNET_PACKAGE
import com.example.scrollpause.data.UsageReader
import java.util.Calendar

class ScrollAccessibilityService : AccessibilityService() {
    private lateinit var store: LocalStore
    private lateinit var blocklist: EncryptedBlocklistStore
    private var activeBrowserHost: String? = null
    private var activeForegroundPackage: String? = null
    private var lastBlockAt = 0L
    private var lastUsageCheckAt = 0L
    private var pendingBrowserMillis = 0L
    private val pendingForegroundMillis = mutableMapOf<String, Long>()
    private var lastPersistAt = 0L
    private var lastForegroundPersistAt = 0L
    private var lastUrlReadAt = 0L

    private val handler = Handler(Looper.getMainLooper())
    private val browserTicker = object : Runnable {
        override fun run() {
            if (!::store.isInitialized) return
            val now = System.currentTimeMillis()
            if ((getSystemService(POWER_SERVICE) as PowerManager).isInteractive) {
                activeForegroundPackage?.let { pkg ->
                    pendingForegroundMillis[pkg] = (pendingForegroundMillis[pkg] ?: 0L) + 1_000L
                }
                if (now - lastForegroundPersistAt >= 5_000L) persistForegroundTime()
                if (activeBrowserHost != null) pendingBrowserMillis += 1_000L
                if (now - lastPersistAt >= 5_000L) persistBrowserTime()
                if (now - lastUsageCheckAt >= 5_000L) {
                    lastUsageCheckAt = now
                    if (limitReached()) blockCurrent()
                }
            }
            handler.postDelayed(this, 1_000L)
        }
    }

    override fun onServiceConnected() {
        store = LocalStore(this)
        blocklist = EncryptedBlocklistStore(this)
        lastPersistAt = System.currentTimeMillis()
        lastForegroundPersistAt = System.currentTimeMillis()
        handler.postDelayed(browserTicker, 1_000L)
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        event ?: return
        if (!::store.isInitialized) store = LocalStore(this)
        val pkg = event.packageName?.toString() ?: return
        val selected = store.selectedApps()

        if (pkg in BROWSER_PACKAGES) {
            if (pkg !in selected || !store.browserDetectionAccepted(pkg)) {
                if (event.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) setActiveForegroundPackage(null)
                persistBrowserTime()
                activeBrowserHost = null
                return
            }
            if (event.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) setActiveForegroundPackage(pkg)
            handleBrowserEvent(event, pkg)
            return
        }

        if (event.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) {
            setActiveForegroundPackage(if (pkg in selected) pkg else null)
            if (activeBrowserHost != null) { persistBrowserTime(); activeBrowserHost = null }
        }
        if (pkg !in selected) return
        if (event.eventType == AccessibilityEvent.TYPE_VIEW_SCROLLED) store.recordScroll(pkg)

        if (event.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED || event.eventType == AccessibilityEvent.TYPE_VIEW_SCROLLED) {
            enforceDirectAppLimit()
        }
    }

    private fun handleBrowserEvent(event: AccessibilityEvent, browserPackage: String) {
        val now = System.currentTimeMillis()
        if (event.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED ||
            event.eventType == AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED ||
            event.eventType == AccessibilityEvent.TYPE_VIEW_SCROLLED
        ) {
            // Inspect only the selected browser's address-bar node, never page text.
            if (now - lastUrlReadAt >= 800L) {
                lastUrlReadAt = now
                val url = readOmniboxUrl(browserPackage)
                if (url != null) {
                    val host = hostFromAddress(url)
                    val blocked = host != null && ::blocklist.isInitialized && blocklist.isBlocked(host)
                    if (BuildConfig.DEBUG) Log.d("ScrollPause", "browser=$browserPackage addressHostFound=${host != null} customRuleMatch=$blocked")
                    if (blocked) {
                        blockCurrent("Blocked website")
                        return
                    }
                    val nextHost = targetHost(host.orEmpty())
                    if (nextHost != activeBrowserHost) persistBrowserTime()
                    activeBrowserHost = nextHost
                } else if (event.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) {
                    if (BuildConfig.DEBUG) Log.d("ScrollPause", "browser=$browserPackage addressHostFound=false")
                    persistBrowserTime()
                    activeBrowserHost = null
                }
            }
        }

        if (event.eventType == AccessibilityEvent.TYPE_VIEW_SCROLLED && activeBrowserHost != null) {
            store.recordScroll(browserPackage)
        }
        if (event.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED && now - lastUsageCheckAt >= 5_000L) {
            lastUsageCheckAt = now
            if (limitReached()) blockCurrent()
        }
    }

    /** Reads a URL only from a browser address-bar node. */
    private fun readOmniboxUrl(browserPackage: String): String? {
        val root = runCatching { rootInActiveWindow }.getOrNull() ?: return null
        val queue = ArrayDeque<AccessibilityNodeInfo>()
        queue.add(root)
        var visited = 0
        while (queue.isNotEmpty() && visited < 350) {
            val node = queue.removeFirst()
            visited++
            val id = runCatching { node.viewIdResourceName.orEmpty().lowercase() }.getOrDefault("")
            val addressBarNode = if (browserPackage == SAMSUNG_INTERNET_PACKAGE) {
                id.contains("url_bar") || id.contains("location_bar") || id.contains("address_bar") || id.contains("addressbar")
            } else {
                id.endsWith("url_bar") || id.contains("omnibox") || id.contains("location_bar") || id.contains("address_bar")
            }
            if (addressBarNode) {
                val text = node.text?.toString().orEmpty()
                val description = node.contentDescription?.toString().orEmpty()
                // Browser toolbars often have a parent with a title/placeholder before the actual
                // editable URL child. Skip non-URL labels and keep walking to the address field.
                val candidate = listOf(text, description).firstOrNull { hostFromAddress(it) != null }
                if (candidate != null) return candidate
            }
            for (i in 0 until node.childCount) runCatching { node.getChild(i) }.getOrNull()?.let(queue::add)
        }
        return null
    }

    private fun targetHost(value: String): String? {
        val host = value.lowercase().trimEnd('.')
        return when {
            host == "instagram.com" || host.endsWith(".instagram.com") -> "instagram.com"
            host == "youtube.com" || host.endsWith(".youtube.com") || host == "youtu.be" || host.endsWith(".youtu.be") -> "youtube.com"
            else -> null
        }
    }

    private fun hostFromAddress(value: String): String? {
        val candidate = value.trim()
        if (candidate.isEmpty()) return null
        val normalized = if (candidate.contains("://")) candidate else "https://$candidate"
        return runCatching { Uri.parse(normalized).host?.lowercase()?.trimEnd('.') }.getOrNull()
    }

    private fun persistBrowserTime() {
        if (pendingBrowserMillis <= 0) return
        store.addBrowserSiteMillis(pendingBrowserMillis)
        pendingBrowserMillis = 0L
        lastPersistAt = System.currentTimeMillis()
    }

    private fun setActiveForegroundPackage(packageName: String?) {
        if (activeForegroundPackage == packageName) return
        persistForegroundTime()
        activeForegroundPackage = packageName
    }

    private fun persistForegroundTime() {
        if (pendingForegroundMillis.isEmpty()) return
        pendingForegroundMillis.forEach { (pkg, millis) -> store.addObservedForegroundMillis(pkg, millis) }
        pendingForegroundMillis.clear()
        lastForegroundPersistAt = System.currentTimeMillis()
    }

    private fun selectedUsageMillis(): Long {
        if (!UsageReader(this).hasAccess()) return 0L
        val selectedPackages = store.selectedApps()
        val manager = getSystemService(USAGE_STATS_SERVICE) as UsageStatsManager
        val usageByPackage = runCatching {
            manager.queryUsageStats(UsageStatsManager.INTERVAL_DAILY, startOfDay(), System.currentTimeMillis())
                ?.filter { it.packageName in selectedPackages }
                ?.groupBy { it.packageName }
                ?.mapValues { (_, stats) -> stats.sumOf { it.totalTimeInForeground } }.orEmpty()
        }.getOrDefault(emptyMap())
        return selectedPackages.sumOf { pkg ->
            maxOf(usageByPackage[pkg] ?: 0L, store.observedForegroundMillis(pkg) + (pendingForegroundMillis[pkg] ?: 0L))
        }
    }

    private fun limitReached(): Boolean {
        if (!UsageReader(this).hasAccess()) return false
        return selectedUsageMillis() >= store.dailyLimitMinutes() * 60_000L
    }

    private fun enforceDirectAppLimit() {
        val now = System.currentTimeMillis()
        if (now - lastUsageCheckAt >= 5_000L) {
            lastUsageCheckAt = now
            if (limitReached()) blockCurrent()
        }
    }

    private fun blockCurrent(reason: String = "Daily limit reached") {
        val now = System.currentTimeMillis()
        if (now - lastBlockAt < 2_500L) return
        lastBlockAt = now
        persistBrowserTime()
        persistForegroundTime()
        activeForegroundPackage = null
        activeBrowserHost = null
        performGlobalAction(GLOBAL_ACTION_HOME)
        showReminder(reason, timeBasedSuggestion())
    }

    private fun timeBasedSuggestion(): String = when (Calendar.getInstance().get(Calendar.HOUR_OF_DAY)) {
        in 5..10 -> "Try a short walk outside or a gym session to start your day."
        in 11..15 -> "Take three slow breaths, then stretch or get a glass of water."
        in 16..20 -> "This could be a good time for a workout, a walk, or catching up with someone."
        else -> "Wind down: charge your phone away from bed and get ready for sleep."
    }

    private fun startOfDay(): Long = Calendar.getInstance().apply {
        set(Calendar.HOUR_OF_DAY, 0); set(Calendar.MINUTE, 0)
        set(Calendar.SECOND, 0); set(Calendar.MILLISECOND, 0)
    }.timeInMillis

    private fun showReminder(reason: String, suggestion: String) {
        val manager = getSystemService(NOTIFICATION_SERVICE) as NotificationManager
        val quietHours = Calendar.getInstance().get(Calendar.HOUR_OF_DAY) in 2..6
        val channel = if (quietHours) "break_reminders_quiet" else "break_reminders"
        if (Build.VERSION.SDK_INT >= 26) {
            val importance = if (quietHours) NotificationManager.IMPORTANCE_LOW else NotificationManager.IMPORTANCE_DEFAULT
            val notificationChannel = NotificationChannel(
                channel,
                if (quietHours) "Quiet-hour reminders" else "Daily limit suggestions",
                importance
            )
            if (quietHours) {
                notificationChannel.setSound(null, null)
                notificationChannel.enableVibration(false)
                notificationChannel.setVibrationPattern(longArrayOf(0L))
            }
            manager.createNotificationChannel(notificationChannel)
        }
        val notification = NotificationCompat.Builder(this, channel)
            .setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
            .setContentTitle(reason)
            .setContentText(suggestion)
            .setAutoCancel(true)
            .setSilent(quietHours)
            .build()
        runCatching { manager.notify(41, notification) }
    }

    override fun onInterrupt() = Unit

    override fun onDestroy() {
        if (::store.isInitialized) { persistBrowserTime(); persistForegroundTime() }
        handler.removeCallbacks(browserTicker)
        super.onDestroy()
    }
}
