package com.example.scrollpause.data

const val CHROME_PACKAGE = "com.android.chrome"
const val SAMSUNG_INTERNET_PACKAGE = "com.sec.android.app.sbrowser"
const val DAILY_LIMIT_MINUTES = 5
val REQUIRED_TARGET_PACKAGES = setOf("com.instagram.android", "com.google.android.youtube")
val BROWSER_PACKAGES = setOf(CHROME_PACKAGE, SAMSUNG_INTERNET_PACKAGE)

data class TrackedApp(val packageName: String, val name: String, val emoji: String, val browser: Boolean = false)

val trackedApps = listOf(
    TrackedApp("com.instagram.android", "Instagram", "📸"),
    TrackedApp("com.google.android.youtube", "YouTube", "▶️"),
    TrackedApp("com.zhiliaoapp.musically", "TikTok", "🎵"),
    TrackedApp("com.snapchat.android", "Snapchat", "👻"),
    TrackedApp(CHROME_PACKAGE, "Chrome · Instagram & YouTube", "🌐", browser = true),
    TrackedApp(SAMSUNG_INTERNET_PACKAGE, "Samsung Internet websites", "🌐", browser = true)
)
