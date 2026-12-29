package com.sp19.sahayakmesh.spike.nearby

import org.json.JSONObject
import java.security.SecureRandom

enum class RevisionKind {
    UPSERT,
    CANCEL
}

enum class AckStatus {
    RESERVED,
    IN_FLIGHT,
    ACKED,
    TIMEOUT,
    REJECTED
}

data class RequestKey(
    val originId: String,
    val requestId: String
) {
    init {
        require(originId.matches(Regex("^[a-fA-F0-9]{16,64}$"))) { "Invalid originId hex" }
        require(requestId.matches(Regex("^[a-fA-F0-9]{32}$"))) { "Invalid requestId hex" }
    }

    val normalizedOriginId: String get() = originId.lowercase()
    val normalizedRequestId: String get() = requestId.lowercase()
    val storageKey: String get() = "$normalizedOriginId:$normalizedRequestId"
}

/**
 * Protocol v2 wire packet matching shared/schemas/packet_v2.schema.json.
 * Mutable transport fields (hop_count, spray tokens) are intentionally excluded
 * from this signed envelope and tracked in TransferRecord.
 */
data class PacketV2Model(
    val magic: String = "SMSH",
    val protocolVer: Int = 2,
    val msgId: String = randomHex128(),
    val requestId: String = randomHex128(),
    val originId: String,
    val type: String = "REPORT",
    val revision: Int = 1,
    val kind: RevisionKind = RevisionKind.UPSERT,
    val originTs: Long,
    val expiresAt: Long,
    val urgency: Int,
    val body: String,
    val sig: String
) {
    init {
        require(magic == "SMSH") { "Invalid magic header" }
        require(protocolVer == 2) { "protocolVer must be 2" }
        require(msgId.matches(HEX_128)) { "msgId must be 32 hex chars (128-bit)" }
        require(requestId.matches(HEX_128)) { "requestId must be 32 hex chars (128-bit)" }
        require(originId.matches(ORIGIN_HEX)) { "originId must be 16-64 hex chars" }
        require(type in VALID_TYPES) { "Invalid packet type: $type" }
        require(revision >= 1) { "revision must be >= 1" }
        require(originTs >= 0L && expiresAt >= originTs) { "expiresAt must be >= originTs" }
        require(urgency in 1..5) { "urgency must be in 1..5" }
        require(body.isNotBlank()) { "body must be non-empty" }
        require(sig.isNotBlank()) { "sig must be non-empty" }
    }

    val requestKey: RequestKey
        get() = RequestKey(originId, requestId)

    fun toJsonString(): String {
        return JSONObject().apply {
            put("magic", magic)
            put("protocol_ver", protocolVer)
            put("msg_id", msgId.lowercase())
            put("request_id", requestId.lowercase())
            put("origin_id", originId.lowercase())
            put("type", type)
            put("revision", revision)
            put("kind", kind.name)
            put("origin_ts", originTs)
            put("expires_at", expiresAt)
            put("urgency", urgency)
            put("body", body)
            put("sig", sig)
        }.toString()
    }

    companion object {
        private val SECURE_RANDOM = SecureRandom()
        private val HEX_128 = Regex("^[a-fA-F0-9]{32}$")
        private val ORIGIN_HEX = Regex("^[a-fA-F0-9]{16,64}$")
        private val VALID_TYPES = setOf("REPORT", "DISPATCH_PLAN", "ACK")

        fun randomHex128(): String {
            val bytes = ByteArray(16)
            SECURE_RANDOM.nextBytes(bytes)
            return bytes.joinToString("") { "%02x".format(it) }
        }

        fun fromJson(jsonStr: String): PacketV2Model? {
            return try {
                val json = JSONObject(jsonStr)
                if (json.optString("magic") != "SMSH") return null
                if (json.optInt("protocol_ver", -1) != 2) return null
                PacketV2Model(
                    magic = json.getString("magic"),
                    protocolVer = json.getInt("protocol_ver"),
                    msgId = json.getString("msg_id"),
                    requestId = json.getString("request_id"),
                    originId = json.getString("origin_id"),
                    type = json.getString("type"),
                    revision = json.getInt("revision"),
                    kind = RevisionKind.valueOf(json.getString("kind")),
                    originTs = json.getLong("origin_ts"),
                    expiresAt = json.getLong("expires_at"),
                    urgency = json.getInt("urgency"),
                    body = json.getString("body"),
                    sig = json.getString("sig")
                )
            } catch (_: Exception) {
                null
            }
        }
    }
}

/**
 * Separate mutable transport metadata matching shared/schemas/transfer_record.schema.json.
 */
data class TransferRecord(
    val transferId: String = PacketV2Model.randomHex128(),
    val msgId: String,
    val fromNodeId: String,
    val toNodeId: String,
    val hopCount: Int,
    val tokensAllocated: Int,
    val ackStatus: AckStatus,
    val ts: Long
) {
    init {
        require(hopCount >= 0) { "hopCount must be >= 0" }
        require(tokensAllocated >= 0) { "tokensAllocated must be >= 0" }
    }
}

/**
 * Application-level delivery or hop acknowledgement.
 */
data class TransferAck(
    val transferId: String,
    val msgId: String,
    val fromNodeId: String,
    val toNodeId: String,
    val isDestinationHq: Boolean,
    val accepted: Boolean,
    val reason: String,
    val ts: Long
)
