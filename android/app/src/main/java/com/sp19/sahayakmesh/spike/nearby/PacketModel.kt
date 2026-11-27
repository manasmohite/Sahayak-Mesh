package com.sp19.sahayakmesh.spike.nearby

import org.json.JSONObject
import java.util.UUID

/**
 * Kotlin representation of shared/schemas/packet.schema.json
 */
data class PacketModel(
    val magic: String = "SMSH",
    val ver: Int = 1,
    val msgId: String = UUID.randomUUID().toString().replace("-", "").substring(0, 8),
    val type: String = "REPORT",
    val signerId: String = "11223344",
    var hopCount: Int = 0,
    val ttlExpiry: Long = System.currentTimeMillis() / 1000 + (72 * 3600), // 72 hours
    val body: String = "",
    val sig: String = "c2lnbmF0dXJl"
) {
    fun toJsonString(): String {
        val json = JSONObject()
        json.put("magic", magic)
        json.put("ver", ver)
        json.put("msg_id", msgId)
        json.put("type", type)
        json.put("signer_id", signerId)
        json.put("hop_count", hopCount)
        json.put("ttl_expiry", ttlExpiry)
        json.put("body", body)
        json.put("sig", sig)
        return json.toString()
    }

    companion object {
        fun fromJson(jsonStr: String): PacketModel? {
            return try {
                val json = JSONObject(jsonStr)
                if (json.optString("magic") != "SMSH") return null
                PacketModel(
                    magic = json.getString("magic"),
                    ver = json.getInt("ver"),
                    msgId = json.getString("msg_id"),
                    type = json.getString("type"),
                    signerId = json.getString("signer_id"),
                    hopCount = json.getInt("hop_count"),
                    ttlExpiry = json.getLong("ttl_expiry"),
                    body = json.getString("body"),
                    sig = json.getString("sig")
                )
            } catch (e: Exception) {
                null
            }
        }
    }
}
