package com.example.scrollpause.healer

import android.app.Application
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.DeleteOutline
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

private val Ink = Color(0xFF302B3F)
private val Plum = Color(0xFF5F526E)
private val Paper = Color(0xFFF8F6F1)
private val Lilac = Color(0xFFECE6F6)

class HealerActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val model = ViewModelProvider(this)[HealerViewModel::class.java]
        setContent {
            MaterialTheme(colorScheme = lightColorScheme(primary = Plum, background = Paper, surface = Color.White)) {
                HealerScreen(model, onBack = { finish() })
            }
        }
    }
}

internal data class HealerState(
    val turns: List<ChatTurn> = emptyList(),
    val availability: Availability = Availability(false, false),
    val pending: String = "",
    val preview: String = "",
    val status: String = "Checking models…",
    val error: String = "",
    val busy: Boolean = false,
    val useLaptop: Boolean = true,
    val cloudOrigin: String = ""
)

internal class HealerViewModel(application: Application) : AndroidViewModel(application) {
    private val engine = HealerEngine(application)
    private var cloudSession: CloudSession? = null
    private val mutable = MutableStateFlow(HealerState())
    val state = mutable.asStateFlow()

    init { refresh() }

    fun refresh() {
        if (mutable.value.busy) return
        viewModelScope.launch {
            val available = engine.availability()
            mutable.update { it.copy(availability = available, status = readyText(available, it.useLaptop)) }
        }
    }

    fun useLaptop(enabled: Boolean) {
        mutable.update { it.copy(useLaptop = enabled, status = readyText(it.availability, enabled)) }
    }

    fun connectCloud(address: String, accessCode: String) {
        if (mutable.value.busy) return
        mutable.update { it.copy(busy = true, error = "", status = "Signing in to Healer cloud…") }
        viewModelScope.launch {
            try {
                val session = CloudHealerClient.signIn(address, accessCode)
                cloudSession = session
                mutable.update { it.copy(cloudOrigin = session.origin, turns = emptyList(),
                    pending = "", preview = "", status = "Cloud Healer · signed in") }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                mutable.update { it.copy(status = readyText(it.availability, it.useLaptop),
                    error = "Could not sign in. Check your deployed HTTPS address and private access code.") }
            } finally {
                mutable.update { it.copy(busy = false) }
            }
        }
    }

    fun disconnectCloud() {
        if (mutable.value.busy) return
        cloudSession = null
        mutable.update { it.copy(cloudOrigin = "", turns = emptyList(), pending = "", preview = "",
            error = "", status = readyText(it.availability, it.useLaptop)) }
    }

    fun clear() {
        if (mutable.value.busy) return
        mutable.update { it.copy(turns = emptyList(), pending = "", preview = "", error = "") }
    }

    fun install(uri: Uri) {
        if (mutable.value.busy) return
        mutable.update { it.copy(busy = true, error = "", status = "Verifying and installing the offline model…") }
        viewModelScope.launch {
            try {
                engine.importModel(uri)
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                mutable.update { it.copy(error = error.message.orEmpty().take(180)) }
            } finally {
                mutable.update { it.copy(busy = false) }
            }
            refresh()
        }
    }

    fun send(value: String) {
        val prompt = value.trim()
        val before = mutable.value
        if (before.busy || prompt.isEmpty() || prompt.length > MAX_PROMPT) return
        mutable.update { it.copy(pending = prompt, preview = "", status = "Preparing your reply…", error = "", busy = true) }
        viewModelScope.launch {
            try {
                val reply = engine.reply(prompt, before.turns, before.useLaptop, cloudSession) { text, source ->
                    mutable.update { it.copy(preview = text, status = source) }
                }
                mutable.update {
                    it.copy(turns = (it.turns + ChatTurn(prompt, reply.text, reply.source)).takeLast(40),
                        pending = "", preview = "", status = reply.source)
                }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                mutable.update {
                    it.copy(pending = prompt, preview = "",
                        status = "Reply unavailable", error = "Healer couldn’t finish. Check the paired laptop or offline model and retry.")
                }
            } catch (_: LinkageError) {
                mutable.update {
                    it.copy(pending = prompt, preview = "", status = "Model unavailable",
                        error = "The offline runtime could not start on this device.")
                }
            } finally {
                mutable.update { it.copy(busy = false) }
            }
        }
    }

    private fun readyText(availability: Availability, preferLaptop: Boolean): String = when {
        cloudSession != null -> "Cloud Healer · signed in"
        availability.paired && preferLaptop -> "Paired laptop available"
        availability.offline -> "Qwen3 0.6B · ready on phone"
        else -> "Connect laptop or import a phone model"
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun HealerScreen(model: HealerViewModel, onBack: () -> Unit) {
    val state by model.state.collectAsState()
    var draft by remember { mutableStateOf("") }
    var showCloudSignIn by remember { mutableStateOf(false) }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) model.install(uri)
    }
    val listState = rememberLazyListState()
    val hasPending = state.pending.isNotBlank()
    val itemCount = state.turns.size + (if (hasPending) 1 else 0)
    LaunchedEffect(itemCount, state.preview.isNotBlank()) {
        if (itemCount > 0) listState.animateScrollToItem(itemCount)
    }
    Scaffold(
        containerColor = Paper,
        topBar = {
            TopAppBar(
                title = { Text("Healer", fontWeight = FontWeight.Bold, color = Ink) },
                navigationIcon = { IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back to LOCKIN") } },
                actions = {
                    IconButton(enabled = !state.busy, onClick = { model.refresh() }) { Icon(Icons.Default.Refresh, "Refresh connection") }
                    IconButton(enabled = !state.busy, onClick = { model.clear() }) { Icon(Icons.Default.DeleteOutline, "Clear chat") }
                },
                colors = TopAppBarDefaults.topAppBarColors(containerColor = Paper)
            )
        }
    ) { padding ->
        Column(Modifier.fillMaxSize().padding(padding).imePadding().padding(horizontal = 16.dp)) {
            Surface(shape = RoundedCornerShape(20.dp), color = Lilac) {
                Column(Modifier.fillMaxWidth().padding(14.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text("🧠", style = MaterialTheme.typography.headlineMedium)
                        Spacer(Modifier.width(10.dp))
                        Column(Modifier.weight(1f)) {
                            Text(state.status, color = Ink, fontWeight = FontWeight.SemiBold, style = MaterialTheme.typography.bodyMedium)
                            Text(if (state.cloudOrigin.isBlank()) "Uses your own devices. Chat history clears on close."
                                else "Messages and recent chat turns are processed by your cloud service. Chat clears on close.",
                                color = Plum, style = MaterialTheme.typography.bodySmall)
                        }
                    }
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text("Use paired laptop when connected", Modifier.weight(1f), color = Ink, style = MaterialTheme.typography.bodySmall)
                        Switch(checked = state.useLaptop, onCheckedChange = model::useLaptop, enabled = !state.busy)
                    }
                    if (!state.availability.offline) {
                        OutlinedButton(onClick = { picker.launch(arrayOf("*/*")) }, enabled = !state.busy) {
                            Text("Import offline model")
                        }
                    }
                    TextButton(enabled = !state.busy, onClick = {
                        if (state.cloudOrigin.isBlank()) showCloudSignIn = true else model.disconnectCloud()
                    }) { Text(if (state.cloudOrigin.isBlank()) "Sign in to cloud" else "Sign out of cloud") }
                }
            }
            LazyColumn(
                state = listState, modifier = Modifier.weight(1f).fillMaxWidth(),
                contentPadding = PaddingValues(vertical = 15.dp),
                verticalArrangement = Arrangement.spacedBy(14.dp)
            ) {
                item {
                    if (state.turns.isEmpty() && !hasPending) {
                        Text("How can I help you today?", style = MaterialTheme.typography.headlineSmall,
                            fontWeight = FontWeight.Medium, color = Ink, modifier = Modifier.padding(vertical = 18.dp))
                    }
                }
                items(state.turns) { turn ->
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        MessageBubble(turn.user, fromUser = true)
                        MessageBubble(turn.answer, fromUser = false, source = turn.source)
                    }
                }
                if (hasPending) item {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        MessageBubble(state.pending, fromUser = true)
                        if (state.preview.isNotBlank()) MessageBubble(state.preview, fromUser = false, source = state.status)
                        else if (state.busy) LinearProgressIndicator(Modifier.fillMaxWidth(.6f))
                    }
                }
            }
            if (state.error.isNotBlank()) {
                Text(state.error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
                if (hasPending) TextButton(enabled = !state.busy, onClick = { model.send(state.pending) }) { Text("Retry") }
            }
            Row(Modifier.fillMaxWidth().padding(bottom = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(
                    value = draft, onValueChange = { if (it.length <= MAX_PROMPT) draft = it },
                    modifier = Modifier.weight(1f), enabled = !state.busy,
                    placeholder = { Text("What's on your mind?") }, maxLines = 4,
                    shape = RoundedCornerShape(22.dp)
                )
                Spacer(Modifier.width(8.dp))
                FilledIconButton(enabled = draft.isNotBlank() && !state.busy, onClick = {
                    model.send(draft)
                    draft = ""
                }) { Icon(Icons.AutoMirrored.Filled.Send, "Send message") }
            }
        }
    }
    if (showCloudSignIn) {
        var address by remember { mutableStateOf("") }
        var accessCode by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { showCloudSignIn = false },
            title = { Text("Healer cloud") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text("Use the HTTPS address of your deployed Healer service. Signing in starts a new chat and enables cloud processing.")
                    OutlinedTextField(address, { address = it }, label = { Text("Cloud address") },
                        placeholder = { Text("https://…") }, singleLine = true)
                    OutlinedTextField(accessCode, { accessCode = it }, label = { Text("Private access code") },
                        visualTransformation = PasswordVisualTransformation(), singleLine = true)
                }
            },
            confirmButton = {
                TextButton(enabled = address.isNotBlank() && accessCode.isNotBlank(), onClick = {
                    model.connectCloud(address, accessCode)
                    accessCode = ""
                    showCloudSignIn = false
                }) { Text("Sign in") }
            },
            dismissButton = { TextButton(onClick = { showCloudSignIn = false }) { Text("Cancel") } }
        )
    }
}

@Composable
private fun MessageBubble(text: String, fromUser: Boolean, source: String = "") {
    Column(Modifier.fillMaxWidth(), horizontalAlignment = if (fromUser) Alignment.End else Alignment.Start) {
        Surface(
            modifier = Modifier.fillMaxWidth(if (fromUser) .83f else .94f),
            color = if (fromUser) Plum else Color.White,
            shape = RoundedCornerShape(18.dp)
        ) {
            Text(text, modifier = Modifier.padding(14.dp), color = if (fromUser) Color.White else Ink,
                style = MaterialTheme.typography.bodyMedium)
        }
        if (source.isNotBlank()) {
            Text(source, color = Plum, style = MaterialTheme.typography.labelSmall,
                modifier = Modifier.padding(start = 6.dp, top = 3.dp))
        }
    }
}
