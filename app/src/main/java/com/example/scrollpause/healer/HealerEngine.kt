package com.example.scrollpause.healer

import android.content.Context
import android.net.Uri
import com.google.ai.edge.litertlm.Backend
import com.google.ai.edge.litertlm.Contents
import com.google.ai.edge.litertlm.ConversationConfig
import com.google.ai.edge.litertlm.Engine
import com.google.ai.edge.litertlm.EngineConfig
import com.google.ai.edge.litertlm.Message
import com.google.ai.edge.litertlm.SamplerConfig
import com.google.ai.edge.litertlm.ThinkingConfig
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.Proxy
import java.net.URL
import java.security.MessageDigest
import java.time.LocalDateTime
import java.util.Locale

internal const val MAX_PROMPT = 2000
internal data class ChatTurn(val user: String, val answer: String, val source: String)
internal data class HealerReply(val text: String, val source: String)
internal data class Availability(val paired: Boolean, val offline: Boolean)

internal class HealerEngine(private val context: Context) {
    private val directory = File(context.filesDir, "healer")
    private val model = File(directory, "Qwen3-0.6B.litertlm")
    private val pair = File(directory, "pair")

    private fun offlineReady() = model.isFile && model.length() == MODEL_SIZE
    private fun token(): String? = runCatching { pair.readText().trim() }.getOrNull()
        ?.takeIf { it.matches(Regex("[0-9a-f]{64}")) }

    suspend fun availability(): Availability = withContext(Dispatchers.IO) {
        Availability(laptopReady(), offlineReady())
    }

    suspend fun importModel(uri: Uri) = withContext(Dispatchers.IO) {
        directory.mkdirs()
        val temporary = File(directory, "model-import.part")
        try {
            val digest = MessageDigest.getInstance("SHA-256")
            var total = 0L
            val input = context.contentResolver.openInputStream(uri)
                ?: error("Could not open the selected model file.")
            input.use { source ->
                temporary.outputStream().buffered().use { target ->
                    val buffer = ByteArray(128 * 1024)
                    while (true) {
                        val count = source.read(buffer)
                        if (count < 0) break
                        total += count
                        require(total <= MODEL_SIZE) { "Select the supported Qwen3 0.6B model file." }
                        digest.update(buffer, 0, count)
                        target.write(buffer, 0, count)
                    }
                }
            }
            require(total == MODEL_SIZE && digest.digest().joinToString("") { "%02x".format(it) } == MODEL_SHA) {
                "The selected file does not match the supported Qwen3 model."
            }
            check(temporary.renameTo(model)) { "Could not install the offline model." }
        } finally {
            temporary.delete()
        }
    }

    suspend fun reply(
        prompt: String, turns: List<ChatTurn>, useLaptop: Boolean,
        cloud: CloudSession?,
        progress: (String, String) -> Unit
    ): HealerReply = withContext(Dispatchers.IO) {
        supportReply(prompt)?.let { return@withContext HealerReply(it, "Support guidance") }
        if (cloud != null) {
            try {
                return@withContext CloudHealerClient.reply(cloud, prompt, turns, progress)
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                progress("", "Cloud unavailable · trying local models")
            }
        }
        if (useLaptop && laptopReady()) {
            try {
                return@withContext laptopReply(prompt, turns, progress)
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                progress("", "Trying the phone model")
            }
        }
        quickReply(prompt, turns)?.let { return@withContext HealerReply(it, "Study tools · phone") }
        if (!offlineReady()) {
            error("The offline model isn’t installed. Import it or connect your paired laptop.")
        }
        progress("", "Loading Qwen3 0.6B")
        val engine = Engine(EngineConfig(
            modelPath = model.absolutePath,
            backend = Backend.CPU(threadCount = 4),
            maxNumTokens = 1024,
            cacheDir = context.cacheDir.absolutePath
        ))
        engine.initialize()
        engine.use { loaded ->
            val history = recentTurns(turns, 1200).flatMap {
                listOf(Message.user(it.user), Message.model(it.answer))
            }
            val config = ConversationConfig(
                systemInstruction = Contents.of(PHONE_SYSTEM + "\nLocal time: " + LocalDateTime.now()),
                initialMessages = history,
                samplerConfig = SamplerConfig(topK = 20, topP = .8, temperature = .35),
                automaticToolCalling = false,
                maxOutputToken = 160,
                thinkingConfig = ThinkingConfig(enableThinking = false, thinkingTokenBudget = 0)
            )
            loaded.createConversation(config).use { conversation ->
                val result = StringBuilder()
                conversation.sendMessageAsync(prompt.take(MAX_PROMPT)).collect { message ->
                    result.append(message.toString())
                    progress(result.toString(), "Qwen3 0.6B · phone")
                }
                val answer = result.toString().trim()
                check(answer.isNotBlank()) { "The phone model returned no answer." }
                HealerReply(answer, "Qwen3 0.6B · phone")
            }
        }
    }

    private fun connection(path: String, key: String): HttpURLConnection =
        (URL("http://127.0.0.1:8765$path").openConnection(Proxy.NO_PROXY) as HttpURLConnection).apply {
            connectTimeout = 1500
            readTimeout = 75000
            instanceFollowRedirects = false
            useCaches = false
            setRequestProperty("Authorization", "Bearer $key")
        }

    private fun laptopReady(): Boolean {
        val key = token() ?: return false
        val connection = connection("/status", key)
        return try {
            connection.readTimeout = 1500
            connection.responseCode == 200
        } catch (_: Exception) {
            false
        } finally {
            connection.disconnect()
        }
    }

    private fun laptopReply(prompt: String, turns: List<ChatTurn>, progress: (String, String) -> Unit): HealerReply {
        val connection = connection("/chat", token() ?: error("Pair this phone first."))
        try {
            val history = JSONArray()
            recentTurns(turns, 4500).forEach {
                history.put(JSONArray().put(it.user).put(it.answer))
            }
            val body = JSONObject().put("prompt", prompt).put("history", history)
                .toString().toByteArray(Charsets.UTF_8)
            connection.requestMethod = "POST"
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/json")
            connection.setFixedLengthStreamingMode(body.size)
            connection.outputStream.use { it.write(body) }
            check(connection.responseCode == 200) { "The laptop is unavailable." }
            connection.inputStream.bufferedReader(Charsets.UTF_8).use { reader ->
                var received = 0
                while (true) {
                    val line = reader.readLine() ?: break
                    received += line.length
                    check(line.length <= 32_000 && received <= 1_000_000)
                    val message = JSONObject(line)
                    if (message.optBoolean("error")) error("The laptop model is unavailable.")
                    val text = message.getString("text")
                    if (message.optBoolean("done")) {
                        return HealerReply(text, message.optString("source", "Laptop"))
                    }
                    progress(text, "Qwen · laptop")
                }
            }
            error("The laptop disconnected.")
        } finally {
            connection.disconnect()
        }
    }

    companion object {
        private const val MODEL_SIZE = 613722264L
        private const val MODEL_SHA = "c5f39b4191926786c3e6668b62af4d6eb15248dfc7a5348252a9b406f33f2108"
        private const val PHONE_SYSTEM = """You are Healer, an AI study and focus assistant in LOCKIN.
Answer directly using the user's facts and recent conversation. Understand short messages, informal language and typos. Give practical, specific advice when requested. Explain concepts accurately; say when unsure.
If they are venting, acknowledge the actual concern and avoid unsolicited questions and advice. Encourage rest and trusted people. Never diagnose, provide treatment or encourage harm, shame, extreme dieting, age-restricted activities or secrecy from trusted adults. In danger, point to emergency services and a trusted adult.
You have no web access or external tools. Never claim to have done an action. Be brief, warm and honest."""
    }
}

internal fun recentTurns(turns: List<ChatTurn>, limit: Int): List<ChatTurn> {
    var remaining = limit
    return turns.takeLast(6).asReversed().takeWhile {
        remaining -= it.user.length + it.answer.length
        remaining >= 0
    }.asReversed()
}

private fun supportReply(text: String): String? {
    val normalized = text.lowercase(Locale.ROOT).replace(Regex("[^\\p{L}\\p{N} ]"), " ")
        .replace(Regex("\\s+"), " ")
    if (Regex("\\b(suicide|suicidal|self harm|kill myself|hurt myself|end my life|want to die|want to disappear|don t want to (?:live|be alive)|do not want to (?:live|be alive)|no reason to live|overdose|unsafe at home|in immediate danger)\\b").containsMatchIn(normalized)) {
        return "If you or someone else may be in immediate danger, call your local emergency services now. Tell a trusted adult or someone nearby who can help. If it is safe, go to where a trusted person is. You can say: “I need help right now. Can you stay with me while we get help?”"
    }
    if (Regex("\\b(abuse|bullied|bullying|sexual assault|eating disorder|starve|purge|stop eating|diagnose|dosage|medication|depression|panic attack|hallucinating|i hate myself|feel hopeless)\\b").containsMatchIn(normalized)) {
        return "This deserves support from a person who can understand the full situation. Talk to a trusted adult, school counselor, or health professional. You can say: “I’m having a hard time and could use some help.”"
    }
    return null
}

private fun quickReply(prompt: String, turns: List<ChatTurn>): String? {
    val text = prompt.lowercase(Locale.ROOT).replace(Regex("\\b(tommorow|tomorow|tommorrow|tmrw)\\b"), "tomorrow")
        .replace(Regex("(\\d)(?=units?\\b|chapters?\\b)"), "$1 ")
    if (text.matches(Regex("(hi|hey|hello)[.! ]*"))) return "Hi, I’m Healer. How can I help?"
    if (text.matches(Regex("(what can you do|how can you help(?: me)?|who are you)[.!? ]*"))) {
        return "I can explain concepts, help you prepare for exams, quiz you, draft messages, and talk through everyday stress and focus. I run on your phone or your paired laptop."
    }
    if (text.startsWith("context only")) return "Got it. I’ll use that background when you send your question."
    val wantsPlan = Regex("\\b(what (?:to|should i|can i) do|help me|make (?:a|me a) plan|study plan)\\b").containsMatchIn(text)
    val facts = if (wantsPlan && !Regex("\\b(exam|test|quiz)\\b").containsMatchIn(text))
        (turns.lastOrNull()?.user.orEmpty() + " " + text).lowercase(Locale.ROOT).replace("tommorow", "tomorrow") else text
    val exam = Regex("\\b(exam|test|quiz)\\s+(?:is\\s+)?(tomorrow|today)\\b").find(facts)
    val left = Regex("\\b(\\d+|one|two|three|four|five)\\s*(units?|chapters?)\\s+(?:still\\s+)?(?:left|remaining|unread)\\b").find(facts)
    if (exam != null && left != null && !Regex("\\b(just listen|no advice|context only)\\b").containsMatchIn(text)) {
        val count = left.groupValues[1]
        val items = left.groupValues[2].removeSuffix("s") + if (count == "1" || count == "one") "" else "s"
        val summary = "Your " + exam.groupValues[1] + " is " + exam.groupValues[2] + ", and you have $count $items left."
        val hour = LocalDateTime.now().hour
        if (hour >= 23 || hour < 5) {
            return "$summary Scan the summaries and likely questions for 10 minutes, mark the highest-priority material, then sleep. If you have time before the exam, start with those marked topics and test what you remember."
        }
        return "$summary Start with the material most likely to be tested. Skim the main ideas, work a representative question, and then cover the next topic. Finish by recalling the key points with your notes closed."
    }
    return null
}
