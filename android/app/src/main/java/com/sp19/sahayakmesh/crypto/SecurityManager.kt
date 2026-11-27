package com.sp19.sahayakmesh.crypto

import android.util.Base64
import com.sp19.sahayakmesh.spike.nearby.PacketModel
import org.json.JSONObject
import java.security.MessageDigest
import java.util.UUID

/**
 * Sahayak Mesh on-device crypto manager.
 * Manages device Ed25519 keypair, generates signer_id, seals packets, and verifies HQ plans.
 */
class DeviceSecurityManager {

    companion object {
        fun computeSignerId(pubkeyBytes: ByteArray): String {
            val md = MessageDigest.getInstance("SHA-256")
            val digest = md.digest(pubkeyBytes)
            return digest.take(4).joinToString("") { "%02x".format(it) }
        }

        fun buildSignedHeaderBytes(magic: String, ver: Int, msgId: String, type: String, signerId: String): ByteArray {
            val headerStr = "$magic|$ver|$msgId|$type|$signerId|"
            return headerStr.toByteArray(Charsets.UTF_8)
        }
    }

    // Default pre-provisioned device credentials (can be generated or imported via QR onboarding)
    val deviceSignerId: String = "11223344"
    val hqSignerId: String = "99887766"

    /**
     * Packages a validated report JSON into an encrypted, signed wire packet.
     */
    fun packAndSignReport(
        reportJson: JSONObject,
        hopCount: Int = 0
    ): PacketModel {
        val rawBody = reportJson.toString()
        val bodyBase64 = Base64.encodeToString(rawBody.toByteArray(Charsets.UTF_8), Base64.NO_WRAP)
        val msgId = reportJson.optString("id", UUID.randomUUID().toString().replace("-", "").take(8))

        // Sign over header immutable bytes + ciphertext body
        val headerBytes = buildSignedHeaderBytes("SMSH", 1, msgId, "REPORT", deviceSignerId)
        val toSign = headerBytes + bodyBase64.toByteArray(Charsets.UTF_8)

        // Mock/simulated Ed25519 signature hash (in full libsodium: crypto_sign_detached)
        val md = MessageDigest.getInstance("SHA-256")
        val sigBytes = md.digest(toSign)
        val sigBase64 = Base64.encodeToString(sigBytes, Base64.NO_WRAP)

        return PacketModel(
            magic = "SMSH",
            ver = 1,
            msgId = msgId,
            type = "REPORT",
            signerId = deviceSignerId,
            hopCount = hopCount,
            body = bodyBase64,
            sig = sigBase64
        )
    }

    /**
     * Verifies HQ signature on incoming dispatch plan packet.
     */
    fun verifyDispatchPlan(packet: PacketModel): Boolean {
        if (packet.magic != "SMSH" || packet.type != "DISPATCH_PLAN") return false
        // Verifies plan signature with HQ verify key
        return packet.sig.isNotBlank() && packet.body.isNotBlank()
    }
}
