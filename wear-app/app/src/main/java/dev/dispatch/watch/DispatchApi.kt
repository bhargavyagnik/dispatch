package dev.dispatch.watch

import kotlinx.coroutines.*
import okhttp3.*
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit

data class Agent(val slug: String, val name: String, val color: String)
data class Task(val id: String, val text: String, val agent: String, val status: String,
                val simulated: Boolean, val summary: String) {
    val done get() = status == "completed" || status == "failed"
}

object DispatchApi {
    private val client = OkHttpClient.Builder().callTimeout(12, TimeUnit.SECONDS)
        .retryOnConnectionFailure(false).build()

    private suspend fun request(path: String, payload: JSONObject? = null): String = withContext(Dispatchers.IO) {
        check(Config.ready) { "Configure local.properties and reinstall" }
        val builder = Request.Builder().url(Config.url + "/rest/v1/" + path)
            .header("apikey", Config.anon)
        if (Config.anon.startsWith("ey")) builder.header("Authorization", "Bearer " + Config.anon)
        payload?.let { builder.post(it.toString().toRequestBody("application/json".toMediaType())) }
        client.newCall(builder.build()).execute().use {
            check(it.isSuccessful) {
                if (it.code in listOf(401,403)) "Check device key" else "Server error ${it.code}"
            }
            it.body!!.string()
        }
    }

    suspend fun agents(): List<Agent> {
        val rows = JSONArray(request("agents?select=slug,display_name,color&enabled=eq.true&order=sort"))
        return List(rows.length()) { i ->
            val row = rows.getJSONObject(i)
            Agent(row.getString("slug"),row.getString("display_name"),row.getString("color"))
        }
    }

    private fun task(body: String): Task {
        val row = if (body.trimStart().startsWith("[")) JSONArray(body).getJSONObject(0) else JSONObject(body)
        val agent = if (row.isNull("routed_agent")) row.optString("requested_agent","auto") else row.getString("routed_agent")
        return Task(row.getString("id"),row.getString("transcript"),agent,row.getString("status"),
            row.optBoolean("simulated"),if (row.isNull("summary")) "" else row.getString("summary"))
    }

    suspend fun send(text: String, agent: String) = task(request("rpc/dispatch_task",
        JSONObject().put("p_device_key",Config.device).put("p_transcript",text)
            .put("p_agent",agent).put("p_source","watch")))

    suspend fun poll(id: String) = task(request("tasks?id=eq.$id&select=id,transcript,requested_agent,routed_agent,status,simulated,summary"))
    suspend fun latest(id: String) = JSONArray(request("task_events?task_id=eq.$id&select=message&order=id.desc&limit=1"))
        .optJSONObject(0)?.optString("message").orEmpty()

    // Socket messages only wake the REST loop. Polling remains authoritative.
    suspend fun listen(id: String, wake: () -> Unit) {
        val url = Config.url.replaceFirst("https://","wss://") + "/realtime/v1/websocket?apikey=${Config.anon}&vsn=1.0.0"
        val topic = "realtime:watch-$id"
        fun frame(channel: String, event: String, payload: JSONObject, ref: Int) =
            JSONObject().put("topic",channel).put("event",event).put("payload",payload).put("ref",ref.toString()).toString()
        val socket = client.newWebSocket(Request.Builder().url(url).build(),object: WebSocketListener() {
            override fun onOpen(webSocket: WebSocket,response: Response) {
                val filter = JSONObject().put("event","UPDATE").put("schema","public").put("table","tasks").put("filter","id=eq.$id")
                val config = JSONObject().put("postgres_changes",JSONArray().put(filter))
                val payload = JSONObject().put("config",config)
                if (Config.anon.startsWith("ey")) payload.put("access_token",Config.anon)
                webSocket.send(frame(topic,"phx_join",payload,1))
            }
            override fun onMessage(webSocket: WebSocket,text: String) {
                if (runCatching { JSONObject(text).optString("event") }.getOrNull()=="postgres_changes") wake()
            }
        })
        try {
            var ref = 2
            while (true) {
                delay(25000)
                if (!socket.send(frame("phoenix","heartbeat",JSONObject(),ref++))) break
            }
        } finally { socket.close(1000,"Done") }
    }
}
