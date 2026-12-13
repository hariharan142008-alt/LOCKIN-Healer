package com.example.scrollpause

import android.content.Intent
import android.content.Context
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import com.example.scrollpause.data.LocalStore
import com.example.scrollpause.data.EncryptedBlocklistStore
import com.example.scrollpause.data.UsageReader
import com.example.scrollpause.data.BROWSER_PACKAGES
import com.example.scrollpause.data.REQUIRED_TARGET_PACKAGES
import com.example.scrollpause.data.trackedApps
import com.example.scrollpause.healer.HealerActivity
import kotlinx.coroutines.launch
import java.util.concurrent.TimeUnit

private val Ink = Color(0xFF20233B)
private val Muted = Color(0xFF777B92)
private val Purple = Color(0xFF6258D8)
private val Canvas = Color(0xFFF7F7FB)

class MainActivity : ComponentActivity() {
    private lateinit var store: LocalStore
    private lateinit var usage: UsageReader
    private val refresh = mutableIntStateOf(0)
    private val notificationPermission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { refresh.value++ }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        store = LocalStore(this); usage = UsageReader(this)
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            notificationPermission.launch(android.Manifest.permission.POST_NOTIFICATIONS)
        }
        setContent {
            MaterialTheme(colorScheme = lightColorScheme(primary = Purple, background = Canvas, surface = Color.White)) {
                ScrollPauseApp(store, usage, refresh.intValue,
                    onRefresh = { refresh.intValue++ },
                    onUsageSettings = { openUsageSettings() },
                    onAccessibilitySettings = { startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) },
                    onClear = { store.clearUsageHistory(); refresh.intValue++ })
            }
        }
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.RESUMED) {
                while (true) { refresh.intValue++; kotlinx.coroutines.delay(5_000) }
            }
        }
    }

    private fun openUsageSettings() {
        val intent = Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS)
        runCatching { startActivity(intent) }.onFailure {
            startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName")))
        }
    }
}

@Composable
private fun ScrollPauseApp(
    store: LocalStore,
    usageReader: UsageReader,
    refreshKey: Int,
    onRefresh: () -> Unit,
    onUsageSettings: () -> Unit,
    onAccessibilitySettings: () -> Unit,
    onClear: () -> Unit
) {
    var page by remember { mutableStateOf("Today") }
    val selected = store.selectedApps()
    val context = LocalContext.current
    val encryptedRules = remember(context) { EncryptedBlocklistStore(context) }
    val blockedDomains = remember(refreshKey) { encryptedRules.domains().sorted() }
    val usageAccess = usageReader.hasAccess()
    val appTimes = remember(refreshKey, usageAccess) { if (usageAccess) usageReader.todayMillis() else emptyMap() }
    val selectedTime = selected.sumOf { packageName ->
        maxOf(appTimes[packageName] ?: 0L, store.observedForegroundMillis(packageName))
    }
    val limitReached = selectedTime >= store.dailyLimitMinutes() * 60_000L
    val totalScrolls = selected.sumOf { store.scrollCount(it) }
    var showClearConfirm by remember { mutableStateOf(false) }
    var pendingBrowserPackage by remember { mutableStateOf<String?>(null) }
    var pastedDomain by remember { mutableStateOf("") }
    var blocklistMessage by remember { mutableStateOf("") }

    Scaffold(containerColor = Canvas, bottomBar = {
        NavigationBar(containerColor = Color.White) {
            listOf("Today" to Icons.Default.Home, "Apps" to Icons.Default.Apps, "Settings" to Icons.Default.Settings).forEach { (label, icon) ->
                NavigationBarItem(selected = page == label, onClick = { page = label }, icon = { Icon(icon, null) }, label = { Text(label) })
            }
            NavigationBarItem(selected = false,
                onClick = { context.startActivity(Intent(context, HealerActivity::class.java)) },
                icon = { Icon(Icons.Default.AutoAwesome, null) }, label = { Text("Healer") })
        }
    }) { padding ->
        LazyColumn(Modifier.fillMaxSize().padding(padding).padding(horizontal = 20.dp), contentPadding = PaddingValues(top = 24.dp, bottom = 28.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
            item {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
                    Column {
                        Text("LOCKIN", fontSize = 27.sp, fontWeight = FontWeight.Bold, color = Ink)
                        Text(when (page) { "Apps" -> "Choose what to keep an eye on"; "Settings" -> "Your phone, your choices"; else -> "A little more space to focus" }, color = Muted)
                    }
                    Surface(shape = RoundedCornerShape(50), color = Color(0xFFEAE8FF)) { Text("LOCAL ONLY", Modifier.padding(horizontal = 12.dp, vertical = 7.dp), color = Purple, fontSize = 11.sp, fontWeight = FontWeight.Bold) }
                }
            }
            when (page) {
                "Apps" -> {
                    item { Text("TRACKED APPS", color = Muted, fontSize = 12.sp, fontWeight = FontWeight.Bold) }
                    items(trackedApps) { app ->
                        val installed = remember(app.packageName) { runCatching { app.packageName.let { pkg ->
                            @Suppress("DEPRECATION")
                            context.packageManager.getApplicationInfo(pkg, 0)
                        } }.isSuccess }
                        val label = if (app.browser) app.name else remember(app.packageName, installed) { if (installed) runCatching {
                            @Suppress("DEPRECATION")
                            context.packageManager.getApplicationLabel(context.packageManager.getApplicationInfo(app.packageName, 0)).toString()
                        }.getOrDefault(app.name) else app.name }
                        Surface(shape = RoundedCornerShape(20.dp), color = Color.White) {
                            Row(Modifier.fillMaxWidth().padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                                Text(app.emoji, fontSize = 25.sp)
                                Column(Modifier.weight(1f).padding(start = 12.dp)) {
                                    Text(label, color = Ink, fontWeight = FontWeight.SemiBold)
                                    Text(when {
                                        !installed -> "Not installed on this phone"
                                        app.browser && !store.browserDetectionAccepted(app.packageName) -> "Opt in to detect these sites"
                                        app.browser -> "Whole browser counts · 5-minute shared limit"
                                        app.packageName in REQUIRED_TARGET_PACKAGES -> "Always included · whole-app time"
                                        else -> "Whole-app time and observed scroll signals"
                                    }, color = Muted, fontSize = 12.sp)
                                }
                                Switch(checked = app.packageName in selected, enabled = installed && app.packageName !in REQUIRED_TARGET_PACKAGES, onCheckedChange = { enabled ->
                                    if (app.browser && enabled && !store.browserDetectionAccepted(app.packageName)) pendingBrowserPackage = app.packageName
                                    else { store.setSelected(app.packageName, enabled); onRefresh() }
                                })
                            }
                        }
                    }
                    item { InfoCard("What gets measured", "The 5-minute limit always includes Instagram and YouTube app time. A scroll signal is an estimate, not proof that a Reel or Short was watched. If you opt in to a browser, all time in that browser counts toward the same limit, including unrelated sites. Instagram and YouTube site matching is an extra feature and may depend on the browser.") }
                }
                "Settings" -> {
                    item { SectionTitle("Fixed daily limit") }
                    item {
                        Surface(shape = RoundedCornerShape(20.dp), color = Color.White) {
                            Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                                Text("5 minutes per day", fontSize = 23.sp, fontWeight = FontWeight.Bold, color = Ink)
                                Text("The 5-minute limit is shared by the selected apps and any opted-in browser as a whole. Accessibility and Usage Access must stay enabled for time tracking and blocking.", color = Muted, fontSize = 13.sp)
                            }
                        }
                    }
                    item { InfoCard("Quiet hours · 2:00–7:00 AM", "LOCKIN reminders stay silent during these hours. The 5-minute limit and blocking remain active.") }
                    item { SectionTitle("Permissions") }
                    item { PermissionCard("Usage access", "Reads daily time totals for the apps you select.", usageAccess, "Open settings", onUsageSettings) }
                    item { PermissionCard("Scroll tracking and blocking", "Accessibility access measures selected app and opted-in browser foreground time, estimates scroll signals, and returns a selected app to Home at the shared limit. Browser site matching and custom website rules also depend on the address bar being readable.", isAccessibilityEnabled(context), "Accessibility settings", onAccessibilitySettings) }
                    item { SectionTitle("Encrypted website rules") }
                    item {
                        Surface(shape = RoundedCornerShape(20.dp), color = Color.White) {
                            Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                                Text("Paste a website URL or domain. LOCKIN saves only its host and blocks that host and its subdomains in selected, opted-in browsers.", color = Muted, fontSize = 13.sp)
                                OutlinedTextField(value = pastedDomain, onValueChange = { pastedDomain = it }, modifier = Modifier.fillMaxWidth(), label = { Text("Website URL or domain") }, singleLine = true, keyboardOptions = androidx.compose.foundation.text.KeyboardOptions(autoCorrectEnabled = false))
                                Button(onClick = {
                                    runCatching { encryptedRules.add(pastedDomain) }
                                        .onSuccess { domain -> pastedDomain = ""; blocklistMessage = "$domain saved to the encrypted blocklist."; onRefresh() }
                                        .onFailure { error -> blocklistMessage = error.message ?: "Could not save this rule." }
                                }, enabled = pastedDomain.isNotBlank(), modifier = Modifier.fillMaxWidth()) { Text("Save blocked site") }
                                if (blocklistMessage.isNotBlank()) Text(blocklistMessage, color = Muted, fontSize = 12.sp)
                                if (encryptedRules.hasUnreadableRules()) Text("The encrypted rules cannot be read. For safety, opted-in browser pages will be blocked until the app data is repaired.", color = Color(0xFF9B3C3C), fontSize = 12.sp)
                                if (blockedDomains.isEmpty()) Text("No custom sites added yet.", color = Muted, fontSize = 12.sp)
                                blockedDomains.forEach { domain -> Text("• $domain", color = Ink, fontWeight = FontWeight.Medium) }
                                Text("Rules are encrypted with Android Keystore and have no remove button in LOCKIN. Android’s Clear storage or uninstall can still erase them. Browser blocking needs that browser selected in Apps and Accessibility enabled.", color = Muted, fontSize = 12.sp, lineHeight = 17.sp)
                            }
                        }
                    }
                    item { SectionTitle("Adult website filtering") }
                    item { InfoCard("Use supervised device controls", "For broader adult-site filtering, ask a parent or guardian to set Family Link → Controls → Google Chrome and Web → Try to block explicit sites or Only allow approved sites, and keep SafeSearch filtered. No filter catches everything.") }
                    item { InfoCard("Incognito and Secret mode", "A supervised Google account turns off Incognito in Chrome. LOCKIN cannot disable private browsing in every browser; ask your parent or guardian to restrict other browsers too.") }
                    item { SectionTitle("Android limits") }
                    item { InfoCard("This app cannot lock itself in place", "Android still lets the phone owner turn off Accessibility or Usage Access, change browsers, clear app data, or uninstall the app. Device-level restrictions need a parent or administrator to set them up.") }
                    item {
                        OutlinedButton(onClick = { showClearConfirm = true }, modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(16.dp)) {
                            Icon(Icons.Default.DeleteOutline, null); Spacer(Modifier.width(8.dp)); Text("Clear usage history")
                        }
                    }
                }
                else -> {
                    item {
                        Surface(shape = RoundedCornerShape(26.dp), color = Ink) {
                            Column(Modifier.fillMaxWidth().padding(22.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                                Text("TODAY · SELECTED APPS", color = Color(0xFFBFC2E9), fontSize = 12.sp, fontWeight = FontWeight.Bold)
                                Text(formatDuration(selectedTime), color = Color.White, fontSize = 42.sp, fontWeight = FontWeight.Bold)
                                Text("Fixed 5-minute daily limit · app time is not Reels-only", color = Color(0xFFD9DAEE), fontSize = 12.sp)
                                HorizontalDivider(color = Color(0xFF4A4D68))
                                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                    Column { Text("Reels/Shorts scroll signals*", color = Color(0xFFBFC2E9), fontSize = 12.sp); Text("$totalScrolls", color = Color.White, fontSize = 22.sp, fontWeight = FontWeight.SemiBold) }
                                    Column(horizontalAlignment = Alignment.End) { Text("Limit status", color = Color(0xFFBFC2E9), fontSize = 12.sp); Text(if (limitReached) "Reached" else "${store.dailyLimitMinutes()} min", color = Color.White, fontSize = 18.sp, fontWeight = FontWeight.SemiBold) }
                                }
                            }
                        }
                    }
                    if (!usageAccess) item {
                        PermissionCard("Turn on usage access", "Needed for time totals and daily limits. Android will ask you to allow access in Settings.", false, "Open settings", onUsageSettings)
                    }
                    item { InfoCard(if (limitReached) "Daily limit reached" else "A good next step", if (limitReached) timeBasedSuggestion() else "${timeBasedSuggestion()} You have ${formatDuration(store.dailyLimitMinutes() * 60_000L - selectedTime)} left today.") }
                    item { InfoCard("Reels/Shorts counter estimate", "This counts accessible scroll events in selected apps and detected websites. Android and the apps do not reliably identify every video, so this is not an exact watch count.") }
                    item { InfoCard("Your data stays on this device", "App totals, site time, scroll signals, and settings stay on this phone. Browser hosts are checked temporarily and not saved or sent.") }
                    item { OutlinedButton(onClick = { page = "Apps" }, modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(16.dp)) { Icon(Icons.Default.Tune, null); Spacer(Modifier.width(8.dp)); Text("Choose tracked apps") } }
                }
            }
        }
    }
    if (showClearConfirm) AlertDialog(
        onDismissRequest = { showClearConfirm = false },
        title = { Text("Clear usage history?") },
        text = { Text("This clears saved scroll and website-time counts. Your encrypted website rules and the fixed 5-minute limit stay in place. Android system Clear storage or uninstall can still erase app data.") },
        confirmButton = { TextButton(onClick = { showClearConfirm = false; onClear() }) { Text("Clear history") } },
        dismissButton = { TextButton(onClick = { showClearConfirm = false }) { Text("Cancel") } }
    )
    if (pendingBrowserPackage != null) AlertDialog(
        onDismissRequest = { pendingBrowserPackage = null },
        title = { Text("Allow website detection?") },
        text = { Text("With Accessibility access enabled, opting in measures all foreground time in ${trackedApps.firstOrNull { it.packageName == pendingBrowserPackage }?.name ?: "this browser"}. Any page in this browser counts toward the fixed 5-minute shared limit, and LOCKIN can return the whole browser to Home when the limit is reached. This includes unrelated browsing. It also checks the address bar when available for Instagram, YouTube, and your encrypted blocked-site rules. The current host is checked temporarily, not saved or sent; other site names are not retained.") },
        confirmButton = { TextButton(onClick = {
            val browser = pendingBrowserPackage ?: return@TextButton
            pendingBrowserPackage = null
            store.acceptBrowserDetection(browser)
            store.setSelected(browser, true)
            onRefresh()
        }) { Text("Allow and select") } },
        dismissButton = { TextButton(onClick = { pendingBrowserPackage = null }) { Text("Not now") } }
    )
}

@Composable private fun SectionTitle(text: String) { Text(text, fontWeight = FontWeight.Bold, fontSize = 17.sp, color = Ink) }
@Composable private fun InfoCard(title: String, body: String) {
    Surface(shape = RoundedCornerShape(20.dp), color = Color(0xFFEDEBFF)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
            Text(title, color = Ink, fontWeight = FontWeight.SemiBold)
            Text(body, color = Color(0xFF5D5F7C), fontSize = 13.sp, lineHeight = 19.sp)
        }
    }
}
@Composable private fun PermissionCard(title: String, body: String, enabled: Boolean, action: String, onClick: () -> Unit) {
    Surface(shape = RoundedCornerShape(20.dp), color = Color.White) {
        Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(if (enabled) Icons.Default.CheckCircle else Icons.Default.Info, null, tint = if (enabled) Color(0xFF2E8B68) else Purple)
                Text(title, Modifier.padding(start = 9.dp), fontWeight = FontWeight.SemiBold, color = Ink)
            }
            Text(body, color = Muted, fontSize = 13.sp, lineHeight = 18.sp)
            TextButton(onClick = onClick, contentPadding = PaddingValues(0.dp)) { Text(if (enabled) "Manage access" else action) }
        }
    }
}

private fun formatDuration(ms: Long): String {
    val minutes = TimeUnit.MILLISECONDS.toMinutes(ms.coerceAtLeast(0))
    val hours = minutes / 60
    return if (hours > 0) "${hours}h ${minutes % 60}m" else "${minutes}m"
}

private fun timeBasedSuggestion(): String {
    val hour = java.util.Calendar.getInstance().get(java.util.Calendar.HOUR_OF_DAY)
    return when (hour) {
        in 5..10 -> "Try a short walk outside or a gym session to start your day."
        in 11..15 -> "Take three slow breaths, then stretch or get a glass of water."
        in 16..20 -> "This could be a good time for a workout, a walk, or catching up with someone."
        else -> "Wind down: charge your phone away from bed and get ready for sleep."
    }
}

private fun isAccessibilityEnabled(context: Context): Boolean {
    val service = "${context.packageName}/${com.example.scrollpause.service.ScrollAccessibilityService::class.java.name}"
    val enabled = Settings.Secure.getString(context.contentResolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES).orEmpty()
    return enabled.split(':').any { it.equals(service, ignoreCase = true) }
}
