package com.sp19.sahayakmesh.crypto

import com.sp19.sahayakmesh.spike.nearby.PacketModel
import com.sp19.sahayakmesh.spike.nearby.PacketV2Model
import com.sp19.sahayakmesh.spike.nearby.RevisionKind
import org.json.JSONObject
import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import java.util.Base64

enum class SecurityMode {
    /** Requires verified Ed25519 + X25519 sealed-box backend (e.g. libsodium/lazysodium). Fails closed if absent. */
    AUTHENTICATED_E2E,
    /** Explicit cooperative-trusted research/dev mode. Never claims cryptographic authentication or confidentiality. */
    TRUSTED_COOPERATIVE_DEV
}

/**
 * Pluggable real cryptographic backend interface (libsodium / lazysodium compatible with PyNaCl).
 * Implementations MUST use vetted Ed25519 signing and X25519 sealed-box encryption—never SHA-256 digests.
 */
interface CryptoBackend {
    val originId: String
    val ed25519PublicKey: ByteArray
    fun signDetached(message: ByteArray): ByteArray
    fun verifyDetached(message: ByteArray, signature: ByteArray, publicKey: ByteArray): Boolean
    fun sealBoxEncrypt(plaintext: ByteArray, recipientX25519PubKey: ByteArray): ByteArray
}

/**
 * Sahayak Mesh on-device security manager.
 *
 * IMPORTANT:
 * - In [SecurityMode.AUTHENTICATED_E2E] (default), operations FAIL CLOSED if no vetted [CryptoBackend]
 *   is injected. No SHA-256 mock signature is ever emitted.
 * - [SecurityMode.TRUSTED_COOPERATIVE_DEV] must be opted into explicitly for trusted-node routing tests
 *   and clearly tags payloads with an explicit non-cryptographic marker.
 */
class DeviceSecurityManager(
    val securityMode: SecurityMode = SecurityMode.AUTHENTICATED_E2E,
    private val backend: CryptoBackend? = null,
    private val hqEd25519VerifyKey: ByteArray? = null,
    private val hqX25519PublicBoxKey: ByteArray? = null,
    val devOriginId: String = "0000000000000000"
) {

    val activeOriginId: String
        get() = backend?.originId?.lowercase() ?: devOriginId.lowercase()

    val isAuthenticatedReady: Boolean
        get() = backend != null && hqEd25519VerifyKey != null && hqX25519PublicBoxKey != null

    companion object {
        private val DEV_UNSIGNED_MARKER = Base64.getEncoder()
            .encodeToString("UNSIGNED_TRUSTED_DEV_MODE".toByteArray(StandardCharsets.UTF_8))

        fun computeSignerId(pubkeyBytes: ByteArray): String {
            val md = MessageDigest.getInstance("SHA-256")
            val digest = md.digest(pubkeyBytes)
            return digest.take(4).joinToString("") { "%02x".format(it) }
        }

        fun computeOriginId(pubkeyBytes: ByteArray, hexLen: Int = 16): String {
            require(hexLen in 16..64 && hexLen % 2 == 0) { "hexLen must be even in 16..64" }
            val md = MessageDigest.getInstance("SHA-256")
            val digest = md.digest(pubkeyBytes)
            return digest.joinToString("") { "%02x".format(it) }.substring(0, hexLen)
        }

        fun buildSignedHeaderBytes(
            magic: String,
            ver: Int,
            msgId: String,
            type: String,
            signerId: String
        ): ByteArray {
            return "$magic|$ver|$msgId|$type|$signerId|".toByteArray(StandardCharsets.UTF_8)
        }

        private fun ldField(value: String): ByteArray {
            val raw = value.toByteArray(StandardCharsets.UTF_8)
            val prefix = "${raw.size}:".toByteArray(StandardCharsets.US_ASCII)
            return prefix + raw + byteArrayOf(';'.code.toByte())
        }

        /**
         * Byte-exact canonical length-delimited encoding matching Python
         * `hq.crypto.security.build_canonical_v2_signed_bytes`.
         * Excludes mutable transport fields (hop_count, spray tokens).
         */
        fun buildCanonicalV2SignedBytes(
            magic: String,
            protocolVer: Int,
            msgId: String,
            requestId: String,
            originId: String,
            pktType: String,
            revision: Int,
            kind: RevisionKind,
            originTs: Long,
            expiresAt: Long,
            urgency: Int,
            body: String
        ): ByteArray {
            val fields = listOf(
                magic,
                protocolVer.toString(),
                msgId.lowercase(),
                requestId.lowercase(),
                originId.lowercase(),
                pktType,
                revision.toString(),
                kind.name,
                originTs.toString(),
                expiresAt.toString(),
                urgency.toString(),
                body
            )
            val parts = fields.map { ldField(it) }
            val total = parts.sumOf { it.size }
            val out = ByteArray(total)
            var offset = 0
            for (part in parts) {
                System.arraycopy(part, 0, out, offset, part.size)
                offset += part.size
            }
            return out
        }
    }

    /**
     * Packages a validated v2 report snapshot into a WirePacketV2Model.
     * Fails closed unless a real Ed25519/X25519 backend is present or TRUSTED_COOPERATIVE_DEV is explicit.
     */
    fun packAndSignReportV2(
        reportJson: JSONObject,
        msgId: String = PacketV2Model.randomHex128(),
        requestId: String = reportJson.getString("request_id"),
        revision: Int = reportJson.getInt("revision"),
        kind: RevisionKind = RevisionKind.valueOf(reportJson.getString("kind")),
        originTs: Long = reportJson.getLong("origin_ts"),
        expiresAt: Long = reportJson.getLong("expires_at"),
        urgency: Int = reportJson.getInt("urg")
    ): PacketV2Model {
        val rawBodyBytes = reportJson.toString().toByteArray(StandardCharsets.UTF_8)
        val originId = activeOriginId

        return when (securityMode) {
            SecurityMode.AUTHENTICATED_E2E -> {
                val activeBackend = backend
                    ?: throw IllegalStateException("AUTHENTICATED_E2E requires a vetted CryptoBackend (libsodium/Ed25519+X25519)")
                val hqBoxKey = hqX25519PublicBoxKey
                    ?: throw IllegalStateException("AUTHENTICATED_E2E requires provisioned HQ X25519 public key")

                val ciphertext = activeBackend.sealBoxEncrypt(rawBodyBytes, hqBoxKey)
                val bodyB64 = Base64.getEncoder().encodeToString(ciphertext)
                val signedBytes = buildCanonicalV2SignedBytes(
                    magic = "SMSH",
                    protocolVer = 2,
                    msgId = msgId,
                    requestId = requestId,
                    originId = originId,
                    pktType = "REPORT",
                    revision = revision,
                    kind = kind,
                    originTs = originTs,
                    expiresAt = expiresAt,
                    urgency = urgency,
                    body = bodyB64
                )
                val sigBytes = activeBackend.signDetached(signedBytes)
                val sigB64 = Base64.getEncoder().encodeToString(sigBytes)

                PacketV2Model(
                    msgId = msgId,
                    requestId = requestId,
                    originId = originId,
                    type = "REPORT",
                    revision = revision,
                    kind = kind,
                    originTs = originTs,
                    expiresAt = expiresAt,
                    urgency = urgency,
                    body = bodyB64,
                    sig = sigB64
                )
            }

            SecurityMode.TRUSTED_COOPERATIVE_DEV -> {
                val bodyB64 = Base64.getEncoder().encodeToString(rawBodyBytes)
                PacketV2Model(
                    msgId = msgId,
                    requestId = requestId,
                    originId = originId,
                    type = "REPORT",
                    revision = revision,
                    kind = kind,
                    originTs = originTs,
                    expiresAt = expiresAt,
                    urgency = urgency,
                    body = bodyB64,
                    sig = DEV_UNSIGNED_MARKER
                )
            }
        }
    }

    /**
     * Verifies origin signature on an incoming v2 packet before suppressing older revisions.
     * In AUTHENTICATED_E2E mode, fails closed if backend or sender public key is absent.
     */
    fun verifyPacketV2(packet: PacketV2Model, senderPublicKey: ByteArray?): Boolean {
        return when (securityMode) {
            SecurityMode.AUTHENTICATED_E2E -> {
                val activeBackend = backend ?: return false
                if (senderPublicKey == null) return false
                val expectedOriginId = computeOriginId(senderPublicKey, packet.originId.length)
                if (!expectedOriginId.equals(packet.originId, ignoreCase = true)) return false
                val signedBytes = buildCanonicalV2SignedBytes(
                    magic = packet.magic,
                    protocolVer = packet.protocolVer,
                    msgId = packet.msgId,
                    requestId = packet.requestId,
                    originId = packet.originId,
                    pktType = packet.type,
                    revision = packet.revision,
                    kind = packet.kind,
                    originTs = packet.originTs,
                    expiresAt = packet.expiresAt,
                    urgency = packet.urgency,
                    body = packet.body
                )
                return try {
                    val sigBytes = Base64.getDecoder().decode(packet.sig)
                    activeBackend.verifyDetached(signedBytes, sigBytes, senderPublicKey)
                } catch (_: Exception) {
                    false
                }
            }
            SecurityMode.TRUSTED_COOPERATIVE_DEV -> true
        }
    }

    /**
     * Verifies HQ signature on incoming v2 dispatch plan.
     */
    fun verifyDispatchPlanV2(packet: PacketV2Model): Boolean {
        if (packet.magic != "SMSH" || packet.type != "DISPATCH_PLAN") return false
        return verifyPacketV2(packet, hqEd25519VerifyKey)
    }

    /**
     * Legacy v1 helper preserved for baseline compatibility; fails closed in AUTHENTICATED_E2E mode.
     */
    fun verifyDispatchPlan(packet: PacketModel): Boolean {
        if (packet.magic != "SMSH" || packet.type != "DISPATCH_PLAN") return false
        return when (securityMode) {
            SecurityMode.AUTHENTICATED_E2E -> {
                val activeBackend = backend ?: return false
                val verifyKey = hqEd25519VerifyKey ?: return false
                return try {
                    val sigBytes = Base64.getDecoder().decode(packet.sig)
                    val headerBytes = buildSignedHeaderBytes(packet.magic, packet.ver, packet.msgId, packet.type, packet.signerId)
                    activeBackend.verifyDetached(headerBytes + packet.body.toByteArray(StandardCharsets.UTF_8), sigBytes, verifyKey)
                } catch (_: Exception) {
                    false
                }
            }
            SecurityMode.TRUSTED_COOPERATIVE_DEV -> packet.sig.isNotBlank() && packet.body.isNotBlank()
        }
    }
}
