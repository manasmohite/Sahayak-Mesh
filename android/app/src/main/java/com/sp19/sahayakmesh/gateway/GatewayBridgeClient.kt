package com.sp19.sahayakmesh.gateway

import android.util.Log
import com.sp19.sahayakmesh.spike.nearby.PacketModel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL

data class GatewayBridgeResult(
    val isSuccess: Boolean,
    val statusCode: Int,
    val responseBody: String,
    val errorMessage: String? = null
)

class GatewayBridgeClient(var hostUrl: String = "http://127.0.0.1:8000") {

    companion object {
        private const val TAG = "GatewayBridge"
    }

    suspend fun checkHealth(): Boolean = withContext(Dispatchers.IO) {
        try {
            val url = URL("$hostUrl/health")
            val conn = (url.openConnection() as HttpURLConnection).apply {
                connectTimeout = 3000
                readTimeout = 3000
                requestMethod = "GET"
            }
            val code = conn.responseCode
            conn.disconnect()
            code == 200
        } catch (e: Exception) {
            Log.w(TAG, "Bridge health check failed: ${e.message}")
            false
        }
    }

    suspend fun forwardReportToLaptop(packet: PacketModel): GatewayBridgeResult = withContext(Dispatchers.IO) {
        try {
            val url = URL("$hostUrl/report")
            val conn = (url.openConnection() as HttpURLConnection).apply {
                connectTimeout = 5000
                readTimeout = 5000
                requestMethod = "POST"
                setRequestProperty("Content-Type", "application/json")
                doOutput = true
                doInput = true
            }

            // Construct payload to forward
            val payloadString = packet.toJsonString()

            val writer = OutputStreamWriter(conn.outputStream, "UTF-8")
            writer.write(payloadString)
            writer.flush()
            writer.close()

            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val reader = BufferedReader(InputStreamReader(stream ?: conn.inputStream))
            val responseText = reader.readText()
            reader.close()
            conn.disconnect()

            Log.i(TAG, "Forwarded packet ${packet.msgId} to laptop: HTTP $code -> $responseText")
            GatewayBridgeResult(
                isSuccess = code in 200..299,
                statusCode = code,
                responseBody = responseText
            )
        } catch (e: Exception) {
            Log.e(TAG, "Failed to forward packet to laptop: ${e.message}")
            GatewayBridgeResult(
                isSuccess = false,
                statusCode = 0,
                responseBody = "",
                errorMessage = e.message
            )
        }
    }

    suspend fun fetchPendingDispatchPlan(): JSONObject? = withContext(Dispatchers.IO) {
        try {
            val url = URL("$hostUrl/dispatch/pending")
            val conn = (url.openConnection() as HttpURLConnection).apply {
                connectTimeout = 5000
                readTimeout = 5000
                requestMethod = "GET"
            }
            val code = conn.responseCode
            if (code == 200) {
                val reader = BufferedReader(InputStreamReader(conn.inputStream))
                val responseText = reader.readText()
                reader.close()
                conn.disconnect()

                val json = JSONObject(responseText)
                if (json.has("plan") && !json.isNull("plan")) {
                    return@withContext json.getJSONObject("plan")
                }
            }
            conn.disconnect()
            null
        } catch (e: Exception) {
            Log.w(TAG, "Error fetching pending plan: ${e.message}")
            null
        }
    }
}
