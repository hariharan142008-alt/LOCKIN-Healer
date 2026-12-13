package com.example.scrollpause.healer

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.Proxy
import java.net.URI
import java.net.URL

internal class CloudSession(val origin: String, val token: String)

internal object CloudHealerClient {
    private fun originOf(address: String): String {
        val uri = URI(address.trim())
        val host = uri.host.orEmpty()
        require(uri.scheme == "https" && host.isNotBlank() &&
            host.matches(Regex("[A-Za-z0-9.-]+")) && uri.userInfo == null &&
            uri.port in listOf(-1, 443) && uri.path.orEmpty() in listOf("", "/") &&
            uri.query == null && uri.fragment == null) {
            "Enter the HTTPS address of your own Healer cloud service."
        }
        return "https://" + host.lowercase()
    }

    private fun open(origin: String, path: String): HttpURLConnection =
        (URL(origin + path).openConnection(Proxy.NO_PROXY) as HttpURLConnection).apply {
            connectTimeout = 5000
            readTimeout = 90000
            instanceFollowRedirects = false
            useCaches = false
        }

    private fun HttpURLConnection.post(body: JSONObject) {
        val bytes = body.toString().toByteArray(Charsets.UTF_8)
        requestMethod = "POST"
        doOutput = true
        setRequestProperty("Content-Type", "application/json")
        setFixedLengthStreamingMode(bytes.size)
        outputStream.use { it.write(bytes) }
    }

    suspend fun signIn(address: String, accessCode: String): CloudSession = withContext(Dispatchers.IO) {
        val origin = originOf(address)
        require(accessCode.length in 32..128) { "Enter your cloud access code." }
        val connection = open(origin, "/api/login")
        try {
            connection.post(JSONObject().put("client", "android").put("code", accessCode))
            check(connection.responseCode == 200) { "Could not sign in to this Healer cloud service." }
            val response = connection.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
            require(response.length <= 2000)
            val token = JSONObject(response).getString("session")
            require(token.matches(Regex("\\d{10}\\.[a-f0-9]{32}\\.[a-f0-9]{64}"))) { "Invalid cloud session." }
            CloudSession(origin, token)
        } finally {
            connection.disconnect()
        }
    }

    fun reply(session: CloudSession, prompt: String, turns: List<ChatTurn>,
              progress: (String, String) -> Unit): HealerReply {
        val connection = open(session.origin, "/api/chat")
        try {
            connection.setRequestProperty("Authorization", "Bearer " + session.token)
            val selected = JSONArray()
            recentTurns(turns, 6000).forEach { selected.put(JSONArray().put(it.user).put(it.answer)) }
            connection.post(JSONObject().put("prompt", prompt).put("history", selected))
            check(connection.responseCode == 200) { "Cloud Healer is unavailable. Sign in again if needed." }
            connection.inputStream.bufferedReader(Charsets.UTF_8).use { reader ->
                var received = 0
                while (true) {
                    val line = reader.readLine() ?: break
                    received += line.length
                    check(line.length <= 32_000 && received <= 1_000_000)
                    val data = JSONObject(line)
                    if (data.optBoolean("error")) error("Cloud Healer could not finish.")
                    val text = data.getString("text")
                    if (data.optBoolean("done")) {
                        return HealerReply(text, data.optString("source", "Qwen · cloud"))
                    }
                    progress(text, "Qwen · cloud")
                }
            }
            error("Cloud Healer disconnected.")
        } finally {
            connection.disconnect()
        }
    }
}
