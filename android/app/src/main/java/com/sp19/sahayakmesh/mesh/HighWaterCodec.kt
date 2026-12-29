package com.sp19.sahayakmesh.mesh

import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import java.util.Base64

/**
 * Canonical compact 10-byte-per-entry high-water table codec matching Python
 * `eval.routing.hw_codec` byte-for-byte.
 *
 * Format per entry:
 *  - bytes [0..7]: first 8 bytes of SHA-256("<origin_id_lower>:<request_id_lower>")
 *  - bytes [8..9]: revision as unsigned 16-bit big-endian integer (0..65535)
 * Entries are sorted lexicographically by the 8-byte unsigned digest.
 *
 * SECURITY NOTE: Peer-sent high-water tables are ONLY trusted for send-suppression
 * in [com.sp19.sahayakmesh.crypto.SecurityMode.TRUSTED_COOPERATIVE_DEV] mode.
 * They NEVER authorize deletion of local state.
 */
object HighWaterCodec {
    const val HW_ENTRY_BYTES = 10
    const val KEY_DIGEST_BYTES = 8
    const val MAX_REVISION_UINT16 = 65535

    fun keyDigest8(storageKey: String): ByteArray {
        val md = MessageDigest.getInstance("SHA-256")
        val full = md.digest(storageKey.lowercase().toByteArray(StandardCharsets.UTF_8))
        return full.copyOfRange(0, KEY_DIGEST_BYTES)
    }

    fun keyDigestHex16(storageKey: String): String =
        keyDigest8(storageKey).joinToString("") { "%02x".format(it) }

    private fun compareUnsigned(a: ByteArray, b: ByteArray): Int {
        for (i in a.indices) {
            val ua = a[i].toInt() and 0xFF
            val ub = b[i].toInt() and 0xFF
            if (ua != ub) return ua.compareTo(ub)
        }
        return 0
    }

    fun encode(hwMap: Map<String, Int>): ByteArray {
        val entries = hwMap.entries.map { (key, rev) ->
            require(rev in 0..MAX_REVISION_UINT16) {
                "Revision $rev out of uint16 range [0, $MAX_REVISION_UINT16]"
            }
            keyDigest8(key) to rev
        }.sortedWith { x, y -> compareUnsigned(x.first, y.first) }

        val out = ByteArray(entries.size * HW_ENTRY_BYTES)
        var offset = 0
        for ((digest, rev) in entries) {
            System.arraycopy(digest, 0, out, offset, KEY_DIGEST_BYTES)
            out[offset + 8] = ((rev shr 8) and 0xFF).toByte()
            out[offset + 9] = (rev and 0xFF).toByte()
            offset += HW_ENTRY_BYTES
        }
        return out
    }

    fun encodeBase64(hwMap: Map<String, Int>): String =
        Base64.getEncoder().encodeToString(encode(hwMap))

    fun decode(blob: ByteArray): Map<String, Int> {
        require(blob.size % HW_ENTRY_BYTES == 0) {
            "High-water table length ${blob.size} is not a multiple of $HW_ENTRY_BYTES"
        }
        val out = linkedMapOf<String, Int>()
        var offset = 0
        while (offset < blob.size) {
            val digestHex = (0 until KEY_DIGEST_BYTES).joinToString("") {
                "%02x".format(blob[offset + it])
            }
            val hi = blob[offset + 8].toInt() and 0xFF
            val lo = blob[offset + 9].toInt() and 0xFF
            out[digestHex] = (hi shl 8) or lo
            offset += HW_ENTRY_BYTES
        }
        return out
    }

    fun decodeBase64(b64Str: String): Map<String, Int> {
        if (b64Str.isEmpty()) return emptyMap()
        return decode(Base64.getDecoder().decode(b64Str))
    }
}
