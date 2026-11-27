package com.sp19.sahayakmesh

import com.sp19.sahayakmesh.spike.nearby.PacketModel
import org.junit.Assert.*
import org.junit.Test

class PacketModelTest {

    @Test
    fun testPacketSerializationRoundTrip() {
        val original = PacketModel(
            magic = "SMSH",
            ver = 1,
            msgId = "a3f9c21b",
            type = "REPORT",
            signerId = "1a2b3c4d",
            hopCount = 2,
            ttlExpiry = 1767484800,
            body = "eyJyZXMiOiAiVFJVQ0sifQ==",
            sig = "c2lnbmF0dXJl"
        )

        val jsonStr = original.toJsonString()
        val parsed = PacketModel.fromJson(jsonStr)

        assertNotNull(parsed)
        assertEquals("SMSH", parsed?.magic)
        assertEquals(1, parsed?.ver)
        assertEquals("a3f9c21b", parsed?.msgId)
        assertEquals("REPORT", parsed?.type)
        assertEquals("1a2b3c4d", parsed?.signerId)
        assertEquals(2, parsed?.hopCount)
        assertEquals(1767484800L, parsed?.ttlExpiry)
        assertEquals("eyJyZXMiOiAiVFJVQ0sifQ==", parsed?.body)
        assertEquals("c2lnbmF0dXJl", parsed?.sig)
    }

    @Test
    fun testInvalidMagicHeaderRejected() {
        val badPacketJson = """
            {"magic": "BADM", "ver": 1, "msg_id": "a3f9c21b", "type": "REPORT"}
        """.trimIndent()

        val parsed = PacketModel.fromJson(badPacketJson)
        assertNull(parsed)
    }
}
