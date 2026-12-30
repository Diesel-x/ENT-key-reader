package com.entreader.app

import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL

data class SendResult(
    val ok: Boolean,
    val message: String
)

object NetworkSender {

    fun sendRawUid(
        host: String,
        port: Int,
        uidHex: String,
        techs: List<String>,
        source: String
    ): SendResult {
        val url = URL("http://$host:$port/raw")
        val payload = JSONObject().apply {
            put("uid_hex", uidHex)
            put("techs", JSONArray(techs))
            put("source", source)
        }.toString()

        var conn: HttpURLConnection? = null
        return try {
            conn = (url.openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                connectTimeout = 3000
                readTimeout = 3000
                doOutput = true
                setRequestProperty("Content-Type", "application/json; charset=UTF-8")
            }

            conn.outputStream.use { os ->
                os.write(payload.toByteArray(Charsets.UTF_8))
            }

            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val body = stream?.let {
                BufferedReader(InputStreamReader(it, Charsets.UTF_8)).use { r -> r.readText() }
            }.orEmpty()

            if (code in 200..299) {
                SendResult(true, "Передано на ПК ($source): $uidHex")
            } else {
                SendResult(false, "Ошибка HTTP $code: ${body.take(120)}")
            }
        } catch (e: Exception) {
            SendResult(false, "Нет связи ($host:$port): ${e.message}")
        } finally {
            conn?.disconnect()
        }
    }

    fun ping(host: String, port: Int): SendResult {
        val url = URL("http://$host:$port/ping")
        var conn: HttpURLConnection? = null
        return try {
            conn = (url.openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = 2500
                readTimeout = 2500
            }
            val code = conn.responseCode
            if (code in 200..299) {
                SendResult(true, "ПК на связи ($host:$port)")
            } else {
                SendResult(false, "ПК ответил HTTP $code")
            }
        } catch (e: Exception) {
            SendResult(false, "ПК недоступен ($host:$port): ${e.message}")
        } finally {
            conn?.disconnect()
        }
    }
}
